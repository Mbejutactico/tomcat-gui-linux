"""Ventana real de Tomcat Control, sin pantalla, compartida por las pruebas de interfaz
(Qt permite una sola aplicación por proceso). Dos Tomcat de mentira: 9.0.99 y 11.0.30."""
import io
import os
import sys
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Nada de las pruebas cae en tu ~/.config (servicios de systemd de usuario, lista de Tomcat)
import tempfile                                            # noqa: E402
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="tc-pruebas-")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tomcat_control as tc                                # noqa: E402

# Para probar en Linux la ventana tal como se ve en Windows (el resto de Windows se simula en cada prueba):
#   TOMCAT_CONTROL_TEST_WINDOWS=1 python -m pytest tests/test_windows_gui.py
if os.environ.get("TOMCAT_CONTROL_TEST_WINDOWS") == "1":
    tc.WINDOWS = True


def jar_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def fake_tomcat(base, version, port):
    d = base / f"apache-tomcat-{version}"
    for sub in ("conf", "lib", "webapps", "logs"):
        (d / sub).mkdir(parents=True)
    (d / "conf" / "server.xml").write_text(f'<Server><Connector port="{port}" protocol="HTTP/1.1"/>'
                                         f'<Engine name="Catalina" defaultHost="localhost">'
                                         f'<Host name="localhost" appBase="webapps"/></Engine></Server>')
    (d / "lib" / "catalina.jar").write_bytes(jar_bytes(
        {"org/apache/catalina/util/ServerInfo.properties": f"server.number={version}.0\n"}))
    return d


@pytest.fixture(scope="session")
def _ventana_sesion(tmp_path_factory):
    """Abre la interfaz real con dos Tomcat de mentira y la devuelve sin entrar al bucle de eventos."""
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtGui import QAccessible
    from PySide6.QtWidgets import QApplication, QMainWindow
    tmp = tmp_path_factory.mktemp("tc")
    t9 = fake_tomcat(tmp, "9.0.99", 8081)
    t11 = fake_tomcat(tmp, "11.0.30", 8082)
    conf = tmp / "instances.conf"
    conf.write_text(f"9.0.99\t{t9}\n11.0.30\t{t11}\n")
    os.environ["XDG_CONFIG_HOME"] = str(tmp / "cfg")
    os.environ["XDG_DATA_HOME"] = str(tmp / "data")
    os.environ["TOMCAT_CONTROL_TRASH"] = "xdg"
    saved = {n: getattr(tc, n) for n in ("CONF", "run", "manual_pid", "java_version", "proc_listening")}
    tc.CONF = str(conf)
    tc.run = lambda cmd, timeout=10: (1, "")               # sin systemd de verdad
    tc.proc_listening = lambda port: False                 # ni los puertos de tu PC
    tc.manual_pid = lambda inst: None
    tc.java_version = lambda: "17"
    capturado = {}

    def exec_falso(self):
        capturado["win"] = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMainWindow))
        return 0
    original = QApplication.exec
    QApplication.exec = exec_falso
    try:
        tc.gui()
    finally:
        QApplication.exec = original
        for n in saved:                                     # el resto de las pruebas no se ve afectado
            setattr(tc, n, saved[n])
    QAccessible.setActive(True)
    win = capturado["win"]
    win.timer.stop()                                        # las pruebas llaman a poll() cuando quieren
    win.test_dir = tmp
    return win


@pytest.fixture
def ventana(_ventana_sesion, monkeypatch):
    """La ventana, sin systemd de verdad durante cada prueba."""
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: (1, ""))
    monkeypatch.setattr(tc, "proc_listening", lambda port: False)
    monkeypatch.setattr(tc, "manual_pid", lambda inst: None)
    monkeypatch.setattr(tc, "CONF", str(_ventana_sesion.test_dir / "instances.conf"))
    win = _ventana_sesion
    win.cb.setCurrentIndex(0)                               # cada prueba empieza en Tomcat 9.0.99
    win.pending.clear()
    return win


@pytest.fixture(autouse=True)
def _sin_datos_guardados():
    """Cada prueba empieza sin lo que Tomcat Control guarda para no repetir trabajo (servidor, herramienta,
    «iniciar al encender»): así ninguna depende de lo que dejó la anterior."""
    for cache in (tc._ENABLED, tc._TOOL, tc._XML, tc._PORT, tc._HOST):
        cache.clear()
    yield
