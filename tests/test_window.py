"""
Checks the window of this build: what it shows, and what happens when it's used. Everything in it is made up.
"""
from __future__ import annotations

import os
import sys
import asyncio
import logging
import tkinter as tk
from collections import abc
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from tkinter.font import Font
from unittest.mock import AsyncMock, MagicMock

import pytest
import aiohttp
from PIL import Image, ImageChops
from PIL.ImageTk import PhotoImage

import gui
import look
import shapes
import instance
import widgets
import settings as settings_module
from settings import Settings
from translate import _
from constants import State
from exceptions import ExitRequest
from widgets import Action, Cell, Row, RowList

if sys.platform == "win32":
    import win32con
    import win32gui

pytestmark = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
TWITCH, INVENTORY, SETTINGS, KICK = range(4)


def settle(widget: tk.Misc) -> None:
    for _i in range(3):
        widget.update()


@pytest.fixture
def run(tmp_path, monkeypatch) -> abc.Callable[..., None]:
    problems: list[BaseException] = []
    # the application only writes these down
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda self, kind, problem, trace: problems.append(problem))
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(gui, "WORKING_DIR", tmp_path)
    _.set_language("日本語")

    def runner(check: abc.Callable[[gui.GUIManager], abc.Awaitable[None]], **options) -> None:
        settings = Settings(SimpleNamespace(tray=False, dump=False, logging_level=40))
        for name, value in options.items():
            setattr(settings, name, value)

        async def main() -> None:
            manager = gui.GUIManager(MagicMock(settings=settings))
            try:
                manager._root.deiconify()
                settle(manager._root)
                await check(manager)
            finally:
                manager.stop()
                manager.close_window()

        asyncio.run(main())
        assert not problems

    yield runner
    _.set_language("English")


@pytest.fixture
def root() -> abc.Iterator[tk.Tk]:
    window = tk.Tk()
    window.geometry("400x300")
    yield window
    window.destroy()


def make_channel(number: int, **options) -> SimpleNamespace:
    values = {"online": True, "pending_online": False, "drops_enabled": True, "game": "Rust", "viewers": 2000 - number}
    return SimpleNamespace(iid=str(number), name=f"channel_{number}", **{**values, **options})


def make_campaign(name: str = "Campaign", **options) -> SimpleNamespace:
    now = datetime.now(timezone.utc)

    class Hashable(SimpleNamespace):
        __hash__ = object.__hash__

    campaign = Hashable(**{
        "name": name, "game": SimpleNamespace(name="Rust"), "active": True, "upcoming": False, "expired": False,
        "finished": False, "eligible": True, "link_url": "https://example.com/", "image_url": "", "allowed_channels": [],
        "starts_at": now, "ends_at": now + timedelta(days=3), "progress": 0.3, "claimed_drops": 1, "total_drops": 3,
        "remaining_minutes": 176, "required_minutes": 240, **options,
    })
    campaign.drops = [
        SimpleNamespace(
            id=f"{name}/{reward}", name=reward, campaign=campaign, benefits=[SimpleNamespace(name=reward, image_url="")],
            rewards_text=lambda reward=reward: reward, is_claimed=claimed, can_claim=False, can_earn=lambda: True,
            required_minutes=required, current_minutes=current, remaining_minutes=required - current,
            progress=current / required, starts_at=campaign.starts_at, ends_at=campaign.ends_at,
        )
        for reward, current, required, claimed in (("Hat", 60, 60, True), ("Box", 64, 120, False), ("Door", 64, 240, False))
    ]
    return campaign


def show(manager: gui.GUIManager, number: int) -> None:
    manager.tabs.show(manager.tabs._pages[number][0])
    settle(manager._root)


def click(widget: tk.Misc, area: tuple[int, int, int, int]) -> None:
    x, y = (area[0] + area[2]) // 2, (area[1] + area[3]) // 2
    for event in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
        widget.event_generate(event, x=x, y=y)
        settle(widget)


def find_all(widget: tk.Misc, kind: str) -> list[tk.Misc]:
    children = widget.winfo_children()
    return [child for child in children if child.winfo_class() == kind] + [
        found for child in children for found in find_all(child, kind)
    ]


##########
# SHAPES #
##########


def test_paths():
    assert shapes.trace("M1 2l3 4H9v-1.5.5z") == [[(1, 2), (4, 6), (9, 6), (9, 4.5), (9, 5), (1, 2)]]
    # half of a circle, on either side
    for sweep, side in ((1, -3), (0, 3)):
        line, = shapes.trace(f"M0 0A3 3 0 0 {sweep} 6 0")
        assert line[-1] == pytest.approx((6, 0)) and max(line, key=lambda point: abs(point[1]))[1] == pytest.approx(side)
    parts = shapes._split([(0, 0), (10, 0)], (4, 2))
    assert parts == [[(0, 0), (4, 0)], [(6, 0), (10, 0)]] or parts == [[(0, 0), (4, 0)], [(6, 0), (10, 0)], [(12, 0)]]


@pytest.mark.parametrize("name", shapes.ICONS)
def test_icons_can_be_seen(name):
    alpha = shapes.draw_icon(name, 20, "#ffffff").getchannel('A')
    left, top, right, bottom = alpha.getbbox()
    assert 1 <= left < right <= 19 and 1 <= top < bottom <= 19
    assert alpha.getextrema()[1] > 200


def test_icon_files_are_up_to_date():
    import icons
    for name, state in icons.STATES.items():
        with Image.open(icons.ROOT / "app" / "icons" / f"{name}.ico") as file:
            assert file.info["sizes"] == {(size, size) for size in icons.SIZES}
            for size in (16, 256):
                expected = shapes.draw_logo(size, state, *shapes.LOGO_COLORS[state == "error"])
                assert ImageChops.difference(file.ico.getimage((size, size)).convert("RGBA"), expected).getbbox() is None


def test_bar():
    colors = "#ff0000", "#00ff00", "#0000ff"
    for share, red in ((0, 0), (0.001, 10), (0.5, 50), (1, 100), (1.7, 100)):
        image = shapes.draw_bar(100, 10, share, *colors)
        assert sum(image.getpixel((x, 5)) == (255, 0, 0) for x in range(100)) == pytest.approx(red, abs=2)


########
# LOOK #
########


