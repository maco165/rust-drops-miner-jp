"""
Checks the places where something from outside, or a login, could end up where it shouldn't.
Nothing here connects to Twitch, and no links are really opened.
"""
from __future__ import annotations

import io
import os
import sys
import json
import string
import asyncio
import traceback
import webbrowser
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest
from yarl import URL
from PIL import Image

import gui
import logs
import cache
import utils
import twitch
import cookie_store
import settings as settings_module
from translate import default_translation
from constants import ClientType

pytestmark = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
LOGGED_IN = "https://www.twitch.tv/#access_token=abc123&scope="


@pytest.fixture
def root():
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.mark.parametrize("link, opens", [
    ("https://twitch.facepunch.com/", True),
    ("HTTP://example.com", True),
    ("file:///C:/Windows/System32/calc.exe", False),
    ("C:\\Windows\\System32\\calc.exe", False),
    ("\\\\server\\share\\program.exe", False),
    ("ms-settings:", False),
    ("https:calc.exe", False),
    ('', False),
])
def test_only_web_pages_are_opened(monkeypatch, link, opens):
    opened = MagicMock()
    monkeypatch.setattr(webbrowser, "open_new_tab", opened)
    utils.webopen(link)
    assert opened.called is opens


@pytest.mark.parametrize("proxy, valid", [
    ("http://user:secretpw@proxy.example:8080", True),
    ("http://user:secretpw/tail@proxy.example:8080", False),
    ("http://user:secretpw#tail@proxy.example:8080", False),
    ("http://proxy.example:99999", False),
    ("nonsense", False),
    ("socks5://proxy.example:1080", False),
    ("http://192.168.1.3:8080", True),
    ("http://[::1]:8080", True),
    # using these would end the application, instead of being a problem with the connection
    ("http://192.168.1.300:8080", False),
    ("http://192.168.1:8080", False),
    ("http://192.168..1:8080", False),
    ("http://proxy..example:8080", False),
    (f"http://{'a' * 64}.example:8080", False),
])
def test_mistake_in_proxy_is_not_recorded(root, tmp_path, monkeypatch, proxy, valid):
    handler = logs.DailyFileHandler(tmp_path)
    logs.file_logger.addHandler(handler)
    monkeypatch.setattr(tk.Tk, "report_callback_exception", logs._tk_hook)
    monkeypatch.setattr(sys, "__excepthook__", MagicMock())
    entry = MagicMock(get=MagicMock(return_value=proxy))
    before = URL("http://before.example:8080")
    settings = SimpleNamespace(proxy=before)
    results = []
    # the same way as it happens in the window
    root.after(0, lambda: results.append(gui.proxy_validate(entry, settings)))
    root.after(1, root.quit)
    root.mainloop()
    logs.file_logger.removeHandler(handler)
    handler.close()
    assert results == [valid]
    # it doesn't end up in connections without a proxy, and stays there to be corrected
    assert settings.proxy == (URL(proxy) if valid else before)
    assert not entry.clear.called
    assert not list(tmp_path.iterdir())


