"""
Checks the tab for Kick. The pages are made up, and nothing connects anywhere else.
"""
from __future__ import annotations

import io
import sys
import json
import time
import asyncio
import logging
import threading
import tkinter as tk
from tkinter import ttk
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.error import HTTPError

import pytest
from PIL import Image
from yarl import URL

if sys.platform != "win32":
    pytest.skip("the tab is only there on Windows", allow_module_level=True)

import win32api
import win32con
import win32gui
import win32event
import win32process
import win32service

import gui
import kick_tab
import kick_drops
import kick_browser
from kick_browser import Browser, BrowserError
from texts import CLAIM_URL, KICK_WARNING
from translate import _
from widgets import Account, Section
from kick_drops import Campaign, Chooser, Progress, Reward, State, Stopwatch, Stream, parse_streams

REWARDS = (Reward("Early Hat", 1800), Reward("Tom's Box", 3600), Reward("Late Door", 10800))
PICTURE_COLOR = 200, 30, 60, 255
# the first reward that's ready has this button
OPEN_PAGE = "受け取りのページを開く"


def campaign(id_: str = "now", *, hours: float = 49, rewards=REWARDS, channels=()) -> Campaign:
    now = datetime.now(timezone.utc)
    return Campaign(
        id_, f"Campaign {id_}", now - timedelta(days=1), now + timedelta(hours=hours), rewards, frozenset(channels)
    )


@pytest.fixture(autouse=True)
def japanese():
    _.set_language("日本語")
    yield
    _.set_language("English")


@pytest.fixture(autouse=True)
def patient_tk(monkeypatch) -> None:
    """Loading Tk fails now and then, when Windows is busy with its files."""
    original = tk.Tk

    def create(**kwargs):
        for _ in range(9):
            try:
                return original(**kwargs)
            except tk.TclError:
                time.sleep(0.2)
        return original(**kwargs)

    monkeypatch.setattr(tk, "Tk", create)


def test_campaigns():
    def item(id_, *, category=13, status="active", ends_at="2027-01-07T19:00:00Z", channels=(), rewards=((60, "Box"),)):
        return {
            "id": id_, "name": f" {id_} ", "category": {"id": category}, "status": status,
            "starts_at": "2026-12-17T19:00:00.047782Z", "ends_at": ends_at,
            "channels": [{"slug": slug, "user": {"username": slug.upper()}} for slug in channels],
            "rewards": [{"name": name, "required_units": units} for units, name in rewards],
        }

    found = kick_drops.parse_campaigns(json.dumps({"data": [
        item("other game", category=5), item("over", status="expired"), item("empty", rewards=()),
        item("everyone", rewards=((180, "Late"), (60, "Early "))),
        item("later", channels=["B", "c-1"], ends_at="2027-02-01T00:00:00Z"), item("certain", channels=["A"]),
    ]}))
    # those with certain streamers come first
    assert [one.id for one in found] == ["certain", "later", "everyone"]
    everyone = found[-1]
    assert everyone.name == "everyone" and everyone.rewards == (Reward("Early", 3600), Reward("Late", 10800))
    assert everyone.seconds == 10800 and everyone.ends_at == datetime(2027, 1, 7, 19, tzinfo=timezone.utc)
    assert everyone.is_active(everyone.starts_at) and not everyone.is_active(everyone.ends_at)
    assert everyone.counts("anybody") and found[1].counts("b") and not found[1].counts("a")
    for nothing in ([], None):
        assert kick_drops.parse_campaigns(json.dumps({"data": nothing})) == []
    # a reward without any time can't be a part of it, and a date without a time zone is still a point in time
    odd, = kick_drops.parse_campaigns(json.dumps({"data": [
        item("odd", ends_at="2027-01-07T19:00:00", rewards=((0, "Nothing"), (-5, "Less"), (60, "Box"))),
        item("none", rewards=((0, "Nothing"),)),
    ]}))
    assert odd.rewards == (Reward("Box", 3600),) and odd.ends_at == datetime(2027, 1, 7, 19, tzinfo=timezone.utc)
    # numbers and dates like these can't be saved, or shown
    odd, = kick_drops.parse_campaigns(json.dumps({"data": [
        item("odd", ends_at="9999-12-31T23:59:59Z", rewards=((10**400, "Box"),)),
    ]}))
    assert odd.is_active(datetime.now(timezone.utc)) and odd.ends_at.astimezone().year in (2099, 2100)
    assert odd.seconds == kick_drops.MAX_UNITS * 60
    progress = kick_drops.parse_progress(json.dumps({"data": [{"id": "odd", "progress_units": 10**400}]}))
    assert progress == {"odd": Progress(kick_drops.MAX_UNITS * 60)}


def test_progress():
    text = json.dumps({"data": [
        {"id": "a", "progress_units": 75, "rewards": [
            {"required_units": 60, "claimed": True}, {"required_units": 120, "claimed": False}
        ]},
        {"id": "b", "progress_units": None, "rewards": None},
    ]})
    assert kick_drops.parse_progress(text) == {"a": Progress(75 * 60, frozenset({3600})), "b": Progress()}
    assert kick_drops.parse_progress(json.dumps({"data": None})) == {}


def test_stopwatch():
    now = [100.0]
    watch = Stopwatch(lambda: now[0])
    now[0] += 8
    assert watch.take() == 0 and not watch.running
    watch.start()
    now[0] += 8
    assert watch.take() == 8 and watch.running
    # the window was busy with something, but the stream went on
    now[0] += 120
    watch.start()
    assert watch.take() == 120
    watch.stop()
    now[0] += 8
    assert watch.take() == 0


def test_clock_goes_on_while_awake():
    begin, awake = time.monotonic(), kick_drops.awake_time()
    time.sleep(0.3)
    assert kick_drops.awake_time() - awake == pytest.approx(time.monotonic() - begin, abs=0.05)


def test_streams():
    def stream(name, mature=False):
        return {"channel": {"slug": name}, "is_mature": mature}

    streams = [
        stream("first"), stream("asks_first", True), stream("second-1"),
        # nothing like these can become a part of an address
        stream("../logout"), stream("a b"), stream("x?y"), stream(""),
    ]

    def parse(data):
        return [stream.name for stream in parse_streams(json.dumps({"data": data}))]

    for data in (streams, {"livestreams": streams}):
        assert parse(data) == ["first", "second-1"]
    # the ones that announce the Drops come first
    streams.append({**stream("third"), "title": "24/7 DROPS ON"})
    streams.append({**stream("fourth"), "title": None})
    assert parse(streams) == ["third", "first", "second-1", "fourth"]
    third, first, *_rest = parse_streams(json.dumps({"data": [{**streams[-2], "viewer_count": 12}, streams[0]]}))
    assert third == Stream("third", 12, True) and first == Stream("first", 0, False)
    # and then the ones that are likely to go on when they're minimized
    def started(name, hours, title=''):
        started_at = datetime.now(timezone.utc) - timedelta(hours=hours)
        return {**stream(name), "title": title, "start_time": f"{started_at:%Y-%m-%dT%H:%M:%SZ}"}

    streams = [started("a", 30), started("b", 30, "Drops"), started("c", 5), started("d", 5, "drops!")]
    assert parse(streams) == ["d", "b", "c", "a"]
    assert not kick_drops._is_young(None) and not kick_drops._is_young("yesterday")


