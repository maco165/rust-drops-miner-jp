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
from datetime import datetime, timezone
from functools import partial
from typing import Any, TYPE_CHECKING

import gui
import logs
from look import LIGHT, Look, get_look
from shapes import draw_logo
from translate import _
from compact import CompactView
from taskbar import TaskbarProgress
from pages import About, InventoryPage, SettingsPage
from texts import ALL_CLAIMED, CLAIMED, FINISHED, NOTHING, NO_CAMPAIGNS, OPEN_CLAIM_PAGE, TWITCH_HELP, time_left
from constants import WS_TOPICS_LIMIT, State
from widgets import (
    Account, Action, Cell, Lamp, PlatformSwitch, ProgressCard, Row, Scroll, StreamList, make_footer, make_help,
    set_shown,
)
if sys.platform == "win32":
    import winreg
    from kick_tab import KickTab

if TYPE_CHECKING:
    from collections import abc
    from channel import Channel
    from inventory import DropsCampaign, TimedDrop


# it's only there to look like the one for Kick, because that happens by itself here
CLAIM_ROW = Row('', height=44, cells=(Action(
    lambda: None, OPEN_CLAIM_PAGE, "open", hint="Twitch の報酬は、自動で受け取ります", enabled=False
),))
EXPLAIN_DELAY = 1500  # ms
SIZE = 1000, 628
MIN_SIZE = 940, 580
EDGE = 16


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
    home, inventory, settings = (look.frame(pages.body, "Plate") for _i in range(3))
    pages.add_tab(home, name="Twitch", platform=True)
    pages.add_tab(inventory, name=_("gui", "tabs", "inventory"))
    pages.add_tab(settings, name=_("gui", "tabs", "settings"))
    manager.kick = None
    manager.settings = SettingsPage(manager, spare, settings)
    accounts = manager.settings.accounts
    manager.help = About(manager, spare, manager.settings.about, accounts["Twitch"])
    manager.inv = InventoryPage(manager, inventory)

    card, side = make_home(home, look, "Twitch")
    footer = make_footer(side)
    manager.output = output = Output(manager, pages.body, home, side)
    progress_card = ProgressCard(card, "Twitch")
    manager.status = Status(progress_card, footer)
    manager.websockets = Connections(footer)
    manager.progress = Progress(manager, spare, progress_card)
    manager.channels = Channels(manager, side)
    manager.login = Login(manager, spare, progress_card, side, footer, accounts["Twitch"])
    manager.compact = CompactView(manager, frame, pages.buttons)

    if sys.platform == "win32":
        kick = look.frame(pages.body, "Plate")
        pages.add_tab(kick, name="Kick", platform=True)
        card, side = make_home(kick, look, "Kick")
        footer = make_footer(side)
        output.add_side(kick, side)
        manager.status.add_version(footer)
        manager.kick = KickTab(
            card, side, footer, accounts["Kick"], manager.settings.kick, Path(gui.WORKING_DIR, "kick"),
            partial(pages.switch.set, "Kick"), manager.inv.show_kick, manager.inv.show_kick_pictures,
        )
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

    @property
    def current(self) -> ttk.Frame:
        return self._pages[self._current][0]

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

    def keep_running(self) -> None:
        """Closing the window has only hidden it. The first time, it says how to really end it."""
        self.minimize()
        settings = self._manager._twitch.settings
        if self.icon is not None and settings.tray_notifications and not settings.tray_explained:
            settings.tray_explained = True
            # the icon needs a moment to get there
            self._manager._root.after(EXPLAIN_DELAY, lambda: self.notify(
                "終わるときは、このアイコンを右クリックして「終了」を選びます。", "トレイで動き続けています"
            ))


##############
# FOR TWITCH #
##############


