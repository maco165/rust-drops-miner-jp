"""
The look of the window: its colours, its fonts, and the styles of the widgets.

Every widget lies on a surface, and its style has the name of that surface in it: "Muted.Kick.TLabel" is a quiet
text on the card for Kick. The images of the round shapes stay the same when the colours change, and only get painted
over, so that nothing has to be created again.
"""
from __future__ import annotations

import sys
import ctypes
import tkinter as tk
from tkinter import ttk
from tkinter.font import Font, families, nametofont
from typing import Any, Union, Tuple, TYPE_CHECKING

from PIL.ImageTk import PhotoImage

import shapes

if TYPE_CHECKING:
    from collections import abc
    from PIL.Image import Image


# a colour, or some of it on top of another one - that's the surface, unless it's in there too
Paint = Union[str, Tuple[str, float], Tuple[str, float, str]]

DARK = {
    "plate": "#15181a", "raised": "#1e2225", "sunken": "#0e1011", "ink": "#e6e9eb", "muted": "#a3adb5",
    "rust": "#f0763c", "on_rust": "#1c0c04", "focus": "#86b6f2", "twitch": "#a970ff",
    "kick": "#53fc18", "on_kick": "#0e1011", "good": "#5fd3a6", "bad": "#ff93ab",
}
LIGHT = {
    "plate": "#f2f4f5", "raised": "#ffffff", "sunken": "#e4e8eb", "ink": "#1a1f23", "muted": "#4a545c",
    "rust": "#a83a0c", "on_rust": "#ffffff", "focus": "#1d4f91", "twitch": "#772ce8",
    "kick": "#157a08", "on_kick": "#ffffff", "good": "#0b6649", "bad": "#9c1b3d",
}
SURFACES: dict[str, Paint] = {
    "Plate": "plate", "Raised": "raised", "Twitch": ("twitch", 0.14, "raised"), "Kick": ("kick", 0.09, "raised")
}
CARDS = {"Raised": 16, "Twitch": 20, "Kick": 20}  # how round they are
# usual, with the mouse on it, pressed, and the text
KINDS: dict[str, tuple[Paint, Paint, Paint, Paint]] = {
    "Soft": (("ink", 0.11), ("ink", 0.18), ("ink", 0.25), "ink"),
    "Primary": ("ink", ("ink", 0.87), ("ink", 0.75), "plate"),
    "Kick": ("kick", ("kick", 0.92), ("kick", 0.8), "on_kick"),
    "Nav": (("ink", 0), ("ink", 0.08), ("ink", 0.16), "ink"),
    "Round": ("raised", ("ink", 0.12, "raised"), ("ink", 0.2, "raised"), "ink"),
}
DISABLED: Paint = ("ink", 0.06)
DISABLED_TEXT: Paint = ("ink", 0.4)
FIELD: Paint = ("ink", 0.1)
# the first one is the font of the design, and comes with Windows 11
FAMILIES = "Noto Sans JP", "Yu Gothic UI", "Noto Sans CJK JP", "Hiragino Sans"
FONTS = {
    "text": ("Medium", 14), "strong": ("bold", 14), "small": ("Medium", 13), "section": ("Black", 16),
    "heading": ("Black", 18), "title": ("bold", 24), "time": ("Black", 76), "link": ("Medium", 14),
}
THEME = "rust"
ICON_SIZE = 20
TIP_DELAY = 500  # ms


def blend(color: str, share: float, behind: str) -> str:
    return '#' + ''.join(
        f"{round(int(color[i:i + 2], 16) * share + int(behind[i:i + 2], 16) * (1 - share)):02x}" for i in (1, 3, 5)
    )


def get_look(widget: tk.Misc) -> Look:
    """There's one for each application."""
    root = widget._root()
    if not hasattr(root, "_look"):
        root._look = Look(root)
    return root._look


