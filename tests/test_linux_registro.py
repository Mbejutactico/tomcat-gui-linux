"""Linux: la app busca, agrega y quita Tomcat sola (con su servicio de systemd de usuario), sin install.sh.
Es lo que hace falta para el paquete de AUR, que no puede escribir en tu carpeta personal."""
import os
import re
import stat
import sys

import pytest

from conftest import jar_bytes, tc

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="servicios de systemd de Linux")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LLAMADAS = []                     # comandos de systemctl que se habrían ejecutado


def fake_tomcat(base, name="apache-tomcat-10.1.40", version="10.1.40", catalina_sh=True):
    d = base / name
    for sub in ("bin", "conf", "lib", "webapps", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "conf" / "server.xml").write_text('<Server><Connector port="8080" protocol="HTTP/1.1"/></Server>')
    (d / "lib" / "catalina.jar").write_bytes(jar_bytes({"org/apache/catalina/util/ServerInfo.properties":
                                                        f"server.number={version}.0\n"}))
    if catalina_sh:
        for sh in ("catalina.sh", "startup.sh", "shutdown.sh"):
            (d / "bin" / sh).write_text("#!/bin/sh\n")
            os.chmod(d / "bin" / sh, 0o644)             # como queda al descomprimir el .zip de Apache
    return d


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """Linux con la configuración, la carpeta personal y systemd dentro de tmp_path."""
    monkeypatch.setattr(tc, "WINDOWS", False)
    monkeypatch.setattr(tc, "CONF", str(tmp_path / "cfg" / "tomcat-control" / "instances.conf"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(tc, "DISTRO_ROOT", str(tmp_path / "usr-share"))
    LLAMADAS.clear()
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: LLAMADAS.append(cmd) or (0, ""))
    return tmp_path


def units(base):
    d = base / "cfg" / "systemd" / "user"
    return sorted(os.listdir(d)) if d.exists() else []


def test_el_servicio_es_igual_al_de_install_sh():
    """La app y install.sh tienen que crear exactamente el mismo servicio."""
    text = open(os.path.join(ROOT, "install.sh"), encoding="utf-8").read()
    plantilla = re.search(r'cat > "\$UNIT_DIR/tomcat-control-\$id\.service" <<EOF\n(.*?)\nEOF\n', text, re.S).group(1)
    esperado = plantilla.replace("$id", "9.0.99").replace("$dir", "/home/yo/apache-tomcat-9.0.99") + "\n"
    assert tc.unit_text({"id": "9.0.99", "dir": "/home/yo/apache-tomcat-9.0.99"}) == esperado


def test_busca_donde_busca_install_sh(linux):
    home = linux / "home"
    a = fake_tomcat(home)                                                  # ~/apache-tomcat-10.1.40
    b = fake_tomcat(home / "servidores", "apache-tomcat-9.0.99", "9.0.99")  # ~/servidores/apache-tomcat-9.0.99
    fake_tomcat(home / "a" / "b", "apache-tomcat-11.0.1", "11.0.1")        # demasiado adentro
    fake_tomcat(home, "sin-catalina", "8.5.1", catalina_sh=False)           # sin bin/catalina.sh: no sirve en Linux
    (home / "Descargas").mkdir()
    c = fake_tomcat(home / "Descargas" / "tomcat", "apache-tomcat-11.0.30", "11.0.30")
    roots = tc.search_roots()
    assert (str(home), 2) in roots and ("/opt", 1) in roots and ("/usr/local", 1) in roots
    assert (str(home / "Descargas"), 2) in roots
    found = [f["dir"] for f in tc.detect_tomcats()]
    assert found == [os.path.normpath(c), os.path.normpath(a), os.path.normpath(b)]
    assert all(not f.endswith("sin-catalina") and "11.0.1" not in f for f in found)


def test_registrar_crea_el_servicio(linux):
    d = fake_tomcat(linux / "home")
    added = tc.register_tomcats([{"dir": str(d)}])
    assert [i["id"] for i in added] == ["10.1.40"]
    assert units(linux) == ["tomcat-control-10.1.40.service"]
    texto = (linux / "cfg" / "systemd" / "user" / "tomcat-control-10.1.40.service").read_text()
    assert f"ExecStart={d}/bin/catalina.sh run" in texto and f"CATALINA_BASE={d}" in texto
    assert os.stat(d / "bin" / "catalina.sh").st_mode & stat.S_IXUSR       # quedó ejecutable
    assert ["systemctl", "--user", "daemon-reload"] in LLAMADAS
    assert tc.register_tomcats([{"dir": str(d) + "/"}]) == []               # ya estaba: nada nuevo


def test_no_pisa_un_servicio_existente(linux):
    d = fake_tomcat(linux / "home")
    udir = linux / "cfg" / "systemd" / "user"
    udir.mkdir(parents=True)
    (udir / "tomcat-control-10.1.40.service").write_text("# lo cambié a mano\n")
    os.makedirs(os.path.dirname(tc.CONF))
    open(tc.CONF, "w").write(f"10.1.40\t{d}\n")
    assert tc.ensure_units() == []
    assert (udir / "tomcat-control-10.1.40.service").read_text() == "# lo cambié a mano\n"
    assert ["systemctl", "--user", "daemon-reload"] not in LLAMADAS


def test_repara_los_que_no_tienen_servicio(linux):
    """Instalado con el paquete de AUR (o borraste el servicio): lo crea al abrir la app."""
    d = fake_tomcat(linux / "home")
    os.makedirs(os.path.dirname(tc.CONF))
    open(tc.CONF, "w").write(f"10.1.40\t{d}\nviejo\t{linux}/ya-no-existe\n")
    assert [i["id"] for i in tc.ensure_units()] == ["10.1.40"]              # la carpeta que no existe, no
    assert units(linux) == ["tomcat-control-10.1.40.service"]
    assert tc.ensure_units() == []


def test_quitar_detiene_y_borra_el_servicio(linux):
    d = fake_tomcat(linux / "home")
    tc.register_tomcats([{"dir": str(d)}])
    assert tc.unregister("10.1.40")
    assert ["systemctl", "--user", "disable", "--now", "tomcat-control-10.1.40.service"] in LLAMADAS
    assert units(linux) == [] and tc.load_instances() == [] and d.exists()   # la carpeta queda


def test_agregar_a_mano(linux):
    d = fake_tomcat(linux / "home")
    ok, msg = tc.add_tomcat_dir(str(d))
    assert ok and msg == "Agregado: Tomcat 10.1.40"
    assert tc.add_tomcat_dir(str(d)) == (True, f"{d} ya estaba en la lista.")
    sin = fake_tomcat(linux / "home", "otro", catalina_sh=False)
    ok, msg = tc.add_tomcat_dir(str(sin))
    assert not ok and "bin/catalina.sh" in msg
    ok, msg = tc.add_tomcat_dir(str(linux / "home"))
    assert not ok and "conf/server.xml" in msg and "\\" not in msg


def test_el_tomcat_de_la_distro_no_se_agrega(linux):
    arch = fake_tomcat(linux / "usr-share", "tomcat10")
    assert tc.distro_tomcats() == ["tomcat10"]
    ok, msg = tc.add_tomcat_dir(str(arch))
    assert not ok and "sudo systemctl start tomcat10" in msg
    assert tc.load_instances() == [] and units(linux) == []


def test_aviso_si_no_puede_escribir(linux, monkeypatch):
    d = fake_tomcat(linux / "home")
    real = os.access
    monkeypatch.setattr(tc.os, "access", lambda p, m: False if str(p).endswith("/logs") else real(p, m))
    ok, msg = tc.add_tomcat_dir(str(d))
    assert ok and "no va a poder iniciar" in msg and 'sudo chown -R' in msg and f'"{d}"' in msg


def test_terminal_buscar_agregar_quitar(linux, capsys):
    a = fake_tomcat(linux / "home")
    b = fake_tomcat(linux / "otra", "apache-tomcat-9.0.99", "9.0.99")
    assert tc.cli(["buscar"]) == 0
    out = capsys.readouterr().out
    assert "Tomcat 10.1.40" in out and "(nuevo)" in out and str(a) in out
    assert tc.cli(["agregar", str(b)]) == 0 and "Agregado: Tomcat 9.0.99" in capsys.readouterr().out
    assert units(linux) == ["tomcat-control-10.1.40.service", "tomcat-control-9.0.99.service"]
    assert tc.cli(["quitar", "9.0.99"]) == 0 and "se detuvo" in capsys.readouterr().out
    assert units(linux) == ["tomcat-control-10.1.40.service"]


def test_terminal_primera_vez_busca_sola(linux, capsys):
    fake_tomcat(linux / "home")
    assert not os.path.exists(tc.CONF)
    assert tc.cli(["list"]) == 0
    assert "10.1.40" in capsys.readouterr().out and units(linux) == ["tomcat-control-10.1.40.service"]


def test_terminal_no_vuelve_a_buscar_si_ya_habia_lista(linux, capsys, monkeypatch):
    """Si quitaste todos a propósito, no los vuelve a agregar solo."""
    fake_tomcat(linux / "home")
    os.makedirs(os.path.dirname(tc.CONF))
    open(tc.CONF, "w").close()
    monkeypatch.setattr(tc, "detect_tomcats", lambda: pytest.fail("no debía buscar"))
    assert tc.cli(["list"]) == 1 and "tomcat-control buscar" in capsys.readouterr().out


def test_menu_de_la_ventana_en_linux(ventana, monkeypatch):
    monkeypatch.setattr(tc, "WINDOWS", False)
    assert ventana.b_more is not None and "permisos" not in ventana.b_more.toolTip()
    ventana.fill_more()
    textos = [a.text() for a in ventana.more_menu.actions() if a.text()]
    assert textos[:3] == ["Buscar Tomcat en esta PC", "Agregar carpeta de Tomcat…", "Quitar «Tomcat 9.0.99» de la lista"]
    assert not any("Permitir" in t for t in textos)
