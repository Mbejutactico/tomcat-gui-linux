"""Pruebas de las apps (WAR): leer server.xml, versión de Tomcat, javax o jakarta, desplegar, reemplazar,
eliminar a la papelera, herramienta de migración y seguimiento del registro. Sin Tomcat real ni pantalla.
Uso: python -m pytest tests/"""
import io
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tomcat_control as tc                                # noqa: E402

SERVER_XML = """<Server port="8005"><Service name="Catalina">
<Connector port="8081" protocol="HTTP/1.1"/>
<Engine name="Catalina" defaultHost="localhost">
  <Host name="localhost" appBase="webapps" unpackWARs="true" autoDeploy="true"></Host>
</Engine></Service></Server>"""


def jar_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def make_war(path, files):
    path.write_bytes(jar_bytes(files))
    return str(path)


def clase(usa):
    """Bytes parecidos a un .class que hace referencia a un paquete (como en el constant pool)."""
    return b"\xca\xfe\xba\xbe\x00\x00\x00\x37" + usa.encode() + b"\x01\x00"


@pytest.fixture
def tomcat(tmp_path, monkeypatch):
    def crear(version="11.0.30", server_xml=SERVER_XML, tool=False):
        d = tmp_path / f"apache-tomcat-{version}"
        (d / "conf").mkdir(parents=True)
        (d / "lib").mkdir()
        (d / "webapps").mkdir()
        (d / "logs").mkdir()
        (d / "conf" / "server.xml").write_text(server_xml)
        (d / "lib" / "catalina.jar").write_bytes(jar_bytes(
            {"org/apache/catalina/util/ServerInfo.properties": f"server.info=Apache Tomcat/{version}\n"
                                                               f"server.number={version}.0\n"}))
        if tool:
            (d / "lib" / "jakartaee-migration-1.0.12-shaded.jar").write_bytes(jar_bytes({tc.TOOL_CLASS: b"x"}))
        return {"id": version, "dir": str(d)}
    monkeypatch.setenv("TOMCAT_CONTROL_TRASH", "xdg")          # papelera propia, dentro de tmp_path
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(tc, "CONF", str(tmp_path / "instances.conf"))
    return crear


def u(p):
    """Ruta con / (en Windows las rutas usan \\)."""
    return p.replace(os.sep, "/")


def en_papelera(tmp_path):
    files = tmp_path / "data" / "Trash" / "files"
    return sorted(os.listdir(files)) if files.exists() else []


# ------------------------------------------------------------ server.xml y versión
def test_carpetas_por_defecto(tomcat):
    inst = tomcat()
    hc = tc.host_config(inst)
    assert hc["app_base"] == os.path.join(inst["dir"], "webapps")
    assert hc["legacy_base"] == os.path.join(inst["dir"], "webapps-javaee")
    assert hc["config_base"] == os.path.join(inst["dir"], "conf", "Catalina", "localhost")
    assert hc["auto_deploy"] is True


def test_carpetas_personalizadas(tomcat, tmp_path):
    xml = """<Server><!-- <Host name="localhost" appBase="comentado"/> -->
    <Engine name="Motor" defaultHost="dev"><Host name="otro" appBase="no"/>
    <Host name="dev" appBase="${catalina.base}/apps" legacyAppBase="/srv/viejas" autoDeploy="false"/>
    </Engine></Server>"""
    inst = tomcat(server_xml=xml)
    hc = tc.host_config(inst)
    assert hc["app_base"] == os.path.join(inst["dir"], "apps")
    assert u(hc["legacy_base"]) == "/srv/viejas"
    assert hc["config_base"] == os.path.join(inst["dir"], "conf", "Motor", "dev")
    assert hc["auto_deploy"] is False


def test_carpetas_sin_server_xml(tmp_path):
    hc = tc.host_config({"id": "x", "dir": str(tmp_path / "no")})
    assert u(hc["app_base"]).endswith("/no/webapps") and u(hc["legacy_base"]).endswith("/no/webapps-javaee")


@pytest.mark.parametrize("version,major,legado", [("9.0.122", 9, False), ("10.1.63", 10, True), ("11.0.30", 11, True)])
def test_version_principal(tomcat, version, major, legado):
    inst = tomcat(version)
    inst["id"] = "mi-tomcat"                              # se lee de catalina.jar, no del nombre
    assert tc.tomcat_major(inst) == major
    assert tc.supports_legacy(inst) is legado


