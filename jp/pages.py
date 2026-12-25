"""
The pages for the inventory and for the settings. Like in window.py, the classes from gui.py do the actual work.
"""
from __future__ import annotations

import sys
import asyncio
import tkinter as tk
from tkinter import ttk
from functools import partial
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from PIL.ImageTk import PhotoImage

import gui
from translate import _
from texts import CLAIM_URL
from constants import State
from version import __version__
from widgets import GAP, ChoiceBox, LongLabel, Scroll, ShortLabel, on_wheel, set_shown

if TYPE_CHECKING:
    from PIL.Image import Image
    from look import Look
    from inventory import DropsCampaign, TimedDrop
    from kick_drops import CampaignState, RewardState


EDGE = 16
TILE_WIDTH = 132
MAX_NAMES = 5
PROJECT_URL = "https://github.com/maco165/rust-drops-miner-jp"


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
        self._paint()

    def _resize(self, event: tk.Event[ScrollPage]) -> None:
        self.itemconfigure(self._window, width=event.width)
        self._set_height(self._height)

    def _set_height(self, height: int) -> None:
        self._height = height
        # Tk lets everything move down otherwise, when there's not enough to fill the window
        self.configure(scrollregion=(0, 0, 1, max(height, self.winfo_height())))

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
            card.add_link("受け取りのページを開く", CLAIM_URL, "Link")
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
        master.rowconfigure(0, weight=1)
        master.columnconfigure(0, weight=1)
        page = ScrollPage(look, master)
        page.grid(column=0, row=0, sticky="nsew", pady=(4, 0))
        halves = []
        for column in (0, 1):
            page.inside.columnconfigure(column, weight=1, uniform="half")
            halves.append(half := look.frame(page.inside, "Plate"))
            half.grid(column=column, row=0, sticky="nsew", padx=(EDGE // 2, 0) if column else (0, EDGE // 2))
            half.columnconfigure(0, weight=1)
        left, right = halves

        card = self._add_card(left, _("gui", "settings", "general", "name"))
        look.label(card, "Raised", "言語（再起動が必要）").grid(column=0, row=1, sticky="w")
        ChoiceBox(
            card, "Raised", list(_.languages), self._set_language, textvariable=self._vars["language"], width=14
        ).grid(column=1, row=1, sticky="e", pady=(0, 6))
        options = [("autostart", _name("general", "autostart"), self._vars["autostart"], self.update_autostart)]
        if gui.HAS_TRAY:
            options.append(("tray", _name("general", "tray"), self._vars["tray"], self.update_autostart))
            options.append(self._get_option("tray_notifications", _name("general", "tray_notifications")))
        options.append(
            ("dark_mode", _name("general", "dark_mode"), self._vars["dark_mode"], self.update_dark_mode)
        )
        options.append(self._get_option("compact", "起動時に小さく表示"))
        if sys.platform == "win32":
            options.append(self._get_option("taskbar_progress", "タスクバーに進み具合"))
        options.append(self._get_option("check_updates", "新しい版を確認"))
        self._add_switches(card, 2, options)
        look.label(card, "Raised", _name("general", "proxy")).grid(
            column=0, row=20, columnspan=2, sticky="w", pady=(10, 4)
        )
        # the original one has written its own placeholder into the variable that it was given
        self._vars["proxy"] = tk.StringVar(card, str(self._settings.proxy))
        self._proxy = gui.PlaceholderEntry(
            card, validate="focusout", prefill="http://", textvariable=self._vars["proxy"],
            placeholder="http://username:password@address:port", placeholdercolor=look.colors["muted"],
            style="Raised.TEntry",
        )
        self._proxy.config(validatecommand=partial(gui.proxy_validate, self._proxy, self._settings))
        self._proxy.grid(column=0, row=21, columnspan=2, sticky="ew")

        card = self._add_card(left, _("gui", "settings", "reload"))
        LongLabel(
            card, _name("reload_text"), style="Muted.Raised.TLabel"
        ).grid(column=0, row=1, sticky="ew")
        look.button(
            card, "Raised", _("gui", "settings", "reload"), height=40,
            command=manager._twitch.state_change(State.INVENTORY_FETCH),
        ).grid(column=1, row=1, padx=(GAP, 0))

        if sys.platform == "win32":
            # what's in there comes from the page for Kick
            self.kick = self._add_card(right, "Kick")
        card = self._add_card(right, _("gui", "settings", "advanced", "name"))
        look.label(
            card, "Raised", _("gui", "settings", "advanced", "warning"), role="Rust", font="strong"
        ).grid(column=0, row=1, columnspan=2, sticky="w")
        LongLabel(
            card, _("gui", "settings", "advanced", "warning_text"), style="Muted.Raised.TLabel"
        ).grid(column=0, row=2, columnspan=2, sticky="ew", pady=(0, 6))
        self._add_switches(card, 3, [
            self._get_option(name, _name("advanced", name)) for name in ("enable_badges_emotes", "available_drops_check")
        ])

        self.about = self._add_card(right, "この版について")

    def _add_card(self, half: ttk.Frame, title: str) -> ttk.Frame:
        """Below the ones that are there already"""
        card = self._look.card(half, "Raised", padding=(20, 12, 20, 14))
        card.grid(column=0, row=half.grid_size()[1], sticky="ew", pady=(0, EDGE))
        card.columnconfigure(0, weight=1)
        self._look.label(card, "Raised", title, font="section").grid(
            column=0, row=0, columnspan=2, sticky="w", pady=(0, 6)
        )
        return card

    def _get_option(self, name: str, text: str) -> tuple:
        variable = tk.IntVar(self._look._root, int(getattr(self._settings, name)))
        return name, text, variable, partial(self.update_option, name, variable)

    def _add_switches(self, card: ttk.Frame, row: int, options: list[tuple]) -> None:
        for row, (_name, text, variable, command) in enumerate(options, row):
            ttk.Checkbutton(
                card, text=text, variable=variable, command=command, style="Switch.Raised.TCheckbutton"
            ).grid(column=0, row=row, columnspan=2, sticky="ew", ipady=6)

    def _set_language(self) -> None:
        self._settings.language = self._vars["language"].get()

    def update_dark_mode(self) -> None:
        super().update_dark_mode()
        # the entry only knows how to use this colour, but not how to change it later on
        self._proxy._ph_color = color = self._look.colors["muted"]
        if self._proxy._ph:
            ttk.Entry.configure(self._proxy, foreground=color)


class About(gui.HelpTab):
    """Who has made it, where to find help, and how to take the login back"""
    LINKS = (
        ("元のアプリの作者：", "DevilXD", "https://github.com/DevilXD"),
        ("元のリポジトリ：", "DevilXD/TwitchDropsMiner", "https://github.com/DevilXD/TwitchDropsMiner"),
        ("元の作者への寄付：", "buymeacoffee.com/DevilXD", "https://www.buymeacoffee.com/DevilXD"),
        ("この版 (非公式)：", "maco165/rust-drops-miner-jp", PROJECT_URL),
        ("不具合の報告：", "GitHub の Issues", f"{PROJECT_URL}/issues"),
        ("使い方：", "説明書を開く", f"{PROJECT_URL}/blob/kick/docs/usage.md"),
    )

    def __init__(self, manager: gui.GUIManager, spare: ttk.Frame, card: ttk.Frame) -> None:
        super().__init__(manager, ttk.Frame(spare))
        look = manager.look
        info = look.frame(card, "Raised")
        info.grid(column=0, row=1, columnspan=2, sticky="ew")
        row = 0
        for row, (text, name, link) in enumerate(self.LINKS):
            look.label(info, "Raised", text, role="Muted").grid(column=0, row=row, sticky="w", padx=(0, 8))
            self._add_link(look, info, name, link).grid(column=1, row=row, sticky="w")
        look.label(info, "Raised", "元のツールの版：", role="Muted").grid(column=0, row=(row := row + 1), sticky="w")
        look.label(info, "Raised", __version__).grid(column=1, row=row, sticky="w")
        for key, link in (
            ("inventory", "https://www.twitch.tv/drops/inventory"), ("campaigns", "https://www.twitch.tv/drops/campaigns")
        ):
            self._add_link(look, info, _("gui", "help", "links", key), link).grid(
                column=0, row=(row := row + 1), columnspan=2, sticky="w"
            )
        LongLabel(
            card, _("gui", "help", "invalidate", "text").rstrip(':：'), style="Muted.Raised.TLabel"
        ).grid(column=0, row=2, sticky="ew", pady=(12, 0))
        self._invalidate_button = look.button(
            card, "Raised", _("gui", "help", "invalidate", "button"), height=40, command=self.invalidate_token,
            state="disabled",
        )
        self._invalidate_button.grid(column=1, row=2, padx=(GAP, 0), pady=(12, 0))

    @staticmethod
    def _add_link(look: Look, master: ttk.Frame, text: str, link: str) -> ttk.Label:
        return gui.LinkLabel(master, text=text, link=link, style="Link.Raised.TLabel", font=look.fonts["link"], padding=0)
