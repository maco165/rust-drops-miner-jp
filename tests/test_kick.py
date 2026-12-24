"""
Checks the tab for Kick. The pages are made up, and nothing connects anywhere else.
"""
from __future__ import annotations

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
from kick_drops import (
    Campaign, Chooser, Progress, Reward, State, WatchTimer, parse_page, parse_streams
)

BOX = """
<a class="drop-box"><div class="drop-box-footer"><span class="drop-type">{name}</span>
    <div class="drop-time">
        <i class="mdi mdi-clock"></i>
        <span>{time}</span>
    </div></div></a>
"""
PAGE = """
<h2 class="event-title">Made &amp; Up 2026</h2>
<span class="date" data-date-id="abc123-1797534000">December 17</span> -
<span class="date" data-date-id="abc456-1799348400">January 7</span>
""" + BOX.format(name="Tom&#x27;s Box", time="1 Hour") + BOX.format(name="Late Door", time="3 Hours") + (
    BOX.format(name="Early Hat", time="30 Minutes")
)
REWARDS = (Reward("Early Hat", 1800), Reward("Tom's Box", 3600), Reward("Late Door", 10800))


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


def test_page():
    campaign = parse_page(PAGE)
    assert campaign is not None and campaign.name == "Made & Up 2026"
    assert campaign.rewards == REWARDS
    assert campaign.ends_at == datetime(2027, 1, 7, 19, tzinfo=timezone.utc)
    assert campaign.is_active(campaign.starts_at) and not campaign.is_active(campaign.ends_at)


@pytest.mark.parametrize("page", [
    "", "<html>something else</html>", PAGE.replace("event-title", "x"), PAGE.replace("data-date-id", "x"),
    PAGE.replace("drop-type", "x"),
])
def test_unknown_page(page):
    assert parse_page(page) is None


def test_timer_counts_only_watching():
    now = [100.0]
    timer = WatchTimer(5, clock=lambda: now[0])
    now[0] += 8
    timer.tick()
    assert timer.seconds == 5 and not timer.running
    timer.start()
    now[0] += 8
    timer.tick()
    assert timer.seconds == 13
    # the window was busy with something, but the stream went on
    now[0] += 120
    timer.tick()
    assert timer.seconds == 133
    now[0] += 1
    timer.stop()
    now[0] += 8
    timer.tick()
    assert timer.seconds == 134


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
    for data in (streams, {"livestreams": streams}):
        assert parse_streams(json.dumps({"data": data})) == ["first", "second-1"]
    # the ones that announce the Drops come first
    streams.append({**stream("third"), "title": "24/7 DROPS ON"})
    streams.append({**stream("fourth"), "title": None})
    assert parse_streams(json.dumps({"data": streams})) == ["third", "first", "second-1", "fourth"]
    # and then the ones that are likely to go on when they're minimized
    def started(name, hours, title=''):
        started_at = datetime.now(timezone.utc) - timedelta(hours=hours)
        return {**stream(name), "title": title, "start_time": f"{started_at:%Y-%m-%dT%H:%M:%SZ}"}

    streams = [started("a", 30), started("b", 30, "Drops"), started("c", 5), started("d", 5, "drops!")]
    assert parse_streams(json.dumps({"data": streams})) == ["d", "b", "c", "a"]
    assert not kick_drops._is_young(None) and not kick_drops._is_young("yesterday")


def test_chooser_stays_with_a_live_stream():
    chooser = Chooser()
    assert chooser.update([]) is None and chooser.current is None
    assert chooser.update(["a", "b", "c"]) == "a"
    # it isn't the most popular one anymore
    assert chooser.update(["b", "a"]) is None and chooser.current == "a"
    assert chooser.update(["b", "c"]) == "b"
    chooser.skip()
    assert chooser.update(["b", "c"]) == "c"
    # skipped ones don't come back
    assert chooser.update(["b"]) is None and chooser.current is None


def campaign(name: str = "Now") -> Campaign:
    now = datetime.now(timezone.utc)
    return Campaign(name, now - timedelta(days=1), now + timedelta(days=2, hours=1), REWARDS)


def test_state(tmp_path):
    path, current = tmp_path / "state.json", campaign()
    State(current.id, 12.34, {"Early Hat"}).save(path)
    assert State.load(path, current) == State(current.id, 12.3, {"Early Hat"})
    # the time starts over with a new campaign, and a broken file isn't a problem
    assert State.load(path, campaign("Next")).seconds == 0
    path.write_text("{", encoding="utf8")
    assert State.load(path, current) == State(current.id)
    assert list(tmp_path.iterdir()) == [path]


