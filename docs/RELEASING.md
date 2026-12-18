# Cómo publicar una versión

Los releases los crea GitHub Actions (`.github/workflows/release.yml`) al subir una etiqueta. No se sube nada armado a mano.

1. Cambiar `APP_VERSION` en `tomcat_control.py` (por ejemplo `2.0.2`).
2. Escribir las notas en `docs/releases/v2.0.2.md` (opcional; si no existe, el release sale solo con instalación y hashes).
3. Subir a `master` y esperar que **CI** quede en verde.
4. Crear y subir la etiqueta:

   ```bash
   git tag -a v2.0.2 -m "Tomcat Control 2.0.2"
   git push origin v2.0.2
   ```

El flujo comprueba que la etiqueta apunte a un commit de `master` y que coincida con `APP_VERSION`; si no, se detiene sin publicar. Después prueba la app, arma el paquete, calcula el SHA-256, firma la atestación y crea el release.

Si un release falla: corregir en `master`, borrar la etiqueta (`git tag -d v2.0.2 && git push origin :refs/tags/v2.0.2`) y volver a crearla.
