"""
The pages for the inventory and for the settings. Like in window.py, the classes from gui.py do the actual work.
"""
from __future__ import annotations

import re
import sys
import asyncio
import logging
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from functools import partial
from contextlib import suppress
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from yarl import URL
from PIL.ImageTk import PhotoImage

import gui
import shortcut
from translate import _
from cookie_store import delete_cookies
from constants import COOKIES_PATH, IS_PACKAGED, State
from exceptions import ExitRequest
from version import JP_VERSION, __version__
from texts import (
    CLAIM_URL, KICK_SIGN_OUT, KICK_WARNING, OPEN_CLAIM_PAGE, TWITCH_FILE_PROBLEM, TWITCH_SIGN_OUT,
    TWITCH_SIGN_OUT_PROBLEM
)
from widgets import GAP, Account, LongLabel, Scroll, Section, Segments, ShortLabel, on_wheel, set_shown

if TYPE_CHECKING:
    from PIL.Image import Image
    from look import Look
    from inventory import DropsCampaign, TimedDrop
    from kick_drops import CampaignState, RewardState


logger = logging.getLogger("TwitchDrops")

EDGE = 16
FOCUS_SPACE = 24  # around the widget that the keyboard has got to
TILE_WIDTH = 132
MAX_NAMES = 5
SETTINGS_WIDTH = 760
AUTOSTART_WAYS = "しない", "窓を開く", "トレイに入れる"
RELOAD_DELAY = 1000  # ms
REVOKE_TIME = 15  # seconds
PROXY_TEXT = "会社や学校などで要るときだけ入れます。変えると、Twitch につなぎ直します。"
PROXY_PROBLEM = "形が違うので、変えていません。「http://アドレス:ポート」の形で入れてください。"
PROJECT_URL = "https://github.com/maco165/rust-drops-miner-jp"


def _is_proxy(text: str) -> bool:
    """The same as what's asked for when it's saved"""
    try:
        url = URL(text)
        return url.host is not None and url.port is not None
    except ValueError:
        return False


class ScrollPage(tk.Canvas):
    """Whatever is inside of it can be higher than the window, but not wider."""

    def __init__(self, look: Look, master: tk.Misc) -> None:
        super().__init__(master, borderwidth=0, highlightthickness=0, width=1, height=1)
        self._look = look
        self.inside = look.frame(self, "Plate", padding=(EDGE, 0))
        self._window = self.create_window(0, 0, anchor="nw", window=self.inside)
        self._scroll = Scroll(self, "Plate", self.yview)
        self.configure(yscrollcommand=self._scroll.set, yscrollincrement=12)
        self._height = 0
        self.bind("<Configure>", self._resize)
        self.inside.bind("<Configure>", lambda event: self._set_height(event.height))
        # Tk hides it, and doesn't tell its new height, when it's so short that it has been scrolled out of view
        self.inside.bind("<Unmap>", lambda event: self._set_height(self.inside.winfo_reqheight()))
        self.bind("<<ThemeChanged>>", lambda event: self._paint())
        on_wheel(self, lambda step: self.yview_scroll(step * 4, "units"))
        self.bind_all("<FocusIn>", self._follow, True)
        self._paint()

    def _resize(self, event: tk.Event[ScrollPage]) -> None:
        self.itemconfigure(self._window, width=event.width)
        self._set_height(self._height)

    def _set_height(self, height: int) -> None:
        self._height = height
        # Tk lets everything move down otherwise, when there's not enough to fill the window
        self.configure(scrollregion=(0, 0, 1, max(height, self.winfo_height())))

    def _follow(self, event: tk.Event[tk.Misc]) -> None:
        """The keyboard can get to something that's out of view."""
        if self.winfo_ismapped() and str(event.widget).startswith(f"{self.inside}."):
            top = event.widget.winfo_rooty() - self.inside.winfo_rooty() - FOCUS_SPACE
            bottom = top + event.widget.winfo_height() + 2 * FOCUS_SPACE
            first, height = self.canvasy(0), self.winfo_height()
            if top < first or bottom > first + height:
                self.yview_moveto(max(0, top if top < first else bottom - height) / max(1, self._height))

    def _paint(self) -> None:
        self.configure(background=self._look.colors["plate"])


