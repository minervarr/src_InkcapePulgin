"""Descubrimiento e importación de fuentes.

La lista se obtiene del mismo Pango/fontconfig que usa Inkscape, de modo que
incluye las fuentes instaladas por el usuario y las que se importen después.
No hay ninguna lista fija de tipografías.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional

from .paths import ensure_dir, get_user_font_dir

# Familias genéricas de CSS. Son útiles como respaldo y para que los estilos
# iniciales no dependan de una fuente concreta.
GENERIC_FAMILIES = (
    "serif",
    "sans-serif",
    "monospace",
    "cursive",
    "fantasy",
    "system-ui",
)

# Nombres que Pango muestra como alias de las familias genéricas. Se filtran
# para no duplicar entradas.
_PANGO_GENERIC_ALIASES = {"sans", "serif", "monospace", "system-ui"}

_FONT_SUFFIXES = {".ttf", ".otf", ".ttc"}
_font_cache: Optional[List["FontInfo"]] = None


@dataclass(frozen=True)
class FontInfo:
    family: str
    monospace: bool = False
    generic: bool = False
    installed: bool = True


@dataclass
class ImportResult:
    family: str
    destination: Path
    cache_updated: bool
    font_visible: bool


def normalize(text: str) -> str:
    """Normaliza para buscar sin distinguir mayúsculas ni acentos."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _pango_families(fresh: bool = False):
    try:
        import gi

        gi.require_version("Pango", "1.0")
        from gi.repository import Pango

        try:
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import PangoCairo

            font_map = (
                PangoCairo.FontMap.new()
                if fresh
                else PangoCairo.FontMap.get_default()
            )
        except Exception:
            # Algunos empaquetados de Inkscape no incluyen PangoCairo, pero
            # Pango por sí solo puede enumerar las familias.
            font_map = Pango.FontMap.get_default()

        families = []
        generic_aliases = {normalize(alias) for alias in _PANGO_GENERIC_ALIASES}
        for family in font_map.list_families():
            name = family.get_name()
            if not name or normalize(name) in generic_aliases:
                continue
            try:
                monospace = bool(family.is_monospace())
            except Exception:
                monospace = False
            families.append(FontInfo(name, monospace=monospace))
        return families
    except Exception:
        return None


