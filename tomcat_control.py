#!/usr/bin/env python3
"""
Tomcat Control — ver el estado, iniciar y detener Apache Tomcat en Linux y en Windows 10/11.
Proyecto no oficial, sin relación con la Apache Software Foundation.
https://github.com/Mbejutactico/tomcat-gui-linux

Uso en terminal:
  tomcat-control                         abre la ventana
  tomcat-control --tray                  arranca directo en la bandeja
  tomcat-control --version               muestra la versión
  tomcat-control list                    lista las instalaciones registradas
  tomcat-control [ID] start|stop|restart|status|logs|enable|disable
  tomcat-control [ID] apps               lista las aplicaciones
  tomcat-control [ID] deploy ARCHIVO.war [--nombre N] [--reemplazar] [--sin-convertir] [--forzar] [--sin-esperar]
  tomcat-control [ID] undeploy NOMBRE    manda una aplicación a la papelera
  tomcat-control [ID] javaee [HERRAMIENTA.jar]   prepara webapps-javaee (Tomcat 10+) y su herramienta
Solo en Windows:
  tomcat-control buscar                  busca Tomcat en la PC (servicios y carpetas) y los registra
  tomcat-control agregar CARPETA         registra un Tomcat a mano
  tomcat-control quitar ID               lo saca de la lista (no borra nada)
  tomcat-control [ID] permitir           (servicio) iniciar y detener sin pedir permiso de administrador
"""
import os
import re
import subprocess
import sys
import time

NCPU = os.cpu_count() or 1
WINDOWS = sys.platform == "win32"
FROZEN = bool(getattr(sys, "frozen", False))            # armado con PyInstaller (.exe)

APP_NAME = "Tomcat Control"
APP_VERSION = "2.3.1"
APP_URL = "https://github.com/Mbejutactico/tomcat-gui-linux"


def data_dir():
    """Dónde guarda su configuración. En Windows: %APPDATA%\\Tomcat Control, o la carpeta «datos» junto
    al .exe en la versión portable (la que trae portable.txt)."""
    if os.environ.get("TOMCAT_CONTROL_HOME"):
        return os.environ["TOMCAT_CONTROL_HOME"]
    if WINDOWS:
        if FROZEN and os.path.exists(os.path.join(os.path.dirname(sys.executable), "portable.txt")):
            return os.path.join(os.path.dirname(sys.executable), "datos")
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "tomcat-control")


CONF = os.path.join(data_dir(), "instances.conf")
if WINDOWS:
    import getpass
    SERVER_NAME = "tomcat-control-" + re.sub(r"[^A-Za-z0-9_.-]", "_", getpass.getuser())
    CLK_TCK = 100
else:
    SERVER_NAME = f"tomcat-control-{os.getuid()}"
    CLK_TCK = os.sysconf("SC_CLK_TCK")
NO_WINDOW = 0x08000000 if WINDOWS else 0                   # CREATE_NO_WINDOW: sin ventana negra de consola


# ==================================================================================
#  Lógica (sin interfaz): la usan la ventana y los comandos de terminal
# ==================================================================================
def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def load_instances():
    out = []
    try:
        for line in open(CONF, encoding="utf-8", errors="replace"):
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) in (2, 3) and parts[0] and parts[1] and not parts[0].startswith("#"):
                inst = {"id": parts[0], "dir": parts[1]}
                if len(parts) == 3 and parts[2]:
                    inst["service"] = parts[2]          # Windows: Tomcat instalado como servicio
                out.append(inst)
    except OSError:
        pass
    return out


def unit(inst):
    return f"tomcat-control-{inst['id']}.service"


_PORT = {}      # carpeta -> (server.xml ya leído, puerto): se vuelve a buscar solo si el archivo cambió


def port_of(inst):
    """Puerto del primer conector HTTP de server.xml (ignora los comentarios y AJP)."""
    xml = _server_xml(inst)
    hit = _PORT.get(inst["dir"])
    if hit and hit[0] is xml:
        return hit[1]
    port = 8080
    for tag in re.findall(r"<Connector\b[^>]*>", xml, flags=re.S):
        proto = re.search(r'protocol="([^"]*)"', tag)
        if proto and "AJP" in proto.group(1).upper():
            continue
        found = re.search(r'port="(\d+)"', tag)
        if found:
            port = int(found.group(1))
            break
    _PORT[inst["dir"]] = (xml, port)
    return port


def proc_listening(port):
    """¿Algún programa escucha en ese puerto TCP? Según /proc/net; None si no se puede leer."""
    want, read = b":%04X" % port, False
    for path in ("/proc/net/tcp6", "/proc/net/tcp"):       # Java escucha en tcp6 (también para IPv4)
        try:
            with open(path, "rb", buffering=4096) as fh:
                fh.readline()                              # los títulos
                for line in fh:                            # se para al encontrarlo: los que escuchan van primero
                    f = line.split(None, 4)
                    if len(f) > 3 and f[3] == b"0A" and f[1].endswith(want):         # 0A = LISTEN
                        return True
        except OSError:
            continue
        read = True
    return False if read else None


def listening(port):
    if WINDOWS:
        return w_listening(port)
    # Lo mismo que «ss -ltn sport = :PUERTO», pero sin ejecutar un programa cada 2 segundos
    found = proc_listening(port)
    if found is not None:
        return found
    code, out = run(["ss", "-ltnH", f"sport = :{port}"])
    return code == 0 and bool(out)


def manual_pid(inst):
    if WINDOWS:
        return w_java_pid(inst)
    # "--": el patrón empieza con "-D" y pgrep lo tomaría como una opción
    code, out = run(["pgrep", "-f", "--", f"-Dcatalina\\.base={re.escape(inst['dir'])}( |$)"])
    return int(out.split()[0]) if code == 0 and out else None


def status(inst):
    """Estado de una instalación: active | starting | manual | failed | stopped (+ pid, port)."""
    if WINDOWS:
        return w_status(inst)
    port = port_of(inst)
    code, out = run(["systemctl", "--user", "show", unit(inst), "-p", "ActiveState", "-p", "MainPID", "--value"])
    lines = (out.splitlines() + ["", ""])[:2] if code == 0 else ["", ""]
    state, pid = lines[0], int(lines[1]) if lines[1].isdigit() and lines[1] != "0" else None
    if state in ("active", "activating", "reloading"):
        return {"state": "active" if listening(port) else "starting", "pid": pid, "port": port}
    if state == "deactivating":
        return {"state": "stopping", "pid": pid, "port": port}
    mpid = manual_pid(inst)
    if mpid:
        return {"state": "manual", "pid": mpid, "port": port}
    return {"state": "failed" if state == "failed" else "stopped", "pid": None, "port": port}


def is_running(st):
    return st["state"] in ("active", "starting", "manual")


_ENABLED = {}   # servicio -> (huella de sus archivos, habilitado, cuándo se preguntó)