def test_progress():
    def item(id_, category=13, status="active", **more):
        return {"id": id_, "category": {"id": category}, "status": status, **more}

    campaigns = json.dumps({"data": [item("other", 5), item("old", status="expired"), item("now")]})
    rewards = [{"required_units": 60, "claimed": True}, {"required_units": 120, "claimed": False}]
    progress = json.dumps({"data": [
        item("old", status="claimed", progress_units=360, rewards=[{"required_units": 60, "claimed": True}]),
        item("now", status="in progress", progress_units=75, rewards=rewards),
    ]})
    assert kick_drops.parse_progress(campaigns, progress) == Progress(75 * 60, frozenset({3600}))
    for nothing in ({"data": []}, {"data": None}, {"data": [item("old", progress_units=9)]}):
        assert kick_drops.parse_progress(campaigns, json.dumps(nothing)) == Progress()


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
            content = bytes(200_000) if self.path.startswith("/data") else b"{}" if self.path in (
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
    monkeypatch.setattr(kick_drops, "CAMPAIGNS_URL", f"{server.url}/campaigns")
    monkeypatch.setattr(kick_drops, "PROGRESS_URL", f"{server.url}/progress")
    monkeypatch.setattr(kick_drops, "parse_progress", lambda *texts: texts)
    assert kick_drops.fetch_progress("made-up") == ("{}", "{}")
    assert [(path, headers.get("Authorization")) for path, headers in server.asked] == [
        ("/campaigns", None), ("/progress", "Bearer made-up")
    ]
    # it always says what it is
    assert {headers["User-Agent"] for _, headers in server.asked} == {"rust-kick-drops/1.0"}
    server.asked.clear()
    with pytest.raises(HTTPError):
        kick_drops._fetch(f"{server.url}/moved", "made-up")
    assert [path for path, _ in server.asked] == ["/moved"]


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
    assert look(browser) == (False, (area[2] - 400, area[3] - 300, area[2], area[3]))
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
    browser.delete()
    assert not browser.ready


def test_browser_closed_too_early(server, browser, monkeypatch):
    sleep = time.sleep
    monkeypatch.setattr(
        kick_browser.time, "sleep",
        lambda seconds: browser.close() if seconds == kick_browser.START_TIME else sleep(seconds),
    )
    assert browser.play(f"{server.url}/a", kick_browser.MINIMIZED) is None
    assert browser._find_process() is None


def test_browser_reads_the_login(server, browser, monkeypatch):
    monkeypatch.setattr(kick_browser, "DOMAIN", "127.0.0.1")
    assert browser.play(f"{server.url}/a", kick_browser.CORNER) is True
    assert browser.read_login() is None and browser._find_process() is None
    assert browser.play(f"{server.url}/login", kick_browser.CORNER) is True
    server.asked.clear()
    assert browser.read_login() == "12|made-up" and browser._find_process() is None
    # no website was open in the meantime
    assert not server.asked
    # the login of another website isn't the right one
    monkeypatch.setattr(kick_browser, "DOMAIN", "kick.com")
    assert browser.read_login() is None


def test_browser_is_never_left_behind(server, browser):
    assert browser.play(f"{server.url}/a", kick_browser.HIDDEN) is True
    process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, browser._find_process())
    # as if the program has crashed
    browser._job.Close()
    assert win32event.WaitForSingleObject(process, 5000) == win32event.WAIT_OBJECT_0


