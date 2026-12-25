"""
The widgets that ttk doesn't have. Most of them are drawn on a canvas, and take their colours from the look.
"""
from __future__ import annotations

import re
import tkinter as tk
from functools import partial
from tkinter import messagebox, ttk
from tkinter.font import Font, nametofont
from dataclasses import dataclass, field
from typing import Any, Union, Tuple, TypeVar, TYPE_CHECKING

from PIL.ImageTk import PhotoImage

import shapes
from translate import _
from look import DISABLED, DISABLED_TEXT, FIELD, ICON_SIZE, KINDS, SURFACES, Paint, Tip, get_look

if TYPE_CHECKING:
    from collections import abc


Widget = TypeVar("Widget", bound=ttk.Widget)

GAP = 12  # between an icon and its text
WHEEL_STEP = 48  # pixels


def shorten(text: str, font: Font, width: int) -> str:
    """Text that doesn't fit ends with an ellipsis."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + '…') > width:
        text = text[:-1]
    return text.rstrip() + '…'


def set_shown(widget: ttk.Widget, shown: bool) -> None:
    """It keeps its place in the grid."""
    if shown and not widget.winfo_manager():
        widget.grid()
    elif not shown and widget.winfo_manager():
        widget.grid_remove()


def on_wheel(widget: tk.Misc, scroll: abc.Callable[[int], None]) -> None:
    """For everything that's inside of it too"""

    def turn(event: tk.Event[tk.Misc]) -> None:
        # it's only a name when the widget isn't one of Python's
        if f"{event.widget}.".startswith(f"{widget}."):
            scroll(1 if event.num == 5 or event.delta < 0 else -1)

    for name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind_all(name, turn, True)


class ShortLabel(ttk.Label):
    """A single line that never asks for more space than it's given."""

    def __init__(self, master: tk.Misc, **options: Any) -> None:
        super().__init__(master, width=1, **options)
        self.text = ''
        self.bind("<Configure>", lambda event: self._update(event.width), True)

    def set(self, text: str) -> None:
        text = ' '.join(text.split())
        if text != self.text:
            self.text = text
            self._update(self.winfo_width())

    def _update(self, width: int) -> None:
        font = nametofont(str(self.cget("font")) or "TkDefaultFont", self)
        # leave some space for the label's own padding
        self.config(text=shorten(self.text, font, width - 4))


def wrap(text: str, font: Font, width: int) -> str:
    """Tk only knows how to break lines between words, but there are no spaces between Japanese ones."""
    lines: list[str] = []
    for paragraph in text.split('\n'):
        line = ''
        # words made of other letters stay whole, and nothing ends up in front of its punctuation
        for part in re.findall(r"(?:[!-~]+|[^!-~])[、。」）・？！ー]*", paragraph):
            if line and font.measure((line + part).rstrip()) > width:
                lines.append(line.rstrip())
                line = part.lstrip()
            else:
                line += part
        lines.append(line)
    return '\n'.join(lines)


