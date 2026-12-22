#!/usr/bin/env bash
# Prueba con un Tomcat DE VERDAD: compila apps de prueba (javax y jakarta), las despliega con
# tomcat-control, comprueba que respondan por HTTP, las reemplaza, las convierte (Tomcat 10+), las
# manda a la papelera y prueba el despliegue con Tomcat apagado. Trabaja sobre una copia del Tomcat
# en una carpeta temporal: el original no se toca.
#
# Uso: tests/integration-tomcat.sh CARPETA_DE_TOMCAT [servlet-api.jar de javax] [herramienta.jar]
#   El segundo argumento hace falta en Tomcat 10+ para compilar la app vieja (javax). Sirve el
#   lib/servlet-api.jar de un Tomcat 9 o el javax.servlet-api-4.x.jar de Maven.
#   El tercero (jakartaee-migration-…-shaded.jar) solo hace falta si ese Tomcat no trae la herramienta.
set -uo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
SRC="${1:?Uso: $0 CARPETA_DE_TOMCAT [servlet-api.jar de javax]}"
JAVAX_API="${2:-}"
TOOL_ARG="${3:-}"
TC=(python3 "$REPO/tomcat_control.py")

TMP="$(mktemp -d)"
CAT="$TMP/tomcat"
fallos=0
ok()  { printf '  \033[32mok\033[0m   %s\n' "$*"; }
mal() { printf '  \033[31mMAL\033[0m  %s\n' "$*"; fallos=$((fallos + 1)); }
paso() { printf '\n== %s\n' "$*"; }
detener() {
  CATALINA_HOME="$CAT" CATALINA_BASE="$CAT" "$CAT/bin/shutdown.sh" >/dev/null 2>&1
  for _ in $(seq 30); do pgrep -f -- "-Dcatalina.base=$CAT( |$)" >/dev/null || return 0; sleep 1; done
  pkill -f -- "-Dcatalina.base=$CAT( |$)"; sleep 2
}
trap 'detener; rm -rf "$TMP"' EXIT

# Copia (siguiendo enlaces: si el original usa enlaces a carpetas del sistema, no se tocan)
cp -rL "$SRC" "$CAT" || { echo "No pude copiar $SRC"; exit 1; }
chmod +x "$CAT"/bin/*.sh
rm -rf "$CAT/webapps-javaee" "$CAT"/logs/* "$CAT"/work/* 2>/dev/null
mkdir -p "$CAT/logs" "$CAT/work" "$CAT/temp" "$CAT/webapps"

libre() { python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }
HTTP=$(libre); SHUT=$(libre)
python3 - "$CAT/conf/server.xml" "$HTTP" "$SHUT" <<'PY'
import re, sys
p, http, shut = sys.argv[1], sys.argv[2], sys.argv[3]
x = open(p).read()
x = re.sub(r'(<Server\b[^>]*\bport=")\d+', r'\g<1>' + shut, x, count=1)
x = re.sub(r'(<Connector\b[^>]*\bport=")\d+(?=[^>]*protocol="HTTP)', r'\g<1>' + http, x, count=1)
x = re.sub(r'<Connector\b[^>]*AJP[^>]*/>', '', x)
open(p, "w").write(x)
PY

