#!/usr/bin/env bash
# Desinstalador de Tomcat Control — https://github.com/Mbejutactico/tomcat-gui-linux
#
# Uso:
#   bash uninstall.sh                  quita Tomcat Control por completo
#   bash uninstall.sh /ruta/a/tomcat   solo deja de gestionar esa instalación
#
# Nunca borra Tomcat ni tus aplicaciones: solo los archivos de Tomcat Control.
set -uo pipefail

CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/tomcat-control"
CONF="$CONF_DIR/instances.conf"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

info() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }

quitar_servicio() {   # $1 = id
  systemctl --user disable --now "tomcat-control-$1.service" >/dev/null 2>&1
  rm -f "$UNIT_DIR/tomcat-control-$1.service"
  info "Quitado el servicio de Tomcat $1 (Tomcat se detuvo si estaba activo)."
}

if [[ $# -gt 0 ]]; then
  dir="$(readlink -f "$1")"
  [[ -f "$CONF" ]] || { echo "No hay instalaciones registradas."; exit 1; }
  id=$(awk -F'\t' -v d="$dir" '$2==d {print $1}' "$CONF")
  [[ -n "$id" ]] || { echo "$dir no está registrada en Tomcat Control."; exit 1; }
  quitar_servicio "$id"
  awk -F'\t' -v d="$dir" '$2!=d' "$CONF" > "$CONF.tmp" && mv "$CONF.tmp" "$CONF"
  systemctl --user daemon-reload
  info "Listo. Las demás instalaciones siguen registradas."
  exit 0
fi

if [[ -f "$CONF" ]]; then
  while IFS=$'\t' read -r id _dir; do
    [[ -n "$id" ]] && quitar_servicio "$id"
  done < "$CONF"
fi

# servicio de la versión anterior (v1), si quedó
if [[ -f "$UNIT_DIR/tomcat.service" ]] && grep -q "catalina.sh run" "$UNIT_DIR/tomcat.service"; then
  systemctl --user disable --now tomcat.service >/dev/null 2>&1
  rm -f "$UNIT_DIR/tomcat.service"
fi

systemctl --user daemon-reload

pkill -f "tomcat-control/tomcat_control.py" 2>/dev/null   # cierra la app si está en la bandeja
rm -f  "$HOME/.local/bin/tomcat-control"
rm -rf "$HOME/.local/share/tomcat-control"
rm -f  "$HOME/.local/share/applications/tomcat-control.desktop"
rm -f  "$HOME/.local/share/icons/hicolor/256x256/apps/tomcat-control.png"
rm -f  "$HOME/.local/share/icons/hicolor/scalable/apps/tomcat-control.svg"
rm -f  "$HOME/.local/share/icons/tomcat-control.svg"
rm -rf "$CONF_DIR"

update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1
command -v kbuildsycoca5 >/dev/null && kbuildsycoca5 >/dev/null 2>&1

info "Tomcat Control desinstalado. Tus instalaciones de Tomcat no se tocaron."
