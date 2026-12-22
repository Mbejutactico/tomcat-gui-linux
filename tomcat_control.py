#!/usr/bin/env python3
"""
Tomcat Control — ver el estado, iniciar y detener Apache Tomcat en Linux.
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
"""
import os
import re
import subprocess
import sys
import time

NCPU = os.cpu_count() or 1

APP_NAME = "Tomcat Control"
APP_VERSION = "2.1.0"
APP_URL = "https://github.com/Mbejutactico/tomcat-gui-linux"
CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                    "tomcat-control", "instances.conf")
SERVER_NAME = f"tomcat-control-{os.getuid()}"
CLK_TCK = os.sysconf("SC_CLK_TCK")


# ==================================================================================
#  Lógica (sin interfaz): la usan la ventana y los comandos de terminal
# ==================================================================================
def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def load_instances():
    out = []
    try:
        for line in open(CONF, encoding="utf-8", errors="replace"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 2 and parts[0] and not parts[0].startswith("#"):
                out.append({"id": parts[0], "dir": parts[1]})
    except OSError:
        pass
    return out


def unit(inst):
    return f"tomcat-control-{inst['id']}.service"


def port_of(inst):
    """Puerto del primer conector HTTP de server.xml (ignora los comentarios y AJP)."""
    try:
        xml = open(os.path.join(inst["dir"], "conf", "server.xml"), encoding="utf-8", errors="replace").read()
    except OSError:
        return 8080
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.S)
    for tag in re.findall(r"<Connector\b[^>]*>", xml, flags=re.S):
        proto = re.search(r'protocol="([^"]*)"', tag)
        if proto and "AJP" in proto.group(1).upper():
            continue
        port = re.search(r'port="(\d+)"', tag)
        if port:
            return int(port.group(1))
    return 8080


def listening(port):
    code, out = run(["ss", "-ltnH", f"sport = :{port}"])
    return code == 0 and bool(out)


def manual_pid(inst):
    # "--": el patrón empieza con "-D" y pgrep lo tomaría como una opción
    code, out = run(["pgrep", "-f", "--", f"-Dcatalina\\.base={re.escape(inst['dir'])}( |$)"])
    return int(out.split()[0]) if code == 0 and out else None


def status(inst):
    """Estado de una instalación: active | starting | manual | failed | stopped (+ pid, port)."""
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


def enabled(inst):
    return run(["systemctl", "--user", "is-enabled", "--quiet", unit(inst)])[0] == 0


def set_enabled(inst, on):
    run(["systemctl", "--user", "enable" if on else "disable", unit(inst)])


def start(inst, wait=False):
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


def _server_xml(inst):
    try:
        xml = open(os.path.join(inst["dir"], "conf", "server.xml"), encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    return re.sub(r"<!--.*?-->", "", xml, flags=re.S)


def _attr(tag, name):
    m = re.search(r'\b' + re.escape(name) + r'\s*=\s*"([^"]*)"', tag)
    return m.group(1) if m else None


def _resolve(inst, path):
    path = path.replace("${catalina.base}", inst["dir"]).replace("${catalina.home}", inst["dir"])
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(inst["dir"], path))


def host_config(inst):
    """Carpetas y opciones del Host por defecto de server.xml (con los valores por defecto de Tomcat)."""
    xml = _server_xml(inst)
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


def migration_tool(inst):
    """Ruta del .jar de la herramienta de migración en lib/, o None si falta."""
    lib = os.path.join(inst["dir"], "lib")
    try:
        names = sorted(os.listdir(lib))
    except OSError:
        return None
    for n in names:
        if n.endswith(".jar") and "migration" in n.lower() and is_migration_jar(os.path.join(lib, n)):
            return os.path.join(lib, n)
    return None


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
    base, n = os.path.basename(path.rstrip("/")), 1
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
        return False, f"No pude copiar el WAR: {e.strerror or e}", {}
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
        if src.endswith("HostConfig.deployWAR") and f"[{war}]" in msg:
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


def proc_info(pid):
    """Memoria (MB), tiempo de CPU (s), segundos encendido y versión de Java del proceso."""
    global _BOOT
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
#  Modo terminal
# ==================================================================================
STATE_TEXT = {"active": "ACTIVO", "starting": "INICIANDO", "stopping": "DETENIENDO", "manual": "MANUAL",
              "failed": "FALLÓ", "stopped": "DETENIDO"}