def get_contrast(first: str, second: str) -> float:
    def get_light(color: str) -> float:
        parts = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
        red, green, blue = (part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    lights = sorted((get_light(first), get_light(second)), reverse=True)
    return (lights[0] + 0.05) / (lights[1] + 0.05)


@pytest.mark.parametrize("dark", [False, True])
def test_texts_are_readable(root, dark):
    theme = look.Look(root, dark=dark)
    lookup = theme.style.lookup
    for surface in look.SURFACES:
        for role in ('', "Muted.", "Link.") + (("Hint.",) if surface in ("Plate", "Raised") else ()):
            style = f"{role}{surface}.TLabel"
            contrast = get_contrast(str(lookup(style, "foreground")), str(lookup(style, "background")))
            assert contrast >= 4.5, (style, contrast)
    for kind, (normal, hover, pressed, text) in look.KINDS.items():
        for paint in (normal, hover):
            for surface in ("Kick",) if kind == "Kick" else ("Plate", "Raised", "Twitch", "Kick"):
                assert get_contrast(theme.mix(text, surface), theme.mix(paint, surface)) >= 4.5, (kind, paint, surface)


def test_colors_can_change_at_any_time(run):
    async def check(manager: gui.GUIManager) -> None:
        manager.status.update("someone を視聴中")
        manager.display_drop(make_campaign().drops[1], countdown=False)
        for dark in (False, True):
            manager.apply_theme(dark)
            settle(manager._root)
            colors = look.DARK if dark else look.LIGHT
            assert manager.output._text.cget("background") == colors["plate"]
            assert manager.progress.card.bar.cget("background") == manager.look.mix(look.SURFACES["Twitch"], "Twitch")
            # the icons are still the same objects, but look different
            icon = manager.look._images["icon", "live", "twitch", "Plate", 20][0]
            pixel = manager._root.tk.call(str(icon), "get", 10, 10)
            assert tuple(map(int, pixel)) == tuple(int(colors["twitch"][i:i + 2], 16) for i in (1, 3, 5))

    run(check)


def test_works_without_the_font_of_the_design(root, monkeypatch):
    monkeypatch.setattr(look, "families", lambda root: ("Courier New",))
    fonts = look.Look(root).fonts
    assert fonts["time"].cget("weight") == fonts["strong"].cget("weight") == "bold" != fonts["text"].cget("weight")
    assert fonts["link"].cget("underline") and fonts["link"].cget("size") == fonts["text"].cget("size") == -14


###########
# WIDGETS #
###########


def test_lines_of_japanese_text(root):
    font = Font(root, size=-14)
    text = "Kick の規約は、自動のアクセスを禁じています。「受け取る」を押してください (いつものブラウザで)。\n次の行"
    for width in range(60, 500, 20):
        lines = widgets.wrap(text, font, width).split('\n')
        assert ''.join(lines).replace(' ', '') == text.replace(' ', '').replace('\n', '')
        assert not [line for line in lines if line[:1] in "、。」）ー"]
        assert not [line for line in lines if font.measure(line) > width + 2 * font.measure('。')]
        # the words made of other letters stay whole
        assert any("Kick" in line for line in lines) and lines[-1] == "次の行"[-len(lines[-1]):]


def test_rows(root):
    pressed: list[str] = []
    table = RowList(root, "Plate", (0.7, 1), pad=12, height=100)
    table.pack(fill="both", expand=True)
    names = [f"row {i}" for i in range(500)]

    def make_rows() -> list[Row]:
        # new buttons every time, like in the window
        return [Row(name, height=40, cells=(
            Action(lambda name=name: pressed.append(name), "Press", key=name),
            (Action(lambda: None, icon="up", key=name), Action(lambda name=name: pressed.append(f"-{name}"), icon="close", key=name)),
        )) for name in names]

    table.show(make_rows())
    settle(root)

    def find(name: str, icon: str = '') -> tuple[int, int, int, int]:
        return next(spot.area for spot in table._spots if (spot.action.key, spot.action.icon) == (name, icon))

    # only what can be seen is there
    assert len(table._spots) == 3 * 8 and len(table.find_all()) < 100
    click(table, find("row 0"))
    click(table, find("row 1", "close"))
    assert pressed == ["row 0", "-row 1"]
    # the rows are updated between pressing the button and letting it go
    x, y = find("row 1")[:2]
    table.event_generate("<ButtonPress-1>", x=x + 5, y=y + 5)
    table.show(make_rows())
    settle(root)
    table.event_generate("<ButtonRelease-1>", x=x + 5, y=y + 5)
    assert pressed[2:] == ["row 1"]
    # but not when the mouse has left it
    table.event_generate("<ButtonPress-1>", x=x + 5, y=y + 5)
    table.event_generate("<ButtonRelease-1>", x=1, y=1)
    assert len(pressed) == 3
    table.event_generate("<MouseWheel>", delta=-120, x=5, y=5)
    settle(root)
    assert table._top == widgets.WHEEL_STEP
    table._scroll_to("moveto", "1.0")
    settle(root)
    assert table._top == 500 * 40 - table.winfo_height() and table._spots[-1].action.key == "row 499"
    # everything can be reached with the keyboard
    table.focus_force()
    settle(root)
    table._chosen = 0
    for key in ("<Down>", "<Down>", "<Return>", "<Down>", "<space>"):
        table.event_generate(key)
        settle(root)
    assert pressed[3:] == ["-row 0", "row 1"] and table._top <= 40


def test_rows_scroll_to_the_main_one_only_once(root):
    table = RowList(root, "Kick", height=80)
    table.pack(fill="x")
    rows = [Row(f"row {i}", cells=(Cell('0'),)) for i in range(20)]
    table.show(rows, "row 9")
    settle(root)
    assert table._top == 8 * 36
    table._move(-100)
    table.show(rows[:-1], "row 9")
    settle(root)
    assert table._top == 8 * 36 - 100
    table.show(rows, "row 12")
    settle(root)
    assert table._top == 11 * 36


def test_wide_button_goes_below_a_long_name(root):
    root.geometry("300x300")
    table = RowList(root, "Kick")
    table.pack(fill="x")
    button = Action(lambda: None, "a rather long button", "open", kind="Kick")
    for name, height in (("short", 44), ("a name that is a lot longer than it should be", 62)):
        table.show([Row(name, height=44, cells=(button,)), Row("next")])
        settle(root)
        assert table._tops == [0, height, height + 36] and table.winfo_height() == height + 36


def test_segments(root):
    chosen: list[int] = []
    box = widgets.Segments(root, "Plate", ("one", "another one", "x"), lambda: chosen.append(box.index))
    box.pack()
    settle(root)
    # it's as wide as the texts need
    assert box.winfo_width() == box._areas[-1][1] + box.EDGE and box._areas[1][1] - box._areas[1][0] > box._areas[2][1] - box._areas[2][0]

    def press(index: int) -> None:
        left, right = box._areas[index]
        click(box, (left, 0, right, box.HEIGHT))

    press(1)
    # nothing has changed then
    press(1)
    assert chosen == [1]
    box.focus_force()
    settle(root)
    for key in ("<Right>", "<Right>", "<Left>", "<Left>", "<Left>"):
        box.event_generate(key)
    assert chosen == [1, 2, 1, 0]
    # it can still be seen, but not changed
    box.enable(False)
    press(2)
    box.event_generate("<Right>")
    assert chosen == [1, 2, 1, 0] and str(box.cget("takefocus")) in ("0", "False")
    box.enable(True)
    press(2)
    assert chosen[-1] == 2


def test_buttons_that_cannot_be_used(root):
    pressed: list[str] = []
    table = RowList(root, "Plate", (0.5, 1), height=60)
    table.pack(fill="x")
    rows = [Row("row", cells=(
        Action(lambda: pressed.append("off"), "off", hint="why", enabled=False), Action(lambda: pressed.append("on"), "on")
    ))]
    table.show(rows)
    settle(root)
    areas = {spot.action.text: spot.area for spot in table._spots}
    click(table, areas["off"])
    assert not pressed and not table.cget("cursor")
    click(table, areas["on"])
    assert pressed == ["on"] and table.cget("cursor") == "hand2"
    # the keyboard doesn't stop there either
    table.focus_force()
    settle(root)
    table.event_generate("<Return>")
    assert pressed == ["on", "on"]


##############
# THE WINDOW #
##############


def test_every_page_is_there(run):
    async def check(manager: gui.GUIManager) -> None:
        pages = [entry[0] for entry in manager.tabs._pages]
        assert [entry[1] for entry in manager.tabs._pages][:3] == ["Twitch", "インベントリ", "設定"]
        # in every order, because Tk forgets about some of them otherwise
        for number in (1, 2, 0, 2, 1, 0) + ((3, 1, 3, 2, 3, 0) if len(pages) > 3 else ()):
            show(manager, number)
            assert [bool(page.winfo_ismapped()) for page in pages] == [page is pages[number] for page in pages]
            assert pages[number].winfo_width() > 900 and manager.tabs.current_tab() == number

    run(check)


@windows_only
def test_switching_between_twitch_and_kick(run):
    async def check(manager: gui.GUIManager) -> None:
        switch, pages = manager.tabs.switch, manager.tabs._pages
        assert switch.selected == "Twitch"
        (_name, left, right) = switch._get_areas()[1]
        click(switch, (left, 0, right, 52))
        assert switch.selected == "Kick" and pages[KICK][0].winfo_ismapped()
        switch.focus_force()
        settle(switch)
        switch.event_generate("<Left>")
        settle(switch)
        assert switch.selected == "Twitch" and pages[TWITCH][0].winfo_ismapped()
        # it says how far both of them are, no matter which one is shown
        manager.display_drop(make_campaign().drops[1], countdown=False)
        manager.kick._show_state("45%", True)
        assert switch.states == {"Twitch": ("53%", False), "Kick": ("45%", True)}
        show(manager, SETTINGS)
        assert switch.selected is None
        # what needs the user is on the page for Twitch
        manager.grab_attention(sound=False)
        settle(switch)
        assert switch.selected == "Twitch"
        manager.clear_drop()
        assert switch.states["Twitch"] == ('', False)

    run(check)


def test_progress(run):
    async def check(manager: gui.GUIManager) -> None:
        card, button = manager.progress.card, ('', '', "受け取りのページを開く")
        assert card.title.text == "進めている報酬はありません" and not card.time.text and len(card.rewards.rows) == 1
        campaign = make_campaign()
        manager.display_drop(campaign.drops[1], countdown=False)
        settle(manager._root)
        assert card.title.text == "Box" and card.time.text == "0:56:00" and not card.message
        assert card.bar.share == pytest.approx(64 / 120) and card.detail.cget("text") == "64 / 120 分"
        assert [(row.text, row.icon, row.cells[0].text) for row in card.rewards.rows] == [
            ("Campaign", '', "1 / 3 ・ 残り 2:56:00"), ("Hat", "done", "受け取り済み"), ("Box", "now", "53.3%"),
            ("Door", "later", "26.7%"), button,
        ]
        # another reward of the same campaign has changed
        campaign.drops[2].can_claim = True
        manager.inv.update_drop(campaign.drops[2])
        assert card.rewards.rows[3].icon == "gift"
        manager.clear_drop()
        assert [(row.text, row.icon, row.cells[0].text) for row in card.rewards.rows] == [button] and not card.time.text
        # that one only shows that it isn't needed
        show(manager, TWITCH)
        rewards = card.rewards
        (spot,) = rewards._spots
        opened: list[str] = []
        click(rewards, spot.area)
        rewards.focus_force()
        settle(manager._root)
        rewards.event_generate("<Return>")
        assert not opened and not rewards.cget("cursor") and str(rewards.cget("takefocus")) in ("0", "False")

    run(check)


def test_everything_is_watched(run):
    """The inventory knows that, even though nothing is being watched."""
    async def check(manager: gui.GUIManager) -> None:
        client, card = manager._twitch, manager.progress.card
        manager.status.update(_("gui", "status", "idle"))
        client.inventory = []
        manager.clear_drop()
        assert card.title.text == "進めている報酬はありません" and "Twitch の Rust の Drops はありません" in card.message
        # what can't be earned doesn't matter
        others = [make_campaign("later", active=False, upcoming=True), make_campaign("not linked", eligible=False)]
        client.inventory = others
        manager.clear_drop()
        assert card.title.text == "進めている報酬はありません" and not card.message and len(card.rewards.rows) == 1
        campaign = make_campaign("Rustmas", finished=True)
        for drop in campaign.drops:
            drop.is_claimed = True
        client.inventory = [campaign, *others]
        manager.clear_drop()
        assert card.title.text == "全部見終わりました" and "全部受け取りました" in card.message and card.bar.share == 1
        assert (card.time.text, card.amount.cget("text"), card.detail.cget("text")) == ("0:00", "100%", "240 / 240 分")
        assert [(row.text, row.cells[0].text) for row in card.rewards.rows] == [
            ("Rustmas", "あと 2 日"), ("Hat", "受け取り済み"), ("Box", "受け取り済み"), ("Door", "受け取り済み"),
            ('', "受け取りのページを開く"),
        ]
        assert manager.tabs.switch.states["Twitch"] == ("100%", False)
        manager.compact.show()
        settle(manager._root)
        assert manager.compact._rewards.cget("text") == "全部見終わりました"
        manager.compact.hide()
        # there's something new
        manager.display_drop(make_campaign().drops[1], countdown=False)
        assert card.title.text == "Box" and not card.message and card.bar.share < 1

    run(check)


@windows_only
def test_both_pages_are_arranged_in_the_same_way(run):
    async def check(manager: gui.GUIManager) -> None:
        from kick_drops import Stream
        root, kick = manager._root, manager.kick
        manager._twitch.can_watch = lambda channel: True
        for number in range(6):
            manager.channels.display(make_channel(number), add=True)
        manager.channels.set_watching(make_channel(0))
        manager.display_drop(make_campaign().drops[1], countdown=False)
        kick._list.show([kick._list.make_row(f"channel_{number}", 5, platform="kick" if not number else '', switch=print) for number in range(6)])
        assert Stream("a", 1, True).drops

        def find_places(card: widgets.ProgressCard, streams: widgets.StreamList) -> list[tuple[int, ...]]:
            settle(root)
            parts = (card._line, card.title, card.time, card.bar, card.amount, streams, manager.output._text)
            return [
                (part.winfo_rootx(), part.winfo_rooty(), part.winfo_width(), part.winfo_height())
                for part in parts if part is not card.amount
            ] + [spot.area for spot in streams._spots]

        places = []
        for number, card, streams in (
            (TWITCH, manager.progress.card, manager.channels.list), (KICK, kick._card, kick._list)
        ):
            show(manager, number)
            places.append(find_places(card, streams))
        assert places[0] == places[1] and len(places[0]) == 6 + 5

    run(check)


@pytest.mark.parametrize("language, text", [("日本語", "someone を視聴中"), ("English", "Watching: someone")])
def test_status(run, language, text):
    async def check(manager: gui.GUIManager) -> None:
        _.set_language(language)
        assert _("status", "watching").format(channel="someone") == text
        manager.status.update(text)
        line = manager.progress.card._line
        row, = line.rows
        assert row.icon == "live" and row.text + row.tail == text == manager.status.text
        manager.status.update(_("gui", "status", "idle"))
        row, = line.rows
        assert row.icon == "later" and row.text == _("gui", "status", "idle")

    run(check)


def test_connections(run):
    async def check(manager: gui.GUIManager) -> None:
        sockets, label = manager.websockets, manager.websockets._lamp.label
        good, bad = (str(manager.look.icon("dot", color)) for color in ("muted", "rust"))
        assert str(label.cget("image")[0]) == bad
        sockets.update(0, status="接続済み", topics=42)
        assert label.cget("text") == "接続済み 42 / 50" and str(label.cget("image")[0]) == good
        sockets.update(1, status="再接続中...", topics=8)
        assert label.cget("text") == "再接続中... 50 / 100" and str(label.cget("image")[0]) == bad
        sockets.remove(1)
        assert label.cget("text") == "接続済み 42 / 50"

    run(check)


def test_channels(run):
    async def check(manager: gui.GUIManager) -> None:
        channels, client = manager.channels, manager._twitch
        client.can_watch = lambda channel: channel.online and channel.drops_enabled and channel.game == "Rust"
        added = [make_channel(number) for number in range(150)]
        added[2:6] = [
            make_channel(2, online=False, viewers=None), make_channel(3, online=False, pending_online=True),
            make_channel(4, drops_enabled=False), make_channel(5, game="Chess"),
        ]
        for channel in added:
            channels.display(channel, add=True)
        channels.set_watching(added[7])
        # it isn't on the list
        channels.display(make_channel(999))
        settle(manager._root)
        rows = channels.list.rows
        assert len(rows) == 150 and rows[0].text == "channel_7" and rows[0].cells[0].text == "視聴中"
        assert [(row.cells[0].text, row.cells[1].text) for row in rows[1:7]] == [
            ("切り替え", "2,000"), ("切り替え", "1,999"), ("オフライン", ''), ("オフライン中", ''),
            ("Drops なし", "1,996"), ("Chess", "1,995"),
        ]
        assert channels.get_selection() is None
        click(channels.list, channels.list._spots[1].area)
        client.state_change.assert_called_with(State.CHANNEL_SWITCH)
        assert channels.get_selection() is added[1]
        manager._root.event_generate("<Escape>")
        settle(manager._root)
        assert channels.get_selection() is None
        channels.switch("1")
        channels.remove(added[1])
        assert channels.get_selection() is None
        channels.clear_watching()
        settle(manager._root)
        assert len(channels.list.rows) == 149 and not any(row.raised for row in channels.list.rows)
        channels.clear()
        settle(manager._root)
        assert not channels.list.rows

    run(check)


def test_login_button_is_only_there_when_needed(run):
    async def check(manager: gui.GUIManager) -> None:
        login = manager.login
        button, label = login._button, login._lamp.label
        login.update(_("gui", "login", "logging_in"), None)
        assert not button.winfo_manager() and label.cget("text") == "Twitch ログイン中..."
        login.update(_("gui", "login", "logged_out"), None)
        assert manager.status.text == "ログインしていません"
        settle(manager._root)
        # the list that's in the same place is behind it
        text = login._help
        assert manager._root.winfo_containing(text.winfo_rootx() + 5, text.winfo_rooty() + 5) is text
        account = manager.settings.accounts["Twitch"]
        # there's one on the page for Twitch, and one in the settings
        for press in (button, account.sign_in):
            waiting = asyncio.create_task(login.wait_for_login_press())
            await asyncio.sleep(0.01)
            assert button.winfo_manager() and account.sign_in.winfo_manager()
            for one in (button, account.sign_in):
                assert one.cget("text") == "ログイン" and one.instate(["!disabled"])
            press.invoke()
            await waiting
            assert not button.winfo_manager() and account.sign_in.instate(["disabled"])
        login.update(_("gui", "login", "logged_in"), 123456)
        assert not login._help.winfo_manager() and manager.status.text == ""
        # the ID isn't something to have on every screenshot
        assert label.cget("text") == "Twitch ログイン済み"

    run(check)


def test_checking_the_login_again_changes_nothing(run):
    """That happens now and then, in the middle of watching something."""
    async def check(manager: gui.GUIManager) -> None:
        login, status = manager.login, manager.status
        login.update(_("gui", "login", "logged_in"), 123456)
        status.update("channel_1 を視聴中")
        login.update(_("gui", "login", "logging_in"), None)
        login.update(_("gui", "login", "logged_out"), None)
        assert status.text == "ログインしていません"
        login.update(_("gui", "login", "logged_in"), 123456)
        assert status.text == "channel_1 を視聴中"
        # something else has happened in the meantime, so that's what's true now
        login.update(_("gui", "login", "logging_in"), None)
        status.update("アイドル")
        login.update(_("gui", "login", "logged_in"), 123456)
        assert status.text == "アイドル"

    run(check)


def test_logins_are_the_same_for_both(run, monkeypatch):
    asked: list[str] = []
    answers: list[bool] = []
    monkeypatch.setattr(widgets.messagebox, "askokcancel", lambda title, text, **options: (asked.append(text), answers.pop())[1])

    async def check(manager: gui.GUIManager) -> None:
        accounts, did = manager.settings.accounts, []
        assert list(accounts) == (["Twitch", "Kick"] if manager.kick is not None else ["Twitch"])
        manager.help.invalidate_token = lambda: did.append("Twitch")
        if manager.kick is not None:
            manager.kick.sign_out = lambda: did.append("Kick")
        show(manager, SETTINGS)
        for name, account in accounts.items():
            texts = []
            for status, signed_in in ((_("gui", "login", "logged_out"), False), (_("gui", "login", "logged_in"), True)):
                account.show(status, signed_in=signed_in)
                settle(manager._root)
                shown = [button for button in (account.sign_in, account.sign_out) if button.winfo_ismapped()]
                texts.append((account.text.text, *(button.cget("text") for button in shown)))
            assert texts == [("ログインしていません", "ログイン"), ("ログイン済み", "ログアウト")]
            account.sign_out.config(state="normal")
            # nothing gets lost by accident
            answers[:] = [True, False]
            account.sign_out.invoke()
            assert name not in did and asked[-1].startswith(f"{name} からログアウトしますか?")
            account.sign_out.invoke()
            assert did[-1] == name

    run(check)


def test_output_is_on_every_home(run):
    async def check(manager: gui.GUIManager) -> None:
        text = manager.output._text
        for number in range(9):
            manager.print(f"line {number}")
        logging.getLogger("TwitchDrops").error("one\ntwo")
        for page in (TWITCH, INVENTORY, KICK, SETTINGS, TWITCH, KICK):
            if page < len(manager.tabs._pages):
                show(manager, page)
                assert bool(text.winfo_ismapped()) == (page in (TWITCH, KICK))
        show(manager, TWITCH)
        assert text.get("1.0", "end").count('\t') == 11
        # the last line can be seen, and isn't an empty one
        assert text.dlineinfo("end-2c") is not None and text.get("end-2c linestart", "end-2c").endswith("\ttwo")

    run(check)


def test_inventory(run):
    async def check(manager: gui.GUIManager) -> None:
        page, picture = manager.inv, PhotoImage(Image.new("RGB", (80, 80)))
        manager._cache.get = AsyncMock(return_value=picture)
        show(manager, INVENTORY)
        assert page._empty.winfo_ismapped()
        campaigns = [
            make_campaign("now"), make_campaign("later", active=False, upcoming=True, eligible=False),
            make_campaign("over", active=False, expired=True), make_campaign("done", finished=True),
        ]
        await asyncio.gather(*map(page.add_campaign, campaigns))
        settle(manager._root)

        def shown() -> list[str]:
            return [campaign.name for campaign in campaigns if page._campaigns[campaign]["frame"].winfo_ismapped()]

        assert shown() == ["now", "later", "done"] and not page._empty.winfo_ismapped()
        boxes = {str(box.cget("text")): box for box in find_all(manager.tabs._pages[INVENTORY][0], "TCheckbutton")}
        assert list(boxes) == ["リンクなし", "予定", "期限切れ", "終了"]
        for name, expected in (
            ("リンクなし", ["now", "done"]), ("終了", ["now"]), ("期限切れ", ["now", "over"]), ("リンクなし", ["now", "later", "over"]),
        ):
            # right away, without pressing anything else
            boxes[name].invoke()
            settle(manager._root)
            assert shown() == expected
        # there's a scroll bar, and the wheel works everywhere
        canvas = page._page
        canvas.yview_moveto(0)
        frame = page._campaigns[campaigns[0]]["frame"]
        assert canvas.yview()[1] < 1
        find_all(frame, "TLabel")[0].event_generate("<MouseWheel>", delta=-120)
        settle(manager._root)
        assert canvas.yview()[0] > 0
        # it's not lost, even when it's a lot shorter than what has been scrolled
        canvas.yview_moveto(1)
        page.clear()
        settle(manager._root)
        assert page._empty.winfo_ismapped() and not page._drops
        # and stays where it is
        top = page._empty.winfo_rooty()
        for delta in (120, -120):
            page._empty.event_generate("<MouseWheel>", delta=delta)
            settle(manager._root)
            assert page._empty.winfo_rooty() == top

    run(check)


@windows_only
def test_inventory_of_kick(run, monkeypatch):
    from kick_drops import Campaign, CampaignState, Reward, RewardState
    opened: list[str] = []
    monkeypatch.setattr(gui, "webopen", opened.append)

    async def check(manager: gui.GUIManager) -> None:
        page, now = manager.inv, datetime.now(timezone.utc)

        def make(name: str, *rewards: RewardState, start: int = -1, end: int = 3) -> CampaignState:
            return CampaignState(Campaign(
                name, name, now + timedelta(days=start), now + timedelta(days=end),
                tuple(Reward(reward.name, reward.minutes * 60) for reward in rewards), frozenset(),
            ), rewards)

        states = (
            make("now", RewardState("Hat", 60, 1, True, False), RewardState("Box", 120, 1, False, True),
                 RewardState("Door", 240, 0.55, False, False), RewardState("Bed", 300, 0, False, False)),
            make("later", RewardState("Hat", 60, 0, False, False), start=1),
            make("done", RewardState("Hat", 60, 1, True, False)),
        )
        manager.inv.show_kick(states)
        show(manager, INVENTORY)

        def shown() -> list[str]:
            return [name for name, (card, _tiles) in page._kick_cards.items() if card.winfo_ismapped()]

        assert shown() == ["now", "later", "done"] and page._headings["Kick"].winfo_ismapped()
        # there's nothing from Twitch
        assert not page._headings["Twitch"].winfo_ismapped() and not page._empty.winfo_ismapped()
        card, tiles = page._kick_cards["now"]
        assert [tile.state_label.cget("text") for tile in tiles] == [
            "受け取り済み ✔", "受け取り準備完了 ⏳", "240 分のうち 55.0%", "300 分"
        ]
        find_all(card, "TLabel")[-1].update()
        next(label for label in find_all(card, "TLabel") if label.cget("text") == "受け取りのページを開く").event_generate(
            "<ButtonRelease-1>"
        )
        assert opened == ["https://kick.com/drops/inventory"]
        # only the texts change, and not everything that's on the screen
        newer = make("now", *states[0].rewards[:2], RewardState("Door", 240, 0.56, False, False), states[0].rewards[3])
        page.show_kick((CampaignState(states[0].campaign, newer.rewards), *states[1:]))
        assert page._kick_cards["now"][0] is card and tiles[2].state_label.cget("text") == "240 分のうち 56.0%"
        for name, expected in (("finished", ["now", "later"]), ("upcoming", ["now"])):
            page._filters[name].set(0)
            page.refresh()
            settle(manager._root)
            assert shown() == expected
        page.show_kick(())
        settle(manager._root)
        assert page._empty.winfo_ismapped() and not page._headings["Kick"].winfo_ismapped()

    run(check)


@windows_only
def test_pictures_of_kick(run):
    from kick_drops import Campaign, CampaignState, Reward, RewardState

    async def check(manager: gui.GUIManager) -> None:
        page, now = manager.inv, datetime.now(timezone.utc)
        box = PhotoImage(Image.new("RGB", (108, 144)))
        page._cache = SimpleNamespace(get=AsyncMock(return_value=box))

        def make(name: str) -> CampaignState:
            rewards = Reward("Hat", 3600, "hat"), Reward("Box", 7200, "box"), Reward("Door", 9000)
            return CampaignState(
                Campaign(name, name, now - timedelta(days=1), now + timedelta(days=3), rewards),
                tuple(RewardState(reward.name, reward.seconds // 60, 0, False, False) for reward in rewards),
            )

        def pictures(name: str) -> list[str]:
            return [str(tile.pictures[0].cget("image")[0]) for tile in page._kick_cards[name][1]]

        def color(name: str) -> tuple[int, ...]:
            return manager._root.tk.call(name, "get", 40, 40)

        page.show_kick((make("one"),))
        show(manager, INVENTORY)
        instead = pictures("one")
        # until they're there, all of them look the same
        assert len(set(instead)) == 1 and str(page._kick_cards["one"][0]._picture.cget("image")[0]) != str(box)
        page.show_kick_pictures({"hat": Image.new("RGBA", (80, 80), "red"), "gone": Image.new("RGBA", (80, 80))})
        hat, *others = pictures("one")
        assert color(hat) == (255, 0, 0) and others == instead[1:]
        # the ones that come later are added
        page.show_kick_pictures({"box": Image.new("RGBA", (80, 80), "blue")})
        assert pictures("one")[0] == hat and color(pictures("one")[1]) == (0, 0, 255) and pictures("one")[2] == instead[2]
        # it's the same game as on Twitch, and that one has a picture
        await page.add_campaign(make_campaign())
        assert str(page._kick_cards["one"][0]._picture.cget("image")[0]) == str(box)
        # a new campaign has all of them at once
        before = pictures("one")
        page.show_kick((make("one"), make("two")))
        settle(manager._root)
        assert pictures("one") == pictures("two") == before
        assert {str(card._picture.cget("image")[0]) for card, _tiles in page._kick_cards.values()} == {str(box)}
        # even if Twitch is loading its own again
        page.clear()
        settle(manager._root)
        assert pictures("one") == before and page._kick_cards["one"][0].winfo_ismapped()

    run(check)


def test_settings(run, monkeypatch):
    async def check(manager: gui.GUIManager) -> None:
        settings, page = manager._twitch.settings, manager.tabs._pages[SETTINGS][0]
        show(manager, SETTINGS)
        boxes = {str(box.cget("text")): box for box in find_all(page, "TCheckbutton")}
        # the ones that are named after the setting they change
        for text, name in (
            ("ダークモード", "dark_mode"), ("起動時に小さく表示", "compact"), ("新しい版を確認", "check_updates"),
            ("バッジとエモートに一部対応", "enable_badges_emotes"), ("受け取れるドロップの追加確認", "available_drops_check"),
        ) + ((("トレイ通知", "tray_notifications"), ("タスクバーに進み具合", "taskbar_progress")) if gui.HAS_TRAY else ()):
            for _i in range(2):
                before = getattr(settings, name)
                boxes[text].invoke()
                assert getattr(settings, name) is not before
        # the texts next to a switch are a part of it, but only if the mouse is still there
        option = boxes["起動時に小さく表示"].master
        for widget in (option, option.title, option.text):
            before = settings.compact
            click(widget, (0, 0, widget.winfo_width(), widget.winfo_height()))
            assert settings.compact is not before
            widget.event_generate("<ButtonRelease-1>", x=-5, y=5)
            assert settings.compact is not before
        # nothing is typed in there yet, so that's only an example
        entry = manager.settings._proxy
        assert entry.get() == '' and not settings.proxy
        entry._focus_in(None)
        entry.insert("end", "localhost:8080")
        assert gui.proxy_validate(entry, settings) and str(settings.proxy) == "http://localhost:8080"
        texts = ' '.join(str(label.cget("text")) for label in find_all(page, "TLabel"))
        assert "DevilXD" in texts and "非公式" in texts
        # Twitch isn't logged in, so there's nothing to take back
        assert manager.help._invalidate_button is manager.settings.accounts["Twitch"].sign_out
        assert manager.help._invalidate_button.instate(["disabled"])

    run(check)


def test_order_of_the_settings(run):
    async def check(manager: gui.GUIManager) -> None:
        page = manager.tabs._pages[SETTINGS][0]
        show(manager, SETTINGS)
        labels = sorted(find_all(page, "TLabel"), key=lambda label: label.winfo_rooty())
        fonts = manager.look.fonts
        titles = [str(label.cget("text")) for label in labels if str(label.cget("font")) == str(fonts["section"])]
        assert titles == ["アカウント", *(["Kick"] if manager.kick is not None else []), "起動と表示", "お知らせ", "詳細", "この版について"]
        # every one of them has something that's called like that, and something to do on the right
        for section in find_all(page, "TFrame"):
            if isinstance(section, widgets.Option):
                right = max(child.winfo_x() + child.winfo_width() for child in section.winfo_children())
                assert right == section.winfo_width() and section.title.cget("text")

    run(check)


@pytest.mark.parametrize("way, expected", (("しない", (0, 0)), ("窓を開く", (1, 0)), ("トレイに入れる", (1, 1))))
def test_starting_with_windows(run, monkeypatch, way, expected):
    saved: list[tuple[int, int]] = []
    monkeypatch.setattr(gui, "HAS_TRAY", True)
    monkeypatch.setattr(gui.SettingsPanel, "_query_autostart", lambda self: bool(expected[0]))
    monkeypatch.setattr(gui.SettingsPanel, "update_autostart", lambda self: saved.append(
        tuple(self._vars[name].get() for name in ("autostart", "tray"))
    ))

    async def check(manager: gui.GUIManager) -> None:
        box = manager.settings._autostart
        # that's how it is already
        assert box.values[box.index] == way and not saved
        for index in (*(other for other in range(3) if other != box.index), box.index):
            box.choose(index)
        assert sorted(saved) == [(0, 0), (1, 0), (1, 1)] and saved[-1] == expected

    run(check, autostart_tray=bool(expected[1]))


def test_settings_work_right_away(run, monkeypatch):
    import pages
    monkeypatch.setattr(pages, "RELOAD_DELAY", 60)

    async def check(manager: gui.GUIManager) -> None:
        client, root = manager._twitch, manager._root
        show(manager, SETTINGS)
        boxes = {str(box.cget("text")): box for box in find_all(manager.tabs._pages[SETTINGS][0], "TCheckbutton")}
        # these change what's loaded, and it's enough to do that once
        for text in ("バッジとエモートに一部対応", "受け取れるドロップの追加確認", "バッジとエモートに一部対応"):
            boxes[text].invoke()
        assert not client.change_state.called
        await asyncio.sleep(0.1)
        settle(root)
        client.change_state.assert_called_once_with(State.INVENTORY_FETCH)
        client.change_state.reset_mock()
        # everything has to be connected again for a proxy, but only for another one
        entry = manager.settings._proxy
        for text, expected in (("localhost:8080", 1), ("localhost:8080", 1), ("::", 1), ('', 2), ("::", 2), ('', 2)):
            entry.focus_force()
            settle(root)
            entry.delete(0, "end")
            entry.insert("end", text)
            root.focus_force()
            settle(root)
            assert client.change_state.call_count == expected, text
            # a typo doesn't change anything, and can be corrected
            option = manager.settings._proxy_option.text.text
            assert option == (pages.PROXY_PROBLEM if text == "::" else pages.PROXY_TEXT)
            assert entry.get() == (f"http://{text}" if text else '')
            assert str(client.settings.proxy) == ("http://localhost:8080" if expected == 1 else '')
        assert all(call.args == (State.RESTART,) for call in client.change_state.call_args_list)
        assert not client.settings.proxy
        # and nothing says that it has to be started again
        texts = ' '.join(str(label.cget("text")) for label in find_all(manager.tabs._pages[SETTINGS][0], "TLabel"))
        assert "開き直すと" not in texts and "再起動" not in texts

    run(check)


@windows_only
def test_close_button(run, monkeypatch):
    import window
    monkeypatch.setattr(gui, "HAS_TRAY", True)
    monkeypatch.setattr(window, "EXPLAIN_DELAY", 0)

    async def check(manager: gui.GUIManager) -> None:
        root, tray, settings = manager._root, manager.tray, manager._twitch.settings
        told: list[str] = []

        def start() -> None:
            tray.icon = SimpleNamespace(visible=True, stop=lambda: None, title='', icon=None)

        async def press() -> None:
            win32gui.SendMessage(manager._handle, win32con.WM_CLOSE, 0, 0)
            await asyncio.sleep(0.05)
            settle(root)

        monkeypatch.setattr(tray, "_start", start)
        monkeypatch.setattr(tray, "notify", lambda message, title: told.append(f"{title} {message}"))
        manager._poll_task = SimpleNamespace(cancel=lambda: None)
        for _i in range(2):
            await press()
            # it goes on, and tells how to end it only once
            assert root.state() == "withdrawn" and not manager.close_requested
            assert len(told) == 1 and "動き続けています" in told[0] and "「終了」" in told[0]
            # starting it again brings the window back
            win32gui.SendMessage(manager._handle, instance.get_message(), 0, 0)
            await asyncio.sleep(0.05)
            settle(root)
            assert root.state() == "normal" and not tray.icon.visible
        assert settings.tray_explained
        # Windows is about to shut down
        win32gui.SendMessage(manager._handle, win32con.WM_QUERYENDSESSION, 0, 0)
        assert manager.close_requested
        # there's nothing that could go on after an error, or the user doesn't want it to
        for icon, hidden in (("error", True), ("idle", False)):
            manager.prevent_close()
            tray.change_icon(icon)
            settings.close_to_tray = hidden
            await press()
            assert manager.close_requested and root.state() == "normal"

    run(check)


@windows_only
def test_icon_for_the_desktop(run, monkeypatch):
    import shortcut
    created: list[int] = []
    monkeypatch.setattr(shortcut, "create", lambda: created.append(1))
    monkeypatch.setattr(shortcut, "AVAILABLE", True)

    async def check(manager: gui.GUIManager) -> None:
        show(manager, SETTINGS)
        option = manager.settings._icon_option
        button = next(button for button in find_all(option, "TButton"))
        button.invoke()
        assert created == [1] and "作りました" in option.text.text

        def fail() -> None:
            raise PermissionError

        monkeypatch.setattr(shortcut, "create", fail)
        button.invoke()
        assert option.text.text == "作れませんでした (PermissionError)。"

    run(check)


def test_signing_out_of_twitch(run, monkeypatch, tmp_path):
    import pages
    import cookie_store
    path = tmp_path / "cookies.jar"
    asked: list[tuple[str, str]] = []
    deleted: list[bool] = []
    status: int | type[Exception] | None = None

    @asynccontextmanager
    async def request(method: str, url: str, *, data: dict[str, str]):
        asked.append((url, data["token"]))
        # it's gone from this computer before anything can go wrong
        assert deleted == [True]
        if isinstance(status, type):
            raise status
        if status is None:
            # there's no connection, and it keeps on trying
            await asyncio.sleep(60)
        yield SimpleNamespace(status=status)

    async def check(manager: gui.GUIManager) -> None:
        nonlocal status
        client = manager._twitch
        client.request = request

        def invalidate(*, delete_cookies: bool) -> None:
            deleted.append(delete_cookies)
            # that's what the original one does
            del client._auth_state.access_token

        monkeypatch.setattr(pages, "COOKIES_PATH", path)
        for status, problems in ((200, 0), (400, 1), (None, 1), (RuntimeError, 1), (aiohttp.ClientHttpProxyError, 1)):
            monkeypatch.setattr(pages, "REVOKE_TIME", 5 if status else 0.05)
            path.touch()
            client._auth_state = SimpleNamespace(access_token="made-up", invalidate=invalidate)
            deleted.clear()
            client.print.reset_mock()
            client.change_state.reset_mock()
            await manager.help._invalidate_token()
            client.change_state.assert_called_once_with(State.RESTART)
            assert client.print.call_count == problems and not path.exists()
        assert "取り消せませんでした" in client.print.call_args.args[0]
        # another program has the file open
        status = 200
        path.touch()
        client.print.reset_mock()
        client._auth_state = SimpleNamespace(access_token="made-up", invalidate=MagicMock(side_effect=PermissionError))
        deleted[:] = [True]
        monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
        with path.open("rb"):
            await manager.help._invalidate_token()
        assert "cookies.jar" in client.print.call_args.args[0] and path.exists()
        # the application is closed in the meantime
        status = ExitRequest
        client._auth_state = SimpleNamespace(access_token="made-up", invalidate=invalidate)
        deleted.clear()
        with pytest.raises(ExitRequest):
            await manager.help._invalidate_token()
        assert deleted == [True] and not path.exists()
        assert set(asked) == {("https://id.twitch.tv/oauth2/revoke", "made-up")}

    run(check)


@windows_only
def test_old_autostart_is_forgotten(run, monkeypatch, tmp_path):
    here, gone = tmp_path / "here.exe", tmp_path / "gone.exe"
    here.touch()
    missing_drive = next(f"{letter}:\\app.exe" for letter in "ZYXWVU" if not Path(f"{letter}:\\").exists())
    values: dict[str, str] = {}

    class Key:
        def __init__(self, path: str) -> None:
            assert path.endswith("/Run")

        def __enter__(self) -> Key:
            return self

        def __exit__(self, *args) -> None:
            pass

        def get(self, name: str) -> tuple[None, str]:
            if name not in values:
                raise gui.ValueNotFound
            return None, values[name]

        def delete(self, name: str) -> None:
            del values[name]

    async def check(manager: gui.GUIManager) -> None:
        settings = manager.settings
        monkeypatch.setattr(gui, "RegistryKey", Key)
        for value, stays in (
            (f'"{here}" --tray', True), (f'"{gone}" --tray', False), (f'"{missing_drive}"', True), ("something", True),
            # that's what the source version writes in there, and it works without the ending
            (f'"{tmp_path / "pythonw"}" -E "{tmp_path / "main.py"}" ', True),
        ):
            values[settings.AUTOSTART_NAME] = value
            settings._forget_old_autostart()
            assert (settings.AUTOSTART_NAME in values) == stays, value
        values.clear()
        settings._forget_old_autostart()
        # it's a place that can't be looked at
        values[settings.AUTOSTART_NAME] = f'"{gone}"'
        monkeypatch.setattr(Path, "exists", MagicMock(side_effect=PermissionError))
        settings._forget_old_autostart()
        monkeypatch.undo()
        assert values

    run(check)


def test_reloading_is_for_both(run):
    async def check(manager: gui.GUIManager) -> None:
        loaded: list[str] = []
        if manager.kick is not None:
            manager.kick.load = lambda: loaded.append("Kick")
        page = manager.tabs._pages[SETTINGS][0]
        next(button for button in find_all(page, "TButton") if button.cget("text") == "再読み込み").invoke()
        manager._twitch.change_state.assert_called_once_with(State.INVENTORY_FETCH)
        assert loaded == (["Kick"] if manager.kick is not None else [])

    run(check)


def test_keyboard_reaches_everything(run):
    async def check(manager: gui.GUIManager) -> None:
        root, page = manager._root, manager.tabs._pages[SETTINGS][0]
        show(manager, SETTINGS)
        canvas = page.winfo_children()[0]
        widgets_ = sorted(
            (widget for kind in ("TButton", "TCheckbutton", "TEntry", "Canvas") for widget in find_all(page, kind)
             if widget.winfo_ismapped() and (kind != "Canvas" or isinstance(widget, widgets.Segments))),
            key=lambda widget: widget.winfo_rooty(),
        )
        for widget in (*widgets_, *reversed(widgets_)):
            widget.focus_force()
            settle(root)
            top = widget.winfo_rooty() - canvas.winfo_rooty()
            assert 0 <= top and top + widget.winfo_height() <= canvas.winfo_height(), widget

    run(check)


def test_keyboard_only_stops_at_what_can_be_used(run):
    async def check(manager: gui.GUIManager) -> None:
        root = manager._root
        for number in (TWITCH, KICK) if manager.kick is not None else (TWITCH,):
            show(manager, number)
            root.focus_force()
            settle(root)
            stops, widget = [], root
            while (widget := widget.tk_focusNext()) is not None and widget not in stops:
                stops.append(widget)
            assert manager.tabs.switch in stops and len(stops) >= 5
            for widget in stops:
                assert not isinstance(widget, (widgets.Bar, widgets.BigTime)), widget
                assert not isinstance(widget, widgets.RowList) or widget._get_actions(), widget

    run(check)


def test_wheel_is_for_the_page(run):
    """It doesn't change what's under the mouse."""
    async def check(manager: gui.GUIManager) -> None:
        root, canvas = manager._root, manager.tabs._pages[SETTINGS][0].winfo_children()[0]
        root.geometry("{}x{}".format(*root.minsize()))
        show(manager, SETTINGS)
        for widget in (manager.settings._autostart, manager.settings._proxy):
            before = canvas.canvasy(0)
            widget.event_generate("<MouseWheel>", delta=-120)
            settle(root)
            assert canvas.canvasy(0) > before
        assert manager.settings._autostart.index == 0

    run(check)


def test_ring_is_only_for_the_keyboard(run):
    async def check(manager: gui.GUIManager) -> None:
        root = manager._root
        show(manager, SETTINGS)
        root.focus_force()
        page = manager.tabs._pages[SETTINGS][0]
        box = next(box for box in find_all(page, "TCheckbutton") if box.cget("text") == "起動時に小さく表示")
        button = manager.tabs._pages[INVENTORY][2]
        before = manager._twitch.settings.compact
        for widget in (box, button):
            click(widget, (0, 0, widget.winfo_width(), widget.winfo_height()))
            assert str(root.tk.call("focus")) == str(root), widget
        # they still do what they're for
        assert manager._twitch.settings.compact is not before and manager.tabs.current_tab() == INVENTORY
        button.focus_force()
        settle(root)
        assert button.instate(["focus"])

    run(check)


def test_updates_while_something_else_has_the_focus(run):
    """Python doesn't know every widget. The message boxes on Linux are like that, for example."""
    async def check(manager: gui.GUIManager) -> None:
        root, switch = manager._root, manager.tabs.switch
        show(manager, SETTINGS)
        items = len(switch.find_all())
        root.tk.call("toplevel", ".other")
        root.tk.call("entry", ".other.entry")
        root.tk.call("pack", ".other.entry")
        settle(root)
        root.tk.call("focus", "-force", ".other.entry")
        settle(root)
        assert str(root.tk.call("focus")) == ".other.entry"
        manager.display_drop(make_campaign().drops[1], countdown=False)
        manager.channels.display(make_channel(1), add=True)
        settle(root)
        # one more, because now it says how far it is
        assert len(switch.find_all()) == items + 1
        root.tk.call("destroy", ".other")

    run(check)


def test_leaving_a_page_ends_typing(run):
    async def check(manager: gui.GUIManager) -> None:
        root, entry, switch = manager._root, manager.settings._proxy, manager.tabs.switch
        show(manager, SETTINGS)
        entry.focus_force()
        settle(root)
        entry.insert("end", "localhost:8080")
        assert not manager._twitch.settings.proxy
        _name, left, right = switch._get_areas()[0]
        click(switch, (left, 0, right, 52))
        assert str(manager._twitch.settings.proxy) == "http://localhost:8080"
        # but the switch itself can still be used with the keyboard
        switch.focus_force()
        settle(root)
        switch.event_generate("<Right>")
        settle(root)
        assert switch.has_focus()

    run(check)


def test_whole_notice_can_be_seen(run):
    async def check(manager: gui.GUIManager) -> None:
        manager.output.show_notice(
            f"エラーが起きたため、停止しました。\n原因: ValueError: {'long reason ' * 15}\n"
            f"記録: アプリのフォルダの logs\\2026-12-25.log\n知らせる先: {gui.logs.ISSUES_URL}"
        )
        manager.print("one more line")
        root, text = manager._root, manager.output._text
        for size in ("1000x628", "{}x{}".format(*root.minsize())):
            root.geometry(size)
            settle(root)
            assert text.dlineinfo("1.0") is not None and text.dlineinfo("4.end") is not None, size

    run(check)


def test_no_page_for_help(run):
    async def check(manager: gui.GUIManager) -> None:
        assert _("gui", "tabs", "help") not in [entry[1] for entry in manager.tabs._pages]

    run(check)


@windows_only
@pytest.mark.parametrize("light", [False, True])
def test_tray_icons_fit_the_taskbar(run, monkeypatch, light):
    import window
    monkeypatch.setattr(window, "has_light_taskbar", lambda: light)

    async def check(manager: gui.GUIManager) -> None:
        colors = look.LIGHT["rust"] if light else shapes.LOGO_COLORS[0][0]
        image = manager.tray._icon_images["active"].convert("RGBA")
        assert image.getpixel((image.width // 2, 3))[:3] == tuple(int(colors[i:i + 2], 16) for i in (1, 3, 5))

    run(check)


def test_smallest_size(run):
    """Everything has enough space, even with long texts."""
    async def check(manager: gui.GUIManager) -> None:
        root = manager._root
        root.geometry("{}x{}".format(*root.minsize()))
        manager.status.update(f"{'w' * 25} を視聴中")
        manager.display_drop(make_campaign("A rather long name for a campaign").drops[1], countdown=False)
        for number in range(len(manager.tabs._pages)):
            show(manager, number)
            page = manager.tabs._pages[number][0]
            for button in find_all(page, "TButton"):
                if button.winfo_ismapped():
                    assert button.winfo_width() >= button.winfo_reqwidth(), button.cget("text")
                    right = button.winfo_rootx() + button.winfo_width()
                    assert right <= root.winfo_rootx() + root.winfo_width(), button.cget("text")
                    if number != SETTINGS:
                        # that one can be scrolled
                        bottom = button.winfo_rooty() + button.winfo_height()
                        assert bottom <= root.winfo_rooty() + root.winfo_height(), button.cget("text")

    run(check)


def test_original_widgets_are_never_shown(run):
    async def check(manager: gui.GUIManager) -> None:
        spare = next(child for child in manager._root.winfo_children() if child.winfo_children() and not child.winfo_manager())
        for number in range(len(manager.tabs._pages)):
            show(manager, number)
            assert not spare.winfo_ismapped()

    run(check)


def test_icon_script_is_found():
    # it's what test_icon_files_are_up_to_date imports, and not the folder with the same name
    import icons
    assert Path(icons.__file__).name == "icons.py"