def test_chooser():
    everyone, certain = campaign("everyone"), campaign("certain", channels=["c", "d"])
    chooser = Chooser()
    assert chooser.update([], [everyone]) is None and chooser.current is None
    assert chooser.update(["a", "b"], [everyone]) == "a"
    # it isn't the most popular one anymore
    assert chooser.update(["b", "a"], [everyone]) is None and chooser.current == "a"
    # one of those that aren't always live
    assert chooser.update(["b", "a", "d"], [certain, everyone]) == "d"
    assert chooser.update(["b", "c", "d"], [certain, everyone]) is None
    # the user comes first, but only with something that's live
    assert chooser.update(["b", "c", "d"], [certain, everyone], "x") is None and chooser.current == "d"
    assert chooser.update(["x", "b", "c", "d"], [certain, everyone], "x") == "x"
    assert chooser.update(["b", "c", "x"], [certain, everyone], "x") is None
    chooser.skip()
    assert chooser.update(["x", "b", "d"], [certain, everyone], "x") == "d"
    assert chooser.update(["x", "b"], [certain, everyone], "x") == "b"
    # that one can be tried again on purpose
    chooser.pick("x")
    assert chooser.update(["x", "b"], [certain, everyone], "x") == "x"
    # nothing is left to watch
    assert chooser.update(["x", "b"], []) is None and chooser.current is None


def test_state(tmp_path):
    path = tmp_path / "state.json"
    State({"a": 12.34}, {"a": {1800}}, "corner").save(path)
    assert State.load(path) == State({"a": 12.3}, {"a": {1800}}, "corner")
    # an older one also had a list of channels in there
    path.write_text(json.dumps({**json.loads(path.read_text("utf8")), "wanted": [["x", 60, 7.1]]}), encoding="utf8")
    assert State.load(path) == State({"a": 12.3}, {"a": {1800}}, "corner")
    # broken ones, and the one of the first version
    for broken in ("{", "[]", '{"seconds": 5}', '{"campaign_id": "x", "seconds": 5.0, "claimed": ["Hat"], "way": "hidden"}'):
        path.write_text(broken, encoding="utf8")
        assert State.load(path) == State()
    # numbers that can't be shown would keep the whole application from starting
    for number, expected in ((10**400, {}), (float("inf"), {"a": kick_drops.MAX_UNITS * 60}), (float("nan"), {"a": 0})):
        path.write_text(json.dumps({"seconds": {"a": number}, "claimed": {}, "way": ""}), encoding="utf8")
        assert State.load(path).seconds == expected
    assert list(tmp_path.iterdir()) == [path]


def make_picture() -> bytes:
    file = io.BytesIO()
    Image.new("RGB", (160, 160), PICTURE_COLOR[:3]).save(file, "PNG")
    return file.getvalue()


