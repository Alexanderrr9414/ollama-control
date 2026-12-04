#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
BIN_DIR="${HOME}/.local/bin"

EXEC_PATH="${PROJECT_DIR}/main.py"
ICON_DEST="${ICON_DIR}/ollama-control.svg"
DESKTOP_DEST="${APP_DIR}/ollama-control.desktop"
POLKIT_SRC="${PROJECT_DIR}/assets/50-ollama-control.rules"
POLKIT_DEST="/etc/polkit-1/rules.d/50-ollama-control.rules"

AUTO_YES=false
SKIP_POLKIT=false

for arg in "$@"; do
  case "$arg" in
    --yes|-y) AUTO_YES=true ;;
    --no-polkit) SKIP_POLKIT=true ;;
    --help|-h)
      echo "Uso: ./install.sh [--yes] [--no-polkit]"
      exit 0
      ;;
    *)
      echo "Opción desconocida: $arg" >&2
      exit 1
      ;;
  esac
done

ask_yes_no() {
  local prompt="$1"
  if [[ "$AUTO_YES" == true ]]; then
    return 0
  fi
  read -r -p "${prompt} [S/n]: " reply
  reply="${reply:-S}"
  [[ "$reply" =~ ^[sSyY]$ ]]
}

chmod +x "${EXEC_PATH}"

mkdir -p "${APP_DIR}" "${ICON_DIR}" "${BIN_DIR}"
cp "${PROJECT_DIR}/assets/ollama-control.svg" "${ICON_DEST}"

sed \
  -e "s|@EXEC_PATH@|${EXEC_PATH}|g" \
  -e "s|@ICON_PATH@|ollama-control|g" \
  "${PROJECT_DIR}/assets/ollama-control.desktop.in" > "${DESKTOP_DEST}"
chmod 644 "${DESKTOP_DEST}"

ln -sf "${EXEC_PATH}" "${BIN_DIR}/ollama-control"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "✓ App instalada en el menú: ${DESKTOP_DEST}"
echo "✓ Comando disponible en: ${BIN_DIR}/ollama-control"

if command -v systemctl >/dev/null 2>&1; then
  enabled_state="$(systemctl is-enabled ollama 2>/dev/null || true)"
  active_state="$(systemctl is-active ollama 2>/dev/null || true)"

  if [[ "$enabled_state" == "enabled" || "$active_state" == "active" ]]; then
    echo ""
    echo "Se detectó que ollama.service está: enabled=${enabled_state:-no}, active=${active_state:-no}."
    if ask_yes_no "¿Desactivar el inicio automático y apagar Ollama ahora?"; then
      sudo systemctl disable --now ollama
      echo "✓ Inicio automático desactivado y Ollama apagado."
    fi
  fi
fi

if [[ "$SKIP_POLKIT" == false && -d /etc/polkit-1/rules.d ]]; then
  echo ""
  if ask_yes_no "¿Permitir encender/apagar Ollama desde la app sin pedir contraseña cada vez?"; then
    sudo install -m 0644 "${POLKIT_SRC}" "${POLKIT_DEST}"
    echo "✓ Regla Polkit instalada en ${POLKIT_DEST}"
  fi
fi

echo ""
echo "¡Listo! Ya puedes buscar 'Ollama Control' en el menú de aplicaciones."
