"""Rutas de configuración y de fuentes de usuario.

El complemento guarda sus grupos y estilos en el perfil de Inkscape, no dentro
de la carpeta de la extensión. Así una actualización del complemento no borra
la biblioteca tipográfica del usuario.

Se pueden sobrescribir las rutas con estas variables de entorno (útiles para
pruebas):

* ``PRESENTACIONES_CONFIG_DIR``
* ``PRESENTACIONES_FONT_DIR``
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = "presentaciones"
LIBRARY_FILE = "tipografia.json"


def _home() -> Path:
    return Path.home()


def get_config_dir() -> Path:
    """Devuelve la carpeta de datos del complemento."""
    override = os.environ.get("PRESENTACIONES_CONFIG_DIR")
    if override:
        return Path(override).expanduser().resolve()

    # Inkscape define INKSCAPE_PROFILE_DIR al ejecutar extensiones. Es la
    # fuente más fiable porque respeta perfiles alternativos.
    profile = os.environ.get("INKSCAPE_PROFILE_DIR")
    if profile:
        return Path(profile).expanduser().resolve() / APP_DIR

    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(_home() / "AppData" / "Roaming")
        return Path(base) / "inkscape" / APP_DIR

    if sys.platform == "darwin":
        return (
            _home()
            / "Library"
            / "Application Support"
            / "org.inkscape.Inkscape"
            / "config"
            / "inkscape"
            / APP_DIR
        )

    base = os.environ.get("XDG_CONFIG_HOME") or str(_home() / ".config")
    return Path(base) / "inkscape" / APP_DIR


def get_library_path() -> Path:
    return get_config_dir() / LIBRARY_FILE


def get_user_font_dir() -> Path:
    """Carpeta estándar de fuentes del usuario para el sistema actual."""
    override = os.environ.get("PRESENTACIONES_FONT_DIR")
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(_home() / "AppData" / "Local")
        return Path(base) / "Microsoft" / "Windows" / "Fonts"

    if sys.platform == "darwin":
        return _home() / "Library" / "Fonts"

    base = os.environ.get("XDG_DATA_HOME") or str(_home() / ".local" / "share")
    return Path(base) / "fonts"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
