"""
What the window of this build consists of: a home that switches between Twitch and Kick, and the pages next to it.

The classes of the original application in gui.py still do the actual work. The ones in here only show it in another
way. Some of them also create their original widgets, inside of a frame that's never shown.
"""
from __future__ import annotations

import re
import sys
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from datetime import datetime
from functools import partial
from typing import Any, TYPE_CHECKING

import gui
import logs
from look import LIGHT, Look
from shapes import draw_logo
from translate import _
from compact import CompactView
from taskbar import TaskbarProgress
from pages import About, InventoryPage, SettingsPage
from constants import WS_TOPICS_LIMIT, State
from widgets import Action, Bar, BigTime, Cell, PlatformSwitch, Row, RowList, Scroll, ShortLabel
if sys.platform == "win32":
    import winreg
    from kick_tab import KickTab

if TYPE_CHECKING:
    from collections import abc
    from channel import Channel
    from inventory import TimedDrop


SIZE = 1000, 628
MIN_SIZE = 940, 580
EDGE = 16
NOTHING = "進めている報酬はありません"


def build(manager: gui.GUIManager) -> None:
    root = manager._root
    manager.look = look = Look(root, dark=bool(manager._twitch.settings.dark_mode))
    frame = look.frame(root, "Plate")
    frame.grid(column=0, row=0, sticky="nsew")
    root.rowconfigure(0, weight=1)
    root.columnconfigure(0, weight=1)
    spare = ttk.Frame(root)
    manager.tabs = pages = Pages(manager, frame)
    manager.tray = Tray(manager, spare, pages.buttons)
    manager.taskbar = TaskbarProgress(manager)

    # the numbers of the pages are the same as in the original application
    home = look.frame(pages.body, "Plate")
    pages.add_tab(home, name="Twitch", platform=True)
    card, side = make_home(home, look, "Twitch")
    manager.output = output = Output(manager, pages.body, side)
    footer = look.frame(side, "Plate", padding=(12, 0))
    footer.grid(column=0, row=4, sticky="ew", pady=(16, 0))
    footer.columnconfigure(2, weight=1)
    manager.status = Status(manager, card, footer)
    manager.login = Login(manager, spare, card, footer)
    manager.websockets = Connections(manager, footer)
    manager.progress = Progress(manager, spare, card)
    manager.channels = Channels(manager, side)
    manager.compact = CompactView(manager, frame, pages.buttons)

    page = look.frame(pages.body, "Plate")
    pages.add_tab(page, name=_("gui", "tabs", "inventory"))
    manager.inv = InventoryPage(manager, page)
    page = look.frame(pages.body, "Plate")
    pages.add_tab(page, name=_("gui", "tabs", "settings"))
    manager.settings = SettingsPage(manager, spare, page)
    manager.help = About(manager, spare, manager.settings.about)

    manager.kick = None
    if sys.platform == "win32":
        kick = look.frame(pages.body, "Plate")
        pages.add_tab(kick, name="Kick", platform=True)
        card, side = make_home(kick, look, "Kick")
        manager.kick = KickTab(card, side, Path(gui.WORKING_DIR, "kick"), partial(pages.switch.set, "Kick"))
        output.add_place(kick, side)
    pages.show(home)
    root.minsize(*MIN_SIZE)
    root.geometry("{}x{}".format(*SIZE))


def make_home(page: ttk.Frame, look: Look, name: str) -> tuple[ttk.Frame, ttk.Frame]:
    """Returns what's inside of the card on the left, and the space on the right."""
    page.rowconfigure(0, weight=1)
    # always the same shares, no matter what's in there
    for column, weight in enumerate((54, 71)):
        page.columnconfigure(column, weight=weight, uniform="home")
    page.grid_propagate(False)
    card = look.card(page, name, padding=24)
    card.grid(column=0, row=0, sticky="nsew", padx=(EDGE, 20), pady=(4, EDGE))
    card.columnconfigure(0, weight=1)
    side = look.frame(page, "Plate", padding=(0, 0, EDGE, 0))
    side.grid(column=1, row=0, sticky="nsew", pady=(4, EDGE))
    side.columnconfigure(0, weight=1)
    return card, side