@pytest.fixture
def server():
    """A made-up website, with a stream that keeps on loading. Its first page logs the user in."""
    asked: list[tuple[str, dict[str, str]]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, dict(self.headers)))
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()
                return
            content = bytes(200_000) if self.path.startswith("/data") else make_picture() if self.path.startswith(
                "/drops/good"
            ) else b"{}" if self.path in (
                "/campaigns", "/progress"
            ) else (
                b"<title>made up</title><script>setInterval(() => {if (!(location.pathname === '/stops' && document.hidden))"
                b" fetch('/data?' + Math.random())}, 200)</script>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "max-age=60")
            if self.path == "/login":
                self.send_header("Set-Cookie", "session_token=12%7Cmade-up; Max-Age=9999; HttpOnly")
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{httpd.server_port}", asked=asked)
    httpd.shutdown()


def test_login_goes_only_where_it_belongs(server, monkeypatch):
    monkeypatch.setattr(kick_drops, "PROGRESS_URL", f"{server.url}/progress")
    monkeypatch.setattr(kick_drops, "CAMPAIGNS_URL", f"{server.url}/campaigns")
    monkeypatch.setattr(kick_drops, "parse_progress", lambda text: text)
    monkeypatch.setattr(kick_drops, "parse_campaigns", lambda text: text)
    assert kick_drops.fetch_progress("made-up") == kick_drops.fetch_campaigns() == "{}"
    assert [(path, headers.get("Authorization")) for path, headers in server.asked] == [
        ("/progress", "Bearer made-up"), ("/campaigns", None)
    ]
    # it always says what it is
    assert {headers["User-Agent"] for _, headers in server.asked} == {"rust-kick-drops/1.0"}
    server.asked.clear()
    with pytest.raises(HTTPError):
        kick_drops._fetch(f"{server.url}/moved", "made-up")
    assert [path for path, _ in server.asked] == ["/moved"]


@pytest.mark.parametrize("path, expected", (
    ("drops/reward-image/01m9-01m9_x.png", True), ("drops/a.webp", True),
    # it would lead to somewhere else, or to something else
    ("https://example.com/drops/a.png", False), ("//example.com/a.png", False), ("@example.com/a.png", False),
    ("drops/../login.png", False), ("drops//a.png", False), ("/drops/a.png", False), ("drops/a.png?b=c", False),
    ("drops/a.png#b", False), ("drops/a.png\n", False), ("drops/a%2e.png", False), ("drops/a", False), ("", False),
    (None, False), (5, False),
))
def test_addresses_of_pictures(path, expected):
    (found,) = kick_drops.parse_campaigns(json.dumps({"data": [{
        "id": "now", "name": "now", "category": {"id": 13}, "starts_at": "2026-12-17T19:00:00Z",
        "ends_at": "2027-01-07T19:00:00Z", "rewards": [{"name": "Hat", "required_units": 60, "image_url": path}],
    }]}))
    assert found.rewards == (Reward("Hat", 3600, path if expected else ''),)


def test_pictures(server, monkeypatch, tmp_path):
    monkeypatch.setattr(kick_drops, "PICTURE_URL", f"{server.url}/{{}}")
    folder, paths = tmp_path / "pictures", ["drops/good/1.png", "drops/good/2.png"]

    def load(*paths: str) -> tuple[list[str], list[str]]:
        """Which ones are there, and which ones have been asked for"""
        server.asked.clear()
        pictures = kick_drops.load_pictures(folder, paths)
        for picture in pictures.values():
            assert picture.size == (80, 80) and picture.getpixel((40, 40)) == PICTURE_COLOR
        # there's no login in it, and it says what it is
        assert all(
            "Authorization" not in headers and "Cookie" not in headers and headers["User-Agent"] == "rust-kick-drops/1.0"
            for _path, headers in server.asked
        )
        return list(pictures), [path.removeprefix("/") for path, _headers in server.asked]

    assert load(*paths) == (paths, paths)
    # only once, even after starting again
    assert load(*paths) == (paths, [])
    # the page isn't a picture, and the other one leads away. The rest is still there.
    assert load("drops/page.png", *paths, "moved") == (paths, ["drops/page.png", "moved"])
    # one that got broken is replaced
    files = sorted(folder.iterdir())
    assert len(files) == 2
    good = files[0].read_bytes()
    for broken in (b"", b"nothing", good[:60], good[:-30]):
        files[0].write_bytes(broken)
        found, asked = load(*paths)
        assert found == paths and len(asked) == 1 and files[0].read_bytes() == good
    # a small file can be a huge picture
    monkeypatch.setattr(kick_drops, "MAX_PIXELS", 80 * 80 - 1)
    assert load("drops/good/4.png", paths[1]) == ([paths[1]], ["drops/good/4.png"])
    monkeypatch.undo()
    monkeypatch.setattr(kick_drops, "PICTURE_URL", f"{server.url}/{{}}")
    # and those that aren't needed anymore are deleted, but nothing else
    (folder / "note.txt").touch()
    assert load("drops/good/3.png") == (["drops/good/3.png"], ["drops/good/3.png"])
    assert len(list(folder.glob("*.png"))) == 1 and (folder / "note.txt").exists()


@pytest.fixture
def browser(tmp_path, monkeypatch):
    """A real one, on the same desktop as the tests"""
    desktop = win32service.GetUserObjectInformation(
        win32service.GetThreadDesktop(win32api.GetCurrentThreadId()), win32con.UOI_NAME
    )
    original = win32process.STARTUPINFO

    def startup_info():
        info = original()
        info.lpDesktop = rf"WinSta0\{desktop}"
        return info

    monkeypatch.setattr(win32process, "STARTUPINFO", startup_info)
    monkeypatch.setattr(kick_browser, "START_TIME", 2.5)
    monkeypatch.setattr(kick_browser, "SETTLE_TIME", 2)
    browser = Browser(tmp_path / "chrome")
    yield browser
    browser.close()


def look(browser: Browser) -> tuple[bool, tuple[int, int, int, int]]:
    window, = browser._find_windows()
    return bool(win32gui.IsIconic(window)), win32gui.GetWindowRect(window)


def test_browser_with_a_window(server, browser, monkeypatch):
    commands: list[str] = []
    create = win32process.CreateProcess
    monkeypatch.setattr(win32process, "CreateProcess", lambda *args: commands.append(args[1]) or create(*args))
    assert not browser.ready and not browser.is_receiving()
    assert browser.play(f"{server.url}/a", kick_browser.CORNER) is True
    area = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))["Work"]
    assert look(browser) == (False, (area[2] - 180, area[3] - 60, area[2], area[3]))
    assert browser.ready and browser.is_receiving() and not browser.is_minimized()
    # another stream takes its place, and that's where the user has moved it to
    window, = browser._find_windows()
    win32gui.SetWindowPos(window, win32con.HWND_TOPMOST, 50, 60, 500, 350, win32con.SWP_NOACTIVATE)
    first = browser._find_process()
    # this one goes on while it's minimized
    assert browser.play(f"{server.url}/b", kick_browser.MINIMIZED) is True
    assert browser._find_process() not in (None, first)
    assert look(browser)[0] and browser.is_minimized() and browser._place == (50, 60, 550, 410)
    # and this one doesn't
    assert browser.play(f"{server.url}/stops", kick_browser.MINIMIZED) is False
    # it's the same without the button in the taskbar
    assert browser.play(f"{server.url}/a", kick_browser.HIDDEN) is True
    assert not browser._find_windows() and browser.is_receiving()
    process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, browser._find_process())
    browser.close()
    assert win32event.WaitForSingleObject(process, 0) == win32event.WAIT_OBJECT_0
    assert browser.play(f"{server.url}/stops", kick_browser.HIDDEN) is False
    # nothing hides what it is, or pretends that it's visible
    words = "AutomationControlled", "user-agent", "headless", "remote-debugging", "disable-features", "background"
    assert not [word for word in words for command in commands if word in command]
    # the login stays when it's closed, but not when it's deleted
    browser.close()
    assert browser._find_process() is None and browser.ready and not browser.is_receiving()
    settings = browser._folder / "Default" / "Secure Preferences"
    before = settings.read_bytes()
    browser.delete()
    assert not browser.ready and sorted(path.name for path in settings.parent.iterdir()) == [
        "Preferences", "Secure Preferences"
    ]
    # the extension is in there, so it doesn't have to be added again
    assert settings.read_bytes() == before


def test_browser_closed_too_early(server, browser, monkeypatch):
    sleep = time.sleep
    monkeypatch.setattr(
        kick_browser.time, "sleep",
        lambda seconds: browser.close() if seconds == kick_browser.START_TIME else sleep(seconds),
    )
    assert browser.play(f"{server.url}/a", kick_browser.MINIMIZED) is None
    assert browser._find_process() is None


def test_browser_reads_the_login(server, browser, monkeypatch):
    commands: list[str] = []
    create = win32process.CreateProcess
    monkeypatch.setattr(win32process, "CreateProcess", lambda *args: commands.append(args[1]) or create(*args))
    monkeypatch.setattr(kick_browser, "DOMAIN", "127.0.0.1")
    assert browser.play(f"{server.url}/a", kick_browser.CORNER) is True
    assert browser.read_login() is None and browser._find_process() is None
    assert browser.play(f"{server.url}/login", kick_browser.CORNER) is True
    browser.close()
    server.asked.clear()
    assert browser.read_login() == "12|made-up" and browser._find_process() is None
    # no website was open in the meantime, and nobody else could have asked for it
    assert not server.asked and "--remote-debugging-pipe" in commands[-1]
    assert not [command for command in commands if "remote-debugging-port" in command]
    assert not (browser._folder / "DevToolsActivePort").exists()
    # the login of another website isn't the right one
    monkeypatch.setattr(kick_browser, "DOMAIN", "kick.com")
    assert browser.read_login() is None
    # it's really gone after it was deleted, and the browser still works
    monkeypatch.setattr(kick_browser, "DOMAIN", "127.0.0.1")
    other = browser._folder / "Profile 1" / "Network" / "Cookies"
    other.parent.mkdir(parents=True)
    other.touch()
    browser.delete()
    assert not other.exists()
    assert browser.play(f"{server.url}/a", kick_browser.CORNER) is True and browser.read_login() is None


