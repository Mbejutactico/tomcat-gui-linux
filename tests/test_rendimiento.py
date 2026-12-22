"""Pruebas de la optimización de la 2.3.1: en cada vuelta (cada 2 s) Tomcat Control ya no ejecuta «ss» ni
«systemctl is-enabled», ni vuelve a abrir el .jar de la herramienta de migración o a procesar server.xml si no
cambiaron. Todo tiene que dar exactamente lo mismo que antes, también cuando los archivos cambian."""
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import time
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import tomcat_control as tc                                # noqa: E402

solo_linux = pytest.mark.skipif(tc.WINDOWS, reason="Linux")          # server.xml y la herramienta: también en Windows
PROC_LISTENING = tc.proc_listening                        # la de verdad (la ventana de las pruebas la reemplaza)


@pytest.fixture
def puertos_reales(monkeypatch):
    monkeypatch.setattr(tc, "proc_listening", PROC_LISTENING)


# ---------------------------------------------------------------- cómo era en la 2.3.0
def port_of_anterior(inst):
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


def host_config_anterior(inst):
    try:
        xml = open(os.path.join(inst["dir"], "conf", "server.xml"), encoding="utf-8", errors="replace").read()
    except OSError:
        xml = ""
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.S)
    return tc._host_config(inst, xml)


def server_xml_al_azar(rng):
    partes = []
    if rng.random() < 0.3:
        partes.append('<!-- <Connector port="1111" protocol="HTTP/1.1"/> -->')
    for _ in range(rng.randint(0, 3)):
        proto = rng.choice(["HTTP/1.1", "AJP/1.3", "org.apache.coyote.http11.Http11NioProtocol", "ajp", None])
        port = rng.randint(1, 65535)
        attrs = [f'port="{port}"'] if rng.random() < 0.9 else []
        if proto:
            attrs.insert(rng.randint(0, len(attrs)), f'protocol="{proto}"')
        sep = rng.choice([" ", "\n    "])
        partes.append(f"<Connector{sep}{sep.join(attrs)}{sep}/>")
        if rng.random() < 0.2:
            partes.append("<!-- comentario\n con <Connector port=\"2222\"/> adentro -->")
    host = rng.choice(['<Host name="localhost" appBase="webapps"/>', '<Host appBase="apps" name="localhost" autoDeploy="false"/>',
                       '<Host name="otro" appBase="x"/><Host name="localhost" legacyAppBase="${catalina.base}/viejas"/>', ""])
    engine = rng.choice(['<Engine name="Catalina" defaultHost="localhost">', '<Engine defaultHost="localhost">', "<Engine>"])
    return "<Server>" + "".join(partes) + engine + host + "</Engine></Server>"


@pytest.fixture
def inst(tmp_path):
    d = tmp_path / "apache-tomcat-11.0.30"
    (d / "conf").mkdir(parents=True)
    (d / "lib").mkdir()
    return {"id": "11.0.30", "dir": str(d)}


# ---------------------------------------------------------------- server.xml
def test_puerto_y_host_igual_que_antes_con_miles_de_archivos(inst):
    rng = random.Random(7)
    path = os.path.join(inst["dir"], "conf", "server.xml")
    for caso in range(300 if tc.WINDOWS else 1500):
        if rng.random() < 0.03 and not tc.WINDOWS:
            if os.path.exists(path):
                os.remove(path)                              # a veces no hay server.xml
        else:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(server_xml_al_azar(rng))
        assert tc.port_of(inst) == port_of_anterior(inst), caso
        assert tc.host_config(inst) == host_config_anterior(inst), caso
        assert tc.port_of(inst) == port_of_anterior(inst), caso      # la segunda vez, desde lo guardado


def test_server_xml_cambiado_al_instante_con_el_mismo_tamano_y_fecha(inst):
    """Aunque el archivo cambie en el mismo instante y con el mismo tamaño, se nota (se compara el texto)."""
    path = os.path.join(inst["dir"], "conf", "server.xml")
    with open(path, "w") as fh:
        fh.write('<Server><Connector port="8080" protocol="HTTP/1.1"/></Server>')
    st = os.stat(path)
    assert tc.port_of(inst) == 8080
    with open(path, "w") as fh:
        fh.write('<Server><Connector port="9090" protocol="HTTP/1.1"/></Server>')
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))       # misma fecha, mismo tamaño
    assert os.stat(path).st_size == st.st_size
    assert tc.port_of(inst) == 9090


