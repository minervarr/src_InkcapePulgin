#!/usr/bin/env python3
"""Entrada de la extensión «Tipografía y estilos»."""

from __future__ import annotations

import os

import inkex

from presentacion.apply import (
    apply_style_to_text,
    collect_selected_text,
    update_tagged_texts,
)
from presentacion.fonts import list_fonts
from presentacion.store import load_library


class TypographyExtension(inkex.EffectExtension):
    def add_arguments(self, pars):
        pars.add_argument(
            "--smoke-test",
            action="store_true",
            default=False,
            help="Abre y cierra la ventana automáticamente (pruebas).",
        )
        pars.add_argument(
            "--apply-style",
            default=None,
            help="Aplica un estilo por id sin abrir la ventana.",
        )

    def effect(self):
        try:
            library = load_library()
        except Exception as error:
            raise inkex.AbortExtension(
                f"No se pudo cargar la biblioteca tipográfica: {error}"
            )

        fonts = list_fonts()

        def has_selection() -> bool:
            return bool(collect_selected_text(self.svg))

        def apply(style):
            texts = collect_selected_text(self.svg)
            for text in texts:
                apply_style_to_text(text, style)
            return len(texts)

        def update(style):
            return update_tagged_texts(self.svg, style)

        if self.options.apply_style:
            style = library.find_style(self.options.apply_style)
            if style is None:
                raise inkex.AbortExtension(
                    f"No existe el estilo: {self.options.apply_style}"
                )
            count = apply(style)
            if count == 0:
                raise inkex.AbortExtension(
                    "La selección no contiene objetos de texto."
                )
            return

        try:
            from presentacion.dialog import TypographyDialog

            dialog = TypographyDialog(
                library=library,
                fonts=fonts,
                apply_callback=apply,
                update_callback=update,
                has_selection_callback=has_selection,
                smoke_test=(
                    self.options.smoke_test
                    or os.environ.get("PRESENTACIONES_SMOKE_TEST") == "1"
                ),
            )
            dialog.run()
            dialog.destroy()
        except Exception as error:
            raise inkex.AbortExtension(
                f"No se pudo abrir el gestor tipográfico: {error}"
            )


if __name__ == "__main__":
    TypographyExtension().run()