def test_browser_without_an_answer(browser, monkeypatch):
    """It has no window, so nobody could close it by hand."""
    def fail(_answers):
        raise ValueError("12|made-up")

    get_answer = Browser._get_answer
    for answer, seconds in ((fail, kick_browser.CLOSE_TIME), (fail, 0), (lambda _answers: {}, 0)):
        monkeypatch.setattr(Browser, "_get_answer", staticmethod(answer))
        monkeypatch.setattr(kick_browser, "CLOSE_TIME", seconds)
        with pytest.raises(BrowserError) as caught:
            browser.read_login()
        assert "made-up" not in str(caught.value) and caught.value.__cause__ is None
        end = time.monotonic() + 5
        while browser._find_process() is not None and time.monotonic() < end:
            time.sleep(0.05)
        assert browser._find_process() is None
    # nothing comes at all
    monkeypatch.setattr(kick_browser, "CLOSE_TIME", 15)
    monkeypatch.setattr(Browser, "_get_answer", staticmethod(get_answer))
    monkeypatch.setattr(Browser, "_tell", staticmethod(lambda output, method: None))
    monkeypatch.setattr(kick_browser, "WINDOW_TIME", 1)
    with pytest.raises(BrowserError, match="返事がありませんでした"):
        browser.read_login()
    assert browser._find_process() is None


def test_browser_is_never_left_behind(server, browser):
    assert browser.play(f"{server.url}/a", kick_browser.HIDDEN) is True
    process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, browser._find_process())
    # as if the program has crashed
    browser._job.Close()
    assert win32event.WaitForSingleObject(process, 5000) == win32event.WAIT_OBJECT_0


def test_quality_folder(tmp_path):
    browser = Browser(tmp_path / "日本語 kick" / "chrome")
    assert not browser.has_quality()
    browser.prepare_quality()
    manifest = json.loads((browser.quality_folder / "manifest.json").read_text("utf8"))
    script, = manifest["content_scripts"]
    # it's only for Kick, and can't do anything else
    assert script["matches"] == ["https://kick.com/*"] and "permissions" not in manifest
    assert [(browser.quality_folder / name).is_file() for name in script["js"]] == [True]
    # Chrome writes it down after the user has added it
    settings = tmp_path / "日本語 kick" / "chrome" / "Default" / "Secure Preferences"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"extensions": {"settings": {"x": {"path": "C:\\\\other"}}}}), "utf8")
    assert not browser.has_quality()
    settings.write_text(json.dumps(
        {"extensions": {"settings": {"x": {"path": str(browser.quality_folder)}}}}, ensure_ascii=False
    ), "utf8")
    assert browser.has_quality()


class App:
    """The tab with a browser that only writes down what it's told"""
    def __init__(self, tmp_path, monkeypatch, *, ready=True, campaigns=None):
        self.did: list[str] = []
        self.marks: list[bool] = []
        self.live: list[str] = ["a", "b"]
        self.saved: str | Exception | None = "made-up secret"
        self.campaigns: list[Campaign] | Exception = [campaign()] if campaigns is None else campaigns
        self.progress: dict[str, Progress] | Exception = {"now": Progress(600)}
        self.stops: set[tuple[str, str]] = set()
        self.inventory: list[tuple] = []
        self.pictures: list[dict[str, Image.Image]] = []
        self.agree = self.receiving = self.good_moment = True
        self.minimized = self.quality = False
        self.now = 0.0
        self.path = tmp_path / "kick"
        self.browser = SimpleNamespace(
            ready=ready, play=self.play, is_minimized=lambda: self.minimized,
            is_receiving=lambda: self.receiving, sign_in=self.sign_in,
            read_login=lambda: self.answer("login", self.saved),
            quality_folder=tmp_path / "160p", has_quality=lambda: self.quality,
            prepare_quality=lambda: self.did.append("prepare"), hand_over=self.hand_over,
            delete=lambda: self.did.append("delete"), close=lambda timeout=15: self.did.append("close"),
        )
        monkeypatch.setattr(kick_tab, "Browser", lambda folder: self.browser)
        monkeypatch.setattr(kick_tab, "webopen", lambda url: self.did.append(url))
        monkeypatch.setattr(kick_tab.messagebox, "askokcancel", lambda *args, **kwargs: self.agree)
        monkeypatch.setattr(kick_drops, "fetch_campaigns", lambda: self.answer("campaigns", self.campaigns))
        monkeypatch.setattr(kick_drops, "fetch_streams", lambda: [
            Stream(name, 100 - index, name != "e") for index, name in enumerate(self.live)
        ])
        monkeypatch.setattr(kick_drops, "is_good_moment", lambda: self.good_moment)
        monkeypatch.setattr(kick_drops, "fetch_progress", self.fetch_progress)
        self.open()

    def open(self):
        self.root = tk.Tk()
        card, side, footer, settings = parts = [ttk.Frame(self.root) for _ in range(4)]
        for part in parts:
            part.grid()
        section = Section(settings, "Kick")
        self.account = Account(section, "Kick", "sure?", lambda: self.tab.sign_in(), lambda: self.tab.sign_out())
        section.add_widget(self.account)
        self.tab = kick_tab.KickTab(
            card, side, footer, self.account, section, self.path,
            lambda percentage, ready: self.marks.append(ready), self.inventory.append, self.pictures.append,
        )
        self.tab._watch = Stopwatch(lambda: self.now)
        self.tab._fetch = self.fetch

    def close(self):
        self.tab._running = True
        self.tab.close()
        self.root.destroy()

    def fetch(self, func, callback):
        try:
            result = func()
        except Exception as exc:
            result = exc
        callback(result)

    def answer(self, name, result):
        self.did.append(name)
        if isinstance(result, Exception):
            raise result
        return result

    def fetch_progress(self, token):
        assert token == "made-up secret"
        if isinstance(self.progress, Exception):
            raise self.progress
        return self.progress

    def play(self, url, way):
        if "broken" in url:
            raise BrowserError("made up")
        name = url.removeprefix("https://kick.com/")
        self.did.append(f"{name} {way}")
        return (name, way) not in self.stops

    def sign_in(self):
        self.did.append("sign_in")
        self.browser.ready = True

    def hand_over(self, url):
        self.did.append(f"user: {url}")
        self.quality = self.agree
        # the guide is there for as long as the user needs it
        guide = self.tab._guide
        guide.update_idletasks()
        entries = [child for child in guide.winfo_children()[0].winfo_children() if child.winfo_class() == "TEntry"]
        assert [entry.get() for entry in entries] == ["chrome://extensions", str(self.browser.quality_folder)]

    def pass_time(self, seconds, *counted):
        """Kick counts for these campaigns in the meantime."""
        for _ in range(seconds):
            self.now += 1
            for id_ in counted:
                before = self.progress.get(id_, Progress())
                self.progress[id_] = Progress(before.seconds + 1, before.claimed)
            self.tab.tick()

    def did_now(self):
        result, self.did = self.did, []
        return result

    def seconds(self, id_="now"):
        return self.tab._state.seconds[id_]

    @property
    def message(self):
        return self.tab._card.message

    @property
    def watching(self):
        """What the first line on the card says"""
        return self.tab._card.state

    @property
    def rewards(self):
        return self.tab._card.rewards.rows

    @property
    def states(self):
        # the page can always be opened, but there's no reward next to that button
        return [row.cells[0].text for row in self.rewards if row.text and not row.heading]

    @property
    def lamps(self):
        return [lamp.label.cget("text") for lamp in (self.tab._login_lamp, self.tab._stream_lamp)]

    @property
    def buttons(self):
        tab = self.tab
        return [str(button.cget("state")) for button in (tab._sign_in, tab._start, tab._stop)]

    @property
    def login(self):
        """What the settings say about it, and the button that's next to that"""
        shown = [button for button in (self.account.sign_in, self.account.sign_out) if button.winfo_manager()]
        assert len(shown) == 1
        return self.account.text.text, str(shown[0].cget("text")), str(shown[0].cget("state"))


