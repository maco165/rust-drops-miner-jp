"""
Checks the notice about new releases, and the tool listing the upstream changes.
Nothing here leaves this computer - GitHub is replaced with a local server and local repositories.
"""
from __future__ import annotations

import os
import sys
import asyncio
import logging
import subprocess
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from yarl import URL
from aiohttp import web, test_utils

import gui
import pack
import updates
import upstream_status
from version import JP_VERSION, __version__
from constants import WINDOW_TITLE

# the page can stay the same for several versions, so its name doesn't say anything
TAG_URL = f"{updates.RELEASES_URL}/tag/v1.0.0-kick"
NEW_TEXT = "新しい版 9.1.0 があります"


def make_release(*names: str, link: Any = TAG_URL) -> dict[str, Any]:
    return {"tag_name": "v1.0.0-kick", "html_url": link, "assets": [{"name": name} for name in names]}


def make_name(version: str) -> str:
    return f"Rust-Drops-Miner-JP-Kick-v{version}-windows.zip"


# the main version is in there too, and its number has nothing to do with this one
MAIN_RELEASE = make_release("Rust-Drops-Miner-JP-v99.0.0-windows.zip", link=f"{updates.RELEASES_URL}/tag/v99.0.0")
NEW_RELEASE = make_release("notes.txt", make_name("9.1.0"))


class GitHub:
    """Local server standing in for GitHub, remembering every request it gets."""
    def __init__(self, monkeypatch, response=(MAIN_RELEASE, NEW_RELEASE), status: int = 200):
        self.monkeypatch = monkeypatch
        self.response = response
        self.status = status
        self.requests: list[web.BaseRequest] = []

    async def handle(self, request: web.BaseRequest) -> web.StreamResponse:
        self.requests.append(request)
        if self.response is None:
            await asyncio.sleep(60)
        if isinstance(self.response, str):
            response = web.Response(
                text=self.response, status=self.status, content_type="application/json"
            )
        else:
            response = web.json_response(self.response, status=self.status)
        response.set_cookie("tracking", "from-github")
        return response

    async def __aenter__(self) -> GitHub:
        self.server = test_utils.RawTestServer(self.handle)
        await self.server.start_server()
        self.monkeypatch.setattr(updates, "API_URL", str(self.server.make_url("/latest")))
        return self

    async def __aexit__(self, *args) -> None:
        await self.server.close()


@pytest.fixture(autouse=True)
def no_window_logging(monkeypatch):
    # windows from the other tests are gone by now, but their logging handlers are not
    monkeypatch.setattr(logging.getLogger("TwitchDrops"), "handlers", [])


@pytest.fixture
def client() -> MagicMock:
    client = MagicMock()
    client.settings = SimpleNamespace(check_updates=True, proxy=URL())
    return client


def check(github: GitHub, client: MagicMock, times: int = 1) -> None:
    async def main() -> None:
        announced: set[str] = set()
        async with github:
            for _ in range(times):
                await updates.check_release(client, announced)

    asyncio.run(main())


async def wait_for(condition) -> None:
    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), 5)


def test_versions():
    parse = updates.parse_version
    assert parse("1.10.0") > parse("1.9.0")
    assert parse("v1.0.1") > parse("1.0.0")
    assert parse("v2.0.0") == parse("2.0.0") == parse("2.0")
    for text in ("", "v", "latest", "1.1.0-beta", "1..2", "1.1\n", "１.２", "9" * 5000):
        assert parse(text) is None
    assert parse(JP_VERSION) is not None
    assert WINDOW_TITLE == f"Rust Drops Miner JP v{JP_VERSION}"


def test_files_are_recognized():
    # it's what the tool for packing makes
    assert updates.FILE_PATTERN.fullmatch(pack.ARCHIVE_PATH.name)[1] == JP_VERSION
    for name in ("Rust-Drops-Miner-JP-v1.0.0-windows.zip", "Rust-Drops-Miner-JP-Kick-v1.0.0", "Source code (zip)"):
        assert updates.FILE_PATTERN.fullmatch(name) is None


def test_new_release_is_announced_once(monkeypatch, client):
    check(GitHub(monkeypatch), client, times=2)
    client.gui.status.set_version.assert_called_with(NEW_TEXT, TAG_URL)
    client.print.assert_called_once_with(f"{NEW_TEXT}：{TAG_URL}")