def test_mistake_in_proxy_is_shown(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    settings = settings_module.Settings(SimpleNamespace(tray=False, dump=False, logging_level=40))
    right = "http://proxy.example:8080"

    async def main() -> None:
        manager = gui.GUIManager(MagicMock(settings=settings))
        root, entry = manager._root, manager.settings._proxy
        try:
            root.deiconify()
            manager.tabs._nb.select(2)
            for text, shown, proxy, problem in (
                ("proxy.example:8080", "proxy.example:8080", '', True),
                (f" {right} ", right, right, False),
                ("http://::", "http://::", right, True),
                # the beginning is filled in by itself
                ("http://", '', '', False),
                ("::", "::", '', True),
                ('', '', '', False),
            ):
                # the same as when it's typed in: go there, replace everything, and leave
                entry._focus_in(None)
                entry.replace(text)
                entry.validate()
                entry._focus_out(None)
                root.update()
                assert (entry.get(), str(settings.proxy)) == (shown, proxy)
                assert manager.settings._proxy_problem.winfo_ismapped() == problem, text
        finally:
            manager.stop()
            manager.close_window()

    asyncio.run(main())


def test_mistake_in_settings_file_is_not_recorded(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    proxy = {"__type": "URL", "data": "http://user:secretpw/tail@proxy.example:8080"}
    path.write_text(json.dumps({"proxy": proxy}), encoding="utf8")
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", path)
    with pytest.raises(ValueError) as error:
        settings_module.Settings(SimpleNamespace())
    # this is what gets recorded
    assert "secretpw" not in ''.join(traceback.format_exception(error.value))


def picture(kind: str, mode: str = "RGB", *, cut: int | None = None) -> bytes:
    data = io.BytesIO()
    Image.effect_noise((200, 200), 90).convert(mode).save(data, kind)
    return data.getvalue()[:cut]


@pytest.mark.parametrize("data, shown", [
    (picture("PNG"), True),
    (picture("JPEG", "CMYK"), True),
    (picture("GIF", "P"), True),
    # these are replaced with a white one
    (picture("PNG", cut=9000), False),
    (picture("EPS"), False),
    (picture("TIFF"), False),
    (b"<html>Not Found</html>", False),
    (b'', False),
], ids=["png", "cmyk", "gif", "cut", "eps", "tiff", "html", "empty"])
def test_broken_picture_is_replaced(root, tmp_path, monkeypatch, data, shown):
    monkeypatch.setattr(cache, "CACHE_PATH", tmp_path)
    monkeypatch.setattr(cache, "CACHE_DB", tmp_path / "mapping.json")

    @asynccontextmanager
    async def request(method, url):
        yield SimpleNamespace(status=200, read=AsyncMock(return_value=data))

    async def main():
        images = cache.ImageCache(SimpleNamespace(_root=root, _twitch=MagicMock(request=request)))
        assert (await images.get("https://example.com/picture")).width() == (200 if shown else 10)

    asyncio.run(main())


def test_tray_title_with_emoji(root):
    drop = SimpleNamespace(
        campaign=SimpleNamespace(game=SimpleNamespace(name="Rust"), claimed_drops=1, total_drops=4),
        rewards_text=lambda: "\N{WRAPPED PRESENT}" * 200,
        progress=0.5,
    )
    tray = gui.TrayIcon.__new__(gui.TrayIcon)
    title = tray.get_title(drop)
    assert title.startswith(gui.TrayIcon.TITLE)
    # the size of the field in Windows, without the zero at the end
    assert len(title.encode("utf-16-le")) // 2 <= 127


def test_long_notification():
    tray = gui.TrayIcon.__new__(gui.TrayIcon)
    tray._manager = MagicMock()
    tray.icon = MagicMock()

    async def main():
        await tray.notify("Rust\n" + "\N{WRAPPED PRESENT}" * 200, "題名" * 50, duration=0)

    asyncio.run(main())
    message, title = tray.icon.notify.call_args.args
    assert message.startswith("Rust\n\N{WRAPPED PRESENT}") and title.startswith("題名")
    # the sizes of the fields in Windows, without the zero at the end
    assert len(message.encode("utf-16-le")) // 2 <= 255
    assert len(title.encode("utf-16-le")) // 2 <= 63


def test_languages_fill_in_the_same_values():
    def texts(translation, *path):
        for key, value in translation.items():
            if isinstance(value, dict):
                yield from texts(value, *path, key)
            else:
                yield (*path, key), {name for _, name, *_ in string.Formatter().parse(value) if name}

    expected = dict(texts(default_translation))
    languages = list(Path(utils.__file__).with_name("lang").glob("*.json"))
    assert len(languages) >= 20
    # a wrong name ends the application at the moment when the text is needed
    assert [
        (language.stem, path)
        for language in languages
        for path, names in texts(json.loads(language.read_text(encoding="utf8")))
        if path in expected and names != expected[path]
    ] == []


@pytest.mark.parametrize("problem", [
    None, pytest.param("locked", marks=windows_only), "stop"
])
def test_browser_does_not_stay_logged_in(tmp_path, monkeypatch, problem):
    profile = tmp_path / "uc_test"
    profile.mkdir()
    cookies = profile.joinpath("Cookies").open("w")
    # a file that's in use can't be deleted on Windows
    locked = problem == "locked"
    if not locked:
        cookies.close()
    monkeypatch.setattr(cookie_store, "PROFILE_DELAY", 0, raising=False)
    # the browser library doesn't tell if it can't delete the folder
    browser = MagicMock(
        get=AsyncMock(), stop=AsyncMock(), test_connection=AsyncMock(return_value=True)
    )
    if problem == "stop":
        browser.stop.side_effect = ConnectionError
    browser.main_tab.url = LOGGED_IN
    browser.config.user_data_dir = str(profile)
    monkeypatch.setitem(
        sys.modules, "zendriver", SimpleNamespace(start=AsyncMock(return_value=browser))
    )
    client = MagicMock(_client_type=ClientType.ANDROID_APP)
    client.gui.coro_unless_closed = lambda coro: coro
    client.gui.login.wait_for_login_press = lambda: asyncio.sleep(60)

    async def main():
        return await twitch._AuthState(client)._browser_login()

    try:
        if problem == "stop":
            with pytest.raises(ConnectionError):
                asyncio.run(main())
        else:
            assert asyncio.run(main()) == "abc123"
    finally:
        cookies.close()
    errors = [
        call.args[0] for call in client.gui.print.call_args_list if call.kwargs.get("error")
    ]
    assert profile.exists() is locked
    assert [profile.name in message for message in errors] == [True] * locked
    assert not any(str(tmp_path) in message for message in errors)
