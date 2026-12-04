"""Unit tests for ollama_control.service and ollama_control.cli."""

from __future__ import annotations

import subprocess
import unittest
from io import StringIO
from unittest.mock import patch

from ollama_control import cli
from ollama_control.service import (
    LoadedModel,
    format_bytes,
    get_status,
    set_autostart,
    start_ollama,
    stop_ollama,
)


def make_proc(
    cmd: list[str] | tuple[str, ...],
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(list(cmd), returncode, stdout=stdout, stderr=stderr)


class TestServiceHelpers(unittest.TestCase):
    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(0), "0 MB")
        self.assertEqual(format_bytes(512 * 1024 * 1024), "512 MB")
        self.assertEqual(format_bytes(2 * 1024 * 1024 * 1024), "2.00 GB")

    def test_get_status_active_and_enabled(self) -> None:
        def runner(cmd):
            if cmd == ["systemctl", "is-active", "ollama"]:
                return make_proc(cmd, 0, stdout="active\n")
            if cmd == ["systemctl", "is-enabled", "ollama"]:
                return make_proc(cmd, 0, stdout="enabled\n")
            if cmd == ["pgrep", "-x", "ollama"]:
                return make_proc(cmd, 0, stdout="1234\n")
            if cmd == ["ps", "-o", "rss=", "-p", "1234"]:
                return make_proc(cmd, 0, stdout="524288\n")
            raise AssertionError(f"Unexpected command: {cmd}")

        status = get_status(
            runner=runner,
            api_fetcher=lambda: (
                True,
                [LoadedModel(name="llama3.2:latest", size_bytes=2_000_000_000, size_vram_bytes=0)],
            ),
        )
        self.assertTrue(status.service_installed)
        self.assertTrue(status.service_active)
        self.assertTrue(status.autostart_enabled)
        self.assertTrue(status.is_running)
        self.assertEqual(status.process_pids, [1234])
        self.assertEqual(status.ram_bytes, 524288 * 1024)
        self.assertEqual(len(status.loaded_models), 1)
        self.assertEqual(status.loaded_models[0].name, "llama3.2:latest")

    def test_get_status_inactive_and_disabled(self) -> None:
        def runner(cmd):
            if cmd == ["systemctl", "is-active", "ollama"]:
                return make_proc(cmd, 3, stdout="inactive\n")
            if cmd == ["systemctl", "is-enabled", "ollama"]:
                return make_proc(cmd, 1, stdout="disabled\n")
            if cmd == ["pgrep", "-x", "ollama"]:
                return make_proc(cmd, 1, stdout="")
            raise AssertionError(f"Unexpected command: {cmd}")

        status = get_status(runner=runner, api_fetcher=lambda: (False, []))
        self.assertTrue(status.service_installed)
        self.assertFalse(status.service_active)
        self.assertFalse(status.autostart_enabled)
        self.assertFalse(status.is_running)
        self.assertEqual(status.ram_bytes, 0)

    def test_start_ollama_direct_success(self) -> None:
        calls: list[list[str]] = []

        def runner(cmd):
            calls.append(list(cmd))
            return make_proc(cmd, 0)

        res = start_ollama(runner=runner)
        self.assertTrue(res.ok)
        self.assertEqual(calls, [["systemctl", "start", "ollama"]])

    def test_start_ollama_pkexec_fallback_and_cancel(self) -> None:
        calls: list[list[str]] = []

        def runner(cmd):
            calls.append(list(cmd))
            if cmd[0] == "systemctl":
                return make_proc(cmd, 1, stderr="Interactive authentication required.")
            return make_proc(cmd, 126, stderr="Request dismissed")

        with patch("ollama_control.service.shutil.which", return_value="/usr/bin/pkexec"):
            res = start_ollama(runner=runner)

        self.assertFalse(res.ok)
        self.assertTrue(res.cancelled)
        self.assertEqual(
            calls,
            [
                ["systemctl", "start", "ollama"],
                ["pkexec", "systemctl", "start", "ollama"],
            ],
        )

    def test_stop_ollama_stops_service_and_stray_user_process(self) -> None:
        calls: list[list[str]] = []
        pgrep_count = 0

        def runner(cmd):
            nonlocal pgrep_count
            calls.append(list(cmd))
            if cmd == ["systemctl", "is-active", "ollama"]:
                return make_proc(cmd, 0, stdout="active\n")
            if cmd == ["systemctl", "is-enabled", "ollama"]:
                return make_proc(cmd, 0, stdout="disabled\n")
            if cmd == ["pgrep", "-x", "ollama"]:
                pgrep_count += 1
                if pgrep_count == 1:
                    return make_proc(cmd, 0, stdout="456\n")
                return make_proc(cmd, 0, stdout="789\n")
            if cmd == ["ps", "-o", "rss=", "-p", "456"]:
                return make_proc(cmd, 0, stdout="1024\n")
            if cmd == ["systemctl", "stop", "ollama"]:
                return make_proc(cmd, 0)
            if cmd[:3] == ["pkill", "-TERM", "-u"]:
                return make_proc(cmd, 0)
            raise AssertionError(f"Unexpected command: {cmd}")

        res = stop_ollama(runner=runner)
        self.assertTrue(res.ok)
        self.assertIn(["systemctl", "stop", "ollama"], calls)
        self.assertTrue(any(c[:3] == ["pkill", "-TERM", "-u"] for c in calls))

    def test_set_autostart(self) -> None:
        calls: list[list[str]] = []

        def runner(cmd):
            calls.append(list(cmd))
            return make_proc(cmd, 0)

        res_off = set_autostart(False, runner=runner)
        res_on = set_autostart(True, runner=runner)
        self.assertTrue(res_off.ok)
        self.assertTrue(res_on.ok)
        self.assertEqual(
            calls,
            [["systemctl", "disable", "ollama"], ["systemctl", "enable", "ollama"]],
        )


class TestCLI(unittest.TestCase):
    def test_cli_status_output(self) -> None:
        fake_status = get_status(
            runner=lambda cmd: make_proc(
                cmd,
                1 if "is-enabled" in cmd or "pgrep" in cmd else 3,
                stdout="inactive\n" if "is-active" in cmd else "disabled\n",
            ),
            api_fetcher=lambda: (False, []),
        )
        with patch("ollama_control.cli.get_status", return_value=fake_status), patch(
            "sys.stdout", new_callable=StringIO
        ) as buf:
            code = cli.main(["--status"])

        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("APAGADO", out)
        self.assertIn("DESACTIVADO", out)


if __name__ == "__main__":
    unittest.main()