def test_version_por_nombre_si_no_hay_jar(tmp_path):
    assert tc.tomcat_major({"id": "11.0.15", "dir": str(tmp_path)}) == 11
    assert tc.tomcat_major({"id": "pruebas", "dir": str(tmp_path)}) is None
    assert tc.supports_legacy({"id": "pruebas", "dir": str(tmp_path)}) is False


# ------------------------------------------------------------ nombres y direcciones
@pytest.mark.parametrize("nombre,ruta", [("ROOT", "/"), ("miapp", "/miapp"), ("a#b", "/a/b"),
                                         ("app##2.0", "/app"), ("ROOT##3", "/")])
def test_direccion(nombre, ruta):
    assert tc.context_path(nombre) == ruta


@pytest.mark.parametrize("nombre,valido", [("miapp", True), ("mi-app_1.0", True), ("a#b", True), ("app##2", True),
                                           ("", False), (".oculta", False), ("../x", False), ("a/b", False),
                                           ("con espacio", False), ("a..b", False), ("ñandú", False)])
def test_nombre_valido(nombre, valido):
    assert tc.valid_app_name(nombre) is valido


@pytest.mark.parametrize("archivo,nombre", [("/x/miapp.war", "miapp"), ("/x/Mi App (2).WAR", "Mi-App-2"),
                                            ("/x/demo-1.0-SNAPSHOT.war", "demo-1.0-SNAPSHOT"), ("/x/.war", "app")])
def test_nombre_sugerido(archivo, nombre):
    assert tc.name_for(archivo) == nombre
    assert tc.valid_app_name(tc.name_for(archivo))


# ------------------------------------------------------------ javax o jakarta
def test_war_javax(tmp_path):
    war = make_war(tmp_path / "a.war", {"WEB-INF/classes/demo/Hi.class": clase("javax/servlet/http/HttpServlet")})
    assert tc.war_kind(war) == ("javax", "WEB-INF/classes/demo/Hi.class")


def test_war_jakarta(tmp_path):
    war = make_war(tmp_path / "a.war", {"WEB-INF/classes/demo/Hi.class": clase("jakarta/servlet/http/HttpServlet")})
    assert tc.war_kind(war)[0] == "jakarta"


def test_war_jsp_javax(tmp_path):
    war = make_war(tmp_path / "a.war", {"index.jsp": b'<%@ page import="javax.servlet.http.Cookie" %>'})
    assert tc.war_kind(war) == ("javax", "index.jsp")


def test_war_solo_estatico(tmp_path):
    war = make_war(tmp_path / "a.war", {"index.html": b"<h1>hola</h1>", "WEB-INF/web.xml": b"<web-app/>"})
    assert tc.war_kind(war) == ("neutral", "")


def test_war_ignora_paquetes_de_java_se(tmp_path):
    # javax.sql, javax.crypto, javax.swing son de Java, no de Java EE: no hacen falta convertir
    war = make_war(tmp_path / "a.war", {"WEB-INF/classes/A.class": clase("javax/sql/DataSource javax/crypto/Cipher")})
    assert tc.war_kind(war)[0] == "neutral"


def test_war_biblioteca_javax(tmp_path):
    lib = jar_bytes({"org/viejo/Filtro.class": clase("javax/servlet/Filter")})
    war = make_war(tmp_path / "a.war", {"WEB-INF/classes/A.class": clase("java/lang/Object"),
                                        "WEB-INF/lib/viejo.jar": lib})
    assert tc.war_kind(war) == ("javax", "WEB-INF/lib/viejo.jar")


def test_war_codigo_propio_manda(tmp_path):
    # El código de la app es jakarta aunque traiga una biblioteca que todavía menciona javax
    war = make_war(tmp_path / "a.war", {"WEB-INF/classes/A.class": clase("jakarta/servlet/http/HttpServlet"),
                                        "WEB-INF/lib/x.jar": jar_bytes({"X.class": clase("javax/servlet/Filter")})})
    assert tc.war_kind(war)[0] == "jakarta"


def test_war_biblioteca_jakarta(tmp_path):
    war = make_war(tmp_path / "a.war", {"WEB-INF/lib/spring.jar": jar_bytes({"S.class": clase("jakarta/servlet/Filter")})})
    assert tc.war_kind(war) == ("jakarta", "WEB-INF/lib/spring.jar")


