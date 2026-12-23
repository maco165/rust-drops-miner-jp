"""
Checks the compact view and the progress in the window title.
Nothing here connects to Twitch - the drops are made up.
"""
from __future__ import annotations

import os
import sys
import asyncio
from collections import abc
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import gui
import settings as settings_module
from settings import Settings
from constants import WINDOW_TITLE
from compact import window_title

pytestmark = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
LONG = "とても長い名前の報酬 Very Long Reward Name " * 5


def make_drop(name: str = "Rust Hoodie", *, current: int = 64, required: int = 120):
    campaign = SimpleNamespace(
        name=f"Campaign {name}",
        game=SimpleNamespace(name="Rust"),
        progress=0.25,
        claimed_drops=1,
        total_drops=4,
        remaining_minutes=300,
    )
    return SimpleNamespace(
        campaign=campaign,
        progress=current / required,
        remaining_minutes=required - current,
        rewards_text=lambda: name,
    )


@pytest.fixture
def run(tmp_path, monkeypatch) -> abc.Callable[..., None]:
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")

    def runner(check: abc.Callable[[gui.GUIManager], abc.Awaitable[None]], **options) -> None:
        settings = Settings(
            SimpleNamespace(tray=options.pop("tray", False), dump=False, logging_level=40)
        )
        for name, value in options.items():
            setattr(settings, name, value)

        async def main() -> None:
            manager = gui.GUIManager(MagicMock(settings=settings))
            try:
                manager._root.update()
                await check(manager)
            finally:
                manager.stop()
                manager.close_window()

        asyncio.run(main())

    return runner


def window_state(manager: gui.GUIManager) -> tuple:
    root = manager._root
    root.update()
    return (
        root.geometry(),
        root.minsize(),
        root.maxsize(),
        root.attributes("-topmost"),
        root.wm_frame(),
        manager.compact._full_frame.winfo_ismapped(),
        manager.compact._frame.winfo_ismapped(),
    )


def assert_compact(manager: gui.GUIManager) -> None:
    root = manager._root
    root.update()
    assert root.state() == "normal"
    assert root.winfo_width() == 360
    assert root.winfo_height() < 160
    assert root.attributes("-topmost")
    assert manager.compact._frame.winfo_ismapped()
    assert not manager.compact._full_frame.winfo_ismapped()


def assert_fits(manager: gui.GUIManager) -> None:
    root, frame = manager._root, manager.compact._frame
    for widget in frame.winfo_children():
        assert widget.winfo_x() >= 0
        assert widget.winfo_x() + widget.winfo_width() <= root.winfo_width()
        assert widget.winfo_y() + widget.winfo_height() <= root.winfo_height()
        # nothing is given less space than it needs
        assert widget.winfo_reqwidth() <= widget.winfo_width()
        assert widget.winfo_reqheight() <= widget.winfo_height()
    font = gui.nametofont("TkDefaultFont")
    view = manager.compact
    for label in (view._rewards, view._campaign, view._status):
        assert font.measure(label.cget("text")) <= label.winfo_width()


@pytest.mark.parametrize("resized", [False, True])
@pytest.mark.parametrize("dark_mode", [False, True])
def test_switching_there_and_back(run, resized, dark_mode):
    async def check(manager: gui.GUIManager) -> None:
        if resized:
            width, height = manager._root.minsize()
            manager._root.geometry(f"{width + 50}x{height + 30}+40+30")
        before = window_state(manager)
        assert before[5:] == (True, False)
        for _ in range(2):
            manager.compact.show()
            assert_compact(manager)
            assert_fits(manager)
            # the window procedure is connected to this one
            assert manager._root.wm_frame() == before[4]
            manager._root.geometry("+100+120")
            manager._root.update()
            manager.compact.hide()
            assert window_state(manager) == before

    run(check, dark_mode=dark_mode)


def test_maximized_window_comes_back_maximized(run):
    async def check(manager: gui.GUIManager) -> None:
        manager._root.state("zoomed")
        manager._root.update()
        manager.compact.show()
        assert_compact(manager)
        manager.compact.hide()
        manager._root.update()
        assert manager._root.state() == "zoomed"

    run(check)