class App:
    """The tab with a browser that only writes down what it's told"""
    def __init__(self, tmp_path, monkeypatch, *, ready=True):
        self.did: list[str] = []
        self.marks: list[bool] = []
        self.live: list[str] = ["a", "b"]
        self.login: str | Exception | None = "made-up secret"
        self.progress: Progress | Exception = Progress(600)
        self.stops: set[tuple[str, str]] = set()
        self.agree = self.receiving = self.good_moment = True
        self.minimized = False
        self.now = 0.0
        self.path = tmp_path / "kick"
        self.campaign = campaign()
        self.browser = SimpleNamespace(
            ready=ready, play=self.play, is_minimized=lambda: self.minimized,
            is_receiving=lambda: self.receiving, sign_in=self.sign_in,
            read_login=lambda: self.answer("login", self.login),
            delete=lambda: self.did.append("delete"), close=lambda timeout=15: self.did.append("close"),
        )
        monkeypatch.setattr(kick_tab, "Browser", lambda folder: self.browser)
        monkeypatch.setattr(kick_tab, "webopen", lambda url: self.did.append(url))
        monkeypatch.setattr(kick_tab.messagebox, "askokcancel", lambda *args, **kwargs: self.agree)
        monkeypatch.setattr(kick_drops, "fetch_campaign", lambda: self.answer("page", self.campaign))
        monkeypatch.setattr(kick_drops, "fetch_streams", lambda: self.live)
        monkeypatch.setattr(kick_drops, "is_good_moment", lambda: self.good_moment)
        monkeypatch.setattr(kick_drops, "fetch_progress", self.fetch_progress)
        self.open()

    def open(self):
        self.root = tk.Tk()
        frame = ttk.Frame(self.root)
        frame.grid()
        self.tab = kick_tab.KickTab(frame, self.path, self.marks.append)
        self.tab._fetch = self.fetch

    def close(self):
        self.tab.close()
        self.root.destroy()

    def fetch(self, func, callback):
        try:
            result = func()
        except Exception as exc:
            result = exc
        callback(result)
        self.tab._timer._clock = lambda: self.now
        if self.tab._timer.running:
            self.tab._timer._last = self.now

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

    def pass_time(self, seconds, *, counted=False):
        for _ in range(seconds):
            self.now += 1
            if counted and isinstance(self.progress, Progress):
                self.progress = Progress(self.progress.seconds + 1, self.progress.claimed)
            self.tab.tick()

    def did_now(self):
        result, self.did = self.did, []
        return result

    @property
    def message(self):
        return self.tab._message.cget("text")

    @property
    def states(self):
        return [self.tab._table.set(reward.name, "state") for reward in REWARDS]

    @property
    def buttons(self):
        tab = self.tab
        return [str(button.cget("state")) for button in (tab._sign_in, tab._start, tab._stop)]


