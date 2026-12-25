"""Aplicación de estilos tipográficos al SVG.

Los estilos se aplican como propiedades inline, porque Inkscape suele
reescribir el texto con estilos inline al editarlo. Para que un cambio de
estilo se propague, cada texto recibe ``data-tipografia="<id>"``; el comando
"Actualizar textos" busca esa marca y reaplica el estilo guardado.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from typing import Iterable, List, Optional

import inkex
from inkex.elements import FlowRoot, FlowSpan, TextElement, Tspan

from .fonts import GENERIC_FAMILIES
from .store import TextStyle


def _css_family(family: str) -> str:
    family = (family or "").strip()
    if not family:
        return "sans-serif"
    if family.casefold() in GENERIC_FAMILIES:
        return family
    # Un nombre con espacios o comas necesita comillas en CSS.
    if re.search(r"[\s,]", family):
        return '"' + family.replace('"', "") + '"'
    return family


def iter_text_nodes(root: inkex.BaseElement):
    """Recorre el texto raíz y sus tramos (tspan/flowSpan)."""
    for node in root.iter():
        if isinstance(node, (TextElement, FlowRoot, Tspan, FlowSpan)):
            yield node


def _text_ancestor(node: inkex.BaseElement) -> Optional[inkex.BaseElement]:
    parent = node.getparent()
    while parent is not None:
        if isinstance(parent, (TextElement, FlowRoot)):
            return parent
        parent = parent.getparent()
    return None


def _key(element: inkex.BaseElement) -> str:
    return element.get("id") or str(id(element))


def collect_selected_text(svg: inkex.SvgDocumentElement) -> List[inkex.BaseElement]:
    """Devuelve los objetos de texto seleccionados, sin duplicados.

    Si se selecciona un grupo o una capa, se buscan los textos que contiene.
    Si se selecciona un tspan, se aplica al texto que lo contiene.
    """
    found: "OrderedDict[str, inkex.BaseElement]" = OrderedDict()

    def add(element: inkex.BaseElement) -> None:
        found[_key(element)] = element

    for selected in svg.selection:
        if isinstance(selected, (TextElement, FlowRoot)):
            add(selected)
        elif isinstance(selected, (Tspan, FlowSpan)):
            ancestor = _text_ancestor(selected)
            if ancestor is not None:
                add(ancestor)
        else:
            for node in selected.iter():
                if isinstance(node, (TextElement, FlowRoot)):
                    add(node)

    return list(found.values())


def apply_style_to_text(text: inkex.BaseElement, style: TextStyle) -> None:
    for node in iter_text_nodes(text):
        node.style["font-family"] = _css_family(style.font_family)
        node.style["font-size"] = f"{style.font_size:g}{style.unit}"
        node.style["font-weight"] = str(int(style.font_weight))
        node.style["font-style"] = style.font_style or "normal"
        node.style["line-height"] = f"{style.line_height:g}"
        node.style["letter-spacing"] = f"{style.letter_spacing:g}px"
        node.style["fill"] = style.fill
        node.style["fill-opacity"] = f"{style.fill_opacity:g}"
    text.set("data-tipografia", style.id)


def update_tagged_texts(
    svg: inkex.SvgDocumentElement,
    style: TextStyle,
    limit_to: Optional[Iterable[str]] = None,
) -> int:
    """Reaplica un estilo a todos los textos marcados con su id."""
    xpath = f'//*[@data-tipografia="{style.id}"]'
    elements = svg.xpath(xpath)
    if limit_to is not None:
        allowed = set(limit_to)
        elements = [element for element in elements if _key(element) in allowed]
    count = 0
    for element in elements:
        if not isinstance(element, (TextElement, FlowRoot)):
            # Si por alguna razón la marca quedó en otro elemento, no se toca.
            continue
        apply_style_to_text(element, style)
        count += 1
    return count


def count_tagged_texts(svg: inkex.SvgDocumentElement, style_id: str) -> int:
    return len(svg.xpath(f'//*[@data-tipografia="{style_id}"]'))