def cli(args):
    insts = load_instances()
    if not insts:
        print("No hay ninguna instalación de Tomcat registrada. Ejecuta install.sh para registrar una.")
        return 1
    if args[0] == "list" or (args[0] == "status" and len(insts) > 1):
        for i in insts:
            st = status(i)
            print(f"{i['id']:14s} {STATE_TEXT[st['state']]:10s} puerto {st['port']:<5} {i['dir']}")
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
        set_enabled(inst, cmd == "enable")
        ok, msg = True, f"Inicio automático {'activado' if cmd == 'enable' else 'desactivado'} para Tomcat {inst['id']}."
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
         "     tomcat-control [ID] javaee [HERRAMIENTA.jar]")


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


# ==================================================================================
#  Interfaz gráfica (Qt)
# ==================================================================================
def gui():
    from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
    from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QLinearGradient,
                               QPainter, QPixmap)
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
                     font-family:monospace; font-size:10pt; }}
    """

    def app_icon():
        icon = QIcon.fromTheme("tomcat-control")
        return icon if not icon.isNull() else QIcon(logo_pixmap(64))

    def logo_pixmap(size):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 0, size)
        g.setColorAt(0, QColor("#f08a45"))
        g.setColorAt(1, QColor("#d9651f"))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.26, size * 0.26)
        p.setBrush(QColor(255, 255, 255, 235))
        for i in range(3):
            p.drawRoundedRect(QRectF(size * 0.22, size * (0.2 + i * 0.22), size * 0.56, size * 0.16), 3, 3)
        p.setBrush(QColor("#d9651f"))
        for i in range(3):
            p.drawEllipse(QPointF(size * 0.33, size * (0.28 + i * 0.22)), size * 0.035, size * 0.035)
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
                self.rows.addWidget(lbl("No hay instalaciones registradas.\nEjecuta install.sh para agregar una.",
                                        f"color:{C['dim']};"))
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
            folder = lbl(os.path.dirname(path).replace(os.path.expanduser("~"), "~"), f"color:{C['dim']};font-size:10px;")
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
                                                 os.path.expanduser("~/Descargas") if os.path.isdir(
                                                     os.path.expanduser("~/Descargas")) else os.path.expanduser("~"),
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
            self.settings = QSettings("tomcat-control", "tomcat-control")
            self.setWindowTitle(APP_NAME)
            self.setWindowIcon(app_icon())
            self.instances = load_instances()
            self.states = {}
            self.pending = {}            # id -> (acción, momento) mientras inicia/detiene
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
            b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.current()["dir"])))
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
            self.sw_boot.changed.connect(lambda on: (set_enabled(self.current(), on), self.refresh_ui()))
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
            if not self.instances:
                for w in (card, self.b_main, self.b_restart, self.b_web, b_log, b_dir, opts, self.apps_card):
                    w.setEnabled(False)
                self.footer.setText("No hay instalaciones registradas. Ejecuta install.sh para agregar Tomcat.")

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
            now = time.time()
            for inst in self.instances:
                old = self.states.get(inst["id"])
                st = status(inst)
                pend = self.pending.get(inst["id"])
                if pend:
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
                info = proc_info(st["pid"]) if st.get("pid") and is_running(st) else None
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
            self.sw_boot.setChecked(enabled(inst))
            self.sw_boot.blockSignals(False)
            pid = f"  ·  PID {st['pid']}" if st.get("pid") and is_running(st) else ""
            self.footer.setText(f"{inst['dir'].replace(os.path.expanduser('~'), '~')}  ·  puerto {st['port']}{pid}")

        # ---- acciones
        def do(self, inst, action):
            if not inst:
                return
            st = self.states.get(inst["id"]) or status(inst)
            if action == "start" and st["state"] == "stopped" and listening(st["port"]):
                QMessageBox.warning(self, APP_NAME, f"El puerto {st['port']} ya está en uso por otro programa "
                                    f"(¿otro Tomcat?).\nDetenlo o cambia el puerto en {inst['dir']}/conf/server.xml")
                return
            if action == "restart":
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
                self.apps_rows.addWidget(lbl("Todavía no hay apps. Agrega un archivo .war.", f"color:{C['dim']};"))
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
            home = os.path.expanduser("~")
            shown = [p.replace(inst["dir"] + "/", "").replace(home, "~")
                     for k in ("legacy", "xml", "war", "dir") for p in files[k]]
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
            self.server.close()
            if self.tray:
                self.tray.hide()
            QApplication.quit()

    win = Main()
    app.setQuitOnLastWindowClosed(False)
    if "--tray" in sys.argv and win.tray:
        pass
    else:
        win.show()
    return app.exec()


def main():
    if "--version" in sys.argv[1:]:
        print(f"{APP_NAME} {APP_VERSION}")
        sys.exit(0)
    args = [a for a in sys.argv[1:] if a != "--tray"]
    if args:
        sys.exit(cli(args))
    sys.exit(gui())


if __name__ == "__main__":
    main()
