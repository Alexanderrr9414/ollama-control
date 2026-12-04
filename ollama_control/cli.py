"""CLI and desktop-action entrypoint for Ollama Control."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from ollama_control.service import (
    format_bytes,
    get_status,
    set_autostart,
    start_ollama,
    stop_ollama,
)


def _notify(title: str, body: str) -> None:
    """Send a best-effort desktop notification."""
    if not shutil.which("notify-send"):
        return
    try:
        subprocess.run(
            ["notify-send", "-a", "Ollama Control", title, body],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def build_parser() -> argparse.ArgumentParser:
    """Build argument parser for CLI and GUI launch."""
    parser = argparse.ArgumentParser(
        prog="ollama-control",
        description="Inicia, apaga y controla el arranque automático de Ollama.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--start", action="store_true", help="Iniciar Ollama")
    group.add_argument("--stop", action="store_true", help="Apagar Ollama")
    group.add_argument("--toggle", action="store_true", help="Alternar Ollama (encender/apagar)")
    group.add_argument("--status", action="store_true", help="Mostrar estado actual por consola")
    group.add_argument(
        "--disable-autostart",
        action="store_true",
        help="Desactivar el inicio automático al arrancar el PC",
    )
    group.add_argument(
        "--enable-autostart",
        action="store_true",
        help="Activar el inicio automático al arrancar el PC",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Enviar notificación de escritorio tras ejecutar la acción",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run requested CLI action or open the GTK3 window by default."""
    args = build_parser().parse_args(argv)

    if args.status:
        status = get_status()
        state = "ACTIVO" if status.is_running else "APAGADO"
        boot = "ACTIVADO" if status.autostart_enabled else "DESACTIVADO"
        print(f"Estado Ollama: {state} ({status.service_state})")
        print(f"Inicio automático: {boot} ({status.autostart_state})")
        print(f"RAM en uso: {format_bytes(status.ram_bytes)}")
        if status.loaded_models:
            for model in status.loaded_models:
                print(f"  - Modelo: {model.name} ({format_bytes(model.size_bytes)})")
        return 0

    if args.start:
        result = start_ollama()
    elif args.stop:
        result = stop_ollama()
    elif args.toggle:
        status = get_status()
        result = stop_ollama() if status.is_running else start_ollama()
    elif args.disable_autostart:
        result = set_autostart(False)
    elif args.enable_autostart:
        result = set_autostart(True)
    else:
        from ollama_control.gui import run_gui

        return run_gui()

    print(result.message)
    if args.notify:
        _notify("Ollama Control", result.message)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
