"""La ventana en Windows: el botón ⋯ (buscar, agregar y quitar Tomcat; permisos), las acciones en otro hilo
(el aviso de permiso de Windows no congela la ventana) y el inicio con Windows.
Corre sola en Windows. En Linux se prueba aparte, simulando Windows:
    TOMCAT_CONTROL_TEST_WINDOWS=1 python -m pytest tests/test_windows_gui.py"""
import os
import time

import pytest

import tomcat_control as tc
from conftest import fake_tomcat

pytestmark = pytest.mark.skipif(not tc.WINDOWS, reason="ventana de Windows (en Linux: TOMCAT_CONTROL_TEST_WINDOWS=1)")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QFileDialog   # noqa: E402


def esperar(win, cond, timeout=5.0):
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    QApplication.processEvents()
    return cond()


@pytest.fixture
def win(ventana, monkeypatch, tmp_path):
    msgs = []
    monkeypatch.setattr(ventana, "warn", lambda t: msgs.append(("warn", t)))
    monkeypatch.setattr(ventana, "info", lambda t: msgs.append(("info", t)))
    monkeypatch.setattr(ventana, "ask", lambda title, text, ok: msgs.append(("ask", text)) or True)
    monkeypatch.setattr(ventana, "notify", lambda t, x: msgs.append(("notify", t, x)))
    estados = {}
    monkeypatch.setattr(tc, "status", lambda inst: dict(estados.get(inst["id"]) or
                                                        {"state": "stopped", "pid": None, "port": tc.port_of(inst)}))
    monkeypatch.setattr(tc, "enabled", lambda inst: False)
    monkeypatch.setattr(tc, "needs_permit", lambda inst: True)
    monkeypatch.setattr(tc, "listening", lambda port: False)
    t9 = fake_tomcat(tmp_path, "9.0.99", 8081)
    t11 = fake_tomcat(tmp_path, "11.0.30", 8082)
    conf = tmp_path / "cfg" / "instances.conf"
    conf.parent.mkdir()
    conf.write_text(f"9.0.99\t{t9}\tTomcat9\n11.0.30\t{t11}\n", encoding="utf-8")
    monkeypatch.setattr(tc, "CONF", str(conf))
    ventana.bg_busy.clear()
    ventana.bg_done.clear()
    ventana.states = {}
    ventana.permit_hint_shown = False
    ventana.reload_instances(select="9.0.99")
    ventana.msgs, ventana.estados, ventana.dir = msgs, estados, tmp_path
    yield ventana
    esperar(ventana, lambda: not ventana.bg_busy)
    ventana.pending.clear()


def textos(win):
    win.fill_more()
    return [(a.text(), a.isEnabled()) for a in win.more_menu.actions() if not a.isSeparator()]


def test_boton_mas(win, monkeypatch):
    assert win.b_more is not None and win.b_more.isEnabled()
    t = textos(win)
    assert ("Buscar Tomcat en esta PC", True) in t and ("Agregar carpeta de Tomcat…", True) in t
    assert ("Quitar «Tomcat 9.0.99» de la lista", True) in t
    assert ("Permitir sin pedir permiso de administrador", True) in t
    monkeypatch.setattr(tc, "needs_permit", lambda inst: False)
    assert ("Permitir sin pedir permiso de administrador (ya está)", False) in textos(win)


def test_pie_con_servicio(win):
    win.refresh_ui()
    assert "servicio Tomcat9" in win.footer.text() and "puerto 8081" in win.footer.text()
    win.cb.setCurrentIndex(win.cb.findData("11.0.30"))
    assert "·  servicio" not in win.footer.text()


def test_buscar(win, monkeypatch):
    nuevo = fake_tomcat(win.dir / "Escritorio", "10.1.5", 8083)
    monkeypatch.setattr(tc, "detect_tomcats", lambda: [{"dir": str(nuevo)}])
    win.search_tomcats()
    assert [win.cb.itemData(i) for i in range(win.cb.count())] == ["9.0.99", "11.0.30", "10.1.5"]
    assert win.current()["id"] == "10.1.5"
    assert win.msgs[-1][0] == "info" and "Tomcat 10.1.5 (portable)" in win.msgs[-1][1]
    win.search_tomcats()
    assert win.msgs[-1] == ("info", "No encontré Tomcat nuevos.")