def test_everything_happens_by_itself(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    app = App(tmp_path, monkeypatch)
    app.pass_time(1)
    # what Kick knows comes first
    assert app.did_now() == ["page", "login", "a hidden"] and app.tab._timer.seconds == 600
    assert app.states == ["あと 0:20", "あと 0:50", "あと 2:50"] and "窓を隠して" in app.message
    assert app.tab._sign_in.cget("text") == "ログイン済み" and app.buttons == ["disabled", "disabled", "normal"]
    app.pass_time(1200, counted=True)
    assert app.states[0] == "受け取れます" and app.marks[-1] and not app.did_now()
    app.pass_time(kick_tab.PAGE_DELAY + 5, counted=True)
    assert app.did_now() == [kick_drops.CLAIM_URL] and "「受け取る」を押して" in app.message
    # the user has pressed it, and doesn't have to tell
    app.progress = Progress(app.progress.seconds, frozenset({1800}))
    app.pass_time(kick_tab.CHECK_INTERVAL, counted=True)
    assert app.states[0].startswith("受け取り済み") and not app.marks[-1] and not app.did_now()
    # the stream has ended, and later nobody is live
    app.live = ["b"]
    app.pass_time(300)
    assert app.did_now() == ["b hidden"]
    app.live = []
    app.pass_time(300)
    assert app.did_now() == ["close"] and not app.tab._timer.running
    app.live = ["c"]
    app.pass_time(300)
    assert app.did_now() == ["c hidden"]
    # Kick says that it's enough
    app.progress = Progress(REWARDS[-1].seconds, frozenset({1800, 3600}))
    while app.tab._chooser is not None:
        app.pass_time(1)
    assert app.did_now() == ["close"] and "全部" in app.message
    app.pass_time(kick_tab.PAGE_DELAY + 5)
    assert app.did_now() == [kick_drops.CLAIM_URL]
    app.close()
    app.did_now()
    # the last one is still there the next time
    app.open()
    app.pass_time(1)
    assert app.did_now() == ["page", "login"] and app.states[2] == "受け取れます"
    app.pass_time(kick_tab.PAGE_DELAY + 5)
    assert app.did_now() == [kick_drops.CLAIM_URL]
    app.progress = Progress(REWARDS[-1].seconds, frozenset({1800, 3600, 10800}))
    app.pass_time(kick_tab.CHECK_INTERVAL)
    app.close()
    app.did_now()
    app.open()
    app.pass_time(700)
    assert app.did_now() == ["page"] and all(state.startswith("受け取り済み") for state in app.states)
    app.close()
    # the login isn't written down anywhere
    assert "secret" not in caplog.text and "opening a (hidden)" in caplog.text
    assert "secret" not in (app.path / "state.json").read_text("utf8")


def test_logging_in(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch, ready=False)
    app.pass_time(400)
    assert app.did_now() == ["page"] and app.buttons == ["normal", "disabled", "disabled"]
    app.agree = False
    app.tab.sign_in()
    assert not app.did_now()
    # the user has closed it without logging in
    app.agree, app.login = True, None
    app.tab.sign_in()
    assert app.did_now() == ["sign_in", "login"] and "ログインしていません" in app.message
    assert app.buttons == ["normal", "normal", "disabled"] and app.tab._chooser is None
    app.login = BrowserError("made up")
    app.tab.start()
    assert app.did_now() == ["login"] and app.message == "made up" and app.tab._chooser is None
    app.login = "made-up secret"
    app.tab.sign_in()
    assert app.did_now() == ["sign_in", "login", "a hidden"] and app.buttons == ["disabled", "disabled", "normal"]
    app.tab.stop()
    app.agree = False
    app.tab.sign_out()
    assert app.did_now() == ["close"]
    app.agree = True
    app.tab.sign_out()
    assert app.did_now() == ["delete"] and app.tab._token is None
    app.close()


def test_kick_does_not_tell(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    State(app.campaign.id, 1900).save(tmp_path / "state.json")
    app.path = tmp_path
    app.root.destroy()
    app.open()
    app.progress = HTTPError("", 403, "", None, None)
    app.pass_time(1)
    # it goes on with an estimate, and doesn't ask again
    assert app.did_now() == ["page", "login", "a hidden"] and app.tab._token is None
    app.progress = Progress(0)
    app.pass_time(1000)
    # nobody knows if the first one was claimed already, so the page doesn't open for it
    assert app.tab._timer.seconds == 2900 and not app.did_now() and app.states[0] == "受け取れるはず"
    assert "目安" in app.tab._watched.cget("text")
    app.pass_time(700 + kick_tab.PAGE_DELAY)
    assert app.did_now() == [kick_drops.CLAIM_URL]
    # Kick could be behind, so it goes on for a bit longer
    app.tab._timer.seconds = REWARDS[-1].seconds - 5
    app.pass_time(kick_tab.EXTRA_TIME)
    assert app.did_now() == [kick_drops.CLAIM_URL] and app.tab._timer.running
    app.pass_time(10)
    assert app.did_now() == ["close"] and not app.tab._timer.running
    app.root.destroy()


def test_problems_with_the_network(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    good, app.campaign = app.campaign, OSError()
    app.pass_time(299)
    assert app.did_now() == ["page"] and "OSError" in app.tab._period.cget("text")
    app.campaign = good
    app.pass_time(2)
    assert app.did_now() == ["page", "login", "a hidden"]
    # the time goes on without an answer, and gets corrected later
    app.progress = OSError()
    app.pass_time(320)
    assert app.tab._timer.seconds == 920 and app.tab._token is not None
    app.progress = Progress(840)
    app.pass_time(300)
    assert 840 <= app.tab._timer.seconds < 1140 and app.tab._known_at is not None
    monkeypatch.setattr(kick_drops, "fetch_streams", lambda: app.answer("streams", OSError()))
    app.pass_time(300)
    assert app.did_now() == ["streams"] and app.tab._timer.running
    monkeypatch.setattr(kick_drops, "fetch_streams", lambda: app.answer("streams", HTTPError("", 429, "", None, None)))
    app.pass_time(1000)
    assert app.did_now() == ["streams", "close"] and "429" in app.message and app.tab._chooser is None
    app.close()


def test_one_page_for_several_rewards(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.good_moment = False
    app.pass_time(3600, counted=True)
    assert kick_drops.CLAIM_URL not in app.did_now()
    # the game is over
    app.good_moment = True
    app.pass_time(1000, counted=True)
    assert [what for what in app.did_now() if what != "page"] == [kick_drops.CLAIM_URL]
    app.close()


def test_new_campaign(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.pass_time(60)
    app.did_now()
    app.campaign, app.progress = campaign("Next"), Progress(0)
    app.pass_time(kick_tab.LOAD_INTERVAL)
    did = app.did_now()
    assert did[-4:] == ["page", "close", "login", "a hidden"] and app.tab._name.cget("text") == "Next"
    # it isn't started for one that's over
    app.campaign = Campaign("Old", app.campaign.starts_at, datetime.now(timezone.utc), REWARDS)
    app.tab.show(app.campaign)
    assert app.did_now() == ["close"] and app.tab._chooser is None
    app.close()


def test_streams_that_stop(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.live = list("abcdefgh")
    app.stops = {("a", "hidden"), ("b", "hidden")}
    app.pass_time(1)
    assert app.did_now()[2:] == ["a hidden", "b hidden", "c hidden"] and app.tab._timer.running
    # one stops later on
    app.pass_time(58)
    seconds = app.tab._received_until
    app.receiving = False
    app.stops.add(("d", "hidden"))
    fetch, app.tab._fetch = app.tab._fetch, lambda func, callback: (fetch(func, callback), setattr(app, "receiving", True))
    app.pass_time(2)
    assert app.did_now() == ["d hidden", "e hidden"] and seconds <= app.tab._timer.seconds <= seconds + 2
    # none of them goes on
    app.tab.stop()
    app.stops = {(name, "hidden") for name in app.live}
    app.tab.start()
    assert app.did_now() == ["close", "login"] + [f"{name} hidden" for name in "abcde"] + ["a corner"]
    assert "右下に出しておく" in app.message and "「a」を小さな窓で" in app.message
    # what the user has chosen is still there the next time
    app.stops = set()
    for way, name in kick_tab.WAY_NAMES.items():
        app.tab.stop()
        app.tab._way_box.set(name)
        app.tab._save()
        app.close()
        app.did_now()
        app.open()
        app.pass_time(1)
        assert app.did_now()[2:] == [f"a {way}"] and app.tab._way_box.get() == name
    app.close()


def test_problems_with_the_window(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    app.path.mkdir()
    State(app.campaign.id, way="corner").save(app.path / "state.json")
    monkeypatch.setattr(kick_tab, "CHECK_INTERVAL", 10**6)
    app.pass_time(30)
    assert app.did_now()[2:] == ["a corner"]
    # the user has minimized it: it goes on once the window is back
    app.receiving, app.minimized = False, True
    app.pass_time(400)
    assert app.tab._timer.seconds == 629 and not app.did_now() and "小さな窓" in app.message
    app.tab._check_streams()
    assert not app.did_now()
    app.receiving, app.minimized = True, False
    app.pass_time(200)
    seconds = app.tab._timer.seconds
    assert seconds > 780
    # nothing comes in: the time stops, and the same stream is opened again
    app.receiving = False
    app.pass_time(60)
    assert app.tab._timer.seconds <= seconds and "届いていない" in app.message
    app.tab._check_streams()
    assert app.did_now() == ["a corner"] and app.tab._timer.running
    # a stream can't be opened
    app.live = ["broken"]
    app.tab._check_streams()
    assert app.tab._chooser is None and not app.tab._timer.running and app.message == "made up"
    app.close()


def test_real_moment():
    assert kick_drops.is_good_moment() in (True, False)


def test_tab_in_the_window(monkeypatch, tmp_path):
    """Nothing happens in there before the application runs."""
    monkeypatch.setattr(gui, "WORKING_DIR", tmp_path)
    monkeypatch.setattr(kick_drops, "fetch_campaign", lambda: pytest.fail("network"))
    closed: list[float] = []
    monkeypatch.setattr(kick_browser.Browser, "close", lambda self, timeout: closed.append(timeout))

    async def main() -> None:
        settings = MagicMock(
            tray=False, dark_mode=False, compact=False, language="日本語", proxy=URL(), logging_level=40
        )
        manager = gui.GUIManager(MagicMock(settings=settings))
        try:
            tabs = manager.tabs._nb
            assert [tabs.tab(tab, "text") for tab in tabs.tabs()][-1] == "Kick" and len(tabs.tabs()) == 5
            assert manager.kick is not None and not manager.kick._running
            manager.kick._show_ready(True)
            assert tabs.tab(tabs.tabs()[-1], "text") == "Kick ★"
        finally:
            manager.close_window()

    asyncio.run(main())
    # the stream ends together with the window
    assert closed == [3] and not list(tmp_path.iterdir())