class Pages:
    """In place of the tabs"""

    def __init__(self, manager: gui.GUIManager, master: ttk.Frame) -> None:
        look = manager.look
        self._root = manager._root
        master.rowconfigure(1, weight=1)
        master.columnconfigure(0, weight=1)
        top = look.frame(master, "Plate", padding=(EDGE, 12))
        top.grid(column=0, row=0, sticky="ew")
        top.columnconfigure(2, weight=1)
        ttk.Label(top, image=look.logo(36), style="Plate.TLabel").grid(column=0, row=0)
        self.switch = PlatformSwitch(top, self._show_platform)
        self.switch.grid(column=1, row=0, padx=16)
        self._links = look.frame(top, "Plate")
        self._links.grid(column=2, row=0, sticky="w")
        self.buttons = look.frame(top, "Plate")
        self.buttons.grid(column=3, row=0)
        self.body = look.frame(master, "Plate")
        self.body.grid(column=0, row=1, sticky="nsew")
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=1)
        # NOTE: otherwise, Tk doesn't show a page that asks for almost no space after another one
        self.body.grid_propagate(False)
        self._pages: list[tuple[ttk.Frame, str, ttk.Button | None]] = []
        self._current = 0
        self._callbacks: list[abc.Callable[[Any], Any]] = []

    def add_tab(self, page: ttk.Frame, *, name: str, platform: bool = False) -> None:
        button = None
        if platform:
            self.switch.set(name, '')
        else:
            button = self._root._look.button(
                self._links, "Plate", name, kind="Nav", height=40, command=partial(self.show, page)
            )
            button.grid(column=len(self._pages), row=0, padx=(0, 4))
        self._pages.append((page, name, button))

    def add_view_event(self, callback: abc.Callable[[Any], Any]) -> None:
        self._callbacks.append(callback)

    def current_tab(self) -> int:
        return self._current

    def show(self, page: ttk.Frame) -> None:
        self._current = next(index for index, entry in enumerate(self._pages) if entry[0] is page)
        # what's typed in there is only used once the field isn't active anymore
        if str(self._root.tk.call("focus")).startswith(f"{self.body}."):
            self._root.focus_set()
        self.switch.select(None)
        for other, name, button in self._pages:
            if other is not page:
                other.grid_remove()
            else:
                other.grid(column=0, row=0, sticky="nsew")
            if button is not None:
                button.state(["selected" if other is page else "!selected"])
            elif other is page:
                self.switch.select(name)
        for callback in self._callbacks:
            callback(None)

    def show_home(self) -> None:
        self.show(self._pages[0][0])

    def _show_platform(self, name: str) -> None:
        self.show(next(entry[0] for entry in self._pages if entry[1] == name))


def has_light_taskbar() -> bool:
    if sys.platform != "win32":
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        ) as key:
            return bool(winreg.QueryValueEx(key, "SystemUsesLightTheme")[0])
    except OSError:
        return False


class Tray(gui.TrayIcon):
    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, buttons: ttk.Frame) -> None:
        super().__init__(manager, ttk.Frame(spare))
        if has_light_taskbar():
            # the ones from the files are too bright for it
            for name, state in (("pickaxe", "active"), ("active", "active"), ("idle", "idle"), ("maint", "maint")):
                self._icon_images[name] = draw_logo(64, state, LIGHT["rust"], LIGHT["on_rust"], LIGHT["raised"])
        if gui.HAS_TRAY:
            self._button = manager.look.button(
                buttons, "Plate", kind="Round", height=40, icon="tray", hint=_("gui", "tray", "minimize"),
                command=self.minimize,
            )
            self._button.grid(column=1, row=0, padx=(16, 0))


########################
# THE CARD FOR TWITCH  #
########################


