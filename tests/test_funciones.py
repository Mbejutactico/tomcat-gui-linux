"""Pruebas de las funciones de Tomcat Control que no necesitan pantalla, systemd ni un Tomcat real.
Uso: python -m pytest tests/"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tomcat_control as tc                                # noqa: E402

pytestmark = pytest.mark.skipif(tc.WINDOWS, reason="Linux (systemd); Windows se prueba en test_windows*.py")


def tomcat(tmp_path, server_xml):
    d = tmp_path / "apache-tomcat"
    (d / "conf").mkdir(parents=True)
    (d / "conf" / "server.xml").write_text(server_xml)
    return {"id": "9.0.1", "dir": str(d)}


# ------------------------------------------------------------ puerto de server.xml
def test_puerto_http(tmp_path):
    assert tc.port_of(tomcat(tmp_path, '<Server port="8005"><Connector port="8081" protocol="HTTP/1.1"/></Server>')) == 8081


def test_puerto_ignora_comentarios(tmp_path):
    xml = '<!-- <Connector port="9999"/> --><Connector port="8443" protocol="HTTP/1.1"\n  SSLEnabled="true"/>'
    assert tc.port_of(tomcat(tmp_path, xml)) == 8443


def test_puerto_ignora_ajp(tmp_path):
    xml = '<Connector port="8009" protocol="AJP/1.3"/><Connector port="8090" protocol="HTTP/1.1"/>'
    assert tc.port_of(tomcat(tmp_path, xml)) == 8090


def test_puerto_por_defecto(tmp_path):
    assert tc.port_of({"id": "x", "dir": str(tmp_path / "no-existe")}) == 8080
    assert tc.port_of(tomcat(tmp_path, "<Server/>")) == 8080


# ------------------------------------------------------------ lista de instalaciones
def test_lista_de_instalaciones(tmp_path, monkeypatch):
    conf = tmp_path / "instances.conf"
    conf.write_text("9.0.123\t/srv/tomcat9\n# comentario\tx\nlinea rota\n\t/sin/id\n11.0.15\t/home/a/b c\n")
    monkeypatch.setattr(tc, "CONF", str(conf))
    assert tc.load_instances() == [{"id": "9.0.123", "dir": "/srv/tomcat9"}, {"id": "11.0.15", "dir": "/home/a/b c"}]


def test_lista_sin_archivo(tmp_path, monkeypatch):
    monkeypatch.setattr(tc, "CONF", str(tmp_path / "no-existe.conf"))
    assert tc.load_instances() == []


def test_nombre_del_servicio():
    assert tc.unit({"id": "11.0.15", "dir": "/x"}) == "tomcat-control-11.0.15.service"


# ------------------------------------------------------------ estado
@pytest.mark.parametrize("systemd,escucha,manual,esperado", [
    ("active\n1234", True, None, "active"),
    ("active\n1234", False, None, "starting"),
    ("deactivating\n1234", False, None, "stopping"),
    ("inactive\n0", False, 999, "manual"),
    ("failed\n0", False, None, "failed"),
    ("inactive\n0", False, None, "stopped"),
])
def test_estado(tmp_path, monkeypatch, systemd, escucha, manual, esperado):
    inst = tomcat(tmp_path, '<Connector port="8081" protocol="HTTP/1.1"/>')
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: (0, systemd))
    monkeypatch.setattr(tc, "listening", lambda port: escucha)
    monkeypatch.setattr(tc, "manual_pid", lambda inst: manual)
    st = tc.status(inst)
    assert st["state"] == esperado and st["port"] == 8081
    assert esperado in tc.STATE_TEXT


def test_estado_sin_systemd(tmp_path, monkeypatch):
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: (1, ""))
    monkeypatch.setattr(tc, "manual_pid", lambda inst: None)
    assert tc.status(tomcat(tmp_path, ""))["state"] == "stopped"


# ------------------------------------------------------------ CPU (no puede pasar de 100 %)
def test_cpu_normalizada_por_nucleos():
    assert tc.cpu_percent(10.0, 14.0, 1.0, ncpu=4) == 100.0        # 4 núcleos a fondo = 100 %, no 400 %
    assert tc.cpu_percent(10.0, 11.0, 1.0, ncpu=4) == 25.0


def test_cpu_limites():
    assert tc.cpu_percent(10.0, 50.0, 1.0, ncpu=2) == 100.0
    assert tc.cpu_percent(10.0, 9.0, 1.0, ncpu=2) == 0.0
    assert tc.cpu_percent(10.0, 11.0, 0, ncpu=2) == 0.0
    assert tc.cpu_text(12.345) == "12,3 %"


# ------------------------------------------------------------ textos
@pytest.mark.parametrize("seg,texto", [(5, "5 s"), (125, "2 min"), (3 * 3600 + 120, "3 h 2 min"), (2 * 86400 + 3600, "2 d 1 h")])
def test_tiempo_encendido(seg, texto):
    assert tc.human_time(seg) == texto


@pytest.mark.parametrize("salida,version", [
    ('openjdk version "17.0.12" 2024-07-16', "17"),
    ('java version "1.8.0_421"', "8"),
    ('openjdk version "21" 2023-09-19', "21"),
    ("", ""),
])
def test_version_de_java(monkeypatch, salida, version):
    class R:
        stderr = salida
    monkeypatch.setattr(tc.subprocess, "run", lambda *a, **k: R())
    assert tc.java_version() == version


def test_aplicaciones_desplegadas(tmp_path):
    w = tmp_path / "webapps"
    (w / "ROOT").mkdir(parents=True)
    (w / "proyecto").mkdir()
    (w / "proyecto.war").write_text("")
    (w / "otra.war").write_text("")
    (w / "nota.txt").write_text("")
    assert tc.webapps({"id": "x", "dir": str(tmp_path)}) == ["ROOT", "otra", "proyecto"]


# ------------------------------------------------------------ modo terminal
def test_cli_sin_instalaciones(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tc, "CONF", str(tmp_path / "no-existe.conf"))
    monkeypatch.setattr(tc, "detect_tomcats", lambda: [])          # la primera vez busca: no encuentra nada
    assert tc.cli(["status"]) == 1
    out = capsys.readouterr().out
    assert "tomcat-control buscar" in out and "tomcat-control agregar CARPETA" in out


def test_cli_comando_desconocido(tmp_path, monkeypatch, capsys):
    conf = tmp_path / "instances.conf"
    conf.write_text("9.0.1\t/x\n")
    monkeypatch.setattr(tc, "CONF", str(conf))
    assert tc.cli(["borrar"]) == 1
    assert "Comando desconocido" in capsys.readouterr().out


def test_cli_varias_pide_id(tmp_path, monkeypatch, capsys):
    conf = tmp_path / "instances.conf"
    conf.write_text("9.0.1\t/x\n11.0.1\t/y\n")
    monkeypatch.setattr(tc, "CONF", str(conf))
    assert tc.cli(["start"]) == 1
    assert "9.0.1" in capsys.readouterr().out
