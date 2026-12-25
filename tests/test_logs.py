"""
Checks that errors get recorded, and that no login information ends up in the record.
All of the tokens and IDs are made up.
"""
from __future__ import annotations

import io
import os
import ast
import sys
import asyncio
import logging
import argparse
import threading
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from http.cookies import SimpleCookie
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import gui
import logs
import settings as settings_module
from settings import Settings
from constants import CALL

TOKEN = "abcdefghij0123456789klmnopqrst"
USER_ID = "87654321"
DEVICE_ID = "DeViCe0123456789aBcDeFgHiJkLmNoP"
SESSION_ID = "0123456789abcdef"
COOKIE = "c00kie-value-xyz"
SECRETS = (TOKEN, USER_ID, DEVICE_ID, SESSION_ID, COOKIE)
logger = logging.getLogger("TwitchDrops")

needs_display = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """Records into a temporary folder, and puts everything back afterwards."""
    path = tmp_path / "logs"
    monkeypatch.setattr(logs, "LOGS_PATH", path)
    monkeypatch.setattr(logs, "_client", None)
    monkeypatch.setattr(logs, "_known", set())
    monkeypatch.setattr(logs, "_known_pattern", None)
    monkeypatch.setattr(logs, "_shown_levels", {})
    monkeypatch.setattr(logs, "_handler", None)
    monkeypatch.setattr(logs, "show_error", MagicMock())
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(tk.Tk, "report_callback_exception", tk.Tk.report_callback_exception)
    loggers = [logging.getLogger(n) for n in ("TwitchDrops", "asyncio", logs.file_logger.name)]
    before = [(lg, lg.level, lg.propagate, lg.handlers[:]) for lg in loggers]
    logs.install()
    yield path
    logs._handler.close()
    for lg, level, propagate, handlers in before:
        lg.setLevel(level)
        lg.propagate = propagate
        lg.handlers[:] = handlers


def recorded(folder: Path) -> str:
    return (folder / f"{date.today().isoformat()}.log").read_text("utf-8")


def fake_client(**auth) -> SimpleNamespace:
    jar = SimpleNamespace(_cookies={("twitch.tv", "/"): SimpleCookie({"other": COOKIE})})
    return SimpleNamespace(
        _auth_state=SimpleNamespace(**auth), _session=SimpleNamespace(cookie_jar=jar)
    )


@pytest.mark.parametrize("text", [
    f"Authorization: OAuth {TOKEN}",
    f"{{'Authorization': 'OAuth {TOKEN}', 'X-Device-Id': '{DEVICE_ID}'}}",
    f"https://www.twitch.tv/#access_token={TOKEN}&scope=",
    f'{{"type":"LISTEN","data":{{"auth_token":"{TOKEN}"}}}}',
    f"{{'client_id': 'x', 'token': '{TOKEN}'}}",
    f"auth-token={TOKEN}; Domain=twitch.tv",
    f"Set-Cookie: something={COOKIE}; Path=/",
    f"<CIMultiDictProxy('Set-Cookie': 'a={COOKIE}; Path=/', 'Server': 'x')>",
    f"<Morsel: something={COOKIE}; Path=/>",
    f"<SimpleCookie: something='{COOKIE}'>",
    f"persistent={USER_ID}",
    f"unique_id={DEVICE_ID}",
    f"Login successful, user ID: {USER_ID}",
    f"'Client-Session-Id': '{SESSION_ID}'",
    f"(https://usher.ttvnw.net/a.m3u8?sig={TOKEN}&token=%7B%22a%22:1,%22user_id%22:{USER_ID}%7D)",
    f"%22user_id%22:{USER_ID},%22device_id%22:%22{DEVICE_ID}%22",
    f"{{'topic': 'user-drop-events.{USER_ID}'}}",
    f"Drop claim ID: {USER_ID}#0a1b2c3d-1111-2222-3333-444455556666#0a1b2c3d-1111",
    f"http://someone:{COOKIE}@proxy.example.com:8080",
    # the one of Kick starts with a number
    f"Authorization: Bearer 123456|{TOKEN}",
    f"Bearer 123456%7C{TOKEN}",
    f"session_token=123456|{TOKEN}; Path=/",
])
def test_login_information_is_found_by_its_form(folder, text):
    logger.info(text)
    content = recorded(folder)
    assert logs.MASK in content
    assert not [secret for secret in SECRETS if secret in content]


def test_current_values_are_removed_everywhere(folder):
    client = fake_client(
        access_token=TOKEN, user_id=int(USER_ID), device_id=DEVICE_ID, session_id=SESSION_ID
    )
    logs.set_client(client)
    message = " / ".join(SECRETS)
    logger.info(message)
    logging.getLogger("TwitchDrops.gql").error(message)
    logging.getLogger("TwitchDrops.websocket").warning(message)
    # the client clears them on shutdown, but errors can still happen afterwards
    client._auth_state = SimpleNamespace()
    client._session = None
    logger.info(message)
    content = recorded(folder)
    assert content.count(" / ".join([logs.MASK] * len(SECRETS))) == 4
    assert not [secret for secret in SECRETS if secret in content]


