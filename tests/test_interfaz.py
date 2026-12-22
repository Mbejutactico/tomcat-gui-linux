"""Pruebas de la ventana sin pantalla: interruptores con nombre accesible y que respondan a la acción
«Toggle» de los lectores de pantalla (issue #3). Uso: python -m pytest tests/"""
import pytest

import tomcat_control as tc

pytestmark = pytest.mark.skipif(tc.WINDOWS, reason="Linux (systemd); Windows se prueba en test_windows*.py")

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtGui import QAccessible                      # noqa: E402
from PySide6.QtWidgets import QApplication                 # noqa: E402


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
