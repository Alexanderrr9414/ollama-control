"""GTK 3 desktop interface for Ollama Control."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

from ollama_control import __version__  # noqa: E402
from ollama_control.service import (  # noqa: E402
    ActionResult,
    OllamaStatus,
    format_bytes,
    get_status,
    set_autostart,
    start_ollama,
    stop_ollama,
)

APP_TITLE = "Ollama Control"
GITHUB_USER = "Alexanderrr9414"
GITHUB_PROFILE_URL = f"https://github.com/{GITHUB_USER}"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_USER}/ollama-control"
ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "ollama-control.svg"

CSS = b"""
.ollama-card {
    border-radius: 10px;
    padding: 14px;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    background-color: alpha(@theme_bg_color, 0.96);
}
.title-label {
    font-size: 16px;
    font-weight: 700;
}
.subtitle-label {
    font-size: 11px;
    opacity: 0.72;
}
.section-label {
    font-size: 11px;
    font-weight: 700;
    opacity: 0.72;
}
.status-pill {
    border-radius: 999px;
    padding: 4px 10px;
    font-weight: 700;
    font-size: 12px;
}
.pill-on {
    background-color: alpha(#2ec27e, 0.20);
    color: #26a269;
}
.pill-off {
    background-color: alpha(#77767b, 0.18);
    color: alpha(@theme_fg_color, 0.78);
}
.pill-warn {
    background-color: alpha(#e5a50a, 0.22);
    color: #c68400;
}
.feedback-ok {
    color: #26a269;
    font-size: 12px;
}
.feedback-err {
    color: #e01b24;
    font-size: 12px;
}
.feedback-muted {
    opacity: 0.75;
    font-size: 12px;
}
"""


class OllamaControlWindow(Gtk.ApplicationWindow):
    """Main window for inspecting and toggling the local Ollama service."""

    def __init__(self, application: Gtk.Application) -> None:
        super().__init__(application=application, title=APP_TITLE)
        self.set_default_size(430, -1)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_border_width(16)

        if ICON_PATH.exists():
            try:
                self.set_icon_from_file(str(ICON_PATH))
            except GLib.Error:
                pass

        self._busy = False
        self._refresh_in_flight = False
        self._current_status: OllamaStatus | None = None
        self._poll_id: int | None = None

        self._apply_css()
        self._build_ui()
        self.connect("destroy", self._on_destroy)

        self._trigger_refresh()
        self._poll_id = GLib.timeout_add_seconds(3, self._on_poll_timer)

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(root)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        if ICON_PATH.exists():
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ICON_PATH), 44, 44, True)
                header.pack_start(Gtk.Image.new_from_pixbuf(pixbuf), False, False, 0)
            except GLib.Error:
                header.pack_start(
                    Gtk.Image.new_from_icon_name("system-run-symbolic", Gtk.IconSize.DIALOG),
                    False,
                    False,
                    0,
                )
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_lbl = Gtk.Label(label="Ollama Control", xalign=0)
        title_lbl.get_style_context().add_class("title-label")
        sub_lbl = Gtk.Label(label="Enciende o apaga Ollama para ahorrar RAM", xalign=0)
        sub_lbl.get_style_context().add_class("subtitle-label")
        title_box.pack_start(title_lbl, False, False, 0)
        title_box.pack_start(sub_lbl, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        self._spinner = Gtk.Spinner()
        header.pack_end(self._spinner, False, False, 0)
        root.pack_start(header, False, False, 0)

        # Service Status Card
        status_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        status_card.get_style_context().add_class("ollama-card")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        srv_title = Gtk.Label(label="ESTADO DEL SERVICIO", xalign=0)
        srv_title.get_style_context().add_class("section-label")
        top_row.pack_start(srv_title, True, True, 0)

        self._status_pill = Gtk.Label(label="Comprobando...")
        self._status_pill.get_style_context().add_class("status-pill")
        self._status_pill.get_style_context().add_class("pill-off")
        top_row.pack_end(self._status_pill, False, False, 0)
        status_card.pack_start(top_row, False, False, 0)

        self._ram_label = Gtk.Label(label="RAM en uso: --", xalign=0)
        self._models_label = Gtk.Label(label="Modelos cargados: --", xalign=0)
        self._models_label.set_line_wrap(True)
        self._models_label.set_max_width_chars(46)
        status_card.pack_start(self._ram_label, False, False, 0)
        status_card.pack_start(self._models_label, False, False, 0)

        self._toggle_btn = Gtk.Button(label="Comprobando...")
        self._toggle_btn.set_size_request(-1, 42)
        self._toggle_btn.set_sensitive(False)
        self._toggle_btn.connect("clicked", self._on_toggle_clicked)
        status_card.pack_start(self._toggle_btn, False, False, 2)
        root.pack_start(status_card, False, False, 0)

        # Autostart Card
        boot_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        boot_card.get_style_context().add_class("ollama-card")

        boot_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        boot_title = Gtk.Label(label="INICIO AUTOMÁTICO CON EL PC", xalign=0)
        boot_title.get_style_context().add_class("section-label")
        boot_row.pack_start(boot_title, True, True, 0)

        self._boot_pill = Gtk.Label(label="--")
        self._boot_pill.get_style_context().add_class("status-pill")
        self._boot_pill.get_style_context().add_class("pill-off")
        boot_row.pack_end(self._boot_pill, False, False, 0)
        boot_card.pack_start(boot_row, False, False, 0)

        self._boot_desc = Gtk.Label(
            label="Evita que Ollama arranque solo al encender el equipo.",
            xalign=0,
        )
        self._boot_desc.get_style_context().add_class("subtitle-label")
        self._boot_desc.set_line_wrap(True)
        boot_card.pack_start(self._boot_desc, False, False, 0)

        self._boot_btn = Gtk.Button(label="Desactivar inicio automático")
        self._boot_btn.set_sensitive(False)
        self._boot_btn.connect("clicked", self._on_boot_clicked)
        boot_card.pack_start(self._boot_btn, False, False, 0)
        root.pack_start(boot_card, False, False, 0)

        # Feedback & Footer
        self._feedback_label = Gtk.Label(label="", xalign=0)
        self._feedback_label.set_line_wrap(True)
        self._feedback_label.get_style_context().add_class("feedback-muted")
        root.pack_start(self._feedback_label, False, False, 0)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        github_link = Gtk.LinkButton.new_with_label(
            GITHUB_PROFILE_URL, f"GitHub: @{GITHUB_USER}"
        )
        github_link.set_relief(Gtk.ReliefStyle.NONE)
        github_link.set_halign(Gtk.Align.START)
        footer.pack_start(github_link, True, True, 0)

        about_btn = Gtk.Button(label="Acerca de")
        about_btn.connect("clicked", self._on_about_clicked)
        footer.pack_end(about_btn, False, False, 0)

        self._refresh_btn = Gtk.Button(label="Actualizar")
        self._refresh_btn.connect("clicked", lambda _b: self._trigger_refresh())
        footer.pack_end(self._refresh_btn, False, False, 0)
        root.pack_start(footer, False, False, 0)

    def _on_destroy(self, _widget: Gtk.Widget) -> None:
        if self._poll_id is not None:
            GLib.source_remove(self._poll_id)
            self._poll_id = None

    def _on_poll_timer(self) -> bool:
        if not self._busy:
            self._trigger_refresh()
        return True

    def _set_pill_class(self, label: Gtk.Label, active_class: str) -> None:
        ctx = label.get_style_context()
        for name in ("pill-on", "pill-off", "pill-warn"):
            ctx.remove_class(name)
        ctx.add_class(active_class)

    def _set_feedback(self, text: str, kind: str = "muted") -> None:
        ctx = self._feedback_label.get_style_context()
        for name in ("feedback-ok", "feedback-err", "feedback-muted"):
            ctx.remove_class(name)
        ctx.add_class(f"feedback-{kind}")
        self._feedback_label.set_text(text)

    def _trigger_refresh(self) -> None:
        if self._refresh_in_flight:
            return
        self._refresh_in_flight = True

        def worker() -> None:
            status = get_status()
            GLib.idle_add(self._apply_status, status)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_status(self, status: OllamaStatus) -> bool:
        self._refresh_in_flight = False
        self._current_status = status

        if status.is_running:
            self._status_pill.set_text("● Activo")
            self._set_pill_class(self._status_pill, "pill-on")
            ram_text = format_bytes(status.ram_bytes) if status.ram_bytes > 0 else "Activa"
            self._ram_label.set_text(f"RAM en uso: {ram_text}")
            if status.loaded_models:
                names = ", ".join(
                    f"{m.name} ({format_bytes(m.size_bytes)})" for m in status.loaded_models
                )
                self._models_label.set_text(f"Modelos cargados: {names}")
            else:
                self._models_label.set_text("Modelos cargados: Ninguno en memoria")

            self._toggle_btn.set_label("Apagar Ollama")
            self._set_button_style(self._toggle_btn, destructive=True)
        else:
            self._status_pill.set_text("○ Apagado")
            self._set_pill_class(self._status_pill, "pill-off")
            self._ram_label.set_text("RAM en uso: 0 MB")
            self._models_label.set_text("Modelos cargados: Ninguno (servicio detenido)")

            self._toggle_btn.set_label("Iniciar Ollama")
            self._set_button_style(self._toggle_btn, suggested=True)

        if not status.service_installed:
            self._boot_pill.set_text("No instalado")
            self._set_pill_class(self._boot_pill, "pill-off")
            self._boot_btn.set_label("Servicio systemd no detectado")
            self._boot_btn.set_sensitive(False)
            self._toggle_btn.set_sensitive(status.is_running)
        else:
            if status.autostart_enabled:
                self._boot_pill.set_text("Activado")
                self._set_pill_class(self._boot_pill, "pill-warn")
                self._boot_desc.set_text(
                    "Ollama arranca automáticamente al encender el PC y consume RAM."
                )
                self._boot_btn.set_label("Desactivar inicio automático")
            else:
                self._boot_pill.set_text("Desactivado")
                self._set_pill_class(self._boot_pill, "pill-on")
                self._boot_desc.set_text(
                    "Ollama NO arranca solo. Solo funcionará cuando lo inicies aquí."
                )
                self._boot_btn.set_label("Activar inicio automático")
            self._boot_btn.set_sensitive(not self._busy)
            self._toggle_btn.set_sensitive(not self._busy)

        return False

    def _set_button_style(
        self,
        button: Gtk.Button,
        *,
        suggested: bool = False,
        destructive: bool = False,
    ) -> None:
        ctx = button.get_style_context()
        ctx.remove_class("suggested-action")
        ctx.remove_class("destructive-action")
        if suggested:
            ctx.add_class("suggested-action")
        elif destructive:
            ctx.add_class("destructive-action")

    def _run_action(self, fn: Callable[[], ActionResult], busy_msg: str) -> None:
        if self._busy:
            return
        self._busy = True
        self._toggle_btn.set_sensitive(False)
        self._boot_btn.set_sensitive(False)
        self._refresh_btn.set_sensitive(False)
        self._spinner.start()
        self._set_feedback(busy_msg, "muted")

        def worker() -> None:
            result = fn()
            status = get_status()
            GLib.idle_add(self._on_action_done, result, status)

        threading.Thread(target=worker, daemon=True).start()

    def _on_action_done(self, result: ActionResult, status: OllamaStatus) -> bool:
        self._busy = False
        self._spinner.stop()
        self._refresh_btn.set_sensitive(True)
        self._apply_status(status)

        if result.ok:
            self._set_feedback(result.message, "ok")
        elif result.cancelled:
            self._set_feedback(result.message, "muted")
        else:
            self._set_feedback(result.message, "err")
        return False

    def _on_toggle_clicked(self, _button: Gtk.Button) -> None:
        if self._current_status and self._current_status.is_running:
            self._run_action(stop_ollama, "Apagando Ollama...")
        else:
            self._run_action(start_ollama, "Iniciando Ollama...")

    def _on_boot_clicked(self, _button: Gtk.Button) -> None:
        if not self._current_status:
            return
        target = not self._current_status.autostart_enabled
        busy_msg = (
            "Activando inicio automático..." if target else "Desactivando inicio automático..."
        )
        self._run_action(lambda: set_autostart(target), busy_msg)

    def _on_about_clicked(self, _button: Gtk.Button) -> None:
        dialog = Gtk.AboutDialog(transient_for=self, modal=True)
        dialog.set_program_name(APP_TITLE)
        dialog.set_version(__version__)
        dialog.set_comments(
            "Enciende, apaga y controla el inicio automático de Ollama para ahorrar RAM."
        )
        dialog.set_website(GITHUB_REPO_URL)
        dialog.set_website_label(f"GitHub: {GITHUB_USER}/ollama-control")
        dialog.set_authors([f"{GITHUB_USER} ({GITHUB_PROFILE_URL})"])
        dialog.set_license_type(Gtk.License.MIT_X11)
        if ICON_PATH.exists():
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ICON_PATH), 64, 64, True)
                dialog.set_logo(pixbuf)
            except GLib.Error:
                pass
        dialog.run()
        dialog.destroy()


class OllamaControlApp(Gtk.Application):
    """GTK Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id="local.ollama.control")
        self._window: OllamaControlWindow | None = None

    def do_activate(self) -> None:
        if self._window is None:
            self._window = OllamaControlWindow(self)
        self._window.show_all()
        self._window.present()


def run_gui() -> int:
    """Launch the GTK3 GUI."""
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        raise RuntimeError("No hay servidor gráfico (DISPLAY/WAYLAND_DISPLAY) disponible.")
    app = OllamaControlApp()
    return app.run(None)