def _enabled_print(inst):
    """Lo que cambia cuando se habilita o deshabilita el servicio: la carpeta de servicios del usuario, el
    enlace en default.target.wants y el propio servicio."""
    d = unit_dir()
    out = []
    for path in (d, os.path.join(d, "default.target.wants"), os.path.join(d, "default.target.wants", unit(inst)),
                 unit_path(inst)):
        try:
            st = os.lstat(path)
            out.append((st.st_mtime_ns, st.st_ino, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def enabled(inst):
    if WINDOWS:
        return w_enabled(inst)
    # Se le pregunta a systemd solo si cambió algo de eso (o cada 30 s, por las dudas): antes, cada 2 s
    key, fp = unit(inst), _enabled_print(inst)
    hit = _ENABLED.get(key)
    if hit and hit[0] == fp and time.monotonic() - hit[2] < 30:
        return hit[1]
    code, answer = run(["systemctl", "--user", "is-enabled", unit(inst)])
    on = code == 0
    if answer:          # «enabled», «disabled»…; si systemd no contestó, no se guarda: se pregunta de nuevo en 2 s
        _ENABLED[key] = (fp, on, time.monotonic())
    else:
        _ENABLED.pop(key, None)
    return on


def set_enabled(inst, on):
    """Iniciar (o no) este Tomcat al encender la PC. Devuelve (ok, mensaje)."""
    if WINDOWS:
        return w_set_enabled(inst, on)
    code, _ = run(["systemctl", "--user", "enable" if on else "disable", unit(inst)])
    _ENABLED.pop(unit(inst), None)                       # la próxima vez se pregunta de nuevo
    return code == 0, ""


def start(inst, wait=False):
    if WINDOWS:
        return w_start(inst, wait)
    st = status(inst)
    if st["state"] == "manual":
        stop(inst)
        time.sleep(3)
    elif st["state"] == "stopped" and listening(st["port"]):
        return False, f"El puerto {st['port']} ya está en uso por otro programa (¿otro Tomcat?)."
    subprocess.Popen(["systemctl", "--user", "start", unit(inst)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    if not wait:
        return True, ""
    for _ in range(60):
        time.sleep(1)
        if listening(st["port"]):
            return True, f"Tomcat {inst['id']} iniciado en http://localhost:{st['port']}"
    return False, f"Tomcat {inst['id']} no respondió en el puerto {st['port']}. Revisa los logs."


def stop(inst, wait=False):
    if WINDOWS:
        return w_stop(inst, wait)
    st = status(inst)
    if st["state"] == "manual":
        subprocess.Popen([os.path.join(inst["dir"], "bin", "shutdown.sh")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        cmd = ["systemctl", "--user", "stop", unit(inst)]
        if wait:
            run(cmd, timeout=60)
        else:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True, f"Tomcat {inst['id']} detenido."


def restart(inst, wait=False):
    stop(inst, wait=True)
    return start(inst, wait=wait)


def logs(inst, lines=300):
    if WINDOWS:
        return w_logs(inst, lines)
    out = run(["journalctl", "--user", "-u", unit(inst), "-n", str(lines), "--no-pager", "-o", "short-iso"])[1]
    cat = os.path.join(inst["dir"], "logs", "catalina.out")
    if os.path.exists(cat):
        try:
            tail = open(cat, encoding="utf-8", errors="replace").read().splitlines()[-100:]
            out += f"\n\n===== {cat} =====\n" + "\n".join(tail)
        except OSError:
            pass
    return out or "(Todavía no hay registros)"


# ==================================================================================
#  Aplicaciones (WAR): listar, desplegar, eliminar
# ==================================================================================
BUILTIN_APPS = ("ROOT", "manager", "host-manager", "docs", "examples")
TOOL_URL = "https://tomcat.apache.org/download-migration.cgi"
TOOL_CLASS = "org/apache/tomcat/jakartaee/Migration.class"
PART = ".tomcat-control.part"           # archivo a medio copiar: Tomcat no despliega lo que no termina en .war


_XML = {}       # ruta -> (texto leído, texto sin comentarios)


def _server_xml(inst):
    """server.xml sin comentarios. Se lee siempre (es barato); se vuelve a procesar solo si el texto cambió."""
    path = os.path.join(inst["dir"], "conf", "server.xml")
    try:
        raw = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        _XML.pop(path, None)
        return ""
    hit = _XML.get(path)
    if hit and hit[0] == raw:
        return hit[1]
    clean = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    _XML[path] = (raw, clean)
    return clean


def _attr(tag, name):
    m = re.search(r'\b' + re.escape(name) + r'\s*=\s*"([^"]*)"', tag)
    return m.group(1) if m else None


def _resolve(inst, path):
    path = path.replace("${catalina.base}", inst["dir"]).replace("${catalina.home}", inst["dir"])
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(inst["dir"], path))


_HOST = {}      # carpeta -> (server.xml ya leído, resultado)


def host_config(inst):
    """Carpetas y opciones del Host por defecto de server.xml (con los valores por defecto de Tomcat)."""
    xml = _server_xml(inst)
    hit = _HOST.get(inst["dir"])
    if hit and hit[0] is xml:
        return dict(hit[1])
    result = _host_config(inst, xml)
    _HOST[inst["dir"]] = (xml, result)
    return dict(result)


def _host_config(inst, xml):
    engine = re.search(r"<Engine\b[^>]*>", xml)
    engine_name = (_attr(engine.group(0), "name") if engine else None) or "Catalina"
    default_host = (_attr(engine.group(0), "defaultHost") if engine else None) or "localhost"
    hosts = re.findall(r"<Host\b[^>]*>", xml, flags=re.S)
    tag = next((h for h in hosts if _attr(h, "name") == default_host), hosts[0] if hosts else "")
    host_name = _attr(tag, "name") or default_host

    def flag(name):
        return (_attr(tag, name) or "true").strip().lower() == "true"
    return {
        "app_base": _resolve(inst, _attr(tag, "appBase") or "webapps"),
        "legacy_base": _resolve(inst, _attr(tag, "legacyAppBase") or "webapps-javaee"),
        "config_base": os.path.join(inst["dir"], "conf", engine_name, host_name),
        "work": os.path.join(inst["dir"], "work", engine_name, host_name),
        "auto_deploy": flag("autoDeploy"),
    }


_MAJOR = {}


def tomcat_major(inst):
    """Versión principal (9, 10, 11…): de lib/catalina.jar; si no se puede leer, del nombre (ID)."""
    import zipfile
    jar = os.path.join(inst["dir"], "lib", "catalina.jar")
    try:
        key = (jar, os.path.getmtime(jar))
    except OSError:
        key = None
    if key and key in _MAJOR:
        return _MAJOR[key]
    major = None
    if key:
        try:
            with zipfile.ZipFile(jar) as z:
                props = z.read("org/apache/catalina/util/ServerInfo.properties").decode("latin-1")
            m = re.search(r"^server\.number\s*=\s*(\d+)\.", props, flags=re.M)
            major = int(m.group(1)) if m else None
        except (OSError, KeyError, zipfile.BadZipFile, ValueError):
            major = None
        _MAJOR[key] = major
    if major is None:
        m = re.match(r"(\d+)\.", inst["id"])
        major = int(m.group(1)) if m else None
    return major


def supports_legacy(inst):
    """Tomcat 10 o más nuevo convierte solo las apps de Java EE (javax) puestas en webapps-javaee."""
    major = tomcat_major(inst)
    return major is not None and major >= 10


def context_path(name):
    """Dirección de una app según el nombre de su archivo: ROOT → /, a#b → /a/b, app##2 → /app."""
    base = name.split("##")[0]
    return "/" if base == "ROOT" else "/" + base.replace("#", "/")


_NAME_RE = re.compile(r"^[A-Za-z0-9_~-][A-Za-z0-9._~-]*(#[A-Za-z0-9._~-]+)*(##[A-Za-z0-9._-]+)?$")


def valid_app_name(name):
    return bool(name) and len(name) <= 200 and bool(_NAME_RE.match(name)) and ".." not in name


def name_for(path):
    """Nombre sugerido para un WAR: su nombre de archivo sin .war, con los caracteres raros cambiados."""
    stem = os.path.basename(path)
    if stem.lower().endswith(".war"):
        stem = stem[:-4]
    stem = re.sub(r"[^A-Za-z0-9._~#-]+", "-", stem).strip("-.") or "app"
    return stem if valid_app_name(stem) else re.sub(r"[#.]+", "-", stem).strip("-") or "app"


def apps(inst):
    """Apps de esta instalación: [{name, path, war, dir, legacy, xml, builtin}]: las tuyas primero."""
    hc = host_config(inst)
    found = {}

    def add(name, key):
        if name and not name.startswith(".") and not name.endswith(PART):
            found.setdefault(name, {"war": False, "dir": False, "legacy": False, "xml": False})[key] = True

    for base, legacy in ((hc["app_base"], False), (hc["legacy_base"], True)):
        try:
            entries = os.listdir(base)
        except OSError:
            continue
        for n in entries:
            full = os.path.join(base, n)
            if n.lower().endswith(".war") and os.path.isfile(full):
                add(n[:-4], "legacy" if legacy else "war")
            elif os.path.isdir(full) and not legacy:
                add(n, "dir")
            elif os.path.isdir(full) and legacy:
                add(n, "legacy")
    try:
        for n in os.listdir(hc["config_base"]):
            if n.endswith(".xml"):
                add(n[:-4], "xml")
    except OSError:
        pass
    out = []
    for name, info in found.items():
        info.update(name=name, path=context_path(name), builtin=name.split("##")[0] in BUILTIN_APPS)
        out.append(info)
    return sorted(out, key=lambda a: (a["builtin"], a["path"], a["name"]))   # las de Tomcat al final


def webapps(inst):
    return sorted(a["name"] for a in apps(inst))


# ---- ¿Es una app de Tomcat 9 (javax) o de Tomcat 10+ (jakarta)?
# Solo cuentan los paquetes de Java EE que trae Tomcat (servlet, JSP, EL, WebSocket, JASPIC);
# javax.sql, javax.crypto, javax.swing… son de Java y no cambian.
_EE_RE = re.compile(rb"(javax|jakarta)[./](?:servlet|el|websocket|security[./]auth[./]message)[./]")
_TEXT = (".jsp", ".jspf", ".jspx", ".tag", ".tagx", ".tld", ".xml")
MAX_ENTRY = 64 * 1024 * 1024


def _scan(data):
    """"javax" si aparece alguna referencia a javax.servlet (y afines), si no "jakarta" si aparece, o None."""
    found = None
    for m in _EE_RE.finditer(data):
        if m.group(1) == b"javax":
            return "javax"
        found = "jakarta"
    return found


def war_kind(path):
    """Mira dentro del WAR qué API de servlets usa.
    Devuelve (tipo, archivo que lo delata): tipo es "javax" (Tomcat 9 o anterior), "jakarta" (Tomcat 10+),
    "neutral" (no usa servlets propios: sirve en cualquiera) o "invalid" (no es un .war)."""
    import io
    import zipfile
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile, ValueError):
        return "invalid", ""
    with z:
        infos = [i for i in z.infolist() if not i.is_dir() and i.file_size <= MAX_ENTRY]
        own = [i for i in infos if i.filename.startswith("WEB-INF/classes/") and i.filename.endswith(".class")
               or i.filename.lower().endswith(_TEXT) and not i.filename.startswith("WEB-INF/lib/")]
        libs = [i for i in infos if i.filename.startswith("WEB-INF/lib/") and i.filename.lower().endswith(".jar")]
        try:
            for info in own:                    # primero el código de la propia app
                kind = _scan(z.read(info))
                if kind:
                    return kind, info.filename
            seen = {}
            for info in libs:                   # después sus bibliotecas
                try:
                    inner = zipfile.ZipFile(io.BytesIO(z.read(info)))
                except (zipfile.BadZipFile, ValueError):
                    continue
                with inner:
                    for i in inner.infolist():
                        if i.filename.endswith(".class") and i.file_size <= MAX_ENTRY:
                            kind = _scan(inner.read(i))
                            if kind == "javax":
                                return "javax", info.filename
                            if kind:
                                seen.setdefault(kind, info.filename)
                                break
            if "jakarta" in seen:
                return "jakarta", seen["jakarta"]
        except (OSError, zipfile.BadZipFile, RuntimeError, EOFError, ValueError):
            return "invalid", ""
    return "neutral", ""


# ---- Herramienta de migración (convierte javax → jakarta al desplegar desde webapps-javaee)
def is_migration_jar(path):
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            z.getinfo(TOOL_CLASS)
        return True
    except (OSError, KeyError, zipfile.BadZipFile, ValueError):
        return False


_TOOL = {}      # carpeta lib -> (los .jar candidatos con tamaño y fecha, resultado, cuándo se revisó)


def migration_tool(inst):
    """Ruta del .jar de la herramienta de migración en lib/, o None si falta."""
    lib = os.path.join(inst["dir"], "lib")
    try:
        names = sorted(os.listdir(lib))
    except OSError:
        return None
    candidates = []
    for n in names:
        if n.endswith(".jar") and "migration" in n.lower():
            try:
                st = os.stat(os.path.join(lib, n))
                candidates.append((n, st.st_size, st.st_mtime_ns, st.st_ino))
            except OSError:
                pass
    # Abrir el .jar (es un zip) cada 2 s cuesta: se revisa de nuevo solo si cambió algún candidato
    key = tuple(candidates)
    hit = _TOOL.get(lib)
    if hit and hit[0] == key and time.monotonic() - hit[2] < 60:
        return hit[1]
    result = None
    for n, *_ in candidates:
        if is_migration_jar(os.path.join(lib, n)):
            result = os.path.join(lib, n)
            break
    _TOOL[lib] = (key, result, time.monotonic())
    return result


def tool_candidates(skip_dir=None):
    """Copias de la herramienta ya presentes en la PC: otras instalaciones registradas o el paquete del sistema."""
    out = []
    for inst in load_instances():
        if inst["dir"] != skip_dir:
            jar = migration_tool(inst)
            if jar:
                out.append((f"Tomcat {inst['id']}", jar))
    import glob
    for pat in ("/usr/share/java/jakartaee-migration*.jar", "/usr/share/tomcat-jakartaee-migration/lib/*.jar"):
        for jar in sorted(glob.glob(pat)):
            if is_migration_jar(jar) and not any(os.path.realpath(j) == os.path.realpath(jar) for _, j in out):
                out.append(("el sistema", jar))
    return out


def install_migration_tool(inst, jar):
    """Copia la herramienta a lib/ de esta instalación. Tomcat la carga al reiniciarse."""
    import shutil
    if not is_migration_jar(jar):
        return False, "Ese archivo no es la herramienta de migración de Apache (jakartaee-migration-…-shaded.jar)."
    lib = os.path.join(inst["dir"], "lib")
    dest = os.path.join(lib, os.path.basename(jar) if "migration" in os.path.basename(jar).lower()
                        else "jakartaee-migration-shaded.jar")
    try:
        tmp = dest + PART
        shutil.copyfile(jar, tmp)
        os.replace(tmp, dest)
    except OSError as e:
        return False, f"No pude copiarla a {lib}: {e.strerror or e}"
    _TOOL.pop(lib, None)                                 # la próxima vez se revisa de nuevo
    return True, dest


def ensure_legacy_dir(inst):
    d = host_config(inst)["legacy_base"]
    try:
        os.makedirs(d, exist_ok=True)
        return True, d
    except OSError as e:
        return False, f"No pude crear {d}: {e.strerror or e}"


# ---- Papelera
def trash(path):
    """Mueve un archivo o carpeta a la papelera (nunca lo borra). Usa gio si está; si no, la papelera de
    freedesktop.org en ~/.local/share/Trash. Lanza OSError si no se pudo."""
    import shutil
    import urllib.parse
    if not os.path.lexists(path):
        return
    if WINDOWS and os.environ.get("TOMCAT_CONTROL_TRASH") != "xdg":
        return w_recycle(path)
    if os.environ.get("TOMCAT_CONTROL_TRASH") != "xdg" and shutil.which("gio"):
        try:
            if subprocess.run(["gio", "trash", "--", path], capture_output=True, timeout=60).returncode == 0 \
                    and not os.path.lexists(path):
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    files, info = os.path.join(data, "Trash", "files"), os.path.join(data, "Trash", "info")
    os.makedirs(files, exist_ok=True)
    os.makedirs(info, exist_ok=True)
    base, n = os.path.basename(path.rstrip("/" + os.sep)), 1
    name = base
    while True:
        try:
            fd = os.open(os.path.join(info, name + ".trashinfo"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            n += 1
            name = f"{base}.{n}"
    with os.fdopen(fd, "w") as f:
        f.write("[Trash Info]\nPath=" + urllib.parse.quote(os.path.abspath(path)) +
                "\nDeletionDate=" + time.strftime("%Y-%m-%dT%H:%M:%S") + "\n")
    try:
        shutil.move(path, os.path.join(files, name))
    except OSError:
        os.unlink(os.path.join(info, name + ".trashinfo"))
        raise


# ---- Desplegar y eliminar
def app_files(inst, name):
    """Lo que forma una app en disco, en el orden en que hay que quitarlo para que Tomcat no la reviva:
    primero el original de webapps-javaee (si no, la vuelve a convertir), luego su descriptor y su WAR."""
    hc = host_config(inst)
    return {
        "legacy": [p for p in (os.path.join(hc["legacy_base"], name + ".war"), os.path.join(hc["legacy_base"], name))
                   if os.path.lexists(p)],
        "xml": [p for p in (os.path.join(hc["config_base"], name + ".xml"),) if os.path.lexists(p)],
        "war": [p for p in (os.path.join(hc["app_base"], name + ".war"),) if os.path.lexists(p)],
        "dir": [p for p in (os.path.join(hc["app_base"], name),) if os.path.lexists(p)],
        "work": [p for p in (os.path.join(hc["work"], name),) if os.path.lexists(p)],
    }


def _from_war(dir_path):
    """¿La carpeta la desplegó Tomcat desde un WAR? (Tomcat deja META-INF/war-tracker)."""
    return os.path.exists(os.path.join(dir_path, "META-INF", "war-tracker"))


def deploy(inst, src, name=None, legacy=False, replace=False):
    """Copia un WAR a webapps (o a webapps-javaee para que Tomcat 10+ lo convierta).
    Devuelve (ok, mensaje, datos). Si ya existe una app con ese nombre, la anterior va a la papelera."""
    import shutil
    name = name or name_for(src)
    if not valid_app_name(name):
        return False, f"«{name}» no sirve como nombre: usa letras, números, punto, guion o guion bajo.", {}
    if not os.path.isfile(src):
        return False, f"No encuentro el archivo {src}.", {}
    if legacy and not supports_legacy(inst):
        return False, "Este Tomcat no convierte apps viejas: eso existe desde Tomcat 10.", {}
    hc = host_config(inst)
    base = hc["legacy_base"] if legacy else hc["app_base"]
    dest = os.path.join(base, name + ".war")
    try:
        same = os.path.exists(dest) and os.path.samefile(src, dest)
    except OSError:
        same = False
    if same:
        return False, "Ese archivo ya es el que usa Tomcat: elige el WAR nuevo desde otra carpeta.", {}
    files = app_files(inst, name)
    exists = any(files[k] for k in ("legacy", "xml", "war", "dir"))
    if exists and not replace:
        return False, f"Ya hay una app en {context_path(name)}.", {"exists": True}
    tmp = os.path.join(base, f".{name}.war{PART}")
    replaced = []
    try:
        os.makedirs(base, exist_ok=True)
        shutil.copyfile(src, tmp)                  # sin conservar la fecha: Tomcat ve que cambió
        if exists:
            # Lo anterior va a la papelera. La carpeta que Tomcat desplegó desde un WAR la limpia él solo.
            stale = files["legacy"] + files["xml"] + files["war"] + [d for d in files["dir"] if not _from_war(d)]
            for p in stale:
                trash(p)
                replaced.append(p)
        os.replace(tmp, dest)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False, f"No pude copiar el WAR: {e.strerror or e}{perm_hint(e, inst)}", {}
    return True, dest, {"name": name, "path": context_path(name), "war": dest, "legacy": legacy,
                        "replaced": replaced, "converted": os.path.join(hc["app_base"], name + ".war")}


def undeploy(inst, name, running):
    """Manda una app a la papelera. Con Tomcat encendido se quitan los archivos de origen y Tomcat la
    desactiva y borra su carpeta desplegada; con Tomcat apagado se quita todo.
    Devuelve (lista de lo movido, carpeta que Tomcat va a limpiar o None)."""
    files = app_files(inst, name)
    moved = []
    for key in ("legacy", "xml", "war"):
        for p in files[key]:
            trash(p)
            moved.append(p)
    pending = None
    for d in files["dir"]:
        if running and _from_war(d) and files["war"]:
            pending = d                             # Tomcat la borra al desactivar la app
        else:
            trash(d)
            moved.append(d)
    if not running:
        for w in files["work"]:
            try:
                trash(w)
                moved.append(w)
            except OSError:
                pass                                # solo es caché de JSP compiladas
    return moved, pending


# ---- Seguimiento del despliegue en el registro de Tomcat
_SEVERE = {"SEVERE", "GRAVE", "SCHWERWIEGEND", "SÉVÈRE", "重大", "严重", "심각", "SERIOUS"}
_LINE = re.compile(r"^\S+ \S+ (\S+) \[([^\]]*)\] (\S+) (.*)$")


def catalina_log(inst):
    """El registro más reciente de Tomcat (logs/catalina.AAAA-MM-DD.log)."""
    import glob
    files = glob.glob(os.path.join(inst["dir"], "logs", "catalina.*.log"))
    return max(files, key=os.path.getmtime) if files else None


def log_mark(inst):
    """Dónde termina hoy el registro: desde ahí se mira qué pasa con un despliegue nuevo."""
    f = catalina_log(inst)
    try:
        return (f, os.path.getsize(f)) if f else (None, 0)
    except OSError:
        return (None, 0)


def read_log_since(inst, mark):
    f, off = mark
    cur = catalina_log(inst)
    out = ""
    for path, start in ((f, off), (cur, 0)) if cur and cur != f else ((cur, off),):
        if not path:
            continue
        try:
            with open(path, "rb") as fh:
                fh.seek(start)
                out += fh.read().decode("utf-8", errors="replace")
        except OSError:
            pass
    return out


def _path_in(path, msg):
    """¿Aparece [ruta] en el mensaje? En Windows sin importar mayúsculas ni el tipo de barra."""
    if WINDOWS:
        return f"[{path}]".replace("/", "\\").lower() in msg.replace("/", "\\").lower()
    return f"[{path}]" in msg


def deploy_progress(text, war, ctx, legacy=False):
    """Interpreta el registro desde que se copió el WAR (sirve con Tomcat en cualquier idioma: se fija en
    las clases que escriben cada línea y en la ruta del WAR, no en el texto traducido).
    Devuelve "waiting", "deploying", "ok", "failed" o "migration-failed"."""
    state, thread, failed = "waiting", None, False
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        level, th, src, msg = m.groups()
        if legacy and src.endswith("HostConfig.migrateLegacyApp") and state == "waiting":
            return "migration-failed"
        if src.endswith("HostConfig.deployWAR") and _path_in(war, msg):
            if state == "waiting":
                state, thread, failed = "deploying", th, False
            else:
                return "failed" if failed else "ok"
            continue
        if state == "deploying" and th == thread:
            if level.upper() in _SEVERE or (src.endswith("StandardContext.startInternal") and f"[{ctx}]" in msg):
                failed = True
    return state


_BOOT = None


def proc_info(pid, inst=None):
    """Memoria (MB), tiempo de CPU (s), segundos encendido y versión de Java del proceso."""
    global _BOOT
    if WINDOWS:
        return w_proc_info(pid, inst)
    try:
        if _BOOT is None:
            _BOOT = next(float(line.split()[1]) for line in open("/proc/stat") if line.startswith("btime"))
        rss = next(int(line.split()[1]) for line in open(f"/proc/{pid}/status") if line.startswith("VmRSS"))
        fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        cpu = (int(fields[11]) + int(fields[12])) / CLK_TCK
        up = time.time() - (_BOOT + int(fields[19]) / CLK_TCK)
    except (OSError, StopIteration, ValueError, IndexError):
        return None
    java = ""
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
        m = re.search(r"(?:java|jdk|jre)-?(\d+)", exe)
        java = m.group(1) if m else ""
    except OSError:
        pass
    return {"rss_mb": rss / 1024, "cpu_s": cpu, "uptime": up, "java": java}


def java_version():
    if WINDOWS:
        homes = java_homes()
        return str(homes[0][0]) if homes else ""
    try:
        out = subprocess.run(["java", "-version"], capture_output=True, text=True, timeout=10).stderr
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out)
    if not m:
        return ""
    return m.group(2) if m.group(1) == "1" else m.group(1)      # "1.8" -> 8


def cpu_percent(cpu_before, cpu_now, seconds, ncpu=NCPU):
    """% del procesador completo (como el monitor del sistema), no por núcleo: entre 0 y 100."""
    if seconds <= 0:
        return 0.0
    return min(100.0, max(0.0, (cpu_now - cpu_before) / seconds * 100 / max(1, ncpu)))


def cpu_text(pct):
    return f"{pct:.1f} %".replace(".", ",")


def human_time(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec} s"
    m, h, d = sec // 60, sec // 3600, sec // 86400
    if d:
        return f"{d} d {h % 24} h"
    if h:
        return f"{h} h {m % 60} min"
    return f"{m} min"


# ==================================================================================
#  Windows: servicios, Tomcat portable, Java, papelera de reciclaje y permisos
# ==================================================================================
ERROR_ACCESS_DENIED = 5
ERROR_CANCELLED = 1223            # la persona dijo «No» en el aviso de permiso (UAC)
ERROR_TIMEOUT = 1460
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_PREFIX = "Tomcat Control - "
ADMIN_HWND = 0                    # ventana dueña del aviso de UAC (la pone la interfaz)
ELEVATIONS = 0                    # cuántas veces se pidió permiso de administrador
_SVC_RE = re.compile(r"^[A-Za-z0-9_.\- ]{1,80}$")
_SID_RE = re.compile(r"^S-1-\d+(?:-\d+)+$")
_SVC_BIN = re.compile(r'^\s*"?(.+?)\\bin\\(?:tomcat\d*|prunsrv)\.exe"?(?:\s|$)', re.I)
SERVICE_ACE = "CCLCRPWPLORC"      # consultar, iniciar, detener y ver el estado; nunca cambiar el servicio
JAVA_VENDORS = ("Java", "Eclipse Adoptium", "Eclipse Foundation", "AdoptOpenJDK", "Microsoft", "Zulu",
                "Amazon Corretto", "BellSoft", "Semeru", "OpenJDK", "RedHat", "ojdkbuild")
SCAN_SKIP = {"windows", "program files", "program files (x86)", "programdata", "users", "appdata",
             "node_modules", "system volume information", "recovery", "perflogs", "msocache", "intel",
             "amd", "nvidia", "onedrivetemp", "windows.old", "$windows.~bt", "$windows.~ws"}


def norm_path(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(p)))


def short_path(p):
    """Ruta para mostrar: en Linux con ~ en vez de la carpeta personal; en Windows completa."""
    if WINDOWS:
        return p
    home = os.path.expanduser("~")
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


def downloads_dir():
    if WINDOWS:
        d = known_folder("Downloads")
        if d and os.path.isdir(d):
            return d
    for name in ("Descargas", "Downloads"):
        d = os.path.join(os.path.expanduser("~"), name)
        if os.path.isdir(d):
            return d
    return os.path.expanduser("~")


def perm_hint(e, inst=None):
    """Qué hacer cuando Windows no deja escribir en la carpeta de Tomcat."""
    if WINDOWS and isinstance(e, PermissionError):
        return ("\n\nTu usuario no puede escribir en esa carpeta. En Tomcat Control: menú ⋯ → "
                "«Permitir sin pedir permiso de administrador» (lo pide una sola vez).")
    return ""


def sysdir():
    return os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32")


def win_error(code):
    """Texto del error de Windows (en el idioma de Windows) con su número."""
    try:
        import ctypes
        txt = ctypes.FormatError(code).strip()
    except (AttributeError, OSError, ValueError):
        txt = ""
    return f"{txt} (código {code})" if txt else f"código {code}"


def _psutil():
    import psutil
    return psutil


def w_listening(port):
    """¿Hay algo escuchando en ese puerto? (sin conectarse: mira la tabla de conexiones de Windows)."""
    try:
        psutil = _psutil()
        return any(c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port
                   for c in psutil.net_connections(kind="tcp"))
    except Exception:
        pass
    import socket
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.3):
                return True
        except OSError:
            continue
    return False


def w_java_pid(inst):
    """PID del java.exe que corre esta carpeta (con startup.bat, a mano o desde Tomcat Control)."""
    want = norm_path(inst["dir"])
    try:
        procs = list(_psutil().process_iter(["name"]))
    except Exception:
        return None
    for p in procs:
        if (p.info.get("name") or "").lower() not in ("java.exe", "javaw.exe"):
            continue
        try:
            args = p.cmdline()
        except Exception:
            continue
        for a in args:
            if a.lower().startswith("-dcatalina.base="):
                if norm_path(a.split("=", 1)[1].strip().strip('"')) == want:
                    return p.pid
    return None


def w_service_info(name):
    """Estado de un servicio: status (running, stopped, start_pending…), pid y start_type; None si no existe."""
    try:
        s = _psutil().win_service_get(name)
        return {"status": s.status(), "pid": s.pid() or None, "start_type": s.start_type()}
    except Exception:
        return None


def w_status(inst):
    port = port_of(inst)
    svc = inst.get("service")
    if svc:
        info = w_service_info(svc)
        if info:
            state, pid = info["status"], info["pid"]
            if state == "running":
                return {"state": "active" if listening(port) else "starting", "pid": pid, "port": port}
            if state in ("start_pending", "continue_pending"):
                return {"state": "starting", "pid": pid, "port": port}
            if state in ("stop_pending", "pause_pending", "paused"):
                return {"state": "stopping", "pid": pid, "port": port}
    pid = w_java_pid(inst)
    if pid:
        if svc:                                     # hay servicio, pero lo iniciaron con startup.bat
            return {"state": "manual", "pid": pid, "port": port}
        return {"state": "active" if listening(port) else "starting", "pid": pid, "port": port}
    return {"state": "stopped", "pid": None, "port": port}


def _advapi():
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    H = wintypes.HANDLE
    adv.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    adv.OpenSCManagerW.restype = H
    adv.OpenServiceW.argtypes = [H, wintypes.LPCWSTR, wintypes.DWORD]
    adv.OpenServiceW.restype = H
    adv.StartServiceW.argtypes = [H, wintypes.DWORD, ctypes.c_void_p]
    adv.StartServiceW.restype = wintypes.BOOL
    adv.ControlService.argtypes = [H, wintypes.DWORD, ctypes.c_void_p]
    adv.ControlService.restype = wintypes.BOOL
    adv.CloseServiceHandle.argtypes = [H]
    adv.CloseServiceHandle.restype = wintypes.BOOL
    return ctypes, adv


def w_service_control(name, action):
    """Inicia ("start"), detiene ("stop") o solo prueba ("check") un servicio con el usuario actual.
    Devuelve 0 si se pudo, o el código de error de Windows (5 = falta permiso)."""
    ctypes, adv = _advapi()
    scm = adv.OpenSCManagerW(None, None, 0x0001)                     # SC_MANAGER_CONNECT
    if not scm:
        return ctypes.get_last_error()
    try:
        access = {"start": 0x0010, "stop": 0x0020, "check": 0x0030}[action]
        h = adv.OpenServiceW(scm, name, access)
        if not h:
            return ctypes.get_last_error()
        try:
            if action == "check":
                return 0
            if action == "start":
                ok = adv.StartServiceW(h, 0, None)
            else:
                status = (ctypes.c_byte * 64)()                          # SERVICE_STATUS
                ok = adv.ControlService(h, 1, ctypes.byref(status))       # SERVICE_CONTROL_STOP
            err = 0 if ok else ctypes.get_last_error()
            return 0 if err in (1056, 1062) else err                      # ya estaba iniciado / detenido
        finally:
            adv.CloseServiceHandle(h)
    finally:
        adv.CloseServiceHandle(scm)


def w_can_control(name):
    """¿Este usuario puede iniciar y detener el servicio sin pedir permiso?"""
    return w_service_control(name, "check") == 0


def self_command():
    """(programa, argumentos) para volver a ejecutar esta misma app."""
    if FROZEN:
        # el de la ventana (sin consola), aunque esto se esté ejecutando con tomcat-control.exe
        gui_exe = os.path.join(os.path.dirname(sys.executable), "TomcatControl.exe")
        return (gui_exe if os.path.isfile(gui_exe) else sys.executable), []
    exe = sys.executable
    if WINDOWS:
        quiet = os.path.join(os.path.dirname(exe), "pythonw.exe")       # sin ventana de consola
        if os.path.exists(quiet):
            exe = quiet
    return exe, [os.path.abspath(__file__)]


def run_as_admin(args, wait=180):
    """Ejecuta «esta app --admin ARGS» como administrador: Windows muestra su aviso de permiso (UAC).
    Espera a que termine y devuelve su código (0 = bien; 1223 = la persona dijo que no)."""
    global ELEVATIONS
    import ctypes
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    exe, pre = self_command()
    sei = SEI()
    sei.cbSize = ctypes.sizeof(SEI)
    sei.fMask = 0x00000040 | 0x00000400                 # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI
    sei.hwnd = ADMIN_HWND or None
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = subprocess.list2cmdline(pre + ["--admin"] + [str(a) for a in args])
    sei.lpDirectory = sysdir()
    sei.nShow = 0                                       # SW_HIDE
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SEI)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    try:
        ctypes.WinDLL("ole32").CoInitializeEx(None, 0x2 | 0x4)    # lo pide ShellExecuteEx (desde un hilo)
    except (AttributeError, OSError):
        pass
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        return ctypes.get_last_error() or 1
    ELEVATIONS += 1
    if not sei.hProcess:
        return 0
    try:
        if k32.WaitForSingleObject(sei.hProcess, int(wait * 1000)) != 0:
            return ERROR_TIMEOUT
        code = wintypes.DWORD()
        k32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
        return code.value
    finally:
        k32.CloseHandle(sei.hProcess)


def service_ace(sid):
    """El permiso para ese usuario tal como lo escribe Windows. Windows abrevia algunas cuentas (el
    Administrador integrado, S-1-5-21-…-500, queda «LA»), así que se compara con lo que él devuelve."""
    ace = f"(A;;{SERVICE_ACE};;;{sid})"
    if not WINDOWS:
        return ace
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32")
        k32.LocalFree.argtypes = [ctypes.c_void_p]
        to_sd = adv.ConvertStringSecurityDescriptorToSecurityDescriptorW
        to_sd.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                          ctypes.POINTER(wintypes.ULONG)]
        to_sd.restype = wintypes.BOOL
        to_text = adv.ConvertSecurityDescriptorToStringSecurityDescriptorW
        to_text.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                            ctypes.POINTER(wintypes.ULONG)]
        to_text.restype = wintypes.BOOL
        sd = ctypes.c_void_p()
        if not to_sd("D:" + ace, 1, ctypes.byref(sd), None):
            return ace
        try:
            out = ctypes.c_void_p()
            if not to_text(sd, 1, 0x4, ctypes.byref(out), None):      # DACL_SECURITY_INFORMATION
                return ace
            text = ctypes.wstring_at(out.value)
            k32.LocalFree(out)
        finally:
            k32.LocalFree(sd)
        m = re.search(r"\(A;;[A-Z]+;;;[^)]+\)", text)
        return m.group(0) if m else ace
    except (AttributeError, OSError, ValueError):
        return ace


