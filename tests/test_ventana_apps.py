"""Pruebas de la sección Aplicaciones de la ventana (sin pantalla): arrastrar un WAR, el diálogo que detecta
apps de Tomcat 9 (javax) y de Tomcat 10+ (jakarta), webapps-javaee, la herramienta de migración, el aviso
cuando Tomcat termina de desplegar y eliminar a la papelera. Uso: python -m pytest tests/"""
import os
import time

import pytest

import tomcat_control as tc

pytestmark = pytest.mark.skipif(tc.WINDOWS, reason="Linux (systemd); Windows se prueba en test_windows*.py")
from conftest import jar_bytes

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl    # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDropEvent       # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton   # noqa: E402

JAVAX = {"WEB-INF/classes/demo/Hi.class": b"\xca\xfe\xba\xbejavax/servlet/http/HttpServlet\x01"}
JAKARTA = {"WEB-INF/classes/demo/Hi.class": b"\xca\xfe\xba\xbejakarta/servlet/http/HttpServlet\x01"}


@pytest.fixture
def win(ventana, monkeypatch):
    """La ventana con estado controlado: sin cuadros de mensaje de verdad (se registran) y Tomcat apagado."""
    msgs = []
    monkeypatch.setattr(ventana, "warn", lambda t: msgs.append(("warn", t)))
    monkeypatch.setattr(ventana, "info", lambda t: msgs.append(("info", t)))
    monkeypatch.setattr(ventana, "ask", lambda title, text, ok: msgs.append(("ask", text)) or True)
    monkeypatch.setattr(ventana, "notify", lambda t, x: msgs.append(("notify", t)))
    monkeypatch.setattr(tc, "status", lambda inst: {"state": "stopped", "pid": None, "port": tc.port_of(inst)})
    ventana.msgs = msgs
    ventana.watches = []
    ventana.deploy_queue = []
    ventana.states = {}
    ventana.poll()                                          # estados de esta prueba, no de la anterior
    ventana.set_msg("")
    yield ventana
    for d in ventana.findChildren(QDialog):
        d.close()
    limpiar()


def limpiar():
    from PySide6.QtCore import QEvent
    QApplication.processEvents()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


def elegir(win, version):
    win.cb.setCurrentIndex(win.cb.findData(version))
    QApplication.processEvents()
    return win.current()


def crear_war(win, nombre, files):
    p = win.test_dir / "wars" / nombre
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(jar_bytes(files))
    return str(p)


def dialogo(win):
    """El diálogo de desplegar abierto, ya con el WAR revisado."""
    limpiar()
    dlg = next((d for d in win.findChildren(QDialog, "deploy") if d.isVisible()), None)
    assert dlg is not None
    fin = time.monotonic() + 10
    while dlg.result_kind is None and time.monotonic() < fin:
        QApplication.processEvents()
        time.sleep(0.02)
    assert dlg.result_kind is not None
    return dlg