def test_war_invalido(tmp_path):
    (tmp_path / "a.war").write_text("esto no es un zip")
    assert tc.war_kind(str(tmp_path / "a.war"))[0] == "invalid"
    assert tc.war_kind(str(tmp_path / "no-existe.war"))[0] == "invalid"


def test_war_con_biblioteca_rota(tmp_path):
    war = make_war(tmp_path / "a.war", {"WEB-INF/lib/roto.jar": b"no es un jar"})
    assert tc.war_kind(war)[0] == "neutral"


# ------------------------------------------------------------ lista de apps
def test_lista_de_apps(tomcat):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    os.makedirs(os.path.join(w, "ROOT"))
    os.makedirs(os.path.join(w, "manager"))
    open(os.path.join(w, "tienda.war"), "w").close()
    os.makedirs(os.path.join(w, "tienda"))
    open(os.path.join(w, ".oculta.war"), "w").close()
    open(os.path.join(w, ".a.war" + tc.PART), "w").close()
    open(os.path.join(w, "nota.txt"), "w").close()
    os.makedirs(os.path.join(inst["dir"], "webapps-javaee"))
    open(os.path.join(inst["dir"], "webapps-javaee", "vieja.war"), "w").close()
    cfg = os.path.join(inst["dir"], "conf", "Catalina", "localhost")
    os.makedirs(cfg)
    open(os.path.join(cfg, "externa.xml"), "w").close()
    lista = {a["name"]: a for a in tc.apps(inst)}
    assert sorted(lista) == ["ROOT", "externa", "manager", "tienda", "vieja"]
    assert lista["ROOT"]["builtin"] and lista["manager"]["builtin"] and not lista["tienda"]["builtin"]
    assert lista["tienda"]["war"] and lista["tienda"]["dir"] and not lista["tienda"]["legacy"]
    assert lista["vieja"]["legacy"] and not lista["vieja"]["war"]
    assert lista["externa"]["xml"]
    assert [a["name"] for a in tc.apps(inst)] == ["externa", "tienda", "vieja", "ROOT", "manager"]  # las de Tomcat al final
    assert tc.webapps(inst) == ["ROOT", "externa", "manager", "tienda", "vieja"]


# ------------------------------------------------------------ desplegar
def test_desplegar(tomcat, tmp_path):
    inst = tomcat()
    war = make_war(tmp_path / "Mi Tienda.war", {"index.html": b"hola"})
    ok, dest, info = tc.deploy(inst, war)
    assert ok and dest == os.path.join(inst["dir"], "webapps", "Mi-Tienda.war")
    assert open(dest, "rb").read() == open(war, "rb").read()
    assert info["path"] == "/Mi-Tienda" and not info["legacy"]
    assert os.path.getmtime(dest) >= os.path.getmtime(war)            # fecha nueva: Tomcat ve el cambio
    assert not [n for n in os.listdir(os.path.dirname(dest)) if n.endswith(tc.PART)]


def test_desplegar_con_nombre(tomcat, tmp_path):
    inst = tomcat()
    war = make_war(tmp_path / "demo-1.0-SNAPSHOT.war", {"index.html": b"x"})
    ok, dest, info = tc.deploy(inst, war, name="ROOT")
    assert ok and u(dest).endswith("/webapps/ROOT.war") and info["path"] == "/"
    ok, msg, _ = tc.deploy(inst, war, name="../fuera")
    assert not ok and "nombre" in msg


def test_desplegar_ya_existe(tomcat, tmp_path):
    inst = tomcat()
    v1 = make_war(tmp_path / "v1.war", {"index.html": b"uno"})
    v2 = make_war(tmp_path / "v2.war", {"index.html": b"dos"})
    assert tc.deploy(inst, v1, name="app")[0]
    ok, msg, info = tc.deploy(inst, v2, name="app")
    assert not ok and info.get("exists") and "/app" in msg
    ok, dest, info = tc.deploy(inst, v2, name="app", replace=True)
    assert ok and open(dest, "rb").read() == open(v2, "rb").read()
    assert en_papelera(tmp_path) == ["app.war"]                      # la versión anterior no se pierde
    assert info["replaced"] == [dest]


def test_reemplazar_deja_la_carpeta_desplegada_a_tomcat(tomcat, tmp_path):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    os.makedirs(os.path.join(w, "app", "META-INF"))
    open(os.path.join(w, "app", "META-INF", "war-tracker"), "w").close()
    open(os.path.join(w, "app.war"), "w").close()
    ok, _, _ = tc.deploy(inst, make_war(tmp_path / "n.war", {"a": b"b"}), name="app", replace=True)
    assert ok and os.path.isdir(os.path.join(w, "app"))           # Tomcat la redespliega solo (war-tracker)


