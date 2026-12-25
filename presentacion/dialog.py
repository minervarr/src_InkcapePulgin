"""Interfaz GTK del gestor tipográfico.

La ventana se abre desde una extensión con ``implements-custom-gui="true"``.
No usa los parámetros estáticos de los archivos .inx porque la lista de fuentes
es dinámica y el usuario necesita crear grupos y estilos sobre la marcha.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")

from gi.repository import Gdk, GLib, Gtk, Pango

from .fonts import (
    FontInfo,
    clear_cache,
    find_font,
    import_font_file,
    list_fonts,
    normalize,
)
from .store import (
    Library,
    TextStyle,
    new_id,
    save_library,
)

DEFAULT_SAMPLE = "El veloz murciélago hindú comía feliz cardillo y kiwi."
DEFAULT_STYLE_SAMPLE = "Tipografía en acción"

WEIGHTS = [
    (100, "Thin / Fina (100)"),
    (200, "ExtraLight / Extra fina (200)"),
    (300, "Light / Ligera (300)"),
    (400, "Normal / Regular (400)"),
    (500, "Medium / Media (500)"),
    (600, "SemiBold / Seminegrita (600)"),
    (700, "Bold / Negrita (700)"),
    (800, "ExtraBold / Extra negrita (800)"),
    (900, "Black / Negra (900)"),
]

UNITS = ["px", "pt", "mm"]

CSS = b"""
.presentaciones-title {
    font-size: 20px;
    font-weight: 700;
}
.presentaciones-subtitle {
    opacity: 0.65;
}
.preview-card {
    background-color: #ffffff;
    border-radius: 8px;
}
.preview-card-dark {
    background-color: #111827;
    border-radius: 8px;
}
.preview-card-inner {
    padding: 18px;
}
.status-label {
    opacity: 0.8;
    font-size: 90%;
}
.dirty-label {
    color: #b45309;
    font-size: 90%;
}
.small-label {
    font-size: 90%;
    opacity: 0.7;
}
"""


def _label(text: str = "", xalign: float = 0.0) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.set_xalign(xalign)
    return label


def _css_class(widget: Gtk.Widget, name: str) -> None:
    widget.get_style_context().add_class(name)


def _message(
    parent: Optional[Gtk.Window],
    title: str,
    text: str,
    message_type: Gtk.MessageType = Gtk.MessageType.INFO,
) -> None:
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=message_type,
        buttons=Gtk.ButtonsType.OK,
        text=title,
        secondary_text=text,
    )
    dialog.run()
    dialog.destroy()


def _confirm(
    parent: Optional[Gtk.Window],
    title: str,
    text: str,
    destructive: bool = False,
) -> bool:
    dialog = Gtk.MessageDialog(
        transient_for=parent,
        modal=True,
        message_type=Gtk.MessageType.QUESTION,
        buttons=Gtk.ButtonsType.NONE,
        text=title,
        secondary_text=text,
    )
    dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    dialog.add_button(
        "Eliminar" if destructive else "Continuar",
        Gtk.ResponseType.OK,
    )
    dialog.set_default_response(Gtk.ResponseType.CANCEL)
    response = dialog.run()
    dialog.destroy()
    return response == Gtk.ResponseType.OK


def _prompt_text(
    parent: Optional[Gtk.Window],
    title: str,
    label: str,
    default: str = "",
) -> Optional[str]:
    dialog = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    dialog.add_buttons(
        "Cancelar",
        Gtk.ResponseType.CANCEL,
        "Aceptar",
        Gtk.ResponseType.OK,
    )
    dialog.set_default_response(Gtk.ResponseType.OK)
    box = dialog.get_content_area()
    box.set_border_width(12)
    box.set_spacing(8)
    box.pack_start(_label(label), False, False, 0)
    entry = Gtk.Entry()
    entry.set_text(default)
    entry.set_activates_default(True)
    entry.select_region(0, -1)
    box.pack_start(entry, False, False, 0)
    dialog.show_all()
    response = dialog.run()
    value = entry.get_text().strip()
    dialog.destroy()
    if response == Gtk.ResponseType.OK and value:
        return value
    return None


def _rgba_from_hex(value: str, opacity: float = 1.0) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    if not rgba.parse(value or "#111827"):
        rgba.parse("#111827")
    rgba.alpha = max(0.0, min(1.0, opacity))
    return rgba


def _rgba_to_hex(rgba: Gdk.RGBA) -> Tuple[str, float]:
    def channel(value: float) -> int:
        return max(0, min(255, int(round(value * 255))))

    return (
        f"#{channel(rgba.red):02x}{channel(rgba.green):02x}{channel(rgba.blue):02x}",
        max(0.0, min(1.0, rgba.alpha)),
    )


def _size_to_points(size: float, unit: str) -> float:
    if unit == "pt":
        return size
    if unit == "mm":
        return size * 72.0 / 25.4
    return size * 72.0 / 96.0


def _pango_attrs(
    family: str,
    size_pt: float,
    weight: int = 400,
    italic: bool = False,
    color: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    letter_spacing_px: float = 0.0,
) -> Pango.AttrList:
    attrs = Pango.AttrList()
    attrs.insert(Pango.attr_family_new(family or "sans-serif"))
    attrs.insert(Pango.attr_size_new(max(1, int(size_pt * Pango.SCALE))))
    attrs.insert(Pango.attr_weight_new(int(weight)))
    attrs.insert(
        Pango.attr_style_new(
            Pango.Style.ITALIC if italic else Pango.Style.NORMAL
        )
    )
    red, green, blue = (max(0, min(255, int(round(c * 255)))) * 257 for c in color)
    attrs.insert(Pango.attr_foreground_new(red, green, blue))
    if letter_spacing_px:
        attrs.insert(
            Pango.attr_letter_spacing_new(int(letter_spacing_px * Pango.SCALE))
        )
    return attrs


class TypographyDialog(Gtk.Dialog):
    """Ventana de fuentes, grupos y estilos tipográficos."""

    def __init__(
        self,
        library: Library,
        fonts: List[FontInfo],
        apply_callback: Callable[[TextStyle], int],
        update_callback: Callable[[TextStyle], int],
        has_selection_callback: Callable[[], bool],
        smoke_test: bool = False,
    ) -> None:
        super().__init__(title="Tipografía y estilos")
        self.library = library
        self.fonts = list(fonts)
        self.apply_callback = apply_callback
        self.update_callback = update_callback
        self.has_selection_callback = has_selection_callback
        self.smoke_test = smoke_test

        self.current_style_id: Optional[str] = None
        self.current_is_new = False
        self.dirty = False
        self._loading = False
        self._style_loading = False
        self._font_loading = False
        self._group_guard = False
        self._preview_dark = False

        self.set_border_width(12)
        self.set_modal(True)
        self.set_resizable(True)
        self.set_keep_above(True)
        self.set_urgency_hint(True)
        self._install_css()
        self._build_ui()
        self._size_and_center()
        self._refresh_all()

        self.connect("delete-event", self._on_delete_event)
        if smoke_test:
            if os.environ.get("PRESENTACIONES_SMOKE_APPLY") == "1":
                GLib.timeout_add(650, self._smoke_apply)
            else:
                GLib.timeout_add(450, self._smoke_close)

    def run(self, *args, **kwargs):
        """Muestra la ventana y la trae al frente antes de bloquear."""
        self.show_all()
        self.present()
        return super().run(*args, **kwargs)

    def _size_and_center(self) -> None:
        """Ajusta el tamaño al monitor principal y centra la ventana."""
        width, height = 1080, 760
        display = Gdk.Display.get_default()
        if display is not None:
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            if monitor is not None:
                area = monitor.get_workarea()
                width = max(860, min(width, area.width - 80))
                height = max(600, min(height, area.height - 80))
                self.set_default_size(width, height)
                self.move(
                    area.x + max(0, (area.width - width) // 2),
                    area.y + max(0, (area.height - height) // 2),
                )
                return
        self.set_default_size(width, height)
        self.set_position(Gtk.WindowPosition.CENTER)

    # ------------------------------------------------------------------
    # Construcción de la interfaz
    # ------------------------------------------------------------------
    def _install_css(self) -> None:
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            screen,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _build_ui(self) -> None:
        content = self.get_content_area()
        content.set_spacing(8)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = _label("Tipografía y estilos")
        _css_class(title, "presentaciones-title")
        subtitle = _label(
            "Elige entre las fuentes instaladas, crea tus grupos y guarda "
            "estilos para aplicarlos al texto seleccionado."
        )
        subtitle.set_line_wrap(True)
        _css_class(subtitle, "presentaciones-subtitle")
        header.pack_start(title, False, False, 0)
        header.pack_start(subtitle, False, False, 0)
        content.pack_start(header, False, False, 0)

        self.notebook = Gtk.Notebook()
        self.notebook.append_page(self._build_fonts_tab(), Gtk.Label(label="Fuentes"))
        self.notebook.append_page(self._build_styles_tab(), Gtk.Label(label="Estilos"))
        content.pack_start(self.notebook, True, True, 0)

        self.status_label = _label("")
        self.status_label.set_line_wrap(True)
        _css_class(self.status_label, "status-label")
        content.pack_start(self.status_label, False, False, 0)

        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bottom.set_halign(Gtk.Align.END)
        close_button = Gtk.Button(label="Cerrar")
        close_button.connect("clicked", self._on_close_clicked)
        bottom.pack_end(close_button, False, False, 0)
        content.pack_start(bottom, False, False, 0)

    # ------------------------------------------------------------------
    # Pestaña de fuentes
    # ------------------------------------------------------------------
    def _build_fonts_tab(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_border_width(10)

        group_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        group_row.pack_start(_label("Grupo:"), False, False, 0)
        self.group_combo = Gtk.ComboBoxText()
        self.group_combo.set_tooltip_text(
            "Filtra la lista por uno de tus grupos de fuentes."
        )
        self.group_combo.connect("changed", self._on_group_changed)
        group_row.pack_start(self.group_combo, False, False, 0)

        self.group_new_button = Gtk.Button(label="Nuevo grupo…")
        self.group_new_button.connect("clicked", self._on_group_new)
        group_row.pack_start(self.group_new_button, False, False, 0)

        self.group_rename_button = Gtk.Button(label="Renombrar…")
        self.group_rename_button.connect("clicked", self._on_group_rename)
        group_row.pack_start(self.group_rename_button, False, False, 0)

        self.group_delete_button = Gtk.Button(label="Eliminar")
        self.group_delete_button.connect("clicked", self._on_group_delete)
        group_row.pack_start(self.group_delete_button, False, False, 0)

        separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        group_row.pack_start(separator, False, False, 4)
        outer.pack_start(group_row, False, False, 0)

        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.font_search = Gtk.SearchEntry()
        self.font_search.set_placeholder_text("Buscar fuente…")
        self.font_search.connect("changed", self._on_font_search_changed)
        search_row.pack_start(self.font_search, True, True, 0)

        self.import_button = Gtk.Button(label="Importar fuente…")
        self.import_button.set_tooltip_text(
            "Copia un archivo .ttf, .otf o .ttc a la carpeta de fuentes del "
            "usuario y actualiza la lista."
        )
        self.import_button.connect("clicked", self._on_import_font)
        search_row.pack_start(self.import_button, False, False, 0)

        self.refresh_fonts_button = Gtk.Button(label="Actualizar lista")
        self.refresh_fonts_button.set_tooltip_text(
            "Vuelve a consultar las fuentes instaladas en el sistema."
        )
        self.refresh_fonts_button.connect("clicked", self._on_refresh_fonts)
        search_row.pack_start(self.refresh_fonts_button, False, False, 0)
        outer.pack_start(search_row, False, False, 0)

        self.font_count_label = _label("")
        _css_class(self.font_count_label, "small-label")
        outer.pack_start(self.font_count_label, False, False, 0)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_wide_handle(True)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.font_store = Gtk.ListStore(str, str, bool)
        self.font_view = Gtk.TreeView(model=self.font_store)
        self.font_view.set_headers_visible(True)
        self.font_view.set_enable_search(False)

        family_renderer = Gtk.CellRendererText()
        family_column = Gtk.TreeViewColumn("Fuente", family_renderer, text=0)
        family_column.set_expand(True)
        family_column.set_min_width(280)
        self.font_view.append_column(family_column)

        meta_renderer = Gtk.CellRendererText()
        meta_renderer.set_property("xalign", 1.0)
        meta_column = Gtk.TreeViewColumn("", meta_renderer, text=1)
        meta_column.set_min_width(110)
        self.font_view.append_column(meta_column)

        self.font_selection = self.font_view.get_selection()
        self.font_selection.set_mode(Gtk.SelectionMode.MULTIPLE)
        self.font_selection.connect("changed", self._on_font_selection_changed)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.add(self.font_view)
        left.pack_start(scroller, True, True, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_margin_start(8)

        right.pack_start(_label("Vista previa"), False, False, 0)
        right.pack_start(_label("Texto de muestra"), False, False, 0)
        self.font_sample_entry = Gtk.Entry()
        self.font_sample_entry.set_text(DEFAULT_SAMPLE)
        self.font_sample_entry.connect("changed", self._on_font_sample_changed)
        right.pack_start(self.font_sample_entry, False, False, 0)

        self.font_preview_event = Gtk.EventBox()
        self.font_preview_event.set_visible_window(True)
        _css_class(self.font_preview_event, "preview-card")
        self.font_preview_event.set_size_request(-1, 220)
        preview_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        preview_inner.set_border_width(18)
        self.font_preview_label = Gtk.Label()
        self.font_preview_label.set_line_wrap(True)
        self.font_preview_label.set_justify(Gtk.Justification.CENTER)
        self.font_preview_label.set_max_width_chars(46)
        preview_inner.pack_start(self.font_preview_label, True, True, 0)
        self.font_preview_event.add(preview_inner)
        right.pack_start(self.font_preview_event, True, True, 0)

        self.font_info_label = _label("")
        self.font_info_label.set_line_wrap(True)
        _css_class(self.font_info_label, "small-label")
        right.pack_start(self.font_info_label, False, False, 0)

        font_buttons = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
        )
        self.font_create_style_button = Gtk.Button(
            label="Crear estilo con esta fuente"
        )
        self.font_create_style_button.connect(
            "clicked", self._on_create_style_with_font
        )
        font_buttons.pack_start(self.font_create_style_button, False, False, 0)

        self.font_add_group_button = Gtk.Button(label="Añadir a grupo…")
        self.font_add_group_button.connect("clicked", self._on_add_to_group)
        font_buttons.pack_start(self.font_add_group_button, False, False, 0)

        self.font_remove_group_button = Gtk.Button(label="Quitar del grupo")
        self.font_remove_group_button.connect(
            "clicked", self._on_remove_from_group
        )
        font_buttons.pack_start(
            self.font_remove_group_button, False, False, 0
        )
        right.pack_start(font_buttons, False, False, 0)

        paned.pack1(left, resize=True, shrink=False)
        paned.pack2(right, resize=True, shrink=False)
        paned.set_position(430)
        outer.pack_start(paned, True, True, 0)

        return outer

    # ------------------------------------------------------------------
    # Pestaña de estilos
    # ------------------------------------------------------------------
    def _build_styles_tab(self) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.set_border_width(10)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_wide_handle(True)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hint = _label("Estilos de ejemplo: edítalos o crea los tuyos.")
        _css_class(hint, "small-label")
        left.pack_start(hint, False, False, 0)

        self.style_store = Gtk.ListStore(str, str, str, str)

        self.style_view = Gtk.TreeView(model=self.style_store)
        self.style_view.set_headers_visible(True)

        name_renderer = Gtk.CellRendererText()
        name_column = Gtk.TreeViewColumn("Estilo", name_renderer, text=0)
        name_column.set_expand(True)
        name_column.set_min_width(150)
        self.style_view.append_column(name_column)

        family_renderer = Gtk.CellRendererText()
        family_column = Gtk.TreeViewColumn(
            "Fuente", family_renderer, text=1
        )
        family_column.set_min_width(105)
        self.style_view.append_column(family_column)

        size_renderer = Gtk.CellRendererText()
        size_column = Gtk.TreeViewColumn("Tamaño", size_renderer, text=2)
        size_column.set_min_width(70)
        self.style_view.append_column(size_column)

        self.style_selection = self.style_view.get_selection()
        self.style_selection.set_mode(Gtk.SelectionMode.SINGLE)
        self.style_selection.connect("changed", self._on_style_selected)

        style_scroller = Gtk.ScrolledWindow()
        style_scroller.set_policy(
            Gtk.PolicyType.AUTOMATIC,
            Gtk.PolicyType.AUTOMATIC,
        )
        style_scroller.add(self.style_view)
        left.pack_start(style_scroller, True, True, 0)

        style_buttons = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
        )
        new_style_button = Gtk.Button(label="Nuevo")
        new_style_button.connect("clicked", self._on_new_style)
        style_buttons.pack_start(new_style_button, False, False, 0)

        duplicate_button = Gtk.Button(label="Duplicar")
        duplicate_button.connect("clicked", self._on_duplicate_style)
        style_buttons.pack_start(duplicate_button, False, False, 0)

        delete_button = Gtk.Button(label="Eliminar")
        delete_button.connect("clicked", self._on_delete_style)
        style_buttons.pack_start(delete_button, False, False, 0)
        left.pack_start(style_buttons, False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_margin_start(8)

        self.editor_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=10,
        )
        grid = Gtk.Grid()
        grid.set_column_spacing(10)
        grid.set_row_spacing(8)
        grid.set_hexpand(True)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_hexpand(True)
        self.name_entry.connect("changed", self._on_field_changed)
        grid.attach(_label("Nombre"), 0, 0, 1, 1)
        grid.attach(self.name_entry, 1, 0, 3, 1)

        self.family_model = Gtk.ListStore(str)
        self.family_combo = Gtk.ComboBox.new_with_model_and_entry(
            self.family_model
        )
        self.family_combo.set_entry_text_column(0)
        self.family_combo.set_hexpand(True)
        family_entry = self.family_combo.get_child()
        family_entry.set_placeholder_text("Escribe o elige una fuente")
        completion = Gtk.EntryCompletion()
        completion.set_model(self.family_model)
        completion.set_text_column(0)
        completion.set_minimum_key_length(1)
        completion.set_match_func(self._family_match)
        family_entry.set_completion(completion)
        family_entry.connect("changed", self._on_field_changed)
        family_entry.connect("changed", self._update_family_warning)
        grid.attach(_label("Fuente"), 0, 1, 1, 1)
        grid.attach(self.family_combo, 1, 1, 3, 1)

        self.family_warning = _label("")
        _css_class(self.family_warning, "dirty-label")
        grid.attach(self.family_warning, 1, 2, 3, 1)

        self.size_spin = Gtk.SpinButton.new_with_range(1, 500, 0.5)
        self.size_spin.set_digits(1)
        self.size_spin.connect("value-changed", self._on_field_changed)
        self.unit_combo = Gtk.ComboBoxText()
        for unit in UNITS:
            self.unit_combo.append_text(unit)
        self.unit_combo.set_active(0)
        self.unit_combo.connect("changed", self._on_field_changed)
        size_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        size_box.pack_start(self.size_spin, False, False, 0)
        size_box.pack_start(self.unit_combo, False, False, 0)
        grid.attach(_label("Tamaño"), 0, 3, 1, 1)
        grid.attach(size_box, 1, 3, 1, 1)

        self.weight_combo = Gtk.ComboBoxText()
        for _, label in WEIGHTS:
            self.weight_combo.append_text(label)
        self.weight_combo.set_active(3)
        self.weight_combo.connect("changed", self._on_field_changed)
        grid.attach(_label("Peso"), 2, 3, 1, 1)
        grid.attach(self.weight_combo, 3, 3, 1, 1)

        self.italic_check = Gtk.CheckButton(label="Cursiva")
        self.italic_check.connect("toggled", self._on_field_changed)
        grid.attach(self.italic_check, 2, 4, 2, 1)

        self.line_spin = Gtk.SpinButton.new_with_range(0.5, 5.0, 0.05)
        self.line_spin.set_digits(2)
        self.line_spin.set_value(1.2)
        self.line_spin.connect("value-changed", self._on_field_changed)
        grid.attach(_label("Interlineado"), 0, 5, 1, 1)
        grid.attach(self.line_spin, 1, 5, 1, 1)

        self.spacing_spin = Gtk.SpinButton.new_with_range(-10, 50, 0.1)
        self.spacing_spin.set_digits(1)
        self.spacing_spin.set_value(0)
        self.spacing_spin.connect("value-changed", self._on_field_changed)
        grid.attach(_label("Espaciado"), 2, 5, 1, 1)
        grid.attach(self.spacing_spin, 3, 5, 1, 1)

        self.color_button = Gtk.ColorButton()
        self.color_button.set_property("use-alpha", True)
        self.color_button.set_rgba(_rgba_from_hex("#111827", 1.0))
        self.color_button.connect("color-set", self._on_field_changed)
        grid.attach(_label("Color"), 0, 6, 1, 1)
        grid.attach(self.color_button, 1, 6, 1, 1)

        self.editor_box.pack_start(grid, False, False, 0)

        self.sample_entry = Gtk.Entry()
        self.sample_entry.set_text(DEFAULT_STYLE_SAMPLE)
        self.sample_entry.connect("changed", self._on_sample_changed)
        self.editor_box.pack_start(_label("Texto de muestra"), False, False, 0)
        self.editor_box.pack_start(self.sample_entry, False, False, 0)

        self.preview_event = Gtk.EventBox()
        self.preview_event.set_visible_window(True)
        _css_class(self.preview_event, "preview-card")
        self.preview_event.set_size_request(-1, 180)
        preview_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        preview_inner.set_border_width(18)
        self.preview_label = Gtk.Label()
        self.preview_label.set_line_wrap(True)
        self.preview_label.set_justify(Gtk.Justification.CENTER)
        self.preview_label.set_max_width_chars(46)
        preview_inner.pack_start(self.preview_label, True, True, 0)
        self.preview_event.add(preview_inner)
        self.editor_box.pack_start(self.preview_event, False, False, 0)

        self.preview_note = _label("")
        _css_class(self.preview_note, "small-label")
        self.editor_box.pack_start(self.preview_note, False, False, 0)

        options_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
        )
        self.dark_check = Gtk.CheckButton(label="Fondo oscuro")
        self.dark_check.set_tooltip_text("Cambia el fondo de la vista previa.")
        self.dark_check.connect("toggled", self._on_dark_toggled)
        options_row.pack_start(self.dark_check, False, False, 0)
        self.update_existing_check = Gtk.CheckButton(
            label="Actualizar textos existentes"
        )
        self.update_existing_check.set_tooltip_text(
            "Al guardar, reaplica el estilo a todos los textos que ya lo usan."
        )
        self.update_existing_check.set_active(True)
        options_row.pack_start(self.update_existing_check, False, False, 0)
        self.editor_box.pack_start(options_row, False, False, 0)

        action_row = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6,
        )
        self.dirty_label = _label("")
        _css_class(self.dirty_label, "dirty-label")
        action_row.pack_start(self.dirty_label, True, True, 0)

        self.save_button = Gtk.Button(label="Guardar")
        self.save_button.connect("clicked", self._on_save_clicked)
        action_row.pack_start(self.save_button, False, False, 0)

        self.update_button = Gtk.Button(label="Actualizar textos")
        self.update_button.set_tooltip_text(
            "Vuelve a aplicar este estilo a todos los textos marcados con él."
        )
        self.update_button.connect("clicked", self._on_update_clicked)
        action_row.pack_start(self.update_button, False, False, 0)

        self.apply_button = Gtk.Button(label="Aplicar a selección")
        _css_class(self.apply_button, "suggested-action")
        self.apply_button.connect("clicked", self._on_apply_clicked)
        action_row.pack_start(self.apply_button, False, False, 0)

        self.action_row = action_row
        editor_scroller = Gtk.ScrolledWindow()
        editor_scroller.set_policy(
            Gtk.PolicyType.NEVER,
            Gtk.PolicyType.AUTOMATIC,
        )
        editor_scroller.add(self.editor_box)
        right.pack_start(editor_scroller, True, True, 0)
        right.pack_start(action_row, False, False, 0)

        paned.pack1(left, resize=True, shrink=False)
        paned.pack2(right, resize=True, shrink=False)
        paned.set_position(420)
        outer.pack_start(paned, True, True, 0)
        return outer

    # ------------------------------------------------------------------
    # Carga y refresco general
    # ------------------------------------------------------------------
    def _refresh_all(self) -> None:
        self._refresh_group_combo()
        self._refresh_font_list()
        self._refresh_family_combo()
        self._refresh_style_list()

        if self.library.styles:
            self._select_style(self.library.styles[0].id)
        else:
            self._clear_editor()

    def _refresh_group_combo(self, select_id: Optional[str] = None) -> None:
        self._group_guard = True
        current = self._current_group_id()
        self.group_combo.remove_all()
        self.group_combo.append_text("Todas las fuentes")
        self._group_ids = [None]
        for group in self.library.font_groups:
            self._group_ids.append(group.id)
            self.group_combo.append_text(f"{group.name} ({len(group.fonts)})")

        target = select_id if select_id is not None else current
        index = 0
        if target:
            try:
                index = self._group_ids.index(target)
            except ValueError:
                index = 0
        self.group_combo.set_active(index)
        self._group_guard = False
        self._update_group_buttons()

    def _current_group_id(self) -> Optional[str]:
        if not hasattr(self, "_group_ids"):
            return None
        active = self.group_combo.get_active()
        if active < 0 or active >= len(self._group_ids):
            return None
        return self._group_ids[active]

    def _current_group(self):
        group_id = self._current_group_id()
        return self.library.find_group(group_id) if group_id else None

    def _update_group_buttons(self) -> None:
        group = self._current_group()
        self.group_rename_button.set_sensitive(group is not None)
        self.group_delete_button.set_sensitive(group is not None)
        self.font_remove_group_button.set_sensitive(group is not None)
        self.font_add_group_button.set_sensitive(bool(self.fonts))

    # ------------------------------------------------------------------
    # Lista y vista previa de fuentes
    # ------------------------------------------------------------------
    def _fonts_for_current_view(self) -> List[FontInfo]:
        group = self._current_group()
        if group is None:
            return list(self.fonts)

        by_name = {normalize(font.family): font for font in self.fonts}
        result: List[FontInfo] = []
        for family in group.fonts:
            font = by_name.get(normalize(family))
            if font is not None:
                result.append(font)
            else:
                result.append(FontInfo(family, installed=False))
        return result

    def _refresh_font_list(self, preserve_family: Optional[str] = None) -> None:
        self._font_loading = True
        query = normalize(self.font_search.get_text().strip())
        fonts = [
            font
            for font in self._fonts_for_current_view()
            if not query or query in normalize(font.family)
        ]
        fonts.sort(
            key=lambda font: (
                not font.installed,
                font.generic,
                normalize(font.family),
            )
        )

        self.font_store.clear()
        for font in fonts:
            if not font.installed:
                meta = "No instalada"
            elif font.generic:
                meta = "Genérica"
            elif font.monospace:
                meta = "Mono"
            else:
                meta = ""
            self.font_store.append([font.family, meta, font.installed])

        self.font_count_label.set_text(
            f"{len(fonts)} fuente{'s' if len(fonts) != 1 else ''}"
        )
        self._font_loading = False

        if preserve_family:
            self._select_font(preserve_family)
        elif len(self.font_store):
            self.font_selection.select_path(Gtk.TreePath.new_first())
            self.font_view.scroll_to_cell(Gtk.TreePath.new_first(), None, False, 0, 0)
        else:
            self.font_preview_label.set_text("No hay fuentes que coincidan.")
            self.font_preview_label.set_attributes(None)
            self.font_info_label.set_text("")

        self._update_group_buttons()

    def _select_font(self, family: str) -> None:
        wanted = normalize(family)
        for row in self.font_store:
            if normalize(row[0]) == wanted:
                path = row.path
                self.font_selection.unselect_all()
                self.font_selection.select_path(path)
                self.font_view.scroll_to_cell(path, None, False, 0, 0)
                return

    def _selected_fonts(self) -> List[FontInfo]:
        selected: List[FontInfo] = []
        for path in self.font_selection.get_selected_rows()[1]:
            row = self.font_store[path]
            font = find_font(row[0], self.fonts)
            if font is None:
                font = FontInfo(row[0], installed=False)
            selected.append(font)
        return selected

    def _preview_font(self, family: str, installed: bool = True) -> None:
        sample = self.font_sample_entry.get_text().strip() or DEFAULT_SAMPLE
        attrs = _pango_attrs(family, 22, 400, False, (0.05, 0.07, 0.1))
        self.font_preview_label.set_text(sample)
        self.font_preview_label.set_attributes(attrs)
        self.font_preview_label.set_opacity(1.0)

        font = find_font(family, self.fonts)
        if font is None:
            details = f"{family} · No instalada"
        else:
            parts = [f"Familia: {font.family}"]
            if font.generic:
                parts.append("genérica")
            if font.monospace:
                parts.append("monoespaciada")
            if not font.installed:
                parts.append("no instalada")
            details = " · ".join(parts)
        self.font_info_label.set_text(details)

    def _on_font_search_changed(self, _entry) -> None:
        self._refresh_font_list()

    def _on_font_selection_changed(self, _selection) -> None:
        if self._font_loading:
            return
        selected = self._selected_fonts()
        if not selected:
            self.font_preview_label.set_text("Selecciona una fuente.")
            self.font_preview_label.set_attributes(None)
            self.font_info_label.set_text("")
            return
        font = selected[0]
        self._preview_font(font.family, font.installed)

    def _on_font_sample_changed(self, _entry) -> None:
        selected = self._selected_fonts()
        if selected:
            self._preview_font(selected[0].family, selected[0].installed)

    def _on_create_style_with_font(self, _button) -> None:
        selected = self._selected_fonts()
        if not selected:
            self._set_status("Selecciona una fuente para crear el estilo.")
            return
        font = selected[0]
        self.notebook.set_current_page(1)
        self._new_style(font_family=font.family)
        self._set_status(
            f"Estilo nuevo con «{font.family}». Ponle nombre y guárdalo."
        )

    # ------------------------------------------------------------------
    # Grupos de fuentes
    # ------------------------------------------------------------------
    def _on_group_changed(self, _combo) -> None:
        if self._group_guard:
            return
        self._refresh_font_list()
        self._update_group_buttons()

    def _on_group_new(self, _button) -> None:
        name = _prompt_text(
            self,
            "Nuevo grupo de fuentes",
            "Nombre del grupo:",
            "Mi grupo",
        )
        if not name:
            return
        group = self.library.add_group(name)
        save_library(self.library)
        self._refresh_group_combo(select_id=group.id)
        self._refresh_font_list()
        self._set_status(f"Grupo «{group.name}» creado.")

    def _on_group_rename(self, _button) -> None:
        group = self._current_group()
        if group is None:
            self._set_status("Selecciona un grupo para renombrarlo.")
            return
        name = _prompt_text(
            self,
            "Renombrar grupo",
            "Nuevo nombre:",
            group.name,
        )
        if not name:
            return
        self.library.rename_group(group.id, name)
        save_library(self.library)
        self._refresh_group_combo(select_id=group.id)
        self._refresh_font_list()
        self._set_status("Grupo renombrado.")

    def _on_group_delete(self, _button) -> None:
        group = self._current_group()
        if group is None:
            return
        if not _confirm(
            self,
            "Eliminar grupo",
            f"¿Eliminar «{group.name}»? Las fuentes seguirán instaladas.",
            destructive=True,
        ):
            return
        self.library.delete_group(group.id)
        save_library(self.library)
        self._refresh_group_combo(select_id=None)
        self._refresh_font_list()
        self._set_status("Grupo eliminado.")

    def _choose_group(self) -> Optional[str]:
        groups = self.library.font_groups
        if not groups:
            return None

        dialog = Gtk.Dialog(
            title="Añadir fuentes a un grupo",
            transient_for=self,
            modal=True,
        )
        dialog.add_buttons(
            "Cancelar",
            Gtk.ResponseType.CANCEL,
            "Añadir",
            Gtk.ResponseType.OK,
        )
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        box.pack_start(_label("Grupo de destino:"), False, False, 0)

        combo = Gtk.ComboBoxText()
        ordered_ids: List[str] = []

        def fill_combo(select_id: Optional[str] = None) -> None:
            combo.remove_all()
            ordered_ids.clear()
            for group in self.library.font_groups:
                ordered_ids.append(group.id)
                combo.append_text(group.name)
            if not ordered_ids:
                return
            index = 0
            if select_id and select_id in ordered_ids:
                index = ordered_ids.index(select_id)
            combo.set_active(index)

        fill_combo(self._current_group_id())
        box.pack_start(combo, False, False, 0)

        new_button = Gtk.Button(label="Nuevo grupo…")
        box.pack_start(new_button, False, False, 0)

        def on_new(_button) -> None:
            name = _prompt_text(
                dialog,
                "Nuevo grupo de fuentes",
                "Nombre del grupo:",
                "Mi grupo",
            )
            if not name:
                return
            group = self.library.add_group(name)
            save_library(self.library)
            fill_combo(group.id)
            self._refresh_group_combo(select_id=group.id)

        new_button.connect("clicked", on_new)
        dialog.show_all()
        response = dialog.run()
        group_id = None
        if response == Gtk.ResponseType.OK:
            active = combo.get_active()
            if 0 <= active < len(ordered_ids):
                group_id = ordered_ids[active]
        dialog.destroy()
        return group_id

    def _on_add_to_group(self, _button) -> None:
        selected = [font.family for font in self._selected_fonts() if font.installed]
        if not selected:
            self._set_status("Selecciona al menos una fuente instalada.")
            return

        if not self.library.font_groups:
            name = _prompt_text(
                self,
                "Nuevo grupo de fuentes",
                "Todavía no hay grupos. Nombre del primero:",
                "Mis fuentes",
            )
            if not name:
                return
            group = self.library.add_group(name)
            save_library(self.library)
            self._refresh_group_combo(select_id=group.id)
        else:
            group_id = self._choose_group()
            if not group_id:
                return
            group = self.library.find_group(group_id)
            if group is None:
                return

        added = self.library.add_fonts_to_group(group.id, selected)
        save_library(self.library)
        self._refresh_group_combo(select_id=group.id)
        self._refresh_font_list()
        self._set_status(
            f"{added} fuente{'s' if added != 1 else ''} añadida"
            f"{'s' if added != 1 else ''} a «{group.name}»."
        )

    def _on_remove_from_group(self, _button) -> None:
        group = self._current_group()
        if group is None:
            self._set_status("Selecciona un grupo para quitar fuentes.")
            return
        selected = [font.family for font in self._selected_fonts()]
        if not selected:
            self._set_status("Selecciona al menos una fuente.")
            return
        removed = self.library.remove_fonts_from_group(group.id, selected)
        save_library(self.library)
        self._refresh_group_combo(select_id=group.id)
        self._refresh_font_list()
        self._set_status(
            f"{removed} fuente{'s' if removed != 1 else ''} quitada"
            f"{'s' if removed != 1 else ''} de «{group.name}»."
        )

    # ------------------------------------------------------------------
    # Importación y refresco de fuentes
    # ------------------------------------------------------------------
    def _on_refresh_fonts(self, _button) -> None:
        selected = self._selected_fonts()
        current = selected[0].family if selected else None
        clear_cache()
        self.fonts = list_fonts(refresh=True)
        self._refresh_family_combo()
        self._refresh_group_combo()
        self._refresh_font_list(preserve_family=current)
        self._set_status(f"Lista actualizada: {len(self.fonts)} fuentes.")

    def _on_import_font(self, _button) -> None:
        chooser = Gtk.FileChooserDialog(
            title="Importar fuente",
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        chooser.add_buttons(
            "Cancelar",
            Gtk.ResponseType.CANCEL,
            "Importar",
            Gtk.ResponseType.OK,
        )
        chooser.set_current_folder(str(Path.home()))

        font_filter = Gtk.FileFilter()
        font_filter.set_name("Fuentes (*.ttf, *.otf, *.ttc)")
        for pattern in ("*.ttf", "*.otf", "*.ttc", "*.TTF", "*.OTF", "*.TTC"):
            font_filter.add_pattern(pattern)
        chooser.add_filter(font_filter)

        all_filter = Gtk.FileFilter()
        all_filter.set_name("Todos los archivos")
        all_filter.add_pattern("*")
        chooser.add_filter(all_filter)

        response = chooser.run()
        filename = chooser.get_filename()
        chooser.destroy()
        if response != Gtk.ResponseType.OK or not filename:
            return

        source = Path(filename)
        try:
            try:
                result = import_font_file(source)
            except FileExistsError:
                if not _confirm(
                    self,
                    "La fuente ya existe",
                    f"Ya hay una fuente llamada {source.name} en la carpeta "
                    "de fuentes. ¿Quieres reemplazarla?",
                ):
                    return
                result = import_font_file(source, overwrite=True)
        except Exception as error:
            _message(
                self,
                "No se pudo importar la fuente",
                str(error),
                Gtk.MessageType.ERROR,
            )
            return

        self.fonts = list_fonts(refresh=True)
        self._refresh_family_combo()
        self._refresh_group_combo()
        # Mostrar «Todas las fuentes» para que la fuente recién importada sea
        # visible aunque el grupo activo no la contuviera.
        self.group_combo.set_active(0)
        self._refresh_font_list(preserve_family=result.family)

        message = (
            f"Fuente importada: {result.family}. "
            f"Copiada a {result.destination.parent}."
        )
        if not result.font_visible:
            message += (
                " Se copió a la carpeta de fuentes; si no aparece en la "
                "lista, reinicia Inkscape."
            )
        self._set_status(message)

    # ------------------------------------------------------------------
    # Estilos
    # ------------------------------------------------------------------
    def _family_match(self, _completion, key, tree_iter, _user_data=None) -> bool:
        value = self.family_model[tree_iter][0]
        return normalize(key) in normalize(value)

    def _refresh_family_combo(self) -> None:
        if not hasattr(self, "family_combo"):
            return
        was_loading = self._loading
        self._loading = True
        current = self.family_combo.get_child().get_text()
        self.family_model.clear()
        for font in sorted(self.fonts, key=lambda item: normalize(item.family)):
            self.family_model.append([font.family])
        if current:
            self.family_combo.get_child().set_text(current)
        self._loading = was_loading

    def _set_family(self, family: str) -> None:
        self.family_combo.get_child().set_text(family or "sans-serif")

    def _get_family(self) -> str:
        return self.family_combo.get_child().get_text().strip()

    def _update_family_warning(self, *_args) -> None:
        if self._loading or not self.current_style_id:
            self.family_warning.set_text("")
            return
        family = self._get_family()
        if not family:
            self.family_warning.set_text("Escribe o elige una fuente.")
            return
        font = find_font(family, self.fonts)
        if font is None or not font.installed:
            self.family_warning.set_text(
                "Esta fuente no está instalada; Inkscape usará una sustitución."
            )
        else:
            self.family_warning.set_text("")

    def _refresh_style_list(self, select_id: Optional[str] = None) -> None:
        self._style_loading = True
        self.style_store.clear()
        for style in sorted(self.library.styles, key=lambda s: normalize(s.name)):
            self.style_store.append(
                [style.name, style.font_family, style.size_label(), style.id]
            )
        self._style_loading = False

        if select_id:
            self._select_style(select_id)
        elif self.library.styles and self.current_style_id is None:
            self._select_style(self.library.styles[0].id)

    def _select_style(self, style_id: str) -> None:
        for row in self.style_store:
            if row[3] == style_id:
                self.style_selection.select_iter(row.iter)
                self.style_view.scroll_to_cell(row.path, None, False, 0, 0)
                return

    def _selected_style_id(self) -> Optional[str]:
        model, tree_iter = self.style_selection.get_selected()
        if tree_iter is None:
            return None
        return model[tree_iter][3]

    def _load_style(self, style: TextStyle, is_new: bool = False) -> None:
        self._loading = True
        self.current_style_id = style.id
        self.current_is_new = is_new
        self.name_entry.set_text(style.name)
        self._set_family(style.font_family)
        self.size_spin.set_value(style.font_size)
        try:
            self.unit_combo.set_active(UNITS.index(style.unit))
        except ValueError:
            self.unit_combo.set_active(0)
        self._set_weight(style.font_weight)
        self.italic_check.set_active(style.font_style == "italic")
        self.line_spin.set_value(style.line_height)
        self.spacing_spin.set_value(style.letter_spacing)
        self.color_button.set_rgba(
            _rgba_from_hex(style.fill, style.fill_opacity)
        )
        self.editor_box.set_sensitive(True)
        self.action_row.set_sensitive(True)
        self._loading = False
        self.dirty = bool(is_new)
        self._update_dirty_label()
        self._update_family_warning()
        self._update_style_preview()

    def _load_style_by_id(self, style_id: str) -> None:
        style = self.library.find_style(style_id)
        if style is not None:
            self._load_style(style)

    def _clear_editor(self) -> None:
        self._loading = True
        self.current_style_id = None
        self.current_is_new = False
        self.name_entry.set_text("")
        self._set_family("sans-serif")
        self.size_spin.set_value(32)
        self.unit_combo.set_active(0)
        self._set_weight(400)
        self.italic_check.set_active(False)
        self.line_spin.set_value(1.2)
        self.spacing_spin.set_value(0)
        self.color_button.set_rgba(_rgba_from_hex("#111827", 1.0))
        self.editor_box.set_sensitive(False)
        self.action_row.set_sensitive(False)
        self._loading = False
        self.dirty = False
        self._update_dirty_label()
        self.family_warning.set_text("")
        self.preview_label.set_text("Selecciona o crea un estilo.")
        self.preview_label.set_attributes(None)
        self.preview_label.set_opacity(0.6)
        self.preview_note.set_text("")

    def _set_weight(self, weight: int) -> None:
        values = [value for value, _ in WEIGHTS]
        try:
            index = values.index(int(weight))
        except ValueError:
            index = values.index(400)
        self.weight_combo.set_active(index)

    def _get_weight(self) -> int:
        active = self.weight_combo.get_active()
        if active < 0 or active >= len(WEIGHTS):
            return 400
        return WEIGHTS[active][0]

    def _collect_style(self) -> Optional[TextStyle]:
        name = self.name_entry.get_text().strip() or "Nuevo estilo"
        family = self._get_family()
        if not family:
            _message(
                self,
                "Falta la fuente",
                "Escribe o elige una fuente para el estilo.",
                Gtk.MessageType.WARNING,
            )
            return None

        rgba = self.color_button.get_rgba()
        fill, opacity = _rgba_to_hex(rgba)
        style = TextStyle(
            id=self.current_style_id or new_id("sty"),
            name=name,
            font_family=family,
            font_size=float(self.size_spin.get_value()),
            unit=self.unit_combo.get_active_text() or "px",
            font_weight=self._get_weight(),
            font_style="italic" if self.italic_check.get_active() else "normal",
            line_height=float(self.line_spin.get_value()),
            letter_spacing=float(self.spacing_spin.get_value()),
            fill=fill,
            fill_opacity=opacity,
        )
        return style

    def _validate_style(self, style: TextStyle) -> bool:
        font = find_font(style.font_family, self.fonts)
        if font is None or not font.installed:
            return _confirm(
                self,
                "Fuente no instalada",
                f"«{style.font_family}» no aparece como fuente instalada. "
                "Inkscape podría sustituirla. ¿Guardar el estilo igualmente?",
            )
        return True

    def _save_current(
        self,
        update_existing: Optional[bool] = None,
        show_status: bool = True,
    ) -> Optional[TextStyle]:
        if self.current_style_id is None and not self.current_is_new:
            return None
        style = self._collect_style()
        if style is None:
            return None
        if not self._validate_style(style):
            return None

        self.library.upsert_style(style)
        save_library(self.library)
        self.current_style_id = style.id
        self.current_is_new = False
        self.dirty = False
        self.name_entry.set_text(style.name)
        self._refresh_style_list(select_id=style.id)
        self._update_dirty_label()
        self._update_family_warning()
        self._update_style_preview()

        if update_existing is None:
            update_existing = self.update_existing_check.get_active()
        if update_existing:
            count = self.update_callback(style)
            if show_status:
                if count:
                    self._set_status(
                        f"Estilo guardado. Se actualizaron {count} texto"
                        f"{'s' if count != 1 else ''}."
                    )
                else:
                    self._set_status("Estilo guardado.")
        elif show_status:
            self._set_status("Estilo guardado.")
        return style

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        dialog = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text="Hay cambios sin guardar",
            secondary_text="¿Quieres guardar el estilo antes de continuar?",
        )
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialog.add_button("Descartar", Gtk.ResponseType.NO)
        dialog.add_button("Guardar", Gtk.ResponseType.YES)
        dialog.set_default_response(Gtk.ResponseType.YES)
        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.YES:
            return bool(self._save_current(show_status=False))
        if response == Gtk.ResponseType.NO:
            self.dirty = False
            self._update_dirty_label()
            return True
        return False

    def _on_style_selected(self, _selection) -> None:
        if self._style_loading:
            return
        style_id = self._selected_style_id()
        if style_id is None:
            return
        if style_id == self.current_style_id and not self.current_is_new:
            return
        if not self._confirm_discard():
            if self.current_style_id and not self.current_is_new:
                self._refresh_style_list(select_id=self.current_style_id)
            else:
                self._style_loading = True
                self.style_selection.unselect_all()
                self._style_loading = False
            return
        self._load_style_by_id(style_id)

    def _on_new_style(self, _button) -> None:
        selected = self._selected_fonts()
        family = selected[0].family if selected else "sans-serif"
        self._new_style(font_family=family)

    def _new_style(self, font_family: Optional[str] = None) -> None:
        if not self._confirm_discard():
            return
        family = font_family or self._get_family() or "sans-serif"
        name = self.library.unique_style_name("Nuevo estilo")
        style = TextStyle.create(name, family)
        self._style_loading = True
        self.style_selection.unselect_all()
        self._style_loading = False
        self._load_style(style, is_new=True)
        self.notebook.set_current_page(1)
        self.name_entry.grab_focus()
        self.name_entry.select_region(0, -1)
        self._set_status("Nuevo estilo sin guardar.")

    def _on_duplicate_style(self, _button) -> None:
        if not self.current_style_id:
            self._set_status("Selecciona un estilo para duplicarlo.")
            return
        if not self._confirm_discard():
            return
        if self.current_is_new:
            style = self._collect_style()
        else:
            style = self.library.find_style(self.current_style_id)
        if style is None:
            return
        duplicate = self.library.dup_style(style)
        self._style_loading = True
        self.style_selection.unselect_all()
        self._style_loading = False
        self._load_style(duplicate, is_new=True)
        self._set_status("Copia sin guardar. Cambia el nombre y guarda.")

    def _on_delete_style(self, _button) -> None:
        if not self.current_style_id:
            return
        if self.current_is_new:
            self.current_style_id = None
            self.current_is_new = False
            self.dirty = False
            self._style_loading = True
            self.style_selection.unselect_all()
            self._style_loading = False
            self._clear_editor()
            self._set_status("Estilo nuevo descartado.")
            return
        style = self.library.find_style(self.current_style_id)
        if style is None:
            return
        if not _confirm(
            self,
            "Eliminar estilo",
            f"¿Eliminar «{style.name}»? Los textos que ya lo usan "
            "conservarán el formato actual.",
            destructive=True,
        ):
            return
        self.library.delete_style(style.id)
        save_library(self.library)
        self.current_style_id = None
        self.current_is_new = False
        self.dirty = False
        if self.library.styles:
            self._refresh_style_list(select_id=self.library.styles[0].id)
        else:
            self._refresh_style_list()
            self._clear_editor()
        self._set_status("Estilo eliminado.")

    def _on_save_clicked(self, _button) -> None:
        self._save_current()

    def _on_update_clicked(self, _button) -> None:
        self._save_current(update_existing=True)

    def _on_apply_clicked(self, _button) -> None:
        if not self.has_selection_callback():
            _message(
                self,
                "No hay texto seleccionado",
                "Selecciona uno o más objetos de texto en el lienzo y vuelve "
                "a intentarlo.",
                Gtk.MessageType.WARNING,
            )
            return
        style = self._save_current(update_existing=False, show_status=False)
        if style is None:
            return
        count = self.apply_callback(style)
        if count == 0:
            _message(
                self,
                "No se encontró texto",
                "La selección no contiene objetos de texto compatibles.",
                Gtk.MessageType.WARNING,
            )
            return
        self._set_status(
            f"Estilo aplicado a {count} texto{'s' if count != 1 else ''}."
        )
        self.response(Gtk.ResponseType.OK)

    def _on_field_changed(self, *_args) -> None:
        if self._loading:
            return
        self.dirty = True
        self._update_dirty_label()
        self._update_style_preview()

    def _on_sample_changed(self, _entry) -> None:
        if self._loading:
            return
        self._update_style_preview()

    def _on_dark_toggled(self, _button) -> None:
        self._update_style_preview()

    def _update_dirty_label(self) -> None:
        self.dirty_label.set_text("● Cambios sin guardar" if self.dirty else "")

    def _update_style_preview(self) -> None:
        if self.current_style_id is None and not self.current_is_new:
            return
        family = self._get_family() or "sans-serif"
        size = float(self.size_spin.get_value())
        unit = self.unit_combo.get_active_text() or "px"
        weight = self._get_weight()
        italic = self.italic_check.get_active()
        spacing = float(self.spacing_spin.get_value())
        rgba = self.color_button.get_rgba()

        preview_points = _size_to_points(size, unit)
        reduced = preview_points > 48.0
        if reduced:
            preview_points = 48.0
        attrs = _pango_attrs(
            family,
            preview_points,
            weight,
            italic,
            (rgba.red, rgba.green, rgba.blue),
            spacing,
        )
        sample = self.sample_entry.get_text().strip() or DEFAULT_STYLE_SAMPLE
        self.preview_label.set_text(sample)
        self.preview_note.set_text(
            "Vista previa reducida para que quepa en la tarjeta."
            if reduced
            else ""
        )
        self.preview_label.set_attributes(attrs)
        self.preview_label.set_opacity(rgba.alpha)

        context = self.preview_event.get_style_context()
        if self.dark_check.get_active():
            context.remove_class("preview-card")
            context.add_class("preview-card-dark")
        else:
            context.remove_class("preview-card-dark")
            context.add_class("preview-card")

    # ------------------------------------------------------------------
    # Estado y cierre
    # ------------------------------------------------------------------
    def _set_status(self, message: str) -> None:
        self.status_label.set_text(message or "")

    def _on_close_clicked(self, _button) -> None:
        if not self._confirm_discard():
            return
        self.response(Gtk.ResponseType.CLOSE)

    def _on_delete_event(self, *_args) -> bool:
        self._on_close_clicked(None)
        return True

    def _smoke_close(self) -> bool:
        self.response(Gtk.ResponseType.CLOSE)
        return False

    def _smoke_apply(self) -> bool:
        self._on_apply_clicked(None)
        return False