class Status:
    """What's going on right now, and the version of this build"""

    def __init__(self, card: ProgressCard, footer: ttk.Frame) -> None:
        self.text = ''
        self._card = card
        self._versions: list[ttk.Label] = []
        self.add_version(footer)
        self.clear()

    def add_version(self, footer: ttk.Frame) -> None:
        label = get_look(footer).label(footer, "Plate", role="Muted")
        label.grid(column=2, row=0, sticky="e")
        self._versions.append(label)

    def update(self, text: str) -> None:
        self.text = text = ' '.join(text.split())
        before, after = _("status", "watching").split("{channel}")
        watching = text.startswith(before) and text.endswith(after)
        if watching and not before:
            self._card.show_state(text.removesuffix(after), after, watching=True)
        else:
            self._card.show_state(text, watching=watching)

    def clear(self) -> None:
        self.update('')

    def set_version(self, text: str, link: str | None = None) -> None:
        for label in self._versions:
            label.unbind("<ButtonRelease-1>")
            if link is None:
                label.config(text=text, style="Muted.Plate.TLabel", cursor='')
            else:
                label.config(text=text, style="Link.Plate.TLabel", cursor="hand2")
                label.bind("<ButtonRelease-1>", lambda event: gui.webopen(link))


class Login(gui.LoginForm):
    def __init__(
        self, manager: gui.GUIManager, spare: ttk.Frame, card: ProgressCard, side: ttk.Frame, footer: ttk.Frame,
        account: Account,
    ) -> None:
        self._card = card
        self._account = account
        self._lamp = Lamp(footer, 0)
        self._help = make_help(side, TWITCH_HELP)
        # what the first line on the card says about the login, and what it said before
        self._line, self._before = '', ''
        super().__init__(manager, ttk.Frame(spare))
        self._button = card.add_button(_("gui", "login", "button"), command=self.press, state="disabled")
        # there's usually one from the last time, and that's what it looks for first
        self.update(_("gui", "login", "logging_in"), None)

    def press(self) -> None:
        self._confirm.set()

    async def wait_for_login_press(self) -> None:
        # it's only there when there's something to press
        self._card.show_buttons(self._button)
        self._account.sign_in.config(state="normal")
        try:
            await super().wait_for_login_press()
        finally:
            self._card.show_buttons()
            self._account.sign_in.config(state="disabled")

    def update(self, status: str, user_id: int | None) -> None:
        super().update(status, user_id)
        signed_in, line = user_id is not None, self._manager.status
        self._lamp.set(f"Twitch {status}", signed_in)
        self._account.show(status, signed_in=signed_in)
        set_shown(self._help, status == _("gui", "login", "logged_out"))
        if not signed_in:
            if line.text != self._line:
                self._before = line.text
            line.update(status)
            self._line = line.text
        elif line.text == self._line:
            # it goes on with whatever it was doing
            line.update(self._before)