class Status:
    """What's going on right now, and the version of this build"""

    def __init__(self, manager: gui.GUIManager, card: ttk.Frame, footer: ttk.Frame) -> None:
        self.text = ''
        self._line = RowList(card, "Twitch")
        self._line.grid(column=0, row=0, sticky="ew")
        self._version = manager.look.label(footer, "Plate", role="Muted")
        self._version.grid(column=2, row=0, sticky="e")
        self.clear()

    def update(self, text: str) -> None:
        self.text = text = ' '.join(text.split())
        before, after = _("status", "watching").split("{channel}")
        watching = text.startswith(before) and text.endswith(after)
        if watching and not before:
            row = Row(text.removesuffix(after), after, "live", "twitch", strong=True, height=22)
        else:
            row = Row(text, '', "live" if watching else "later", "twitch" if watching else "muted", height=22)
        self._line.show([row])

    def clear(self) -> None:
        self.update('')

    def set_version(self, text: str, link: str | None = None) -> None:
        self._version.unbind("<ButtonRelease-1>")
        if link is None:
            self._version.config(text=text, style="Muted.Plate.TLabel", cursor='')
        else:
            self._version.config(text=text, style="Link.Plate.TLabel", cursor="hand2")
            self._version.bind("<ButtonRelease-1>", lambda event: gui.webopen(link))


class Lamp:
    """A line in the footer, that stands out when something isn't right"""

    def __init__(self, look: Look, footer: ttk.Frame, column: int) -> None:
        self._look = look
        self._label = look.label(footer, "Plate", role="Muted", compound="left")
        self._label.grid(column=column, row=0, padx=(0, 16))

    def set(self, text: str, good: bool) -> None:
        self._label.config(text=text, image=self._look.icon("dot", "muted" if good else "rust"))


class Login(gui.LoginForm):
    def __init__(
        self, manager: gui.GUIManager, spare: ttk.Frame, card: ttk.Frame, footer: ttk.Frame
    ) -> None:
        self._lamp = Lamp(manager.look, footer, 0)
        super().__init__(manager, ttk.Frame(spare))
        self._button = manager.look.button(
            card, "Twitch", _("gui", "login", "button"), kind="Primary", height=44, command=self._confirm.set,
            state="disabled",
        )
        self._button.grid(column=0, row=5, sticky="w", pady=(20, 0))
        self._button.grid_remove()

    async def wait_for_login_press(self) -> None:
        # it's only there when there's something to press
        self._button.grid()
        try:
            await super().wait_for_login_press()
        finally:
            self._button.grid_remove()

    def update(self, status: str, user_id: int | None) -> None:
        super().update(status, user_id)
        self._lamp.set(f"Twitch {status}", user_id is not None)


class Connections:
    """There can be several of them, but one is usually enough."""

    def __init__(self, manager: gui.GUIManager, footer: ttk.Frame) -> None:
        self._lamp = Lamp(manager.look, footer, 1)
        self._items: dict[int, tuple[str, int]] = {}
        self._update()

    def update(self, idx: int, status: str | None = None, topics: int | None = None) -> None:
        if status is None and topics is None:
            raise TypeError("You need to provide at least one of: status, topics")
        old_status, old_topics = self._items.get(idx, (_("gui", "websocket", "disconnected"), 0))
        self._items[idx] = old_status if status is None else status, old_topics if topics is None else topics
        self._update()

    def remove(self, idx: int) -> None:
        if idx in self._items:
            del self._items[idx]
            self._update()

    def _update(self) -> None:
        connected = _("gui", "websocket", "connected")
        states = [status for status, topics in self._items.values()] or [_("gui", "websocket", "disconnected")]
        problem = next((status for status in states if status != connected), None)
        text = problem or connected
        if self._items:
            topics = sum(topics for status, topics in self._items.values())
            text += f" {topics} / {len(self._items) * WS_TOPICS_LIMIT}"
        self._lamp.set(text, problem is None)