def test_agregar_a_mano(win, monkeypatch):
    nuevo = fake_tomcat(win.dir / "otro", "10.1.5", 8083)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(nuevo)))
    monkeypatch.setattr(tc, "w_tomcat_services", lambda: [])
    win.add_tomcat()
    assert win.current()["id"] == "10.1.5" and win.msgs[-1] == ("info", "Agregado: Tomcat 10.1.5")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(win.dir)))
    win.add_tomcat()
    assert win.msgs[-1][0] == "warn" and "no parece" in win.msgs[-1][1]
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    n = len(win.msgs)
    win.add_tomcat()                                               # canceló: no pasa nada
    assert len(win.msgs) == n


def test_quitar_y_volver_a_buscar(win, monkeypatch):
    carpeta = win.current()["dir"]
    win.remove_tomcat()
    assert "No se borra nada" in win.msgs[-1][1]
    assert [i["id"] for i in tc.load_instances()] == ["11.0.30"] and os.path.isdir(carpeta)
    win.remove_tomcat()
    assert win.cb.count() == 0 and not win.b_main.isEnabled() and not win.apps_card.isEnabled()
    assert "⋯" in win.footer.text() and win.b_more.isEnabled()
    monkeypatch.setattr(tc, "detect_tomcats", lambda: [{"dir": carpeta, "service": "Tomcat9"}])
    win.search_tomcats()
    assert win.cb.count() == 1 and win.b_main.isEnabled() and win.current()["service"] == "Tomcat9"


def test_iniciar_en_otro_hilo(win, monkeypatch):
    soltar = []

    def start(inst, wait=False):
        while not soltar:
            time.sleep(0.01)
        return True, ""
    monkeypatch.setattr(tc, "start", start)
    inst = win.current()
    win.do(inst, "start")
    assert "9.0.99" in win.bg_busy and win.pending["9.0.99"][0] == "start"
    assert not win.b_main.isEnabled()                              # «Iniciando…»: la ventana no se congela
    win.pending["9.0.99"] = ("start", time.time() - 30)           # esperando el aviso de permiso hace rato
    win.poll()
    assert "9.0.99" in win.pending                                 # no se da por fallado mientras espera
    win.do(inst, "start")                                          # un segundo clic no lanza otra acción
    soltar.append(1)
    assert esperar(win, lambda: not win.bg_busy)
    assert time.time() - win.pending["9.0.99"][1] < 5             # el tiempo cuenta desde que Windows respondió
    win.estados["9.0.99"] = {"state": "active", "pid": 5, "port": 8081}
    monkeypatch.setattr(tc, "proc_info", lambda pid, inst=None: None)
    win.poll()
    assert "9.0.99" not in win.pending and ("notify", "Tomcat 9.0.99 iniciado", "http://localhost:8081") in win.msgs


def test_iniciar_falla(win, monkeypatch):
    monkeypatch.setattr(tc, "start", lambda inst, wait=False: (False, "No se dio el permiso de administrador: "
                                                                      "Tomcat sigue igual."))
    win.do(win.current(), "start")
    assert esperar(win, lambda: not win.bg_busy)
    assert ("warn", "No se dio el permiso de administrador: Tomcat sigue igual.") in win.msgs
    assert "9.0.99" not in win.pending and win.b_main.isEnabled()


def test_error_inesperado_no_deja_trabado(win, monkeypatch):
    def start(inst, wait=False):
        raise RuntimeError("se rompió")
    monkeypatch.setattr(tc, "start", start)
    win.do(win.current(), "start")
    assert esperar(win, lambda: not win.bg_busy)
    assert ("warn", "Error inesperado: se rompió") in win.msgs and not win.pending