def test_host_config_no_se_puede_romper_desde_afuera(inst):
    with open(os.path.join(inst["dir"], "conf", "server.xml"), "w") as fh:
        fh.write('<Server><Engine name="Catalina" defaultHost="localhost"><Host name="localhost" appBase="webapps"/></Engine></Server>')
    hc = tc.host_config(inst)
    hc["app_base"] = "/roto"                                 # quien lo use puede cambiar su copia
    assert tc.host_config(inst)["app_base"] == os.path.join(inst["dir"], "webapps")


# ---------------------------------------------------------------- la herramienta de migración
def jar(path, valido=True, relleno=0):
    with zipfile.ZipFile(path, "w") as z:
        if valido:
            z.writestr(tc.TOOL_CLASS, b"x")
        z.writestr("otro.txt", b"y" * relleno)


def test_herramienta_de_migracion_se_abre_solo_si_cambia(inst, monkeypatch):
    lib = os.path.join(inst["dir"], "lib")
    abiertos = []
    orig = tc.is_migration_jar
    monkeypatch.setattr(tc, "is_migration_jar", lambda p: abiertos.append(p) or orig(p))
    assert tc.migration_tool(inst) is None
    jar(os.path.join(lib, "jakartaee-migration-1.0.9-shaded.jar"))
    assert tc.migration_tool(inst) == os.path.join(lib, "jakartaee-migration-1.0.9-shaded.jar")
    n = len(abiertos)
    for _ in range(10):                                      # 10 vueltas: no se vuelve a abrir
        assert tc.migration_tool(inst) == os.path.join(lib, "jakartaee-migration-1.0.9-shaded.jar")
    assert len(abiertos) == n
    jar(os.path.join(lib, "jakartaee-migration-1.0.9-shaded.jar"), valido=False, relleno=50)   # reemplazado por uno roto
    assert tc.migration_tool(inst) is None
    jar(os.path.join(lib, "a-migration-viejo.jar"), valido=False)                              # otro candidato, roto
    jar(os.path.join(lib, "z-migration-nuevo.jar"))
    assert tc.migration_tool(inst) == os.path.join(lib, "z-migration-nuevo.jar")
    os.remove(os.path.join(lib, "z-migration-nuevo.jar"))
    assert tc.migration_tool(inst) is None
    shutil.rmtree(lib)
    assert tc.migration_tool(inst) is None                   # sin carpeta lib


def test_herramienta_de_migracion_se_revisa_igual_cada_minuto(inst, monkeypatch):
    lib = os.path.join(inst["dir"], "lib")
    jar(os.path.join(lib, "migration.jar"))
    assert tc.migration_tool(inst)
    abiertos = []
    orig = tc.is_migration_jar
    monkeypatch.setattr(tc, "is_migration_jar", lambda p: abiertos.append(p) or orig(p))
    ahora = time.monotonic()
    monkeypatch.setattr(tc.time, "monotonic", lambda: ahora + 61)
    assert tc.migration_tool(inst)
    assert abiertos == [os.path.join(lib, "migration.jar")]


# ---------------------------------------------------------------- iniciar al encender la PC
@pytest.fixture
def systemd(tmp_path, monkeypatch, inst):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    d = cfg / "systemd" / "user"
    d.mkdir(parents=True)
    (d / tc.unit(inst)).write_text(tc.unit_text(inst))
    estado = {"on": False, "mudo": False, "llamadas": []}

    def run(cmd, timeout=10):
        estado["llamadas"].append(cmd[2:4])
        if cmd[:3] == ["systemctl", "--user", "is-enabled"]:
            if estado["mudo"]:
                return 1, ""                                 # systemd no contestó (recién encendida la PC, ocupado…)
            return (0, "enabled") if estado["on"] else (1, "disabled")
        if cmd[:3] in (["systemctl", "--user", "enable"], ["systemctl", "--user", "disable"]):
            on = cmd[2] == "enable"
            wants = d / "default.target.wants"
            wants.mkdir(exist_ok=True)
            link = wants / tc.unit(inst)
            if on and not link.is_symlink():
                link.symlink_to(d / tc.unit(inst))
            if not on and link.is_symlink():
                link.unlink()
            estado["on"] = on
            return 0, ""
        return 1, ""
    monkeypatch.setattr(tc, "run", run)
    tc._ENABLED.clear()
    estado["dir"] = d
    return estado