def test_newest_one_counts(monkeypatch, client):
    other = f"{updates.RELEASES_URL}/tag/v1.0.2-kick"
    check(GitHub(monkeypatch, [
        make_release(make_name("9.0.9")), make_release(make_name("9.10.0"), link=other), NEW_RELEASE,
    ]), client)
    client.gui.status.set_version.assert_called_once_with("新しい版 9.10.0 があります", other)


@pytest.mark.parametrize("version", [JP_VERSION, "0.9.0"])
def test_no_newer_release(monkeypatch, client, version):
    check(GitHub(monkeypatch, [MAIN_RELEASE, make_release(make_name(version))]), client)
    client.gui.status.set_version.assert_called_once_with("最新の版です")
    client.print.assert_not_called()


@pytest.mark.parametrize("response, status", [
    ({"message": "Not Found"}, 404),
    ({"message": "rate limit"}, 403),
    ([NEW_RELEASE], 500),
    (None, 200),  # no response in time
    ("{broken", 200),
    ("[" * 100_000, 200),
    ([], 200),
    # only the main version
    ([MAIN_RELEASE], 200),
    ({}, 200),
    ([None], 200),
    ([{**NEW_RELEASE, "assets": None}], 200),
    ([{**NEW_RELEASE, "assets": [{"name": None}]}], 200),
    ([make_release(make_name("..")), make_release(make_name("1..2"))], 200),
])
def test_failures_are_only_logged(monkeypatch, client, caplog, response, status):
    caplog.set_level(logging.INFO, "TwitchDrops")
    monkeypatch.setattr(updates, "TIMEOUT", timedelta(seconds=0.2 if response is None else 10))
    github = GitHub(monkeypatch, response, status)
    check(github, client)
    assert len(github.requests) == 1
    client.gui.status.set_version.assert_not_called()
    client.print.assert_not_called()
    assert [record.levelno for record in caplog.records] == [logging.INFO]


def test_no_connection(monkeypatch, client, caplog):
    caplog.set_level(logging.INFO, "TwitchDrops")
    monkeypatch.setattr(updates, "API_URL", f"http://127.0.0.1:{test_utils.unused_port()}/")
    asyncio.run(updates.check_release(client, set()))
    client.gui.status.set_version.assert_not_called()
    assert [record.levelno for record in caplog.records] == [logging.INFO]


def test_nothing_from_twitch_is_sent(monkeypatch, client):
    client._auth_state.access_token = "fake-token"
    github = GitHub(monkeypatch)
    check(github, client, times=2)
    assert len(github.requests) == 2
    for request in github.requests:
        assert set(request.headers) == {"Host", "User-Agent", "Accept", "Accept-Encoding"}
        assert request.headers["User-Agent"] == f"rust-drops-miner-jp/{JP_VERSION}"
        assert "fake-token" not in str(request.headers) + str(request.url)
    # the session from Twitch, which has the cookies, is never touched
    client.get_session.assert_not_called()
    client.request.assert_not_called()


def test_proxy_is_used(monkeypatch, client):
    async def main() -> list[web.BaseRequest]:
        async with GitHub(monkeypatch) as github:
            client.settings.proxy = github.server.make_url("/")
            # this address doesn't exist, so only the proxy is able to answer
            monkeypatch.setattr(updates, "API_URL", "http://github.invalid/latest")
            await updates.check_release(client, set())
            return github.requests

    requests = asyncio.run(main())
    assert [request.headers["Host"] for request in requests] == ["github.invalid"]
    client.gui.status.set_version.assert_called_once_with(NEW_TEXT, TAG_URL)


@pytest.mark.parametrize("link", [
    None,
    5,
    "https://example.com/maco165/rust-drops-miner-jp/releases/tag/v9.1.0",
    "https://github.com/someone/rust-drops-miner-jp/releases/tag/v9.1.0",
    f"{updates.RELEASES_URL}/../../../someone/else",
    f"{updates.RELEASES_URL}/tag/%2e%2e/%2e%2e/%2e%2e/%2e%2e/someone",
    f"{updates.RELEASES_URL}.example.com/",
    f"{TAG_URL}\n",
])
def test_unexpected_links_are_not_used(monkeypatch, client, link):
    check(GitHub(monkeypatch, [make_release(make_name("9.1.0"), link=link)]), client)
    client.gui.status.set_version.assert_called_once_with(NEW_TEXT, updates.RELEASES_URL)