class Progress(gui.CampaignProgress):
    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, card: ttk.Frame) -> None:
        look = manager.look
        # this one is for the small view
        self.short_time = tk.StringVar(card)
        self._title = ShortLabel(card, style="Twitch.TLabel", font=look.fonts["title"])
        self._title.grid(column=0, row=1, sticky="ew", pady=(16, 0))
        self._time = BigTime(card, "Twitch")
        self._time.grid(column=0, row=2, sticky="ew")
        self._bar = Bar(card, "Twitch", "twitch")
        self._bar.grid(column=0, row=3, sticky="ew", pady=(12, 8))
        numbers = look.frame(card, "Twitch")
        numbers.grid(column=0, row=4, sticky="ew")
        numbers.columnconfigure(0, weight=1)
        self._percentage = look.label(numbers, "Twitch", font="strong")
        self._percentage.grid(column=0, row=0, sticky="w")
        self._minutes = look.label(numbers, "Twitch", role="Muted")
        self._minutes.grid(column=1, row=0)
        # the rewards stay at the bottom, and scroll when there isn't enough space
        rewards = look.frame(card, "Twitch")
        rewards.grid(column=0, row=6, sticky="sew", pady=(24, 0))
        card.rowconfigure(6, weight=1)
        rewards.rowconfigure(1, weight=1)
        rewards.columnconfigure(0, weight=1)
        self._campaign = ShortLabel(rewards, style="Twitch.TLabel", font=look.fonts["strong"])
        self._campaign.grid(column=0, row=0, sticky="ew", pady=(0, 6))
        self._claimed = look.label(rewards, "Twitch", role="Muted")
        self._claimed.grid(column=1, row=0, pady=(0, 6))
        self._rewards = RowList(rewards, "Twitch", margin=card)
        self._rewards.grid(column=0, row=1, columnspan=2, sticky="nsew")
        super().__init__(manager, ttk.Frame(spare))

    def _update_time(self, seconds: int | None = None) -> None:
        super()._update_time(seconds)
        time, campaign_time, claimed = '', '', ''
        if self._drop is not None:
            campaign = self._drop.campaign
            time, campaign_time = (self._find_time(self._vars[key]["remaining"]) for key in ("drop", "campaign"))
            claimed = f"{campaign.claimed_drops} / {campaign.total_drops} ・ 残り {campaign_time}"
        self._time.set(time)
        self._claimed.config(text=claimed)
        self.short_time.set(f"残り {time}" if time else '')

    @staticmethod
    def _find_time(variable: tk.StringVar) -> str:
        # the words around it depend on the language
        match = re.search(r"\d+:\d\d:\d\d", variable.get())
        assert match is not None
        return match[0]

    def display(self, drop: TimedDrop | None, *, countdown: bool = True, subone: bool = False) -> None:
        super().display(drop, countdown=countdown, subone=subone)
        # there's a space at the start, and the small view would show it
        percentage = self._vars["drop"]["percentage"]
        percentage.set(percentage.get().strip())
        self.refresh()

    def refresh(self) -> None:
        drop = self._drop
        if drop is None:
            self._title.set(NOTHING)
            self._bar.set(0)
            self._percentage.config(text='')
            self._minutes.config(text='')
            self._campaign.set('')
            self._rewards.show([])
            self._manager.tabs.switch.set("Twitch", '')
            return
        self._title.set(drop.rewards_text())
        self._bar.set(drop.progress)
        self._percentage.config(text=f"{drop.progress:.1%}")
        self._minutes.config(text=f"{drop.current_minutes} / {drop.required_minutes} 分")
        self._campaign.set(drop.campaign.name)
        self._rewards.show([self._make_row(other, other is drop) for other in drop.campaign.drops], drop.rewards_text())
        self._manager.tabs.switch.set("Twitch", f"{drop.progress:.0%}")

    @staticmethod
    def _make_row(drop: TimedDrop, current: bool) -> Row:
        name = drop.rewards_text() or drop.name
        if drop.is_claimed:
            return Row(name, icon="done", icon_color="muted", color="muted", cells=(Cell("受け取り済み", "muted"),))
        elif drop.can_claim:
            return Row(name, icon="gift", icon_color="twitch", strong=True, cells=(Cell("受け取っています"),))
        elif current:
            return Row(
                name, icon="now", icon_color="twitch", strong=True, cells=(Cell(f"{drop.progress:.1%}", strong=True),)
            )
        return Row(name, icon="later", icon_color="muted", color="muted", cells=(Cell(f"{drop.progress:.1%}", "muted"),))


#######################
# NEXT TO THE CARD    #
#######################