def test_other_logins_are_removed_too(folder, monkeypatch):
    monkeypatch.setattr(logs, "_others", set())
    logs.hide("123456|made/up")
    logger.info("it's 123456|made/up, or 123456%7Cmade%2Fup in an address")
    assert f"it's {logs.MASK}, or {logs.MASK} in an address" in recorded(folder)
    logs.hide("1")
    logger.info("Reward 1 of 3")
    assert "Reward 1 of 3" in recorded(folder)


def test_ordinary_messages_are_not_changed():
    for text in (
        "Failed to invalidate the auth token: 400",
        "Cookie client ID mismatch",
        "Websocket[3] connected.",
        "Drop claim has potentially failed! Drop ID: 0a1b2c3d-1111-2222-3333-444455556666",
        "someone goes ONLINE",
        "Twitchに接続できません。5秒後に再試行します... (https://gql.twitch.tv/gql)",
    ):
        assert logs.mask(text) == text


@pytest.mark.parametrize("path", [
    r"C:\Users\山田 太郎\rust-drops-miner-jp\main.py",
    r"C:\\Users\\山田 太郎\\rust-drops-miner-jp\\main.py",
    "c:/users/山田 太郎/rust-drops-miner-jp/main.py",
])
def test_windows_user_name_is_masked(path):
    masked = logs.mask(f'File "{path}", line 1')
    assert "山田" not in masked and "太郎" not in masked
    assert "rust-drops-miner-jp" in masked and "main.py" in masked


def test_traceback_is_masked(folder):
    logs.set_client(fake_client(user_id=int(USER_ID)))
    try:
        try:
            raise ValueError(f"access_token={TOKEN}")
        except ValueError as exc:
            raise RuntimeError(f"for {USER_ID}") from exc
    except RuntimeError:
        logger.exception("Failed")
    content = recorded(folder)
    assert "Traceback" in content and "ValueError" in content and "RuntimeError" in content
    assert TOKEN not in content
    assert USER_ID not in content


def test_old_files_are_deleted(folder):
    folder.mkdir()
    today = date.today()
    for days in range(1, 10):
        (folder / f"{today - timedelta(days=days)}.log").write_text("old")
    (folder / "notes.log").write_text("not ours")
    logger.info("new")
    expected = {f"{today - timedelta(days=days)}.log" for days in range(7)} | {"notes.log"}
    assert {p.name for p in folder.iterdir()} == expected


def test_next_day_goes_to_another_file(folder, monkeypatch):
    logger.info("first")
    tomorrow = date.today() + timedelta(days=1)
    monkeypatch.setattr(
        logs, "date", SimpleNamespace(today=lambda: tomorrow, fromisoformat=date.fromisoformat)
    )
    logger.info("second")
    assert "second" not in recorded(folder)
    assert "second" in (folder / f"{tomorrow}.log").read_text("utf-8")


def test_unwritable_folder_does_not_break_anything(folder):
    folder.write_text("a file, where the folder should be")
    logger.error("nowhere to go")
    logs.report(RuntimeError("boom"))
    assert "書き込めませんでした" in logs.show_error.call_args.args[0]
    # starts working as soon as it's possible
    folder.unlink()
    logger.error("works again")
    assert "works again" in recorded(folder)


def test_unhandled_exceptions_are_recorded(folder):
    sys.excepthook(ValueError, ValueError(f"from main access_token={TOKEN}"), None)
    message = logs.show_error.call_args.args[0]
    assert f"{folder.name}{os.sep}" in message and logs.ISSUES_URL in message
    assert TOKEN not in message
    logs.show_error.reset_mock()

    def fail(text: str):
        raise ValueError(text)

    thread = threading.Thread(target=fail, args=("from thread",))
    thread.start()
    thread.join()

    async def main():
        asyncio.get_running_loop().call_soon(fail, "from asyncio")
        await asyncio.sleep(0.01)

    asyncio.run(main())
    content = recorded(folder)
    for text in ("from main", "from thread", "from asyncio"):
        assert f"ValueError: {text}" in content
    # these don't stop the application
    logs.show_error.assert_not_called()


def make_manager(tmp_path, monkeypatch, level: int = logging.ERROR) -> gui.GUIManager:
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    settings = Settings(SimpleNamespace(
        tray=False, dump=False, logging_level=level, debug_gql=0, debug_ws=0
    ))
    logs.set_shown_levels(settings)
    return gui.GUIManager(MagicMock(settings=settings))


def on_screen(manager: gui.GUIManager, *, visible: bool = False) -> str:
    # NOTE: '-displaychars' skips the hidden lines
    text = manager.output._text
    return text.get("1.0", "end") if not visible else str(
        text.tk.call(text._w, "get", "-displaychars", "1.0", "end")
    )


