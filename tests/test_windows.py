"""Parte de Windows: servicios, Tomcat portable, Java, búsqueda, registro de Windows y permisos.
La mayoría corre en cualquier sistema (el registro, los servicios y los procesos son de mentira);
las marcadas «solo_windows» usan Windows de verdad (las corre GitHub en Windows 10/11)."""
import os
import sys
import types

import pytest

from conftest import jar_bytes, tc

solo_windows = pytest.mark.skipif(sys.platform != "win32", reason="usa Windows de verdad")


# ------------------------------------------------------------ registro de Windows de mentira
class FakeWinreg(types.ModuleType):
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = "HKLM", "HKCU"
    KEY_READ, KEY_SET_VALUE, KEY_WOW64_64KEY, KEY_WOW64_32KEY = 0x20019, 0x2, 0x100, 0x200
    REG_SZ, REG_MULTI_SZ = 1, 7

    def __init__(self):
        super().__init__("winreg")
        self.data = {}                                   # (raíz, vista, ruta en minúsculas) -> (ruta, valores)

    class Key:
        def __init__(self, k):
            self.k = k

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def put(self, root, path, name=None, value=None, view=0x100):
        parts = path.split("\\")
        for n in range(1, len(parts) + 1):
            sub = "\\".join(parts[:n])
            self.data.setdefault((root, view, sub.lower()), (sub, {}))
        if name is not None:
            self.data[(root, view, path.lower())][1][name] = value

    def _get(self, root, path, access):
        view = (access & 0x300) or 0x100
        k = (root, view, path.lower())
        if k not in self.data:
            raise FileNotFoundError(2, "no existe", path)
        return k

    def OpenKey(self, root, path, reserved=0, access=0x20019):
        return self.Key(self._get(root, path, access))

    def CreateKey(self, root, path):
        self.put(root, path)
        return self.Key((root, 0x100, path.lower()))

    def QueryValueEx(self, key, name):
        values = self.data[key.k][1]
        if name not in values:
            raise FileNotFoundError(2, "no existe", name)
        return values[name], 1

    def SetValueEx(self, key, name, reserved, kind, value):
        self.data[key.k][1][name] = value

    def DeleteValue(self, key, name):
        values = self.data[key.k][1]
        if name not in values:
            raise FileNotFoundError(2, "no existe", name)
        del values[name]

    def EnumKey(self, key, i):
        root, view, path = key.k
        kids = sorted({orig.split("\\")[len(path.split("\\"))]
                       for (r, v, p), (orig, _) in self.data.items()
                       if r == root and v == view and p.startswith(path + "\\")})
        if i >= len(kids):
            raise OSError(259, "no hay más")
        return kids[i]

    def EnumValue(self, key, i):
        items = list(self.data[key.k][1].items())
        if i >= len(items):
            raise OSError(259, "no hay más")
        return items[i][0], items[i][1], 1


@pytest.fixture
def reg(monkeypatch):
    fake = FakeWinreg()
    monkeypatch.setitem(sys.modules, "winreg", fake)
    return fake


@pytest.fixture
def win(monkeypatch, tmp_path):
    """Como si fuera Windows, con la configuración dentro de tmp_path."""
    monkeypatch.setattr(tc, "WINDOWS", True)
    monkeypatch.setattr(tc, "CONF", str(tmp_path / "cfg" / "instances.conf"))
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    return tmp_path


def fake_tomcat(base, name="apache-tomcat-9.0.122", version="9.0.122", port=8080, bat=True):
    d = base / name
    for sub in ("bin", "conf", "lib", "webapps", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "conf" / "server.xml").write_text(f'<Server port="8005"><Service><Connector port="{port}" '
                                         f'protocol="HTTP/1.1"/><Engine name="Catalina" defaultHost="localhost">'
                                         f'<Host name="localhost" appBase="webapps"/></Engine></Service></Server>')
    (d / "lib" / "catalina.jar").write_bytes(jar_bytes({"org/apache/catalina/util/ServerInfo.properties":
                                                        f"server.info=Apache Tomcat/{version}\n"
                                                        f"server.number={version}.0\n"}))
    if bat:
        (d / "bin" / "catalina.bat").write_text("@echo off\r\n")
    return d


def fake_jdk(base, name, version):
    d = base / name
    (d / "bin").mkdir(parents=True)
    (d / "bin" / "java.exe").write_bytes(b"MZ")
    if version:
        (d / "release").write_text(f'IMPLEMENTOR="x"\nJAVA_VERSION="{version}"\n')
    return d