def test_setting_can_be_switched_while_running(monkeypatch, client):
    monkeypatch.setattr(updates, "SETTING_INTERVAL", timedelta(seconds=0.01))
    monkeypatch.setattr(updates, "CHECK_INTERVAL", timedelta(seconds=0.05))
    client.settings.check_updates = False

    async def main() -> None:
        async with GitHub(monkeypatch) as github:
            task = asyncio.create_task(updates.watch_releases(client))
            await asyncio.sleep(0.3)
            assert not github.requests
            client.settings.check_updates = True
            # it also repeats
            await wait_for(lambda: len(github.requests) >= 2)
            client.settings.check_updates = False
            await asyncio.sleep(0.1)  # let the last one finish
            count = len(github.requests)
            await asyncio.sleep(0.3)
            assert len(github.requests) == count
            task.cancel()

    asyncio.run(main())


def test_checks_once_per_interval(monkeypatch, client):
    monkeypatch.setattr(updates, "SETTING_INTERVAL", timedelta(seconds=0.01))

    async def main() -> None:
        async with GitHub(monkeypatch) as github:
            task = asyncio.create_task(updates.watch_releases(client))
            await asyncio.sleep(0.3)
            assert len(github.requests) == 1
            task.cancel()

    asyncio.run(main())
    assert updates.CHECK_INTERVAL == timedelta(hours=24)


def test_nothing_is_left_after_closing(monkeypatch, client):
    sessions = []
    original = updates.aiohttp.ClientSession

    def create_session(*args, **kwargs):
        sessions.append(original(*args, **kwargs))
        return sessions[-1]

    monkeypatch.setattr(updates.aiohttp, "ClientSession", create_session)

    async def main() -> None:
        # close in the middle of a request
        async with GitHub(monkeypatch, None) as github:
            before = asyncio.all_tasks()
            task = asyncio.create_task(updates.watch_releases(client))
            await wait_for(lambda: github.requests)
            task.cancel()
            await asyncio.wait([task], timeout=5)
            assert task.cancelled()
            assert [session.closed for session in sessions] == [True]
            names = [t.get_coro().__qualname__ for t in asyncio.all_tasks() - before]
            assert not [name for name in names if "watch_releases" in name]

    asyncio.run(main())
    # main.py can't be started here, but it has to be what does the above
    source = Path(sys.argv[0]).read_text(encoding="utf8")
    assert "update_task = asyncio.create_task(watch_releases(client))" in source
    assert "update_task.cancel()" in source.partition("finally:\n            if sys")[2]


@pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
def test_status_bar(monkeypatch):
    opened = []
    monkeypatch.setattr(gui, "webopen", opened.append)

    def texts(widget) -> list[str]:
        own = [str(widget.cget("text"))] if "text" in widget.keys() else []
        return own + [text for child in widget.winfo_children() for text in texts(child)]

    async def main() -> None:
        settings = MagicMock(
            tray=False, dark_mode=False, compact=False, language="日本語", proxy=URL(), logging_level=40
        )
        manager = gui.GUIManager(MagicMock(settings=settings))
        root, status = manager._root, manager.status
        try:
            root.deiconify()
            root.update()
            size = root.winfo_reqwidth(), root.winfo_reqheight()
            status.update("左の表示")
            status.set_version(NEW_TEXT, TAG_URL)
            root.update()
            # the window doesn't change its size, and the text is on the right side
            assert (root.winfo_reqwidth(), root.winfo_reqheight()) == size
            label, *others = status._versions
            # it's on the page for Kick too
            assert all(other.cget("text") == NEW_TEXT for other in others)
            frame = label.master
            assert label.winfo_x() + label.winfo_width() > frame.winfo_width() - 20
            label.event_generate("<ButtonRelease-1>")
            assert opened == [TAG_URL]
            status.set_version("最新の版です")
            label.event_generate("<ButtonRelease-1>")
            assert opened == [TAG_URL]
            assert status.text == status._card.state == "左の表示"
            shown = texts(root)
            assert shown[shown.index("元のツールの版：") + 1] == __version__
        finally:
            root.destroy()

    asyncio.run(main())


###################
# UPSTREAM STATUS #
###################


