#!/usr/bin/env bash
# Instala la extensión en el perfil de Inkscape del usuario.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -n "${INKSCAPE_PROFILE_DIR:-}" ]]; then
  profile="$INKSCAPE_PROFILE_DIR"
elif [[ "$(uname -s)" == "Darwin" ]]; then
  profile="$HOME/Library/Application Support/org.inkscape.Inkscape/config/inkscape"
elif [[ "${OS:-}" == "Windows_NT" ]]; then
  profile="${APPDATA:-$HOME/AppData/Roaming}/inkscape"
else
  profile="${XDG_CONFIG_HOME:-$HOME/.config}/inkscape"
fi

dest="$profile/extensions/presentaciones-tipografia"
mkdir -p "$dest"

cp -a "$src/tipografia.inx" "$src/tipografia.py" "$dest/"
cp -a "$src/LICENSE" "$src/COPYING" "$dest/"
rm -rf "$dest/presentacion" "$dest/data"
mkdir -p "$dest/presentacion"
cp "$src"/presentacion/*.py "$dest/presentacion/"
cp -a "$src/data" "$dest/"

echo "Extensión instalada en:"
echo "  $dest"
echo
echo "Reinicia Inkscape y abre:"
echo "  Extensiones > Presentaciones > Tipografía y estilos…"
