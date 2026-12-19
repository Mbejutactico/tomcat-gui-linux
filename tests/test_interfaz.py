"""Pruebas de la ventana sin pantalla: interruptores con nombre accesible y que respondan a la acción
«Toggle» de los lectores de pantalla (issue #3). Uso: python -m pytest tests/"""
import os
import sys

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tomcat_control as tc                                # noqa: E402

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtGui import QAccessible                      # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow    # noqa: E402


@pytest.fixture(scope="module")
def ventana(tmp_path_factory):
    """Abre la interfaz real con un Tomcat de mentira y la devuelve sin entrar al bucle de eventos."""
    tmp = tmp_path_factory.mktemp("tc")
    (tmp / "tomcat" / "conf").mkdir(parents=True)
    (tmp / "tomcat" / "conf" / "server.xml").write_text('<Connector port="8081" protocol="HTTP/1.1"/>')
    conf = tmp / "instances.conf"
    conf.write_text(f"9.0.99\t{tmp / 'tomcat'}\n")
    os.environ["XDG_CONFIG_HOME"] = str(tmp / "cfg")
    tc.CONF = str(conf)
    tc.run = lambda cmd, timeout=10: (1, "")               # sin systemd de verdad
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
    QAccessible.setActive(True)
    return capturado["win"]


def interruptores(win):
    from PySide6.QtWidgets import QAbstractButton
    return [w for w in win.findChildren(QAbstractButton) if type(w).__name__ == "Switch"]


def test_interruptores_con_nombre(ventana):
    sws = interruptores(ventana)
    assert len(sws) >= 3
    nombres = {QAccessible.queryAccessibleInterface(s).text(QAccessible.Name) for s in sws}
    assert "Iniciar este Tomcat al encender la PC" in nombres
    assert "Avisarme si Tomcat se detiene solo" in nombres
    assert "" not in nombres


def test_toggle_de_accesibilidad_cambia_el_ajuste(ventana):
    sw = ventana.sw_warn
    antes = sw.isChecked()
    iface = QAccessible.queryAccessibleInterface(sw)
    assert QAccessible.queryAccessibleInterface(sw).role() == QAccessible.Role.CheckBox
    iface.actionInterface().doAction("Toggle")
    QApplication.processEvents()
    assert sw.isChecked() is (not antes)
    assert ventana.settings.value("warn") == ("true" if not antes else "false")


def test_cambio_de_la_app_no_dispara_accion(ventana):
    sw = ventana.sw_tray
    vistos = []
    sw.changed.connect(vistos.append)
    sw.setChecked(not sw.isChecked())
    assert vistos == []
    sw.click()
    assert len(vistos) == 1


def test_teclado(ventana):
    from PySide6.QtCore import Qt
    assert ventana.sw_boot.focusPolicy() == Qt.StrongFocus


def _estado(state, pid=None):
    return lambda inst: {"state": state, "pid": pid, "port": 8081}


def _textos(win):
    from PySide6.QtWidgets import QLabel
    return " | ".join(l.text() for l in win.findChildren(QLabel))


def test_falla_al_iniciar(ventana, monkeypatch):
    avisos = []
    monkeypatch.setattr(ventana, "notify", lambda t, x: avisos.append(t))
    inst = ventana.instances[0]
    ventana.pending[inst["id"]] = ("start", 0)              # se pidió iniciar hace rato
    monkeypatch.setattr(tc, "status", _estado("failed"))
    ventana.poll()
    assert any("no pudo iniciar" in a for a in avisos)
    assert "Falló al iniciar" in _textos(ventana)
    assert ventana.b_main.text().endswith("Iniciar")


def test_aviso_si_se_detiene_solo(ventana, monkeypatch):
    avisos = []
    monkeypatch.setattr(ventana, "notify", lambda t, x: avisos.append(t))
    monkeypatch.setattr(tc, "proc_info", lambda pid: None)
    ventana.settings.setValue("warn", "true")
    monkeypatch.setattr(tc, "status", _estado("active", 4321))
    ventana.poll()
    monkeypatch.setattr(tc, "status", _estado("stopped"))
    ventana.poll()
    assert any("se detuvo" in a for a in avisos)
