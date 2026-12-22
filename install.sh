#!/usr/bin/env bash
# Instalador de Tomcat Control — https://github.com/Mbejutactico/tomcat-gui-linux
# Proyecto no oficial, sin relación con la Apache Software Foundation.
#
# Uso:
#   bash install.sh                    busca Tomcat automáticamente
#   bash install.sh /ruta/a/tomcat     registra esa instalación (se pueden pasar varias)
#
# Volver a ejecutarlo con otra ruta agrega esa instalación sin borrar las anteriores.
set -euo pipefail
shopt -s nullglob

REPO_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/tomcat-control"
CONF="$CONF_DIR/instances.conf"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
BIN_DIR="$HOME/.local/bin"
DATA_DIR="$HOME/.local/share/tomcat-control"
APP_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"

info()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
aviso() { printf '\033[1;33mAVISO:\033[0m %s\n' "$*"; }
error() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] && error "No ejecutes el instalador con sudo; se instala para tu usuario."
[[ -f "$REPO_DIR/tomcat_control.py" ]] || error "No encuentro tomcat_control.py junto a install.sh."
command -v python3 >/dev/null || error "Falta python3."
systemctl --user show-environment >/dev/null 2>&1 \
  || error "Tu sistema no tiene systemd de usuario disponible; Tomcat Control lo necesita."

# ------------------------------------------------------------ dependencias
instalar_paquete() {   # $1 = nombre "lógico": qt | rsvg
  if   command -v pacman  >/dev/null; then
    case "$1" in qt) sudo pacman -S --needed --noconfirm pyside6 ;; rsvg) sudo pacman -S --needed --noconfirm librsvg ;; esac
  elif command -v apt-get >/dev/null; then
    case "$1" in
      qt) sudo apt-get install -y python3-pyside6.qtwidgets python3-pyside6.qtgui python3-pyside6.qtcore \
                                  python3-pyside6.qtnetwork ;;
      rsvg) sudo apt-get install -y librsvg2-bin ;;
    esac
  elif command -v dnf     >/dev/null; then
    case "$1" in qt) sudo dnf install -y python3-pyside6 ;; rsvg) sudo dnf install -y librsvg2-tools ;; esac
  elif command -v zypper  >/dev/null; then
    case "$1" in qt) sudo zypper --non-interactive install python3-pyside6 ;;
                 rsvg) sudo zypper --non-interactive install rsvg-convert ;; esac
  else
    return 1
  fi
}

qt_ok() { "$1" -c "import PySide6.QtWidgets, PySide6.QtNetwork" 2>/dev/null; }

# El lanzador guarda la ruta completa del Python elegido: así funciona igual aunque en una
# terminal haya un venv, conda o pyenv con otro python3 primero en el PATH.
elegir_python() {
  local c
  for c in /usr/bin/python3 "$(command -v python3 || true)"; do
    [[ -n "$c" && -x "$c" ]] && qt_ok "$c" && { echo "$c"; return 0; }
  done
  return 1
}

PYTHON="$(elegir_python || true)"
if [[ -z "$PYTHON" ]]; then
  info "Instalando PySide6 (la interfaz de la app)..."
  instalar_paquete qt || true
  PYTHON="$(elegir_python || true)"
fi
if [[ -n "$PYTHON" && -d "$DATA_DIR/venv" ]]; then
  rm -rf "$DATA_DIR/venv"                     # ya no hace falta el entorno aparte
fi
if [[ -z "$PYTHON" ]]; then
  aviso "Tu distribución no trae PySide6; lo instalo en un entorno aparte (unos 85 MB, puede tardar)."
  mkdir -p "$DATA_DIR"
  "$(command -v /usr/bin/python3 || command -v python3)" -m venv "$DATA_DIR/venv" || error "No pude crear el entorno de Python (instala python3-venv)."
  "$DATA_DIR/venv/bin/pip" install --upgrade pip >/dev/null
  "$DATA_DIR/venv/bin/pip" install PySide6-Essentials || error "No pude instalar PySide6."
  PYTHON="$DATA_DIR/venv/bin/python"
fi
if ! command -v rsvg-convert >/dev/null; then
  info "Instalando rsvg-convert (para el ícono)..."
  instalar_paquete rsvg || aviso "No pude instalar rsvg-convert; la app usará un ícono genérico."
fi
command -v java >/dev/null || aviso "No encontré Java. Tomcat lo necesita (Tomcat 9: Java 8+, Tomcat 10/11: Java 11/17+)."