# ------------------------------------------------------------ configuración
def test_lista_con_servicio(win):
    os.makedirs(os.path.dirname(tc.CONF))
    with open(tc.CONF, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("9.0.122\tC:\\servidores\\Tomcat 9.0\tTomcat9\n11.0.30\tC:\\Users\\Ana\\Desktop\\apache-tomcat-11.0.30\n"
                "# comentario\tx\nmal\n")
    lst = tc.load_instances()
    assert lst == [{"id": "9.0.122", "dir": "C:\\servidores\\Tomcat 9.0", "service": "Tomcat9"},
                   {"id": "11.0.30", "dir": "C:\\Users\\Ana\\Desktop\\apache-tomcat-11.0.30"}]
    tc.save_instances(lst)
    assert tc.load_instances() == lst


def test_carpeta_de_datos(monkeypatch, tmp_path):
    monkeypatch.setenv("TOMCAT_CONTROL_HOME", str(tmp_path / "x"))
    assert tc.data_dir() == str(tmp_path / "x")


# ------------------------------------------------------------ buscar Tomcat
def test_es_carpeta_de_tomcat(tmp_path):
    d = fake_tomcat(tmp_path, bat=False)                 # el instalador .exe no trae catalina.bat
    assert tc.is_tomcat_dir(str(d))
    os.remove(d / "lib" / "catalina.jar")
    assert not tc.is_tomcat_dir(str(d))


def test_version_de_la_carpeta(tmp_path):
    assert tc.tomcat_version_text(str(fake_tomcat(tmp_path, "t9", "9.0.122"))) == "9.0.122"
    d = tmp_path / "apache-tomcat-10.1.5"
    d.mkdir()
    assert tc.tomcat_version_text(str(d)) == "10.1.5"
    (d / "RELEASE-NOTES").write_text("                     Apache Tomcat Version 10.1.6\n")
    assert tc.tomcat_version_text(str(d)) == "10.1.6"


def test_buscar_carpetas(tmp_path):
    escritorio = tmp_path / "Escritorio"
    a = fake_tomcat(escritorio, "apache-tomcat-11.0.30", "11.0.30")
    b = fake_tomcat(escritorio / "clase" / "proyectos", "apache-tomcat-9.0.1", "9.0.1")   # muy adentro
    c = fake_tomcat(escritorio / "node_modules", "apache-tomcat-9.0.2", "9.0.2")          # se salta
    srv = fake_tomcat(tmp_path / "servidores", "Tomcat 9.0", "9.0.122")
    found = tc.find_tomcat_dirs([(str(escritorio), 2), (str(tmp_path / "servidores"), 2),
                                 (str(tmp_path / "no-existe"), 2), (str(escritorio), 2)])
    assert found == [os.path.normpath(a), os.path.normpath(srv)]
    assert str(b) not in found and str(c) not in found
    assert tc.find_tomcat_dirs([(str(escritorio), 3)]) == [os.path.normpath(a), os.path.normpath(b)]


def test_registrar_lo_encontrado(win):
    srv = fake_tomcat(win, "Tomcat 9.0", "9.0.122")
    port = fake_tomcat(win, "apache-tomcat-11.0.30", "11.0.30")
    otro9 = fake_tomcat(win, "otro", "9.0.122")
    added = tc.register_tomcats([{"dir": str(srv), "service": "Tomcat9"}, {"dir": str(port)}, {"dir": str(otro9)}])
    assert [(i["id"], i.get("service")) for i in added] == [("9.0.122", "Tomcat9"), ("11.0.30", None),
                                                            ("9.0.122-2", None)]
    assert tc.register_tomcats([{"dir": str(port) + os.sep}]) == []          # ya estaba (otra forma de escribirla)
    tc.register_tomcats([{"dir": str(port), "service": "Tomcat11"}])         # luego se instaló como servicio
    assert next(i for i in tc.load_instances() if i["id"] == "11.0.30")["service"] == "Tomcat11"
    assert tc.unregister("9.0.122-2") and not tc.unregister("9.0.122-2")
    assert [i["id"] for i in tc.load_instances()] == ["9.0.122", "11.0.30"]
    assert os.path.isdir(srv)                                                 # quitar no borra nada


def test_registrar_nada_crea_la_lista_vacia(win):
    assert tc.register_tomcats([]) == [] and os.path.exists(tc.CONF) and tc.load_instances() == []


def test_agregar_a_mano(win, monkeypatch):
    d = fake_tomcat(win, "Tomcat 9.0", "9.0.122", bat=False)
    monkeypatch.setattr(tc, "w_tomcat_services", lambda: [("Tomcat9", str(d))])
    ok, msg = tc.add_tomcat_dir(str(d))
    assert ok and "servicio Tomcat9" in msg
    assert tc.load_instances()[0]["service"] == "Tomcat9"
    assert tc.add_tomcat_dir(str(d)) == (True, f"{os.path.normpath(d)} ya estaba en la lista.")
    ok, msg = tc.add_tomcat_dir(str(win))
    assert not ok and "no parece" in msg


SDDL = ("D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)(A;;CCLCSWLOCRRC;;;IU)"
        "S:(AU;FA;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;WD)")
SID = "S-1-5-21-1004336348-1177238915-682003330-1001"


def test_permiso_del_servicio():
    new = tc.grant_sddl(SDDL, SID)
    ace = f"(A;;CCLCRPWPLORC;;;{SID})"
    assert new == SDDL.replace("S:(AU", ace + "S:(AU")
    assert "DC" not in ace and "WD" not in ace and "WO" not in ace     # nunca cambiar ni adueñarse del servicio
    assert tc.grant_sddl(new, SID) == new                               # no lo agrega dos veces
    assert tc.grant_sddl("D:(A;;CC;;;SY)", SID) == "D:(A;;CC;;;SY)" + ace
    assert tc.grant_sddl("O:SYG:SY", SID) is None


def test_dar_permiso_como_administrador(win, monkeypatch):
    d = fake_tomcat(win, "Tomcat 9.0")
    calls = []

    def run(cmd, timeout=10):
        calls.append(cmd)
        if cmd[1] == "sdshow":
            return 0, "\n" + SDDL
        return 0, ""
    monkeypatch.setattr(tc, "run", run)
    assert tc.admin_main(["permitir", "Tomcat9", SID, str(d)]) == 0
    assert calls[1][1:3] == ["sdset", "Tomcat9"] and f";;;{SID})S:" in calls[1][3]
    assert calls[2][1:] == [str(d), "/grant", f"*{SID}:(OI)(CI)M", "/Q"] and calls[2][0].endswith("icacls.exe")
    calls.clear()
    assert tc.admin_main(["permitir", "-", SID, str(d)]) == 0 and len(calls) == 1      # portable: solo la carpeta


@pytest.mark.parametrize("args", [[], ["formatear", "C:"], ["start"], ["start", "a;b"], ["auto", "Tomcat9", "si"],
                                  ["permitir", "Tomcat9", "Everyone", "C:\\"], ["permitir", "Tomcat9", SID, "/no/existe"]])
def test_como_administrador_solo_lo_previsto(win, monkeypatch, args):
    monkeypatch.setattr(tc, "run", lambda *a, **k: pytest.fail("no debía ejecutar nada"))
    monkeypatch.setattr(tc, "w_service_control", lambda *a: pytest.fail("no debía tocar servicios"))
    assert tc.admin_main(args) == 87


def test_como_administrador_inicia_y_cambia_el_inicio(win, monkeypatch):
    hechos = []
    monkeypatch.setattr(tc, "w_service_control", lambda n, a: hechos.append((n, a)) or 0)
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: (hechos.append(cmd[1:]), (0, ""))[1])
    assert tc.admin_main(["start", "Tomcat9"]) == 0 and tc.admin_main(["stop", "Tomcat9"]) == 0
    assert tc.admin_main(["auto", "Tomcat9", "on"]) == 0 and tc.admin_main(["auto", "Tomcat9", "off"]) == 0
    assert hechos == [("Tomcat9", "start"), ("Tomcat9", "stop"), ["config", "Tomcat9", "start=", "auto"],
                      ["config", "Tomcat9", "start=", "demand"]]