class Look:
    def __init__(self, root: tk.Tk, *, dark: bool = True) -> None:
        root._look = self
        self._root = root
        self.dark = dark
        self.colors = DARK if dark else LIGHT
        self.style = style = ttk.Style(root)
        # what has to be done again whenever the colours change
        self._images: dict[tuple, tuple[PhotoImage, abc.Callable[[], Image]]] = {}
        self._painters: list[abc.Callable[[], None]] = []
        self._buttons: set[str] = set()
        self.fonts = self._make_fonts()
        style.theme_create(THEME, "default")
        style.theme_use(THEME)
        self._make_styles()
        # the ring around a button is for those who use the keyboard, and pressing it with the mouse would leave one
        for name in ("TButton", "TCheckbutton"):
            root.bind_class(name, "<ButtonPress-1>", self._drop_focus, True)

    @staticmethod
    def _drop_focus(event: tk.Event[ttk.Widget]) -> None:
        event.widget.winfo_toplevel().focus_set()

    # the colours

    def mix(self, paint: Paint, surface: str) -> str:
        if isinstance(paint, str):
            return self.colors[paint]
        name, share, *behind = paint
        return blend(
            self.colors[name], share, self.colors[behind[0]] if behind else self.mix(SURFACES[surface], surface)
        )

    def apply(self, dark: bool) -> None:
        self.dark = dark
        self.colors = DARK if dark else LIGHT
        for photo, draw in self._images.values():
            photo.paste(draw())
        for paint in self._painters:
            paint()
        # this tells all of the widgets about it, and not only the ones that come with styles
        self.style.theme_use(THEME)

    def _paint(self, painter: abc.Callable[[], None]) -> None:
        self._painters.append(painter)
        painter()

    # the images

    def _image(self, key: tuple, draw: abc.Callable[[], Image]) -> PhotoImage:
        if key not in self._images:
            self._images[key] = PhotoImage(draw(), master=self._root), draw
        return self._images[key][0]

    def icon(self, name: str, paint: Paint = "ink", surface: str = "Plate", size: int = ICON_SIZE) -> PhotoImage:
        if isinstance(paint, str):
            # it's the same one everywhere
            surface = "Plate"
        return self._image(
            ("icon", name, paint, surface, size), lambda: shapes.draw_icon(name, size, self.mix(paint, surface))
        )

    def round(
        self, width: int, height: int, radius: float, paint: Paint, surface: str, *, ring: bool = False,
        clear: bool = False,
    ) -> PhotoImage:
        return self._image(("round", width, height, radius, paint, surface, ring, clear), lambda: shapes.draw_round(
            width, height, radius, self.mix(paint, surface),
            None if clear else self.mix(SURFACES[surface], surface), self.colors["focus"] if ring else None,
        ))

    def tile(self, width: int, height: int, icon: str, paint: Paint) -> PhotoImage:
        """Takes the place of a picture."""

        def draw() -> Image:
            image = shapes.draw_round(width, height, 12, self.mix(("ink", 0.08), "Raised"), self.colors["raised"])
            size = width // 2 - 8
            sign = shapes.draw_icon(icon, size, self.mix(paint, "Raised"))
            image.paste(sign, ((width - size) // 2, (height - size) // 2), sign)
            return image

        return self._image(("tile", width, height, icon, paint), draw)

    def logo(self, size: int) -> PhotoImage:
        return self._image(("logo", size), lambda: shapes.draw_logo(
            size, "active", self.colors["rust"], self.colors["on_rust"], self.colors["raised"]
        ))

    # the fonts

    def _make_fonts(self) -> dict[str, Font]:
        known = set(families(self._root))
        family = next((name for name in FAMILIES if name in known), nametofont("TkDefaultFont").actual("family"))
        fonts: dict[str, Font] = {}
        for name, (weight, size) in FONTS.items():
            special = f"{family} {weight}"
            if special in known:
                options: dict[str, Any] = {"family": special, "weight": "normal"}
            else:
                options = {"family": family, "weight": "normal" if weight == "Medium" else "bold"}
            fonts[name] = Font(self._root, size=-size, underline=name == "link", **options)
        for name in ("TkDefaultFont", "TkTextFont"):
            nametofont(name, self._root).config(**{
                key: fonts["text"].cget(key) for key in ("family", "size", "weight")
            })
        return fonts

    # the styles

    def _make_styles(self) -> None:
        self._paint(self._paint_common)
        for surface in SURFACES:
            self._make_scrollbar(surface)
            self._make_checks(surface)
            if surface in CARDS:
                self._make_card(surface)
        for surface in ("Plate", "Raised"):
            self._make_fields(surface)
        # for those that don't ask for anything else
        self.style.layout("TButton", self.style.layout(self.button_style("Soft", 36, "Plate")))
        self.style.configure("TButton", padding=(18, 0))
        self._paint(lambda: self._paint_button("TButton", "Soft", "Plate"))

    def _paint_common(self) -> None:
        colors, style, root = self.colors, self.style, self._root
        style.configure(
            '.', background=colors["plate"], foreground=colors["ink"], font="TkDefaultFont", borderwidth=0,
            focuscolor=colors["focus"], insertcolor=colors["ink"], insertwidth=1,
            selectbackground=blend(colors["focus"], 0.45, colors["plate"]), selectforeground=colors["ink"],
        )
        for surface, paint in SURFACES.items():
            background = self.mix(paint, surface)
            style.configure(f"{surface}.TFrame", background=background)
            for role, color in (
                ('', "ink"), ("Muted.", "muted"), ("Good.", "good"), ("Bad.", "bad"), ("Rust.", "rust"),
                ("Link.", "focus"), ("Twitch.", "twitch"), ("Kick.", "kick"),
            ):
                style.configure(f"{role}{surface}.TLabel", background=background, foreground=colors[color])
        style.configure("Link.TLabel", font=self.fonts["link"], foreground=colors["focus"])
        root.configure(background=colors["plate"])
        # these aren't a part of the styles, and only what's created later on gets to know about them
        for pattern, color in (
            ("*Toplevel.background", colors["plate"]),
            ("*TCombobox*Listbox.background", colors["raised"]),
            ("*TCombobox*Listbox.foreground", colors["ink"]),
            ("*TCombobox*Listbox.selectBackground", colors["ink"]),
            ("*TCombobox*Listbox.selectForeground", colors["plate"]),
        ):
            root.option_add(pattern, color)
        root.option_add("*TCombobox*Listbox.font", "TkDefaultFont")
        self._paint_lists(root)

    def _paint_lists(self, widget: tk.Misc) -> None:
        """The lists that boxes open, if they were open before"""
        for child in widget.winfo_children():
            self._paint_lists(child)
            if child.winfo_class() == "TCombobox" and widget.tk.call("winfo", "exists", f"{child}.popdown.f.l"):
                widget.tk.call(
                    f"{child}.popdown.f.l", "configure", "-background", self.colors["raised"],
                    "-foreground", self.colors["ink"], "-selectbackground", self.colors["ink"],
                    "-selectforeground", self.colors["plate"],
                )

    def _make_element(
        self, name: str, normal: PhotoImage, *states: tuple[Any, ...], border: tuple[int, int], **options: Any
    ) -> str:
        # without that, there'd be as much space inside of it as the round parts take
        options.setdefault("padding", 0)
        self.style.element_create(name, "image", normal, *states, border=border, sticky="nsew", **options)
        return name

    def _make_card(self, surface: str) -> None:
        """Whatever is around it has the colour of the window."""
        radius = CARDS[surface]
        size = radius * 2 + 64
        image = self._image(("card", surface), lambda: shapes.draw_round(
            size, size, radius, self.mix(SURFACES[surface], surface), self.colors["plate"]
        ))
        self._make_element(f"{surface}.card", image, border=(radius, radius), width=radius * 2, height=radius * 2)
        self.style.layout(f"Card.{surface}.TFrame", [(f"{surface}.card", {"sticky": "nsew"})])

    def _make_scrollbar(self, surface: str) -> None:
        name = f"{surface}.Vertical.TScrollbar"
        thumb = self._make_element(
            f"{surface}.thumb", self.round(6, 24, 3, ("ink", 0.25), surface),
            ("pressed", self.round(6, 24, 3, ("ink", 0.55), surface)),
            ("active", self.round(6, 24, 3, ("ink", 0.4), surface)), border=(0, 8),
        )
        self.style.layout(name, [
            ("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [(thumb, {"expand": True, "sticky": "nsew"})]})
        ])
        self._paint(lambda: self.style.configure(
            name, troughcolor=self.mix(SURFACES[surface], surface), background=self.mix(SURFACES[surface], surface),
            troughrelief="flat",
        ))

    def _make_checks(self, surface: str) -> None:
        style = self.style
        # a box in front of the text
        box = self._make_element(
            f"{surface}.box", self._check_image(surface, False),
            ("selected", "focus", self._check_image(surface, True, True)), ("focus", self._check_image(surface, False, True)),
            ("selected", self._check_image(surface, True)), border=(0, 0),
        )
        name = f"{surface}.TCheckbutton"
        style.layout(name, [("Checkbutton.padding", {"sticky": "nsew", "children": [
            (box, {"side": "left", "sticky": ''}), ("Checkbutton.label", {"side": "left", "sticky": "nsew"}),
        ]})])
        # a switch behind it
        switch = self._make_element(
            f"{surface}.switch", self._switch_image(surface, False),
            ("selected", "focus", self._switch_image(surface, True, True)), ("focus", self._switch_image(surface, False, True)),
            ("selected", self._switch_image(surface, True)), border=(0, 0),
        )
        style.layout(f"Switch.{name}", [("Checkbutton.padding", {"sticky": "nsew", "children": [
            (switch, {"side": "right", "sticky": ''}), ("Checkbutton.label", {"side": "left", "sticky": "nsew"}),
        ]})])

        def paint() -> None:
            background = self.mix(SURFACES[surface], surface)
            for option in (name, f"Switch.{name}"):
                style.configure(option, background=background, padding=0)
                style.map(option, background=[], foreground=[("disabled", self.mix(DISABLED_TEXT, surface))])

        self._paint(paint)
        if surface == "Plate":
            style.layout("TCheckbutton", style.layout(name))

    def _check_image(self, surface: str, checked: bool, focused: bool = False) -> PhotoImage:
        def draw() -> Image:
            behind = self.mix(SURFACES[surface], surface)
            # the gap to the text is a part of it
            image = shapes.draw_round(26, 18, 0, behind, behind)
            edge = self.colors["focus" if focused else "ink" if checked else "muted"]
            box = shapes.draw_round(18, 18, 4, edge, behind)
            width = 2 if focused else 1
            inside = 18 - 2 * width
            box.paste(shapes.draw_round(
                inside, inside, 4 - width, self.colors["ink"] if checked else behind, edge
            ), (width, width))
            if checked:
                mark = shapes.draw_icon("check", 18, self.colors["plate"])
                box.paste(mark, mask=mark)
            image.paste(box)
            return image

        return self._image(("check", surface, checked, focused), draw)

    def _switch_image(self, surface: str, on: bool, focused: bool = False) -> PhotoImage:
        def draw() -> Image:
            behind = self.mix(SURFACES[surface], surface)
            color = self.colors["ink"] if on else self.mix(("ink", 0.2), surface)
            image = shapes.draw_round(40, 22, 11, color, behind, self.colors["focus"] if focused else None)
            knob = shapes.draw_round(14, 14, 7, self.colors["plate" if on else "ink"], color)
            image.paste(knob, (22 if on else 4, 4))
            return image

        return self._image(("switch", surface, on, focused), draw)

    def _make_fields(self, surface: str) -> None:
        field = self._make_element(
            f"{surface}.field", self.round(80, 40, 20, FIELD, surface),
            ("disabled", self.round(80, 40, 20, DISABLED, surface)),
            ("focus", self.round(80, 40, 20, FIELD, surface, ring=True)), border=(20, 19), width=40,
        )
        arrow = self._make_element(
            f"{surface}.arrow", self.icon("down", "ink", surface),
            ("disabled", self.icon("down", DISABLED_TEXT, surface)), border=(0, 0),
        )
        style, entry, box = self.style, f"{surface}.TEntry", f"{surface}.TCombobox"
        style.layout(entry, [(field, {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})
        ]})])
        style.layout(box, [(field, {"sticky": "nsew", "children": [
            ("Combobox.padding", {"sticky": "nsew", "children": [
                (arrow, {"side": "right", "sticky": ''}), ("Combobox.textarea", {"sticky": "nsew"}),
            ]})
        ]})])

        def paint() -> None:
            colors, text = self.colors, self.mix(DISABLED_TEXT, surface)
            for name in (entry, box):
                style.configure(name, background=self.mix(SURFACES[surface], surface), foreground=colors["ink"])
                style.map(name, foreground=[("disabled", text)], background=[], fieldbackground=[])
            style.configure(entry, padding=(16, 9))
            style.configure(f"Hint.{surface}.TLabel", background=self.mix(FIELD, surface), foreground=colors["muted"])
            style.configure(box, padding=(16, 9, 10, 9))
            # what's chosen isn't text that's about to be copied
            style.map(
                box, foreground=[("disabled", text)], selectforeground=[("disabled", text), ("", colors["ink"])],
                selectbackground=[("", self.mix(FIELD, surface))],
            )

        self._paint(paint)
        if surface == "Plate":
            for name, default in ((entry, "TEntry"), (box, "TCombobox")):
                style.layout(default, style.layout(name))

    # the buttons

    def button_style(self, kind: str, height: int, surface: str) -> str:
        name = f"{kind}{height}.{surface}.TButton"
        if name not in self._buttons:
            self._buttons.add(name)
            normal, hover, pressed, _ = KINDS[kind]
            half = height // 2

            def image(paint: Paint, *, ring: bool = False) -> PhotoImage:
                return self.round(height + 32, height, half, paint, surface, ring=ring)

            self._make_element(
                f"{name}.back", image(normal), ("disabled", image(("ink", 0) if kind == "Nav" else DISABLED)),
                # this one is for the page that's shown
                ("selected", "focus", image("ink", ring=True)), ("selected", image("ink")), ("pressed", image(pressed)),
                ("focus", image(normal, ring=True)), ("active", image(hover)),
                border=(half, half - 1), width=height,
            )
            self.style.layout(name, [(f"{name}.back", {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": ''})]})
            ]})])
            self._paint(lambda: self._paint_button(name, kind, surface))
        return name

    def _paint_button(self, name: str, kind: str, surface: str) -> None:
        self.style.configure(
            name, background=self.mix(SURFACES[surface], surface), foreground=self.mix(KINDS[kind][3], surface),
            font=self.fonts["strong"], anchor="center", space=8,
        )
        self.style.map(name, background=[], foreground=[
            ("disabled", self.mix(DISABLED_TEXT, surface)), ("selected", self.colors["plate"])
        ])

    def button(
        self, master: tk.Misc, surface: str, text: str = '', *, kind: str = "Soft", height: int = 36, icon: str = '',
        hint: str = '', **options: Any,
    ) -> ttk.Button:
        """Those without a text need a hint."""
        style = self.button_style(kind, height, surface)
        # an icon has some space around it already
        side = height // 2 - 2 if text else 0
        button = ttk.Button(
            master, text=text, style=style, padding=(side - 4, 0, side, 0) if icon and text else (side, 0), **options
        )
        if icon:
            self.set_icon(button, icon)
        if hint:
            Tip(button, hint)
        return button

    def set_icon(self, button: ttk.Button, icon: str) -> None:
        kind, surface, _ = str(button.cget("style")).split('.')
        paint = KINDS[kind.rstrip("0123456789")][3]
        button.config(compound="left" if button.cget("text") else "image", image=(
            self.icon(icon, paint, surface), "disabled", self.icon(icon, DISABLED_TEXT, surface)
        ))

    # the rest

    def label(
        self, master: tk.Misc, surface: str, text: str = '', *, role: str = '', font: str = "text", **options: Any
    ) -> ttk.Label:
        name = f"{surface}.TLabel"
        return ttk.Label(
            master, text=text, style=f"{role}.{name}" if role else name, font=self.fonts[font], **options
        )

    def frame(self, master: tk.Misc, surface: str, **options: Any) -> ttk.Frame:
        return ttk.Frame(master, style=f"{surface}.TFrame", **options)

    def card(self, master: tk.Misc, surface: str, **options: Any) -> ttk.Frame:
        return ttk.Frame(master, style=f"Card.{surface}.TFrame", **options)

    def paint_title_bar(self, window: tk.Misc) -> None:
        if sys.platform == "darwin":
            import AppKit
            name = AppKit.NSAppearanceNameDarkAqua if self.dark else AppKit.NSAppearanceNameAqua
            AppKit.NSApplication.sharedApplication().setAppearance_(AppKit.NSAppearance.appearanceNamed_(name))
        if sys.platform != "win32":
            return
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        # the buttons in there know only two colours
        values = {20: int(self.dark)}  # DWMWA_USE_IMMERSIVE_DARK_MODE
        # DWMWA_CAPTION_COLOR and DWMWA_TEXT_COLOR - Windows 10 doesn't have these, and refuses them
        for attribute, name in ((35, "sunken"), (36, "muted")):
            red, green, blue = window.winfo_rgb(self.colors[name])
            values[attribute] = red >> 8 | green & 0xFF00 | (blue & 0xFF00) << 8
        for attribute, value in values.items():
            number = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(handle), attribute, ctypes.byref(number), ctypes.sizeof(number)
            )


