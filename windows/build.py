"""Arma Tomcat Control para Windows: la carpeta con los .exe (PyInstaller), el instalador (Inno Setup) y el
.zip portable. Uso, desde la raíz del repo, en Windows:
    python -m pip install PySide6-Essentials psutil pyinstaller
    python windows\\build.py              (Inno Setup 6 instalado: ISCC.exe)
Deja en dist\\:  TomcatControl-X.Y.Z-Setup.exe  y  TomcatControl-X.Y.Z-portable.zip"""
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "windows")
DIST = os.path.join(ROOT, "dist")
BUILD = os.path.join(ROOT, "build")

PORTABLE_TXT = """Tomcat Control {v} — versión portable
==========================================

Este archivo hace que Tomcat Control sea portable: guarda su configuración en la carpeta «datos»,
aquí al lado, y no en la PC. Puedes llevar la carpeta en un pendrive.

Abrir:      TomcatControl.exe
Terminal:   tomcat-control.exe  (por ejemplo: tomcat-control list)

La primera vez busca solo los Tomcat de la PC (servicios y carpetas como C:\\servidores o el Escritorio).
Si falta alguno: botón ⋯ → «Agregar carpeta de Tomcat…».

Windows puede avisar «Windows protegió su PC» porque el programa no está firmado:
«Más información» → «Ejecutar de todas formas».

https://github.com/Mbejutactico/tomcat-gui-linux
"""


def version():
    src = open(os.path.join(ROOT, "tomcat_control.py"), encoding="utf-8").read()
    return re.search(r'^APP_VERSION = "([^"]+)"', src, re.M).group(1)


def version_info(v):
    nums = tuple(int(x) for x in re.findall(r"\d+", v)[:3]) + (0,)
    os.makedirs(BUILD, exist_ok=True)
    with open(os.path.join(BUILD, "version-info.txt"), "w", encoding="utf-8") as f:
        f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040a04b0', [
      StringStruct('CompanyName', 'Mbejutactico'),
      StringStruct('FileDescription', 'Tomcat Control'),
      StringStruct('FileVersion', '{v}'),
      StringStruct('InternalName', 'TomcatControl'),
      StringStruct('LegalCopyright', 'MIT License - Mbejutactico'),
      StringStruct('OriginalFilename', 'TomcatControl.exe'),
      StringStruct('ProductName', 'Tomcat Control'),
      StringStruct('ProductVersion', '{v}')])]),
    VarFileInfo([VarStruct('Translation', [0x040a, 1200])])]
)
""")


def iscc():
    for d in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        if d and os.path.isfile(os.path.join(d, "Inno Setup 6", "ISCC.exe")):
            return os.path.join(d, "Inno Setup 6", "ISCC.exe")
    return shutil.which("ISCC") or shutil.which("iscc")


def main():
    if sys.platform != "win32":
        sys.exit("Esto arma la versión de Windows: ejecútalo en Windows.")
    v = version()
    print(f"Tomcat Control {v}")
    shutil.rmtree(os.path.join(DIST, "TomcatControl"), ignore_errors=True)
    version_info(v)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST,
                    "--workpath", os.path.join(BUILD, "pyinstaller"), os.path.join(HERE, "tomcat-control.spec")],
                   check=True, cwd=ROOT)
    app = os.path.join(DIST, "TomcatControl")
    for exe in ("TomcatControl.exe", "tomcat-control.exe"):
        if not os.path.isfile(os.path.join(app, exe)):
            sys.exit(f"Falta {exe}")
    out = subprocess.run([os.path.join(app, "tomcat-control.exe"), "--version"], capture_output=True, text=True)
    if out.stdout.strip() != f"Tomcat Control {v}":
        sys.exit(f"tomcat-control.exe --version dijo: {out.stdout!r} {out.stderr!r}")
    print("OK  " + out.stdout.strip())

    # Portable: la misma carpeta + portable.txt (config en «datos», junto al .exe)
    name = f"TomcatControl-{v}-portable"
    zpath = os.path.join(DIST, name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for base, _, files in os.walk(app):
            for f in files:
                full = os.path.join(base, f)
                z.write(full, os.path.join(name, os.path.relpath(full, app)))
        z.writestr(os.path.join(name, "portable.txt"), PORTABLE_TXT.format(v=v).replace("\n", "\r\n"))
        z.write(os.path.join(ROOT, "LICENSE"), os.path.join(name, "LICENSE.txt"))
    print(f"OK  {zpath}")

    compiler = iscc()
    if not compiler:
        sys.exit("No encuentro Inno Setup 6 (ISCC.exe). Instálalo: winget install JRSoftware.InnoSetup")
    subprocess.run([compiler, "/Q", f"/DMyVersion={v}", os.path.join(HERE, "installer.iss")], check=True)
    setup = os.path.join(DIST, f"TomcatControl-{v}-Setup.exe")
    if not os.path.isfile(setup):
        sys.exit("Inno Setup no dejó el instalador")
    print(f"OK  {setup}")


if __name__ == "__main__":
    main()
