# Ejecutar desde el código y pruebas · Building

Tomcat Control es un solo archivo de Python (`tomcat_control.py`) que usa **PySide6** (Qt 6) y los servicios de usuario de **systemd**. Para manejar un Tomcat, primero hay que registrarlo con `install.sh`, que crea su servicio `tomcat-control-<versión>.service`.

```bash
git clone https://github.com/Mbejutactico/tomcat-gui-linux.git
cd tomcat-gui-linux
python3 tomcat_control.py --version
python3 tomcat_control.py list        # instalaciones registradas
python3 tomcat_control.py             # abre la ventana
```

## Pruebas

```bash
pip install pytest pyflakes           # o: sudo pacman -S python-pytest python-pyflakes
python -m pytest tests/               # funciones, sin pantalla ni Tomcat real
python -m pyflakes tomcat_control.py tests/*.py
shellcheck -S warning install.sh uninstall.sh tests/smoke.sh
tests/smoke.sh                        # registra un Tomcat de mentira y abre la app sin pantalla
```

GitHub Actions ejecuta todo esto en cada cambio (`.github/workflows/ci.yml`), en dos entornos: venv con pip (Ubuntu 24.04) y Python del sistema (Arch Linux).

Publicar una versión: ver [RELEASING.md](RELEASING.md).