def test_detener_y_reiniciar(win, monkeypatch):
    hechos = []
    monkeypatch.setattr(tc, "stop", lambda inst, wait=False: (hechos.append("stop"), (True, ""))[1])
    monkeypatch.setattr(tc, "restart", lambda inst, wait=False: (hechos.append("restart"), (True, ""))[1])
    win.estados["9.0.99"] = {"state": "active", "pid": 5, "port": 8081}
    monkeypatch.setattr(tc, "proc_info", lambda pid, inst=None: None)
    win.poll()
    win.on_main()
    assert esperar(win, lambda: not win.bg_busy) and win.pending["9.0.99"][0] == "stop"
    # Mientras reinicia, Tomcat está detenido un momento. (Si ya estuviera activo, la revisión automática
    # de la ventana daría el reinicio por terminado y quitaría la espera: también estaría bien.)
    win.estados["9.0.99"] = {"state": "stopped", "pid": None, "port": 8081}
    win.do(win.current(), "restart")
    assert esperar(win, lambda: not win.bg_busy) and win.pending["9.0.99"][0] == "start"
    assert hechos == ["stop", "restart"]
    win.estados["9.0.99"] = {"state": "active", "pid": 5, "port": 8081}
    win.poll()
    assert "9.0.99" not in win.pending and ("notify", "Tomcat 9.0.99 iniciado", "http://localhost:8081") in win.msgs


def test_sugiere_permitir_despues_del_aviso(win, monkeypatch):
    def start(inst, wait=False):
        tc.ELEVATIONS += 1                                         # Windows pidió permiso (UAC)
        return True, ""
    monkeypatch.setattr(tc, "start", start)
    for _ in range(2):
        win.pending.clear()
        win.do(win.current(), "start")
        assert esperar(win, lambda: not win.bg_busy)
    avisos = [m for m in win.msgs if m[0] == "notify" and m[1] == "Para no dar permiso cada vez"]
    assert len(avisos) == 1                                        # una sola vez


def test_inicio_con_windows(win, monkeypatch):
    pedidos = []
    monkeypatch.setattr(tc, "set_enabled", lambda inst, on: (pedidos.append((inst["id"], on)),
                                                             (True, "El servicio Tomcat9 ahora inicia con Windows."))[1])
    win.sw_boot.changed.emit(True)
    assert esperar(win, lambda: not win.bg_busy)
    assert pedidos == [("9.0.99", True)]
    assert ("notify", tc.APP_NAME, "El servicio Tomcat9 ahora inicia con Windows.") in win.msgs
    monkeypatch.setattr(tc, "set_enabled", lambda inst, on: (False, "No se dio el permiso de administrador: "
                                                                    "no cambió nada."))
    win.set_boot(False)
    assert esperar(win, lambda: not win.bg_busy)
    assert win.msgs[-1] == ("warn", "No se dio el permiso de administrador: no cambió nada.")


def test_permitir(win, monkeypatch):
    monkeypatch.setattr(tc, "w_permit", lambda inst: (True, f"Listo: {inst['service']}"))
    win.permit()
    assert "una sola vez" in win.msgs[0][1] and "No permite cambiar ni borrar el servicio" in win.msgs[0][1]
    assert esperar(win, lambda: not win.bg_busy)
    assert ("notify", tc.APP_NAME, "Listo: Tomcat9") in win.msgs
    assert not [m for m in win.msgs if m[1] == "Para no dar permiso cada vez"]


def test_apps_sin_permiso_de_lectura(win, monkeypatch):
    from PySide6.QtWidgets import QLabel
    monkeypatch.setattr(tc, "dir_readable", lambda d: False)
    win.refresh_apps(force=True)
    textos = [w.text() for w in win.apps_box.findChildren(QLabel)]
    assert any("Permitir sin pedir permiso de administrador" in t for t in textos)
    monkeypatch.setattr(tc, "dir_readable", lambda d: True)
    win.refresh_apps(force=True)
    esperar(win, lambda: True, timeout=0.1)
    textos = [w.text() for w in win.apps_box.findChildren(QLabel) if not w.property("deleted")]
    assert any(t.startswith("Todavía no hay apps") for t in textos)