def grant_sddl(sddl, sid):
    """Agrega a los permisos del servicio (SDDL) que ese usuario pueda iniciarlo, detenerlo y consultarlo.
    Nunca le da permiso de cambiar el servicio. None si el texto no tiene la forma esperada."""
    ace = service_ace(sid)
    if ace in sddl:
        return sddl
    depth, dacl, sacl = 0, -1, len(sddl)
    for i, ch in enumerate(sddl):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and sddl.startswith("D:", i):
            dacl = i
        elif depth == 0 and sddl.startswith("S:", i) and i > dacl >= 0:
            sacl = i
            break
    if dacl < 0:
        return None
    return sddl[:sacl] + ace + sddl[sacl:]


def w_grant(svc, sid, dirs):
    """(Como administrador) permisos para que ese usuario maneje el servicio y escriba en la carpeta de Tomcat."""
    sc = os.path.join(sysdir(), "sc.exe")
    if svc != "-":
        code, out = run([sc, "sdshow", svc], timeout=30)
        if code:
            return code
        sddl = next((ln.strip() for ln in out.splitlines() if ln.strip()[:2] in ("D:", "O:", "G:")), "")
        new = grant_sddl(sddl, sid)
        if not new:
            return 1
        if new != sddl:
            code, _ = run([sc, "sdset", svc, new], timeout=30)
            if code:
                return code
    for d in dirs:
        if os.path.isdir(d):
            code, _ = run([os.path.join(sysdir(), "icacls.exe"), d, "/grant", f"*{sid}:(OI)(CI)M", "/Q"],
                          timeout=600)
            if code:
                return code
    return 0


def admin_main(args):
    """Lo que hace la app cuando Windows la ejecuta como administrador (--admin). Solo estas operaciones."""
    if not WINDOWS or not args:
        return 87
    op, rest = args[0], args[1:]
    if op in ("start", "stop") and len(rest) == 1 and _SVC_RE.match(rest[0]):
        return w_service_control(rest[0], op)
    if op == "auto" and len(rest) == 2 and _SVC_RE.match(rest[0]) and rest[1] in ("on", "off"):
        return run([os.path.join(sysdir(), "sc.exe"), "config", rest[0], "start=",
                    "auto" if rest[1] == "on" else "demand"], timeout=30)[0]
    if op == "permitir" and len(rest) >= 2 and (rest[0] == "-" or _SVC_RE.match(rest[0])) \
            and _SID_RE.match(rest[1]) and all(os.path.isdir(d) and is_tomcat_dir(d) for d in rest[2:]):
        return w_grant(rest[0], rest[1], rest[2:])
    return 87                                                            # ERROR_INVALID_PARAMETER


def current_sid():
    code, out = run([os.path.join(sysdir(), "whoami.exe"), "/user", "/fo", "csv", "/nh"])
    m = re.search(r'"(S-1-[0-9-]+)"', out)
    return m.group(1) if code == 0 and m else None


def _svc_action(name, action):
    """Inicia o detiene un servicio; si falta permiso, lo pide con el aviso de Windows (UAC)."""
    err = w_service_control(name, action)
    if err == ERROR_ACCESS_DENIED:
        err = run_as_admin([action, name])
    if err == 0:
        return True, ""
    if err == ERROR_CANCELLED:
        return False, "No se dio el permiso de administrador: Tomcat sigue igual."
    verb = "iniciar" if action == "start" else "detener"
    return False, f"Windows no pudo {verb} el servicio {name}: {win_error(err)}"


def w_permit(inst):
    """Pide permiso de administrador una vez para manejar este Tomcat sin volver a preguntar."""
    sid = current_sid()
    if not sid:
        return False, "No pude saber cuál es tu usuario de Windows (whoami)."
    code = run_as_admin(["permitir", inst.get("service") or "-", sid, inst["dir"]], wait=900)
    if code == 0:
        what = f"iniciar y detener el servicio {inst['service']} y " if inst.get("service") else ""
        return True, f"Listo: tu usuario ya puede {what}modificar {inst['dir']} sin pedir permiso."
    if code == ERROR_CANCELLED:
        return False, "No se dio el permiso de administrador: no cambió nada."
    return False, f"No se pudo dar el permiso: {win_error(code)}"


def dir_writable(d):
    """¿Se puede escribir de verdad? (en Windows os.access no mira los permisos de la carpeta)."""
    probe = os.path.join(d, f".tomcat-control-{os.getpid()}.tmp")
    try:
        with open(probe, "x"):
            pass
        os.unlink(probe)
        return True
    except OSError:
        return False


def dir_readable(d):
    """¿Se puede listar? (False si existe pero Windows no deja verla)."""
    try:
        os.listdir(d)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def needs_permit(inst):
    """¿Hace falta «Permitir…»? (no puede manejar el servicio o no puede escribir en la carpeta)."""
    if inst.get("service") and not w_can_control(inst["service"]):
        return True
    base = host_config(inst)["app_base"]
    return not dir_readable(inst["dir"]) or not dir_writable(base if os.path.isdir(base) else inst["dir"])


# ---- Java
def java_release_version(home):
    """Versión principal (8, 11, 17…) de un JDK/JRE, por su archivo «release» o por el nombre; 0 si no se sabe."""
    try:
        with open(os.path.join(home, "release"), encoding="utf-8", errors="replace") as f:
            m = re.search(r'JAVA_VERSION="(\d+)(?:\.(\d+))?', f.read())
        if m:
            return int(m.group(2)) if m.group(1) == "1" and m.group(2) else int(m.group(1))
    except (OSError, ValueError):
        pass
    m = re.search(r"(?:jdk|jre|java|zulu|corretto)[-_]?(?:1\.)?(\d+)", os.path.basename(home.rstrip("\\/")), re.I)
    return int(m.group(1)) if m else 0


def _reg_views():
    import winreg
    return (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY)


def _reg_subkeys(root, path, view):
    import winreg
    try:
        k = winreg.OpenKey(root, path, 0, winreg.KEY_READ | view)
    except OSError:
        return []
    out = []
    with k:
        while True:
            try:
                out.append(winreg.EnumKey(k, len(out)))
            except OSError:
                return out


def _reg_value(root, path, name, view=0):
    import winreg
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _registry_java_homes():
    import winreg
    out = []
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in _reg_views():
            for base in (r"SOFTWARE\JavaSoft\JDK", r"SOFTWARE\JavaSoft\Java Development Kit",
                         r"SOFTWARE\JavaSoft\JRE", r"SOFTWARE\JavaSoft\Java Runtime Environment"):
                for ver in _reg_subkeys(root, base, view):
                    out.append(_reg_value(root, base + "\\" + ver, "JavaHome", view))
            for vendor in ("Eclipse Adoptium", "Eclipse Foundation", "AdoptOpenJDK", "Microsoft", "Semeru"):
                for kind in ("JDK", "JRE"):
                    base = rf"SOFTWARE\{vendor}\{kind}"
                    for ver in _reg_subkeys(root, base, view):
                        for vm in _reg_subkeys(root, rf"{base}\{ver}", view):
                            out.append(_reg_value(root, rf"{base}\{ver}\{vm}\MSI", "Path", view))
            for z in _reg_subkeys(root, r"SOFTWARE\Azul Systems\Zulu", view):
                out.append(_reg_value(root, rf"SOFTWARE\Azul Systems\Zulu\{z}", "InstallationPath", view))
    return [h for h in out if isinstance(h, str) and h.strip()]


def program_files():
    out = []
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        d = os.environ.get(var)
        if d and d not in out:
            out.append(d)
    return out


def java_homes():
    """JDK y JRE de la PC (Windows): [(versión, carpeta)], del más nuevo al más viejo. JAVA_HOME va primero
    entre los de la misma versión."""
    import shutil
    seen, out = set(), []

    def add(home):
        if not home:
            return
        home = home.strip().strip('"').rstrip("\\/")
        if not home or not os.path.isfile(os.path.join(home, "bin", "java.exe")):
            return
        key = norm_path(home)
        if key not in seen:
            seen.add(key)
            out.append((java_release_version(home), home))

    add(os.environ.get("JAVA_HOME"))
    try:
        for h in _registry_java_homes():
            add(h)
    except ImportError:
        pass
    for root in program_files():
        for vendor in JAVA_VENDORS:
            base = os.path.join(root, vendor)
            try:
                names = sorted(os.listdir(base))
            except OSError:
                continue
            for n in names:
                add(os.path.join(base, n))
    j = shutil.which("java")
    if j:
        add(os.path.dirname(os.path.dirname(os.path.realpath(j))))
    out.sort(key=lambda t: -t[0])
    return out


def java_needed(inst):
    """Java mínimo de cada Tomcat: 9 → 8, 10 → 11, 11 → 17."""
    major = tomcat_major(inst) or 9
    return 17 if major >= 11 else 11 if major == 10 else 8


def java_home_for(inst):
    """El Java con el que se inicia un Tomcat portable: JAVA_HOME si alcanza; si no, el más nuevo que sirva."""
    need = java_needed(inst)
    homes = java_homes()
    env = (os.environ.get("JAVA_HOME") or "").strip().strip('"')
    for v, h in homes:
        if env and norm_path(h) == norm_path(env) and v >= need:
            return h
    return next((h for v, h in homes if v >= need), None)


_JVM_CACHE = {}


def service_java(svc):
    """Versión de Java que usa un servicio de Tomcat (lo que guardó el instalador)."""
    if svc not in _JVM_CACHE:
        jvm = procrun_params(svc).get("jvm") or ""
        v = 0
        if jvm.lower().endswith(".dll"):
            d = os.path.dirname(jvm)
            for _ in range(4):
                d = os.path.dirname(d)
                v = java_release_version(d)
                if v:
                    break
        _JVM_CACHE[svc] = str(v) if v else ""
    return _JVM_CACHE[svc]


def w_proc_info(pid, inst=None):
    try:
        p = _psutil().Process(pid)
        with p.oneshot():
            rss = p.memory_info().rss
            t = p.cpu_times()
            up = time.time() - p.create_time()
            try:
                exe = p.exe()
            except Exception:
                exe = ""
    except Exception:
        return None
    java = ""
    if exe.lower().endswith(("\\java.exe", "\\javaw.exe")):
        v = java_release_version(os.path.dirname(os.path.dirname(exe)))
        java = str(v) if v else ""
    elif inst and inst.get("service"):
        java = service_java(inst["service"])
    return {"rss_mb": rss / 1048576, "cpu_s": t.user + t.system, "uptime": up, "java": java}


# ---- Tomcat portable (carpeta descomprimida del .zip)
def _bat_cmd(bat, arg):
    """Línea para cmd.exe que ejecuta un .bat aunque la ruta tenga espacios."""
    return f'"{os.path.join(sysdir(), "cmd.exe")}" /d /s /c ""{bat}" {arg}"'


def _tomcat_env(inst, java_home):
    env = dict(os.environ)
    for k in list(env):
        if k.upper() in ("JRE_HOME", "CATALINA_PID", "CATALINA_HOME", "CATALINA_BASE", "JAVA_HOME"):
            del env[k]
    env.update(CATALINA_HOME=inst["dir"], CATALINA_BASE=inst["dir"], JAVA_HOME=java_home)
    return env


def _start_portable(inst):
    d = inst["dir"]
    bat = os.path.join(d, "bin", "catalina.bat")
    if not os.path.isfile(bat):
        return False, f"No encuentro {bat}. ¿Se movió o se borró la carpeta de Tomcat?"
    jh = java_home_for(inst)
    if not jh:
        return False, (f"No encontré Java {java_needed(inst)} o más nuevo, que pide este Tomcat. "
                       "Instala un JDK (por ejemplo el 17) o configura JAVA_HOME.")
    try:
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)
        log = open(os.path.join(d, "logs", "tomcat-control.log"), "ab")
    except OSError as e:
        return False, f"No puedo escribir en {os.path.join(d, 'logs')}: {e.strerror or e}{perm_hint(e)}"
    with log:
        log.write(f"\r\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}  Tomcat Control: iniciar con {jh} =====\r\n"
                  .encode("utf-8"))
        log.flush()
        try:
            subprocess.Popen(_bat_cmd(bat, "run"), cwd=d, env=_tomcat_env(inst, jh), stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT,
                             creationflags=NO_WINDOW | 0x00000200)          # CREATE_NEW_PROCESS_GROUP
        except OSError as e:
            return False, f"No pude ejecutar catalina.bat: {e}"
    return True, ""


def _stop_portable(inst):
    pid = w_java_pid(inst)
    if not pid:
        return True, f"Tomcat {inst['id']} ya estaba detenido."
    bat = os.path.join(inst["dir"], "bin", "catalina.bat")
    jh = java_home_for(inst)
    if jh and os.path.isfile(bat):
        try:                                       # apagado ordenado (puerto de apagado de server.xml)
            subprocess.run(_bat_cmd(bat, "stop"), cwd=inst["dir"], env=_tomcat_env(inst, jh),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=40, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        psutil = _psutil()
        p = psutil.Process(pid)
        try:
            p.wait(timeout=25)
        except psutil.TimeoutExpired:
            p.kill()                               # no respondió al apagado
            p.wait(timeout=10)
    except Exception:
        pass
    return True, f"Tomcat {inst['id']} detenido."


def w_start(inst, wait=False):
    st = w_status(inst)
    if st["state"] in ("active", "starting"):
        return True, f"Tomcat {inst['id']} ya está en marcha: http://localhost:{st['port']}"
    if st["state"] == "manual":                    # hay servicio pero lo iniciaron con startup.bat
        _stop_portable(inst)
    elif listening(st["port"]):
        return False, f"El puerto {st['port']} ya está en uso por otro programa (¿otro Tomcat?)."
    ok, msg = _svc_action(inst["service"], "start") if inst.get("service") else _start_portable(inst)
    if not ok or not wait:
        return ok, msg
    for i in range(120):
        time.sleep(1)
        if listening(st["port"]):
            return True, f"Tomcat {inst['id']} iniciado en http://localhost:{st['port']}"
        if i >= 4 and w_status(inst)["state"] == "stopped":
            return False, f"Tomcat {inst['id']} se cerró al iniciar. Revisa los logs: tomcat-control {inst['id']} logs"
    return False, f"Tomcat {inst['id']} no respondió en el puerto {st['port']}. Revisa los logs."


def w_stop(inst, wait=False):
    st = w_status(inst)
    if st["state"] == "stopped":
        return True, f"Tomcat {inst['id']} ya estaba detenido."
    if inst.get("service") and st["state"] != "manual":
        ok, msg = _svc_action(inst["service"], "stop")
        if not ok:
            return False, msg
        if wait:
            for _ in range(60):
                info = w_service_info(inst["service"])
                if not info or info["status"] == "stopped":
                    break
                time.sleep(1)
        return True, f"Tomcat {inst['id']} detenido."
    return _stop_portable(inst)


def w_enabled(inst):
    if inst.get("service"):
        info = w_service_info(inst["service"])
        return bool(info) and info["start_type"] == "automatic"
    try:
        import winreg
        return _reg_value(winreg.HKEY_CURRENT_USER, RUN_KEY, RUN_PREFIX + inst["id"]) is not None
    except ImportError:
        return False


def w_set_enabled(inst, on):
    svc = inst.get("service")
    if svc:
        code, _ = run([os.path.join(sysdir(), "sc.exe"), "config", svc, "start=", "auto" if on else "demand"],
                      timeout=30)
        if code == ERROR_ACCESS_DENIED:
            code = run_as_admin(["auto", svc, "on" if on else "off"])
        if code == 0:
            return True, (f"El servicio {svc} ahora inicia con Windows." if on else
                          f"El servicio {svc} ya no inicia solo con Windows.")
        if code == ERROR_CANCELLED:
            return False, "No se dio el permiso de administrador: no cambió nada."
        return False, f"Windows no dejó cambiar el inicio del servicio {svc}: {win_error(code)}"
    import winreg
    name = RUN_PREFIX + inst["id"]
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            if on:
                exe, pre = self_command()
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ,
                                  subprocess.list2cmdline([exe] + pre + [inst["id"], "start"]))
            else:
                try:
                    winreg.DeleteValue(k, name)
                except FileNotFoundError:
                    pass
    except OSError as e:
        return False, f"No pude cambiar el inicio automático: {e}"
    return True, (f"Tomcat {inst['id']} se va a iniciar al entrar a Windows." if on else
                  f"Tomcat {inst['id']} ya no se inicia solo.")