class Channels:
    """The one that's being watched comes first."""
    COLUMNS = 0.76, 1

    def __init__(self, manager: gui.GUIManager, side: ttk.Frame) -> None:
        look = manager.look
        self._twitch = manager._twitch
        self._channels: dict[str, Channel] = {}
        self._watching: str | None = None
        self._selected: str | None = None
        self._planned = False
        look.label(side, "Plate", "配信", font="heading").grid(column=0, row=0, sticky="w", padx=12)
        head = look.frame(side, "Plate", padding=(12, 0))
        head.grid(column=0, row=1, sticky="ew")
        head.columnconfigure(0, weight=1)
        for column, key in enumerate(("channel", "viewers")):
            look.label(
                head, "Plate", _("gui", "channels", "headings", key), role="Muted"
            ).grid(column=column, row=0, sticky="w", pady=(4, 6))
        self.list = RowList(side, "Plate", self.COLUMNS, pad=12, height=6 * 44, margin=side)
        self.list.grid(column=0, row=2, sticky="nsew")
        # a larger window leaves more space for the output too
        side.rowconfigure(2, weight=3)
        side.rowconfigure(3, weight=1)

    def display(self, channel: Channel, *, add: bool = False) -> None:
        if add or channel.iid in self._channels:
            self._channels[channel.iid] = channel
            self._plan()

    def remove(self, channel: Channel) -> None:
        del self._channels[channel.iid]
        self._plan()

    def clear(self) -> None:
        self._channels.clear()
        self._selected = None
        self._plan()

    def set_watching(self, channel: Channel) -> None:
        self._watching = channel.iid
        self._plan()

    def clear_watching(self) -> None:
        self._watching = None
        self._plan()

    def get_selection(self) -> Channel | None:
        return self._channels.get(self._selected) if self._selected is not None else None

    def clear_selection(self) -> None:
        self._selected = None

    def switch(self, iid: str) -> None:
        # the client asks for it as soon as it gets there
        self._selected = iid
        self._twitch.state_change(State.CHANNEL_SWITCH)()

    def _plan(self) -> None:
        # there can be almost two hundred of them, which are all added at once
        if not self._planned:
            self._planned = True
            self.list.after_idle(self.refresh)

    def refresh(self) -> None:
        self._planned = False
        self.list.show([
            self._make_row(channel) for channel in sorted(
                self._channels.values(), key=lambda channel: channel.iid != self._watching
            )
        ])

    def _make_row(self, channel: Channel) -> Row:
        viewers = Cell(f"{channel.viewers:,}" if channel.viewers is not None else '')
        if channel.iid == self._watching:
            return Row(
                channel.name, icon="live", icon_color="twitch", strong=True, raised=True, height=44,
                cells=(Cell("視聴中", "twitch", True), viewers),
            )
        elif channel.online and self._twitch.can_watch(channel):
            return Row(channel.name, height=44, cells=(
                Action(partial(self.switch, channel.iid), _("gui", "channels", "switch"), key=channel.iid), viewers
            ))
        if not channel.online:
            state = _("gui", "channels", "pending" if channel.pending_online else "offline")
            # without the symbol at the end
            viewers, reason = Cell(re.sub(r"\s*[^\w\s]+$", '', state), "muted"), ''
        else:
            reason = "Drops なし" if not channel.drops_enabled else str(channel.game or '')
        return Row(channel.name, color="muted", height=44, cells=(Cell(reason, "muted"), viewers))