def preguntas(estado):
    return sum(1 for c in estado["llamadas"] if c[0] == "is-enabled")


@solo_linux
def test_inicio_al_encender_se_pregunta_solo_si_cambia(inst, systemd):
    assert tc.enabled(inst) is False
    for _ in range(20):                                      # 20 vueltas sin cambios: una sola pregunta
        assert tc.enabled(inst) is False
    assert preguntas(systemd) == 1
    assert tc.set_enabled(inst, True) == (True, "")          # desde la ventana
    assert tc.enabled(inst) is True
    assert preguntas(systemd) == 2
    tc.run(["systemctl", "--user", "disable", tc.unit(inst)])   # desde la terminal, por fuera
    assert tc.enabled(inst) is False                         # se nota enseguida (cambió el enlace)
    tc.run(["systemctl", "--user", "enable", tc.unit(inst)])
    assert tc.enabled(inst) is True


@solo_linux
def test_inicio_al_encender_se_revisa_igual_cada_30_segundos(inst, systemd, monkeypatch):
    tc.enabled(inst)
    systemd["on"] = True                                     # algo que no toca los archivos (raro): igual se ve
    ahora = time.monotonic()
    monkeypatch.setattr(tc.time, "monotonic", lambda: ahora + 31)
    assert tc.enabled(inst) is True


@solo_linux
def test_inicio_al_encender_si_systemd_no_contesta_no_se_guarda(inst, systemd):
    """Si systemd falla una vez, a los 2 s se vuelve a preguntar (como en la 2.3.0): no queda «no» 30 segundos."""
    systemd["on"] = systemd["mudo"] = True
    assert tc.enabled(inst) is False
    assert tc.enabled(inst) is False
    assert preguntas(systemd) == 2
    systemd["mudo"] = False
    assert tc.enabled(inst) is True                          # en la siguiente vuelta ya está bien
    assert tc.enabled(inst) is True
    assert preguntas(systemd) == 3


@solo_linux
@pytest.mark.skipif(shutil.which("systemctl") is None, reason="sin systemctl")
def test_systemctl_de_verdad_contesta_con_texto(tmp_path):
    """Lo que se guarda depende de que «is-enabled» escriba su respuesta: se comprueba con el systemctl de verdad,
    sobre una carpeta aparte (--root), sin tocar los servicios de esta PC."""
    d = tmp_path / "etc" / "systemd" / "user"
    d.mkdir(parents=True)
    (d / "prueba.service").write_text(tc.unit_text({"id": "prueba", "dir": "/opt/tomcat"}))
    ctl = ["systemctl", "--global", f"--root={tmp_path}"]
    assert tc.run(ctl + ["is-enabled", "prueba.service"]) == (1, "disabled")
    assert tc.run(ctl + ["enable", "prueba.service"])[0] == 0
    assert tc.run(ctl + ["is-enabled", "prueba.service"]) == (0, "enabled")


@solo_linux
def test_inicio_al_encender_si_se_borra_el_servicio(inst, systemd):
    tc.set_enabled(inst, True)
    assert tc.enabled(inst) is True
    os.remove(systemd["dir"] / tc.unit(inst))                # el servicio ya no existe
    systemd["on"] = False
    assert tc.enabled(inst) is False


# ---------------------------------------------------------------- puerto escuchando, sin «ss»
@solo_linux
def test_puerto_escuchando_sin_ejecutar_ss(monkeypatch, puertos_reales):
    llamadas = []
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: llamadas.append(cmd) or (1, ""))
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    port = s.getsockname()[1]
    try:
        assert tc.listening(port) is True
    finally:
        s.close()
    assert tc.listening(port) is False
    c = socket.socket()                                      # un puerto conectado pero que no escucha
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    c.connect(srv.getsockname())
    local = c.getsockname()[1]
    try:
        assert tc.listening(local) is False
    finally:
        c.close()
        srv.close()
    assert llamadas == []                                    # ni un programa