@needs_display
def test_file_gets_more_than_the_screen(folder, tmp_path, monkeypatch):
    async def main():
        manager = make_manager(tmp_path, monkeypatch)
        try:
            logger.info("info message")
            logging.getLogger("TwitchDrops.websocket").warning("websocket message")
            logger.log(CALL, "call message")
            logger.error("error message")
            manager.print("printed message")
            return on_screen(manager)
        finally:
            manager._root.destroy()

    screen = asyncio.run(main())
    content = recorded(folder)
    assert "info message" not in screen and "websocket message" not in screen
    assert "call message" not in screen and "call message" not in content
    for text in ("info message", "websocket message", "error message", "printed message"):
        assert content.count(text) == 1
    for text in ("error message", "printed message"):
        assert screen.count(text) == 1


@needs_display
def test_url_values_are_hidden_on_the_screen_too(folder, tmp_path, monkeypatch):
    url = (
        "https://usher.ttvnw.net/api/channel/hls/someone.m3u8"
        f"?sig={TOKEN}&token=%7B%22user_id%22:{USER_ID},%22device_id%22:%22{DEVICE_ID}%22%7D"
        f"&access_token={TOKEN}&client_secret={TOKEN}"
    )

    async def main():
        manager = make_manager(tmp_path, monkeypatch)
        try:
            manager.print(f"printed ({url})")
            logger.error(f"logged ({url})")
            return on_screen(manager)
        finally:
            manager._root.destroy()

    for content in (asyncio.run(main()), recorded(folder)):
        for source in ("printed", "logged"):
            # the host and the path are needed to find the cause
            assert f"{source} (https://usher.ttvnw.net/api/channel/hls/someone.m3u8?" in content
        assert not [secret for secret in SECRETS if secret in content]


@needs_display
def test_window_callback_errors_are_recorded(folder, tmp_path, monkeypatch):
    async def main():
        manager = make_manager(tmp_path, monkeypatch)
        try:
            manager._root.after(0, lambda: 1 / 0)
            manager._root.update()
        finally:
            manager._root.destroy()

    asyncio.run(main())
    assert "ZeroDivisionError" in recorded(folder)


@needs_display
@pytest.mark.parametrize("dark", [False, True])
def test_errors_only(folder, tmp_path, monkeypatch, dark):
    async def main():
        manager = make_manager(tmp_path, monkeypatch)
        try:
            manager.apply_theme(dark)
            output = manager.output
            manager.print("ordinary line")
            logger.error("broken line")
            output._errors_only.set(1)
            output._update_filter()
            manager.print("later line")
            filtered = on_screen(manager, visible=True)
            output._errors_only.set(0)
            output._update_filter()
            everything = on_screen(manager, visible=True)
            colors = (output._text.tag_cget("error", "foreground"), output._text.cget("fg"))
            output.show_notice("notice")
            manager.print("last line")
            return filtered, everything, colors, on_screen(manager)
        finally:
            manager._root.destroy()

    filtered, everything, colors, screen = asyncio.run(main())
    assert "broken line" in filtered
    assert "ordinary line" not in filtered and "later line" not in filtered
    for text in ("ordinary line", "broken line", "later line"):
        assert text in everything
    assert colors[0] != colors[1]
    assert screen.startswith("notice")


@pytest.mark.parametrize("option, code", [("--version", 0), ("--unknown", 2)])
def test_version_is_not_an_error(option, code):
    # main.py can't be imported, so take only the parser out of it
    source = Path(sys.argv[0]).read_text("utf-8")
    node = next(
        n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef) and n.name == "Parser"
    )
    messagebox = MagicMock()
    code_text = f"from __future__ import annotations\n{ast.unparse(node)}"
    namespace = {"argparse": argparse, "io": io, "messagebox": messagebox}
    exec(code_text, namespace)
    parser = namespace["Parser"]("main.py")
    parser.add_argument("--version", action="version", version="v1")
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args([option])
    assert exc_info.value.code == code
    assert messagebox.showinfo.called == (code == 0)
    assert messagebox.showerror.called == (code != 0)


@pytest.mark.parametrize("text", [
    f"'Proxy-Authorization': 'Basic {COOKIE}'",
    f"('Proxy-Authorization', 'Basic {COOKIE}')",
    f"Cannot connect to http://{COOKIE}@proxy.example.com:8080",
    f"Cannot connect to http://name:{COOKIE}@proxy.example.com:8080",
])
def test_proxy_credentials_are_masked(text):
    masked = logs.mask(text)
    assert COOKIE not in masked
    assert "example.com" not in text or "proxy.example.com:8080" in masked


def test_notice_does_not_show_the_windows_user(folder):
    logger.error("so that the file exists")
    text = logs.describe(ValueError("reason"), "what")
    assert "ValueError: reason" in text and ".log" in text
    assert ":\\" not in text and str(folder.parent) not in text
