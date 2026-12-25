"""
Checks what the user sees when a login is needed. Nothing here connects to Twitch.
"""
from __future__ import annotations

import gc
import sys
import asyncio
import tkinter as tk
from datetime import timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import aiohttp

import gui
import twitch
import cookie_store
from translate import _
from exceptions import ExitRequest
from constants import ClientType, State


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
        waiting = asyncio.create_task(twitch._AuthState(client)._browser_login())
        await asyncio.sleep(0.1)
        # the browser is open, and the button is there for when it doesn't work
        assert button() == (login, "normal")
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


REFUSED_BY_PROXY = aiohttp.ClientHttpProxyError(MagicMock(), (), status=407)


class SigningOut:
    """The real code for signing out, with a made up login, and with answers that aren't from Twitch."""

    def __init__(self, monkeypatch, path, answer) -> None:
        self.path = path
        self.answer = answer
        self.asked: list[tuple[str, str]] = []
        self.jar = aiohttp.CookieJar()
        self.jar.update_cookies({"auth-token": "made-up"}, ClientType.ANDROID_APP.CLIENT_URL)
        cookie_store.save_cookies(self.jar, path)
        session = SimpleNamespace(
            cookie_jar=self.jar, timeout=aiohttp.ClientTimeout(total=1), request=self.send
        )
        self.client = client = MagicMock(
            _client_type=ClientType.ANDROID_APP,
            _session=session,
            settings=SimpleNamespace(proxy=None),
            get_session=AsyncMock(return_value=session),
        )
        client.request = partial(twitch.Twitch.request, client)
        client.gui.close_requested = False
        client.gui.coro_unless_closed = lambda coro: coro
        # don't really wait before trying again
        client.gui.wait_until_closed = AsyncMock()
        client._auth_state = self.auth = twitch._AuthState(client)
        self.auth.access_token, self.auth.user_id = "made-up", 1
        monkeypatch.setattr(gui, "COOKIES_PATH", path)
        monkeypatch.setattr(gui.HelpTab, "REVOKE_TIME", timedelta(seconds=0.05))
        self.tab = gui.HelpTab.__new__(gui.HelpTab)
        self.tab._twitch, self.tab._invalidate_task = client, None

    async def send(self, method: str, url: str, *, data: dict[str, str], proxy: None):
        self.asked.append((url, data["token"]))
        # it's gone from this computer before anything can go wrong
        assert not len(self.jar)
        # without this, everything else that's still running would open the login page
        assert self.auth.access_token == "made-up"
        await asyncio.sleep(0)
        if len(self.asked) > 20_000:
            # there's no limit, and this is how the test finds out, instead of never ending
            return MagicMock(status=200, read=AsyncMock())
        if not isinstance(self.answer, int):
            raise self.answer
        return MagicMock(status=self.answer, read=AsyncMock())

    @property
    def messages(self) -> list[str]:
        # without the ones about trying again, because those come from somewhere else
        texts = [call.args[0] for call in self.client.print.call_args_list]
        return [text for text in texts if "取り消せませんでした" in text or "cookies.jar" in text]


@pytest.mark.parametrize("answer", [
    200, 400,
    # nobody answers, so it tries again until the time is over
    500, aiohttp.ClientConnectionError, asyncio.TimeoutError, REFUSED_BY_PROXY,
    # everything else ends it right away
    RuntimeError, aiohttp.ClientError,
])
def test_signing_out(monkeypatch, tmp_path, answer):
    async def main() -> SigningOut:
        out = SigningOut(monkeypatch, tmp_path / "cookies.jar", answer)
        assert out.path.exists()
        # pressing it again doesn't start it again
        out.tab.invalidate_token()
        task = out.tab._invalidate_task
        out.tab.invalidate_token()
        assert out.tab._invalidate_task is task
        await asyncio.wait_for(task, 5)
        return out

    out = asyncio.run(main())
    assert not out.path.exists() and not hasattr(out.auth, "access_token")
    assert set(out.asked) == {("https://id.twitch.tv/oauth2/revoke", "made-up")}
    assert (len(out.asked) > 1) is (answer not in (200, 400, RuntimeError, aiohttp.ClientError))
    out.client.change_state.assert_called_once_with(State.RESTART)
    assert ["取り消せませんでした" in message for message in out.messages] == [True] * (answer != 200)


def test_closing_while_signing_out(monkeypatch, tmp_path):
    async def main() -> None:
        out = SigningOut(monkeypatch, tmp_path / "cookies.jar", 200)
        out.client.gui.close_requested = True
        with pytest.raises(ExitRequest):
            await out.tab._invalidate_token()
        assert not out.path.exists()
        # this is what's done at the end, and it mustn't bring the login back
        cookie_store.save_cookies(out.jar, out.path)
        jar = aiohttp.CookieJar()
        cookie_store.load_cookies(jar, out.path)
        assert not [morsel for morsel in jar if morsel.key == "auth-token"]

    asyncio.run(main())


@pytest.mark.skipif(sys.platform != "win32", reason="other systems let go of open files")
@pytest.mark.parametrize("let_go", [True, False])
@pytest.mark.parametrize("answer", [400, ExitRequest])
def test_signing_out_with_a_file_in_use(monkeypatch, tmp_path, answer, let_go):
    async def main() -> None:
        # the application can also be closed in the meantime
        out = SigningOut(monkeypatch, tmp_path / "cookies.jar", answer)
        monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
        with out.path.open("rb") as file:
            out.tab.invalidate_token()
            while not out.asked:
                await asyncio.sleep(0)
            assert out.path.exists()
            if let_go:
                file.close()
            await out.tab._invalidate_task
        # otherwise, it'd be used again after the restart, or the next time
        assert out.path.exists() is not let_go
        assert sum("cookies.jar" in text for text in out.messages) == (not let_go)
        assert out.client.change_state.called is (answer == 400)

    asyncio.run(main())