def test_reemplazar_carpeta_hecha_a_mano(tomcat, tmp_path):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    os.makedirs(os.path.join(w, "app"))                             # app copiada a mano, sin WAR
    ok, _, _ = tc.deploy(inst, make_war(tmp_path / "n.war", {"a": b"b"}), name="app", replace=True)
    assert ok and not os.path.exists(os.path.join(w, "app")) and en_papelera(tmp_path) == ["app"]


def test_desplegar_vieja_en_webapps_javaee(tomcat, tmp_path):
    inst = tomcat("11.0.30")
    war = make_war(tmp_path / "vieja.war", {"WEB-INF/classes/A.class": clase("javax/servlet/Filter")})
    ok, dest, info = tc.deploy(inst, war, legacy=True)
    assert ok and dest == os.path.join(inst["dir"], "webapps-javaee", "vieja.war")   # la carpeta se crea sola
    assert info["converted"] == os.path.join(inst["dir"], "webapps", "vieja.war")


def test_vieja_reemplaza_a_la_convertida(tomcat, tmp_path):
    inst = tomcat("11.0.30")
    war = make_war(tmp_path / "vieja.war", {"a": b"1"})
    assert tc.deploy(inst, war, legacy=True)[0]
    open(os.path.join(inst["dir"], "webapps", "vieja.war"), "w").close()   # lo que convirtió Tomcat
    ok, _, info = tc.deploy(inst, make_war(tmp_path / "v2.war", {"a": b"2"}), name="vieja", legacy=True, replace=True)
    assert ok
    # El original viejo y la conversión anterior van a la papelera: Tomcat convierte el nuevo
    assert sorted(os.path.basename(p) for p in info["replaced"]) == ["vieja.war", "vieja.war"]
    assert not os.path.exists(os.path.join(inst["dir"], "webapps", "vieja.war"))


def test_nueva_reemplaza_a_una_vieja(tomcat, tmp_path):
    inst = tomcat("11.0.30")
    assert tc.deploy(inst, make_war(tmp_path / "a.war", {"a": b"1"}), name="app", legacy=True)[0]
    ok, dest, _ = tc.deploy(inst, make_war(tmp_path / "b.war", {"a": b"2"}), name="app", replace=True)
    assert ok and u(dest).endswith("/webapps/app.war")
    assert not os.path.exists(os.path.join(inst["dir"], "webapps-javaee", "app.war"))  # si no, la reconvertiría


def test_vieja_en_tomcat_9_no(tomcat, tmp_path):
    ok, msg, _ = tc.deploy(tomcat("9.0.122"), make_war(tmp_path / "a.war", {"a": b"1"}), legacy=True)
    assert not ok and "Tomcat 10" in msg


def test_desplegar_el_mismo_archivo(tomcat):
    inst = tomcat()
    dest = make_war(__import__("pathlib").Path(inst["dir"]) / "webapps" / "app.war", {"a": b"1"})
    ok, msg, _ = tc.deploy(inst, dest, replace=True)
    assert not ok and "otra carpeta" in msg and os.path.exists(dest)


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows chmod no quita el permiso de una carpeta")
def test_desplegar_sin_permiso(tomcat, tmp_path):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    os.chmod(w, 0o500)
    try:
        if os.access(w, os.W_OK):
            pytest.skip("se ejecuta como root")
        ok, msg, _ = tc.deploy(inst, make_war(tmp_path / "a.war", {"a": b"1"}))
        assert not ok and "No pude copiar" in msg
    finally:
        os.chmod(w, 0o755)


# ------------------------------------------------------------ eliminar
def test_eliminar_con_tomcat_apagado(tomcat, tmp_path):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    open(os.path.join(w, "app.war"), "w").close()
    os.makedirs(os.path.join(w, "app", "META-INF"))
    open(os.path.join(w, "app", "META-INF", "war-tracker"), "w").close()
    os.makedirs(os.path.join(inst["dir"], "work", "Catalina", "localhost", "app"))
    moved, pending = tc.undeploy(inst, "app", running=False)
    assert pending is None and len(moved) == 3
    assert tc.apps(inst) == [] and en_papelera(tmp_path) == ["app", "app.2", "app.war"]