# ------------------------------------------------- buscar instalaciones
es_tomcat() { [[ -f "$1/bin/catalina.sh" && -f "$1/conf/server.xml" ]]; }

CANDIDATOS=()
if [[ $# -gt 0 ]]; then
  for d in "$@"; do
    d="$(readlink -f "$d")"
    es_tomcat "$d" || error "$d no parece una instalación de Tomcat (falta bin/catalina.sh)."
    CANDIDATOS+=("$d")
  done
else
  info "Buscando instalaciones de Tomcat..."
  for d in "$HOME"/apache-tomcat-* "$HOME"/tomcat* "$HOME"/*/apache-tomcat-* \
           /opt/apache-tomcat-* /opt/tomcat* /usr/local/apache-tomcat-* /usr/local/tomcat*; do
    [[ -d "$d" ]] && es_tomcat "$d" && CANDIDATOS+=("$(readlink -f "$d")")
  done
  # quitar duplicados
  mapfile -t CANDIDATOS < <(printf '%s\n' "${CANDIDATOS[@]}" | awk 'NF && !v[$0]++')

  [[ ${#CANDIDATOS[@]} -eq 0 ]] && error "No encontré Tomcat. Pásale la ruta: bash install.sh /ruta/a/apache-tomcat"

  if [[ ${#CANDIDATOS[@]} -gt 1 ]]; then
    echo "Encontré estas instalaciones:"
    for i in "${!CANDIDATOS[@]}"; do echo "  $((i+1))) ${CANDIDATOS[$i]}"; done
    read -rp "¿Cuáles registro? (números separados por espacio, Enter = todas): " resp || resp=""
    [[ -t 0 ]] || echo
    if [[ -n "$resp" ]]; then
      elegidos=()
      for n in $resp; do
        [[ "$n" =~ ^[0-9]+$ && $n -ge 1 && $n -le ${#CANDIDATOS[@]} ]] || error "Opción inválida: $n"
        elegidos+=("${CANDIDATOS[$((n-1))]}")
      done
      CANDIDATOS=("${elegidos[@]}")
    fi
  fi
fi

# ---------------------------------------- migrar la versión anterior (v1)
VIEJO_ACTIVO=""
if [[ -f "$UNIT_DIR/tomcat.service" ]] && grep -q "catalina.sh run" "$UNIT_DIR/tomcat.service"; then
  info "Encontré la versión anterior de Tomcat Control; la reemplazo."
  VIEJO_DIR=$(grep -oP '^Environment=CATALINA_HOME=\K.*' "$UNIT_DIR/tomcat.service" || true)
  if systemctl --user is-active --quiet tomcat.service; then VIEJO_ACTIVO="$VIEJO_DIR"; fi
  VIEJO_AUTO=""
  systemctl --user is-enabled --quiet tomcat.service 2>/dev/null && VIEJO_AUTO="$VIEJO_DIR"
  systemctl --user disable --now tomcat.service >/dev/null 2>&1 || true
  rm -f "$UNIT_DIR/tomcat.service"
  rm -f "$HOME/.local/share/icons/tomcat-control.svg"
fi

# ------------------------------------------------------ registrar cada una
mkdir -p "$CONF_DIR" "$UNIT_DIR" "$BIN_DIR" "$APP_DIR"
touch "$CONF"

id_de() {   # versión desde RELEASE-NOTES, si no el nombre de la carpeta
  local v
  v=$(grep -m1 -oP 'Apache Tomcat Version \K[0-9][0-9A-Za-z.\-]*' "$1/RELEASE-NOTES" 2>/dev/null || true)
  [[ -z "$v" ]] && v=$(basename "$1" | sed 's/^apache-tomcat-//')
  echo "$v" | tr -c 'A-Za-z0-9._\n-' '_'
}

for dir in "${CANDIDATOS[@]}"; do
  id=$(id_de "$dir")
  # si el id ya lo usa otra carpeta, agregarle un sufijo
  base="$id"; n=2
  while awk -F'\t' -v id="$id" -v d="$dir" '$1==id && $2!=d {f=1} END{exit !f}' "$CONF"; do
    id="${base}-$n"; n=$((n+1))
  done

  if [[ ! -w "$dir/logs" ]] || [[ ! -w "$dir/work" && -e "$dir/work" ]]; then
    aviso "No tienes permiso de escritura en $dir; Tomcat no podrá arrancar como tu usuario."
    aviso "Arréglalo con: sudo chown -R $USER: \"$dir\""
  fi

  chmod +x "$dir"/bin/*.sh 2>/dev/null || true

  cat > "$UNIT_DIR/tomcat-control-$id.service" <<EOF
[Unit]
Description=Apache Tomcat $id ($dir) — gestionado por Tomcat Control
After=network.target

[Service]
Type=simple
Environment=CATALINA_HOME=$dir
Environment=CATALINA_BASE=$dir
ExecStart=$dir/bin/catalina.sh run
SuccessExitStatus=143
Restart=on-failure
TimeoutStopSec=30

[Install]
WantedBy=default.target
EOF

  # actualizar el registro (una línea por carpeta)
  awk -F'\t' -v d="$dir" '$2!=d' "$CONF" > "$CONF.tmp" && mv "$CONF.tmp" "$CONF"
  printf '%s\t%s\n' "$id" "$dir" >> "$CONF"
  info "Registrado: Tomcat $id  ->  $dir"
done

systemctl --user daemon-reload

# ---------------------------------------------------- app, menú e ícono
mkdir -p "$DATA_DIR"
install -m 644 "$REPO_DIR/tomcat_control.py" "$DATA_DIR/tomcat_control.py"
cat > "$BIN_DIR/tomcat-control" <<EOF
#!/bin/sh
exec "$PYTHON" "$DATA_DIR/tomcat_control.py" "\$@"
EOF
chmod +x "$BIN_DIR/tomcat-control"

ICONO_SVG=""
while IFS=$'\t' read -r _id _dir; do
  [[ -f "$_dir/webapps/ROOT/tomcat.svg" ]] && { ICONO_SVG="$_dir/webapps/ROOT/tomcat.svg"; break; }
done < "$CONF"

ICONO_MENU="network-server"
if [[ -n "$ICONO_SVG" ]] && command -v rsvg-convert >/dev/null; then
  mkdir -p "$ICON_DIR"
  # PNG: algunos menús y bandejas GTK no dibujan bien este SVG
  rsvg-convert -w 256 -h 256 --keep-aspect-ratio "$ICONO_SVG" -o "$ICON_DIR/tomcat-control.png"
  rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/tomcat-control.svg"
  ICONO_MENU="tomcat-control"
else
  aviso "No pude preparar el logo de Tomcat (falta webapps/ROOT/tomcat.svg o rsvg-convert); uso un ícono genérico."
fi

cat > "$APP_DIR/tomcat-control.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Tomcat Control
Comment=Ver estado, iniciar y detener Apache Tomcat
Exec=$BIN_DIR/tomcat-control
Icon=$ICONO_MENU
Terminal=false
Categories=Development;
Keywords=tomcat;java;servidor;server;
EOF

update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
command -v kbuildsycoca5 >/dev/null && kbuildsycoca5 >/dev/null 2>&1 || true

# ------------------------- restaurar el estado de la versión anterior
restaurar() {   # $1 = carpeta, $2 = acción (start|enable)
  local _id _dir
  while IFS=$'\t' read -r _id _dir; do
    [[ "$_dir" == "$1" ]] && systemctl --user "$2" "tomcat-control-$_id.service" >/dev/null 2>&1 || true
  done < "$CONF"
}
[[ -n "${VIEJO_AUTO:-}" ]]  && restaurar "$VIEJO_AUTO" enable
[[ -n "$VIEJO_ACTIVO" ]]    && { info "Vuelvo a iniciar el Tomcat que estaba activo..."; restaurar "$VIEJO_ACTIVO" start; }

# -------------------------------------------------------------------- fin
echo
info "Listo."
echo "    App:      busca \"Tomcat Control\" en el menú de aplicaciones"
echo "    Al cerrarla con Tomcat activo, queda junto al reloj (bandeja del sistema)"
echo "    Terminal: tomcat-control [ID] start | stop | restart | status | logs"
echo "              tomcat-control [ID] apps | deploy ARCHIVO.war | undeploy NOMBRE | javaee"
echo "              tomcat-control list"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo
     aviso "$BIN_DIR no está en tu PATH; el comando tomcat-control no funcionará en la terminal."
     echo "    bash/zsh: agrega  export PATH=\"\$HOME/.local/bin:\$PATH\"  a ~/.bashrc o ~/.zshrc"
     echo "    fish:     fish_add_path ~/.local/bin" ;;
esac
