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
"""
import os
import re
import subprocess
import sys
import time

NCPU = os.cpu_count() or 1

APP_NAME = "Tomcat Control"
APP_VERSION = "2.0.2"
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


def webapps(inst):
    base = os.path.join(inst["dir"], "webapps")
    try:
        names = {n[:-4] if n.endswith(".war") else n for n in os.listdir(base)
                 if os.path.isdir(os.path.join(base, n)) or n.endswith(".war")}
    except OSError:
        return []
    return sorted(names)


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
    else:
        print(f"Comando desconocido: {cmd}")
        print("Uso: tomcat-control [ID] start|stop|restart|status|logs|enable|disable | list")
        return 1
    print(msg)
    return 0 if ok else 1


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
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDialog, QFrame, QGridLayout,
                                   QHBoxLayout, QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                                   QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget)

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
                for w in (card, self.b_main, self.b_restart, self.b_web, b_log, b_dir, opts):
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
            self.stats["Apps"].setText(str(len(webapps(inst))))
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
