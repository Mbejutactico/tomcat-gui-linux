"""Prueba DE VERDAD en Windows, armada como la PC de destino:
  - Tomcat 9 instalado como servicio de Windows en C:\\servidores (como queda con el instalador .exe:
    sin los .bat) y
  - Tomcat 11 portable (el .zip descomprimido) en el Escritorio,
  - con JDK 17.
Busca los dos, los inicia y detiene, despliega apps (también una de Tomcat 9 en Tomcat 11, convertida),
las reemplaza y las manda a la papelera de reciclaje, cambia el inicio con Windows y da el permiso para
manejar el servicio sin pedir permiso de administrador.

INSTALA Y BORRA UN SERVICIO: es para máquinas de prueba (GitHub Actions). Por eso pide
--si-soy-una-maquina-de-prueba.

Uso:  python tests/integration_windows.py --si-soy-una-maquina-de-prueba [--exe RUTA\\tomcat-control.exe]
Necesita: Windows, permisos de administrador, Python con psutil, y JAVA_HOME_17_X64 (o --java CARPETA_JDK).
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import tomcat_control as tc                                # noqa: E402

for _s in (sys.stdout, sys.stderr):                         # los registros de GitHub son UTF-8
    _s.reconfigure(encoding="utf-8", errors="replace")

T9, T11, TOOL = "9.0.122", "11.0.30", "1.0.12"
SERVICIO = "Tomcat9"
MIRRORS = ("https://archive.apache.org/dist/tomcat", "https://dlcdn.apache.org/tomcat")
fallos = []


def ok(msg):
    print(f"  ok    {msg}", flush=True)


def mal(msg):
    print(f"  MAL   {msg}", flush=True)
    fallos.append(msg)


def check(cond, bien, detalle=""):
    ok(bien) if cond else mal(f"{bien}  ←  {detalle}")
    return cond


def paso(msg):
    print(f"\n== {msg}", flush=True)


def bajar(ruta, archivo, cache):
    """De archive.apache.org (o del CDN de Apache), verificando el SHA-512 que publica Apache."""
    dest = os.path.join(cache, archivo)
    for base in MIRRORS:
        try:
            if not os.path.exists(dest):
                urllib.request.urlretrieve(f"{base}/{ruta}/{archivo}", dest + ".part")
                os.replace(dest + ".part", dest)
            with urllib.request.urlopen(f"{base}/{ruta}/{archivo}.sha512", timeout=60) as r:
                esperado = r.read().decode().split()[0].lower()
            break
        except (OSError, urllib.error.URLError) as e:
            print(f"  (falló {base}: {e})")
    else:
        sys.exit(f"No pude bajar {archivo}")
    h = hashlib.sha512()
    with open(dest, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    if h.hexdigest() != esperado:
        os.remove(dest)
        sys.exit(f"SHA-512 de {archivo} NO coincide")
    print(f"  SHA-512 verificado: {archivo}")
    return dest


def descomprimir(zip_path, destino):
    """El .zip trae una carpeta apache-tomcat-X; queda como «destino»."""
    tmp = destino + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(tmp)
    (inner,) = os.listdir(tmp)
    shutil.rmtree(destino, ignore_errors=True)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    shutil.move(os.path.join(tmp, inner), destino)
    shutil.rmtree(tmp, ignore_errors=True)


def puertos(d, http, shut):
    p = os.path.join(d, "conf", "server.xml")
    x = open(p, encoding="utf-8").read()
    x = re.sub(r'(<Server\b[^>]*\bport=")\d+', r"\g<1>" + str(shut), x, count=1)
    x = re.sub(r'(<Connector\b[^>]*\bport=")\d+(?=[^>]*protocol="HTTP)', r"\g<1>" + str(http), x, count=1)
    open(p, "w", encoding="utf-8").write(x)


def http(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except OSError:
        return 0, ""


def responde(url, texto, segundos=60):
    body = ""
    for _ in range(segundos):
        code, body = http(url)
        if code == 200 and body == texto:
            return True, body
        time.sleep(1)
    return False, body


def no_responde(url, segundos=60):
    for _ in range(segundos):
        if http(url)[0] == 404:
            return True
        time.sleep(1)
    return False


def armar_war(nombre, paquete, api, texto, java, carpeta):
    src = os.path.join(carpeta, f"src-{nombre}")
    os.makedirs(os.path.join(src, "demo"), exist_ok=True)
    os.makedirs(os.path.join(src, "classes"), exist_ok=True)
    with open(os.path.join(src, "demo", "Hi.java"), "w", encoding="utf-8") as f:
        f.write(f"""package demo;