def test_theme_change_while_compact(run):
    async def check(manager: gui.GUIManager) -> None:
        manager.compact.show()
        for dark in (True, False):
            manager.apply_theme(dark)
            assert_compact(manager)
            assert_fits(manager)

    run(check)


def test_contents(run):
    async def check(manager: gui.GUIManager) -> None:
        view = manager.compact
        view.show()
        manager.status.update("streamer を視聴中")
        await asyncio.sleep(view.STATUS_INTERVAL / 1000 + 0.05)
        manager.display_drop(make_drop(), countdown=False)
        assert_compact(manager)
        assert view._rewards.cget("text") == "Rust Hoodie"
        assert view._campaign.cget("text") == "Campaign Rust Hoodie"
        assert view._claimed.cget("text") == "(1/4)"
        assert view._status.cget("text") == "streamer を視聴中"
        manager.clear_drop()
        assert_compact(manager)
        assert_fits(manager)
        assert view._rewards.cget("text") == "..."
        assert view._claimed.cget("text") == ''

    run(check)


def test_long_names_are_cut(run):
    async def check(manager: gui.GUIManager) -> None:
        view = manager.compact
        manager.status.update(f"{LONG}\n{LONG}")
        manager.display_drop(make_drop(LONG), countdown=False)
        view.show()
        assert_compact(manager)
        assert_fits(manager)
        for label in (view._rewards, view._campaign, view._status):
            text = label.cget("text")
            assert len(text) > 10 and text.endswith('…')
        # the count next to the cut name stays whole
        assert view._claimed.cget("text") == "(1/4)"

    run(check)


def test_starts_compact(run):
    async def check(manager: gui.GUIManager) -> None:
        assert_compact(manager)
        manager.compact.hide()
        manager._root.update()
        width, height = manager._root.minsize()
        assert manager._root.winfo_width() >= width > 360
        assert manager._root.winfo_height() >= height > 160
        assert not manager._root.attributes("-topmost")

    run(check, compact=True)


def test_attention_needs_the_full_window(run):
    async def check(manager: gui.GUIManager) -> None:
        manager.grab_attention(sound=False)
        manager._root.update()
        assert manager.compact._full_frame.winfo_ismapped()

    run(check, compact=True)


@pytest.mark.skipif(sys.platform == "darwin", reason="there's no tray on macOS")
def test_tray(run, monkeypatch):
    icon = MagicMock()
    monkeypatch.setattr(gui.pystray, "Icon", icon)

    async def check_started_compact(manager: gui.GUIManager) -> None:
        assert manager._root.state() == "withdrawn"
        manager.tray.restore()
        assert_compact(manager)

    async def check_menu(manager: gui.GUIManager) -> None:
        assert manager._root.state() == "withdrawn"
        items = [item for item in icon.call_args.args[3].items if item.text != "- - - -"]
        assert len(items) == 3
        assert items[0].default
        assert items[1].text == "小さく表示"
        items[1](icon)
        await asyncio.sleep(0.05)
        assert_compact(manager)

    run(check_started_compact, tray=True, compact=True)
    run(check_menu, tray=True)


def test_title(run):
    assert window_title(None) == WINDOW_TITLE
    assert window_title(make_drop()) == f"53% 残り 0:56 - {WINDOW_TITLE}"
    long_drop = make_drop(current=0, required=605)
    assert window_title(long_drop) == f"0% 残り 10:05 - {WINDOW_TITLE}"
    assert window_title(long_drop, subone=True) == f"0% 残り 10:04 - {WINDOW_TITLE}"

    async def check(manager: gui.GUIManager) -> None:
        title = manager._root.title
        assert title() == WINDOW_TITLE
        manager.display_drop(make_drop())
        assert title() == f"53% 残り 0:56 - {WINDOW_TITLE}"
        # the main tab shows 0:55:00 for this one
        manager.display_drop(make_drop(), countdown=False, subone=True)
        assert title() == f"53% 残り 0:55 - {WINDOW_TITLE}"
        assert manager.progress._vars["drop"]["remaining"].get().split()[0] == "0:55:00"
        manager.clear_drop()
        assert title() == WINDOW_TITLE

    run(check)
