"""
Checks what the user sees when a login is needed. Nothing here connects to Twitch.
"""
from __future__ import annotations

import sys
import asyncio
import tkinter as tk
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
    # this is where it starts waiting for the user
    client.gui.coro_unless_closed = AsyncMock(side_effect=Stop)
    no_browser = SimpleNamespace(start=AsyncMock(side_effect=FileNotFoundError))
    monkeypatch.setitem(sys.modules, "zendriver", no_browser)

    async def main():
        with pytest.raises(Stop):
            await twitch._AuthState(client)._browser_login()

    asyncio.run(main())
    # brings back the full window from the tray, or the compact view
    client.gui.grab_attention.assert_called_once_with(sound=False)
    assert client.gui.print.call_args.kwargs == {"error": True}


def test_button_after_logging_in():
    root = tk.Tk()
    root.withdraw()

    async def main():
        form = gui.LoginForm(MagicMock(coro_unless_closed=lambda coro: coro), root)

        def button() -> tuple[str, str]:
            return form._button.cget("text"), str(form._button.cget("state"))

        login, logged_in = _("gui", "login", "button"), _("gui", "login", "logged_in")
        assert login != logged_in
        assert button() == (login, "disabled")
        # while it waits for the user
        waiting = asyncio.create_task(form.wait_for_login_press())
        await asyncio.sleep(0)
        assert button() == (login, "normal")
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        form.update(logged_in, 123)
        assert button() == (logged_in, "disabled")
        # logged out, or the login has expired
        form.update(_("gui", "login", "logging_in"), None)
        assert button() == (login, "disabled")

    try:
        asyncio.run(main())
    finally:
        root.destroy()