class Connections:
    """There can be several of them, but one is usually enough."""

    def __init__(self, footer: ttk.Frame) -> None:
        self._lamp = Lamp(footer, 1)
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
    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, card: ProgressCard) -> None:
        self.card = card
        # this one is for the small view
        self.short_time = tk.StringVar(spare)
        super().__init__(manager, ttk.Frame(spare))

    def _update_time(self, seconds: int | None = None) -> None:
        super()._update_time(seconds)
        if self._drop is not None:
            time = self._find_time(self._vars["drop"]["remaining"])
            self.card.time.set(time)
            self.short_time.set(f"残り {time}")
            self._show_rewards(self._drop)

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
            self._show_idle()
            return
        self.card.say('')
        self.card.show_numbers(
            drop.rewards_text(), self.card.time.text, drop.progress, f"{drop.progress:.1%}",
            f"{drop.current_minutes} / {drop.required_minutes} 分",
        )
        self._show_rewards(drop)
        self._manager.tabs.switch.set("Twitch", f"{drop.progress:.0%}")

    def _show_rewards(self, drop: TimedDrop) -> None:
        campaign = drop.campaign
        counts = f"{campaign.claimed_drops} / {campaign.total_drops}"
        self.card.rewards.show([
            Row(campaign.name, strong=True, heading=True, height=30, cells=(
                Cell(f"{counts} ・ 残り {self._find_time(self._vars['campaign']['remaining'])}", "muted"),
            )),
            *(self._make_row(other, other is drop) for other in campaign.drops), CLAIM_ROW,
        ], drop.rewards_text())

    def _show_idle(self) -> None:
        """There's nothing to watch right now, and the inventory knows why."""
        campaigns: list[DropsCampaign] = [
            campaign for campaign in self._manager._twitch.inventory if campaign.active and campaign.required_minutes > 0
        ]
        # the others can't be earned anyway, at least not without linking the account first
        usable = [campaign for campaign in campaigns if campaign.eligible]
        finished = bool(usable) and all(campaign.finished for campaign in usable)
        # the inventory is also empty while it's being loaded
        waiting = self._manager.status.text == _("gui", "status", "idle")
        self.card.say(ALL_CLAIMED if finished else NO_CAMPAIGNS.format("Twitch") if waiting and not campaigns else '')
        self.short_time.set('')
        if finished:
            minutes = usable[0].required_minutes
            self.card.show_numbers(FINISHED, "0:00", 1, "100%", f"{minutes} / {minutes} 分")
            self._manager.tabs.switch.set("Twitch", "100%")
            # the small view takes these
            for name, value in (("rewards", FINISHED), ("percentage", "100%"), ("progress", 1)):
                self._vars["drop"][name].set(value)
            self._vars["campaign"]["name"].set(usable[0].name)
        else:
            self.card.show_numbers(NOTHING, '', 0, '', '')
            self._manager.tabs.switch.set("Twitch", '')
        now, rows = datetime.now(timezone.utc), []
        for campaign in usable:
            left = time_left(campaign.starts_at, campaign.ends_at, now)
            rows.append(Row(campaign.name, strong=True, heading=True, height=30, cells=(Cell(left, "muted"),)))
            rows += [self._make_row(drop, False) for drop in campaign.drops if drop.required_minutes > 0]
        self.card.rewards.show([*rows, CLAIM_ROW])

    @staticmethod
    def _make_row(drop: TimedDrop, current: bool) -> Row:
        name = drop.rewards_text() or drop.name
        if drop.is_claimed:
            return Row(name, icon="done", icon_color="muted", color="muted", cells=(Cell(CLAIMED, "muted"),))
        elif drop.can_claim:
            return Row(name, icon="gift", icon_color="twitch", strong=True, cells=(Cell("受け取っています"),))
        elif current:
            return Row(
                name, icon="now", icon_color="twitch", strong=True, cells=(Cell(f"{drop.progress:.1%}", strong=True),)
            )
        return Row(name, icon="later", icon_color="muted", color="muted", cells=(Cell(f"{drop.progress:.1%}", "muted"),))


class Channels:
    def __init__(self, manager: gui.GUIManager, side: ttk.Frame) -> None:
        self._twitch = manager._twitch
        self._channels: dict[str, Channel] = {}
        self._watching: str | None = None
        self._selected: str | None = None
        self._planned = False
        self.list = StreamList(side)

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
        make = partial(self.list.make_row, channel.name)
        if channel.iid == self._watching:
            return make(channel.viewers, platform="twitch")
        elif channel.online and self._twitch.can_watch(channel):
            return make(channel.viewers, switch=partial(self.switch, channel.iid))
        elif not channel.online:
            state = _("gui", "channels", "pending" if channel.pending_online else "offline")
            # without the symbol at the end
            return make(None, reason=re.sub(r"\s*[^\w\s]+$", '', state))
        return make(channel.viewers, reason="Drops なし" if not channel.drops_enabled else str(channel.game or ''))


##############
# THE OUTPUT #
##############


class Output(gui.ConsoleOutput):
    """It's on both of the pages, always on the one that's shown."""
    LINES = 4
    NOTICE_LINES = 9

    def __init__(self, manager: gui.GUIManager, body: ttk.Frame, page: ttk.Frame, side: ttk.Frame) -> None:
        self._look = look = manager.look
        self._pages = manager.tabs
        self._sides: dict[ttk.Frame, ttk.Frame] = {}
        self._notice_shown = False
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
        self.add_side(page, side)
        self._pages.add_view_event(lambda event: self._follow())

    def add_side(self, page: ttk.Frame, side: ttk.Frame) -> None:
        self._sides[page] = side

    def _follow(self) -> None:
        if (side := self._sides.get(self._pages.current)) is not None:
            self._frame.grid(in_=side, column=0, row=3, sticky="nsew", pady=(16, 0))
            self._frame.lift()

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

    def show_notice(self, message: str) -> None:
        # all of it has to be visible, because that's what the user is asked for
        self._text.config(height=self.NOTICE_LINES)
        super().show_notice(message)