def _find_fontconfig_tool(name: str) -> Optional[str]:
    """Busca fc-list/fc-scan/fc-cache en PATH o junto a Inkscape."""
    found = shutil.which(name)
    if found:
        return found

    candidates = []
    if sys.executable:
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir / name, exe_dir / f"{name}.exe"])
    inkscape = shutil.which("inkscape")
    if inkscape:
        exe_dir = Path(inkscape).resolve().parent
        candidates.extend([exe_dir / name, exe_dir / f"{name}.exe"])

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _fc_list_families() -> List[FontInfo]:
    fc_list = _find_fontconfig_tool("fc-list")
    if not fc_list:
        return []

    try:
        result = subprocess.run(
            [fc_list, "--format", "%{family}\t%{spacing}\n"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    found = []
    generic_aliases = {normalize(alias) for alias in _PANGO_GENERIC_ALIASES}
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        family_field, _, spacing_field = line.partition("\t")
        spacing = spacing_field.strip()
        # En fontconfig, 100 es monospace; 90/110 son variantes.
        monospace = spacing in {"90", "100", "110"}
        for family in family_field.split(","):
            family = family.strip()
            if family and normalize(family) not in generic_aliases:
                found.append(FontInfo(family, monospace=monospace))
    return found


def list_fonts(refresh: bool = False) -> List[FontInfo]:
    """Lista las familias instaladas y las familias genéricas de CSS.

    ``refresh=True`` vuelve a consultar Pango/fontconfig. Puede que haga falta
    reiniciar Inkscape para que una fuente recién copiada aparezca en el
    lienzo, pero la lista del diálogo se puede refrescar.
    """
    global _font_cache
    if _font_cache is not None and not refresh:
        return list(_font_cache)

    families = _pango_families(fresh=refresh)
    if families is None:
        families = _fc_list_families()

    # Deduplicar por nombre exacto, conservando la primera aparición.
    seen = set()
    unique: List[FontInfo] = []
    for font in families:
        key = normalize(font.family)
        if key in seen:
            continue
        seen.add(key)
        unique.append(font)

    # Añadir las familias genéricas de CSS que Pango no liste.
    existing = {normalize(f.family) for f in unique}
    for generic in GENERIC_FAMILIES:
        if normalize(generic) not in existing:
            unique.append(
                FontInfo(
                    generic,
                    monospace=generic == "monospace",
                    generic=True,
                )
            )

    unique.sort(key=lambda f: (not f.generic, normalize(f.family)))
    _font_cache = unique
    return list(unique)


def clear_cache() -> None:
    global _font_cache
    _font_cache = None


def find_font(family: str, fonts: Optional[Iterable[FontInfo]] = None) -> Optional[FontInfo]:
    if fonts is None:
        fonts = list_fonts()
    wanted = normalize(family)
    for font in fonts:
        if normalize(font.family) == wanted:
            return font
    return None


def is_installed(family: str, fonts: Optional[Iterable[FontInfo]] = None) -> bool:
    font = find_font(family, fonts)
    return bool(font and font.installed)


def _fc_scan_family(path: Path) -> Optional[str]:
    fc_scan = _find_fontconfig_tool("fc-scan")
    if not fc_scan:
        return None
    try:
        result = subprocess.run(
            [fc_scan, "--format", "%{family[0]}\n", str(path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in result.stdout.splitlines():
        family = line.strip()
        if family:
            return family.split(",")[0].strip()
    return None


def family_from_file(path: Path) -> str:
    """Obtiene la familia real de un archivo de fuente, con respaldo al nombre."""
    family = _fc_scan_family(path)
    if family:
        return family
    return path.stem


def _find_fc_cache() -> Optional[str]:
    # En Windows/macOS Inkscape puede traer fc-cache junto a su ejecutable.
    return _find_fontconfig_tool("fc-cache")


def run_fc_cache(font_dir: Optional[Path] = None) -> bool:
    if os.environ.get("PRESENTACIONES_SKIP_FC_CACHE"):
        return False
    fc_cache = _find_fc_cache()
    if not fc_cache:
        return False
    target = font_dir or get_user_font_dir()
    try:
        subprocess.run(
            [fc_cache, "-f", str(target)],
            capture_output=True,
            timeout=60,
            check=False,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _register_windows_font(path: Path, family: str) -> None:
    """Registro best-effort de una fuente por usuario en Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.gdi32.AddFontResourceW(str(path))
        # WM_FONTCHANGE = 0x001D, HWND_BROADCAST = 0xFFFF
        ctypes.windll.user32.SendMessageW(0xFFFF, 0x001D, 0, 0)
    except Exception:
        pass
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows NT\CurrentVersion\Fonts",
            0,
            winreg.KEY_SET_VALUE,
        )
        try:
            winreg.SetValueEx(
                key,
                f"{family} (TrueType)",
                0,
                winreg.REG_SZ,
                path.name,
            )
        finally:
            winreg.CloseKey(key)
    except Exception:
        pass


def import_font_file(source: Path, overwrite: bool = False) -> ImportResult:
    """Copia una fuente a la carpeta de fuentes del usuario y refresca la caché.

    No se intenta usar ``@font-face``: Inkscape necesita que la fuente esté
    instalada para el lienzo y para exportar PDF. Copiarla a la carpeta de
    usuario es la forma más portable de "importarla".
    """
    source = Path(source).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"No existe el archivo: {source}")
    if source.suffix.lower() not in _FONT_SUFFIXES:
        raise ValueError("Solo se admiten fuentes .ttf, .otf o .ttc.")

    font_dir = ensure_dir(get_user_font_dir())
    destination = font_dir / source.name
    if destination.exists():
        if not overwrite:
            raise FileExistsError(
                f"Ya existe una fuente con el nombre {destination.name}."
            )
        # Evitar que shutil.copy2 falle sobre el mismo archivo.
        if source.resolve() != destination.resolve():
            destination.unlink()

    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)

    cache_updated = run_fc_cache(font_dir)
    family = family_from_file(destination)
    _register_windows_font(destination, family)

    clear_cache()
    refreshed = list_fonts(refresh=True)
    visible = find_font(family, refreshed) is not None
    return ImportResult(
        family=family,
        destination=destination,
        cache_updated=cache_updated,
        font_visible=visible,
    )