def clean_autostart():
    """Quita los inicios automáticos de Tomcat Control (lo usa el desinstalador)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            names, i = [], 0
            while True:
                try:
                    names.append(winreg.EnumValue(k, i)[0])
                    i += 1
                except OSError:
                    break
            for n in names:
                if n.startswith(RUN_PREFIX):
                    winreg.DeleteValue(k, n)
    except OSError:
        pass
    return 0


def w_logs(inst, lines=300):
    import glob
    d = os.path.join(inst["dir"], "logs")
    if not dir_readable(d):
        return (f"Tu usuario no puede leer {d}.\n\nEl instalador de Tomcat deja esa carpeta solo para los "
                "administradores. En Tomcat Control: botón ⋯ → «Permitir sin pedir permiso de administrador» "
                "(lo pide una sola vez).")
    picks = []
    for pat, n in (("catalina.*.log", lines), ("tomcat-control.log", 100), ("*-stderr.*.log", 100),
                   ("*-stdout.*.log", 60), ("commons-daemon.*.log", 40)):
        files = glob.glob(os.path.join(d, pat))
        if files:
            f = max(files, key=os.path.getmtime)
            if f not in [p for p, _ in picks]:
                picks.append((f, n))
    out = []
    for f, n in picks:
        try:
            with open(f, "rb") as fh:
                fh.seek(max(0, os.path.getsize(f) - 400000))
                data = fh.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        out.append(f"===== {f} =====\n" + "\n".join(data.splitlines()[-n:]))
    return "\n\n".join(out) or "(Todavía no hay registros)"


def w_recycle(path):
    """Manda un archivo o carpeta a la papelera de reciclaje. Si esa unidad no tiene papelera, Windows avisa
    antes de borrar (nunca se borra en silencio). Lanza OSError si no se pudo."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p),
                    ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_void_p)]

    full = os.path.abspath(path)
    buf = ctypes.create_unicode_buffer(full + "\0")              # la lista termina con dos ceros
    op = SHFILEOPSTRUCTW()
    op.hwnd = ADMIN_HWND or None
    op.wFunc = 3                                                  # FO_DELETE
    op.pFrom = ctypes.addressof(buf)
    op.fFlags = 0x40 | 0x10 | 0x4 | 0x400 | 0x4000   # ALLOWUNDO|NOCONFIRMATION|SILENT|NOERRORUI|WANTNUKEWARNING
    shell32 = ctypes.WinDLL("shell32")
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int
    rc = shell32.SHFileOperationW(ctypes.byref(op))
    if rc or op.fAnyOperationsAborted or os.path.lexists(full):
        raise OSError(13, f"Windows no pudo mandarlo a la papelera de reciclaje (¿está en uso?) [código {rc}]",
                      full)


# ---- Buscar Tomcat en la PC
def is_tomcat_dir(d):
    """Una carpeta de Tomcat: conf/server.xml y lib/catalina.jar (el instalador .exe no trae los .bat)."""
    return os.path.isfile(os.path.join(d, "conf", "server.xml")) and \
        os.path.isfile(os.path.join(d, "lib", "catalina.jar"))


def tomcat_version_text(d):
    """«9.0.122»: de lib/catalina.jar; si no, de RELEASE-NOTES; si no, del nombre de la carpeta."""
    import zipfile
    try:
        with zipfile.ZipFile(os.path.join(d, "lib", "catalina.jar")) as z:
            props = z.read("org/apache/catalina/util/ServerInfo.properties").decode("latin-1")
        m = re.search(r"^server\.info\s*=\s*Apache Tomcat/(\S+)", props, flags=re.M) or \
            re.search(r"^server\.number\s*=\s*(\d+\.\d+\.\d+)", props, flags=re.M)
        if m:
            return m.group(1)
    except (OSError, KeyError, zipfile.BadZipFile):
        pass
    try:
        with open(os.path.join(d, "RELEASE-NOTES"), encoding="utf-8", errors="replace") as f:
            m = re.search(r"Apache Tomcat Version (\S+)", f.read())
        if m:
            return m.group(1)
    except OSError:
        pass
    return re.sub(r"^apache-tomcat-", "", os.path.basename(os.path.normpath(d)), flags=re.I)


def procrun_params(svc):
    """Lo que guardó el instalador de Tomcat para el servicio: catalina.base, catalina.home y la JVM."""
    out = {"base": None, "home": None, "jvm": None}
    try:
        import winreg
    except ImportError:
        return out
    for view in _reg_views():
        path = rf"SOFTWARE\Apache Software Foundation\Procrun 2.0\{svc}\Parameters\Java"
        jvm = _reg_value(winreg.HKEY_LOCAL_MACHINE, path, "Jvm", view)
        opts = _reg_value(winreg.HKEY_LOCAL_MACHINE, path, "Options", view) or \
            _reg_value(winreg.HKEY_LOCAL_MACHINE, path, "Options9", view)
        if jvm is None and opts is None:
            continue
        items = opts if isinstance(opts, list) else re.split(r"[;#\r\n]", opts or "")
        for o in items:
            m = re.match(r"-Dcatalina\.(base|home)=(.*)", o.strip())
            if m:
                out[m.group(1)] = m.group(2).strip().strip('"')
        out["jvm"] = jvm if isinstance(jvm, str) else None
        break
    return out


def w_tomcat_services():
    """Tomcat instalados como servicio (con el instalador .exe o con service.bat): [(servicio, carpeta)]."""
    out = []
    try:
        services = list(_psutil().win_service_iter())
    except Exception:
        return out
    for s in services:
        try:
            name, binpath = s.name(), s.binpath() or ""
        except Exception:
            continue
        m = _SVC_BIN.match(binpath)
        if not m or "//RS//" not in binpath.upper():
            continue
        p = procrun_params(name)
        for d in (p["base"], p["home"], m.group(1)):
            if d and is_tomcat_dir(d):
                out.append((name, os.path.normpath(d)))
                break
    return out


def known_folder(name):
    """Carpetas de Windows aunque estén movidas (por ejemplo el Escritorio dentro de OneDrive)."""
    guids = {"Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
             "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
             "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"}
    try:
        import ctypes
        import uuid
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                        ("d", ctypes.c_ubyte * 8)]
        g = GUID.from_buffer_copy(uuid.UUID(guids[name]).bytes_le)
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
                                                 ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        p = ctypes.c_void_p()
        if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0 and p.value:
            path = ctypes.wstring_at(p.value)
            ctypes.WinDLL("ole32").CoTaskMemFree(p)
            return path
    except (AttributeError, OSError, ImportError, ValueError):
        pass
    return os.path.join(os.path.expanduser("~"), name)


def search_roots():
    """Dónde buscar Tomcat descomprimidos: [(carpeta, profundidad)]."""
    if not WINDOWS:
        # Los mismos lugares que install.sh: ~/apache-tomcat-*, ~/algo/apache-tomcat-*, /opt y /usr/local.
        # El Tomcat de los repositorios de la distro (/usr/share/tomcat10…) es un servicio del sistema:
        # no se busca, Tomcat Control maneja los descargados en una carpeta.
        # Descargas primero: si se recorre dentro de ~ (con menos profundidad), ya no se vuelve a entrar.
        home = os.path.expanduser("~")
        return [(downloads_dir(), 2), (home, 2), ("/opt", 1), ("/usr/local", 1)]
    roots = []
    for letter in "CDEFG":
        roots.append((f"{letter}:\\servidores", 2))
    for name in ("Desktop", "Downloads", "Documents"):
        roots.append((known_folder(name), 2))
    roots.append((os.path.expanduser("~"), 1))
    for pf in program_files():
        roots.append((os.path.join(pf, "Apache Software Foundation"), 1))
        roots.append((pf, 1))
    roots.append(("C:\\", 2))
    return roots


def find_tomcat_dirs(roots, limit=6000):
    found, seen, budget = [], set(), [limit]

    def walk(d, depth):
        if budget[0] <= 0:
            return
        budget[0] -= 1
        key = norm_path(d)
        if key in seen:
            return
        seen.add(key)
        if is_tomcat_dir(d):
            found.append(os.path.normpath(d))
            return
        if depth <= 0:
            return
        try:
            with os.scandir(d) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            return
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False) and not e.name.startswith((".", "$")) \
                        and e.name.lower() not in SCAN_SKIP:
                    walk(e.path, depth - 1)
            except OSError:
                continue

    for root, depth in roots:
        if root and os.path.isdir(root):
            walk(root, depth)
    return found


def detect_tomcats():
    """Todos los Tomcat de la PC: los servicios primero y luego las carpetas sueltas (portables)."""
    found, seen = [], set()
    if not WINDOWS:
        for d in find_tomcat_dirs(search_roots()):
            if norm_path(d) not in seen and l_runnable(d):
                seen.add(norm_path(d))
                found.append({"dir": d})
        return found
    for svc, d in w_tomcat_services():
        if norm_path(d) not in seen:
            seen.add(norm_path(d))
            found.append({"dir": d, "service": svc})
    for d in find_tomcat_dirs(search_roots()):
        if norm_path(d) not in seen:
            seen.add(norm_path(d))
            found.append({"dir": d})
    return found


def save_instances(insts):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    tmp = CONF + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        for i in insts:
            f.write("\t".join([i["id"], i["dir"]] + ([i["service"]] if i.get("service") else [])) + "\n")
    os.replace(tmp, CONF)


def register_tomcats(found):
    """Agrega a la lista los que falten (y actualiza el servicio de los que ya estaban). Devuelve los nuevos."""
    insts = load_instances()
    known = {norm_path(i["dir"]): i for i in insts}
    added, changed = [], False
    for f in found:
        k = norm_path(f["dir"])
        if k in known:
            if f.get("service") and known[k].get("service") != f["service"]:
                known[k]["service"] = f["service"]
                changed = True
            continue
        base = re.sub(r"[^A-Za-z0-9._-]", "_", tomcat_version_text(f["dir"])) or "tomcat"
        taken = {i["id"] for i in insts}
        iid, n = base, 2
        while iid in taken:
            iid, n = f"{base}-{n}", n + 1
        inst = {"id": iid, "dir": os.path.normpath(f["dir"])}
        if f.get("service"):
            inst["service"] = f["service"]
        insts.append(inst)
        known[k] = inst
        added.append(inst)
    if added or changed or not os.path.exists(CONF):
        save_instances(insts)
    if added and not WINDOWS:
        ensure_units(added)
    return added


def unregister(iid):
    insts = load_instances()
    rest = [i for i in insts if i["id"] != iid]
    if len(rest) == len(insts):
        return False
    if not WINDOWS:                                 # su servicio de usuario se va con él (Tomcat se detiene)
        remove_unit(next(i for i in insts if i["id"] == iid))
    save_instances(rest)
    return True


# ------------------------------------------------ Linux: un servicio de systemd de usuario por Tomcat
def unit_dir():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "systemd", "user")


def unit_path(inst):
    return os.path.join(unit_dir(), unit(inst))


def unit_text(inst):
    """El mismo servicio que crea install.sh: Tomcat en primer plano, como tu usuario."""
    d = inst["dir"]
    return (f"[Unit]\nDescription=Apache Tomcat {inst['id']} ({d}) — gestionado por Tomcat Control\n"
            f"After=network.target\n\n[Service]\nType=simple\nEnvironment=CATALINA_HOME={d}\n"
            f"Environment=CATALINA_BASE={d}\nExecStart={d}/bin/catalina.sh run\nSuccessExitStatus=143\n"
            f"Restart=on-failure\nTimeoutStopSec=30\n\n[Install]\nWantedBy=default.target\n")


def l_runnable(d):
    """En Linux Tomcat se inicia con bin/catalina.sh: sin ese archivo no se puede manejar."""
    return is_tomcat_dir(d) and os.path.isfile(os.path.join(d, "bin", "catalina.sh"))


def l_write_problem(d):
    """Aviso si tu usuario no puede escribir donde Tomcat escribe al iniciar (logs, work, temp)."""
    for sub in ("logs", "work", "temp"):
        p = os.path.join(d, sub)
        if os.path.exists(p) and not os.access(p, os.W_OK):
            import getpass
            return (f"Tu usuario no puede escribir en {p}: Tomcat no va a poder iniciar.\n"
                    f"Arréglalo con: sudo chown -R {getpass.getuser()}: \"{d}\"")
    if not os.path.exists(os.path.join(d, "logs")) and not os.access(d, os.W_OK):
        return f"Tu usuario no puede escribir en {d}: Tomcat no va a poder iniciar."
    return ""


DISTRO_ROOT = "/usr/share"          # donde los paquetes de la distro ponen Tomcat (tomcat10 de Arch…)


def distro_tomcats():
    """Tomcat de los paquetes de la distribución (tomcat10 de Arch, por ejemplo): servicios del sistema."""
    import glob
    return sorted(os.path.basename(d) for d in glob.glob(os.path.join(DISTRO_ROOT, "tomcat[0-9]*"))
                  if is_tomcat_dir(d))


def is_distro_dir(d):
    real = os.path.realpath(d)
    return os.path.dirname(real) == os.path.realpath(DISTRO_ROOT) and \
        re.fullmatch(r"tomcat\d+", os.path.basename(real)) is not None