export XDG_CONFIG_HOME="$TMP/cfg" XDG_DATA_HOME="$TMP/data" TOMCAT_CONTROL_TRASH=xdg
mkdir -p "$XDG_CONFIG_HOME/tomcat-control"
MAJOR=$(python3 -c "import sys; sys.path.insert(0,'$REPO'); import tomcat_control as t; print(t.tomcat_major({'id':'x','dir':'$CAT'}) or 0)")
ID="prueba-$MAJOR"
printf '%s\t%s\n' "$ID" "$CAT" > "$XDG_CONFIG_HOME/tomcat-control/instances.conf"
echo "Tomcat $MAJOR ($(sed -n 's/^server.info=//p' <(unzip -p "$CAT/lib/catalina.jar" org/apache/catalina/util/ServerInfo.properties)))  puerto $HTTP"
incluida=no
for j in "$CAT"/lib/*migration*.jar; do [[ -e "$j" ]] && incluida=$(basename "$j"); done
echo "Herramienta de migración incluida: $incluida"

# ---- Apps de prueba
WARS="$TMP/wars"
war() {   # war NOMBRE PAQUETE API.jar TEXTO
  local n=$1 pkg=$2 api=$3 txt=$4 d="$WARS/src-$1"
  mkdir -p "$d/WEB-INF/classes" "$d/java/demo"
  cat > "$d/java/demo/Hi.java" <<EOF
package demo;
import $pkg.servlet.http.*;
@$pkg.servlet.annotation.WebServlet("/hi")
public class Hi extends HttpServlet {
  protected void doGet(HttpServletRequest q, HttpServletResponse r) throws java.io.IOException {
    r.setContentType("text/plain"); r.getWriter().print("$txt");
  }
}
EOF
  javac -nowarn --release 11 -cp "$api" -d "$d/WEB-INF/classes" "$d/java/demo/Hi.java" 2>&1 | grep -v "^Picked up\|warning" >&2
  (cd "$d" && jar cf "$WARS/$n.war" WEB-INF) || { echo "No pude armar $n.war"; exit 1; }
}
mkdir -p "$WARS"
if [[ $MAJOR -ge 10 ]]; then
  war nueva jakarta "$CAT/lib/servlet-api.jar" "hola jakarta v1"
  war nueva2 jakarta "$CAT/lib/servlet-api.jar" "hola jakarta v2"
  [[ -n "$JAVAX_API" ]] && war vieja javax "$JAVAX_API" "hola javax convertida"
  PROPIA=nueva; PROPIA2=nueva2
else
  war vieja javax "$CAT/lib/servlet-api.jar" "hola javax v1"
  war vieja2 javax "$CAT/lib/servlet-api.jar" "hola javax v2"
  PROPIA=vieja; PROPIA2=vieja2
fi

iniciar() {
  CATALINA_HOME="$CAT" CATALINA_BASE="$CAT" "$CAT/bin/catalina.sh" start >/dev/null 2>&1
  for _ in $(seq 60); do curl -s -o /dev/null "http://localhost:$HTTP/" && return 0; sleep 1; done
  echo "Tomcat no arrancó:"; tail -40 "$CAT"/logs/catalina.out; exit 1
}
responde() {   # responde RUTA TEXTO [segundos]
  local body
  for _ in $(seq "${3:-30}"); do
    body=$(curl -s "http://localhost:$HTTP$1/hi")
    [[ "$body" == "$2" ]] && return 0
    sleep 1
  done
  echo "    (respondió: ${body:-nada})"; return 1
}
no_responde() {
  for _ in $(seq 40); do
    [[ "$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$HTTP$1/hi")" == 404 ]] && return 0
    sleep 1
  done
  return 1
}
txt_v1=$([[ $MAJOR -ge 10 ]] && echo "hola jakarta v1" || echo "hola javax v1")
txt_v2=$([[ $MAJOR -ge 10 ]] && echo "hola jakarta v2" || echo "hola javax v2")

paso "Con Tomcat encendido"
iniciar
out=$("${TC[@]}" "$ID" status); [[ "$out" == *MANUAL* ]] && ok "tomcat-control lo ve encendido" || mal "status: $out"

out=$("${TC[@]}" "$ID" deploy "$WARS/$PROPIA.war" --nombre tienda 2>&1); code=$?
if [[ $code -eq 0 && "$out" == *"Lista: http://localhost:$HTTP/tienda"* ]]; then ok "deploy espera y avisa: Lista"; else mal "deploy ($code): $out"; fi
responde /tienda "$txt_v1" && ok "la app responde" || mal "la app no responde"

out=$("${TC[@]}" "$ID" deploy "$WARS/$PROPIA2.war" --nombre tienda 2>&1); code=$?
[[ $code -ne 0 && "$out" == *"--reemplazar"* ]] && ok "sin --reemplazar no pisa la app" || mal "reemplazo sin permiso ($code): $out"
out=$("${TC[@]}" "$ID" deploy "$WARS/$PROPIA2.war" --nombre tienda --reemplazar 2>&1); code=$?
[[ $code -eq 0 ]] && ok "reemplazar" || mal "reemplazar ($code): $out"
responde /tienda "$txt_v2" && ok "responde la versión nueva" || mal "sigue la versión vieja"
if compgen -G "$XDG_DATA_HOME/Trash/files/tienda.war*" >/dev/null; then ok "la versión anterior está en la papelera"
else mal "la versión anterior no está en la papelera"; fi

out=$("${TC[@]}" "$ID" apps); [[ "$out" == *"tienda"*"/tienda"* ]] && ok "apps la lista" || mal "apps: $out"

if [[ $MAJOR -ge 10 ]]; then
  paso "App vieja (javax) en Tomcat $MAJOR"
  if [[ -z "$JAVAX_API" ]]; then
    mal "falta el servlet-api.jar de javax (segundo argumento) para probar la conversión"
  else
    TOOL=$(ls "$CAT"/lib/*migration*.jar 2>/dev/null | head -1)
    if [[ -n "$TOOL" ]]; then
      out=$("${TC[@]}" "$ID" deploy "$WARS/vieja.war" 2>&1); code=$?
      [[ $code -eq 0 && "$out" == *webapps-javaee* && "$out" == *Lista* ]] && ok "la detecta, la pone en webapps-javaee y Tomcat la convierte" || mal "deploy vieja ($code): $out"
      responde /vieja "hola javax convertida" && ok "la app convertida responde" || mal "la app convertida no responde"
      out=$("${TC[@]}" "$ID" apps); [[ "$out" == *"vieja"*"convertida desde Tomcat 9"* ]] && ok "apps la marca como convertida" || mal "apps: $out"
      out=$("${TC[@]}" "$ID" undeploy vieja 2>&1); code=$?
      [[ $code -eq 0 && "$out" == *"webapps-javaee/vieja.war"* ]] && ok "undeploy quita también el original" || mal "undeploy vieja ($code): $out"
      no_responde /vieja && ok "la app convertida dejó de responder" || mal "la app convertida sigue respondiendo"
      sleep 12   # un ciclo de Tomcat: no tiene que volver a convertirla
      [[ ! -e "$CAT/webapps/vieja.war" && ! -e "$CAT/webapps/vieja" ]] && ok "Tomcat no la revivió" || mal "Tomcat volvió a convertirla"
      mkdir -p "$TMP/guardada"; mv "$TOOL" "$TMP/guardada/"
      detener; iniciar
    fi
    paso "Sin la herramienta de migración"
    out=$("${TC[@]}" "$ID" deploy "$WARS/vieja.war" --nombre vieja2 2>&1); code=$?
    [[ $code -ne 0 && "$out" == *"Falta la herramienta"* ]] && ok "deploy no sigue y explica cómo instalarla" || mal "sin herramienta ($code): $out"
    [[ ! -e "$CAT/webapps-javaee/vieja2.war" ]] && ok "no copió nada" || mal "copió igual"
    REINSTALAR=""
    [[ -n "$TOOL" ]] && REINSTALAR="$TMP/guardada/$(basename "$TOOL")"
    [[ -z "$REINSTALAR" && -n "$TOOL_ARG" ]] && REINSTALAR="$TOOL_ARG"
    if [[ -z "$REINSTALAR" ]]; then
      mal "no se pudo probar la conversión: este Tomcat no trae la herramienta y no se pasó una (tercer argumento)"
    else
      out=$("${TC[@]}" "$ID" javaee "$REINSTALAR" 2>&1); code=$?
      [[ "$out" == *"Herramienta instalada"* && "$out" == *restart* ]] && ok "javaee instala la herramienta y pide reiniciar" || mal "javaee ($code): $out"
      detener; iniciar
      out=$("${TC[@]}" "$ID" deploy "$WARS/vieja.war" --nombre vieja2 2>&1); code=$?
      [[ $code -eq 0 ]] && responde /vieja2 "hola javax convertida" && ok "con la herramienta reinstalada, convierte" || mal "tras reinstalar ($code): $out"
    fi
  fi
else
  paso "App nueva (jakarta) en Tomcat 9"
  # Tomcat 9 no trae la API jakarta para compilarla: basta un .class que la mencione
  python3 - "$WARS/moderna.war" <<'PY'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as z:
    z.writestr("WEB-INF/classes/demo/Hi.class", b"\xca\xfe\xba\xbejakarta/servlet/http/HttpServlet\x01")
PY
  out=$("${TC[@]}" "$ID" deploy "$WARS/moderna.war" 2>&1); code=$?
  [[ $code -ne 0 && "$out" == *"--forzar"* ]] && ok "avisa que no va a funcionar y pide --forzar" || mal "jakarta en 9 ($code): $out"
  [[ ! -e "$CAT/webapps/moderna.war" ]] && ok "no copió nada" || mal "copió igual"
  out=$("${TC[@]}" "$ID" javaee 2>&1); code=$?
  [[ $code -ne 0 && "$out" == *"desde Tomcat 10"* ]] && ok "javaee explica que es de Tomcat 10+" || mal "javaee en 9 ($code): $out"
fi

paso "Eliminar con Tomcat encendido"
out=$("${TC[@]}" "$ID" undeploy tienda 2>&1); code=$?
[[ $code -eq 0 ]] && ok "undeploy" || mal "undeploy ($code): $out"
no_responde /tienda && ok "dejó de responder" || mal "sigue respondiendo"
[[ ! -e "$CAT/webapps/tienda" && ! -e "$CAT/webapps/tienda.war" ]] && ok "no quedó nada en webapps" || mal "quedó algo en webapps: $(ls "$CAT/webapps")"
out=$("${TC[@]}" "$ID" undeploy no-existe 2>&1); [[ $? -ne 0 && "$out" == *"No hay ninguna app"* ]] && ok "app inexistente: mensaje claro" || mal "inexistente: $out"

paso "Con Tomcat apagado"
detener
out=$("${TC[@]}" "$ID" deploy "$WARS/$PROPIA.war" --nombre apagado 2>&1); code=$?
[[ $code -eq 0 && "$out" == *"detenido"* ]] && ok "deploy avisa que se despliega al iniciar" || mal "apagado ($code): $out"
iniciar
responde /apagado "$txt_v1" && ok "al iniciar Tomcat, la app responde" || mal "no responde tras iniciar"
detener
out=$("${TC[@]}" "$ID" deploy "$WARS/$PROPIA2.war" --nombre apagado --reemplazar 2>&1) || mal "reemplazo apagado: $out"
iniciar
responde /apagado "$txt_v2" && ok "reemplazada con Tomcat apagado: responde la nueva" || mal "con Tomcat apagado quedó la vieja"
detener
out=$("${TC[@]}" "$ID" undeploy apagado 2>&1) || mal "undeploy apagado: $out"
[[ ! -e "$CAT/webapps/apagado" && ! -e "$CAT/webapps/apagado.war" ]] && ok "eliminada con Tomcat apagado" || mal "quedó: $(ls "$CAT/webapps")"

echo
if [[ $fallos -ne 0 ]]; then echo "$fallos fallos."; exit 1; fi
echo "Todo bien con Tomcat $MAJOR."