def test_servicios_de_tomcat(win, reg, monkeypatch):
    d9 = fake_tomcat(win, "Tomcat 9.0", "9.0.122", bat=False)
    reg.put("HKLM", r"SOFTWARE\Apache Software Foundation\Procrun 2.0\Tomcat9\Parameters\Java", "Options",
            [f"-Dcatalina.home={d9}", f"-Dcatalina.base={d9}", "-Djava.io.tmpdir=x"], view=0x200)

    class S:
        def __init__(self, name, binpath):
            self._n, self._b = name, binpath

        def name(self):
            return self._n

        def binpath(self):
            return self._b
    servicios = [S("Spooler", r"C:\Windows\System32\spoolsv.exe"),
                 S("Tomcat9", r'"C:\servidores\Tomcat 9.0\bin\Tomcat9.exe" //RS//Tomcat9'),
                 S("TomcatRoto", r'"C:\x\bin\tomcat10.exe" //RS//TomcatRoto'),       # la carpeta ya no existe
                 S("OtraCosa", r'"C:\x\bin\tomcat10.exe" --algo')]
    monkeypatch.setattr(tc, "_psutil", lambda: types.SimpleNamespace(win_service_iter=lambda: iter(servicios)))
    assert tc.w_tomcat_services() == [("Tomcat9", os.path.normpath(d9))]
    assert tc.procrun_params("Tomcat9")["base"] == str(d9)