def ensure_units(insts=None):
    """Crea el servicio de usuario de cada Tomcat de la lista que no lo tenga (al registrarlo desde la app o
    si se instaló con el paquete de AUR, que no puede escribir en tu carpeta). Devuelve los creados."""
    if WINDOWS:
        return []
    created = []
    for inst in load_instances() if insts is None else insts:
        path = unit_path(inst)
        if os.path.exists(path) or not os.path.isdir(inst["dir"]):
            continue
        try:
            os.makedirs(unit_dir(), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.write(unit_text(inst))
            os.replace(path + ".tmp", path)
        except OSError:
            continue
        for sh in ("catalina.sh", "startup.sh", "shutdown.sh", "setclasspath.sh"):
            sp = os.path.join(inst["dir"], "bin", sh)
            try:
                if os.path.isfile(sp) and not os.access(sp, os.X_OK):
                    os.chmod(sp, os.stat(sp).st_mode | 0o111)    # el .zip de Apache no guarda el permiso
            except OSError:
                pass
        created.append(inst)
    if created:
        run(["systemctl", "--user", "daemon-reload"], timeout=30)
    return created


def remove_unit(inst):
    path = unit_path(inst)
    run(["systemctl", "--user", "disable", "--now", unit(inst)], timeout=60)
    try:
        os.remove(path)
    except OSError:
        pass
    run(["systemctl", "--user", "daemon-reload"], timeout=30)
    _ENABLED.pop(unit(inst), None)


def add_tomcat_dir(d):
    """Registra una carpeta elegida a mano. Si es la de un servicio, la marca como servicio."""
    d = os.path.normpath(os.path.abspath(os.path.expanduser(d)))
    if not WINDOWS and is_distro_dir(d):
        return False, (f"{d} es el Tomcat de los paquetes de tu distribución: funciona como servicio del sistema "
                       f"(sudo systemctl start {os.path.basename(os.path.realpath(d))}) y no se maneja desde aquí. "
                       "Tomcat Control maneja los que descargas de tomcat.apache.org en una carpeta.")
    if not is_tomcat_dir(d):
        return False, (f"{d} no parece una carpeta de Tomcat (falta conf\\server.xml o lib\\catalina.jar)."
                       if WINDOWS else f"{d} no parece una carpeta de Tomcat (falta conf/server.xml o "
                                       "lib/catalina.jar).")
    if not WINDOWS and not l_runnable(d):
        return False, f"{d} no trae bin/catalina.sh: así no se puede iniciar en Linux."
    svc = next((s for s, sd in (w_tomcat_services() if WINDOWS else []) if norm_path(sd) == norm_path(d)), None)
    before = {norm_path(i["dir"]) for i in load_instances()}
    added = register_tomcats([{"dir": d, "service": svc} if svc else {"dir": d}])
    ensure_units()                                  # Linux: si ya estaba pero le faltaba el servicio
    if not added and norm_path(d) in before:
        return True, f"{d} ya estaba en la lista."
    inst = added[0] if added else None
    msg = (f"Agregado: Tomcat {inst['id']}" + (f" (servicio {svc})" if svc else "")) if inst else "Listo."
    warn = "" if WINDOWS else l_write_problem(d)
    return True, msg + (f"\n\n{warn}" if warn else "")


# ==================================================================================
#  Modo terminal
# ==================================================================================
STATE_TEXT = {"active": "ACTIVO", "starting": "INICIANDO", "stopping": "DETENIENDO", "manual": "MANUAL",
              "failed": "FALLÓ", "stopped": "DETENIDO"}


def cli_windows_list(args):
    """buscar | agregar CARPETA | quitar ID."""
    cmd = args[0]
    if cmd in ("buscar", "detect"):
        print("Buscando Tomcat en esta PC (servicios y carpetas)…" if WINDOWS else
              "Buscando Tomcat en tu carpeta personal, Descargas, /opt y /usr/local…")
        found = detect_tomcats()
        added = register_tomcats(found)
        for i in load_instances():
            new = " (nuevo)" if any(a["id"] == i["id"] for a in added) else ""
            svc = f"  servicio {i['service']}" if i.get("service") else "  portable"
            print(f"  Tomcat {i['id']:12s}{svc:22s} {i['dir']}{new}")
        if not found:
            print("No encontré ninguno. Agrégalo a mano: tomcat-control agregar CARPETA")
        return 0 if load_instances() else 1
    if cmd in ("agregar", "add"):
        if len(args) != 2:
            print("Uso: tomcat-control agregar CARPETA_DE_TOMCAT")
            return 1
        ok, msg = add_tomcat_dir(args[1])
        print(msg)
        return 0 if ok else 1
    if len(args) != 2:
        print("Uso: tomcat-control quitar ID")
        return 1
    if unregister(args[1]):
        print(f"Tomcat {args[1]} ya no está en la lista (no se borró nada de la carpeta)." +
              ("" if WINDOWS else " Si estaba iniciado, se detuvo."))
        return 0
    print(f"No hay ningún Tomcat con el ID {args[1]}.")
    return 1


def cli(args):
    if args[0] in ("buscar", "detect", "agregar", "add", "quitar", "remove"):
        return cli_windows_list(args)
    insts = load_instances()
    if not insts and (WINDOWS or not os.path.exists(CONF)):
        register_tomcats(detect_tomcats())          # primera vez: buscarlos solo
        insts = load_instances()
    ensure_units(insts)
    if not insts:
        print("No hay ninguna instalación de Tomcat registrada. Búscalas con: tomcat-control buscar\n"
              "o agrega una carpeta con: tomcat-control agregar CARPETA")
        return 1
    if args[0] == "list" or (args[0] == "status" and len(insts) > 1):
        for i in insts:
            st = status(i)
            svc = f"  (servicio {i['service']})" if i.get("service") else ""
            print(f"{i['id']:14s} {STATE_TEXT[st['state']]:10s} puerto {st['port']:<5} {i['dir']}{svc}")
        return 0
    inst = next((i for i in insts if i["id"] == args[0]), None)
    if inst:
        args = args[1:] or ["status"]
    elif len(insts) == 1:
        inst = insts[0]
    else:
        print(f"Tienes varias instalaciones; indica cuál: tomcat-control ID {args[0]}")
        print("IDs disponibles: " + " ".join(i["id"] for i in insts))
        return 1
    cmd = args[0]
    if cmd == "start":
        ok, msg = start(inst, wait=True)
    elif cmd == "stop":
        ok, msg = stop(inst, wait=True)
    elif cmd == "restart":
        ok, msg = restart(inst, wait=True)
    elif cmd == "status":
        st = status(inst)
        ok, msg = True, f"Tomcat {inst['id']}: {STATE_TEXT[st['state']]}  (http://localhost:{st['port']})"
    elif cmd == "logs":
        ok, msg = True, logs(inst)
    elif cmd in ("enable", "disable"):
        ok, msg = set_enabled(inst, cmd == "enable")
        if ok and not WINDOWS:
            msg = f"Inicio automático {'activado' if cmd == 'enable' else 'desactivado'} para Tomcat {inst['id']}."
    elif cmd == "permitir" and WINDOWS:
        ok, msg = w_permit(inst)
    elif cmd == "apps":
        ok, msg = True, apps_text(inst)
    elif cmd == "deploy":
        return cli_deploy(inst, args[1:])
    elif cmd == "undeploy":
        return cli_undeploy(inst, args[1:])
    elif cmd == "javaee":
        return cli_javaee(inst, args[1:])
    else:
        print(f"Comando desconocido: {cmd}")
        print(USAGE)
        return 1
    print(msg)
    return 0 if ok else 1


USAGE = ("Uso: tomcat-control [ID] start|stop|restart|status|logs|enable|disable|apps | list\n"
         "     tomcat-control [ID] deploy ARCHIVO.war [--nombre N] [--reemplazar] [--sin-convertir] [--forzar]"
         " [--sin-esperar]\n"
         "     tomcat-control [ID] undeploy NOMBRE\n"
         "     tomcat-control [ID] javaee [HERRAMIENTA.jar]\n"
         "     tomcat-control buscar | agregar CARPETA | quitar ID") + (" | [ID] permitir" if WINDOWS else "")


def apps_text(inst):
    lst = apps(inst)
    if not lst:
        return "No hay aplicaciones."
    port = port_of(inst)
    rows = []
    for a in lst:
        tags = []
        if a["builtin"]:
            tags.append("viene con Tomcat")
        if a["legacy"]:
            tags.append("convertida desde Tomcat 9" if a["war"] else "sin convertir todavía")
        if a["xml"] and not (a["war"] or a["dir"]):
            tags.append("configurada en conf/")
        rows.append(f"{a['name']:24s} http://localhost:{port}{a['path']}" + (f"  ({', '.join(tags)})" if tags else ""))
    return "\n".join(rows)


def _opts(args, flags, values):
    """Separa argumentos: (posicionales, banderas presentes, valores de opciones)."""
    pos, on, val, i = [], set(), {}, 0
    while i < len(args):
        a = args[i]
        key = next((k for k, names in flags.items() if a in names), None)
        vkey = next((k for k, names in values.items() if a in names), None)
        if key:
            on.add(key)
        elif vkey and i + 1 < len(args):
            val[vkey] = args[i + 1]
            i += 1
        elif a.startswith("--"):
            raise ValueError(a)
        else:
            pos.append(a)
        i += 1
    return pos, on, val


def wait_deploy(inst, info, mark, seconds=120):
    """Espera a que Tomcat termine de desplegar: "ok", "failed", "migration-failed" o "timeout"."""
    war = info["converted"] if info["legacy"] else info["war"]
    end = time.time() + seconds
    while time.time() < end:
        prog = deploy_progress(read_log_since(inst, mark), war, info["path"], info["legacy"])
        if prog in ("ok", "failed", "migration-failed"):
            return prog
        time.sleep(1)
    return "timeout"


def cli_deploy(inst, args):
    try:
        pos, on, val = _opts(args, {"replace": ("--reemplazar", "--replace"), "plain": ("--sin-convertir", "--no-convert"),
                                    "force": ("--forzar", "--force"), "nowait": ("--sin-esperar", "--no-wait")},
                             {"name": ("--nombre", "--name")})
    except ValueError as e:
        print(f"Opción desconocida: {e}\n{USAGE}")
        return 1
    if len(pos) != 1:
        print(USAGE)
        return 1
    src = os.path.abspath(pos[0])
    kind, evidence = war_kind(src)
    major = tomcat_major(inst)
    if kind == "invalid":
        print(f"{src} no es un archivo .war válido (o no existe).")
        return 1
    legacy = kind == "javax" and supports_legacy(inst) and "plain" not in on
    if kind == "javax" and supports_legacy(inst):
        print(f"Es una app de Tomcat 9 o anterior (javax.servlet, en {evidence}).")
        print("Se pone en webapps-javaee para que Tomcat la convierta." if legacy else
              "Se despliega sin convertir (--sin-convertir): lo más probable es que no funcione.")
    if kind == "jakarta" and major is not None and major <= 9 and "force" not in on:
        print(f"Es una app para Tomcat 10 o más nuevo (jakarta.servlet, en {evidence}); en Tomcat {major} no va a "
              f"funcionar. Si igual quieres desplegarla, agrega --forzar.")
        return 1
    if legacy and not migration_tool(inst):
        print("Falta la herramienta de migración de Apache en lib/ y sin ella Tomcat no puede convertir la app.")
        print(f"Descárgala de {TOOL_URL} (el archivo -shaded.jar) e instálala con:")
        print(f"  tomcat-control {inst['id']} javaee RUTA/jakartaee-migration-X.Y.Z-shaded.jar")
        return 1
    mark = log_mark(inst)
    try:
        ok, msg, info = deploy(inst, src, name=val.get("name"), legacy=legacy, replace="replace" in on)
    except OSError as e:
        ok, msg, info = False, f"No pude mover la versión anterior a la papelera: {e.strerror or e}", {}
    if not ok:
        print(msg + (" Para reemplazarla, agrega --reemplazar." if info.get("exists") else ""))
        return 1
    url = f"http://localhost:{port_of(inst)}{info['path']}"
    for p in info["replaced"]:
        print(f"A la papelera (versión anterior): {p}")
    print(f"Copiada a {info['war']}")
    st = status(inst)
    if not is_running(st):
        print(f"Tomcat {inst['id']} está detenido: la app se despliega cuando lo inicies ({url}).")
        return 0
    if "nowait" in on:
        return 0
    if not host_config(inst)["auto_deploy"]:
        print("Este Tomcat tiene autoDeploy desactivado: reinícialo para que tome la app.")
        return 0
    print("Esperando a Tomcat…")
    res = wait_deploy(inst, info, mark)
    if res == "ok":
        print(f"Lista: {url}")
        return 0
    print({"failed": "Tomcat no pudo iniciar la app. Mira el registro: tomcat-control " + inst["id"] + " logs",
           "migration-failed": "Tomcat no pudo convertir la app (¿falta la herramienta de migración?).",
           "timeout": "Tomcat todavía no terminó de desplegarla. Mira el registro: tomcat-control "
                      + inst["id"] + " logs"}[res])
    return 1


def cli_undeploy(inst, args):
    if len(args) != 1:
        print(USAGE)
        return 1
    name = args[0]
    if not valid_app_name(name) or not any(a["name"] == name for a in apps(inst)):
        print(f"No hay ninguna app llamada «{name}». Mira la lista con: tomcat-control {inst['id']} apps")
        return 1
    running = is_running(status(inst))
    try:
        moved, pending = undeploy(inst, name, running)
    except OSError as e:
        print(f"No pude mover {e.filename or name} a la papelera: {e.strerror or e}. No se borró nada más.")
        return 1
    for p in moved:
        print(f"A la papelera: {p}")
    if pending:
        for _ in range(20):                     # Tomcat la desactiva y borra su carpeta desplegada
            if not os.path.exists(pending):
                break
            time.sleep(1)
        if os.path.isdir(pending):
            trash(pending)
            print(f"A la papelera: {pending}")
    return 0


def cli_javaee(inst, args):
    if not supports_legacy(inst):
        print(f"Tomcat {inst['id']} no convierte apps viejas: eso existe desde Tomcat 10. "
              "Las apps javax se despliegan directo.")
        return 1
    if args:
        ok, msg = install_migration_tool(inst, os.path.abspath(args[0]))
        if not ok:
            print(msg)
            return 1
        print(f"Herramienta instalada: {msg}")
        if is_running(status(inst)):
            print(f"Reinicia Tomcat para que la cargue: tomcat-control {inst['id']} restart")
    ok, d = ensure_legacy_dir(inst)
    if not ok:
        print(d)
        return 1
    print(f"Carpeta para apps de Tomcat 9 (javax): {d}")
    tool = migration_tool(inst)
    if tool:
        print(f"Herramienta de migración: {tool}")
        return 0
    print(f"Falta la herramienta de migración. Descárgala de {TOOL_URL} (el archivo -shaded.jar) y luego:")
    print(f"  tomcat-control {inst['id']} javaee RUTA/jakartaee-migration-X.Y.Z-shaded.jar")
    return 1


def x11_skip_taskbar(wid):
    """Pide al gestor de ventanas (X11/XWayland) que no muestre la ventana en la barra
    de tareas ni en Alt+Tab. Si no hay X11 o falla, no hace nada."""
    try:
        import ctypes
        import ctypes.util
        x = ctypes.cdll.LoadLibrary(ctypes.util.find_library("X11") or "libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        x.XFlush.argtypes = [ctypes.c_void_p]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        dpy = x.XOpenDisplay(None)
        if not dpy:
            return

        def atom(name):
            return x.XInternAtom(dpy, name.encode(), 0)

        state = atom("_NET_WM_STATE")
        wanted = [atom("_NET_WM_STATE_SKIP_TASKBAR"), atom("_NET_WM_STATE_SKIP_PAGER"),
                  atom("_NET_WM_STATE_ABOVE")]
        arr = (ctypes.c_ulong * len(wanted))(*wanted)
        x.XChangeProperty(dpy, wid, state, atom("ATOM"), 32, 0, arr, len(wanted))   # antes de mostrarse

        class ClientMessage(ctypes.Structure):
            _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                        ("display", ctypes.c_void_p), ("window", ctypes.c_ulong),
                        ("message_type", ctypes.c_ulong), ("format", ctypes.c_int),
                        ("data", ctypes.c_long * 5), ("pad", ctypes.c_char * 96)]
        for a in wanted[:2]:                                                       # y ya visible
            ev = ClientMessage(type=33, send_event=1, window=wid, message_type=state, format=32)
            ev.data[0], ev.data[1], ev.data[3] = 1, a, 1          # _NET_WM_STATE_ADD
            x.XSendEvent(dpy, x.XDefaultRootWindow(dpy), 0, (1 << 19) | (1 << 20), ctypes.byref(ev))
        x.XFlush(dpy)
        x.XCloseDisplay(dpy)
    except Exception:
        pass


def log_errors_to_file():
    """En el .exe de Windows no hay consola: los errores inesperados quedan en error.log (para reportarlos)."""
    def hook(kind, value, tb):
        import traceback
        text = "".join(traceback.format_exception(kind, value, tb))
        try:
            os.makedirs(data_dir(), exist_ok=True)
            with open(os.path.join(data_dir(), "error.log"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {APP_NAME} {APP_VERSION}\n{text}\n")
        except OSError:
            pass
        if sys.stderr:
            sys.stderr.write(text)
    sys.excepthook = hook


# ==================================================================================
#  Interfaz gráfica (Qt)
# ==================================================================================
def gui():
    from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
    from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QPainter,
                               QPainterPath, QPen, QPixmap, QPolygonF)
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QDialogButtonBox,
                                   QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                                   QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                                   QScrollArea, QSystemTrayIcon, QVBoxLayout, QWidget)

    # En Wayland una app no puede elegir dónde se abre su ventana, y la ventanita de la
    # bandeja no aparece si la ventana principal está cerrada. Con XWayland (xcb) sí se
    # puede ubicar junto a la bandeja. Si xcb no está disponible, Qt usa Wayland igual.
    forced = bool(os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY")
                  and not os.environ.get("QT_QPA_PLATFORM"))
    if forced:
        os.environ["QT_QPA_PLATFORM"] = "xcb;wayland"

    if WINDOWS:
        try:                                        # ícono y grupo propios en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Mbejutactico.TomcatControl")
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    if forced:
        # Solo para esta app: que Dolphin, el navegador, etc. abiertos desde aquí no lo hereden
        del os.environ["QT_QPA_PLATFORM"]
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName("tomcat-control")

    probe = QLocalSocket()                      # instancia única
    probe.connectToServer(SERVER_NAME)
    if probe.waitForConnected(300):
        probe.disconnectFromServer()
        return 0

    MONO = "Consolas" if WINDOWS else "monospace"
    NO_INST = "No encontré Tomcat. Usa el botón ⋯ → «Agregar carpeta de Tomcat…»."
    try:                                        # botones de los diálogos de Qt en el idioma de la PC
        from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
        qt_tr = QTranslator(app)
        if qt_tr.load(QLocale.system(), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(qt_tr)
    except (ImportError, AttributeError, RuntimeError):
        pass
    dark = app.palette().window().color().lightness() < 128
    app.setStyle("Fusion")
    C = dict(bg="#1f2228", card="#2a2e36", sub="#23272e", border="#3a3f48", text="#e8ecf1", dim="#8b93a0",
             faint="#6f7783", btn="#323741", link="#5cb8ff") if dark else \
        dict(bg="#f4f6f9", card="#ffffff", sub="#f1f3f7", border="#dde2ea", text="#1d232b", dim="#6b7480",
             faint="#97a0ab", btn="#ffffff", link="#1f7ad6")
    STATE = {"active": ("Activo", "#2fd27a" if dark else "#1f9d5c"),
             "starting": ("Iniciando…", "#f0b429"), "stopping": ("Deteniendo…", "#f0b429"),
             "manual": ("Activo (iniciado a mano)", "#f0b429"),
             "failed": ("Falló al iniciar", "#ff6b6b" if dark else "#d64545"),
             "stopped": ("Detenido", C["dim"])}
    QSS = f"""
    QWidget#root {{ background:{C['bg']}; }}
    QLabel {{ color:{C['text']}; }}
    QFrame#card {{ background:{C['card']}; border-radius:14px; border:1px solid {C['border']}; }}
    QFrame#stat {{ background:{C['sub']}; border-radius:10px; }}
    QComboBox {{ background:{C['card']}; color:{C['text']}; border:1px solid {C['border']}; border-radius:8px;
                padding:6px 10px; min-width:130px; }}
    QComboBox QAbstractItemView {{ background:{C['card']}; color:{C['text']}; selection-background-color:#e8762b; }}
    QPushButton {{ background:{C['btn']}; color:{C['text']}; border:1px solid {C['border']}; border-radius:10px;
                  padding:9px 14px; }}
    QPushButton:hover {{ border-color:#e8762b; }}
    QPushButton:disabled {{ color:{C['faint']}; }}
    QPushButton#go {{ background:#2fa865; border:none; color:white; font-weight:bold; font-size:14px; }}
    QPushButton#halt {{ background:#d9534f; border:none; color:white; font-weight:bold; font-size:14px; }}
    QPushButton#go:hover {{ background:#35b871; }}
    QPushButton#halt:hover {{ background:#e0605c; }}
    QFrame#appRow {{ background:{C['sub']}; border-radius:8px; }}
    QFrame#card[drop="true"] {{ border:2px dashed {C['link']}; }}
    QPushButton#small {{ padding:4px 10px; border-radius:7px; }}
    QLineEdit {{ background:{C['card']}; color:{C['text']}; border:1px solid {C['border']}; border-radius:7px;
                padding:5px 8px; }}
    QRadioButton {{ color:{C['text']}; }}
    QScrollArea {{ background:transparent; border:none; }}
    QWidget#appsBox {{ background:transparent; }}
    QPlainTextEdit {{ background:#161a20; color:#c9d4e0; border-radius:10px; padding:8px;
                     font-family:{MONO}; font-size:10pt; }}
    """

    def app_icon():
        icon = QIcon.fromTheme("tomcat-control")
        if not icon.isNull():
            return icon
        if WINDOWS:                                 # el .ico trae cada tamaño dibujado (bandeja de 16 px)
            for d in (getattr(sys, "_MEIPASS", None), os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                   "windows")):
                if d and os.path.isfile(os.path.join(d, "tomcat-control.ico")):
                    return QIcon(os.path.join(d, "tomcat-control.ico"))
        icon = QIcon()
        for size in (16, 22, 24, 32, 48, 64, 128, 256):          # cada tamaño dibujado: nítido en la bandeja
            icon.addPixmap(logo_pixmap(size))
        return icon

    def logo_pixmap(size):
        """El logo (un servidor con orejas de gato), dibujado: igual a tomcat-control.svg, sin archivos."""
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 256, size / 256)
        dark, orange, green = QColor("#2b3440"), QColor("#f29a2e"), QColor("#5fd38a")
        p.setPen(QPen(QColor("#4f5d70"), 5))
        p.setBrush(dark)
        p.drawRoundedRect(QRectF(10, 10, 236, 236), 50, 50)
        p.setPen(Qt.NoPen)
        p.setBrush(orange)
        for pts in (((60, 92), (76, 44), (106, 80)), ((196, 92), (180, 44), (150, 80))):     # orejas
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
            p.drawPath(path)
        for y in (76, 146):                                                                    # dos bandejas
            p.drawRoundedRect(QRectF(52, y, 152, 60), 14, 14)
        for y, on in ((106, True), (176, False)):
            p.setBrush(dark)
            p.drawEllipse(QPointF(80, y), 9, 9)
            p.setBrush(green if on else dark)                                                  # luz de encendido
            p.drawEllipse(QPointF(110, y), 9, 9)
            p.setBrush(dark)
            p.drawRoundedRect(QRectF(134, y - 6, 50, 12), 6, 6)
        p.end()
        return pm

    def dot(color, d=12):
        pm = QPixmap(d, d)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(0, 0, d, d)
        p.end()
        return pm

    def lbl(text="", css=""):
        w = QLabel(text)
        if css:
            w.setStyleSheet(css)
        return w

    def tool_button(text, icon_name):
        b = QPushButton(text)
        icon = QIcon.fromTheme(icon_name)
        if not icon.isNull():
            b.setIcon(icon)
        return b

    class Switch(QAbstractButton):
        """Interruptor moderno (encendido / apagado).
        `changed` se emite solo cuando lo cambia la persona: con el mouse, el teclado o un lector de
        pantalla (la acción «Toggle» de accesibilidad no emite `clicked`). Los cambios hechos por la
        app con setChecked() no lo emiten."""
        changed = Signal(bool)

        def __init__(self, name="", parent=None):
            super().__init__(parent)
            self.setCheckable(True)
            self.setCursor(Qt.PointingHandCursor)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setAccessibleName(name)
            self.setToolTip(name)
            self.busy = False
            self._quiet = False
            self.toggled.connect(self._user_toggled)

        def setChecked(self, on):            # llamado desde la app: no es un cambio de la persona
            self._quiet = True
            try:
                super().setChecked(on)
            finally:
                self._quiet = False

        def _user_toggled(self, on):
            if not self._quiet:
                self.changed.emit(on)

        def sizeHint(self):
            return QSize(46, 26)

        def paintEvent(self, _):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            on = self.isChecked()
            track = QColor("#f0b429") if self.busy else QColor("#2fa865" if on else ("#5a6069" if dark else "#c5ccd6"))
            if not self.isEnabled():
                track.setAlpha(110)
            p.setPen(Qt.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(QRectF(0, 0, 46, 26), 13, 13)
            p.setBrush(QColor("white"))
            p.drawEllipse(QPointF(33 if on else 13, 13), 10, 10)
            if self.hasFocus():                 # se ve cuál está seleccionado al usar el teclado
                p.setBrush(Qt.NoBrush)
                p.setPen(QColor(C["link"]))
                p.drawRoundedRect(QRectF(0.5, 0.5, 45, 25), 12.5, 12.5)
            p.end()

    # --------------------------------------------------------- registro (logs)
    class LogDialog(QDialog):
        def __init__(self, parent, inst):
            super().__init__(parent)
            self.inst = inst
            self.setAttribute(Qt.WA_DeleteOnClose)       # al cerrarla deja de leer los logs
            self.setWindowTitle(f"{APP_NAME} — registro de Tomcat {inst['id']}")
            self.resize(900, 560)
            self.setObjectName("root")
            self.setStyleSheet(QSS)
            v = QVBoxLayout(self)
            self.text = QPlainTextEdit()
            self.text.setReadOnly(True)
            v.addWidget(self.text)
            row = QHBoxLayout()
            row.addWidget(lbl("Se actualiza solo cada 2 segundos.", f"color:{C['dim']};"), 1)
            close = QPushButton("Cerrar")
            close.clicked.connect(self.close)
            row.addWidget(close)
            v.addLayout(row)
            self.timer = QTimer(self, interval=2000, timeout=self.refresh)
            self.timer.start()
            self.refresh()

        def refresh(self):
            bar = self.text.verticalScrollBar()
            at_end = bar.value() >= bar.maximum() - 4
            content = logs(self.inst)
            if content != self.text.toPlainText():
                self.text.setPlainText(content)
                if at_end:
                    bar.setValue(bar.maximum())

    # --------------------------------------------- ventanita de la bandeja (C)
    class TrayPanel(QWidget):
        def __init__(self, mainwin):
            super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            self.main = mainwin
            self.hidden_at = 0.0
            self.setObjectName("root")
            self.setAttribute(Qt.WA_StyledBackground, True)
            self.setStyleSheet(QSS + f"QWidget#root {{ border:1px solid {C['border']}; border-radius:14px; }}")
            self.setFixedWidth(340)
            self.v = QVBoxLayout(self)
            self.v.setContentsMargins(16, 14, 16, 14)
            self.v.setSpacing(10)
            head = QHBoxLayout()
            ic = QLabel()
            ic.setPixmap(app_icon().pixmap(26, 26))
            head.addWidget(ic)
            head.addWidget(lbl(APP_NAME, "font-weight:bold;font-size:13px;"), 1)
            gear = QPushButton("⚙")
            gear.setToolTip("Abrir Tomcat Control")
            gear.setAccessibleName("Abrir la ventana de Tomcat Control")
            gear.setStyleSheet("padding:2px 8px;")
            gear.clicked.connect(lambda: (self.hide(), mainwin.show_window()))
            head.addWidget(gear)
            self.v.addLayout(head)
            self.rows = QVBoxLayout()
            self.rows.setSpacing(8)
            self.v.addLayout(self.rows)
            tools = QHBoxLayout()
            self.b_open = tool_button("Abrir", "internet-web-browser")
            self.b_open.clicked.connect(lambda: mainwin.open_browser(self.target()))
            self.b_logs = tool_button("Logs", "text-x-generic")
            self.b_logs.clicked.connect(lambda: (self.hide(), mainwin.show_logs(self.target())))
            tools.addWidget(self.b_open)
            tools.addWidget(self.b_logs)
            self.v.addLayout(tools)
            self.v.addWidget(lbl("Clic en el interruptor para iniciar o detener", f"color:{C['faint']};font-size:10px;"))
            self.widgets = {}

        def target(self):
            """El Tomcat al que apuntan Abrir y Logs: el primero activo, si no el elegido en la ventana."""
            for inst in self.main.instances:
                if is_running(self.main.states.get(inst["id"], {"state": "stopped"})):
                    return inst
            return self.main.current()

        def rebuild(self):
            while self.rows.count():
                item = self.rows.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self.widgets = {}
            for inst in self.main.instances:
                card = QFrame()
                card.setObjectName("card")
                r = QHBoxLayout(card)
                r.setContentsMargins(12, 10, 12, 10)
                d = QLabel()
                r.addWidget(d)
                t = QVBoxLayout()
                t.setSpacing(0)
                t.addWidget(lbl(f"Tomcat {inst['id']}", "font-weight:bold;"))
                sub = lbl("", f"color:{C['dim']};font-size:10px;")
                t.addWidget(sub)
                r.addLayout(t, 1)
                sw = Switch(f"Iniciar o detener Tomcat {inst['id']}")
                sw.changed.connect(lambda on, i=inst: self.main.toggle(i, on))
                r.addWidget(sw)
                self.rows.addWidget(card)
                self.widgets[inst["id"]] = (d, sub, sw)
            if not self.main.instances:
                self.rows.addWidget(lbl(NO_INST.replace(". ", ".\n", 1), f"color:{C['dim']};"))
            self.refresh()

        def refresh(self):
            for inst in self.main.instances:
                if inst["id"] not in self.widgets:
                    continue
                d, sub, sw = self.widgets[inst["id"]]
                st = self.main.states.get(inst["id"], {"state": "stopped", "port": port_of(inst)})
                text, color = STATE[st["state"]]
                d.setPixmap(dot(color, 10))
                sub.setText(f"{text} · puerto {st['port']}")
                sw.blockSignals(True)
                sw.setChecked(is_running(st))
                sw.busy = st["state"] in ("starting", "stopping") or inst["id"] in self.main.pending
                sw.blockSignals(False)
                sw.update()
            tgt = self.target()
            self.b_open.setText(f"Abrir {self.main.states.get(tgt['id'], {}).get('port', '')}" if tgt else "Abrir")
            self.b_open.setEnabled(bool(tgt))
            self.b_logs.setEnabled(bool(tgt))

        def popup(self):
            self.rebuild()
            self.adjustSize()
            screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
            if screen.availableGeometry() == screen.geometry():
                # En XWayland la posición del mouse puede estar desactualizada: preferir el
                # monitor que tiene el panel de escritorio (donde está la bandeja)
                screen = next((s for s in QGuiApplication.screens()
                               if s.availableGeometry() != s.geometry()), screen)
            full, geo = screen.geometry(), screen.availableGeometry()
            m = 10
            # Esquina junto a la bandeja: según de qué lado esté el panel de escritorio
            if geo.top() > full.top():                                   # panel arriba
                x, y = geo.right() - self.width() - m, geo.top() + m
            elif geo.left() > full.left():                               # panel a la izquierda
                x, y = geo.left() + m, geo.bottom() - self.height() - m
            elif geo.bottom() < full.bottom() or geo.right() < full.right():  # abajo o a la derecha
                x, y = geo.right() - self.width() - m, geo.bottom() - self.height() - m
            else:                                                        # no se sabe: abajo a la derecha
                x, y = full.right() - self.width() - m, full.bottom() - self.height() - 56
            self.move(x, y)
            if QGuiApplication.platformName() == "xcb":
                x11_skip_taskbar(int(self.winId()))
            self.show()
            if QGuiApplication.platformName() == "xcb":
                QTimer.singleShot(0, lambda: x11_skip_taskbar(int(self.winId())))
            self.raise_()
            self.activateWindow()

        def changeEvent(self, ev):
            # Se cierra sola al hacer clic fuera, como las ventanitas de KDE
            if ev.type() == QEvent.ActivationChange and self.isVisible() and not self.isActiveWindow():
                self.hide()
            super().changeEvent(ev)

        def hideEvent(self, ev):
            self.hidden_at = time.monotonic()
            super().hideEvent(ev)

        def keyPressEvent(self, ev):
            if ev.key() == Qt.Key_Escape:
                self.hide()
            else:
                super().keyPressEvent(ev)


    # ------------------------------------------------------ desplegar un WAR (diálogo)
    def size_text(path):
        try:
            n = os.path.getsize(path)
        except OSError:
            return ""
        return f"{n / 1048576:.1f} MB".replace(".", ",") if n >= 1048576 else f"{max(1, n // 1024)} KB"

    class DeployDialog(QDialog):
        """Revisa el WAR (¿javax o jakarta?), deja elegir la dirección y lo despliega."""

        def __init__(self, main, inst, path):
            super().__init__(main)
            self.main, self.inst, self.path = main, inst, path
            self.setObjectName("deploy")
            self.setWindowTitle(f"Desplegar en Tomcat {inst['id']}")
            self.setModal(True)
            self.setMinimumWidth(500)
            self.result_kind = None
            self.major = tomcat_major(inst)
            v = QVBoxLayout(self)
            v.setSpacing(10)
            v.addWidget(lbl(f"<b>{os.path.basename(path)}</b>  <span style='color:{C['dim']}'>"
                            f"{size_text(path)}</span>"))
            folder = lbl(short_path(os.path.dirname(path)), f"color:{C['dim']};font-size:10px;")
            folder.setWordWrap(True)
            v.addWidget(folder)
            self.kind_lbl = lbl("Revisando el WAR…")
            self.kind_lbl.setObjectName("kind")
            self.kind_lbl.setWordWrap(True)
            v.addWidget(self.kind_lbl)
            self.rb_conv = QRadioButton(f"Convertirla para Tomcat {self.major} (va a webapps-javaee) — recomendado")
            self.rb_plain = QRadioButton("Desplegarla sin convertir (lo más probable es que no funcione)")
            self.rb_conv.setChecked(True)
            for rb in (self.rb_conv, self.rb_plain):
                rb.setVisible(False)
                rb.toggled.connect(self.update_state)
                v.addWidget(rb)
            tool_row = QHBoxLayout()
            self.tool_note = lbl("", "color:#e0a12a;")
            self.tool_note.setWordWrap(True)
            tool_row.addWidget(self.tool_note, 1)
            self.b_tool = QPushButton("Solucionar…")
            self.b_tool.setObjectName("small")
            self.b_tool.clicked.connect(self.fix_tool)
            tool_row.addWidget(self.b_tool)
            v.addLayout(tool_row)
            row = QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(lbl(f"http://localhost:{port_of(inst)}/"))
            self.name_edit = QLineEdit(name_for(path))
            self.name_edit.setAccessibleName("Nombre de la app en la dirección")
            self.name_edit.textChanged.connect(self.update_state)
            row.addWidget(self.name_edit, 1)
            v.addLayout(row)
            self.name_note = lbl("", f"color:{C['dim']};font-size:10px;")
            self.name_note.setWordWrap(True)
            v.addWidget(self.name_note)
            self.box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            self.b_ok = self.box.button(QDialogButtonBox.Ok)
            self.box.button(QDialogButtonBox.Cancel).setText("Cancelar")
            self.box.accepted.connect(self.do_deploy)
            self.box.rejected.connect(self.reject)
            v.addWidget(self.box)
            self.setStyleSheet(QSS)
            self.update_state()
            # El WAR se revisa en segundo plano: uno grande puede tardar un par de segundos
            import threading
            self._thread = threading.Thread(target=self._analyze, daemon=True)
            self._thread.start()
            self._timer = QTimer(self, interval=80, timeout=self._check)
            self._timer.start()

        def _analyze(self):
            self._found = war_kind(self.path)

        def _check(self):
            if self._thread.is_alive():
                return
            self._timer.stop()
            self.set_kind(*self._found)

        def set_kind(self, kind, evidence):
            self.result_kind = kind
            where = f" (por ejemplo en <i>{evidence}</i>)" if evidence else ""
            m = self.major
            if kind == "invalid":
                text = "<span style='color:#d64545'>✗ No es un archivo .war válido (no se puede abrir como ZIP).</span>"
            elif kind == "javax" and m and m >= 10:
                text = (f"<span style='color:#e0a12a'>! Esta app es para Tomcat 9 o anterior: usa <b>javax.servlet</b>"
                        f"{where}. Tomcat {m} usa jakarta.servlet.</span>")
            elif kind == "jakarta" and m and m <= 9:
                text = (f"<span style='color:#e0a12a'>! Esta app es para Tomcat 10 o más nuevo: usa <b>jakarta.servlet</b>"
                        f"{where}. En Tomcat {m} no va a funcionar.</span>")
            elif kind == "neutral":
                text = "✓ No trae servlets propios: funciona en cualquier versión de Tomcat."
            else:
                text = f"✓ Hecha para esta versión de Tomcat ({'jakarta' if kind == 'jakarta' else 'javax'}.servlet)."
            self.kind_lbl.setText(text)
            legacy = kind == "javax" and m is not None and m >= 10
            self.rb_conv.setVisible(legacy)
            self.rb_plain.setVisible(legacy)
            self.update_state()
            self.fit()

        def fit(self):
            # Los textos largos ocupan más renglones: el diálogo crece para que no queden cortados
            self.layout().activate()
            self.resize(self.width(), max(self.height(), self.sizeHint().height()))

        def legacy(self):
            return self.rb_conv.isVisible() and self.rb_conv.isChecked()

        def update_state(self):
            name = self.name_edit.text().strip()
            ok = self.result_kind not in (None, "invalid")
            exists = False
            if not valid_app_name(name):
                self.name_note.setText("<span style='color:#d64545'>Usa letras, números, punto, guion o guion bajo "
                                       "(ROOT = la raíz).</span>")
                ok = False
            else:
                exists = any(a["name"] == name for a in apps(self.inst))
                note = f"Va a quedar en http://localhost:{port_of(self.inst)}{context_path(name)}"
                if exists:
                    note += ("<br><span style='color:#e0a12a'>Ya hay una app en esa dirección: se reemplaza y la "
                             "anterior va a la papelera.</span>")
                self.name_note.setText(note)
            tool_missing = self.legacy() and migration_tool(self.inst) is None
            self.tool_note.setText("Falta la herramienta de migración de Apache en lib/: sin ella Tomcat no puede "
                                   "convertir la app." if tool_missing else "")
            self.tool_note.setVisible(tool_missing)
            self.b_tool.setVisible(tool_missing)
            if tool_missing:
                ok = False
            warn = self.result_kind == "jakarta" and self.major is not None and self.major <= 9 or \
                (self.result_kind == "javax" and self.rb_plain.isVisible() and self.rb_plain.isChecked())
            self.b_ok.setText("Reemplazar" if exists else ("Desplegar igual" if warn else "Desplegar"))
            self.b_ok.setEnabled(ok)
            self.exists = exists
            if self.isVisible():
                QTimer.singleShot(0, self.fit)

        def fix_tool(self):
            dlg = ToolDialog(self.main, self.inst)
            dlg.finished.connect(lambda _: self.update_state())
            dlg.open()

        def do_deploy(self):
            if not self.b_ok.isEnabled():
                return
            name = self.name_edit.text().strip()
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                mark = log_mark(self.inst)
                ok, msg, info = deploy(self.inst, self.path, name=name, legacy=self.legacy(), replace=self.exists)
            except OSError as e:                  # p. ej. la papelera no se pudo usar
                ok, msg, info = False, f"No pude mover la versión anterior a la papelera: {e.strerror or e}", {}
            finally:
                QApplication.restoreOverrideCursor()
            if not ok:
                self.main.warn(msg)
                self.update_state()
                return
            self.main.start_watch(self.inst, info, mark)
            self.accept()

    # ------------------------------------------- herramienta de migración (diálogo)
    class ToolDialog(QDialog):
        def __init__(self, main, inst):
            super().__init__(main)
            self.main, self.inst = main, inst
            self.setObjectName("tool")
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.setWindowTitle("Herramienta de migración")
            self.setModal(True)
            self.setMinimumWidth(480)
            self.setStyleSheet(QSS)
            v = QVBoxLayout(self)
            v.setSpacing(10)
            t = lbl(f"Para convertir las apps de Tomcat 9 o anterior (javax), Tomcat {tomcat_major(inst) or ''} "
                    f"necesita la herramienta de migración de Apache "
                    f"(<i>jakartaee-migration-…-shaded.jar</i>) en su carpeta <i>lib</i>. Este Tomcat no la tiene.")
            t.setWordWrap(True)
            v.addWidget(t)
            self.copies = []
            for origin, jar in tool_candidates(skip_dir=inst["dir"]):
                b = QPushButton(f"Copiar la que ya tiene {origin}")
                b.setToolTip(jar)
                b.clicked.connect(lambda _=False, j=jar: self.install_from(j))
                v.addWidget(b)
                self.copies.append(b)
            pick = QPushButton("Elegir el .jar…")
            pick.clicked.connect(self.pick)
            v.addWidget(pick)
            web = QPushButton("Descargarla de la página de Apache")
            web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TOOL_URL)))
            v.addWidget(web)
            hint = lbl("En la página de Apache, descarga el archivo que termina en <i>-shaded.jar</i> y después "
                       "elígelo con «Elegir el .jar…».", f"color:{C['dim']};font-size:10px;")
            hint.setWordWrap(True)
            v.addWidget(hint)
            close = QDialogButtonBox(QDialogButtonBox.Cancel)
            close.button(QDialogButtonBox.Cancel).setText("Cerrar")
            close.rejected.connect(self.reject)
            v.addWidget(close)

        def pick(self):
            jar, _ = QFileDialog.getOpenFileName(self, "Elegir la herramienta de migración",
                                                 downloads_dir(),
                                                 "Archivo JAR (*.jar)")
            if jar:
                self.install_from(jar)

        def install_from(self, jar):
            ok, msg = install_migration_tool(self.inst, jar)
            if not ok:
                self.main.warn(msg)
                return False
            ensure_legacy_dir(self.inst)
            st = self.main.states.get(self.inst["id"], {"state": "stopped"})
            if is_running(st):
                if self.main.ask("Herramienta instalada",
                                 "Listo. Tomcat la carga al reiniciarse: ¿reiniciarlo ahora?", "Reiniciar ahora"):
                    self.main.do(self.inst, "restart")
            else:
                self.main.info("Listo. Tomcat la usa la próxima vez que lo inicies.")
            self.main.refresh_apps(force=True)
            self.accept()
            return True

    # ------------------------------------------------------- ventana principal (A)
    class Main(QMainWindow):
        def __init__(self):
            super().__init__()
            if WINDOWS and os.environ.get("TOMCAT_CONTROL_HOME") is None and FROZEN and \
                    data_dir().startswith(os.path.dirname(sys.executable)):
                self.settings = QSettings(os.path.join(data_dir(), "ajustes.ini"), QSettings.IniFormat)
            else:
                self.settings = QSettings("tomcat-control", "tomcat-control")
            self.settings.setValue("version", APP_VERSION)          # la última versión que se abrió
            self.setWindowTitle(APP_NAME)
            self.setWindowIcon(app_icon())
            if not os.path.exists(CONF):
                try:
                    register_tomcats(detect_tomcats())      # primera vez: buscarlos solo
                except OSError:
                    pass
            ensure_units()                                  # Linux: instalado con el paquete de AUR
            self.instances = load_instances()
            self.states = {}
            self.pending = {}            # id -> (acción, momento) mientras inicia/detiene
            self.bg_busy = set()         # Windows: ids con una acción en curso en otro hilo
            self.bg_done = []            # (id, acción, ok, mensaje, pidió permiso) que dejan esos hilos
            self.permit_hint_shown = False
            self.bg_actions = {}
            self.cpu_prev = {}
            self.live = {}               # id -> (info del proceso, texto de CPU)
            self.quitting = False
            self.java_default = java_version()

            root = QWidget()
            root.setObjectName("root")
            root.setStyleSheet(QSS)
            self.setCentralWidget(root)
            v = QVBoxLayout(root)
            v.setContentsMargins(22, 20, 22, 16)
            v.setSpacing(14)

            head = QHBoxLayout()
            ic = QLabel()
            ic.setPixmap(app_icon().pixmap(42, 42))
            head.addWidget(ic)
            tt = QVBoxLayout()
            tt.setSpacing(0)
            tt.addWidget(lbl(APP_NAME, "font-size:17px;font-weight:bold;"))
            tt.addWidget(lbl("Servidor local de desarrollo", f"color:{C['dim']};font-size:11px;"))
            head.addLayout(tt, 1)
            self.cb = QComboBox()
            for inst in self.instances:
                self.cb.addItem(f"Tomcat {inst['id']}", inst["id"])
            last = self.settings.value("last", "")
            if self.cb.findData(last) >= 0:
                self.cb.setCurrentIndex(self.cb.findData(last))
            self.cb.currentIndexChanged.connect(self.on_select)
            head.addWidget(self.cb)
            self.b_more = QPushButton("⋯")
            self.b_more.setObjectName("small")
            more = "buscar, agregar o quitar Tomcat" + (" y permisos" if WINDOWS else "")
            self.b_more.setToolTip(more[0].upper() + more[1:])
            self.b_more.setAccessibleName("Más opciones: " + more)
            self.more_menu = QMenu(self)
            self.more_menu.aboutToShow.connect(self.fill_more)
            self.b_more.setMenu(self.more_menu)
            head.addWidget(self.b_more)
            v.addLayout(head)

            card = QFrame()
            card.setObjectName("card")
            c = QVBoxLayout(card)
            c.setContentsMargins(20, 16, 20, 16)
            row = QHBoxLayout()
            self.st_dot = QLabel()
            row.addWidget(self.st_dot)
            self.st_text = lbl("", "font-size:24px;font-weight:bold;")
            row.addWidget(self.st_text)
            row.addStretch(1)
            self.st_up = lbl("", f"color:{C['dim']};")
            row.addWidget(self.st_up)
            c.addLayout(row)
            self.st_url = lbl()
            self.st_url.setOpenExternalLinks(True)
            c.addWidget(self.st_url)
            grid = QGridLayout()
            grid.setHorizontalSpacing(10)
            self.stats = {}
            for i, key in enumerate(("Memoria", "CPU", "Apps", "Java")):
                box = QFrame()
                box.setObjectName("stat")
                b = QVBoxLayout(box)
                b.setContentsMargins(10, 8, 10, 8)
                b.addWidget(lbl(key, f"color:{C['dim']};font-size:10px;"))
                val = lbl("—", "font-size:15px;font-weight:bold;")
                b.addWidget(val)
                self.stats[key] = val
                grid.addWidget(box, 0, i)
            c.addSpacing(6)
            c.addLayout(grid)
            v.addWidget(card)

            acts = QHBoxLayout()
            self.b_main = QPushButton()
            self.b_main.setMinimumHeight(46)
            self.b_main.clicked.connect(self.on_main)
            acts.addWidget(self.b_main, 2)
            self.b_restart = QPushButton("⟳  Reiniciar")
            self.b_restart.setMinimumHeight(46)
            self.b_restart.clicked.connect(lambda: self.do(self.current(), "restart"))
            acts.addWidget(self.b_restart, 1)
            v.addLayout(acts)

            tools = QHBoxLayout()
            self.b_web = tool_button("Navegador", "internet-web-browser")
            self.b_web.clicked.connect(lambda: self.open_browser(self.current()))
            b_log = tool_button("Logs", "text-x-generic")
            b_log.clicked.connect(lambda: self.show_logs(self.current()))
            b_dir = tool_button("Carpeta", "folder")
            b_dir.clicked.connect(lambda: self.current() and
                                  QDesktopServices.openUrl(QUrl.fromLocalFile(self.current()["dir"])))
            for b in (self.b_web, b_log, b_dir):
                tools.addWidget(b)
            v.addLayout(tools)

            # ---- Aplicaciones: lista, agregar (buscar o arrastrar) y eliminar
            self.apps_card = QFrame()
            self.apps_card.setObjectName("card")
            a = QVBoxLayout(self.apps_card)
            a.setContentsMargins(16, 12, 16, 12)
            a.setSpacing(8)
            ah = QHBoxLayout()
            self.apps_title = lbl("Aplicaciones", "font-weight:bold;")
            ah.addWidget(self.apps_title, 1)
            self.b_add = tool_button("Agregar WAR…", "list-add")
            self.b_add.setObjectName("small")
            self.b_add.setAccessibleName("Buscar un archivo WAR para desplegarlo")
            self.b_add.clicked.connect(self.browse_war)
            ah.addWidget(self.b_add)
            a.addLayout(ah)
            self.apps_area = QScrollArea()
            self.apps_area.setWidgetResizable(True)
            self.apps_box = QWidget()
            self.apps_box.setObjectName("appsBox")
            self.apps_rows = QVBoxLayout(self.apps_box)
            self.apps_rows.setContentsMargins(0, 0, 0, 0)
            self.apps_rows.setSpacing(4)
            self.apps_area.setWidget(self.apps_box)
            a.addWidget(self.apps_area)
            self.drop_hint = lbl("También puedes arrastrar archivos .war a esta ventana.",
                                 f"color:{C['faint']};font-size:10px;")
            a.addWidget(self.drop_hint)
            self.deploy_msg = lbl("", "font-size:11px;")
            self.deploy_msg.setObjectName("deployMsg")
            self.deploy_msg.setWordWrap(True)
            self.deploy_msg.setTextFormat(Qt.RichText)
            self.deploy_msg.linkActivated.connect(self.on_msg_link)
            self.deploy_msg.hide()
            a.addWidget(self.deploy_msg)
            self.jee_row = QWidget()
            jr = QHBoxLayout(self.jee_row)
            jr.setContentsMargins(0, 2, 0, 0)
            self.jee_text = lbl("", f"color:{C['dim']};font-size:11px;")
            self.jee_text.setWordWrap(True)
            jr.addWidget(self.jee_text, 1)
            self.b_jee = QPushButton()
            self.b_jee.setObjectName("small")
            self.b_jee.clicked.connect(self.on_jee)
            jr.addWidget(self.b_jee)
            self.jee_row.hide()                       # se muestra solo con Tomcat 10 o más nuevo
            a.addWidget(self.jee_row)
            v.addWidget(self.apps_card)
            self.setAcceptDrops(True)
            self.apps_sig = None
            self.jee_mode = "open"
            self.watches = []
            self.deploy_queue = []
            self.removing = set()

            opts = QFrame()
            opts.setObjectName("card")
            o = QVBoxLayout(opts)
            o.setContentsMargins(18, 10, 18, 10)
            t_boot = "Iniciar este Tomcat al encender la PC"
            t_tray = "Al cerrar, seguir en la bandeja si Tomcat está activo"
            t_warn = "Avisarme si Tomcat se detiene solo"
            self.sw_boot = Switch(t_boot)
            self.sw_boot.changed.connect(self.set_boot)
            self.sw_tray = Switch(t_tray)
            self.sw_tray.setChecked(self.settings.value("tray", "true") == "true")
            self.sw_tray.changed.connect(lambda on: self.settings.setValue("tray", "true" if on else "false"))
            self.sw_warn = Switch(t_warn)
            self.sw_warn.setChecked(self.settings.value("warn", "true") == "true")
            self.sw_warn.changed.connect(lambda on: self.settings.setValue("warn", "true" if on else "false"))
            for text, sw in ((t_boot, self.sw_boot), (t_tray, self.sw_tray), (t_warn, self.sw_warn)):
                r = QHBoxLayout()
                label = lbl(text)
                label.setBuddy(sw)
                r.addWidget(label, 1)
                r.addWidget(sw)
                o.addLayout(r)
            v.addWidget(opts)
            v.addStretch(1)
            self.footer = lbl("", f"color:{C['faint']};font-size:10px;")
            self.footer.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.addWidget(self.footer)
            self.setFixedWidth(500)

            self.empty_note = None
            self.need_inst = (card, self.b_main, self.b_restart, self.b_web, b_log, b_dir, opts, self.apps_card)
            if not self.instances:
                for w in self.need_inst:
                    w.setEnabled(False)
                self.footer.setText(NO_INST)

            self.tray = None
            self.panel = TrayPanel(self)
            if QSystemTrayIcon.isSystemTrayAvailable():
                self.tray = QSystemTrayIcon(app_icon(), self)
                menu = QMenu()
                self.tray_menu = menu
                menu.aboutToShow.connect(self.fill_menu)
                self.tray.setContextMenu(menu)
                self.tray.activated.connect(self.on_tray)
                self.tray.show()
                self.fill_menu()

            self.server = QLocalServer(self)
            QLocalServer.removeServer(SERVER_NAME)
            self.server.newConnection.connect(self.on_second_instance)
            self.server.listen(SERVER_NAME)

            if WINDOWS:
                global ADMIN_HWND
                ADMIN_HWND = int(self.winId())
            self.timer = QTimer(self, interval=2000, timeout=self.poll)
            self.timer.start()
            self.poll()

        # ---- datos
        def current(self):
            iid = self.cb.currentData()
            return next((i for i in self.instances if i["id"] == iid), None)

        def on_select(self):
            if self.current():
                self.settings.setValue("last", self.current()["id"])
            self.refresh_ui()
            self.refresh_apps(force=True)

        def poll(self):
            self.collect_bg()
            now = time.time()
            for inst in self.instances:
                old = self.states.get(inst["id"])
                st = status(inst)
                pend = self.pending.get(inst["id"])
                if pend and inst["id"] in self.bg_busy:
                    pass                                     # todavía esperando a Windows (o al permiso)
                elif pend:
                    action, since = pend
                    failed = action == "start" and st["state"] in ("failed", "stopped") and now - since > 3
                    done = (action == "start" and st["state"] == "active") or \
                           (action == "stop" and st["state"] in ("stopped", "failed"))
                    if done or failed or now - since > 60:
                        self.pending.pop(inst["id"])
                        if action == "start" and st["state"] == "active":
                            self.notify(f"Tomcat {inst['id']} iniciado", f"http://localhost:{st['port']}")
                        elif failed:
                            self.notify(f"Tomcat {inst['id']} no pudo iniciar", "Revisa los logs para ver el error.")
                        elif not done:
                            self.notify(f"Tomcat {inst['id']} no respondió", "Revisa los logs.")
                elif old and is_running(old) and st["state"] in ("stopped", "failed") \
                        and self.settings.value("warn", "true") == "true":
                    self.notify(f"Tomcat {inst['id']} se detuvo",
                                "Falló al iniciar: revisa los logs." if st["state"] == "failed" else "")
                self.states[inst["id"]] = st
                info = None
                if st.get("pid") and is_running(st):
                    info = proc_info(st["pid"], inst) if WINDOWS else proc_info(st["pid"])
                cpu = "…"
                if info:
                    prev = self.cpu_prev.get(inst["id"])
                    mono = time.monotonic()
                    if prev and prev[0] == st["pid"] and mono > prev[2]:
                        cpu = cpu_text(cpu_percent(prev[1], info["cpu_s"], mono - prev[2]))
                    self.cpu_prev[inst["id"]] = (st["pid"], info["cpu_s"], mono)
                self.live[inst["id"]] = (info, cpu)
            self.refresh_ui()
            self.refresh_apps()
            self.check_watches()
            if self.panel.isVisible():
                self.panel.refresh()

        def refresh_ui(self):
            inst = self.current()
            running = [i for i in self.instances if is_running(self.states.get(i["id"], {"state": "stopped"}))]
            if self.tray:
                tip = APP_NAME + (" — " + ", ".join(f"Tomcat {i['id']} activo" for i in running) if running
                                  else " — ningún Tomcat activo")
                self.tray.setToolTip(tip)
            if not inst:
                return
            st = self.states.get(inst["id"], {"state": "stopped", "pid": None, "port": port_of(inst)})
            pend = self.pending.get(inst["id"])
            state = {"start": "starting", "stop": "stopping"}.get(pend[0]) if pend else st["state"]
            if pend and pend[0] == "start" and st["state"] == "active":
                state = "active"
            text, color = STATE[state]
            self.st_dot.setPixmap(dot(color, 16))
            self.st_text.setText(text)
            self.st_text.setStyleSheet(f"font-size:24px;font-weight:bold;color:{color};")
            url = f"http://localhost:{st['port']}"
            self.st_url.setText(f"<a style='color:{C['link']};text-decoration:none' href='{url}'>{url}</a>")
            info, cpu = self.live.get(inst["id"], (None, "…"))
            if info and is_running(st):
                self.st_up.setText(f"hace {human_time(info['uptime'])}")
                self.stats["Memoria"].setText(f"{info['rss_mb']:.0f} MB")
                self.stats["CPU"].setText(cpu)
                self.stats["Java"].setText(info["java"] or self.java_default or "—")
            else:
                self.st_up.setText("")
                self.stats["Memoria"].setText("—")
                self.stats["CPU"].setText("—")
                self.stats["Java"].setText(self.java_default or "—")
            self.stats["Apps"].setText(str(len(self.visible_apps(inst))))
            busy = state in ("starting", "stopping")
            run_now = is_running(st) or state == "starting"
            self.b_main.setObjectName("halt" if run_now else "go")
            self.b_main.setText("■  Detener" if run_now else "▶  Iniciar")
            self.b_main.setEnabled(not busy)
            self.b_main.style().unpolish(self.b_main)
            self.b_main.style().polish(self.b_main)
            self.b_restart.setEnabled(run_now and not busy)
            self.b_web.setEnabled(st["state"] in ("active", "manual"))
            self.sw_boot.blockSignals(True)
            if inst["id"] not in self.bg_busy:
                self.sw_boot.setChecked(enabled(inst))
            self.sw_boot.busy = inst["id"] in self.bg_busy and "enable" == self.bg_action(inst["id"])
            self.sw_boot.blockSignals(False)
            self.sw_boot.update()
            pid = f"  ·  PID {st['pid']}" if st.get("pid") and is_running(st) else ""
            svc = f"  ·  servicio {inst['service']}" if inst.get("service") else ""
            self.footer.setText(f"{short_path(inst['dir'])}  ·  puerto {st['port']}{svc}{pid}")

        # ---- acciones
        def do(self, inst, action):
            if not inst:
                return
            st = self.states.get(inst["id"]) or status(inst)
            if action == "start" and st["state"] == "stopped" and listening(st["port"]):
                QMessageBox.warning(self, APP_NAME, f"El puerto {st['port']} ya está en uso por otro programa "
                                    f"(¿otro Tomcat?).\nDetenlo o cambia el puerto en "
                                    f"{os.path.join(inst['dir'], 'conf', 'server.xml')}")
                return
            if WINDOWS:
                # En otro hilo: Windows puede tardar o mostrar su aviso de permiso (UAC)
                if inst["id"] in self.bg_busy:
                    return
                self.pending[inst["id"]] = ("stop" if action == "stop" else "start", time.time())
                fn = {"start": start, "stop": stop, "restart": restart}[action]
                self.run_bg(inst, action, lambda: fn(inst))
            elif action == "restart":
                self.pending[inst["id"]] = ("start", time.time())
                subprocess.Popen(["systemctl", "--user", "restart", unit(inst)],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif action == "start":
                self.pending[inst["id"]] = ("start", time.time())
                start(inst)
            else:
                self.pending[inst["id"]] = ("stop", time.time())
                stop(inst)
            self.refresh_ui()
            if self.panel.isVisible():
                self.panel.refresh()
            QTimer.singleShot(700, self.poll)

        def bg_action(self, iid):
            return self.bg_actions.get(iid)

        def run_bg(self, inst, action, fn):
            import threading
            self.bg_busy.add(inst["id"])
            self.bg_actions[inst["id"]] = action
            before = ELEVATIONS

            def work():
                try:
                    ok, msg = fn()
                except Exception as e:                       # que nunca quede trabado en «Iniciando…»
                    ok, msg = False, f"Error inesperado: {e}"
                self.bg_done.append((inst["id"], action, ok, msg, ELEVATIONS != before))
            threading.Thread(target=work, daemon=True).start()
            QTimer.singleShot(300, self.collect_bg)

        def collect_bg(self):
            again = False
            while self.bg_done:
                iid, action, ok, msg, elevated = self.bg_done.pop(0)
                self.bg_busy.discard(iid)
                inst = next((i for i in self.instances if i["id"] == iid), None)
                if action in ("start", "stop", "restart"):
                    if ok and iid in self.pending:
                        self.pending[iid] = (self.pending[iid][0], time.time())    # desde ahora cuenta el tiempo
                    elif not ok:
                        self.pending.pop(iid, None)
                if not ok and msg:
                    self.warn(msg)
                elif ok and action in ("enable", "permit") and msg:
                    self.notify(APP_NAME, msg)
                if ok and elevated and inst and inst.get("service") and action != "permit" \
                        and not self.permit_hint_shown:
                    self.permit_hint_shown = True
                    self.notify("Para no dar permiso cada vez",
                                "Menú ⋯ → «Permitir sin pedir permiso de administrador».")
                again = True
            if again:
                self.refresh_ui()
                if self.panel.isVisible():
                    self.panel.refresh()
            if self.bg_busy:
                QTimer.singleShot(500, self.collect_bg)

        def set_boot(self, on):
            inst = self.current()
            if not inst:
                return
            if WINDOWS:
                self.sw_boot.busy = True
                self.run_bg(inst, "enable", lambda: set_enabled(inst, on))
            else:
                set_enabled(inst, on)
            self.refresh_ui()

        # ---- buscar, agregar y quitar Tomcat; permisos (Windows)
        def fill_more(self):
            m = self.more_menu
            m.clear()
            m.addAction("Buscar Tomcat en esta PC").triggered.connect(self.search_tomcats)
            m.addAction("Agregar carpeta de Tomcat…").triggered.connect(self.add_tomcat)
            inst = self.current()
            if inst:
                m.addAction(f"Quitar «Tomcat {inst['id']}» de la lista").triggered.connect(self.remove_tomcat)
            if inst and WINDOWS:
                m.addSeparator()
                a = m.addAction("Permitir sin pedir permiso de administrador")
                need = needs_permit(inst)
                a.setEnabled(need and inst["id"] not in self.bg_busy)
                if not need:
                    a.setText("Permitir sin pedir permiso de administrador (ya está)")
                a.triggered.connect(self.permit)
            m.addSeparator()
            m.addAction(f"Acerca de {APP_NAME} {APP_VERSION}").triggered.connect(
                lambda: QDesktopServices.openUrl(QUrl(APP_URL)))

        def reload_instances(self, select=None):
            self.instances = load_instances()
            cur = select or self.cb.currentData()
            self.cb.blockSignals(True)
            self.cb.clear()
            for i in self.instances:
                self.cb.addItem(f"Tomcat {i['id']}", i["id"])
            if self.cb.findData(cur) >= 0:
                self.cb.setCurrentIndex(self.cb.findData(cur))
            self.cb.blockSignals(False)
            for w in self.need_inst:
                w.setEnabled(bool(self.instances))
            self.states = {k: v for k, v in self.states.items() if any(i["id"] == k for i in self.instances)}
            if not self.instances:
                self.footer.setText(NO_INST)
            self.on_select()
            self.poll()

        def search_tomcats(self):
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                added = register_tomcats(detect_tomcats())
            except OSError as e:
                added = None
                err = str(e)
            finally:
                QApplication.restoreOverrideCursor()
            if added is None:
                self.warn(f"No pude guardar la lista: {err}")
                return
            self.reload_instances(select=added[0]["id"] if added else None)
            if added:
                text = "Encontré:\n\n" + "\n".join(
                    f"  Tomcat {i['id']}" + (f" (servicio {i['service']})" if i.get("service") else " (portable)") +
                    f"\n      {i['dir']}" for i in added)
                probs = [] if WINDOWS else [p for p in (l_write_problem(i["dir"]) for i in added) if p]
                (self.warn if probs else self.info)(text + "".join(f"\n\n{p}" for p in probs))
            else:
                distro = [] if WINDOWS else distro_tomcats()
                self.info("No encontré Tomcat nuevos." + ("" if self.instances else
                          "\nSi está en otra carpeta, usa «Agregar carpeta de Tomcat…».") +
                          (f"\n\nEl Tomcat que instalaste con los paquetes de tu distribución ({', '.join(distro)}) "
                           "funciona como servicio del sistema y no se maneja desde aquí. Tomcat Control maneja "
                           "los que descargas de tomcat.apache.org en una carpeta." if distro else ""))

        def add_tomcat(self):
            d = QFileDialog.getExistingDirectory(self, "Elegir la carpeta de Tomcat (la que tiene bin, conf y lib)",
                                                 os.path.expanduser("~"))
            if not d:
                return
            ok, msg = add_tomcat_dir(d)
            if not ok:
                self.warn(msg)
                return
            match = next((i for i in load_instances() if norm_path(i["dir"]) == norm_path(d)), None)
            self.reload_instances(select=match["id"] if match else None)
            (self.warn if not WINDOWS and l_write_problem(d) else self.info)(msg)

        def remove_tomcat(self):
            inst = self.current()
            if inst and self.ask("Quitar de la lista",
                                 f"¿Quitar «Tomcat {inst['id']}» de Tomcat Control?\n\n{inst['dir']}\n\n" +
                                 ("No se borra nada: la carpeta y el servicio quedan como están. " if WINDOWS else
                                  "Si está iniciado, se detiene. No se borra nada de la carpeta. ") +
                                 "Lo puedes volver a agregar cuando quieras.", "Quitar"):
                if not WINDOWS:
                    QApplication.setOverrideCursor(Qt.WaitCursor)       # detenerlo puede tardar unos segundos
                try:
                    unregister(inst["id"])
                finally:
                    if not WINDOWS:
                        QApplication.restoreOverrideCursor()
                self.reload_instances()

        def permit(self):
            inst = self.current()
            if not inst:
                return
            what = (f"iniciar y detener el servicio «{inst['service']}» y " if inst.get("service") else "")
            if self.ask("Permitir sin pedir permiso",
                        f"Windows va a pedir permiso de administrador una sola vez.\n\nDespués tu usuario podrá "
                        f"{what}agregar o quitar aplicaciones en\n{inst['dir']}\nsin que vuelva a preguntar.\n\n"
                        "Solo para tu usuario. No permite cambiar ni borrar el servicio.", "Continuar"):
                self.run_bg(inst, "permit", lambda: w_permit(inst))

        def on_main(self):
            inst = self.current()
            st = self.states.get(inst["id"], {"state": "stopped"})
            self.do(inst, "stop" if is_running(st) else "start")

        def toggle(self, inst, on):
            self.do(inst, "start" if on else "stop")

        def open_browser(self, inst):
            if inst:
                QDesktopServices.openUrl(QUrl(f"http://localhost:{port_of(inst)}"))

        def show_logs(self, inst):
            if inst:
                LogDialog(self, inst).show()


        # ---- aplicaciones
        def ask(self, title, text, ok_text):
            box = QMessageBox(QMessageBox.Question, title, text, parent=self)
            yes = box.addButton(ok_text, QMessageBox.AcceptRole)
            box.addButton("Cancelar", QMessageBox.RejectRole)
            box.exec()
            return box.clickedButton() is yes

        def warn(self, text):
            QMessageBox.warning(self, APP_NAME, text)

        def info(self, text):
            QMessageBox.information(self, APP_NAME, text)

        def visible_apps(self, inst):
            # Las que se están eliminando (Tomcat todavía borra su carpeta) ya no se muestran
            return [a for a in apps(inst) if not (a["name"] in self.removing and a["dir"]
                                                  and not (a["war"] or a["legacy"] or a["xml"]))]

        def refresh_apps(self, force=False):
            inst = self.current()
            if not inst:
                return
            st = self.states.get(inst["id"], {"state": "stopped"})
            running = is_running(st)
            lst = self.visible_apps(inst)
            sig = (inst["id"], running, st.get("port"), tuple(tuple(sorted(x.items())) for x in lst))
            if sig != self.apps_sig or force:
                self.apps_sig = sig
                self.build_app_rows(inst, lst, running, st.get("port") or port_of(inst))
            self.refresh_jee(inst)

        def build_app_rows(self, inst, lst, running, port):
            while self.apps_rows.count():
                item = self.apps_rows.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self.apps_title.setText(f"Aplicaciones ({len(lst)})")
            for app in lst:
                row = QFrame()
                row.setObjectName("appRow")
                h = QHBoxLayout(row)
                h.setContentsMargins(10, 6, 6, 6)
                t = QVBoxLayout()
                t.setSpacing(0)
                t.addWidget(lbl(app["name"], "font-weight:bold;"))
                tags = []
                if app["builtin"]:
                    tags.append("viene con Tomcat")
                if app["legacy"] and app["war"]:
                    tags.append("convertida desde Tomcat 9")
                elif app["legacy"]:
                    tags.append("esperando que Tomcat la convierta" if running else "se convierte al iniciar Tomcat")
                if app["xml"] and not (app["war"] or app["dir"]):
                    tags.append("configurada en conf/")
                sub = lbl("  ·  ".join([app["path"]] + tags), f"color:{C['dim']};font-size:10px;")
                t.addWidget(sub)
                h.addLayout(t, 1)
                b_open = QPushButton("Abrir")
                b_open.setObjectName("small")
                b_open.setAccessibleName(f"Abrir {app['name']} en el navegador")
                b_open.setEnabled(running)
                url = f"http://localhost:{port}{app['path']}"
                b_open.clicked.connect(lambda _=False, u=url: QDesktopServices.openUrl(QUrl(u)))
                h.addWidget(b_open)
                b_del = QPushButton("Eliminar…")
                b_del.setObjectName("small")
                b_del.setAccessibleName(f"Eliminar {app['name']}")
                b_del.clicked.connect(lambda _=False, n=app["name"]: self.remove_app(n))
                h.addWidget(b_del)
                row.setProperty("app", app["name"])
                self.apps_rows.addWidget(row)
            if not lst:
                text = "Todavía no hay apps. Agrega un archivo .war."
                if WINDOWS and not dir_readable(host_config(inst)["app_base"]):
                    text = ("Tu usuario no puede ver las apps de este Tomcat (el instalador limita la carpeta "
                            "a los administradores). Botón ⋯ → «Permitir sin pedir permiso de administrador».")
                note = lbl(text, f"color:{C['dim']};")
                note.setWordWrap(True)
                self.apps_rows.addWidget(note)
            self.apps_rows.addStretch(1)
            # Alto justo para hasta 3 apps; con más, se desplaza. (Se suma a mano: las filas recién
            # agregadas todavía no se muestran y el layout no las contaría.)
            items = [self.apps_rows.itemAt(i).widget() for i in range(self.apps_rows.count())]
            hints = [w.sizeHint().height() for w in items if w]
            total = sum(hints) + self.apps_rows.spacing() * max(0, len(hints) - 1)
            self.apps_area.setFixedHeight(min(total, 156) + 2)

        def refresh_jee(self, inst):
            if not supports_legacy(inst):
                self.jee_row.hide()
                return
            self.jee_row.show()
            if migration_tool(inst) is None:
                self.jee_mode = "tool"
                self.jee_text.setText("<span style='color:#e0a12a'>! Apps de Tomcat 9 (javax): falta la herramienta "
                                      "de migración en lib/ para que Tomcat las convierta.</span>")
                self.b_jee.setText("Solucionar…")
            elif not os.path.isdir(host_config(inst)["legacy_base"]):
                self.jee_mode = "create"
                self.jee_text.setText(f"Apps de Tomcat 9 (javax): Tomcat {tomcat_major(inst)} las convierte solo si "
                                      f"van en la carpeta webapps-javaee.")
                self.b_jee.setText("Crear la carpeta")
            else:
                self.jee_mode = "open"
                self.jee_text.setText("✓ webapps-javaee lista: lo que pongas ahí, Tomcat lo convierte y lo despliega.")
                self.b_jee.setText("Abrir carpeta")
            self.b_jee.setAccessibleName(self.b_jee.text().rstrip("…") + " (webapps-javaee)")

        def on_jee(self):
            inst = self.current()
            if not inst:
                return
            if self.jee_mode == "tool":
                ToolDialog(self, inst).open()
            elif self.jee_mode == "create":
                ok, msg = ensure_legacy_dir(inst)
                if not ok:
                    self.warn(msg)
                self.refresh_apps(force=True)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(host_config(inst)["legacy_base"]))

        def browse_war(self):
            start = self.settings.value("war_dir", "") or os.path.expanduser("~")
            paths, _ = QFileDialog.getOpenFileNames(self, "Elegir el WAR para desplegar", start,
                                                    "Aplicaciones web (*.war *.WAR)")
            if paths:
                self.settings.setValue("war_dir", os.path.dirname(paths[0]))
                self.deploy_files(paths)

        @staticmethod
        def war_paths(mime):
            if not mime.hasUrls():
                return []
            return [u.toLocalFile() for u in mime.urls()
                    if u.isLocalFile() and u.toLocalFile().lower().endswith(".war")]

        def dragEnterEvent(self, ev):
            if self.current() and self.war_paths(ev.mimeData()):
                ev.acceptProposedAction()
                self.apps_card.setProperty("drop", True)
                self.apps_card.style().unpolish(self.apps_card)
                self.apps_card.style().polish(self.apps_card)
            else:
                ev.ignore()

        def dragMoveEvent(self, ev):
            if self.war_paths(ev.mimeData()):
                ev.acceptProposedAction()

        def dragLeaveEvent(self, ev):
            self.apps_card.setProperty("drop", False)
            self.apps_card.style().unpolish(self.apps_card)
            self.apps_card.style().polish(self.apps_card)

        def dropEvent(self, ev):
            self.dragLeaveEvent(ev)
            paths = self.war_paths(ev.mimeData())
            if paths:
                ev.acceptProposedAction()
                self.deploy_files(paths)

        def deploy_files(self, paths):
            self.deploy_queue.extend(paths)
            if not self.findChild(QDialog, "deploy"):
                self.next_deploy()

        def next_deploy(self):
            inst = self.current()
            if not inst or not self.deploy_queue:
                self.deploy_queue = []
                return
            dlg = DeployDialog(self, inst, self.deploy_queue.pop(0))
            dlg.setAttribute(Qt.WA_DeleteOnClose)
            dlg.finished.connect(lambda _: QTimer.singleShot(0, self.next_deploy))
            dlg.open()

        def start_watch(self, inst, info, mark):
            war = info["converted"] if info["legacy"] else info["war"]
            self.watches = [w for w in self.watches if not (w["id"] == inst["id"] and w["name"] == info["name"])]
            self.watches.append({"id": inst["id"], "name": info["name"], "path": info["path"], "war": war,
                                 "legacy": info["legacy"], "mark": mark, "since": None})
            self.set_msg(f"Copiada <b>{info['name']}</b>. Esperando a Tomcat…")
            self.refresh_apps(force=True)
            self.check_watches()

        def set_msg(self, html):
            self.deploy_msg.setText(html)
            self.deploy_msg.setVisible(bool(html))

        def check_watches(self):
            now = time.time()
            for w in list(self.watches):
                inst = next((i for i in self.instances if i["id"] == w["id"]), None)
                if not inst:
                    self.watches.remove(w)
                    continue
                st = self.states.get(inst["id"]) or status(inst)
                url = f"http://localhost:{st.get('port') or port_of(inst)}{w['path']}"
                if not is_running(st):
                    w["since"] = None
                    self.set_msg(f"<b>{w['name']}</b> se despliega cuando inicies Tomcat {inst['id']}.")
                    continue
                if w["since"] is None:
                    w["since"] = now
                    if not host_config(inst)["auto_deploy"]:
                        self.set_msg(f"Tomcat {inst['id']} no toma apps nuevas mientras está encendido (autoDeploy "
                                     f"desactivado en server.xml). <a href='restart:{inst['id']}'>Reiniciar Tomcat</a>")
                        w["since"] = now + 3600              # esperar al reinicio
                        continue
                prog = deploy_progress(read_log_since(inst, w["mark"]), w["war"], w["path"], w["legacy"])
                link = f"<a style='color:{C['link']}' href='{url}'>{url}</a>"
                logs_link = f"<a style='color:{C['link']}' href='logs:{inst['id']}'>Ver el registro</a>"
                done = True
                if prog == "ok":
                    self.set_msg(f"<span style='color:#2fa865'>✓</span> <b>{w['name']}</b> lista: {link}")
                    self.notify(f"{w['name']} lista", url)
                elif prog == "failed":
                    self.set_msg(f"<span style='color:#d64545'>✗</span> Tomcat no pudo iniciar <b>{w['name']}</b>. "
                                 f"{logs_link}")
                    self.notify(f"{w['name']} no pudo iniciar", "Revisa el registro de Tomcat.")
                elif prog == "migration-failed":
                    self.set_msg(f"<span style='color:#d64545'>✗</span> Tomcat no pudo convertir <b>{w['name']}</b>: "
                                 f"falta la herramienta de migración. <a style='color:{C['link']}' "
                                 f"href='tool:{inst['id']}'>Solucionar</a>")
                elif now - w["since"] > 120:
                    self.set_msg(f"Tomcat todavía no terminó de desplegar <b>{w['name']}</b>. {logs_link}")
                else:
                    done = False
                    self.set_msg(("Tomcat está convirtiendo y desplegando " if w["legacy"] else "Desplegando ")
                                 + f"<b>{w['name']}</b>…")
                if done:
                    self.watches.remove(w)
                    self.refresh_apps(force=True)

        def on_msg_link(self, link):
            kind, _, iid = link.partition(":")
            inst = next((i for i in self.instances if i["id"] == iid), None)
            if kind == "logs" and inst:
                self.show_logs(inst)
            elif kind == "tool" and inst:
                ToolDialog(self, inst).open()
            elif kind == "restart" and inst:
                self.do(inst, "restart")
            elif kind in ("http", "https"):
                QDesktopServices.openUrl(QUrl(link))

        def remove_app(self, name):
            inst = self.current()
            if not inst:
                return
            files = app_files(inst, name)
            st = self.states.get(inst["id"], {"state": "stopped"})
            running = is_running(st)
            shown = [os.path.relpath(p, inst["dir"]) if norm_path(p).startswith(norm_path(inst["dir"]) + os.sep)
                     else short_path(p) for k in ("legacy", "xml", "war", "dir") for p in files[k]]
            text = f"¿Mover «{name}» ({context_path(name)}) a la papelera?\n\n" + "\n".join("  " + p for p in shown)
            if name.split("##")[0] in BUILTIN_APPS:
                text += ("\n\nEsta app viene con Tomcat. Si la quitas, se puede recuperar desde la papelera o "
                         "volviendo a descargar Tomcat.")
            if running:
                text += "\n\nTomcat la desactiva en unos segundos."
            if not self.ask("Eliminar aplicación", text, "Mover a la papelera"):
                return
            try:
                moved, pending = undeploy(inst, name, running)
            except OSError as e:
                self.warn(f"No pude mover {e.filename or name} a la papelera: {e.strerror or e}.\nNo se borró nada más.")
                self.refresh_apps(force=True)
                return
            self.set_msg(f"«{name}» está en la papelera.")
            if pending:
                # Tomcat borra la carpeta desplegada al desactivar la app; si no lo hizo, va a la papelera
                self.removing.add(name)
                QTimer.singleShot(20000, lambda d=pending, n=name: self.cleanup_dir(d, n))
            self.refresh_apps(force=True)

        def cleanup_dir(self, d, name):
            self.removing.discard(name)
            if os.path.isdir(d) and not os.path.exists(d + ".war"):
                try:
                    trash(d)
                except OSError:
                    pass
            self.refresh_apps(force=True)

        # ---- bandeja y ventana
        def fill_menu(self):
            m = self.tray_menu
            m.clear()
            m.addAction(app_icon(), "Abrir Tomcat Control").triggered.connect(self.show_window)
            m.addSeparator()
            for inst in self.instances:
                st = self.states.get(inst["id"], {"state": "stopped", "port": port_of(inst)})
                a = m.addAction(f"Tomcat {inst['id']}  ·  {STATE[st['state']][0]}")
                a.setCheckable(True)
                a.setChecked(is_running(st))
                a.triggered.connect(lambda on, i=inst: self.toggle(i, on))
            m.addSeparator()
            m.addAction("Salir").triggered.connect(self.quit_app)

        def on_tray(self, reason):
            if reason == QSystemTrayIcon.Trigger:
                # Si el clic en el ícono acaba de cerrarla (al perder el foco), no reabrir
                if self.panel.isVisible():
                    self.panel.hide()
                elif time.monotonic() - self.panel.hidden_at > 0.35:
                    self.panel.popup()
            elif reason == QSystemTrayIcon.DoubleClick:
                self.show_window()

        def show_window(self):
            self.showNormal()
            self.raise_()
            self.activateWindow()

        def notify(self, title, text):
            if self.tray:
                self.tray.showMessage(title, text, app_icon(), 4000)

        def on_second_instance(self):
            conn = self.server.nextPendingConnection()
            if conn:
                conn.disconnectFromServer()
            self.show_window()

        def closeEvent(self, ev):
            running = [i for i in self.instances if is_running(self.states.get(i["id"], {"state": "stopped"}))]
            if not self.quitting and self.tray and running and self.settings.value("tray", "true") == "true":
                ev.ignore()
                self.hide()
                self.notify("Tomcat sigue en ejecución",
                            ", ".join(f"Tomcat {i['id']}" for i in running) +
                            " — Tomcat Control queda junto al reloj.")
                return
            self.quit_app()
            super().closeEvent(ev)

        def quit_app(self):
            self.quitting = True
            self.settings.sync()
            self.server.close()
            if self.tray:
                self.tray.hide()
            QApplication.quit()

    win = Main()
    app.setQuitOnLastWindowClosed(False)
    if os.environ.get("TOMCAT_CONTROL_QUIT_AFTER", "").isdigit():      # pruebas del .exe armado
        QTimer.singleShot(int(os.environ["TOMCAT_CONTROL_QUIT_AFTER"]), win.quit_app)
    if "--tray" in sys.argv and win.tray:
        pass
    else:
        win.show()
    return app.exec()


def main():
    if "--version" in sys.argv[1:]:
        print(f"{APP_NAME} {APP_VERSION}")
        sys.exit(0)
    if sys.argv[1:2] == ["--admin"]:                # Windows: ejecutado como administrador (UAC)
        sys.exit(admin_main(sys.argv[2:]))
    if sys.argv[1:2] == ["--limpiar-inicio"]:       # Windows: lo usa el desinstalador
        sys.exit(clean_autostart() if WINDOWS else 0)
    if WINDOWS and (FROZEN or sys.stderr is None):
        log_errors_to_file()
    if WINDOWS:
        # En una consola Python escribe en Unicode; a un archivo o tubería, en UTF-8 (no en la página de
        # códigos vieja, que no tiene «→» ni «⋯» y haría fallar el programa)
        for stream in (sys.stdout, sys.stderr):
            try:
                if stream and not stream.isatty():
                    stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, ValueError):
                pass
    args = [a for a in sys.argv[1:] if a != "--tray"]
    if args:
        sys.exit(cli(args))
    sys.exit(gui())


if __name__ == "__main__":
    main()