class Tip:
    """Says what a button without a text does."""

    def __init__(self, widget: tk.Misc, text: str = '') -> None:
        self._widget = widget
        self._text = text
        self._timer: str | None = None
        self._window: tk.Toplevel | None = None
        if text:
            widget.bind("<Enter>", lambda event: self.plan(text), True)
            for event in ("<Leave>", "<ButtonPress>", "<Unmap>"):
                widget.bind(event, lambda event: self.hide(), True)

    def plan(self, text: str) -> None:
        self.hide()
        self._text = text
        self._timer = self._widget.after(TIP_DELAY, self._show)

    def _show(self) -> None:
        self._timer = None
        look = get_look(self._widget)
        self._window = window = tk.Toplevel(self._widget)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.configure(background=look.colors["ink"])
        ttk.Label(
            window, text=self._text, background=look.colors["ink"], foreground=look.colors["plate"],
            font=look.fonts["small"], padding=(8, 3),
        ).grid()
        window.update_idletasks()
        x, y = self._widget.winfo_pointerxy()
        width, left = window.winfo_reqwidth(), window.winfo_vrootx()
        x = max(left, min(x - width // 2, left + window.winfo_vrootwidth() - width))
        window.geometry(f"+{x}+{y + 22}")

    def hide(self) -> None:
        if self._timer is not None:
            self._widget.after_cancel(self._timer)
            self._timer = None
        if self._window is not None:
            self._window.destroy()
            self._window = None