################
# INVENTORY    #
################


class RewardTile(ttk.Frame):
    """Usually there's only one picture with its name, and how far it is below that."""

    def __init__(self, look: Look, master: ttk.Frame, parts: list[tuple[str, PhotoImage]]) -> None:
        super().__init__(master, style="Raised.TFrame")
        self.columnconfigure(0, minsize=TILE_WIDTH)
        self.pictures: list[ttk.Label] = []
        for row, (name, image) in enumerate(parts):
            picture = look.label(
                self, "Raised", name, image=image, compound="top", wraplength=TILE_WIDTH - 8, justify="center",
                anchor="n",
            )
            picture.grid(column=0, row=row)
            self.pictures.append(picture)
        self.state_label = look.label(self, "Raised", justify="center")
        self.state_label.grid(column=0, row=len(parts))


class CampaignCard(ttk.Frame):
    """A campaign with its rewards. It looks the same for Twitch and for Kick."""

    def __init__(
        self, look: Look, master: ttk.Frame, row: int, name: str, starts_at: datetime, ends_at: datetime,
        channels: list[str],
    ) -> None:
        super().__init__(master, style="Card.Raised.TFrame", padding=16)
        self._look = look
        self.grid(column=0, row=row, sticky="ew", pady=(0, 12))
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        self._picture = ttk.Label(self, style="Raised.TLabel")
        self._picture.grid(column=0, row=0, rowspan=2, sticky="n", padx=(0, 16))
        self.head = head = look.frame(self, "Raised")
        head.grid(column=1, row=0, sticky="ew")
        head.columnconfigure(2, weight=1)
        title = ShortLabel(head, style="Raised.TLabel", font=look.fonts["section"])
        title.set(name)
        title.grid(column=0, row=0, columnspan=3, sticky="ew")
        self.status = look.label(head, "Raised", font="strong")
        self.status.grid(column=0, row=1, padx=(0, GAP))
        gui.MouseOverLabel(
            head,
            text=_("gui", "inventory", "ends").format(time=f"{ends_at.astimezone():%Y-%m-%d %H:%M}"),
            alt_text=_("gui", "inventory", "starts").format(time=f"{starts_at.astimezone():%Y-%m-%d %H:%M}"),
            reverse=starts_at > datetime.now(timezone.utc),
            style="Muted.Raised.TLabel",
        ).grid(column=1, row=1, padx=(0, GAP))
        if not channels:
            channels = [_("gui", "inventory", "all_channels")]
        elif len(channels) > MAX_NAMES:
            channels = channels[:MAX_NAMES - 1] + [
                _("gui", "inventory", "and_more").format(amount=len(channels) - MAX_NAMES + 1)
            ]
        allowed = ShortLabel(head, style="Muted.Raised.TLabel")
        allowed.set(f"{_('gui', 'inventory', 'allowed_channels')}{'、'.join(channels)}")
        allowed.grid(column=0, row=2, columnspan=3, sticky="ew", pady=(2, 0))
        self._tiles = look.frame(self, "Raised")
        self._tiles.grid(column=1, row=1, sticky="nsew", pady=(12, 0))
        self._tiles.bind("<Configure>", lambda event: self._arrange(event.width))

    def set_status(self, name: str) -> None:
        role = {"active": "Good", "upcoming": "Rust", "expired": "Muted"}[name]
        self.status.config(text=_("gui", "inventory", "status", name), style=f"{role}.Raised.TLabel")

    def add_link(self, text: str, link: str, role: str) -> None:
        gui.LinkLabel(
            self.head, link=link, text=text, padding=0, style=f"{role}.Raised.TLabel", font=self._look.fonts["link"]
        ).grid(column=2, row=1, sticky="w")

    def set_picture(self, image: PhotoImage) -> None:
        self._picture.config(image=image)

    def add_reward(self, *parts: tuple[str, PhotoImage]) -> RewardTile:
        tile = RewardTile(self._look, self._tiles, list(parts))
        self._arrange(self._tiles.winfo_width())
        return tile

    def _arrange(self, width: int) -> None:
        """As many in a row as there's space for"""
        columns = max(1, width // (TILE_WIDTH + GAP))
        for index, tile in enumerate(self._tiles.winfo_children()):
            tile.grid(
                column=index % columns, row=index // columns, sticky="n", padx=(0, GAP),
                pady=(0 if index < columns else GAP, 0),
            )


class InventoryPage(gui.InventoryOverview):
    FILTERS = "not_linked", "upcoming", "expired", "finished"

    def __init__(self, manager: gui.GUIManager, master: ttk.Frame) -> None:
        self._look = look = manager.look
        self._manager = manager
        self._cache = manager._cache
        self._settings = manager._twitch.settings
        # what has been claimed already is worth a look too, for as long as the campaign goes on
        self._filters = {name: tk.IntVar(master, name != "expired") for name in self.FILTERS}
        # there's only one game, so none can be excluded
        self._filters["excluded"] = tk.IntVar(master, 0)
        manager.tabs.add_view_event(self._on_tab_switched)
        master.rowconfigure(1, weight=1)
        master.columnconfigure(0, weight=1)
        top = look.frame(master, "Plate", padding=(EDGE + 12, 8, EDGE, 16))
        top.grid(column=0, row=0, sticky="ew")
        look.label(
            top, "Plate", _("gui", "inventory", "filter", "show"), role="Muted"
        ).grid(column=0, row=0, padx=(0, 12))
        for column, name in enumerate(self.FILTERS, 1):
            ttk.Checkbutton(
                top, text=_("gui", "inventory", "filter", name), variable=self._filters[name], command=self.refresh,
                style="Plate.TCheckbutton",
            ).grid(column=column, row=0, padx=(0, 20))
        self._page = page = ScrollPage(look, master)
        page.grid(column=0, row=1, sticky="nsew")
        page.inside.columnconfigure(0, weight=1)
        self._empty = look.label(
            page.inside, "Plate", "条件に合うキャンペーンはありません。", role="Muted", padding=(12, 8)
        )
        self._empty.grid(column=0, row=0, sticky="w")
        self._headings: dict[str, ttk.Label] = {}
        self._sections: dict[str, ttk.Frame] = {}
        for index, platform in enumerate(("Twitch", "Kick")):
            self._headings[platform] = heading = look.label(
                page.inside, "Plate", platform, font="heading", image=look.icon("square", platform.lower()),
                compound="left", padding=(8, 0, 0, 8),
            )
            heading.grid(column=0, row=1 + 2 * index, sticky="w")
            self._sections[platform] = section = look.frame(page.inside, "Plate")
            section.grid(column=0, row=2 + 2 * index, sticky="ew")
            section.columnconfigure(0, weight=1)
        self._campaigns: dict[DropsCampaign, gui.CampaignDisplay] = {}
        self._drops: dict[str, ttk.Label] = {}
        self._kick: tuple[CampaignState, ...] = ()
        self._kick_cards: dict[str, tuple[CampaignCard, list[RewardTile]]] = {}
        self._kick_pictures: dict[str, PhotoImage] = {}
        # comes from Twitch, but it's the same game on Kick
        self._game_picture: PhotoImage | None = None
        self._canvas_update()

    def _canvas_update(self, event: object = None) -> None:
        # the page notices changes by itself, so this is left for what's around the campaigns
        cards = {
            "Twitch": [entry["frame"] for entry in self._campaigns.values()],
            "Kick": [card for card, _tiles in self._kick_cards.values()],
        }
        for platform, frames in cards.items():
            shown = any(frame.winfo_manager() for frame in frames)
            set_shown(self._headings[platform], shown)
            set_shown(self._sections[platform], shown)
        set_shown(self._empty, not any(heading.winfo_manager() for heading in self._headings.values()))

    def refresh(self) -> None:
        for campaign, entry in self._campaigns.items():
            self._set_status(campaign, entry["frame"])
            self._update_visibility(campaign)
        self._update_kick()
        self._canvas_update()

    def clear(self) -> None:
        for entry in self._campaigns.values():
            entry["frame"].destroy()
        self._drops.clear()
        self._campaigns.clear()
        self._canvas_update()

    # Twitch

    @staticmethod
    def _set_status(campaign: DropsCampaign, card: CampaignCard) -> None:
        card.set_status("active" if campaign.active else "upcoming" if campaign.upcoming else "expired")

    async def add_campaign(self, campaign: DropsCampaign) -> None:
        card = CampaignCard(
            self._look, self._sections["Twitch"], len(self._campaigns), campaign.name, campaign.starts_at,
            campaign.ends_at, [channel.name for channel in campaign.allowed_channels],
        )
        self._set_status(campaign, card)
        # NOTE: this has to be there before anything is awaited, because it's what the next row depends on
        self._campaigns[campaign] = {"frame": card, "status": card.status}
        self._canvas_update()
        if campaign.eligible:
            self._look.label(
                card.head, "Raised", _("gui", "inventory", "status", "linked"), role="Good"
            ).grid(column=2, row=1, sticky="w")
        else:
            card.add_link(_("gui", "inventory", "status", "not_linked"), campaign.link_url, "Bad")
        self._game_picture = picture = await self._cache.get(campaign.image_url, size=(108, 144))
        for other in (card, *(kick_card for kick_card, _tiles in self._kick_cards.values())):
            other.set_picture(picture)
        for drop in campaign.drops:
            images = await asyncio.gather(
                *(self._cache.get(benefit.image_url, (80, 80)) for benefit in drop.benefits)
            )
            self._drops[drop.id] = label = card.add_reward(
                *((benefit.name, image) for benefit, image in zip(drop.benefits, images))
            ).state_label
            self.update_progress(drop, label)
        self._update_visibility(campaign)
        self._canvas_update()

    def update_progress(self, drop: TimedDrop, label: ttk.Label) -> None:
        super().update_progress(drop, label)
        # those colours are made for another background
        role = "Good" if drop.is_claimed else "Rust" if drop.can_claim else "Muted"
        label.config(foreground='', style=f"{role}.Raised.TLabel")

    def update_drop(self, drop: TimedDrop) -> None:
        super().update_drop(drop)
        self._manager.progress.refresh()

    # Kick

    def show_kick(self, states: tuple[CampaignState, ...]) -> None:
        """This happens once a second, but only a few of these times are different."""
        if states != self._kick:
            before, self._kick = [state.campaign for state in self._kick], states
            if [state.campaign for state in states] != before:
                self._add_kick()
            self._update_kick()
            self._canvas_update()

    def _add_kick(self) -> None:
        for card, _tiles in self._kick_cards.values():
            card.destroy()
        self._kick_cards.clear()
        for row, state in enumerate(self._kick):
            campaign = state.campaign
            card = CampaignCard(
                self._look, self._sections["Kick"], row, campaign.name, campaign.starts_at, campaign.ends_at,
                sorted(campaign.channels),
            )
            card.set_picture(self._game_picture or self._look.tile(108, 144, "square", "kick"))
            card.add_link(OPEN_CLAIM_PAGE, CLAIM_URL, "Link")
            # their own pictures come a bit later, when they're there for the first time
            instead = self._look.tile(80, 80, "gift", "ink")
            self._kick_cards[campaign.id] = card, [
                card.add_reward((reward.name, self._kick_pictures.get(reward.picture, instead)))
                for reward in campaign.rewards
            ]

    def show_kick_pictures(self, pictures: dict[str, Image]) -> None:
        for path, picture in pictures.items():
            self._kick_pictures[path] = PhotoImage(picture, master=self._page)
        for state in self._kick:
            for reward, tile in zip(state.campaign.rewards, self._kick_cards[state.campaign.id][1]):
                if (picture := self._kick_pictures.get(reward.picture)) is not None:
                    tile.pictures[0].config(image=picture)

    def _update_kick(self) -> None:
        now = datetime.now(timezone.utc)
        for state in self._kick:
            card, tiles = self._kick_cards[state.campaign.id]
            upcoming, expired = state.campaign.starts_at > now, state.campaign.ends_at <= now
            card.set_status("upcoming" if upcoming else "expired" if expired else "active")
            set_shown(card, not (
                upcoming and not self._filters["upcoming"].get()
                or expired and not self._filters["expired"].get()
                or state.finished and not self._filters["finished"].get()
            ))
            for reward, tile in zip(state.rewards, tiles):
                text, role = self._describe(reward)
                tile.state_label.config(text=text, style=f"{role}.Raised.TLabel")

    @staticmethod
    def _describe(reward: RewardState) -> tuple[str, str]:
        """In the same words as for Twitch, and the role of the label"""
        if reward.claimed:
            return _("gui", "inventory", "status", "claimed"), "Good"
        elif reward.ready:
            return _("gui", "inventory", "status", "ready_to_claim"), "Rust"
        elif reward.progress:
            return _("gui", "inventory", "percent_progress").format(
                percent=f"{reward.progress:.1%}", minutes=reward.minutes
            ), "Muted"
        return _("gui", "inventory", "minutes_progress").format(minutes=reward.minutes), "Muted"


###############
# SETTINGS    #
###############


def _name(*path: str) -> str:
    """The texts of the original application end with a colon."""
    return _("gui", "settings", *path).strip().rstrip(':：')


class SettingsPage(gui.SettingsPanel):
    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, master: ttk.Frame) -> None:
        super().__init__(manager, ttk.Frame(spare))
        self._look = look = manager.look
        self._reload_timer: str | None = None
        master.rowconfigure(0, weight=1)
        master.columnconfigure(0, weight=1)
        page = ScrollPage(look, master)
        page.grid(column=0, row=0, sticky="nsew", pady=(4, 0))
        # in the middle, and not wider than what's easy to read
        page.inside.columnconfigure((0, 2), weight=1)
        page.inside.columnconfigure(1, minsize=SETTINGS_WIDTH)
        everything = look.frame(page.inside, "Plate", padding=(0, 8, 0, 40))
        everything.grid(column=1, row=0, sticky="ew")
        everything.columnconfigure(0, weight=1)

        section = Section(everything, "アカウント")
        self.accounts = {"Twitch": Account(
            section, "Twitch", TWITCH_SIGN_OUT, lambda: manager.login.press(), lambda: manager.help.invalidate_token()
        )}
        if sys.platform == "win32":
            self.accounts["Kick"] = Account(
                section, "Kick", KICK_SIGN_OUT, lambda: manager.kick.sign_in(), lambda: manager.kick.sign_out()
            )
        for account in self.accounts.values():
            section.add_widget(account)
        if sys.platform == "win32":
            section.add_note(KICK_WARNING)
            # what's in there comes from the page for Kick
            self.kick = Section(everything, "Kick")

        section = Section(everything, "起動と表示")
        if sys.platform == "win32" and IS_PACKAGED:
            self._forget_old_autostart()
        option = section.add("自動起動", "パソコンにサインインしたとき、自動で始めます。")
        ways = AUTOSTART_WAYS if gui.HAS_TRAY else AUTOSTART_WAYS[:2]
        self._autostart = option.put(Segments(option, "Plate", ways, self._set_autostart))
        if self._vars["autostart"].get():
            self._autostart.select(2 if gui.HAS_TRAY and self._vars["tray"].get() else 1)
        if shortcut.AVAILABLE:
            option = self._icon_option = section.add(
                "デスクトップのアイコン", "このアプリを開くアイコンを、デスクトップに作ります。"
            )
            option.put(look.button(option, "Plate", "作る", command=self._create_icon))
        self._add_option(section, "compact", "起動時に小さく表示", "進み具合だけの、小さな窓で始めます。")
        if gui.HAS_TRAY:
            self._add_option(
                section, "close_to_tray", "閉じるボタンで最小化",
                "× を押しても終わらず、トレイで動き続けます。終わるときは、トレイのアイコンから「終了」を選びます。",
            )
        section.add_switch(
            _name("general", "dark_mode"), "画面を暗い色にします。", self._vars["dark_mode"], self.update_dark_mode
        )

        section = Section(everything, "お知らせ")
        if gui.HAS_TRAY:
            self._add_option(
                section, "tray_notifications", _name("general", "tray_notifications"),
                "トレイにあるとき、Drops の受け取りを知らせます。",
            )
        if sys.platform == "win32":
            self._add_option(
                section, "taskbar_progress", "タスクバーに進み具合", "タスクバーのアイコンに、進み具合を線で出します。"
            )
        self._add_option(section, "check_updates", "新しい版を確認", "GitHub に新しい版があるか調べます。")

        section = Section(everything, _("gui", "settings", "advanced", "name"))
        option = section.add(_("gui", "settings", "reload"), "キャンペーンと配信を、すぐに調べ直します。")
        option.put(look.button(option, "Plate", _("gui", "settings", "reload"), command=self._reload))
        option = self._proxy_option = section.add("プロキシ", PROXY_TEXT)
        # the original one has written its own placeholder into the variable that it was given
        self._vars["proxy"] = tk.StringVar(option, str(self._settings.proxy))
        self._proxy = option.put(gui.PlaceholderEntry(
            option, validate="focusout", prefill="http://", textvariable=self._vars["proxy"], width=28,
            placeholder="http://アドレス:ポート", placeholdercolor=look.colors["muted"], style="Plate.TEntry",
        ))
        self._proxy.config(validatecommand=self._apply_proxy)
        warning = _("gui", "settings", "advanced", "warning"), _("gui", "settings", "advanced", "warning_text")
        section.add_note(' '.join(warning).replace('\n', ' '), role="Rust", space=(12, 4))
        for name, text in (
            ("enable_badges_emotes", "バッジやエモートがもらえるキャンペーンも、対象にします。"),
            ("available_drops_check", "配信が Drops の対象かどうかを、追加で調べます。"),
        ):
            self._add_option(section, name, _name("advanced", name), text)

        self.about = Section(everything, "この版について")

    def _add_option(self, section: Section, name: str, title: str, text: str) -> None:
        """A switch that's named after the setting it changes"""
        variable = tk.IntVar(section, int(getattr(self._settings, name)))
        section.add_switch(title, text, variable, partial(self.update_option, name, variable))

    def _create_icon(self) -> None:
        try:
            shortcut.create()
        except OSError as exc:
            self._icon_option.set(f"作れませんでした ({type(exc).__name__})。")
        else:
            self._icon_option.set("デスクトップに作りました。フォルダを移したら、もう一度作ってください。")

    def update_option(self, name: str, variable: tk.IntVar) -> None:
        super().update_option(name, variable)
        if name in ("enable_badges_emotes", "available_drops_check"):
            # they decide what's loaded, so that has to be done again. Once is enough for several changes in a row.
            if self._reload_timer is not None:
                self._proxy.after_cancel(self._reload_timer)
            self._reload_timer = self._proxy.after(RELOAD_DELAY, self._reload_twitch)

    def _apply_proxy(self) -> bool:
        before, text = self._settings.proxy, self._proxy.get().strip()
        # the beginning is filled in by itself, so that's the same as nothing
        if not _is_proxy(text) and re.fullmatch(r"(?:https?://)?", text) is None:
            # a typo mustn't end up in connections without a proxy, so nothing changes until it's corrected
            self._proxy_option.set(PROXY_PROBLEM)
            return False
        self._proxy_option.set(PROXY_TEXT)
        valid = gui.proxy_validate(self._proxy, self._settings)
        if self._settings.proxy != before:
            # what's connected already still goes through the old one
            self._manager._twitch.change_state(State.RESTART)
        return valid

    def _forget_old_autostart(self) -> None:
        """If the application was moved, somebody else could put another one to where it has been."""
        with gui.RegistryKey(self.AUTOSTART_KEY) as key:
            try:
                value = str(key.get(self.AUTOSTART_NAME)[1])
            except gui.ValueNotFound:
                return
            # the source version is started in another way, and that one is none of the business of this one
            if (match := re.match(r'"([^"]+\.exe)"', value, re.IGNORECASE)) is None:
                return
            path = Path(match[1])
            # it could also be a place that can't be looked at
            with suppress(OSError):
                # a drive that isn't there right now could come back
                if Path(path.anchor).exists() and not path.exists():
                    key.delete(self.AUTOSTART_NAME)

    def _set_autostart(self) -> None:
        way = self._autostart.index
        self._vars["autostart"].set(way > 0)
        self._vars["tray"].set(way > 1)
        self.update_autostart()

    def _reload_twitch(self) -> None:
        self._reload_timer = None
        self._manager._twitch.change_state(State.INVENTORY_FETCH)

    def _reload(self) -> None:
        self._reload_twitch()
        if self._manager.kick is not None:
            self._manager.kick.load()

    def update_dark_mode(self) -> None:
        super().update_dark_mode()
        # the entry only knows how to use this colour, but not how to change it later on
        self._proxy._ph_color = color = self._look.colors["muted"]
        if self._proxy._ph:
            ttk.Entry.configure(self._proxy, foreground=color)


