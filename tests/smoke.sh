#!/usr/bin/env bash
# Prueba de arranque: con un Tomcat de mentira registrado, Tomcat Control responde --version,
# lista la instalación por terminal y abre la ventana en la bandeja sin caerse (sin pantalla).
# Uso: tests/smoke.sh [comando]   (por defecto: python3 tomcat_control.py)
set -uo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
if [[ $# -gt 0 ]]; then CMD=("$@"); else CMD=(python3 "$REPO/tomcat_control.py"); fi
EXPECTED="$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' "$REPO/tomcat_control.py")"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/tomcat/bin" "$TMP/tomcat/conf" "$TMP/tomcat/webapps/ROOT" "$TMP/tomcat/logs" "$TMP/cfg/tomcat-control"
printf '<Server port="8005"><Service><Connector port="8081" protocol="HTTP/1.1"/></Service></Server>\n' \
  > "$TMP/tomcat/conf/server.xml"
printf '9.0.99\t%s\n' "$TMP/tomcat" > "$TMP/cfg/tomcat-control/instances.conf"
XDG_CONFIG_HOME="$TMP/cfg"
export QT_QPA_PLATFORM=offscreen XDG_CONFIG_HOME

out="$("${CMD[@]}" --version)" || { echo "FALLA: --version terminó con error"; exit 1; }
[[ "$out" == "Tomcat Control $EXPECTED" ]] || { echo "FALLA: --version dijo '$out'"; exit 1; }
echo "OK   --version: $out"

out="$("${CMD[@]}" list)" || { echo "FALLA: 'list' terminó con error: $out"; exit 1; }
[[ "$out" == *"9.0.99"*"puerto 8081"* ]] || { echo "FALLA: 'list' no muestra la instalación: $out"; exit 1; }
echo "OK   list: $out"

log="$TMP/gui.log"
timeout 8 "${CMD[@]}" --tray >"$log" 2>&1
code=$?
if [[ $code -ne 124 ]]; then
  echo "FALLA: la app se cerró sola (código $code) en vez de seguir abierta:"; cat "$log"; exit 1
fi
if grep -q "Traceback" "$log"; then echo "FALLA: error de Python al arrancar:"; cat "$log"; exit 1; fi
echo "OK   abre la interfaz y sigue abierta (8 s) sin errores"
