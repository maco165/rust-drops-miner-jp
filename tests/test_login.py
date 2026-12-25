"""
Checks what the user sees when a login is needed. Nothing here connects to Twitch.
"""
from __future__ import annotations

import gc
import sys
import asyncio
import tkinter as tk
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import gui
import twitch
from translate import _
from constants import ClientType


def test_login_is_visible(monkeypatch):
    class Stop(Exception):
        pass

    client = MagicMock(_client_type=ClientType.ANDROID_APP)
    # this is where it waits for the user, and the second time is after it didn't work
    client.gui.coro_unless_closed = AsyncMock(side_effect=[None, Stop])
    no_browser = SimpleNamespace(start=AsyncMock(side_effect=FileNotFoundError))
    monkeypatch.setitem(sys.modules, "zendriver", no_browser)

    async def main():
        with pytest.raises(Stop):
            await twitch._AuthState(client)._browser_login()

    asyncio.run(main())
    # brings back the full window from the tray, or the compact view
    client.gui.grab_attention.assert_called_once_with(sound=False)
    no_browser.start.assert_awaited_once()
    assert client.gui.print.call_args.kwargs == {"error": True}


def test_button_after_logging_in(monkeypatch, tmp_path):
    root = tk.Tk()
    root.withdraw()
    errors: list[str] = []

    class Browser:
        config = SimpleNamespace(user_data_dir=str(tmp_path / "uc_test"))
        main_tab = SimpleNamespace(url="https://www.twitch.tv/login")
        get = stop = AsyncMock()
        test_connection = AsyncMock(return_value=True)

    async def main():
        asyncio.get_running_loop().set_exception_handler(
            lambda loop, context: errors.append(context["message"])
        )
        manager = MagicMock(_close_requested=asyncio.Event())
        manager.coro_unless_closed = partial(gui.GUIManager.coro_unless_closed, manager)
        manager.login = form = gui.LoginForm(manager, root)
        client = MagicMock(_client_type=ClientType.ANDROID_APP, gui=manager)
        monkeypatch.setitem(
            sys.modules, "zendriver", SimpleNamespace(start=AsyncMock(return_value=Browser()))
        )

        def button() -> tuple[str, str]:
            return form._button.cget("text"), str(form._button.cget("state"))

        login, logged_in = _("gui", "login", "button"), _("gui", "login", "logged_in")
        assert login != logged_in
        assert button() == (login, "disabled")
        start = sys.modules["zendriver"].start
        waiting = asyncio.create_task(twitch._AuthState(client)._browser_login())
        await asyncio.sleep(0.1)
        # nothing opens by itself
        assert button() == (login, "normal") and not start.called
        form._button.invoke()
        await asyncio.sleep(0.1)
        # the browser is open, and the button is there for when it doesn't work
        assert button() == (login, "normal") and start.called
        Browser.main_tab.url = "https://www.twitch.tv/#access_token=made0up"
        assert await waiting == "made0up"
        form.update(logged_in, 123)
        await asyncio.sleep(0.1)
        assert button() == (logged_in, "disabled")
        # logged out, or the login has expired
        form.update(_("gui", "login", "logging_in"), None)
        assert button() == (login, "disabled")
        # nothing is left behind that'd end up as an error in the records
        manager._close_requested.set()
        await asyncio.sleep(0.1)
        gc.collect()

    try:
        asyncio.run(main())
    finally:
        root.destroy()
    assert not errors