def test_buscar_todo(win, monkeypatch):
    srv = fake_tomcat(win, "Tomcat 9.0", "9.0.122", bat=False)
    port = fake_tomcat(win / "Escritorio", "apache-tomcat-11.0.30", "11.0.30")
    monkeypatch.setattr(tc, "w_tomcat_services", lambda: [("Tomcat9", str(srv))])
    monkeypatch.setattr(tc, "search_roots", lambda: [(str(win), 2)])
    found = tc.detect_tomcats()
    assert found == [{"dir": str(srv), "service": "Tomcat9"}, {"dir": os.path.normpath(port)}]


def test_ruta_del_servicio():
    m = tc._SVC_BIN.match(r'"C:\Program Files\Apache Software Foundation\Tomcat 9.0\bin\Tomcat9.exe" //RS//Tomcat9')
    assert m and m.group(1) == r"C:\Program Files\Apache Software Foundation\Tomcat 9.0"
    assert tc._SVC_BIN.match(r"C:\servidores\tomcat\bin\tomcat11.exe //RS//Tomcat11").group(1) == r"C:\servidores\tomcat"
    assert not tc._SVC_BIN.match(r'"C:\x\bin\java.exe" -jar a.jar')


# ------------------------------------------------------------ Java
@pytest.mark.parametrize("version, nombre, esperado", [("17.0.2", "x", 17), ("1.8.0_301", "x", 8), (None, "jdk-21.0.1", 21),
                                                       (None, "jdk1.8.0_202", 8), (None, "zulu-11", 11), (None, "raro", 0)])
def test_version_de_java(tmp_path, version, nombre, esperado):
    assert tc.java_release_version(str(fake_jdk(tmp_path, nombre, version))) == esperado


def test_java_de_la_pc(win, reg, monkeypatch):
    oracle = fake_jdk(win / "pf" / "Java", "jdk-17", "17.0.12")
    viejo = fake_jdk(win / "pf" / "Java", "jre1.8.0_401", "1.8.0_401")
    temurin = fake_jdk(win / "otros", "temurin-21", "21.0.5")
    roto = win / "pf" / "Java" / "jdk-roto"                         # carpeta sin java.exe
    roto.mkdir()
    reg.put("HKLM", r"SOFTWARE\JavaSoft\JDK\17.0.12", "JavaHome", str(oracle))
    reg.put("HKLM", r"SOFTWARE\Eclipse Adoptium\JDK\21.0.5.11\hotspot\MSI", "Path", str(temurin) + "\\")
    monkeypatch.setenv("ProgramW6432", str(win / "pf"))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert tc.java_homes() == [(21, str(temurin)), (17, str(oracle)), (8, str(viejo))]
    assert tc.java_version() == "21"

    t9 = {"id": "9.0.122", "dir": str(fake_tomcat(win, "t9", "9.0.122"))}
    t11 = {"id": "11.0.30", "dir": str(fake_tomcat(win, "t11", "11.0.30"))}
    assert tc.java_needed(t9) == 8 and tc.java_needed(t11) == 17
    assert tc.java_home_for(t11) == str(temurin)
    monkeypatch.setenv("JAVA_HOME", f'"{oracle}"')                 # JAVA_HOME manda si alcanza
    assert tc.java_home_for(t11) == str(oracle)
    monkeypatch.setenv("JAVA_HOME", str(viejo))                    # Java 8 no sirve para Tomcat 11
    assert tc.java_home_for(t11) == str(temurin) and tc.java_home_for(t9) == str(viejo)
    monkeypatch.setattr(tc, "java_homes", lambda: [(8, str(viejo))])
    assert tc.java_home_for(t11) is None


def test_java_del_servicio(win, reg):
    jdk = fake_jdk(win, "jdk-17", "17.0.12")
    reg.put("HKLM", r"SOFTWARE\Apache Software Foundation\Procrun 2.0\Tomcat9\Parameters\Java", "Jvm",
            str(jdk / "bin" / "server" / "jvm.dll"))
    tc._JVM_CACHE.clear()
    assert tc.service_java("Tomcat9") == "17"
    assert tc.service_java("NoExiste") == ""


# ------------------------------------------------------------ estado
@pytest.fixture
def maquina(monkeypatch):
    """Servicios, procesos y puertos de mentira."""
    m = types.SimpleNamespace(services={}, java={}, ports=set(), control=[], admin=[], popen=[], deny=False)

    def control(name, action):
        if m.deny:
            return 5
        m.control.append((name, action))
        if action == "start":
            m.services[name]["status"] = "running"
        elif action == "stop":
            m.services[name]["status"] = "stopped"
        return 0

    def admin(args, wait=180):
        m.admin.append(list(args))
        return m.admin_code
    m.admin_code = 0
    monkeypatch.setattr(tc, "w_service_info", lambda n: dict(m.services[n]) if n in m.services else None)
    monkeypatch.setattr(tc, "w_java_pid", lambda inst: m.java.get(inst["id"]))
    monkeypatch.setattr(tc, "w_listening", lambda port: port in m.ports)
    monkeypatch.setattr(tc, "w_service_control", control)
    monkeypatch.setattr(tc, "run_as_admin", admin)
    monkeypatch.setattr(tc.time, "sleep", lambda s: None)
    return m


