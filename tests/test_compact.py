"""
Checks the compact view, the progress on the taskbar button and the one in the window title.
Nothing here connects to Twitch - the drops are made up.
"""
from __future__ import annotations

import os
import sys
import time
import ctypes
import asyncio
import subprocess
from pathlib import Path
from collections import abc
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

if sys.platform == "win32":
    import win32gui

import gui
import taskbar
import settings as settings_module
from settings import Settings
from constants import WINDOW_TITLE
from compact import window_title

pytestmark = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
LONG = "とても長い名前の報酬 Very Long Reward Name " * 5
HIDDEN, NORMAL, ERROR = 0, 2, 4
# the tests replace it with a fake one
REAL_TASKBAR_LIST = taskbar.TaskbarList
# the ID stays until the process ends, so a separate one has to try it
PRINT_APP_ID = """
import sys, ctypes, taskbar
taskbar.IS_PACKAGED = sys.argv[1] == "exe"
taskbar.set_app_id()
app_id = ctypes.c_wchar_p()
ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(app_id))
print(app_id.value)
"""


def make_drop(name: str = "Rust Hoodie", *, current: int = 64, required: int = 120):
    campaign = SimpleNamespace(
        name=f"Campaign {name}",
        game=SimpleNamespace(name="Rust"),
        progress=0.25,
        claimed_drops=1,
        total_drops=4,
        remaining_minutes=300,
    )
    drop = SimpleNamespace(
        campaign=campaign,
        progress=current / required,
        current_minutes=current,
        required_minutes=required,
        remaining_minutes=required - current,
        is_claimed=False,
        can_claim=False,
        rewards_text=lambda: name,
    )
    campaign.drops = [drop]
    return drop


class FakeTaskbarList:
    """Stands in for the part that calls Windows."""
    calls: list[tuple] = []

    def __init__(self) -> None:
        self.calls.append(("create",))

    def set_value(self, hwnd: int, completed: int, total: int) -> None:
        self.calls.append(("value", hwnd, completed, total))

    def set_state(self, hwnd: int, state: int) -> None:
        self.calls.append(("state", hwnd, state))

    def close(self) -> None:
        self.calls.append(("close",))


@pytest.fixture
def calls(monkeypatch) -> list[tuple]:
    monkeypatch.setattr(FakeTaskbarList, "calls", [])
    monkeypatch.setattr(taskbar, "TaskbarList", FakeTaskbarList)
    return FakeTaskbarList.calls


@pytest.fixture
def run(tmp_path, monkeypatch, calls) -> abc.Callable[..., None]:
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
    def wait_until_zoomed(manager: gui.GUIManager) -> None:
        # on Linux, the window manager does it whenever it gets to it
        end = time.monotonic() + 3
        while not manager.compact._is_zoomed() and time.monotonic() < end:
            manager._root.update()
            time.sleep(0.01)
        assert manager.compact._is_zoomed()

    async def check(manager: gui.GUIManager) -> None:
        manager._root.deiconify()
        manager.compact._set_zoomed(True)
        wait_until_zoomed(manager)
        manager.compact.show()
        assert_compact(manager)
        manager.compact.hide()
        wait_until_zoomed(manager)

    run(check)


def test_window_stays_reachable_without_its_monitor(run):
    async def check(manager: gui.GUIManager) -> None:
        root = manager._root
        manager.compact.show()
        root.geometry("+120+80")
        root.update()
        size, _ = manager.compact._geometry
        # that's where the other monitor used to be
        manager.compact._geometry = (size, "+90000+90000")
        manager.compact.hide()
        root.update()
        # on Linux, this includes the frame that the window manager adds
        margin = 0 if sys.platform == "win32" else 50
        assert 120 <= root.winfo_x() <= 120 + margin and 80 <= root.winfo_y() <= 80 + margin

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


@windows_only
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


@windows_only
def test_taskbar_calls(run, calls):
    async def check(manager: gui.GUIManager) -> None:
        hwnd = manager._handle
        manager.clear_drop()
        # there's no need for it yet
        assert not calls
        manager.display_drop(make_drop(current=30), countdown=False)
        assert calls == [("create",), ("value", hwnd, 250, 1000), ("state", hwnd, NORMAL)]
        calls.clear()
        manager.clear_drop()
        assert calls == [("state", hwnd, HIDDEN)]
        calls.clear()
        manager.tray.change_icon("active")
        assert not calls
        manager.tray.change_icon("error")
        assert calls == [("value", hwnd, 1000, 1000), ("state", hwnd, ERROR)]
        calls.clear()

    run(check)
    assert [call[0] for call in calls] == ["state", "close"]
    assert calls[0][2] == HIDDEN


