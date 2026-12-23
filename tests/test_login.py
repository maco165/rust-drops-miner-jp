"""
Checks what the user sees when a login is needed. Nothing here connects to Twitch.
"""
from __future__ import annotations

import sys
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import twitch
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
