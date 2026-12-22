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
shellcheck -S warning install.sh uninstall.sh tests/smoke.sh tests/integration-tomcat.sh
tests/smoke.sh                        # registra un Tomcat de mentira y abre la app sin pantalla
```

Con un **Tomcat de verdad** (trabaja sobre una copia en una carpeta temporal; necesita Java y `javac`):

```bash
# Tomcat 9: no hace falta nada más
tests/integration-tomcat.sh ~/apache-tomcat-9.0.122
# Tomcat 10/11: el servlet-api.jar de un Tomcat 9 compila la app vieja (javax) que se prueba convertir
tests/integration-tomcat.sh ~/apache-tomcat-11.0.30 ~/apache-tomcat-9.0.122/lib/servlet-api.jar
```

Despliega, reemplaza y elimina apps con Tomcat encendido y apagado, comprueba por HTTP que respondan y, en Tomcat 10+, que una app `javax` se convierta en `webapps-javaee` (también sin la herramienta de migración y después de instalarla con `tomcat-control javaee`).

GitHub Actions ejecuta todo esto en cada cambio (`.github/workflows/ci.yml`): venv con pip (Ubuntu 24.04), Python del sistema (Arch Linux), y Tomcat 9.0.122 y 11.0.30 oficiales de Apache.

Publicar una versión: ver [RELEASING.md](RELEASING.md).