@solo_linux
@pytest.mark.skipif(not socket.has_ipv6, reason="sin IPv6")
def test_puerto_escuchando_en_ipv6(puertos_reales):
    try:
        s = socket.socket(socket.AF_INET6)
        s.bind(("::1", 0))
    except OSError:
        pytest.skip("IPv6 desactivado")
    s.listen()
    try:
        assert tc.listening(s.getsockname()[1]) is True
    finally:
        s.close()


@solo_linux
@pytest.mark.skipif(shutil.which("ss") is None, reason="sin ss")
def test_puerto_escuchando_igual_que_ss(puertos_reales):
    socks = []
    for _ in range(3):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen()
        socks.append(s)
    try:
        out = subprocess.run(["ss", "-ltnH"], capture_output=True, text=True).stdout
        de_ss = {int(m) for m in re.findall(r":(\d+)\s", out)}
        assert {s.getsockname()[1] for s in socks} <= de_ss
        for p in de_ss | {1, 9, 65535, 65536, 99999}:        # todo lo que ve ss y algunos que no (o que no existen)
            assert PROC_LISTENING(p) is (p in de_ss), p
    finally:
        for s in socks:
            s.close()


@solo_linux
def test_puerto_escuchando_en_tcp6_como_java(monkeypatch, puertos_reales):
    """Java escucha en tcp6 también para IPv4. Con el formato de /proc/net/tcp6, sin depender de que haya IPv6 aquí."""
    import builtins
    import io
    titulos = b"  sl  local_address                         remote_address                        st tx_queue rx_queue\n"
    cero, local = b"0" * 32, b"0000000000000000FFFF00000100007F"
    fila = b"%4d: %s:%04X %s:%04X %s 00000000:00000000 00:00000000 00000000  1000        0 4321 1 0000000000000000 100 0 0 10 0\n"
    tcp6 = titulos + (fila % (0, cero, 8080, cero, 0, b"0A")                 # Tomcat, escuchando
                      + fila % (1, local, 8005, cero, 0, b"0A")              # el puerto de apagado
                      + fila % (2, local, 40001, local, 9090, b"01")         # conectado a otro en el 9090
                      + fila % (3, local, 9091, local, 40002, b"06"))        # uno que se está cerrando
    orig_open = builtins.open

    def falso(path, *a, **k):
        if path == "/proc/net/tcp6":
            return io.BufferedReader(io.BytesIO(tcp6))
        return io.BufferedReader(io.BytesIO(titulos)) if path == "/proc/net/tcp" else orig_open(path, *a, **k)
    monkeypatch.setattr(builtins, "open", falso)
    assert [p for p in (8080, 8005, 40001, 9090, 9091, 40002, 80, 808) if tc.listening(p)] == [8080, 8005]


@solo_linux
def test_sin_proc_usa_ss(monkeypatch, puertos_reales):
    import builtins
    orig_open = builtins.open

    def sin_proc(path, *a, **k):
        if str(path).startswith("/proc/net/"):
            raise PermissionError(path)
        return orig_open(path, *a, **k)
    monkeypatch.setattr(builtins, "open", sin_proc)
    pedidos = []
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: pedidos.append(cmd) or (0, "LISTEN 0 100 *:8080 *:*"))
    assert PROC_LISTENING(8080) is None
    assert tc.listening(8080) is True
    assert pedidos and pedidos[0][0] == "ss"


# ---------------------------------------------------------------- la ventana: cuántos programas por vuelta
@solo_linux
def test_cada_vuelta_ejecuta_un_solo_programa(ventana, monkeypatch):
    llamadas = []

    def run(cmd, timeout=10):
        llamadas.append(cmd[:3])
        if cmd[:3] == ["systemctl", "--user", "show"]:
            return 0, "inactive\n0"
        return 1, "disabled" if "is-enabled" in cmd else ""
    monkeypatch.setattr(tc, "run", run)
    monkeypatch.setattr(tc, "manual_pid", lambda inst: None)
    tc._ENABLED.clear()
    ventana.poll()
    llamadas.clear()
    for _ in range(5):
        ventana.poll()
    shows = sum(1 for c in llamadas if c == ["systemctl", "--user", "show"])
    otros = [c for c in llamadas if c != ["systemctl", "--user", "show"]]
    assert shows == 5 * len(ventana.instances)               # el estado de cada Tomcat, en cada vuelta
    assert otros == []                                       # nada más: ni ss ni is-enabled