class Output(gui.ConsoleOutput):
    """It's a part of the page for Twitch. On the other one, there's only its last line until it's opened."""
    LINES = 4
    NOTICE_LINES = 9

    def __init__(self, manager: gui.GUIManager, body: ttk.Frame, side: ttk.Frame) -> None:
        self._look = look = manager.look
        self._pages = manager.tabs
        self._side = side
        self._notice_shown = False
        self._place: tuple[ttk.Frame, ttk.Frame] | None = None
        # it moves from one page to the other, so it can't belong to them
        self._frame = frame = look.frame(body, "Plate")
        frame.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)
        head = look.frame(frame, "Plate", padding=(12, 0))
        head.grid(column=0, row=0, sticky="ew")
        head.columnconfigure(0, weight=1)
        look.label(head, "Plate", _("gui", "output"), font="heading").grid(column=0, row=0, sticky="w")
        self._errors_only = tk.IntVar(body, 0)
        ttk.Checkbutton(
            head, text="エラーだけ表示", variable=self._errors_only, command=self._update_filter,
            style="Plate.TCheckbutton",
        ).grid(column=1, row=0, padx=12)
        look.button(
            head, "Plate", "記録のフォルダを開く", icon="folder", command=self._open_logs
        ).grid(column=2, row=0)
        self._close = look.button(head, "Plate", "閉じる", command=self.close)
        self._close.grid(column=3, row=0, padx=(8, 0))
        self._text = text = tk.Text(
            frame, width=1, height=self.LINES, wrap="char", state="disabled", exportselection=False, borderwidth=0,
            highlightthickness=0, padx=12, pady=0, spacing1=4, spacing3=4, cursor="arrow", font=look.fonts["text"],
        )
        text.grid(column=0, row=1, sticky="nsew", pady=(4, 0))
        scroll = Scroll(text, "Plate", text.yview, body)
        text.config(yscrollcommand=scroll.set)
        # everything after the time is aligned, even when it goes on in the next line
        indent = look.fonts["text"].measure("00:00:00") + 12
        text.config(tabs=(indent,))
        for tag in ("normal", "error"):
            text.tag_configure(tag, lmargin2=indent)
        text.bind("<<ThemeChanged>>", lambda event: self._paint(), True)
        self._paint()
        self._pages.add_view_event(lambda event: self.close())

    def _paint(self) -> None:
        colors = self._look.colors
        self._text.config(
            background=colors["plate"], foreground=colors["ink"], insertbackground=colors["ink"],
            selectbackground=self._look.mix(("focus", 0.45), "Plate"), selectforeground=colors["ink"],
        )
        self._text.tag_configure("error", foreground=colors["bad"])
        self._text.tag_configure("stamp", foreground=colors["muted"])
        self._text.tag_raise("sel")

    def print(self, message: str, *, error: bool = False) -> None:
        # the output gets shown to others too, for example as a screenshot
        message = logs.mask(message)
        stamp, tag = datetime.now().strftime("%X"), "error" if error else "normal"
        self._text.config(state="normal")
        for line in message.split('\n'):
            self._text.insert("end", f"{stamp}\t", (tag, "stamp"), f"{line}\n", tag)
        self._text.config(state="disabled")
        if not self._notice_shown:
            # there's always an empty line at the very end
            self._text.see("end-2c")
        if self._place is not None:
            self._stamp.config(text=stamp)
            self._last.set(message)

    def show_notice(self, message: str) -> None:
        # all of it has to be visible, because that's what the user is asked for
        self._text.config(height=self.NOTICE_LINES)
        super().show_notice(message)

    # the page for Kick

    def add_place(self, page: ttk.Frame, side: ttk.Frame) -> None:
        self._place = page, side
        self._line = line = self._look.frame(side, "Plate", padding=(12, 0))
        line.grid(column=0, row=9, sticky="sew", pady=(12, 0))
        side.rowconfigure(9, weight=1)
        line.columnconfigure(1, weight=1)
        self._stamp = self._look.label(line, "Plate", role="Muted")
        self._stamp.grid(column=0, row=0, padx=(0, 12))
        self._last = ShortLabel(line, style="Plate.TLabel")
        self._last.grid(column=1, row=0, sticky="ew")
        self._look.button(
            line, "Plate", f"{_('gui', 'output')}を開く", command=self.open
        ).grid(column=2, row=0, padx=(12, 0))

    def open(self) -> None:
        assert self._place is not None
        page, side = self._place
        side.grid_remove()
        self._frame.grid(in_=page, column=1, row=0, sticky="nsew", padx=(0, EDGE), pady=(4, EDGE))
        self._frame.lift()
        self._close.grid()
        self._text.see("end")

    def close(self) -> None:
        """Back to where it's usually at"""
        self._close.grid_remove()
        self._frame.grid(in_=self._side, column=0, row=3, sticky="nsew", padx=0, pady=(16, 0))
        self._frame.lift()
        if self._place is not None:
            self._place[1].grid()