def test_estado_del_servicio(win, maquina):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    assert tc.status(inst) == {"state": "stopped", "pid": None, "port": 8080}
    maquina.services["Tomcat9"].update(status="start_pending", pid=40)
    assert tc.status(inst)["state"] == "starting"
    maquina.services["Tomcat9"]["status"] = "running"
    assert tc.status(inst)["state"] == "starting"                  # todavía no abrió el puerto
    maquina.ports.add(8080)
    assert tc.status(inst) == {"state": "active", "pid": 40, "port": 8080}
    maquina.services["Tomcat9"]["status"] = "stop_pending"
    assert tc.status(inst)["state"] == "stopping"
    maquina.services["Tomcat9"].update(status="stopped", pid=None)
    maquina.java["9"] = 77                                         # lo iniciaron con startup.bat
    assert tc.status(inst) == {"state": "manual", "pid": 77, "port": 8080}
    del maquina.services["Tomcat9"]                                # desinstalaron el servicio
    assert tc.status(inst)["state"] == "manual"


def test_estado_portable(win, maquina):
    inst = {"id": "11", "dir": str(fake_tomcat(win, "t11", "11.0.30", 8081))}
    assert tc.status(inst)["state"] == "stopped" and not tc.is_running(tc.status(inst))
    maquina.java["11"] = 90
    assert tc.status(inst) == {"state": "starting", "pid": 90, "port": 8081}
    maquina.ports.add(8081)
    assert tc.status(inst) == {"state": "active", "pid": 90, "port": 8081}


# ------------------------------------------------------------ iniciar y detener
def test_iniciar_servicio_con_permiso(win, maquina):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    assert tc.start(inst) == (True, "") and maquina.control == [("Tomcat9", "start")] and not maquina.admin
    maquina.ports.add(8080)
    assert tc.start(inst)[1].startswith("Tomcat 9 ya está en marcha")
    assert tc.stop(inst, wait=True) == (True, "Tomcat 9 detenido.")
    assert maquina.control[-1] == ("Tomcat9", "stop")


def test_iniciar_servicio_pide_permiso(win, maquina):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    maquina.deny = True                                            # usuario sin permiso sobre el servicio
    assert tc.start(inst) == (True, "") and maquina.admin == [["start", "Tomcat9"]]
    maquina.admin_code = tc.ERROR_CANCELLED                        # dijo «No» en el aviso de Windows
    ok, msg = tc.start(inst)
    assert not ok and "permiso de administrador" in msg
    maquina.admin_code = 1053
    ok, msg = tc.start(inst)
    assert not ok and "Tomcat9" in msg and "1053" in msg


def test_iniciar_y_esperar(win, maquina, monkeypatch):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}

    def control(name, action):                                     # inicia y a los segundos abre el puerto
        maquina.services[name]["status"] = "running"
        maquina.ports.add(8080)
        return 0
    monkeypatch.setattr(tc, "w_service_control", control)
    ok, msg = tc.start(inst, wait=True)
    assert ok and msg == "Tomcat 9 iniciado en http://localhost:8080"


def test_iniciar_y_se_cierra(win, maquina, monkeypatch):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    monkeypatch.setattr(tc, "w_service_control", lambda n, a: 0)  # «iniciado», pero se cae enseguida
    ok, msg = tc.start(inst, wait=True)
    assert not ok and "se cerró al iniciar" in msg


def test_puerto_ocupado(win, maquina):
    inst = {"id": "11", "dir": str(fake_tomcat(win, "t11", "11.0.30", 8081))}
    maquina.ports.add(8081)
    ok, msg = tc.start(inst)
    assert not ok and "8081" in msg and "en uso" in msg