class Repo:
    def __init__(self, path: Path):
        self.path = path
        path.mkdir(exist_ok=True)

    def git(self, *args: str) -> str:
        return subprocess.run(
            [
                "git", "-c", "user.name=Test", "-c", "user.email=test@example.com",
                "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args,
            ],
            cwd=self.path, check=True, capture_output=True, encoding="utf8",
        ).stdout.strip()

    def commit(self, title: str, *files: str) -> str:
        for name in files:
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf8", newline='\n') as file:
                file.write(f"{title}\n")
        self.git("add", "-A")
        self.git("commit", "-m", title, "--date=2026-01-02T03:04:05")
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path) -> tuple[Repo, Repo]:
    upstream = Repo(tmp_path / "upstream")
    upstream.git("init", "--initial-branch=master")
    upstream.commit("Base", "twitch.py", "gui.py", "lang/Polski.json")
    fork = Repo(tmp_path / "fork")
    fork.git("init", "--initial-branch=main")
    fork.git("pull", str(upstream.path), "master")
    fork.commit("Fork only", "pack.py")
    return upstream, fork


def run_status(repos: tuple[Repo, Repo]) -> tuple[int, str]:
    upstream, fork = repos
    code = upstream_status.main(fork.path, str(upstream.path))
    path = fork.path / "docs" / "upstream.md"
    return code, path.read_text(encoding="utf8") if path.exists() else ''


def test_upstream_up_to_date(repos, capsys):
    code, text = run_status(repos)
    assert code == 0
    assert "まだ取り込んでいないコミット：0 件" in text
    assert "Base" in text and "Fork only" not in text
    assert "まだ取り込んでいないコミット：0 件" in capsys.readouterr().out
    # there's nothing to push to
    assert repos[1].git("remote") == ''


def test_upstream_missing_commits(repos, capsys):
    upstream, fork = repos
    urgent = upstream.commit("Hash update (#1131)", "gui.py", "twitch.py")
    picked = upstream.commit("Picked", "channel.py")
    upstream.commit("Window | fix, GH-12", "gui.py", "lang/Polski.json")
    upstream.commit("Japanese", "lang/日本語.json")
    upstream.commit("Unknown file", "something.py")
    upstream.commit("Translations", "lang/Polski.json", "lang/Español.json")
    upstream.commit("Linux", "appimage/AppImageBuilder.yml", "build.sh")
    fork.git("fetch", str(upstream.path), "master")
    fork.git("cherry-pick", picked)
    assert fork.git("rev-parse", "HEAD") != picked

    status = upstream_status.get_status(fork.path, upstream.git("rev-parse", "HEAD"))
    assert status.last.sha == picked
    assert {commit.title: commit.category for commit in status.missing} == {
        "Hash update (No.1131)": upstream_status.URGENT,
        "Window | fix, No.12": upstream_status.SCREEN,
        "Japanese": upstream_status.SCREEN,
        "Unknown file": upstream_status.SCREEN,
        "Translations": upstream_status.SCREEN,
        "Linux": upstream_status.UNUSED,
    }
    code, text = run_status(repos)
    assert code == 0
    assert (
        f"| {upstream_status.URGENT} | 2026-01-02 | Hash update (No.1131)"
        f" | [{urgent[:7]}]({upstream_status.UPSTREAM_URL}/commit/{urgent}) |"
    ) in text
    assert "Window \\| fix" in text
    assert "#1131" not in text + capsys.readouterr().out


def test_upstream_without_connection(repos, capsys):
    upstream, fork = repos
    code = upstream_status.main(fork.path, str(upstream.path / "missing"))
    assert code == 1
    assert "ネットの接続を確かめて" in capsys.readouterr().out
    assert not (fork.path / "docs").exists()


def test_failed_check_is_repeated_soon(monkeypatch, client):
    monkeypatch.setattr(updates, "SETTING_INTERVAL", timedelta(seconds=0.01))
    monkeypatch.setattr(updates, "RETRY_INTERVAL", timedelta(seconds=0.02))
    results = [False, False, True]
    calls = []

    async def check_release(*args) -> bool:
        calls.append(args)
        return results[len(calls) - 1]

    monkeypatch.setattr(updates, "check_release", check_release)

    async def main() -> None:
        task = asyncio.create_task(updates.watch_releases(client))
        await wait_for(lambda: len(calls) >= 3)
        await asyncio.sleep(0.2)
        task.cancel()

    asyncio.run(main())
    # once it works, the next one is a day later
    assert len(calls) == 3