class LongLabel(ttk.Label):
    """Takes as many lines as it needs for the width that it's given."""

    def __init__(self, master: tk.Misc, text: str = '', **options: Any) -> None:
        super().__init__(master, width=1, **options)
        self.text = text
        self.bind("<Configure>", lambda event: self._update(event.width), True)

    def set(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self._update(self.winfo_width())

    def _update(self, width: int) -> None:
        if width > 1:
            font = nametofont(str(self.cget("font")) or "TkDefaultFont", self)
            self.config(text=wrap(self.text, font, width - 4))


class Scroll(ttk.Scrollbar):
    """It's only there when it's needed, and doesn't take any space from the widget next to it."""

    def __init__(
        self, widget: tk.Misc, surface: str, command: abc.Callable[..., Any], margin: tk.Misc | None = None
    ) -> None:
        """The margin is what's around the widget, with some space on the right. Otherwise, that's in the widget."""
        super().__init__(
            margin or widget.master, orient="vertical", style=f"{surface}.Vertical.TScrollbar", command=command
        )
        self._where = {"in_": widget, "relx": 1, "x": -9 if margin is None else 6, "y": 0, "relheight": 1}

    def set(self, first: str | float, last: str | float) -> None:
        if float(first) <= 0 and float(last) >= 1:
            self.place_forget()
        elif not self.winfo_manager():
            self.place(**self._where)
            self.lift()
        super().set(first, last)


class Painted(tk.Canvas):
    """It's drawn again whenever its size or the colours change."""

    def __init__(self, master: tk.Misc, surface: str, **options: Any) -> None:
        # Tk would let the keyboard stop at all of them, just because of the events below
        options.setdefault("takefocus", False)
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self._look = get_look(master)
        self._surface = surface
        self._planned: str | None = None
        for event in ("<Configure>", "<<ThemeChanged>>", "<FocusIn>", "<FocusOut>"):
            self.bind(event, lambda event: self.plan(), True)

    def plan(self) -> None:
        """Several changes in a row need only one drawing."""
        if self._planned is None:
            self._planned = self.after_idle(self._run)

    def _run(self) -> None:
        self._planned = None
        self.configure(background=self._look.mix(SURFACES[self._surface], self._surface))
        self.delete("all")
        if (width := self.winfo_width()) > 1:
            self.draw(width, self.winfo_height())

    def draw(self, width: int, height: int) -> None:
        raise NotImplementedError

    def has_focus(self) -> bool:
        # 'focus_get' fails for the widgets that Python doesn't know
        return str(self.tk.call("focus")) == str(self)

    def destroy(self) -> None:
        if self._planned is not None:
            self.after_cancel(self._planned)
        super().destroy()


class Bar(Painted):
    def __init__(
        self, master: tk.Misc, surface: str, color: str, *, height: int = 10, variable: tk.DoubleVar | None = None
    ) -> None:
        super().__init__(master, surface, width=1, height=height)
        self._color = color
        self.share = 0.0
        if variable is not None:
            variable.trace_add("write", lambda *args: self.set(variable.get()))

    def set(self, share: float) -> None:
        if share != self.share:
            self.share = share
            self.plan()

    def draw(self, width: int, height: int) -> None:
        look, surface = self._look, self._surface
        self._photo = PhotoImage(shapes.draw_bar(
            width, height, self.share, look.colors[self._color], look.mix(("ink", 0.14), surface),
            look.mix(SURFACES[surface], surface),
        ), master=self)
        self.create_image(0, 0, image=self._photo, anchor="nw")


class BigTime(Painted):
    """The time that's left, in large digits"""
    HEIGHT, BASELINE = 80, 68

    def __init__(self, master: tk.Misc, surface: str) -> None:
        super().__init__(master, surface, width=1, height=self.HEIGHT)
        self.text = ''

    def set(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self.plan()

    def draw(self, width: int, height: int) -> None:
        if not self.text:
            return
        colors, small, large = self._look.colors, self._look.fonts["strong"], self._look.fonts["time"]
        word = self.create_text(
            0, self.BASELINE + small.metrics("descent"), text="あと", font=small, fill=colors["muted"], anchor="sw"
        )
        left = self.bbox(word)[2] + GAP
        if (needed := large.measure(self.text)) > width - left:
            self._smaller = large.copy()
            self._smaller.config(size=int(large.cget("size") * (width - left) / needed))
            large = self._smaller
        self.create_text(
            left, self.BASELINE + large.metrics("descent"), text=self.text, font=large, fill=colors["ink"], anchor="sw"
        )


@dataclass(frozen=True)
class Action:
    """A button in a row. The rows get created again all the time, so it's the rest that tells them apart."""
    command: abc.Callable[[], Any] = field(compare=False)
    text: str = ''
    icon: str = ''
    hint: str = ''  # for those without a text
    kind: str = "Soft"
    key: str = ''
    enabled: bool = True


@dataclass(frozen=True)
class Cell:
    text: str
    color: str = "ink"
    strong: bool = False


@dataclass(frozen=True)
class Row:
    text: str
    tail: str = ''  # goes on right behind it, but isn't as strong
    icon: str = ''
    icon_color: str = "ink"
    color: str = "ink"
    strong: bool = False
    raised: bool = False
    heading: bool = False  # starts where the icons of the others are
    height: int = 36
    # one for each of the columns
    cells: tuple[Union[Cell, Action, Tuple[Action, ...], None], ...] = ()


@dataclass
class _Spot:
    """Where a button is right now"""
    area: tuple[int, int, int, int]
    action: Action
    item: int
    surface: str


class RowList(Painted):
    """
    A list with buttons in its rows. Only what can be seen gets drawn, so it can be as long as it has to.
    """
    RADIUS = 12
    LINE = 22

    def __init__(
        self,
        master: tk.Misc,
        surface: str,
        # where these end, as a part of the width
        columns: tuple[float, ...] = (1,),
        *,
        pad: int = 0,
        indent: bool = True,
        # the height that it asks for, unless that's as much as the rows need
        height: int | None = None,
        margin: tk.Misc | None = None,
    ) -> None:
        super().__init__(master, surface, width=1, height=height or 1, takefocus=False)
        self.rows: list[Row] = []
        self._columns = columns
        self._pad = pad
        self._indent = ICON_SIZE + GAP if indent else 0
        self._fits = height is None
        self._tops: list[int] = [0]
        self._top = 0
        self._spots: list[_Spot] = []
        self._hovered: Action | None = None
        self._pressed: Action | None = None
        # the one that the keyboard is on
        self._chosen = 0
        # the row that matters the most, and if it still has to be scrolled to
        self._main: str | None = None
        self._reveal = False
        self._tip = Tip(self)
        self._scroll = Scroll(self, surface, self._scroll_to, margin)
        self.bind("<Motion>", lambda event: self._hover(self._find(event)))
        self.bind("<Leave>", lambda event: self._hover(None))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<MouseWheel>", lambda event: self._move(-WHEEL_STEP * (1 if event.delta > 0 else -1)))
        self.bind("<Button-4>", lambda event: self._move(-WHEEL_STEP))
        self.bind("<Button-5>", lambda event: self._move(WHEEL_STEP))
        self.bind("<Up>", lambda event: self._choose(-1))
        self.bind("<Down>", lambda event: self._choose(1))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda event: self._run_chosen())

    def show(self, rows: list[Row], main: str | None = None) -> None:
        """The main one gets scrolled to, but only once. After that, it's up to the user."""
        changed = rows != self.rows
        self.rows = rows
        if main != self._main:
            self._main, self._reveal = main, True
        if changed:
            self.configure(takefocus=bool(self._get_actions()))
            self.plan()

    # where everything is

    def _get_actions(self) -> list[tuple[int, Action]]:
        """Only those that can be used"""
        return [
            (index, action) for index, row in enumerate(self.rows) for cell in row.cells
            for action in ((cell,) if isinstance(cell, Action) else cell if isinstance(cell, tuple) else ())
            if action.enabled
        ]

    def _get_font(self, strong: bool) -> Font:
        return self._look.fonts["strong" if strong else "text"]

    def _measure(self, action: Action) -> tuple[int, int]:
        height = 32 if action.kind == "Soft" else 36
        if not action.text:
            return height, height
        return self._get_font(True).measure(action.text) + 28 + (ICON_SIZE + 6 if action.icon else 0), height

    def _is_wrapped(self, row: Row, width: int) -> bool:
        """A wide button goes below the text when there isn't enough space next to it."""
        if not row.cells or not isinstance(action := row.cells[-1], Action) or action.kind == "Soft":
            return False
        needed = self._get_font(row.strong).measure(row.text) + GAP + self._measure(action)[0]
        return self._indent + needed > width - self._pad * 2

    def _place(self, width: int) -> None:
        self._tops = tops = [0]
        for row in self.rows:
            tops.append(tops[-1] + (self.LINE + 4 + 36 if self._is_wrapped(row, width) else row.height))
        if self._fits and int(self.cget("height")) != tops[-1]:
            self.configure(height=tops[-1])

    def _scroll_to(self, command: str, number: str, unit: str = '') -> None:
        if command == "moveto":
            self._move(round(float(number) * self._tops[-1]) - self._top)
        else:
            self._move(int(number) * (WHEEL_STEP if unit == "units" else self.winfo_height()))

    def _move(self, pixels: int) -> None:
        top = max(0, min(self._top + pixels, self._tops[-1] - self.winfo_height()))
        if top != self._top:
            self._top = top
            self._hover(None)
            self.plan()

    # drawing

    def draw(self, width: int, height: int) -> None:
        self._place(width)
        total = max(1, self._tops[-1])
        if self._reveal:
            self._reveal = False
            index = next((index for index, row in enumerate(self.rows) if row.text == self._main), 0)
            # together with the one before it
            self._top = self._tops[max(0, index - 1)]
        self._top = max(0, min(self._top, total - height))
        self._scroll.set(self._top / total, (self._top + height) / total)
        self._spots.clear()
        for row, top, bottom in zip(self.rows, self._tops, self._tops[1:]):
            if bottom > self._top and top < self._top + height:
                self._draw_row(row, top - self._top, bottom - self._top, width)
        self._paint_spots()

    def _draw_row(self, row: Row, top: int, bottom: int, width: int) -> None:
        look, surface = self._look, self._surface
        if row.raised:
            surface = "Raised"
            image = look.round(self.RADIUS * 2, bottom - top, self.RADIUS, "raised", self._surface)
            self.create_image(0, top, image=image, anchor="nw")
            self.create_image(width, top, image=image, anchor="ne")
            self.create_rectangle(
                self.RADIUS, top, width - self.RADIUS, bottom, fill=look.colors["raised"], width=0
            )
        wrapped = self._is_wrapped(row, width)
        middle = top + self.LINE // 2 if wrapped else (top + bottom) // 2
        left = self._pad
        if row.icon:
            self.create_image(left, middle, image=look.icon(row.icon, row.icon_color), anchor="w")
        if not row.heading:
            left += self._indent
        limit = width - self._pad
        if wrapped:
            assert isinstance(row.cells[-1], Action)
            size = self._measure(row.cells[-1])
            self._draw_action(row.cells[-1], self._pad + size[0], bottom - size[1] // 2, surface)
        else:
            for index, (column, cell) in enumerate(zip(self._columns, row.cells)):
                start = self._draw_cell(cell, round(width * column) - self._pad, middle, surface)
                if index == 0:
                    limit = start - GAP
        font, tail_font = self._get_font(row.strong), self._get_font(False)
        text = shorten(row.text, font, limit - left - tail_font.measure(row.tail))
        color = look.colors[row.color]
        self.create_text(left, middle, text=text, font=font, fill=color, anchor="w")
        if row.tail:
            self.create_text(
                left + font.measure(text), middle, text=row.tail, font=tail_font, fill=color, anchor="w"
            )

    def _draw_cell(
        self, cell: Cell | Action | tuple[Action, ...] | None, right: int, middle: int, surface: str
    ) -> int:
        """Returns where it starts."""
        if isinstance(cell, Cell):
            font = self._get_font(cell.strong)
            self.create_text(
                right, middle, text=cell.text, font=font, fill=self._look.colors[cell.color], anchor="e"
            )
            return right - font.measure(cell.text)
        elif isinstance(cell, Action):
            cell = (cell,)
        for action in reversed(cell or ()):
            right = self._draw_action(action, right, middle, surface) - 4
        return right

    def _draw_action(self, action: Action, right: int, middle: int, surface: str) -> int:
        look = self._look
        width, height = self._measure(action)
        left, top = right - width, middle - height // 2
        item = self.create_image(left, top, anchor="nw")
        self._spots.append(_Spot((left, top, right, top + height), action, item, surface))
        paint = KINDS[action.kind][3] if action.enabled else DISABLED_TEXT
        if not action.text:
            self.create_image((left + right) // 2, middle, image=look.icon(action.icon, paint, surface))
        else:
            self.create_text(
                left + 14, middle, text=action.text, font=self._get_font(True), fill=look.mix(paint, surface),
                anchor="w",
            )
            if action.icon:
                self.create_image(right - 10, middle, image=look.icon(action.icon, paint, surface), anchor="e")
        return left

    def _paint_spots(self) -> None:
        actions = self._get_actions()
        chosen = None
        if actions and self.has_focus():
            chosen = actions[min(self._chosen, len(actions) - 1)][1]
        for spot in self._spots:
            normal, hover, pressed, _text = KINDS[spot.action.kind]
            paint: Paint = normal if spot.action.enabled else DISABLED
            if spot.action.enabled and spot.action == self._hovered:
                paint = pressed if spot.action == self._pressed else hover
            width, height = spot.area[2] - spot.area[0], spot.area[3] - spot.area[1]
            self.itemconfigure(spot.item, image=self._look.round(
                width, height, height / 2, paint, spot.surface, ring=spot.action == chosen
            ))

    # the mouse and the keyboard

    def _find(self, event: tk.Event[RowList]) -> Action | None:
        return next((
            spot.action for spot in self._spots
            if spot.area[0] <= event.x < spot.area[2] and spot.area[1] <= event.y < spot.area[3]
        ), None)

    def _hover(self, action: Action | None) -> None:
        if action != self._hovered:
            self._hovered = action
            self.configure(cursor="hand2" if action is not None and action.enabled else '')
            if action is not None and action.hint:
                self._tip.plan(action.hint)
            else:
                self._tip.hide()
            self._paint_spots()

    def _press(self, event: tk.Event[RowList]) -> None:
        self._tip.hide()
        self._pressed = self._find(event)
        self._paint_spots()

    def _release(self, event: tk.Event[RowList]) -> None:
        pressed, self._pressed = self._pressed, None
        self._paint_spots()
        if pressed is not None and pressed.enabled and self._find(event) == pressed:
            pressed.command()

    def _choose(self, step: int) -> None:
        if actions := self._get_actions():
            self._chosen = max(0, min(self._chosen + step, len(actions) - 1))
            index = actions[self._chosen][0]
            # it has to be visible
            self._move(min(0, self._tops[index] - self._top))
            self._move(max(0, self._tops[index + 1] - self._top - self.winfo_height()))
            self._paint_spots()

    def _run_chosen(self) -> None:
        if actions := self._get_actions():
            actions[min(self._chosen, len(actions) - 1)][1].command()


class PlatformSwitch(Painted):
    """Says how far each of them is, and shows the one that's chosen."""
    HEIGHT, INSIDE, EDGE = 52, 44, 4

    def __init__(self, master: tk.Misc, command: abc.Callable[[str], None]) -> None:
        super().__init__(master, "Plate", width=1, height=self.HEIGHT, takefocus=True, cursor="hand2")
        self._command = command
        self.selected: str | None = None
        # name -> how far it is, and if there's a reward to be claimed
        self.states: dict[str, tuple[str, bool]] = {}
        self._hovered: str | None = None
        self.bind("<Motion>", lambda event: self._hover(self._find(event.x)))
        self.bind("<Leave>", lambda event: self._hover(None))
        self.bind("<ButtonRelease-1>", lambda event: self._choose(self._find(event.x)))
        self.bind("<Left>", lambda event: self._step(-1))
        self.bind("<Right>", lambda event: self._step(1))
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda event: self._step(0))

    def set(self, name: str, percent: str, ready: bool = False) -> None:
        if self.states.get(name) != (percent, ready):
            self.states[name] = percent, ready
            self.configure(width=self._get_areas()[-1][2] + self.EDGE)
            self.plan()

    def select(self, name: str | None) -> None:
        self.selected = name
        self.plan()

    def _get_areas(self) -> list[tuple[str, int, int]]:
        """Name, start and end"""
        fonts, areas, left = self._look.fonts, [], self.EDGE
        for name, (percent, ready) in self.states.items():
            width = 38 + fonts["section"].measure(name) + 20
            width += 10 + fonts["strong"].measure(percent) if percent else 0
            width += 10 + ICON_SIZE if ready else 0
            areas.append((name, left, left + width))
            left += width + self.EDGE
        return areas

    def draw(self, width: int, height: int) -> None:
        look, middle = self._look, height // 2
        self.create_image(0, 0, image=look.round(width, height, height / 2, "raised", "Plate"), anchor="nw")
        focused = self.has_focus()
        for name, left, right in self._get_areas():
            percent, ready = self.states[name]
            selected = name == self.selected
            if selected or name == self._hovered:
                self.create_image(left, self.EDGE, anchor="nw", image=look.round(
                    right - left, self.INSIDE, self.INSIDE / 2, "ink" if selected else ("ink", 0.08), "Raised",
                    ring=selected and focused, clear=True,
                ))
            text, behind = ("plate", "ink") if selected else ("ink", "raised")
            self.create_image(left + 12, middle, image=look.icon("square", name.lower()), anchor="w")
            left += 38
            self.create_text(
                left, middle, text=name, font=look.fonts["section"], fill=look.colors[text], anchor="w"
            )
            left += look.fonts["section"].measure(name) + 10
            if percent:
                self.create_text(
                    left, middle, text=percent, font=look.fonts["strong"], fill=look.mix((text, 0.72, behind), "Plate"),
                    anchor="w",
                )
            if ready:
                self.create_image(right - 20, middle, image=look.icon("gift", text), anchor="e")

    def _find(self, x: int) -> str | None:
        return next((name for name, left, right in self._get_areas() if left <= x < right), None)

    def _hover(self, name: str | None) -> None:
        if name != self._hovered:
            self._hovered = name
            self.plan()

    def _choose(self, name: str | None) -> None:
        if name is not None:
            self._command(name)

    def _step(self, step: int) -> None:
        names = list(self.states)
        index = names.index(self.selected) if self.selected in names else 0
        self._choose(names[max(0, min(index + step, len(names) - 1))])


class Lamp:
    """A short text in the footer, with a light that stands out when something isn't right"""

    def __init__(self, footer: ttk.Frame, column: int) -> None:
        self._look = get_look(footer)
        self.label = self._look.label(footer, "Plate", role="Muted", compound="left")
        self.label.grid(column=column, row=0, padx=(0, 16))

    def set(self, text: str, good: bool = True) -> None:
        self.label.config(text=text, image=self._look.icon("dot", "muted" if good else "rust"))


class ProgressCard:
    """The left side of both pages. They only differ in their colour, and in the buttons."""

    def __init__(self, card: ttk.Frame, platform: str) -> None:
        look = get_look(card)
        self._platform = platform
        # what's going on, and something to know about it
        self._line = RowList(card, platform)
        self._line.grid(column=0, row=0, sticky="ew")
        self._message = LongLabel(card, style=f"{platform}.TLabel")
        self._message.grid(column=0, row=1, sticky="ew", pady=(4, 0))
        self.title = ShortLabel(card, style=f"{platform}.TLabel", font=look.fonts["title"])
        self.title.grid(column=0, row=2, sticky="ew", pady=(16, 0))
        self.time = BigTime(card, platform)
        self.time.grid(column=0, row=3, sticky="ew")
        self.bar = Bar(card, platform, platform.lower())
        self.bar.grid(column=0, row=4, sticky="ew", pady=(12, 8))
        numbers = look.frame(card, platform)
        numbers.grid(column=0, row=5, sticky="ew")
        numbers.columnconfigure(0, weight=1)
        self.amount = look.label(numbers, platform, font="strong")
        self.amount.grid(column=0, row=0, sticky="w")
        self.detail = look.label(numbers, platform, role="Muted")
        self.detail.grid(column=1, row=0)
        self.buttons = look.frame(card, platform)
        self.buttons.grid(column=0, row=6, sticky="w", pady=(20, 0))
        # these stay at the bottom, and scroll when there isn't enough space
        self.rewards = RowList(card, platform, margin=card)
        self.rewards.grid(column=0, row=7, sticky="sew", pady=(24, 0))
        card.rowconfigure(7, weight=1)
        self.message = ''
        self.say('')
        self.show_buttons()

    def show_state(self, text: str, tail: str = '', *, watching: bool) -> None:
        """While something is being watched, the text is the name of the channel."""
        self._line.show([Row(
            text, tail, "live" if watching else "later", self._platform.lower() if watching else "muted",
            strong=watching and bool(tail), height=22,
        )])

    @property
    def state(self) -> str:
        return ''.join(row.text + row.tail for row in self._line.rows)

    def say(self, text: str) -> None:
        self.message = text
        self._message.set(text)
        set_shown(self._message, bool(text))

    def show_numbers(self, title: str, time: str, share: float, amount: str, detail: str) -> None:
        self.title.set(title)
        self.time.set(time)
        self.bar.set(share)
        self.amount.config(text=amount)
        self.detail.config(text=detail)

    def add_button(self, text: str, **options: Any) -> ttk.Button:
        button = get_look(self.buttons).button(
            self.buttons, self._platform, text, kind="Primary", height=44, **options
        )
        button.grid(column=len(self.buttons.winfo_children()), row=0, padx=(0, 8))
        button.grid_remove()
        return button

    def show_buttons(self, *shown: ttk.Button) -> None:
        for button in self.buttons.winfo_children():
            set_shown(button, button in shown)
        set_shown(self.buttons, bool(shown))


class StreamList(RowList):
    """The right side of both pages: the one that's being watched comes first, and the others have a button."""

    def __init__(self, side: ttk.Frame) -> None:
        look = get_look(side)
        columns = 0.76, 1
        look.label(side, "Plate", "配信", font="heading").grid(column=0, row=0, sticky="w", padx=12)
        head = look.frame(side, "Plate", padding=(12, 0))
        head.grid(column=0, row=1, sticky="ew")
        head.columnconfigure(0, weight=1)
        for column, key in enumerate(("channel", "viewers")):
            look.label(
                head, "Plate", _("gui", "channels", "headings", key), role="Muted"
            ).grid(column=column, row=0, sticky="w", pady=(4, 6))
        super().__init__(side, "Plate", columns, pad=12, height=6 * 44, margin=side)
        self.grid(column=0, row=2, sticky="nsew")
        # the output is below it, and a larger window leaves more space for that too
        side.rowconfigure(2, weight=3)
        side.rowconfigure(3, weight=1)

    @staticmethod
    def make_row(
        name: str,
        viewers: int | None,
        *,
        # one of these says what's next to the name
        platform: str = '',  # it's being watched there
        switch: abc.Callable[[], Any] | None = None,
        reason: str = '',  # why it can't be watched
        color: str = "ink",
    ) -> Row:
        count = Cell(f"{viewers:,}" if viewers is not None else '')
        if platform:
            return Row(name, icon="live", icon_color=platform, strong=True, raised=True, height=44, cells=(
                Cell("視聴中", platform, True), count
            ))
        elif switch is not None:
            button = Action(switch, _("gui", "channels", "switch"), key=name)
            return Row(name, color=color, height=44, cells=(button, count))
        return Row(name, color="muted", height=44, cells=(Cell(reason, "muted"), count))


def make_help(side: ttk.Frame, text: str) -> LongLabel:
    """That's in the same place as the list, for as long as there's nothing on it."""
    label = LongLabel(side, text, style="Muted.Plate.TLabel")
    label.grid(column=0, row=2, sticky="new", padx=12, pady=8)
    label.lift()
    return label


def make_footer(side: ttk.Frame) -> ttk.Frame:
    """There's space for two lamps, and for the version on the other side."""
    footer = get_look(side).frame(side, "Plate", padding=(12, 0))
    footer.grid(column=0, row=4, sticky="ew", pady=(16, 0))
    footer.columnconfigure(2, weight=1)
    return footer


################
# SETTINGS     #
################


class Section(ttk.Frame):
    """Settings that belong together. There's a thin line in front of all but the first one."""

    def __init__(self, master: ttk.Frame, title: str) -> None:
        super().__init__(master, style="Plate.TFrame")
        self.columnconfigure(0, weight=1)
        row = master.grid_size()[1]
        self.grid(column=0, row=row, sticky="ew")
        if row:
            self.add_widget(ttk.Frame(self, style="Line.TFrame", height=1), pady=(16, 20))
        self.add_widget(get_look(master).label(self, "Plate", title, font="section"), pady=(0, 4))

    def add(self, title: str, text: str = '') -> Option:
        option = Option(self, title, text)
        self.add_widget(option)
        return option

    def add_note(self, text: str, *, role: str = "Muted", space: tuple[int, int] = (4, 0)) -> None:
        self.add_widget(
            LongLabel(self, text, style=f"{role}.Plate.TLabel", font=get_look(self).fonts["small"]), pady=space
        )

    def add_widget(self, widget: ttk.Widget, **options: Any) -> None:
        widget.grid(column=0, row=self.grid_size()[1], sticky="ew", **options)

    def add_switch(
        self, title: str, text: str, variable: tk.IntVar, command: abc.Callable[[], Any]
    ) -> ttk.Checkbutton:
        option = self.add(title, text)
        # it doesn't show its text, but that's still what it's called
        switch = option.put(ttk.Checkbutton(
            option, text=title, variable=variable, command=command, style="Switch.Plate.TCheckbutton"
        ))

        def toggle(event: tk.Event[ttk.Widget]) -> None:
            if 0 <= event.x < event.widget.winfo_width() and 0 <= event.y < event.widget.winfo_height():
                switch.invoke()

        # the texts are a lot easier to hit
        for widget in (option, option.title, option.text):
            widget.bind("<ButtonRelease-1>", toggle, True)
        return switch


class Option(ttk.Frame):
    """What it's called, what it does, and whatever changes it on the right side"""

    def __init__(self, master: tk.Misc, title: str, text: str = '') -> None:
        super().__init__(master, style="Plate.TFrame", padding=(0, 8))
        look = get_look(master)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.title = look.label(self, "Plate", title)
        self.title.grid(column=0, row=0)
        self.text = LongLabel(self, style="Muted.Plate.TLabel", font=look.fonts["small"])
        self.text.grid(column=0, row=1, sticky="new")
        self.set(text)

    def set(self, text: str) -> None:
        self.text.set(text)
        set_shown(self.text, bool(text))
        # both lines are in the middle of what's next to them, and so is a single one
        self.rowconfigure(1, weight=1 if text else 0)
        self.title.grid(sticky="sw" if text else "w")

    def put(self, widget: Widget, column: int = 1) -> Widget:
        widget.grid(column=column, row=0, rowspan=2, padx=(GAP, 0), sticky="e")
        return widget


class Segments(Painted):
    """A few texts next to each other, and one of them is chosen. It works like the switch at the top."""
    HEIGHT, INSIDE, EDGE = 40, 32, 4

    def __init__(
        self, master: tk.Misc, surface: str, values: abc.Iterable[str], command: abc.Callable[[], Any]
    ) -> None:
        self.values = list(values)
        self.index = 0
        self.enabled = True
        self._command = command
        self._hovered: int | None = None
        font, left = get_look(master).fonts["strong"], self.EDGE
        self._areas: list[tuple[int, int]] = []
        for text in self.values:
            self._areas.append((left, left := left + font.measure(text) + 28))
        super().__init__(
            master, surface, width=left + self.EDGE, height=self.HEIGHT, takefocus=True, cursor="hand2"
        )
        self.bind("<Motion>", lambda event: self._hover(self._find(event.x)))
        self.bind("<Leave>", lambda event: self._hover(None))
        self.bind("<ButtonRelease-1>", lambda event: self.choose(self._find(event.x)))
        self.bind("<Left>", lambda event: self.choose(max(self.index - 1, 0)))
        self.bind("<Right>", lambda event: self.choose(min(self.index + 1, len(self.values) - 1)))

    def enable(self, enabled: bool) -> None:
        if enabled != self.enabled:
            self.enabled = enabled
            self.configure(takefocus=enabled, cursor="hand2" if enabled else '')
            self.plan()

    def select(self, index: int) -> None:
        self.index = index
        self.plan()

    def choose(self, index: int | None) -> None:
        """What the user does"""
        if self.enabled and index is not None and index != self.index:
            self.select(index)
            self._command()

    def draw(self, width: int, height: int) -> None:
        look, surface = self._look, self._surface
        self.create_image(0, 0, anchor="nw", image=look.round(
            width, height, height / 2, FIELD if self.enabled else DISABLED, surface
        ))
        for index, ((left, right), text) in enumerate(zip(self._areas, self.values)):
            selected = index == self.index
            if selected or self.enabled and index == self._hovered:
                strength = 1 if self.enabled and selected else 0.12
                self.create_image(left, self.EDGE, anchor="nw", image=look.round(
                    right - left, self.INSIDE, self.INSIDE / 2, ("ink", strength), surface,
                    ring=selected and self.has_focus(), clear=True,
                ))
            color: Paint = DISABLED_TEXT if not self.enabled else "plate" if selected else "ink"
            self.create_text(
                (left + right) // 2, height // 2, text=text, font=look.fonts["strong"], fill=look.mix(color, surface)
            )

    def _find(self, x: int) -> int | None:
        return next((index for index, (left, right) in enumerate(self._areas) if left <= x < right), None)

    def _hover(self, index: int | None) -> None:
        if index != self._hovered:
            self._hovered = index
            self.plan()


class Choices(ttk.Frame):
    """
    For when there are too many texts to show them all the time. They unfold below the setting that they belong to,
    and everything after that makes some space for them.
    """
    COLUMNS = 5

    def __init__(
        self, option: Option, values: abc.Iterable[str], chosen: str, command: abc.Callable[[str], Any]
    ) -> None:
        super().__init__(option, style="Plate.TFrame", padding=(0, 8, 0, 4))
        self._look = look = get_look(option)
        self._command = command
        self.button = option.put(look.button(option, "Plate", chosen, icon="down", command=self.toggle))
        self.button.config(compound="right", padding=(16, 0, 10, 0))
        self.buttons: dict[str, ttk.Button] = {}
        for index, value in enumerate(values):
            self.buttons[value] = button = look.button(
                self, "Plate", value, kind="Nav", command=partial(self._choose, value)
            )
            button.grid(column=index % self.COLUMNS, row=index // self.COLUMNS, sticky="ew", pady=2)
        for column in range(self.COLUMNS):
            self.columnconfigure(column, weight=1, uniform="choice")
        self._show(chosen)
        self.grid(column=0, row=2, columnspan=2, sticky="ew")
        self.grid_remove()

    def toggle(self) -> None:
        unfolded = not self.winfo_manager()
        set_shown(self, unfolded)
        self._look.set_icon(self.button, "fold" if unfolded else "down")
        self.button.config(compound="right")

    def _show(self, chosen: str) -> None:
        self.button.config(text=chosen)
        for value, button in self.buttons.items():
            button.state(["selected" if value == chosen else "!selected"])

    def _choose(self, value: str) -> None:
        self._show(value)
        self.toggle()
        self._command(value)


class Account(Option):
    """
    A login, and taking it back. It's the same for both platforms, no matter how different that is behind it.
    """

    def __init__(
        self,
        master: tk.Misc,
        platform: str,
        # it's asked before the login gets lost
        question: str,
        sign_in: abc.Callable[[], Any],
        sign_out: abc.Callable[[], Any],
    ) -> None:
        super().__init__(master, platform)
        look = get_look(master)
        self._platform, self._question, self._sign_out = platform, question, sign_out
        self.title.config(image=look.icon("square", platform.lower()), compound="left")
        self.sign_in = self.put(
            look.button(self, "Plate", _("gui", "login", "button"), kind="Primary", command=sign_in)
        )
        self.sign_out = self.put(
            look.button(self, "Plate", _("gui", "help", "invalidate", "button"), command=self._ask)
        )
        self.show('', signed_in=False)

    def show(self, status: str, *, signed_in: bool) -> None:
        self.set(status)
        set_shown(self.sign_in, not signed_in)
        set_shown(self.sign_out, signed_in)

    def _ask(self) -> None:
        if messagebox.askokcancel(self._platform, self._question, parent=self.winfo_toplevel()):
            self._sign_out()