def test_everything_happens_by_itself(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    app = App(tmp_path, monkeypatch)
    app.pass_time(1)
    # what Kick knows comes first
    assert app.did_now() == ["campaigns", "login", "a hidden"] and app.seconds() == 600
    assert app.states == ["33.3%", "16.7%", "5.6%"]
    assert app.watching == "a を視聴中" and not app.message
    assert app.lamps == ["Kick ログイン済み", "窓を隠しています"]
    # it's written like on the page for Twitch
    card = app.tab._card
    assert card.title.text == "Early Hat" and card.time.text == "0:20:00" and card.bar.share == pytest.approx(1 / 3)
    assert (card.amount.cget("text"), card.detail.cget("text")) == ("33.3%", "10 / 30 分")
    assert app.rewards[0].cells[0].text == "0 / 3 ・ 残り 2:50:00"
    assert app.rewards[-1].cells[0].text == OPEN_PAGE and app.rewards[-1].cells[0].kind == "Soft"
    assert app.buttons == ["disabled", "disabled", "normal"]
    app.pass_time(1200, "now")
    assert app.states[0] == OPEN_PAGE and app.marks[-1] and not app.did_now()
    assert sum(getattr(row.cells[0], "text", None) == OPEN_PAGE for row in app.rewards) == 1
    app.rewards[1].cells[0].command()
    assert app.did_now() == [CLAIM_URL]
    app.pass_time(kick_tab.PAGE_DELAY + 5, "now")
    assert app.did_now() == [CLAIM_URL] and "「受け取る」を押して" in app.message
    # the user has pressed it, and doesn't have to tell
    app.progress["now"] = Progress(app.progress["now"].seconds, frozenset({1800}))
    app.pass_time(kick_tab.CHECK_INTERVAL, "now")
    assert not app.message
    assert app.states[0].startswith("受け取り済み") and not app.marks[-1] and not app.did_now()
    # the stream has ended, and later nobody is live
    app.live = ["b"]
    app.pass_time(300, "now")
    assert app.did_now() == ["b hidden"]
    app.live = []
    app.pass_time(300)
    assert app.did_now() == ["close"] and not app.tab._watch.running and "視聴中" not in app.watching
    app.live = ["c"]
    app.pass_time(300)
    assert app.did_now() == ["c hidden"]
    # Kick says that it's enough
    app.progress["now"] = Progress(REWARDS[-1].seconds, frozenset({1800, 3600}))
    while app.tab._chooser is not None:
        app.pass_time(1)
    assert app.did_now() == ["close"] and "残りを受け取って" in app.message
    # the list goes to what's left
    assert app.tab._card.rewards._main == "Late Door"
    # it waits for what's new by itself, so there's nothing to press
    assert app.watching == "アイドル" and app.tab._card.title.text == "全部見終わりました"
    assert app.buttons == ["disabled"] * 3 and not app.tab._card.buttons.winfo_manager()
    app.pass_time(kick_tab.PAGE_DELAY + 5)
    assert app.did_now() == [CLAIM_URL]
    app.close()
    app.did_now()
    # the last one is still there the next time
    app.open()
    app.pass_time(1)
    assert app.did_now() == ["campaigns", "login"] and app.states[2] == OPEN_PAGE
    app.pass_time(kick_tab.PAGE_DELAY + 5)
    assert app.did_now() == [CLAIM_URL]
    app.tab.start()
    assert "残りを受け取って" in app.message
    app.progress["now"] = Progress(REWARDS[-1].seconds, frozenset({1800, 3600, 10800}))
    app.pass_time(kick_tab.CHECK_INTERVAL)
    # there's nothing left to be claimed
    assert "全部受け取りました" in app.message and "残り" not in app.message
    app.tab.start()
    assert "全部受け取りました" in app.message
    app.close()
    app.did_now()
    app.open()
    app.pass_time(700)
    assert app.did_now() == ["campaigns"] and all(state.startswith("受け取り済み") for state in app.states)
    # it says the same as before, even though it hasn't asked Kick this time
    assert app.watching == "アイドル" and "全部受け取りました" in app.message
    card = app.tab._card
    assert card.title.text == "全部見終わりました" and card.time.text == "0:00" and card.bar.share == 1
    assert (card.amount.cget("text"), card.detail.cget("text")) == ("100%", "180 / 180 分")
    assert app.rewards[0].cells[0].text == "あと 2 日"
    assert app.lamps == ["Kick ログイン済み", "配信は開いていません"]
    app.close()
    # the login isn't written down anywhere
    assert "secret" not in caplog.text and "opening a (hidden)" in caplog.text
    assert "secret" not in (app.path / "state.json").read_text("utf8")


def test_certain_streamers(tmp_path, monkeypatch):
    """Those have their own rewards, and aren't always live."""
    special = campaign("special", rewards=(Reward("Fan Hat", 1200),), channels=["star", "moon"])
    app = App(tmp_path, monkeypatch, campaigns=[special, campaign()])
    app.progress = {}
    app.pass_time(1)
    assert app.did_now()[2:] == ["a hidden"] and app.states[0] == "0.0%"
    assert "配信者の指定あり" in app.rewards[0].text and app.rewards[0].heading
    app.live = ["a", "b", "moon"]
    app.pass_time(300, "now")
    assert app.did_now() == ["moon hidden"]
    # both of them count now
    before = app.seconds()
    app.pass_time(200, "now", "special")
    assert 200 <= app.seconds("special") <= 201 and app.seconds() == before + 200
    # it's the only one, so it isn't replaced when it stops
    app.receiving = False
    app.stops.add(("moon", "hidden"))
    fetch, app.tab._fetch = app.tab._fetch, lambda func, callback: (fetch(func, callback), setattr(app, "receiving", True))
    app.pass_time(30, "now", "special")
    assert app.did_now() == ["moon corner"] and "小さな窓" in app.message and "小さな窓" in app.lamps[1]
    assert app.seconds("special") <= 230
    # it's done, and the rest goes on with whoever is live
    app.progress["special"] = Progress(1200)
    app.live = ["a", "b"]
    app.pass_time(600, "now")
    assert [what for what in app.did_now() if what != CLAIM_URL] == ["a hidden"]
    app.close()


def test_switching_to_another_stream(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.live = list("abcde")
    assert not app.tab._list.rows
    app.pass_time(1)
    app.did_now()

    def switch(name):
        next(row for row in app.tab._list.rows if row.text == name).cells[0].command()

    rows = app.tab._list.rows
    assert [row.text for row in rows] == list("abcde") and rows[0].cells[0].text == "視聴中" and rows[0].raised
    assert rows[1].cells[1].text == "99"
    # its title doesn't say anything about the Drops
    assert [row.color for row in rows] == ["ink"] * 4 + ["muted"]
    app.pass_time(10, "now")
    seconds = app.seconds()
    switch("c")
    assert app.did_now() == ["c hidden"] and app.watching == "c を視聴中" and app.tab._list.rows[0].text == "c"
    # the time goes on, and it stays there
    app.pass_time(kick_tab.CHECK_INTERVAL + 5, "now")
    assert not app.did_now() and app.seconds() > seconds + 290
    # this one stops when it can't be seen, but it's what the user wants
    app.stops = {("d", "hidden")}
    switch("d")
    assert app.did_now() == ["d hidden", "d corner"] and app.lamps[1] == "小さな窓で見ています"
    # it's not live anymore, so it's back to choosing one automatically
    app.live = list("abc")
    app.pass_time(kick_tab.CHECK_INTERVAL, "now")
    assert app.did_now() == ["a hidden"]
    app.live = list("abcd")
    app.pass_time(kick_tab.CHECK_INTERVAL, "now")
    assert not app.did_now()
    # there's nothing to choose from while nothing is watched
    app.tab.stop()
    assert not app.tab._list.rows and app.lamps[1] == "配信は開いていません"
    app.close()


def test_what_the_inventory_gets(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch, campaigns=[campaign("special", channels=["star"]), campaign()])
    app.progress = {"now": Progress(1900, frozenset({1800})), "special": Progress(3600)}
    app.pass_time(1)
    special, now = app.inventory[-1]
    assert special.campaign.channels == {"star"} and not special.finished
    assert [(reward.name, reward.minutes) for reward in now.rewards] == [("Early Hat", 30), ("Tom's Box", 60), ("Late Door", 180)]
    assert [(reward.claimed, reward.ready) for reward in now.rewards] == [(True, False), (False, False), (False, False)]
    assert [reward.ready for reward in special.rewards] == [True, True, False]
    assert now.rewards[1].progress == pytest.approx(1900 / 3600, abs=0.001)
    app.close()


def test_pictures_for_the_inventory(tmp_path, monkeypatch, caplog):
    asked: list[tuple[str, set[str]]] = []
    there = {"drops/hat.png"}

    def load(folder, paths):
        asked.append((folder.relative_to(tmp_path).as_posix(), set(paths)))
        if not there:
            raise OSError
        return dict.fromkeys(there & set(paths), "a picture")

    monkeypatch.setattr(kick_drops, "load_pictures", load)
    both = {"drops/hat.png", "drops/box.png"}
    rewards = Reward("Hat", 1800, "drops/hat.png"), Reward("Box", 3600, "drops/box.png"), Reward("Door", 7200)
    app = App(tmp_path, monkeypatch, campaigns=[campaign(rewards=rewards)])
    app.pass_time(1)
    # one of them isn't there, so they're asked for again
    assert asked == [("kick/pictures", both)] and app.pictures == [{"drops/hat.png": "a picture"}]
    there.clear()
    app.pass_time(kick_tab.LOAD_INTERVAL, "now")
    assert len(asked) == 2 and len(app.pictures) == 1 and "pictures couldn't be loaded" in caplog.text
    there.update(both)
    app.pass_time(kick_tab.LOAD_INTERVAL, "now")
    assert len(asked) == 3 and app.pictures[1:] == [dict.fromkeys(both, "a picture")]
    # and now there's nothing left to ask for
    app.pass_time(kick_tab.LOAD_INTERVAL, "now")
    assert len(asked) == 3
    app.close()


def test_logging_in(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch, ready=False)
    app.pass_time(400)
    assert app.did_now() == ["campaigns"] and app.buttons == ["normal", "disabled", "disabled"]
    assert app.login == ("ログインしていません", "ログイン", "normal")
    # it says how it works, and what could happen
    assert app.watching == "ログインしていません" and app.lamps[0] == "Kick ログインしていません"
    assert KICK_WARNING in app.tab._help.text and app.tab._help.winfo_manager()
    app.agree = False
    app.account.sign_in.invoke()
    assert not app.did_now()
    # the user has closed it without logging in
    app.agree, app.saved = True, None
    app.account.sign_in.invoke()
    assert app.did_now() == ["sign_in", "login"] and "ログインが見つかりません" in app.message
    assert app.buttons == ["normal", "normal", "disabled"] and app.tab._chooser is None
    assert app.login == ("ログインしていません", "ログイン", "normal")
    app.saved = BrowserError("made up")
    app.tab.start()
    assert app.did_now() == ["login"] and app.message == "made up" and app.tab._chooser is None
    app.saved = "made-up secret"
    app.tab.sign_in()
    assert app.did_now() == ["sign_in", "login", "a hidden"] and app.buttons == ["disabled", "disabled", "normal"]
    assert app.lamps[0] == "Kick ログイン済み" and not app.tab._help.winfo_manager()
    app.close()


def test_logging_out(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.pass_time(10)
    assert app.login == ("ログイン済み", "ログアウト", "normal") and app.tab._watch.running
    app.did_now()
    app.agree = False
    app.account.sign_out.invoke()
    assert not app.did_now() and app.watching == "a を視聴中"
    # it can be done at any time, and nothing goes on without a login
    app.agree = True
    app.browser.delete = lambda: (app.did.append("delete"), setattr(app.browser, "ready", False))[0]
    app.account.sign_out.invoke()
    assert app.did_now() == ["delete"] and app.tab._token is None and not app.tab._watch.running
    assert app.login == ("ログインしていません", "ログイン", "normal") and app.watching == "ログインしていません"
    app.pass_time(kick_tab.CHECK_INTERVAL + 5)
    assert not app.did_now() and app.buttons == ["normal", "disabled", "disabled"]
    # it's gone even if something else goes wrong
    app.browser.ready = True
    app.tab.start()
    assert "login" in app.did_now() and app.tab._token is not None
    stop, fetch, waiting = app.tab.stop, app.tab._fetch, []
    monkeypatch.setattr(app.tab, "_fetch", lambda *args: waiting.append(args))
    monkeypatch.setattr(app.tab, "stop", MagicMock(side_effect=ZeroDivisionError))
    with pytest.raises(ZeroDivisionError):
        app.tab.sign_out()
    assert app.tab._token is None
    # nothing can be started until it's done, not even by itself
    assert app.tab._signing_in
    app.tab._refresh()
    assert app.buttons[1] == "disabled" and app.login[2] == "disabled"
    monkeypatch.setattr(app.tab, "stop", stop)
    app.tab._chooser = None
    app.tab.show([campaign("other")])
    assert app.tab._chooser is None and not app.did_now()
    monkeypatch.setattr(app.tab, "_fetch", fetch)
    fetch(*waiting[0])
    assert app.did_now() == ["delete"] and not app.tab._signing_in
    app.close()


def test_one_problem_does_not_stop_it(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    delays: list[int] = []
    monkeypatch.setattr(app.tab, "_root", SimpleNamespace(after=lambda delay, _func: delays.append(delay)))
    tick = app.tab.tick
    app.tab.tick = MagicMock(side_effect=ZeroDivisionError)
    with pytest.raises(ZeroDivisionError):
        app.tab._run_ticks()
    app.tab.tick = lambda: None
    app.tab._run_ticks()
    assert delays == [60_000, 1000]
    app.tab.tick = tick
    monkeypatch.undo()
    _.set_language("日本語")
    app.root.destroy()


def test_login_is_never_in_the_log(tmp_path, monkeypatch):
    hidden: list[str] = []
    monkeypatch.setattr(kick_tab.logs, "hide", hidden.append)
    app = App(tmp_path, monkeypatch)
    app.pass_time(5)
    assert hidden == [app.tab._token]
    app.close()


def test_login_belongs_to_the_user(tmp_path, monkeypatch):
    """There's nothing to press for as long as they have the browser."""
    app = App(tmp_path, monkeypatch, ready=False)
    app.pass_time(1)
    planned: list = []
    app.tab._fetch = lambda func, callback: planned.append((func, callback))
    app.tab.sign_in()
    assert app.login == ("ログイン中...", "ログイン", "disabled") and app.watching == "ログイン中..."
    assert "閉じてください" in app.message and app.buttons == ["disabled", "disabled", "disabled"]
    app.tab._fetch = app.fetch
    for func, callback in planned:
        app.fetch(func, callback)
    assert app.login == ("ログイン済み", "ログアウト", "normal")
    # adding the extension is something else
    app.tab._fetch = lambda func, callback: None
    app.tab.add_quality()
    assert app.login == ("ログイン済み", "ログアウト", "disabled")
    app.tab._fetch = app.fetch
    app.close()


def test_smallest_quality(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.pass_time(1)
    app.did_now()
    button = app.tab._quality
    assert str(button.cget("state")) == "normal" and button.winfo_manager()
    assert not app.tab._has_quality_label.winfo_manager()
    # the user has closed it without adding anything
    app.agree = False
    app.tab.add_quality()
    assert app.did_now() == ["prepare", "user: about:blank", "login", "a hidden"]
    assert "まだ入っていません" in app.message and str(button.cget("state")) == "normal"
    app.agree = True
    app.tab.add_quality()
    assert app.did_now() == ["prepare", "user: about:blank", "login", "a hidden"] and app.tab._guide is None
    assert app.tab._has_quality_label.winfo_manager() and not button.winfo_manager()
    assert app.watching == "a を視聴中" and not app.message
    app.close()


def test_kick_does_not_tell(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.path.mkdir()
    State({"now": 1900}).save(app.path / "state.json")
    app.root.destroy()
    app.open()
    app.progress = HTTPError("", 403, "", None, None)
    app.pass_time(1)
    # it goes on with an estimate, and doesn't ask again
    assert app.did_now() == ["campaigns", "login", "a hidden"] and app.tab._token is None
    app.progress = {"now": Progress(0)}
    app.pass_time(1000)
    # nobody knows if the first one was claimed already, so the page doesn't open for it
    assert app.seconds() == 2900 and not app.did_now() and app.states[0] == OPEN_PAGE
    assert app.tab._card.detail.cget("text") == "48 / 60 分 (目安)"
    app.pass_time(700 + kick_tab.PAGE_DELAY)
    assert app.did_now() == [CLAIM_URL] and app.states[1] == "受け取れるはず"
    # Kick could be behind, so it goes on for a bit longer
    app.tab._state.seconds["now"] = REWARDS[-1].seconds - 5
    app.pass_time(kick_tab.EXTRA_TIME)
    assert app.did_now() == [CLAIM_URL] and app.tab._watch.running
    app.pass_time(10)
    assert app.did_now() == ["close"] and not app.tab._watch.running
    app.root.destroy()


def test_problems_with_the_network(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch, campaigns=OSError())
    app.pass_time(299)
    assert app.did_now() == ["campaigns"] and "OSError" in app.tab._card.message
    app.campaigns = [campaign()]
    app.pass_time(2)
    assert app.did_now() == ["campaigns", "login", "a hidden"]
    # the time goes on without an answer, and gets corrected later
    app.progress = OSError()
    app.pass_time(320)
    assert app.seconds() == 920 and app.tab._token is not None
    app.progress = {"now": Progress(840)}
    app.pass_time(300)
    assert 840 <= app.seconds() < 1140 and app.tab._known_at is not None
    monkeypatch.setattr(kick_drops, "fetch_streams", lambda: app.answer("streams", OSError()))
    app.pass_time(300)
    assert app.did_now() == ["streams"] and app.tab._watch.running
    monkeypatch.setattr(kick_drops, "fetch_streams", lambda: app.answer("streams", HTTPError("", 429, "", None, None)))
    app.pass_time(1000)
    assert app.did_now() == ["streams", "close"] and "429" in app.message and app.tab._chooser is None
    app.close()


def test_one_page_for_several_rewards(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.good_moment = False
    app.pass_time(3500, "now")
    assert CLAIM_URL not in app.did_now()
    # the game is over
    app.good_moment = True
    app.pass_time(1000, "now")
    assert [what for what in app.did_now() if what != "campaigns"] == [CLAIM_URL]
    app.close()


def test_new_campaign(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch, campaigns=[])
    app.pass_time(60)
    assert app.did_now() == ["campaigns"] and "ありません" in app.tab._card.message
    app.campaigns = [campaign()]
    app.pass_time(kick_tab.LOAD_INTERVAL)
    assert app.did_now() == ["campaigns", "login", "a hidden"]
    # it's over in the meantime
    app.tab.show([campaign(hours=0.01)])
    app.pass_time(1)
    assert app.tab._chooser is not None
    app.tab.show([campaign(hours=-1)])
    app.pass_time(1)
    assert app.did_now() == ["close"] and app.tab._chooser is None and not app.marks[-1]
    # the user has stopped it, so it doesn't start again on its own
    app.tab.show([campaign()])
    app.tab.start()
    app.tab.stop()
    app.did_now()
    app.pass_time(kick_tab.LOAD_INTERVAL + 10)
    assert app.did_now() == ["campaigns"]
    app.close()


def test_streams_that_stop(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.live = list("abcdefgh")
    app.stops = {("a", "hidden"), ("b", "hidden")}
    app.pass_time(1)
    assert app.did_now()[2:] == ["a hidden", "b hidden", "c hidden"] and app.tab._watch.running
    # one stops later on, and what was counted since the last time it was fine is taken back
    app.pass_time(58)
    seconds = app.seconds()
    app.receiving = False
    app.stops.add(("d", "hidden"))
    fetch, app.tab._fetch = app.tab._fetch, lambda func, callback: (fetch(func, callback), setattr(app, "receiving", True))
    app.pass_time(2)
    assert app.did_now() == ["d hidden", "e hidden"] and seconds - 31 <= app.seconds() <= seconds - 26
    # none of them goes on
    app.tab.stop()
    app.stops = {(name, "hidden") for name in app.live}
    app.tab.start()
    assert app.did_now() == ["close", "login"] + [f"{name} hidden" for name in "abcde"] + ["a corner"]
    assert "右下に出しておく" in app.message and app.lamps[1] == "小さな窓で見ています"
    # what the user has chosen is still there the next time
    app.stops = set()
    box = app.tab._way_box
    assert box.enabled
    for index, (way, name) in enumerate(kick_tab.WAY_NAMES.items()):
        app.tab.stop()
        assert app.tab._way_box.enabled
        app.tab._way_box.choose(index)
        app.close()
        app.did_now()
        app.open()
        app.pass_time(1)
        box = app.tab._way_box
        assert app.did_now()[2:] == [f"a {way}"] and box.values[box.index] == name
    app.close()


def test_changing_the_way_while_watching(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.pass_time(10)
    app.did_now()
    box, seconds = app.tab._way_box, app.seconds()
    box.choose(2)
    # it's the same stream in another window, and the time goes on
    assert app.did_now() == ["a corner"] and app.watching == "a を視聴中" and app.lamps[1] == "小さな窓で見ています"
    app.pass_time(10, "now")
    assert app.seconds() > seconds + 8 and State.load(app.path / "state.json").way == "corner"
    # this one can't go on like that, so there's another one
    app.stops = {("a", "hidden")}
    box.choose(0)
    assert app.did_now() == ["a hidden", "b hidden"] and app.watching == "b を視聴中"
    # nothing opens just because of that
    app.tab.stop()
    app.did_now()
    box.choose(1)
    assert not app.did_now() and box.enabled
    app.tab.start()
    assert app.did_now() == ["login", "a minimized"]
    app.close()


def test_problems_with_the_window(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.path.mkdir()
    State(way="corner").save(app.path / "state.json")
    app.root.destroy()
    app.open()
    monkeypatch.setattr(kick_tab, "CHECK_INTERVAL", 10**6)
    app.pass_time(30)
    assert app.did_now()[2:] == ["a corner"]
    # the user has minimized it: it goes on once the window is back
    app.receiving, app.minimized = False, True
    app.pass_time(400)
    assert app.seconds() == 629 and not app.did_now() and "小さな窓" in app.message
    app.tab._check_streams()
    assert not app.did_now()
    app.receiving, app.minimized = True, False
    app.pass_time(200)
    seconds = app.seconds()
    assert seconds > 780
    # nothing comes in: the time stops, and the same stream is opened again
    app.receiving = False
    app.pass_time(60)
    assert app.seconds() <= seconds and "届いていない" in app.message
    app.tab._check_streams()
    assert app.did_now() == ["a corner"] and app.tab._watch.running
    # a stream can't be opened
    app.live = ["broken"]
    app.tab._check_streams()
    assert app.tab._chooser is None and not app.tab._watch.running and app.message == "made up"
    app.close()


def test_real_moment():
    assert kick_drops.is_good_moment() in (True, False)


def test_tab_in_the_window(monkeypatch, tmp_path):
    """Nothing happens in there before the application runs."""
    monkeypatch.setattr(gui, "WORKING_DIR", tmp_path)
    monkeypatch.setattr(kick_drops, "fetch_campaigns", lambda: pytest.fail("network"))
    closed: list[float] = []
    monkeypatch.setattr(kick_browser.Browser, "close", lambda self, timeout: closed.append(timeout))

    async def main() -> None:
        settings = MagicMock(
            tray=False, dark_mode=False, compact=False, language="日本語", proxy=URL(), logging_level=40
        )
        manager = gui.GUIManager(MagicMock(settings=settings))
        try:
            switch = manager.tabs.switch
            assert list(switch.states) == ["Twitch", "Kick"] and switch.selected == "Twitch"
            assert manager.kick is not None and not manager.kick._running
            manager.kick._show_state("45%", True)
            assert switch.states["Kick"] == ("45%", True)
        finally:
            manager.close_window()

    asyncio.run(main())
    # the stream ends together with the window
    assert closed == [3] and not list(tmp_path.iterdir())