class About(gui.HelpTab):
    """Who has made it, and where to find help. The original one also knows how to take the login back."""

    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, section: Section, account: Account) -> None:
        super().__init__(manager, ttk.Frame(spare))
        # it can only be pressed while there's a login
        self._invalidate_button = account.sign_out
        self._invalidate_button.config(state="disabled")
        for title, text, links in (
            ("Rust Drops Miner JP", f"v{JP_VERSION} (非公式)", (
                ("GitHub", PROJECT_URL), ("説明書", f"{PROJECT_URL}/blob/kick/docs/usage.md"),
                ("不具合の報告", f"{PROJECT_URL}/issues"),
            )),
            ("元のツール", f"DevilXD さんの TwitchDropsMiner ({__version__}) を元にしています。", (
                ("GitHub", "https://github.com/DevilXD/TwitchDropsMiner"),
                ("寄付", "https://www.buymeacoffee.com/DevilXD"),
            )),
            ("Drops のページ", "受け取ったものを、いつものブラウザで確かめます。", (
                ("Twitch", "https://www.twitch.tv/drops/inventory"), ("Kick", CLAIM_URL),
            )),
        ):
            option = section.add(title, text)
            for column, (name, link) in enumerate(links, 1):
                button = manager.look.button(option, "Plate", name, icon="open", command=partial(gui.webopen, link))
                # it leads to somewhere else, so that's behind the name
                button.config(compound="right", padding=(16, 0, 10, 0))
                option.put(button, column)

    async def _invalidate_token(self) -> None:
        client, auth_state = self._twitch, self._twitch._auth_state
        token, revoked = getattr(auth_state, "access_token", None), False
        # that's what the user wants, no matter what Twitch says, or if the application is closed in the meantime
        with suppress(OSError):
            auth_state.invalidate(delete_cookies=True)
        if not delete_cookies(COOKIES_PATH):
            client.print(TWITCH_FILE_PROBLEM, error=True)
        try:
            # it'd keep on trying for as long as there's no connection
            async with asyncio.timeout(REVOKE_TIME):
                async with client.request("POST", "https://id.twitch.tv/oauth2/revoke", data={
                    "client_id": client._client_type.CLIENT_ID, "token": token
                }) as response:
                    revoked = response.status == 200
        except ExitRequest:
            raise
        except Exception as exc:
            # there are many ways for this to fail, and all of them mean the same
            logger.info(f"The login couldn't be revoked: {type(exc).__name__}")
        if not revoked:
            client.print(TWITCH_SIGN_OUT_PROBLEM, error=True)
        client.change_state(State.RESTART)