def test_eliminar_con_tomcat_encendido(tomcat, tmp_path):
    inst = tomcat()
    w = os.path.join(inst["dir"], "webapps")
    open(os.path.join(w, "app.war"), "w").close()
    os.makedirs(os.path.join(w, "app", "META-INF"))
    open(os.path.join(w, "app", "META-INF", "war-tracker"), "w").close()
    moved, pending = tc.undeploy(inst, "app", running=True)
    assert moved == [os.path.join(w, "app.war")]
    assert pending == os.path.join(w, "app")                       # la borra Tomcat al desactivarla


def test_eliminar_vieja_quita_primero_el_original(tomcat, tmp_path, monkeypatch):
    inst = tomcat("11.0.30")
    os.makedirs(os.path.join(inst["dir"], "webapps-javaee"))
    open(os.path.join(inst["dir"], "webapps-javaee", "vieja.war"), "w").close()
    open(os.path.join(inst["dir"], "webapps", "vieja.war"), "w").close()
    orden = []
    real = tc.trash
    monkeypatch.setattr(tc, "trash", lambda p: (orden.append(p), real(p)))
    tc.undeploy(inst, "vieja", running=True)
    assert u(orden[0]).endswith("webapps-javaee/vieja.war")           # si no, Tomcat la vuelve a convertir
    assert u(orden[1]).endswith("webapps/vieja.war")


def test_eliminar_carpeta_hecha_a_mano_con_tomcat_encendido(tomcat, tmp_path):
    inst = tomcat()
    os.makedirs(os.path.join(inst["dir"], "webapps", "manual"))
    moved, pending = tc.undeploy(inst, "manual", running=True)
    assert pending is None and moved == [os.path.join(inst["dir"], "webapps", "manual")]


def test_eliminar_con_descriptor(tomcat, tmp_path):
    inst = tomcat()
    cfg = os.path.join(inst["dir"], "conf", "Catalina", "localhost")
    os.makedirs(cfg)
    open(os.path.join(cfg, "externa.xml"), "w").close()
    moved, _ = tc.undeploy(inst, "externa", running=True)
    assert moved == [os.path.join(cfg, "externa.xml")]


# ------------------------------------------------------------ papelera
@pytest.mark.skipif(sys.platform == "win32", reason="papelera de Linux (freedesktop)")
def test_papelera_xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("TOMCAT_CONTROL_TRASH", "xdg")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for _ in range(2):
        (tmp_path / "con espacio.war").write_text("x")
        tc.trash(str(tmp_path / "con espacio.war"))
    files = sorted(os.listdir(tmp_path / "data" / "Trash" / "files"))
    assert files == ["con espacio.war", "con espacio.war.2"]
    info = (tmp_path / "data" / "Trash" / "info" / "con espacio.war.trashinfo").read_text()
    assert "Path=" + str(tmp_path).replace(" ", "%20") + "/con%20espacio.war" in info and "DeletionDate=" in info
    tc.trash(str(tmp_path / "no-existe"))                          # no hace nada


