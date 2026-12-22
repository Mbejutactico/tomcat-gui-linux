#!/usr/bin/env bash
# Completa la plantilla del PKGBUILD para AUR con la versión y el SHA-256 del paquete de código.
# La usan el flujo de Release y el CI (así el CI prueba exactamente lo mismo que se publica).
# Uso: scripts/render-pkgbuild.sh VERSION SHA256 SALIDA
set -euo pipefail
REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
version="${1:?falta la versión}" sum="${2:?falta el SHA-256}" out="${3:?falta el archivo de salida}"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Versión inválida: $version" >&2; exit 1; }
[[ "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "SHA-256 inválido: $sum" >&2; exit 1; }
sed -e "s/@VERSION@/$version/g" -e "s/@SHA256@/$sum/g" "$REPO/packaging/aur/PKGBUILD.in" > "$out"
# Solo marcadores de la plantilla (@PALABRA@): el PKGBUILD lleva "$@" a propósito en el lanzador.
if grep -nE '@[A-Z0-9_]+@' "$out"; then
  echo "::error::Quedó un @…@ sin completar en el PKGBUILD" >&2
  exit 1
fi
