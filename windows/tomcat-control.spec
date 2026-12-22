# -*- mode: python -*-
# Arma Tomcat Control para Windows en una sola carpeta (dist\TomcatControl):
#   TomcatControl.exe   la ventana (sin consola)
#   tomcat-control.exe  la terminal (tomcat-control 9.0.122 start, deploy, logs…)
# No lo uses directo: windows\build.py lo llama con la versión y arma el instalador y el .zip portable.
import os

HERE = os.path.abspath(SPECPATH)                       # noqa: F821 (lo define PyInstaller)
ROOT = os.path.dirname(HERE)
ICON = os.path.join(HERE, "tomcat-control.ico")
VERSION = os.path.join(ROOT, "build", "version-info.txt")

a = Analysis(                                          # noqa: F821
    [os.path.join(ROOT, "tomcat_control.py")],
    pathex=[ROOT],
    datas=[(ICON, ".")],
    hiddenimports=["psutil"],
    excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtWebEngineCore", "PySide6.QtMultimedia"],
)
pyz = PYZ(a.pure)                                      # noqa: F821
comun = dict(debug=False, strip=False, upx=False, icon=ICON, version=VERSION if os.path.exists(VERSION) else None)
ventana = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TomcatControl", console=False, **comun)  # noqa: F821
terminal = EXE(pyz, a.scripts, [], exclude_binaries=True, name="tomcat-control", console=True, **comun)  # noqa: F821
coll = COLLECT(ventana, terminal, a.binaries, a.datas, strip=False, upx=False, name="TomcatControl")  # noqa: F821