def tirar(win, *paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
    import warnings
    with warnings.catch_warnings():                 # PySide marca este constructor como viejo, pero es el único
        warnings.simplefilter("ignore", DeprecationWarning)
        enter = QDragEnterEvent(QPointF(10, 10).toPoint(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(win, enter)
    accepted = enter.isAccepted()
    if accepted:
        QApplication.sendEvent(win, QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    return accepted


def filas(win):
    limpiar()
    return [w.property("app") for w in win.apps_box.findChildren(QLabel.__base__) if w.property("app")]


def quitar_herramienta(inst):
    for n in os.listdir(os.path.join(inst["dir"], "lib")):
        if "migration" in n:
            os.unlink(os.path.join(inst["dir"], "lib", n))


# ------------------------------------------------------------ lista
def test_lista_y_contador(win):
    inst = elegir(win, "9.0.99")
    os.makedirs(os.path.join(inst["dir"], "webapps", "ROOT"), exist_ok=True)
    open(os.path.join(inst["dir"], "webapps", "tienda.war"), "w").close()
    win.refresh_apps(force=True)
    lista = filas(win)
    assert lista.index("tienda") < lista.index("ROOT")                # las tuyas primero
    assert win.apps_title.text() == f"Aplicaciones ({len(tc.apps(inst))})"
    abrir = [b for b in win.apps_box.findChildren(QPushButton) if b.text() == "Abrir"]
    assert abrir and not any(b.isEnabled() for b in abrir)           # Tomcat apagado: no se puede abrir
    assert all(b.accessibleName() for b in win.apps_box.findChildren(QPushButton))


# ------------------------------------------------------------ arrastrar y soltar
def test_arrastrar_solo_acepta_war(win, tmp_path):
    elegir(win, "9.0.99")
    txt = tmp_path / "nota.txt"
    txt.write_text("x")
    assert not tirar(win, str(txt))
    assert win.findChild(QDialog, "deploy") is None


def test_arrastrar_war_nuevo_en_tomcat_11(win):
    inst = elegir(win, "11.0.30")
    tirar(win, crear_war(win, "Mi Tienda.war", JAKARTA))
    dlg = dialogo(win)
    assert dlg.result_kind == "jakarta" and "Hecha para esta versión" in dlg.kind_lbl.text()
    assert not dlg.rb_conv.isVisible()
    assert dlg.name_edit.text() == "Mi-Tienda" and dlg.b_ok.text() == "Desplegar"
    dlg.box.accepted.emit()
    QApplication.processEvents()
    assert os.path.exists(os.path.join(inst["dir"], "webapps", "Mi-Tienda.war"))
    assert win.watches and win.watches[0]["war"].endswith("/webapps/Mi-Tienda.war")
    win.check_watches()                                       # Tomcat apagado
    assert "cuando inicies Tomcat 11.0.30" in win.deploy_msg.text()


def test_war_viejo_en_tomcat_11_sin_herramienta(win):
    inst = elegir(win, "11.0.30")
    quitar_herramienta(inst)
    win.refresh_apps(force=True)
    assert win.jee_mode == "tool" and win.b_jee.text() == "Solucionar…"
    win.deploy_files([crear_war(win, "sistema.war", JAVAX)])
    dlg = dialogo(win)
    assert dlg.result_kind == "javax" and "Tomcat 9 o anterior" in dlg.kind_lbl.text()
    assert dlg.rb_conv.isVisible() and dlg.rb_conv.isChecked()       # convertir: recomendado
    assert dlg.b_tool.isVisible() and not dlg.b_ok.isEnabled()        # sin herramienta no se puede
    dlg.rb_plain.setChecked(True)                                    # sin convertir: se puede, con aviso
    assert dlg.b_ok.isEnabled() and dlg.b_ok.text() == "Desplegar igual"
    dlg.rb_conv.setChecked(True)
    # Instalar la herramienta desde un .jar elegido
    tool = win.test_dir / "jakartaee-migration-1.0.12-shaded.jar"
    tool.write_bytes(jar_bytes({tc.TOOL_CLASS: b"x"}))
    dlg.fix_tool()
    tool_dlg = next(d for d in win.findChildren(QDialog, "tool") if d.isVisible())
    assert tool_dlg.install_from(str(tool))
    assert tc.migration_tool(inst) and os.path.isdir(os.path.join(inst["dir"], "webapps-javaee"))
    assert ("info", "Listo. Tomcat la usa la próxima vez que lo inicies.") in win.msgs
    QApplication.processEvents()
    assert dlg.b_ok.isEnabled() and not dlg.b_tool.isVisible()
    dlg.box.accepted.emit()
    QApplication.processEvents()
    assert os.path.exists(os.path.join(inst["dir"], "webapps-javaee", "sistema.war"))
    assert win.watches[-1]["legacy"] and win.watches[-1]["war"].endswith("/webapps/sistema.war")


def test_herramienta_copiada_de_otro_tomcat(win):
    inst = elegir(win, "11.0.30")
    otro = elegir(win, "9.0.99")
    quitar_herramienta(inst)
    with open(os.path.join(otro["dir"], "lib", "jakartaee-migration-1.0.12-shaded.jar"), "wb") as f:
        f.write(jar_bytes({tc.TOOL_CLASS: b"x"}))
    elegir(win, "11.0.30")
    win.on_jee()
    tool_dlg = next(d for d in win.findChildren(QDialog, "tool") if d.isVisible())
    copiar = [b for b in tool_dlg.findChildren(QPushButton) if "Tomcat 9.0.99" in b.text()]
    assert copiar
    copiar[0].click()
    assert tc.migration_tool(inst)
    os.unlink(os.path.join(otro["dir"], "lib", "jakartaee-migration-1.0.12-shaded.jar"))


def test_war_nuevo_en_tomcat_9(win):
    elegir(win, "9.0.99")
    win.deploy_files([crear_war(win, "moderna.war", JAKARTA)])
    dlg = dialogo(win)
    assert "Tomcat 10 o más nuevo" in dlg.kind_lbl.text() and "no va a funcionar" in dlg.kind_lbl.text()
    assert not dlg.rb_conv.isVisible()
    assert dlg.b_ok.text() == "Desplegar igual" and dlg.b_ok.isEnabled()
    dlg.reject()


def test_war_invalido(win):
    elegir(win, "9.0.99")
    p = win.test_dir / "wars" / "roto.war"
    p.parent.mkdir(exist_ok=True)
    p.write_text("no es un zip")
    win.deploy_files([str(p)])
    dlg = dialogo(win)
    assert "No es un archivo .war válido" in dlg.kind_lbl.text() and not dlg.b_ok.isEnabled()
    dlg.reject()


def test_nombre_invalido_y_reemplazo(win):
    inst = elegir(win, "9.0.99")
    open(os.path.join(inst["dir"], "webapps", "existente.war"), "w").close()
    win.deploy_files([crear_war(win, "x.war", JAKARTA)])
    dlg = dialogo(win)
    dlg.name_edit.setText("con espacio")
    assert not dlg.b_ok.isEnabled() and "Usa letras" in dlg.name_note.text()
    dlg.name_edit.setText("existente")
    assert dlg.b_ok.isEnabled() and dlg.b_ok.text() == "Reemplazar" and "papelera" in dlg.name_note.text()
    dlg.name_edit.setText("ROOT")
    assert "http://localhost:8081/" in dlg.name_note.text()
    dlg.reject()


def test_varios_war_uno_tras_otro(win):
    inst = elegir(win, "9.0.99")
    a, b = crear_war(win, "uno.war", JAKARTA), crear_war(win, "dos.war", JAKARTA)
    tirar(win, a, b)
    dialogo(win).box.accepted.emit()
    QApplication.processEvents()
    QApplication.processEvents()
    dlg2 = dialogo(win)
    assert dlg2.name_edit.text() == "dos"
    dlg2.box.accepted.emit()
    QApplication.processEvents()
    assert all(os.path.exists(os.path.join(inst["dir"], "webapps", n)) for n in ("uno.war", "dos.war"))


# ------------------------------------------------------------ aviso al terminar
def escribir_log(inst, texto):
    with open(os.path.join(inst["dir"], "logs", "catalina.2026-12-22.log"), "a") as f:
        f.write(texto)


def test_aviso_cuando_tomcat_termina(win, monkeypatch):
    inst = elegir(win, "9.0.99")
    escribir_log(inst, "línea de antes\n")
    win.deploy_files([crear_war(win, "aviso.war", JAKARTA)])
    dialogo(win).box.accepted.emit()
    QApplication.processEvents()
    monkeypatch.setattr(tc, "status", lambda i: {"state": "active", "pid": 1, "port": 8081})
    win.poll()
    assert "Desplegando" in win.deploy_msg.text()
    war = os.path.join(inst["dir"], "webapps", "aviso.war")
    escribir_log(inst, f"22-Dec-2026 01:47:25.551 INFO [Catalina-utility-2] org.apache.catalina.startup.HostConfig."
                       f"deployWAR Deploying web application archive [{war}]\n"
                       f"22-Dec-2026 01:47:26.684 INFO [Catalina-utility-2] org.apache.catalina.startup.HostConfig."
                       f"deployWAR Deployment of web application archive [{war}] has finished in [1,133] ms\n")
    win.poll()
    assert "lista" in win.deploy_msg.text() and "http://localhost:8081/aviso" in win.deploy_msg.text()
    assert ("notify", "aviso lista") in win.msgs and not win.watches


def test_aviso_si_falla(win, monkeypatch):
    inst = elegir(win, "9.0.99")
    win.deploy_files([crear_war(win, "falla.war", JAKARTA)])
    dialogo(win).box.accepted.emit()
    QApplication.processEvents()
    monkeypatch.setattr(tc, "status", lambda i: {"state": "active", "pid": 1, "port": 8081})
    war = os.path.join(inst["dir"], "webapps", "falla.war")
    escribir_log(inst, f"22-Dec-2026 01:48:28.608 INFORMACIÓN [u-1] org.apache.catalina.startup.HostConfig.deployWAR "
                       f"Despliegue del archivo [{war}] de la aplicación web\n"
                       f"22-Dec-2026 01:48:28.647 GRAVE [u-1] org.apache.catalina.core.StandardContext.startInternal "
                       f"Falló en arranque del Contexto [/falla] debido a errores previos\n"
                       f"22-Dec-2026 01:48:28.657 INFORMACIÓN [u-1] org.apache.catalina.startup.HostConfig.deployWAR "
                       f"Deployment of web application archive [{war}] has finished in [49] ms\n")
    win.poll()
    assert "no pudo iniciar" in win.deploy_msg.text() and "Ver el registro" in win.deploy_msg.text()


# ------------------------------------------------------------ eliminar
def test_eliminar_a_la_papelera(win):
    inst = elegir(win, "9.0.99")
    war = os.path.join(inst["dir"], "webapps", "borrame.war")
    open(war, "w").close()
    win.refresh_apps(force=True)
    boton = [b for b in win.apps_box.findChildren(QPushButton) if b.accessibleName() == "Eliminar borrame"]
    assert boton
    boton[0].click()
    assert not os.path.exists(war)
    pregunta = [t for k, t in win.msgs if k == "ask"][-1]
    assert "borrame.war" in pregunta and "papelera" in pregunta
    assert "borrame.war" in os.listdir(win.test_dir / "data" / "Trash" / "files")
    assert "borrame" not in filas(win)


def test_eliminar_app_de_tomcat_avisa(win):
    inst = elegir(win, "9.0.99")
    os.makedirs(os.path.join(inst["dir"], "webapps", "docs"), exist_ok=True)
    win.remove_app("docs")
    assert "viene con Tomcat" in [t for k, t in win.msgs if k == "ask"][-1]


def test_eliminar_cancelado(win, monkeypatch):
    inst = elegir(win, "9.0.99")
    war = os.path.join(inst["dir"], "webapps", "quedate.war")
    open(war, "w").close()
    monkeypatch.setattr(win, "ask", lambda *a: False)
    win.remove_app("quedate")
    assert os.path.exists(war)


# ------------------------------------------------------------ webapps-javaee
def test_fila_webapps_javaee(win):
    elegir(win, "9.0.99")
    assert not win.jee_row.isVisibleTo(win)                      # Tomcat 9 no convierte
    inst = elegir(win, "11.0.30")
    with open(os.path.join(inst["dir"], "lib", "jakartaee-migration-1.0.12-shaded.jar"), "wb") as f:
        f.write(jar_bytes({tc.TOOL_CLASS: b"x"}))
    legacy = os.path.join(inst["dir"], "webapps-javaee")
    if os.path.isdir(legacy):
        import shutil
        shutil.rmtree(legacy)
    win.refresh_apps(force=True)
    assert win.jee_row.isVisibleTo(win) and win.b_jee.text() == "Crear la carpeta"
    win.b_jee.click()
    assert os.path.isdir(legacy) and win.b_jee.text() == "Abrir carpeta"