import {paquete}.servlet.http.*;
@{paquete}.servlet.annotation.WebServlet("/hi")
public class Hi extends HttpServlet {{
  protected void doGet(HttpServletRequest q, HttpServletResponse r) throws java.io.IOException {{
    r.setContentType("text/plain"); r.getWriter().print("{texto}");
  }}
}}
""")
    subprocess.run([os.path.join(java, "bin", "javac.exe"), "-nowarn", "--release", "11", "-cp", api, "-d",
                    os.path.join(src, "classes"), os.path.join(src, "demo", "Hi.java")], check=True)
    war = os.path.join(carpeta, f"{nombre}.war")
    with zipfile.ZipFile(war, "w") as z:
        z.write(os.path.join(src, "classes", "demo", "Hi.class"), "WEB-INF/classes/demo/Hi.class")
    return war


def papelera():
    """Nombres en la papelera de reciclaje (los ve el Explorador)."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(New-Object -ComObject Shell.Application).NameSpace(10).Items() | % { $_.Name }"],
                         capture_output=True, text=True, errors="replace").stdout
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--si-soy-una-maquina-de-prueba", dest="ok", action="store_true")
    ap.add_argument("--exe", help="probar el tomcat-control.exe armado en vez del .py")
    ap.add_argument("--java", default=os.environ.get("JAVA_HOME_17_X64"))
    ap.add_argument("--cache", default=os.path.join(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir(),
                                                    "tomcat-cache"))
    a = ap.parse_args()
    if not a.ok or sys.platform != "win32":
        sys.exit("Esta prueba instala un servicio de Windows: solo en una máquina de prueba (ver la ayuda).")
    if not a.java or not os.path.isfile(os.path.join(a.java, "bin", "javac.exe")):
        sys.exit("Falta el JDK 17 (JAVA_HOME_17_X64 o --java).")
    import psutil
    import winreg

    TC = [a.exe] if a.exe else [sys.executable, os.path.join(REPO, "tomcat_control.py")]
    work = tempfile.mkdtemp(prefix="tc-prueba-")
    env = dict(os.environ, TOMCAT_CONTROL_HOME=os.path.join(work, "cfg"), JAVA_HOME=a.java)
    env.pop("TOMCAT_CONTROL_TRASH", None)

    def tcc(*args, timeout=240):
        r = subprocess.run(TC + list(args), capture_output=True, encoding="utf-8", errors="replace", env=env,
                           timeout=timeout)
        out = (r.stdout + r.stderr).strip()
        print(f"    $ tomcat-control {' '.join(args)}  →  {r.returncode}\n" +
              "\n".join("      " + ln for ln in out.splitlines()[-12:]), flush=True)
        return r.returncode, out

    paso("Preparar: Tomcat 9 como servicio en C:\\servidores y Tomcat 11 portable en el Escritorio")
    os.makedirs(a.cache, exist_ok=True)
    z9 = bajar(f"tomcat-9/v{T9}/bin", f"apache-tomcat-{T9}-windows-x64.zip", a.cache)
    z11 = bajar(f"tomcat-11/v{T11}/bin", f"apache-tomcat-{T11}-windows-x64.zip", a.cache)
    tool = bajar(f"jakartaee-migration/v{TOOL}/binaries", f"jakartaee-migration-{TOOL}-shaded.jar", a.cache)
    d9 = r"C:\servidores\Tomcat 9.0"                                  # con espacio, como el instalador
    escritorio = tc.known_folder("Desktop")
    d11 = os.path.join(escritorio, f"apache-tomcat-{T11}")
    subprocess.run(["sc", "stop", SERVICIO], capture_output=True)
    subprocess.run(["sc", "delete", SERVICIO], capture_output=True)
    descomprimir(z9, d9)
    descomprimir(z11, d11)
    # como hace el instalador: que el servicio (LocalSystem o LocalService) pueda escribir logs, work y temp
    subprocess.run(["icacls", d9, "/grant", "*S-1-5-18:(OI)(CI)F", "*S-1-5-19:(OI)(CI)M", "/Q"], check=True)
    puertos(d11, 8081, 8006)
    inst_env = dict(os.environ, JAVA_HOME=a.java, CATALINA_HOME=d9, CATALINA_BASE=d9)
    r = subprocess.run(f'"{os.path.join(d9, "bin", "service.bat")}" install {SERVICIO}', shell=True, env=inst_env,
                       cwd=os.path.join(d9, "bin"), capture_output=True, text=True, errors="replace")
    print(r.stdout[-800:], r.stderr[-800:])
    if r.returncode != 0 or not tc.w_service_info(SERVICIO):
        sys.exit("No se pudo instalar el servicio de prueba")
    for f in os.listdir(os.path.join(d9, "bin")):                     # el instalador .exe no trae los .bat
        if f.lower().endswith(".bat"):
            os.remove(os.path.join(d9, "bin", f))
    print(f"  Servicio {SERVICIO}: {tc.w_service_info(SERVICIO)}  carpeta {d9}")
    print(f"  Portable: {d11}")

    try:
        paso("Buscar Tomcat en la PC")
        code, out = tcc("buscar", timeout=600)
        insts = {tc.norm_path(i["dir"]): i for i in _leer(env)}
        i9, i11 = insts.get(tc.norm_path(d9)), insts.get(tc.norm_path(d11))
        check(code == 0 and i9 and i9.get("service") == SERVICIO, "encuentra el servicio de C:\\servidores", out)
        check(i11 and not i11.get("service"), "encuentra el portable del Escritorio", out)
        if not (i9 and i11):
            return 1
        id9, id11 = i9["id"], i11["id"]
        check((id9, id11) == (T9, T11), "les pone la versión como nombre", f"{id9}, {id11}")
        code, out = tcc("list")
        check(code == 0 and "DETENIDO" in out and f"(servicio {SERVICIO})" in out, "list: los dos detenidos", out)

        paso("Iniciar el servicio (Tomcat 9) y el portable (Tomcat 11)")
        code, out = tcc(id9, "start")
        check(code == 0 and "iniciado en http://localhost:8080" in out, "inicia el servicio", out)
        check(http("http://localhost:8080/")[0] == 200, "Tomcat 9 responde en 8080")
        check(tc.w_service_info(SERVICIO)["status"] == "running", "Windows ve el servicio en marcha")
        code, out = tcc(id11, "start")
        check(code == 0 and "iniciado en http://localhost:8081" in out, "inicia el portable", out)
        check(http("http://localhost:8081/")[0] == 200, "Tomcat 11 responde en 8081")
        check(os.path.isfile(os.path.join(d11, "logs", "tomcat-control.log")), "guarda la salida en logs")
        code, out = tcc(id11, "start")
        check(code == 0 and "ya está en marcha" in out, "iniciar dos veces no rompe nada", out)
        code, out = tcc("list")
        check(out.count("ACTIVO") == 2, "list: los dos activos", out)
        pid11 = tc.w_java_pid({"dir": d11})
        info = tc.w_proc_info(pid11) if pid11 else None
        check(info and info["java"] == "17" and info["rss_mb"] > 20, "memoria y Java del portable", info)
        st9 = tc.w_status({"id": id9, "dir": d9, "service": SERVICIO})
        info9 = tc.w_proc_info(st9["pid"], {"service": SERVICIO}) if st9["pid"] else None
        check(info9 and info9["rss_mb"] > 20, "memoria del servicio", info9)

        paso("Aplicaciones")
        wars = os.path.join(work, "wars")
        os.makedirs(wars)
        api9, api11 = os.path.join(d9, "lib", "servlet-api.jar"), os.path.join(d11, "lib", "servlet-api.jar")
        nueva = armar_war("nueva", "jakarta", api11, "hola jakarta v1", a.java, wars)
        nueva2 = armar_war("nueva2", "jakarta", api11, "hola jakarta v2", a.java, wars)
        vieja = armar_war("vieja", "javax", api9, "hola javax", a.java, wars)
        code, out = tcc(id11, "deploy", nueva, "--nombre", "tienda")
        check(code == 0 and "Lista: http://localhost:8081/tienda" in out, "despliega en el portable y avisa", out)
        check(responde("http://localhost:8081/tienda/hi", "hola jakarta v1")[0], "la app responde")
        code, out = tcc(id11, "deploy", nueva2, "--nombre", "tienda")
        check(code != 0 and "--reemplazar" in out, "no pisa una app sin --reemplazar", out)
        antes = papelera()
        code, out = tcc(id11, "deploy", nueva2, "--nombre", "tienda", "--reemplazar")
        check(code == 0, "reemplaza", out)
        check(responde("http://localhost:8081/tienda/hi", "hola jakarta v2")[0], "responde la versión nueva")
        # Se cuentan: la papelera ya puede tener un «tienda.war» de una prueba anterior (mismo nombre)
        despues = papelera()
        cuantos = [sum(1 for n in lst if n.lower().startswith("tienda")) for lst in (antes, despues)]
        check(cuantos[1] == cuantos[0] + 1, "la versión anterior está en la papelera de reciclaje",
              f"antes {cuantos[0]}, después {cuantos[1]}: {despues}")
        code, out = tcc(id9, "deploy", vieja, "--nombre", "tienda")
        check(code == 0 and "Lista: http://localhost:8080/tienda" in out, "despliega en el servicio", out)
        check(responde("http://localhost:8080/tienda/hi", "hola javax")[0], "la app de Tomcat 9 responde")
        code, out = tcc(id9, "deploy", nueva, "--nombre", "otra")
        check(code != 0 and "jakarta" in out.lower(), "no deja poner una app de Tomcat 10+ en Tomcat 9", out)
        code, out = tcc(id11, "apps")
        check(code == 0 and "tienda" in out, "apps la lista", out)

        paso("App de Tomcat 9 (javax) en Tomcat 11")
        code, out = tcc(id11, "javaee", tool)
        check(code == 0 and os.path.isdir(os.path.join(d11, "webapps-javaee")), "prepara webapps-javaee", out)
        code, out = tcc(id11, "restart")
        check(code == 0, "reinicia el portable", out)
        code, out = tcc(id11, "deploy", vieja)
        check(code == 0 and "webapps-javaee" in out and "Lista" in out, "la convierte y avisa", out)
        check(responde("http://localhost:8081/vieja/hi", "hola javax")[0], "la app convertida responde")

        paso("Eliminar (a la papelera de reciclaje)")
        code, out = tcc(id11, "undeploy", "tienda")
        check(code == 0, "undeploy", out)
        check(no_responde("http://localhost:8081/tienda/hi"), "Tomcat la desactiva")
        check(not os.path.exists(os.path.join(d11, "webapps", "tienda.war")), "el WAR ya no está en webapps")
        code, out = tcc(id9, "undeploy", "tienda")
        check(code == 0 and no_responde("http://localhost:8080/tienda/hi"), "undeploy en el servicio", out)

        paso("Iniciar con Windows")
        code, out = tcc(id9, "enable")
        check(code == 0 and psutil.win_service_get(SERVICIO).start_type() == "automatic",
              "el servicio pasa a automático", out)
        code, out = tcc(id9, "disable")
        check(code == 0 and psutil.win_service_get(SERVICIO).start_type() == "manual", "y vuelve a manual", out)
        code, out = tcc(id11, "enable")
        val = tc._reg_value(winreg.HKEY_CURRENT_USER, tc.RUN_KEY, tc.RUN_PREFIX + id11)
        check(code == 0 and val and val.endswith(f"{id11} start"), "el portable se agrega al inicio de sesión", val)
        code, out = tcc(id11, "disable")
        check(code == 0 and tc._reg_value(winreg.HKEY_CURRENT_USER, tc.RUN_KEY, tc.RUN_PREFIX + id11) is None,
              "y se quita", out)

        paso("Permitir sin pedir permiso de administrador")
        code, out = tcc(id9, "permitir", timeout=900)
        sid = tc.current_sid()
        sd = subprocess.run(["sc", "sdshow", SERVICIO], capture_output=True, text=True, errors="replace").stdout
        ace = tc.service_ace(sid or "S-x")                  # el Administrador integrado aparece como «LA»
        print(f"    permiso esperado: {ace}")
        check(code == 0 and ace in sd, "da permiso sobre el servicio a este usuario",
              f"{out} | {sd.strip()}")
        trustee = ace.rsplit(";", 1)[1].rstrip(")")
        m = re.search(rf"\(A;;([A-Z]+);;;{re.escape(trustee)}\)", sd)
        check(m and not {"DC", "WD", "WO", "SD"} & {m.group(1)[i:i + 2] for i in range(0, len(m.group(1)), 2)},
              "sin permiso para cambiar ni borrar el servicio", sd.strip())
        acl = subprocess.run(["icacls", d9], capture_output=True, text=True, errors="replace").stdout
        yo = os.environ.get("USERNAME", "?").lower()
        check(code == 0 and any(yo in ln.lower() and "(OI)(CI)(M)" in ln for ln in acl.splitlines()),
              "y para escribir en su carpeta", acl[-600:])
        code, out = tcc(id9, "permitir", timeout=900)
        sd2 = subprocess.run(["sc", "sdshow", SERVICIO], capture_output=True, text=True, errors="replace").stdout
        check(code == 0 and sd2.count(ace) == 1, "permitir dos veces no lo duplica", sd2.strip())

        paso("Registros")
        code, out = tcc(id11, "logs")
        check(code == 0 and "catalina." in out and "tomcat-control.log" in out, "logs del portable", out[-300:])
        code, out = tcc(id9, "logs")
        check(code == 0 and "catalina." in out, "logs del servicio", out[-300:])

        paso("Detener")
        code, out = tcc(id11, "stop")
        check(code == 0 and tc.w_java_pid({"dir": d11}) is None and http("http://localhost:8081/")[0] == 0,
              "detiene el portable", out)
        code, out = tcc(id9, "stop")
        check(code == 0 and tc.w_service_info(SERVICIO)["status"] == "stopped", "detiene el servicio", out)
        code, out = tcc(id9, "stop")
        check(code == 0 and "ya estaba detenido" in out, "detener dos veces no rompe nada", out)
        code, out = tcc("list")
        check(out.count("DETENIDO") >= 2, "list: los dos detenidos", out)

        paso("Quitar de la lista")
        code, out = tcc("quitar", id11)
        check(code == 0 and os.path.isdir(d11), "lo quita sin borrar la carpeta", out)
        code, out = tcc("agregar", d11)
        check(code == 0 and "Agregado" in out, "y se vuelve a agregar a mano", out)
    finally:
        if fallos:
            for i in ("9", "11"):
                print(f"\n----- logs de Tomcat {i} -----")
                for d in (d9 if i == "9" else d11,):
                    print(tc.w_logs({"id": i, "dir": d}, 80))
        subprocess.run(["sc", "stop", SERVICIO], capture_output=True)
        p = tc.w_java_pid({"dir": d11})
        if p:
            try:
                psutil.Process(p).kill()
            except psutil.Error:
                pass
        time.sleep(3)
        subprocess.run(["sc", "delete", SERVICIO], capture_output=True)

    print()
    if fallos:
        print(f"FALLARON {len(fallos)}:")
        for f in fallos:
            print("  - " + f.splitlines()[0][:200])
        return 1
    print("Todo bien.")
    return 0


def _leer(env):
    conf = os.path.join(env["TOMCAT_CONTROL_HOME"], "instances.conf")
    tc.CONF = conf
    return tc.load_instances()


if __name__ == "__main__":
    sys.exit(main())
