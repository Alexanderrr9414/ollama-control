#!/usr/bin/env bash
set -euo pipefail

APP_DEST="${HOME}/.local/share/applications/ollama-control.desktop"
ICON_DEST="${HOME}/.local/share/icons/hicolor/scalable/apps/ollama-control.svg"
BIN_DEST="${HOME}/.local/bin/ollama-control"
POLKIT_DEST="/etc/polkit-1/rules.d/50-ollama-control.rules"

rm -f "${APP_DEST}" "${ICON_DEST}" "${BIN_DEST}"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${HOME}/.local/share/applications" >/dev/null 2>&1 || true
fi

if [[ -f "${POLKIT_DEST}" ]]; then
  echo "Eliminando regla Polkit (${POLKIT_DEST})..."
  sudo rm -f "${POLKIT_DEST}"
fi

echo "✓ Ollama Control desinstalado del menú."