def test_iniciar_portable(win, maquina, monkeypatch):
    d = fake_tomcat(win, "apache-tomcat-11.0.30", "11.0.30", 8081)
    inst = {"id": "11", "dir": str(d)}
    jdk = fake_jdk(win, "jdk-17", "17.0.12")
    monkeypatch.setattr(tc, "java_homes", lambda: [(17, str(jdk))])
    monkeypatch.setenv("JRE_HOME", "C:\\viejo")
    monkeypatch.setenv("CATALINA_HOME", "C:\\otro-tomcat")
    lanzados = []

    class Popen:
        def __init__(self, cmd, **kw):
            lanzados.append((cmd, kw))
    monkeypatch.setattr(tc.subprocess, "Popen", Popen)
    assert tc.start(inst) == (True, "")
    cmd, kw = lanzados[0]
    bat = os.path.join(str(d), "bin", "catalina.bat")
    cmd_exe = os.path.join("C:\\Windows", "System32", "cmd.exe")
    assert cmd == f'"{cmd_exe}" /d /s /c ""{bat}" run"'
    assert kw["cwd"] == str(d) and kw["env"]["CATALINA_BASE"] == kw["env"]["CATALINA_HOME"] == str(d)
    assert kw["env"]["JAVA_HOME"] == str(jdk) and "JRE_HOME" not in kw["env"]
    assert kw["creationflags"] & 0x200 and kw["stderr"] == tc.subprocess.STDOUT
    log = (d / "logs" / "tomcat-control.log").read_text(encoding="utf-8")
    assert "Tomcat Control: iniciar con" in log and str(jdk) in log


def test_iniciar_portable_sin_java(win, maquina, monkeypatch):
    inst = {"id": "11", "dir": str(fake_tomcat(win, "t11", "11.0.30", 8081))}
    monkeypatch.setattr(tc, "java_homes", lambda: [(8, "C:\\jre8")])
    ok, msg = tc.start(inst)
    assert not ok and "Java 17" in msg


def test_iniciar_portable_sin_catalina_bat(win, maquina):
    inst = {"id": "9", "dir": str(fake_tomcat(win, bat=False))}
    ok, msg = tc.start(inst)
    assert not ok and "catalina.bat" in msg


def test_detener_portable(win, maquina, monkeypatch):
    d = fake_tomcat(win, "t11", "11.0.30", 8081)
    inst = {"id": "11", "dir": str(d)}
    maquina.java["11"] = 90
    monkeypatch.setattr(tc, "java_homes", lambda: [(17, str(fake_jdk(win, "jdk-17", "17")))])
    corridos, esperas = [], []

    def run(cmd, **kw):
        corridos.append(cmd)
    monkeypatch.setattr(tc.subprocess, "run", run)

    class Proc:
        def __init__(self, pid):
            self.pid = pid

        def wait(self, timeout):
            esperas.append(timeout)
            if len(esperas) == 1:
                raise TimeoutExpired()

        def kill(self):
            esperas.append("kill")

    class TimeoutExpired(Exception):
        pass
    monkeypatch.setattr(tc, "_psutil", lambda: types.SimpleNamespace(Process=Proc, TimeoutExpired=TimeoutExpired))
    assert tc.stop(inst, wait=True) == (True, "Tomcat 11 detenido.")
    assert corridos[0].endswith('catalina.bat" stop"') and esperas == [25, "kill", 10]   # no respondió: se cierra


