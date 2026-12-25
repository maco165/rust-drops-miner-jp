"""
Checks how often a lost websocket connection is made again. Nothing here connects to Twitch.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from yarl import URL
from aiohttp import web

import websocket
from twitch import Twitch

MAXIMUM = 3 * 60  # same as the application uses


class Stop(Exception):
    pass


def make_websocket(session) -> websocket.Websocket:
    twitch = MagicMock(settings=SimpleNamespace(proxy=None))
    twitch.get_session = AsyncMock(return_value=session)
    twitch.wait_until_login = AsyncMock(return_value=True)
    twitch.get_auth = AsyncMock(return_value=SimpleNamespace(access_token="abc123"))
    return websocket.Websocket(SimpleNamespace(_twitch=twitch), 0)


def record_delays(monkeypatch, uptimes: list[float]) -> list[float]:
    """
    Connects as many times as there are uptimes, without really waiting for anything.
    """
    now = 1000.0
    events: list[float] = []

    async def sleep(delay: float) -> None:
        nonlocal now
        now += delay
        events.append(delay)

    @asynccontextmanager
    async def ws_connect(url, **kwargs):
        yield MagicMock()

    monkeypatch.setattr(websocket, "time", lambda: now)
    monkeypatch.setattr(
        websocket, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep})
    )
    remaining = list(uptimes)

    async def main() -> None:
        nonlocal now
        socket = make_websocket(SimpleNamespace(ws_connect=ws_connect))
        async for _ in socket._backoff_connect("wss://example.com", maximum=MAXIMUM):
            if not remaining:
                raise Stop
            now += remaining.pop(0)

    with pytest.raises(Stop):
        asyncio.run(main())
    return events


def test_waits_longer_each_time(monkeypatch):
    delays = record_delays(monkeypatch, [0.1] * 12)
    assert len(delays) == 12
    for delay, expected in zip(delays, [1, 2, 4, 8, 16, 32, 64, 128]):
        assert expected * 0.9 <= delay <= expected * 1.1
    assert delays[8:] == [MAXIMUM] * 4


def test_reconnects_at_once_if_it_worked(monkeypatch):
    # Twitch asks for this from time to time
    assert record_delays(monkeypatch, [websocket.MIN_UPTIME, 3600, 7200]) == []


def test_starts_over_after_it_worked(monkeypatch):
    delays = record_delays(monkeypatch, [1, 1, 1, 3600, 1])
    assert [round(delay) for delay in delays] == [1, 2, 4, 1]


def test_real_connections():
    """
    The whole thing, with a server that hangs up right away - and it can be closed while waiting.
    """
    connections = 0

    async def handler(request):
        nonlocal connections
        connections += 1
        response = web.WebSocketResponse()
        await response.prepare(request)
        await response.close()
        return response

    async def main() -> None:
        app = web.Application()
        app.router.add_get("/", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        async with aiohttp.ClientSession() as session:
            local = SimpleNamespace(
                ws_connect=lambda url, **kwargs: session.ws_connect(f"http://127.0.0.1:{port}/")
            )
            socket = make_websocket(local)
            socket.start_nowait()
            task = socket._handle_task
            await asyncio.sleep(2)
            # at 0 and 1 seconds, with the next one at 3 seconds
            assert connections == 2
            # the application waits for this one when it's being closed
            await asyncio.wait_for(socket.stop(), 3)
            assert task.done()
        await runner.cleanup()

    asyncio.run(main())


def test_proxy_can_be_corrected_while_it_keeps_trying():
    wrong, right = URL("http://wrong:1"), URL("http://right:2")
    settings, used = SimpleNamespace(proxy=wrong), []

    async def request(method, url, *, proxy):
        used.append(proxy)
        if len(used) < 4:
            raise aiohttp.ClientConnectionError
        return MagicMock(status=200, read=AsyncMock())

    async def wait_until_closed():
        # the user does something in the meantime
        settings.proxy = right if len(used) == 1 else URL()

    client = MagicMock(settings=settings)
    client.get_session = AsyncMock(return_value=SimpleNamespace(request=request, timeout=aiohttp.ClientTimeout(total=1)))
    client.gui = SimpleNamespace(
        close_requested=False, coro_unless_closed=lambda coro: coro, wait_until_closed=wait_until_closed
    )

    async def main() -> None:
        async with Twitch.request(client, "GET", "https://example.com") as response:
            assert response.status == 200
        # somebody who asks for a certain one gets that
        async with Twitch.request(client, "GET", "https://example.com", proxy=wrong):
            pass

    asyncio.run(main())
    assert used == [wrong, right, None, None, wrong]


def test_every_connection_uses_the_current_proxy(monkeypatch):
    settings, used = SimpleNamespace(proxy=URL("http://wrong:1")), []

    def ws_connect(url, *, proxy):
        used.append(proxy)
        if len(used) == 3:
            raise Stop
        settings.proxy = URL("http://right:2") if len(used) == 1 else URL()
        raise aiohttp.ClientConnectionError

    monkeypatch.setattr(websocket.asyncio, "sleep", AsyncMock())
    socket = make_websocket(SimpleNamespace(ws_connect=ws_connect))
    socket._twitch.settings = settings

    async def main() -> None:
        async for _socket in socket._backoff_connect("wss://example.com", maximum=MAXIMUM):
            pass

    with pytest.raises(Stop):
        asyncio.run(main())
    assert used == [URL("http://wrong:1"), URL("http://right:2"), None]
