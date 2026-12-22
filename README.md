# Tomcat Control

[![CI](https://github.com/Mbejutactico/tomcat-gui-linux/actions/workflows/ci.yml/badge.svg)](https://github.com/Mbejutactico/tomcat-gui-linux/actions/workflows/ci.yml) [![Release](https://img.shields.io/github/v/release/Mbejutactico/tomcat-gui-linux)](https://github.com/Mbejutactico/tomcat-gui-linux/releases/latest)

**[Español](#español) · [English](#english)**

> Proyecto **no oficial**. No está afiliado, respaldado ni patrocinado por la Apache Software Foundation.
> *Apache Tomcat*, *Tomcat* y el logo del gato son marcas registradas de la Apache Software Foundation.
>
> **Unofficial** project, not affiliated with, endorsed or sponsored by the Apache Software Foundation.
> *Apache Tomcat*, *Tomcat* and the cat logo are trademarks of the Apache Software Foundation.

<p align="center">
  <img src="screenshots/ventana.png" alt="Ventana principal de Tomcat Control" width="420">
  &nbsp;&nbsp;
  <img src="screenshots/bandeja.png" alt="Ventanita de la bandeja del sistema" width="360">
</p>
<p align="center">
  <sub>Ventana principal · Main window &nbsp;—&nbsp; Ventanita junto al reloj (bandeja del sistema) · Tray panel next to the clock</sub>
</p>

---

## Español

Pequeña app para **Linux y Windows 10/11** que te deja **ver si Apache Tomcat está activo, iniciarlo y detenerlo** desde el menú de aplicaciones, sin abrir la terminal. En Windows maneja tanto el Tomcat **instalado como servicio** (con el instalador `.exe`) como el **portable** (el `.zip` descomprimido): ver [Windows 10 y 11](#windows-10-y-11).

### Funciones

- Ventana compacta con el estado de un vistazo: activo, detenido, iniciando, o activo pero iniciado fuera de la app (con `startup.sh`)
- **Datos en vivo**: memoria y CPU que usa Tomcat, tiempo encendido, aplicaciones desplegadas y versión de Java
- Iniciar, detener y reiniciar con un botón, con aviso cuando Tomcat ya responde
- **Sigue junto al reloj** (bandeja del sistema) si cierras la ventana con Tomcat activo; con un clic se abre un panel con un interruptor por cada Tomcat
- Avisa si Tomcat se detiene solo (por ejemplo, si falla al iniciar)
- Abrir tu Tomcat en el navegador o abrir su carpeta
- Registro (logs) que se actualiza solo
- Tema claro u oscuro según tu escritorio
- Activar o desactivar el inicio automático al iniciar sesión
- **Varias versiones a la vez** (por ejemplo Tomcat 9 y Tomcat 11), cada una con su estado y puerto
- Avisa si el puerto ya está ocupado por otro Tomcat
- **Aplicaciones (WAR):** ver las que tiene cada Tomcat, **agregar** un `.war` arrastrándolo a la ventana o con «Agregar WAR…», **reemplazar** una versión y **eliminar** (siempre a la papelera, nunca se borra nada)
- **Apps de Tomcat 9 en Tomcat 10/11:** detecta solo si un WAR usa `javax.servlet` y lo pone en `webapps-javaee` para que Tomcat lo convierta (ver abajo)
- También se usa desde la terminal
- Funciona con tu usuario: **no necesita root** (usa servicios de usuario de systemd)

### Requisitos

- Linux con **systemd** (Arch/CachyOS/Manjaro, Ubuntu/Debian/Mint, Fedora, openSUSE…)
- **Apache Tomcat** descargado de [tomcat.apache.org](https://tomcat.apache.org) (versiones 9, 10 u 11) en una carpeta donde tu usuario pueda escribir
- **Java** instalado (Tomcat 9: Java 8+ · Tomcat 10: Java 11+ · Tomcat 11: Java 17+)
- Python 3 y **PySide6** (Qt 6): el instalador lo instala solo con `pacman`, `apt`, `dnf` o `zypper`

### Instalación

```bash
git clone https://github.com/Mbejutactico/tomcat-gui-linux.git
cd tomcat-gui-linux
bash install.sh
```

El instalador busca Tomcat en tu carpeta personal, `/opt` y `/usr/local`. Si lo tienes en otro lugar, pásale la ruta:

```bash
bash install.sh ~/servidores/apache-tomcat-11.0.29
```

Para agregar otra versión más adelante, ejecuta `install.sh` otra vez con la nueva ruta; las anteriores se mantienen.

> Si tu terminal usa **fish**, ejecuta los scripts igual con `bash install.sh`.

También puedes descargar el paquete `tomcat-control-….tar.gz` de [Releases](https://github.com/Mbejutactico/tomcat-gui-linux/releases/latest), descomprimirlo y ejecutar `bash install.sh` dentro.

#### Arch, CachyOS y Manjaro (AUR)

```bash
paru -S tomcat-control          # o yay -S tomcat-control, cuando esté publicado en AUR
```

Cada release trae también su `PKGBUILD`: en una carpeta con ese archivo, `makepkg -si`. Al abrir Tomcat Control por primera vez busca tus Tomcat solo; si no encuentra el tuyo, usa **⋯ → «Agregar carpeta de Tomcat…»**. Si ya lo tienes instalado con `install.sh`, no hace falta el paquete. Para desinstalar el paquete, quita antes cada Tomcat con **⋯ → «Quitar…»** (o `tomcat-control quitar ID`): así se detienen y se borran sus servicios de usuario, que `pacman` no puede tocar.

#### Buscar, agregar y quitar Tomcat desde la app

El botón **⋯** (arriba a la derecha) busca Tomcat de nuevo, agrega una carpeta a mano o quita uno de la lista, sin volver a ejecutar `install.sh`. Al agregarlo, la app crea su servicio de usuario; al quitarlo, lo detiene y borra el servicio (la carpeta de Tomcat no se toca). Lo mismo por terminal:

```bash
tomcat-control buscar              # busca en tu carpeta personal, Descargas, /opt y /usr/local
tomcat-control agregar CARPETA     # agrega uno a mano
tomcat-control quitar ID           # lo saca de la lista (lo detiene si está iniciado; no borra nada)
```

> El Tomcat que instala tu distribución con sus paquetes (por ejemplo `tomcat10` en Arch) funciona como **servicio del sistema** con su propio usuario: Tomcat Control no lo maneja. Úsalo con `sudo systemctl start tomcat10`, o descarga Tomcat de [tomcat.apache.org](https://tomcat.apache.org) en una carpeta tuya.

#### Verificar una descarga

Cada release lo arma **GitHub Actions** a partir del código de `master` —nunca se sube un archivo armado en una PC personal— y publica el **SHA-256** y una **atestación firmada** que indica de qué commit salió:

```bash
sha256sum -c SHA256SUMS
gh attestation verify tomcat-control-*.tar.gz --repo Mbejutactico/tomcat-gui-linux
```

### Windows 10 y 11

Descarga de [Releases](https://github.com/Mbejutactico/tomcat-gui-linux/releases/latest) una de estas dos:

- **`TomcatControl-X.Y.Z-Setup.exe`** — instalador. No pide ser administrador: se instala para tu usuario, con acceso en el menú Inicio (y en el Escritorio si quieres). Se desinstala desde Configuración → Aplicaciones.
- **`TomcatControl-X.Y.Z-portable.zip`** — sin instalar: descomprímelo y abre `TomcatControl.exe`. Guarda su configuración en la carpeta `datos`, al lado; sirve en un pendrive.

> El programa no está firmado, así que Windows puede decir **«Windows protegió su PC»**: toca **«Más información» → «Ejecutar de todas formas»**.

La primera vez **busca solo los Tomcat** de la PC:

- los **instalados como servicio** con el instalador `.exe` de Apache (aparecen en `services.msc`, por ejemplo `Tomcat9`), estén donde estén (`C:\servidores`, `Program Files`…);
- los **portables** (el `.zip` descomprimido) en `C:\servidores`, el Escritorio, Descargas, Documentos, `C:\` y `Program Files`.

Si falta alguno: botón **⋯** → «Agregar carpeta de Tomcat…» (la carpeta que tiene `bin`, `conf` y `lib`). Desde ese mismo botón se busca de nuevo o se quita uno de la lista (no se borra nada).

Cómo se maneja cada uno:

| | Tomcat instalado como servicio | Tomcat portable (.zip) |
|---|---|---|
| Iniciar / detener | Inicia y detiene el **servicio de Windows** | Usa `catalina.bat` sin abrir ventanas negras; la salida queda en `logs\tomcat-control.log` |
| Java | El que eligió el instalador de Tomcat | `JAVA_HOME` si alcanza; si no, busca el JDK más nuevo que sirva (registro de Windows, `Program Files\Java`, Adoptium, Microsoft, Zulu, Corretto…) |
| «Iniciar al encender la PC» | Pone el servicio en **Automático** / **Manual** | Lo inicia al entrar a Windows |
| Permisos | Windows pide permiso de administrador (UAC) para iniciarlo o detenerlo. Para no tener que darlo cada vez: **⋯ → «Permitir sin pedir permiso de administrador»** (lo pide una sola vez; tu usuario puede iniciar, detener y desplegar apps, pero **no** cambiar ni borrar el servicio) | No hace falta |

Todo lo demás es igual que en Linux: aplicaciones WAR (arrastrar, reemplazar, eliminar a la **papelera de reciclaje**), apps de Tomcat 9 en Tomcat 10/11, registros, bandeja junto al reloj y la terminal (`tomcat-control.exe`, en la carpeta del programa).

Comandos de Windows (`buscar`, `agregar` y `quitar` también existen en Linux):

```bat
tomcat-control buscar              :: busca Tomcat en la PC y los agrega a la lista
tomcat-control agregar CARPETA     :: agrega uno a mano
tomcat-control quitar ID           :: lo saca de la lista (no borra nada)
tomcat-control 9.0.122 permitir    :: solo Windows: el servicio, sin pedir permiso de administrador cada vez
```

Para probarlo en otra PC, paso a paso: [docs/PROBAR-EN-WINDOWS.md](docs/PROBAR-EN-WINDOWS.md).

Si algo falla sin explicación, la app deja el detalle en `%APPDATA%\Tomcat Control\error.log` (o `datos\error.log` en la portable): adjúntalo al [reportar un problema](https://github.com/Mbejutactico/tomcat-gui-linux/issues).

### Uso

Busca **Tomcat Control** en el menú de aplicaciones. Si registraste varias versiones, primero eliges cuál manejar.

Desde la terminal:

```bash
tomcat-control list                 # todas las instalaciones y su estado
tomcat-control status
tomcat-control start
tomcat-control stop
tomcat-control restart
tomcat-control logs
tomcat-control enable | disable     # inicio automático al iniciar sesión
tomcat-control --version
```

Con varias instalaciones, indica cuál usando su versión como ID: `tomcat-control 11.0.29 start`.

Aplicaciones desde la terminal:

```bash
tomcat-control apps                                 # las apps y su dirección
tomcat-control deploy ~/proyecto/target/tienda.war  # la despliega y espera a que Tomcat la tome
tomcat-control deploy tienda.war --nombre ROOT      # en la raíz: http://localhost:8080/
tomcat-control deploy tienda.war --reemplazar       # pisa la anterior (que va a la papelera)
tomcat-control undeploy tienda                      # a la papelera
tomcat-control javaee                               # prepara webapps-javaee (Tomcat 10+)
```

### Aplicaciones (WAR)

En la sección **Aplicaciones** de la ventana:

- **Agregar:** arrastra uno o varios `.war` a la ventana, o usa «Agregar WAR…». Antes de copiarlo, Tomcat Control mira qué API usa la app y te muestra en qué dirección va a quedar (puedes cambiar el nombre; `ROOT` es la raíz).
- **Reemplazar:** si ya hay una app con ese nombre, te avisa; la versión anterior va a la papelera y Tomcat toma la nueva (también si estaba apagado).
- **Aviso al terminar:** con Tomcat encendido, la ventana te dice cuándo la app quedó lista o si Tomcat no pudo iniciarla (con un enlace al registro).
- **Eliminar:** manda a la papelera el WAR, su carpeta y, si vino de `webapps-javaee`, también el original (si no, Tomcat la volvería a convertir). Las apps que vienen con Tomcat (`ROOT`, `manager`, `docs`…) piden una confirmación aparte.

### Apps de Tomcat 9 en Tomcat 10 u 11

Tomcat 10 cambió `javax.servlet` por `jakarta.servlet`, así que un WAR hecho para Tomcat 9 o anterior no funciona tal cual en Tomcat 10 u 11. Pero Tomcat 10+ lo **convierte solo** si lo pones en la carpeta `webapps-javaee`:

- Si agregas un WAR viejo a Tomcat 10/11, Tomcat Control lo detecta y te ofrece ponerlo ahí (recomendado).
- Si agregas un WAR nuevo (`jakarta`) a Tomcat 9, te avisa que no va a funcionar.
- La fila de abajo de **Aplicaciones** crea la carpeta `webapps-javaee` si falta.
- Para convertir, Tomcat necesita la **herramienta de migración** de Apache (`jakartaee-migration-…-shaded.jar`) en su carpeta `lib`. Si falta, «Solucionar…» la copia de otro Tomcat tuyo que la tenga, o te deja elegir el `.jar` descargado de [la página de Apache](https://tomcat.apache.org/download-migration.cgi). Tomcat la carga al reiniciarse.

**Probado con una app real:** un proyecto hecho para Tomcat 9 (`pro-1.0-SNAPSHOT.war`, 34,7 MB, con JSP que usan `javax.servlet` y conexión a base de datos) desplegado en Tomcat 11.0.30. Tomcat Control lo detectó, Tomcat lo convirtió y la app funcionó completa, login con base de datos incluido.

<p align="center">
  <img src="screenshots/prueba-war-tomcat9-en-11.png" alt="Diálogo al soltar un WAR de Tomcat 9 en Tomcat 11: detecta javax.servlet y recomienda convertirlo" width="380">
</p>
<p align="center">
  <img src="screenshots/prueba-aviso-lista.png" alt="Aviso del sistema: pro-1.0-SNAPSHOT lista" width="300">
  &nbsp;
  <img src="screenshots/prueba-app-abierta.png" alt="La app convertida abierta en el navegador" width="420">
</p>
<p align="center"><sub>Detección al soltar el WAR · Aviso cuando Tomcat terminó · La app convertida funcionando en Tomcat 11</sub></p>

### Varias versiones al mismo tiempo

Todas las versiones de Tomcat usan por defecto el puerto **8080** (y el **8005** para apagarse), así que dos no pueden estar activas a la vez. Para usarlas juntas, cambia los puertos de una:

```bash
sed -i 's/port="8080"/port="8081"/; s/port="8005"/port="8006"/' ~/apache-tomcat-11.0.29/conf/server.xml
```

### Desinstalación

```bash
bash uninstall.sh                         # quita Tomcat Control por completo
bash uninstall.sh ~/apache-tomcat-9.0.122 # deja de gestionar solo esa instalación
```

**Nunca se borra Tomcat ni tus aplicaciones**, solo los archivos de Tomcat Control.

### Problemas frecuentes

| Problema | Solución |
|---|---|
| "Tomcat no respondió en el puerto…" | Revisa **Ver logs**. Lo más común es que falte Java o que no sea la versión correcta. |
| "No tienes permiso de escritura…" | Tomcat está en una carpeta del sistema: `sudo chown -R $USER: /ruta/a/tomcat` |
| `tomcat-control: command not found` | Agrega `~/.local/bin` a tu PATH (bash/zsh: `export PATH="$HOME/.local/bin:$PATH"` · fish: `fish_add_path ~/.local/bin`) |
| No aparece en el menú | Cierra sesión y vuelve a entrar |
| No encuentra mi Tomcat | **⋯ → «Agregar carpeta de Tomcat…»** y elige la carpeta que tiene `bin`, `conf` y `lib` |

### Archivos que instala

| Archivo | Para qué |
|---|---|
| `~/.local/bin/tomcat-control` | Lanzador de la app (ventana y comandos de terminal) |
| `~/.local/share/tomcat-control/tomcat_control.py` | La app |
| `~/.config/systemd/user/tomcat-control-<versión>.service` | Un servicio por cada Tomcat |
| `~/.config/tomcat-control/instances.conf` | Lista de instalaciones registradas |
| `~/.local/share/applications/tomcat-control.desktop` | Acceso en el menú |
| `~/.local/share/icons/hicolor/scalable/apps/tomcat-control.svg` | Ícono |

El ícono (un servidor con orejas de gato) es un diseño propio de este proyecto: no es el logo de Apache Tomcat.

---

## English

A small Linux app to **check whether Apache Tomcat is running, start it and stop it** from your application menu, without opening a terminal.

### Features

- Compact window with status at a glance: running, stopped, starting, or running but started outside the app (with `startup.sh`)
- **Live data**: Tomcat's memory and CPU use, uptime, deployed apps and Java version
- One-click start, stop and restart, with a notice once Tomcat is actually responding
- **Stays in the system tray** if you close the window while Tomcat is running; one click opens a panel with a switch per Tomcat
- Notifies you if Tomcat stops on its own (e.g. a failed start)
- Open Tomcat in your browser or open its folder
- Auto-refreshing log viewer
- Light or dark theme following your desktop
- Toggle autostart on login
- **Several versions side by side** (e.g. Tomcat 9 and Tomcat 11), each with its own status and port
- Warns if the port is already taken by another Tomcat
- **Web apps (WAR):** list them, **add** a `.war` by dragging it onto the window or with "Agregar WAR…", **replace** and **remove** (always to the trash, nothing is deleted)
- **Tomcat 9 apps on Tomcat 10/11:** detects WARs that use `javax.servlet` and puts them in `webapps-javaee` so Tomcat converts them; installs Apache's migration tool if it's missing. Tested with a real 35 MB Tomcat 9 project (JSP + database) running on Tomcat 11.0.30 (screenshots above)
- Command-line mode too
- Runs as your user: **no root needed** (uses systemd user services)

> The interface is in Spanish.

### Requirements

- Linux with **systemd** (Arch/CachyOS/Manjaro, Ubuntu/Debian/Mint, Fedora, openSUSE…)
- **Apache Tomcat** downloaded from [tomcat.apache.org](https://tomcat.apache.org) (9, 10 or 11) in a folder your user can write to
- **Java** (Tomcat 9: Java 8+ · Tomcat 10: Java 11+ · Tomcat 11: Java 17+)
- Python 3 and **PySide6** (Qt 6): installed automatically via `pacman`, `apt`, `dnf` or `zypper`

### Install

```bash
git clone https://github.com/Mbejutactico/tomcat-gui-linux.git
cd tomcat-gui-linux
bash install.sh                      # auto-detects Tomcat in ~, /opt and /usr/local
bash install.sh /path/to/tomcat      # or point it to a specific install
```

Run `install.sh` again with another path to register more versions.

**Arch / CachyOS / Manjaro (AUR):** `paru -S tomcat-control` once it's published on the AUR (each release also ships its `PKGBUILD`: `makepkg -si`). On first launch it searches for your Tomcats; the **⋯** button searches again, adds a folder or removes one (the app creates or removes its systemd user service). Same from the terminal: `tomcat-control buscar | agregar FOLDER | quitar ID`. Tomcat installed from your distro's packages (e.g. Arch's `tomcat10`) is a system service and isn't managed by Tomcat Control.

You can also download `tomcat-control-….tar.gz` from [Releases](https://github.com/Mbejutactico/tomcat-gui-linux/releases/latest). Every release is built by GitHub Actions from `master` and ships SHA-256 hashes plus a signed attestation (`gh attestation verify tomcat-control-*.tar.gz --repo Mbejutactico/tomcat-gui-linux`).

### Windows 10 and 11

Download `TomcatControl-X.Y.Z-Setup.exe` (per-user installer, no admin rights needed) or `TomcatControl-X.Y.Z-portable.zip` (unzip and run `TomcatControl.exe`; settings stay in the `datos` folder next to it) from [Releases](https://github.com/Mbejutactico/tomcat-gui-linux/releases/latest). It isn't code-signed, so SmartScreen may warn: "More info" → "Run anyway".

On first launch it finds Tomcat **services** installed with Apache's `.exe` installer (wherever they are) and **portable** Tomcats (unzipped) in `C:\servidores`, Desktop, Downloads, Documents, `C:\` and `Program Files`; the **⋯** button adds a folder by hand, searches again or removes one from the list. Services are started and stopped through the Windows Service Control Manager (a UAC prompt each time, or once with **⋯ → «Permitir sin pedir permiso de administrador»**, which lets your user start/stop the service and write to its folder, but never reconfigure or delete it). Portable ones run `catalina.bat` hidden, with `JAVA_HOME` or the newest suitable JDK found on the PC. Removed apps go to the **Recycle Bin**. Extra CLI commands: `buscar`, `agregar FOLDER`, `quitar ID`, `ID permitir`.

### Usage

Open **Tomcat Control** from your app menu, or use the terminal:

```bash
tomcat-control list
tomcat-control [ID] start|stop|restart|status|logs|enable|disable
tomcat-control [ID] apps
tomcat-control [ID] deploy FILE.war [--nombre NAME] [--reemplazar] [--sin-convertir] [--forzar]
tomcat-control [ID] undeploy NAME
tomcat-control [ID] javaee [jakartaee-migration-X-shaded.jar]
```

The ID is the Tomcat version (e.g. `11.0.29`) and is only needed when several installs are registered.

### Uninstall

```bash
bash uninstall.sh                    # remove Tomcat Control completely
bash uninstall.sh /path/to/tomcat    # stop managing a single install
```

Your Tomcat installations and apps are never deleted.

---

## Más información / More

- [Ejecutar desde el código y pruebas](docs/BUILDING.md)
- [Cómo se publica una versión](docs/RELEASING.md)
- [Reportar un problema](https://github.com/Mbejutactico/tomcat-gui-linux/issues/new/choose)

## Licencia / License

[MIT](LICENSE)