def test_papelera_con_gio(tmp_path, monkeypatch):
    import shutil
    if not shutil.which("gio"):
        pytest.skip("gio no está instalado")
    monkeypatch.delenv("TOMCAT_CONTROL_TRASH", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    f = tmp_path / "x.war"
    f.write_text("x")
    tc.trash(str(f))
    assert not f.exists()


# ------------------------------------------------------------ herramienta de migración
def test_herramienta(tomcat, tmp_path):
    inst = tomcat("11.0.30")
    assert tc.migration_tool(inst) is None
    otro = tomcat("10.1.63", tool=True)
    (tmp_path / "instances.conf").write_text(f"11.0.30\t{inst['dir']}\n10.1.63\t{otro['dir']}\n")
    cands = tc.tool_candidates(skip_dir=inst["dir"])
    assert cands and cands[0][0] == "Tomcat 10.1.63"
    ok, dest = tc.install_migration_tool(inst, cands[0][1])
    assert ok and tc.migration_tool(inst) == dest
    falso = make_war(tmp_path / "otra-cosa.jar", {"a/B.class": b"x"})
    ok, msg = tc.install_migration_tool(inst, falso)
    assert not ok and "no es la herramienta" in msg


def test_herramienta_con_otro_nombre(tomcat, tmp_path):
    inst = tomcat("11.0.30")
    jar = make_war(tmp_path / "descargado.jar", {tc.TOOL_CLASS: b"x"})
    ok, dest = tc.install_migration_tool(inst, jar)
    assert ok and u(dest).endswith("/lib/jakartaee-migration-shaded.jar") and tc.migration_tool(inst) == dest


def test_crear_webapps_javaee(tomcat):
    inst = tomcat()
    ok, d = tc.ensure_legacy_dir(inst)
    assert ok and os.path.isdir(d) and d.endswith("webapps-javaee")
    assert tc.ensure_legacy_dir(inst)[0]                            # si ya existe, no falla


# ------------------------------------------------------------ seguimiento en el registro
WAR = "/home/yo/tomcat/webapps/app.war"
OK_EN = f"""22-Dec-2026 01:47:25.551 INFO [Catalina-utility-2] org.apache.catalina.startup.HostConfig.deployWAR Deploying web application archive [{WAR}]
22-Dec-2026 01:47:25.693 WARNING [Catalina-utility-2] org.apache.tomcat.util.scan.StandardJarScanner.processURLs Failed to scan [x]
	java.nio.file.NoSuchFileException: x
22-Dec-2026 01:47:26.684 INFO [Catalina-utility-2] org.apache.catalina.startup.HostConfig.deployWAR Deployment of web application archive [{WAR}] has finished in [1,133] ms
"""
FALLA_ES = f"""22-Dec-2026 01:48:28.608 INFORMACIÓN [Catalina-utility-1] org.apache.catalina.startup.HostConfig.deployWAR Despliegue del archivo [{WAR}] de la aplicación web
22-Dec-2026 01:48:28.629 GRAVE [Catalina-utility-1] org.apache.tomcat.util.descriptor.web.WebXmlParser.parseWebXml Error de evaluación (parse) en el archivo web.xml
	org.xml.sax.SAXParseException; lineNumber: 2
22-Dec-2026 01:48:28.647 GRAVE [Catalina-utility-1] org.apache.catalina.core.StandardContext.startInternal Falló en arranque del Contexto [/app] debido a errores previos
22-Dec-2026 01:48:28.657 INFORMACIÓN [Catalina-utility-1] org.apache.catalina.startup.HostConfig.deployWAR Deployment of web application archive [{WAR}] has finished in [49] ms
"""


def test_registro_ok():
    assert tc.deploy_progress("", WAR, "/app") == "waiting"
    assert tc.deploy_progress(OK_EN.splitlines()[0], WAR, "/app") == "deploying"
    assert tc.deploy_progress(OK_EN, WAR, "/app") == "ok"           # un WARNING no es una falla


def test_registro_falla_en_espanol():
    assert tc.deploy_progress(FALLA_ES, WAR, "/app") == "failed"


def test_registro_falla_de_otra_app_no_cuenta():
    otra = FALLA_ES.replace(WAR, "/x/webapps/otra.war").replace("[/app]", "[/otra]")
    assert tc.deploy_progress(otra + OK_EN, WAR, "/app") == "ok"


def test_registro_falta_la_herramienta():
    log = ("22-Dec-2026 01:48:54.171 WARNING [main] org.apache.catalina.startup.HostConfig.migrateLegacyApp "
           "Migration failure\n\tjava.lang.NoClassDefFoundError: org/apache/tomcat/jakartaee/Migration\n")
    assert tc.deploy_progress(log, WAR, "/app", legacy=True) == "migration-failed"
    assert tc.deploy_progress(log, WAR, "/app", legacy=False) == "waiting"


def test_registro_desde_la_marca(tmp_path):
    inst = {"id": "x", "dir": str(tmp_path)}
    (tmp_path / "logs").mkdir()
    log = tmp_path / "logs" / "catalina.2026-12-22.log"
    log.write_bytes(b"linea vieja\n")             # en binario, como escribe Tomcat (Windows pondría \r\n)
    mark = tc.log_mark(inst)
    assert mark == (str(log), len("linea vieja\n"))
    with open(log, "ab") as f:
        f.write(b"linea nueva\n")
    assert tc.read_log_since(inst, mark) == "linea nueva\n"
    # Pasa la medianoche: se lee lo que faltaba del de ayer y el de hoy desde el principio
    nuevo = tmp_path / "logs" / "catalina.2026-12-23.log"
    nuevo.write_bytes(b"de hoy\n")
    os.utime(nuevo, (os.path.getmtime(log) + 10,) * 2)
    assert tc.read_log_since(inst, mark) == "linea nueva\nde hoy\n"
    assert tc.log_mark({"id": "y", "dir": str(tmp_path / "nada")}) == (None, 0)
