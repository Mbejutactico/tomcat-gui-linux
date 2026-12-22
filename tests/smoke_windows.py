"""Prueba lo que se entrega para Windows, como lo usaría alguien: el instalador (instalar sin preguntas,
accesos directos, abrir la ventana, desinstalar) y el .zip portable (guarda todo junto al .exe).
Uso (en Windows, después de windows\\build.py):  python tests/smoke_windows.py dist"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
import tomcat_control as tc                                # noqa: E402

for _s in (sys.stdout, sys.stderr):                         # los registros de GitHub son UTF-8
    _s.reconfigure(encoding="utf-8", errors="replace")

fallos = []


def check(cond, msg, detalle=""):
    print(("  ok    " if cond else "  MAL   ") + msg + ("" if cond else f"  ←  {detalle}"), flush=True)
    if not cond:
        fallos.append(msg)
    return cond


def fake_tomcat(base):
    import io
    d = os.path.join(base, "apache-tomcat-9.0.99")
    for sub in ("bin", "conf", "lib", "webapps", "logs"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    with open(os.path.join(d, "conf", "server.xml"), "w") as f:
        f.write('<Server port="8005"><Service><Connector port="8099" protocol="HTTP/1.1"/></Service></Server>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("org/apache/catalina/util/ServerInfo.properties", "server.info=Apache Tomcat/9.0.99\n")
    with open(os.path.join(d, "lib", "catalina.jar"), "wb") as f:
        f.write(buf.getvalue())
    return d


def ventana(exe, cfg, segundos=8):
    """Abre la ventana (sin pantalla), la deja andar unos segundos y se cierra sola. ¿Sin errores?"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", TOMCAT_CONTROL_QUIT_AFTER=str(segundos * 1000))
    if cfg:
        env["TOMCAT_CONTROL_HOME"] = cfg
    t = time.monotonic()
    try:
        code = subprocess.run([exe], env=env, timeout=segundos + 60).returncode
    except subprocess.TimeoutExpired:
        return False, "no se cerró (¿un cuadro de error de Python?)"
    log = os.path.join(cfg or "", "error.log")
    errores = open(log, encoding="utf-8").read() if cfg and os.path.exists(log) else ""
    return code == 0 and not errores and time.monotonic() - t >= segundos - 1, f"código {code}\n{errores}"


def main():
    dist = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "dist")
    v = tc.APP_VERSION
    setup = os.path.join(dist, f"TomcatControl-{v}-Setup.exe")
    portable = os.path.join(dist, f"TomcatControl-{v}-portable.zip")
    tmp = tempfile.mkdtemp(prefix="tc-smoke-")
    cfg = os.path.join(tmp, "cfg")
    os.makedirs(cfg)
    with open(os.path.join(cfg, "instances.conf"), "w", encoding="utf-8") as f:
        f.write(f"9.0.99\t{fake_tomcat(tmp)}\n")

    print("== Instalador")
    destino = os.path.join(tmp, "instalado")
    code = subprocess.run([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                           f"/DIR={destino}", "/TASKS=desktopicon"], timeout=300).returncode
    gui, cli = os.path.join(destino, "TomcatControl.exe"), os.path.join(destino, "tomcat-control.exe")
    check(code == 0 and os.path.isfile(gui) and os.path.isfile(cli), "instala sin preguntas", f"código {code}")
    out = subprocess.run([cli, "--version"], capture_output=True, encoding="utf-8").stdout.strip()
    check(out == f"Tomcat Control {v}", "tomcat-control.exe --version", out)
    out = subprocess.run([cli, "list"], capture_output=True, encoding="utf-8", errors="replace",
                         env=dict(os.environ, TOMCAT_CONTROL_HOME=cfg)).stdout
    check("9.0.99" in out and "DETENIDO" in out, "tomcat-control.exe list", out)
    menu = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "Tomcat Control.lnk")
    check(os.path.isfile(menu), "acceso en el menú Inicio", menu)
    check(os.path.isfile(os.path.join(tc.known_folder("Desktop"), "Tomcat Control.lnk")), "acceso en el Escritorio")
    ok, detalle = ventana(gui, cfg)
    check(ok, "la ventana abre y se cierra sin errores", detalle)
    vacia = os.path.join(tmp, "cfg-vacia")
    ok, detalle = ventana(gui, vacia)
    check(ok and os.path.isfile(os.path.join(vacia, "instances.conf")),
          "la primera vez busca los Tomcat sola y guarda la lista", detalle)

    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, tc.RUN_KEY) as k:     # «iniciar con Windows» de un portable
        winreg.SetValueEx(k, tc.RUN_PREFIX + "prueba", 0, winreg.REG_SZ, f'"{gui}" prueba start')
    unins = glob.glob(os.path.join(destino, "unins*.exe"))
    check(len(unins) == 1, "trae desinstalador")
    subprocess.run([unins[0], "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300)
    for _ in range(90):                                    # el desinstalador sigue desde una copia temporal
        if not os.path.exists(gui):
            break
        time.sleep(1)
    check(not os.path.exists(gui) and not os.path.exists(menu), "desinstala (programa y accesos)")
    check(tc._reg_value(winreg.HKEY_CURRENT_USER, tc.RUN_KEY, tc.RUN_PREFIX + "prueba") is None,
          "y quita los inicios automáticos que había activado")

    print("== Portable")
    carpeta = os.path.join(tmp, "portable")
    with zipfile.ZipFile(portable) as z:
        z.extractall(carpeta)
    (raiz,) = os.listdir(carpeta)
    raiz = os.path.join(carpeta, raiz)
    check(os.path.isfile(os.path.join(raiz, "portable.txt")), "trae portable.txt")
    env = {k: v for k, v in os.environ.items() if k != "TOMCAT_CONTROL_HOME"}
    out = subprocess.run([os.path.join(raiz, "tomcat-control.exe"), "buscar"], capture_output=True, encoding="utf-8",
                         errors="replace", env=env, timeout=600)
    check(os.path.isfile(os.path.join(raiz, "datos", "instances.conf")), "guarda la configuración junto al .exe",
          out.stdout + out.stderr)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["TOMCAT_CONTROL_QUIT_AFTER"] = "6000"
    code = subprocess.run([os.path.join(raiz, "TomcatControl.exe")], env=env, timeout=120).returncode
    check(code == 0 and not os.path.exists(os.path.join(raiz, "datos", "error.log")),
          "la ventana portable abre sin errores", f"código {code}")
    check(os.path.isfile(os.path.join(raiz, "datos", "ajustes.ini")), "y guarda sus ajustes junto al .exe")

    shutil.rmtree(tmp, ignore_errors=True)
    print()
    if fallos:
        print(f"FALLARON {len(fallos)}: " + "; ".join(fallos))
        return 1
    print("Todo bien.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