@windows_only
def test_taskbar_setting(run, calls):
    async def check(manager: gui.GUIManager) -> None:
        hwnd = manager._handle
        manager.display_drop(make_drop(current=30), countdown=False)
        manager.tray.change_icon("error")
        assert not calls
        variable = gui.IntVar(manager._root, 1)
        manager.settings.update_option("taskbar_progress", variable)
        assert calls == [("create",), ("value", hwnd, 250, 1000), ("state", hwnd, ERROR)]
        calls.clear()
        variable.set(0)
        manager.settings.update_option("taskbar_progress", variable)
        assert calls == [("state", hwnd, HIDDEN)]

    run(check, taskbar_progress=False)


@windows_only
def test_taskbar_button_is_created_again(run, calls):
    async def check(manager: gui.GUIManager) -> None:
        user32 = ctypes.windll.user32
        hwnd = manager._handle
        message = user32.RegisterWindowMessageW("TaskbarButtonCreated")
        manager.display_drop(make_drop(current=30), countdown=False)
        calls.clear()
        # what Windows does after coming back from the tray, or after Explorer restarts
        user32.SendMessageW(hwnd, message, 0, 0)
        assert calls == [
            ("create",), ("value", hwnd, 250, 1000), ("state", hwnd, NORMAL), ("close",)
        ]

    run(check)


@windows_only
def test_taskbar_failures_are_ignored(run, monkeypatch):
    async def check(manager: gui.GUIManager) -> None:
        monkeypatch.setattr(taskbar, "TaskbarList", MagicMock(side_effect=OSError))
        manager.display_drop(make_drop(), countdown=False)
        broken = MagicMock()
        broken.set_value.side_effect = OSError
        monkeypatch.setattr(taskbar, "TaskbarList", MagicMock(return_value=broken))
        manager.display_drop(make_drop(), countdown=False)
        broken.set_value.assert_called_once()

    run(check)


@windows_only
def test_real_taskbar_object(run, monkeypatch):
    # a desktop without a taskbar refuses the initialization, but the rest can still be called
    call = REAL_TASKBAR_LIST._call
    results = []

    def recorded_call(self, index: int, *args, **kwargs) -> None:
        try:
            call(self, index, *args, **kwargs)
            results.append((index, True))
        except OSError:
            results.append((index, False))

    monkeypatch.setattr(REAL_TASKBAR_LIST, "_call", recorded_call)
    monkeypatch.setattr(taskbar, "TaskbarList", REAL_TASKBAR_LIST)

    async def check(manager: gui.GUIManager) -> None:
        manager.display_drop(make_drop(), countdown=False)
        manager.tray.change_icon("error")
        manager.taskbar.button_created()
        manager._root.update()
        assert manager.taskbar._list is not None

    run(check)
    indexes = [index for index, _success in results]
    first, shown, released = [taskbar.HR_INIT], [9, 10], (taskbar.RELEASE, True)
    # shown, turned red, created again, hidden and released
    assert indexes == first + shown * 2 + first + shown + [2, 10, 2]
    assert results.count(released) == 2


@windows_only
def test_real_taskbar_object_on_this_desktop(run, monkeypatch):
    monkeypatch.setattr(taskbar, "TaskbarList", REAL_TASKBAR_LIST)

    async def check(manager: gui.GUIManager) -> None:
        manager.display_drop(make_drop(), countdown=False)
        manager.tray.change_icon("error")
        manager.taskbar.button_created()
        manager.clear_drop()

    run(check)


@windows_only
def test_window_has_its_own_icon(run):
    # the taskbar doesn't use the default one, and shows the icon of Python instead
    async def check(manager: gui.GUIManager) -> None:
        WM_GETICON, sizes = 0x7F, (0, 1)
        assert all(win32gui.SendMessage(manager._handle, WM_GETICON, size, 0) for size in sizes)

    run(check)


@windows_only
@pytest.mark.parametrize("version, app_id", [("source", taskbar.APP_ID), ("exe", "None")])
def test_taskbar_button_of_its_own(version, app_id):
    result = subprocess.run(
        [sys.executable, "-c", PRINT_APP_ID, version],
        cwd=Path(taskbar.__file__).parent, capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == app_id