def test_detener_iniciado_a_mano_aunque_haya_servicio(win, maquina, monkeypatch):
    inst = {"id": "9", "dir": str(fake_tomcat(win)), "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    maquina.java["9"] = 77
    parados = []
    monkeypatch.setattr(tc, "_stop_portable", lambda i: (parados.append(i["id"]), (True, "ok"))[1])
    assert tc.stop(inst) == (True, "ok") and parados == ["9"] and not maquina.control
    assert tc.start(inst) == (True, "") and parados == ["9", "9"] and maquina.control == [("Tomcat9", "start")]


# ------------------------------------------------------------ iniciar con Windows
def test_inicio_automatico_del_servicio(win, maquina, monkeypatch):
    inst = {"id": "9", "dir": "x", "service": "Tomcat9"}
    maquina.services["Tomcat9"] = {"status": "stopped", "pid": None, "start_type": "manual"}
    assert not tc.enabled(inst)
    maquina.services["Tomcat9"]["start_type"] = "automatic"
    assert tc.enabled(inst)
    monkeypatch.setattr(tc, "run", lambda cmd, timeout=10: (5, "Acceso denegado"))
    ok, msg = tc.set_enabled(inst, True)
    assert ok and "inicia con Windows" in msg and maquina.admin == [["auto", "Tomcat9", "on"]]
    maquina.admin_code = tc.ERROR_CANCELLED
    assert tc.set_enabled(inst, False) == (False, "No se dio el permiso de administrador: no cambió nada.")


def test_inicio_automatico_portable(win, reg, monkeypatch):
    inst = {"id": "11.0.30", "dir": "x"}
    monkeypatch.setattr(tc, "self_command", lambda: (r"C:\Program Files\Tomcat Control\TomcatControl.exe", []))
    assert not tc.enabled(inst)
    ok, msg = tc.set_enabled(inst, True)
    assert ok and tc.enabled(inst)
    assert reg.data[("HKCU", 0x100, tc.RUN_KEY.lower())][1]["Tomcat Control - 11.0.30"] == \
        '"C:\\Program Files\\Tomcat Control\\TomcatControl.exe" 11.0.30 start'
    assert tc.set_enabled(inst, False)[0] and not tc.enabled(inst)
    assert tc.set_enabled(inst, False)[0]                          # ya no estaba: no falla
    tc.set_enabled(inst, True)
    reg.put("HKCU", tc.RUN_KEY, "OneDrive", "x")
    assert tc.clean_autostart() == 0
    assert reg.data[("HKCU", 0x100, tc.RUN_KEY.lower())][1] == {"OneDrive": "x"}


# ------------------------------------------------------------ registros y despliegue
def test_logs(win):
    d = fake_tomcat(win)
    logs = d / "logs"
    (logs / "catalina.2026-12-21.log").write_text("ayer\n")
    (logs / "catalina.2026-12-22.log").write_text("".join(f"linea {i}\n" for i in range(500)))
    os.utime(logs / "catalina.2026-12-21.log", (1, 1))
    (logs / "tomcat9-stderr.2026-12-22.log").write_bytes("error en espa\xf1ol\n".encode("cp1252"))
    (logs / "tomcat-control.log").write_text("inicio\n")
    out = tc.logs({"id": "9", "dir": str(d)}, lines=300)
    assert "catalina.2026-12-22.log" in out and "ayer" not in out
    assert "linea 499" in out and "linea 199" not in out and "linea 200" in out
    assert "tomcat9-stderr" in out and "inicio" in out
    assert tc.logs({"id": "x", "dir": str(win / "vacio")}) == "(Todavía no hay registros)"


def test_registro_con_rutas_de_windows(win):
    war = r"C:\servidores\Tomcat 9.0\webapps\app.war"
    log = (r"22-Dec-2026 01:47:25.551 INFORMACIÓN [main] org.apache.catalina.startup.HostConfig.deployWAR "
           r"Despliegue del archivo [c:\servidores\Tomcat 9.0\webapps\app.war] de la aplicación web" "\n"
           r"22-Dec-2026 01:47:26.684 INFORMACIÓN [main] org.apache.catalina.startup.HostConfig.deployWAR "
           r"Deployment of web application archive [C:/servidores/Tomcat 9.0/webapps/app.war] has finished" "\n")
    assert tc.deploy_progress(log, war, "/app") == "ok"


def test_aviso_de_permiso(win):
    assert "Permitir" in tc.perm_hint(PermissionError(13, "x"))
    assert tc.perm_hint(OSError(28, "lleno")) == ""


def test_aviso_de_permiso_solo_en_windows():
    if not tc.WINDOWS:
        assert tc.perm_hint(PermissionError(13, "x")) == ""


def test_ruta_corta():
    if not tc.WINDOWS:
        assert tc.short_path(os.path.expanduser("~/a")) == "~/a"
        assert tc.short_path("/opt/x") == "/opt/x"


# ------------------------------------------------------------ terminal
def test_terminal_buscar_agregar_quitar(win, monkeypatch, capsys):
    srv = fake_tomcat(win, "Tomcat 9.0", "9.0.122", bat=False)
    port = fake_tomcat(win, "apache-tomcat-11.0.30", "11.0.30")
    monkeypatch.setattr(tc, "detect_tomcats", lambda: [{"dir": str(srv), "service": "Tomcat9"}])
    monkeypatch.setattr(tc, "w_tomcat_services", lambda: [("Tomcat9", str(srv))])
    assert tc.cli(["buscar"]) == 0
    out = capsys.readouterr().out
    assert "Tomcat 9.0.122" in out and "servicio Tomcat9" in out and "(nuevo)" in out
    assert tc.cli(["agregar", str(port)]) == 0 and "Agregado: Tomcat 11.0.30" in capsys.readouterr().out
    assert tc.cli(["agregar", str(win)]) == 1
    assert tc.cli(["quitar", "11.0.30"]) == 0 and "no se borró nada" in capsys.readouterr().out
    assert tc.cli(["quitar", "11.0.30"]) == 1


def test_terminal_primera_vez_busca_sola(win, monkeypatch, capsys):
    srv = fake_tomcat(win, "Tomcat 9.0", "9.0.122", bat=False)
    monkeypatch.setattr(tc, "detect_tomcats", lambda: [{"dir": str(srv), "service": "Tomcat9"}])
    monkeypatch.setattr(tc, "w_service_info", lambda n: {"status": "stopped", "pid": None, "start_type": "manual"})
    monkeypatch.setattr(tc, "w_java_pid", lambda inst: None)
    assert tc.cli(["list"]) == 0
    out = capsys.readouterr().out
    assert "9.0.122" in out and "DETENIDO" in out and "(servicio Tomcat9)" in out


def test_terminal_buscar_en_linux(monkeypatch, capsys):
    monkeypatch.setattr(tc, "WINDOWS", False)
    assert tc.cli(["buscar"]) == 1 and "install.sh" in capsys.readouterr().out


# ------------------------------------------------------------ Windows de verdad
@solo_windows
def test_w_papelera_de_reciclaje(tmp_path, monkeypatch):
    monkeypatch.delenv("TOMCAT_CONTROL_TRASH", raising=False)
    f = tmp_path / "con espacio ñ.war"
    f.write_text("x")
    tc.w_recycle(str(f))
    assert not f.exists()
    d = tmp_path / "carpeta"
    (d / "WEB-INF").mkdir(parents=True)
    (d / "WEB-INF" / "web.xml").write_text("x")
    tc.trash(str(d))
    assert not d.exists()


@solo_windows
def test_w_carpetas_y_usuario():
    assert os.path.isabs(tc.known_folder("Desktop"))
    assert os.path.isdir(tc.downloads_dir())
    assert tc._SID_RE.match(tc.current_sid() or "")
    assert "5" in tc.win_error(5)


@solo_windows
def test_w_servicios():
    assert tc.w_service_info("no-existe-tomcat-control") is None
    assert tc.w_service_control("no-existe-tomcat-control", "check") == 1060      # ERROR_SERVICE_DOES_NOT_EXIST
    info = tc.w_service_info("EventLog")                                           # existe en todo Windows
    assert info and info["status"] == "running" and info["pid"]
    assert tc.w_proc_info(os.getpid())["rss_mb"] > 1
    assert isinstance(tc.w_tomcat_services(), list)


@solo_windows
def test_w_java_y_puertos():
    import socket
    homes = tc.java_homes()
    assert all(os.path.isfile(os.path.join(h, "bin", "java.exe")) for _, h in homes)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert tc.w_listening(s.getsockname()[1])
    finally:
        s.close()
    assert tc.w_java_pid({"dir": "C:\\no\\existe"}) is None


def test_carpeta_sin_permiso_de_lectura(win, monkeypatch):
    d = fake_tomcat(win)
    real = os.listdir

    def listdir(p="."):
        if os.path.normpath(str(p)) == os.path.normpath(str(d / "logs")):
            raise PermissionError(13, "Acceso denegado", str(p))
        return real(p)
    monkeypatch.setattr(tc.os, "listdir", listdir)
    assert not tc.dir_readable(str(d / "logs")) and tc.dir_readable(str(d / "no-existe"))
    assert "Permitir sin pedir permiso" in tc.logs({"id": "9", "dir": str(d)})
    monkeypatch.setattr(tc, "w_can_control", lambda name: True)
    assert not tc.needs_permit({"id": "9", "dir": str(d), "service": "Tomcat9"})
    monkeypatch.setattr(tc, "w_can_control", lambda name: False)
    assert tc.needs_permit({"id": "9", "dir": str(d), "service": "Tomcat9"})


def test_programa_para_volver_a_ejecutarse(monkeypatch, tmp_path):
    (tmp_path / "TomcatControl.exe").write_bytes(b"MZ")
    (tmp_path / "tomcat-control.exe").write_bytes(b"MZ")
    monkeypatch.setattr(tc, "FROZEN", True)
    monkeypatch.setattr(tc.sys, "executable", str(tmp_path / "tomcat-control.exe"))
    assert tc.self_command() == (str(tmp_path / "TomcatControl.exe"), [])      # sin ventana de consola
    monkeypatch.setattr(tc, "FROZEN", False)
    exe, args = tc.self_command()
    assert args == [os.path.abspath(tc.__file__)]


def test_permiso_con_la_cuenta_abreviada(monkeypatch):
    # Windows escribe el Administrador integrado (…-500) como «LA»: no hay que agregarlo otra vez
    sid = "S-1-5-21-1-2-3-500"
    monkeypatch.setattr(tc, "service_ace", lambda s: "(A;;CCLCRPWPLORC;;;LA)")
    ya = SDDL.replace("S:(AU", "(A;;CCLCRPWPLORC;;;LA)S:(AU")
    assert tc.grant_sddl(ya, sid) == ya
    assert tc.grant_sddl(SDDL, sid) == ya


@solo_windows
def test_w_permiso_como_lo_escribe_windows():
    assert tc.service_ace(SID) == f"(A;;CCLCRPWPLORC;;;{SID})"
    dominio = tc.current_sid().rsplit("-", 1)[0]                 # el de esta PC
    assert tc.service_ace(dominio + "-500") == "(A;;CCLCRPWPLORC;;;LA)"
