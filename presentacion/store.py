"""Modelo y persistencia de grupos de fuentes y estilos tipográficos."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .fonts import normalize
from .paths import ensure_dir, get_library_path

DEFAULT_UNIT = "px"
DEFAULT_FILL = "#111827"


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class FontGroup:
    id: str
    name: str
    fonts: List[str] = field(default_factory=list)

    @classmethod
    def create(cls, name: str) -> "FontGroup":
        return cls(id=new_id("grp"), name=name, fonts=[])


@dataclass
class TextStyle:
    id: str
    name: str
    font_family: str = "sans-serif"
    font_size: float = 32.0
    unit: str = DEFAULT_UNIT
    font_weight: int = 400
    font_style: str = "normal"
    line_height: float = 1.2
    letter_spacing: float = 0.0
    fill: str = DEFAULT_FILL
    fill_opacity: float = 1.0

    @classmethod
    def create(cls, name: str, font_family: str = "sans-serif") -> "TextStyle":
        return cls(id=new_id("sty"), name=name, font_family=font_family)

    def size_label(self) -> str:
        return f"{self.font_size:g} {self.unit}"


@dataclass
class Library:
    version: int = 1
    font_groups: List[FontGroup] = field(default_factory=list)
    styles: List[TextStyle] = field(default_factory=list)

    # --- grupos ---------------------------------------------------------
    def find_group(self, group_id: str) -> Optional[FontGroup]:
        for group in self.font_groups:
            if group.id == group_id:
                return group
        return None

    def group_by_name(self, name: str) -> Optional[FontGroup]:
        wanted = normalize(name)
        for group in self.font_groups:
            if normalize(group.name) == wanted:
                return group
        return None

    def unique_group_name(self, name: str, exclude_id: Optional[str] = None) -> str:
        base = (name or "Mi grupo").strip() or "Mi grupo"
        taken = {
            normalize(group.name)
            for group in self.font_groups
            if group.id != exclude_id
        }
        candidate = base
        counter = 2
        while normalize(candidate) in taken:
            candidate = f"{base} ({counter})"
            counter += 1
        return candidate

    def add_group(self, name: str) -> FontGroup:
        group = FontGroup.create(self.unique_group_name(name))
        self.font_groups.append(group)
        return group

    def rename_group(self, group_id: str, name: str) -> bool:
        group = self.find_group(group_id)
        if group is None:
            return False
        group.name = self.unique_group_name(name, exclude_id=group_id)
        return True

    def delete_group(self, group_id: str) -> bool:
        before = len(self.font_groups)
        self.font_groups = [g for g in self.font_groups if g.id != group_id]
        return len(self.font_groups) != before

    def add_fonts_to_group(self, group_id: str, families: Iterable[str]) -> int:
        group = self.find_group(group_id)
        if group is None:
            return 0
        existing = {normalize(f) for f in group.fonts}
        added = 0
        for family in families:
            family = (family or "").strip()
            if not family or normalize(family) in existing:
                continue
            group.fonts.append(family)
            existing.add(normalize(family))
            added += 1
        return added

    def remove_fonts_from_group(self, group_id: str, families: Iterable[str]) -> int:
        group = self.find_group(group_id)
        if group is None:
            return 0
        to_remove = {normalize(f) for f in families}
        before = len(group.fonts)
        group.fonts = [f for f in group.fonts if normalize(f) not in to_remove]
        return before - len(group.fonts)

    # --- estilos --------------------------------------------------------
    def find_style(self, style_id: str) -> Optional[TextStyle]:
        for style in self.styles:
            if style.id == style_id:
                return style
        return None

    def unique_style_name(self, name: str, exclude_id: Optional[str] = None) -> str:
        base = (name or "Nuevo estilo").strip() or "Nuevo estilo"
        taken = {
            normalize(style.name)
            for style in self.styles
            if style.id != exclude_id
        }
        candidate = base
        counter = 2
        while normalize(candidate) in taken:
            candidate = f"{base} ({counter})"
            counter += 1
        return candidate

    def upsert_style(self, style: TextStyle) -> TextStyle:
        style.name = self.unique_style_name(style.name, exclude_id=style.id)
        for index, existing in enumerate(self.styles):
            if existing.id == style.id:
                self.styles[index] = style
                return style
        self.styles.append(style)
        return style

    def delete_style(self, style_id: str) -> bool:
        before = len(self.styles)
        self.styles = [s for s in self.styles if s.id != style_id]
        return len(self.styles) != before

    def dup_style(self, style: TextStyle) -> TextStyle:
        duplicate = copy.deepcopy(style)
        duplicate.id = new_id("sty")
        duplicate.name = self.unique_style_name(f"Copia de {style.name}")
        return duplicate

    # --- serialización --------------------------------------------------
    def to_dict(self) -> Dict:
        return {
            "version": self.version,
            "font_groups": [asdict(group) for group in self.font_groups],
            "styles": [asdict(style) for style in self.styles],
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "Library":
        if not isinstance(data, dict):
            raise ValueError("La biblioteca debe ser un objeto JSON.")
        version = int(data.get("version", 1))
        groups = []
        for item in data.get("font_groups", []) or []:
            if not isinstance(item, dict):
                continue
            fonts = item.get("fonts", []) or []
            if not isinstance(fonts, list):
                fonts = []
            groups.append(
                FontGroup(
                    id=str(item.get("id") or new_id("grp")),
                    name=str(item.get("name") or "Mi grupo"),
                    fonts=[str(f) for f in fonts if str(f).strip()],
                )
            )
        styles = []
        for item in data.get("styles", []) or []:
            if not isinstance(item, dict):
                continue
            try:
                unit = str(item.get("unit") or DEFAULT_UNIT)
                if unit not in {"px", "pt", "mm"}:
                    unit = DEFAULT_UNIT
                weight = max(100, min(900, int(item.get("font_weight", 400))))
                styles.append(
                    TextStyle(
                        id=str(item.get("id") or new_id("sty")),
                        name=str(item.get("name") or "Nuevo estilo"),
                        font_family=str(item.get("font_family") or "sans-serif"),
                        font_size=max(1.0, float(item.get("font_size", 32))),
                        unit=unit,
                        font_weight=weight,
                        font_style=(
                            "italic"
                            if str(item.get("font_style")) == "italic"
                            else "normal"
                        ),
                        line_height=max(
                            0.1, float(item.get("line_height", 1.2))
                        ),
                        letter_spacing=float(item.get("letter_spacing", 0)),
                        fill=str(item.get("fill") or DEFAULT_FILL),
                        fill_opacity=max(
                            0.0, min(1.0, float(item.get("fill_opacity", 1)))
                        ),
                    )
                )
            except (TypeError, ValueError):
                continue
        return cls(version=version, font_groups=groups, styles=styles)


def defaults_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "defaults.json"


def default_library() -> Library:
    path = defaults_path()
    if path.is_file():
        try:
            with path.open("r", encoding="utf-8") as handle:
                return Library.from_dict(json.load(handle))
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return Library(
        styles=[
            TextStyle.create("Título", "sans-serif"),
            TextStyle.create("Cuerpo", "serif"),
        ]
    )


def load_library(path: Optional[Path] = None) -> Library:
    path = Path(path) if path else get_library_path()
    if not path.is_file():
        library = default_library()
        save_library(library, path)
        return library

    try:
        with path.open("r", encoding="utf-8") as handle:
            return Library.from_dict(json.load(handle))
    except (OSError, ValueError, json.JSONDecodeError):
        # No perder silenciosamente la biblioteca del usuario: se conserva una
        # copia y se arranca con los valores de ejemplo.
        try:
            broken = path.with_suffix(path.suffix + ".broken")
            if path.exists():
                os.replace(path, broken)
        except OSError:
            pass
        library = default_library()
        save_library(library, path)
        return library


def save_library(library: Library, path: Optional[Path] = None) -> Path:
    path = Path(path) if path else get_library_path()
    ensure_dir(path.parent)
    payload = json.dumps(
        library.to_dict(),
        ensure_ascii=False,
        indent=2,
        sort_keys=False,
    )
    # Escritura atómica para no dejar el JSON a medias si algo falla.
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def library_location() -> str:
    return str(get_library_path())
