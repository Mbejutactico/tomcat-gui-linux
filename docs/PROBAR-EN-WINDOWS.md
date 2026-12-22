# Probar Tomcat Control en Windows 10 / 11

Guía para probarlo en una PC con Windows que tiene **un Tomcat instalado como servicio** (con el instalador `.exe`, por ejemplo en `C:\servidores`), **otro portable** (el `.zip` descomprimido, por ejemplo en el Escritorio) y **JDK 17**. Son unos 15 minutos. No se borra ni se cambia nada de tus Tomcat salvo lo que hagas con los botones.

> Si los dos Tomcat usan el mismo puerto (los dos vienen con **8080**), no pueden estar encendidos al mismo tiempo: Tomcat Control avisa «El puerto 8080 ya está en uso». Es normal; prueba uno a la vez.

## 1. Instalar

1. Abre `TomcatControl-X.Y.Z-Setup.exe`.
2. Si aparece **«Windows protegió su PC»**: **«Más información» → «Ejecutar de todas formas»** (el programa no está firmado; es normal en programas pequeños).
3. Siguiente → Siguiente → Instalar. **No pide contraseña de administrador.** Al final deja marcado «Ejecutar Tomcat Control».

¿Prefieres no instalar nada? Usa `TomcatControl-X.Y.Z-portable.zip`: descomprímelo y abre `TomcatControl.exe`.

## 2. ¿Encontró los dos Tomcat?

- [ ] Arriba a la derecha, el selector muestra **dos**: por ejemplo «Tomcat 9.0.x» y «Tomcat 11.0.x».
- [ ] Abajo de todo, el del servicio dice **«servicio Tomcat9»** (o el nombre que tenga en `services.msc`) y su carpeta (`C:\servidores\…`).
- [ ] El portable muestra la carpeta del Escritorio y **no** dice «servicio».

Si falta alguno: botón **⋯** (al lado del selector) → **«Agregar carpeta de Tomcat…»** → elige la carpeta que tiene adentro `bin`, `conf` y `lib`.

## 3. El Tomcat instalado como servicio

1. Elige el del servicio y toca **▶ Iniciar**.
   - [ ] Windows pregunta **«¿Quieres permitir que esta aplicación haga cambios…?»** → **Sí**. (La ventana de Tomcat Control no se congela mientras pregunta.)
   - [ ] En unos segundos dice **Activo** (verde), con memoria, CPU y versión de Java.
   - [ ] **Navegador** abre `http://localhost:8080` (o su puerto) con la página de Tomcat.
2. **■ Detener** → vuelve a preguntar permiso → **Detenido**.
3. Botón **⋯** → **«Permitir sin pedir permiso de administrador»** → Continuar → **Sí** (una sola vez).
   - [ ] Ahora **Iniciar** y **Detener** ya **no** preguntan.
4. Interruptor **«Iniciar este Tomcat al encender la PC»**: actívalo (puede pedir permiso).
   - [ ] En `services.msc` el servicio aparece como **Automático**. Desactívalo y vuelve a **Manual**.

## 4. El Tomcat portable

1. Elige el portable (si el del servicio está encendido en el mismo puerto, primero detenlo) y toca **▶ Iniciar**.
   - [ ] **No** se abre ninguna ventana negra y **no** pide permiso.
   - [ ] Dice **Activo**, la tarjeta **Java** muestra **17**, y **Navegador** abre su página.
2. **Logs**: se ven los registros y se actualizan solos.
3. **■ Detener** → **Detenido**.

## 5. Aplicaciones (WAR)

Con un Tomcat encendido:

1. Arrastra un archivo `.war` a la ventana (o **«Agregar WAR…»**) → **Desplegar**.
   - [ ] Abajo aparece **«… lista»** con un enlace; al abrirlo, la app funciona.
2. Si tienes un WAR hecho para **Tomcat 9** y lo agregas al **Tomcat 10/11**: Tomcat Control lo detecta y ofrece convertirlo (**webapps-javaee**).
   - [ ] La app convertida también funciona.
3. **Eliminar…** en una app de prueba.
   - [ ] Desaparece y el `.war` está en la **Papelera de reciclaje** (se puede restaurar).

## 6. Junto al reloj

- [ ] Cierra la ventana con un Tomcat encendido: sigue el ícono junto al reloj (puede estar escondido en la flechita **^**).
- [ ] Un clic en el ícono abre una ventanita con un interruptor por cada Tomcat.
- [ ] Clic derecho → **Salir** cierra Tomcat Control; **tus Tomcat siguen como estaban**.

## 7. Desinstalar (opcional)

Configuración → Aplicaciones → **Tomcat Control** → Desinstalar.

- [ ] Se va el programa y sus accesos. **Los Tomcat y el servicio quedan intactos.**

## Si algo falla

Manda:

1. Una **captura** de la ventana o del mensaje.
2. El archivo **`%APPDATA%\Tomcat Control\error.log`** si existe (pega esa ruta en la barra del Explorador). En la versión portable está en `datos\error.log`.
3. El texto de **Logs** de ese Tomcat (botón Logs → seleccionar todo → copiar).
4. Qué Windows es (Inicio → escribir `winver`).
