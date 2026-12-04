"""Systemd, process, memory, and API helpers for managing Ollama."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Sequence


SERVICE_NAME = "ollama"
OLLAMA_API_BASE = "http://127.0.0.1:11434"
UNIT_ACTIONS = ("start", "stop", "restart", "enable", "disable")


@dataclass(frozen=True)
class LoadedModel:
    """Represents a model currently loaded in memory by Ollama."""

    name: str
    size_bytes: int
    size_vram_bytes: int


@dataclass(frozen=True)
class OllamaStatus:
    """Snapshot of Ollama runtime and startup configuration."""

    service_installed: bool
    service_active: bool
    service_state: str
    autostart_enabled: bool
    autostart_state: str
    api_reachable: bool
    process_pids: list[int] = field(default_factory=list)
    ram_bytes: int = 0
    loaded_models: list[LoadedModel] = field(default_factory=list)

    @property
    def is_running(self) -> bool:
        """Return True if Ollama is active via systemd, process, or local API."""
        return self.service_active or bool(self.process_pids) or self.api_reachable


@dataclass(frozen=True)
class ActionResult:
    """Result of executing a start/stop/autostart action."""

    ok: bool
    message: str
    cancelled: bool = False


CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


def default_runner(cmd: Sequence[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell and return the completed process."""
    return subprocess.run(
        list(cmd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def format_bytes(num_bytes: int) -> str:
    """Format byte counts into a concise human-readable string."""
    if num_bytes <= 0:
        return "0 MB"
    mib = num_bytes / (1024 * 1024)
    if mib >= 1024:
        return f"{mib / 1024:.2f} GB"
    return f"{mib:.0f} MB"


def _run_systemctl_read(args: Sequence[str], runner: CommandRunner = default_runner) -> tuple[int, str]:
    """Run a read-only systemctl command safely."""
    try:
        proc = runner(["systemctl", *args])
        output = (proc.stdout or proc.stderr or "").strip()
        return proc.returncode, output
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def get_ollama_pids(runner: CommandRunner = default_runner) -> list[int]:
    """Return PIDs for running `ollama` binaries (e.g., `ollama serve`)."""
    try:
        proc = runner(["pgrep", "-x", "ollama"])
    except (OSError, subprocess.TimeoutExpired):
        return []

    if proc.returncode != 0:
        return []

    pids: list[int] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def get_process_rss_bytes(pids: Sequence[int], runner: CommandRunner = default_runner) -> int:
    """Return total resident set size (RSS) in bytes for the given PIDs."""
    if not pids:
        return 0

    pid_arg = ",".join(str(pid) for pid in pids)
    try:
        proc = runner(["ps", "-o", "rss=", "-p", pid_arg])
    except (OSError, subprocess.TimeoutExpired):
        return 0

    if proc.returncode != 0:
        return 0

    total_kb = 0
    for line in proc.stdout.splitlines():
        token = line.strip()
        if token.isdigit():
            total_kb += int(token)
    return total_kb * 1024


def fetch_loaded_models(
    api_base: str = OLLAMA_API_BASE,
    timeout: float = 0.8,
) -> tuple[bool, list[LoadedModel]]:
    """Query Ollama `/api/ps` to check API availability and loaded models."""
    url = f"{api_base.rstrip('/')}/api/ps"
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False, []

    models: list[LoadedModel] = []
    for item in payload.get("models", []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "desconocido")
        size_bytes = int(item.get("size") or 0)
        size_vram = int(item.get("size_vram") or 0)
        models.append(LoadedModel(name=name, size_bytes=size_bytes, size_vram_bytes=size_vram))
    return True, models


def get_status(
    runner: CommandRunner = default_runner,
    api_fetcher: Callable[[], tuple[bool, list[LoadedModel]]] = fetch_loaded_models,
) -> OllamaStatus:
    """Inspect systemd unit state, running processes, RAM usage, and loaded models."""
    unit_exists = os.path.exists(f"/etc/systemd/system/{SERVICE_NAME}.service") or os.path.exists(
        f"/lib/systemd/system/{SERVICE_NAME}.service"
    )

    active_code, active_out = _run_systemctl_read(["is-active", SERVICE_NAME], runner=runner)
    service_state = active_out.splitlines()[0].strip() if active_out else "unknown"
    service_active = active_code == 0 and service_state == "active"

    enabled_code, enabled_out = _run_systemctl_read(["is-enabled", SERVICE_NAME], runner=runner)
    autostart_state = enabled_out.splitlines()[0].strip() if enabled_out else "unknown"
    autostart_enabled = enabled_code == 0 and autostart_state in {"enabled", "enabled-runtime", "alias"}

    if not unit_exists and service_state in {"unknown", "not-found"} and autostart_state in {"unknown", "not-found"}:
        service_installed = False
    else:
        service_installed = unit_exists or service_state != "not-found"

    pids = get_ollama_pids(runner=runner)
    ram_bytes = get_process_rss_bytes(pids, runner=runner)
    api_reachable, loaded_models = api_fetcher()

    return OllamaStatus(
        service_installed=service_installed,
        service_active=service_active,
        service_state=service_state,
        autostart_enabled=autostart_enabled,
        autostart_state=autostart_state,
        api_reachable=api_reachable,
        process_pids=pids,
        ram_bytes=ram_bytes,
        loaded_models=loaded_models,
    )


def _needs_pkexec_fallback(proc: subprocess.CompletedProcess[str]) -> bool:
    """Return True when direct `systemctl` failed for lack of authorization."""
    combined = f"{proc.stdout}\n{proc.stderr}".lower()
    auth_markers = (
        "interactive authentication required",
        "access denied",
        "permission denied",
        "authentication is required",
        "failed to start",
        "failed to stop",
        "failed to enable",
        "failed to disable",
    )
    return proc.returncode != 0 and any(marker in combined for marker in auth_markers)


def _run_unit_command(
    action: str,
    extra_args: Sequence[str] = (),
    runner: CommandRunner = default_runner,
) -> ActionResult:
    """Execute a `systemctl` unit action, falling back to `pkexec` if needed."""
    if action not in UNIT_ACTIONS:
        return ActionResult(ok=False, message=f"Acción no soportada: {action}")

    cmd = ["systemctl", action, *extra_args, SERVICE_NAME]
    try:
        proc = runner(cmd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ActionResult(ok=False, message=f"No se pudo ejecutar systemctl: {exc}")

    if proc.returncode == 0:
        return ActionResult(ok=True, message="Operación completada.")

    if _needs_pkexec_fallback(proc) and shutil.which("pkexec"):
        try:
            pk_proc = runner(["pkexec", *cmd])
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ActionResult(ok=False, message=f"Error al pedir permisos: {exc}")

        if pk_proc.returncode == 0:
            return ActionResult(ok=True, message="Operación completada.")
        if pk_proc.returncode in (126, 127):
            return ActionResult(
                ok=False,
                message="Autenticación cancelada por el usuario.",
                cancelled=True,
            )
        detail = (pk_proc.stderr or pk_proc.stdout or "").strip() or f"Código {pk_proc.returncode}"
        return ActionResult(ok=False, message=detail)

    detail = (proc.stderr or proc.stdout or "").strip() or f"Código {proc.returncode}"
    return ActionResult(ok=False, message=detail)


def start_ollama(runner: CommandRunner = default_runner) -> ActionResult:
    """Start Ollama via systemd service."""
    result = _run_unit_command("start", runner=runner)
    if result.ok:
        return ActionResult(ok=True, message="Ollama iniciado correctamente.")
    return result


def stop_ollama(runner: CommandRunner = default_runner) -> ActionResult:
    """Stop Ollama systemd service and any stray user-owned `ollama serve` processes."""
    status = get_status(runner=runner, api_fetcher=lambda: (False, []))
    if status.service_installed and status.service_state not in {
        "inactive",
        "failed",
        "unknown",
        "not-found",
    }:
        result = _run_unit_command("stop", runner=runner)
        if not result.ok:
            return result

    # Also stop any manually launched `ollama` process owned by the current user.
    remaining_pids = get_ollama_pids(runner=runner)
    if remaining_pids:
        try:
            proc = runner(["pkill", "-TERM", "-u", str(os.getuid()), "-x", "ollama"])
            if proc.returncode not in (0, 1):
                detail = (proc.stderr or proc.stdout or "").strip()
                if detail:
                    return ActionResult(ok=False, message=f"No se pudo cerrar proceso local: {detail}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ActionResult(ok=False, message=f"Error al cerrar proceso local: {exc}")

    return ActionResult(ok=True, message="Ollama apagado. Memoria RAM liberada.")


def set_autostart(enabled: bool, runner: CommandRunner = default_runner) -> ActionResult:
    """Enable or disable automatic startup of `ollama.service` on boot."""
    action = "enable" if enabled else "disable"
    result = _run_unit_command(action, runner=runner)
    if not result.ok:
        return result
    if enabled:
        return ActionResult(ok=True, message="Inicio automático activado al arrancar el PC.")
    return ActionResult(ok=True, message="Inicio automático desactivado. Ya no arrancará solo.")
