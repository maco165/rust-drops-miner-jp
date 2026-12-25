"""
The page for the Drops for Rust on Kick. It has nothing to do with Twitch, and only shares the window with it.
"""
from __future__ import annotations

import queue
import logging
import threading
import tkinter as tk
from functools import partial
from dataclasses import replace
from tkinter import messagebox, ttk
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
from urllib.error import HTTPError

import logs
import kick_drops
from look import get_look
from utils import webopen
from translate import _
from widgets import (
    Account, Action, Cell, Lamp, LongLabel, ProgressCard, Row, Section, Segments, StreamList, make_help, set_shown
)
from texts import (
    ALL_CLAIMED, CLAIM_URL, CLAIMED, FINISHED, KICK_HELP, KICK_WARNING, NOTHING, NO_CAMPAIGNS, OPEN_CLAIM_PAGE,
    time_left,
)
from kick_browser import CORNER, HIDDEN, MINIMIZED, WAYS, Browser, BrowserError
from kick_drops import (
    CHANNEL_URL, Campaign, CampaignState, Chooser, Progress, RewardState, State, Stopwatch, Stream
)

if TYPE_CHECKING:
    from pathlib import Path
    from collections import abc
    from PIL.Image import Image


logger = logging.getLogger("TwitchDrops.kick")

TITLE = "Kick"
WAY_NAMES = {HIDDEN: "窓を隠す", MINIMIZED: "最小化する", CORNER: "右下に出しておく"}
WAY_STATES = {HIDDEN: "窓を隠しています", MINIMIZED: "最小化しています", CORNER: "小さな窓で見ています"}
# whether it's there, and what the settings say about it
QUALITY_TEXTS = {
    False: "160p にすると、通信量が減ります。手順に沿って、小さな拡張機能を自分で入れます。",
    True: "通信量を減らしています。",
}
SAVE_INTERVAL = 30  # seconds
RECEIVER_INTERVAL = 30  # seconds
CHECK_INTERVAL = 5 * 60  # seconds
LOAD_INTERVAL = 60 * 60  # seconds
# Kick is a bit behind what's counted in here
PAGE_DELAY = 2 * 60  # seconds
EXTRA_TIME = 10 * 60  # seconds
# after this many streams in a row that stop when they can't be seen, the window stays visible
MAX_STOPPED = 5
LOGIN_WARNING = """\
Kick を見るための、専用の Chrome が開きます。いつもの Kick のアカウントでログインし、終わったらその Chrome を閉じてください。閉じると、自動で始まります。ログインするのは 1 回だけです。

・ログイン情報は、その Chrome がこのパソコンに保存します。このアプリは、進み具合を Kick に聞くときだけ使い、ほかには送りません
・Kick の規約は自動のアクセスを禁じています。アカウントが停止されるおそれがあります

続けますか?"""
ALL_WATCHED = "いまある報酬の時間は、全部見終わりました。受け取りのページで、残りを受け取ってください。"
PAGE_OPENED = "受け取りのページを開きました。「受け取る」を押してください。"


def clock(seconds: float) -> str:
    minutes, rest = divmod(max(0, int(seconds)), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{rest:02}"


class QualityGuide(tk.Toplevel):
    """Shows how to add the extension. Chrome wants the user to do that."""
    def __init__(self, master: tk.Misc, folder: Path) -> None:
        super().__init__(master)
        self.title("Kick を 160p で見る手順")
        self.resizable(False, False)
        look = get_look(self)
        frame = look.frame(self, "Plate", padding=(20, 12, 20, 20))
        frame.grid()
        for row, (text, copy) in enumerate((
            ("1. いま開いた Chrome のアドレス欄に、これを貼り付けて Enter を押す", "chrome://extensions"),
            ("2. 右上の「デベロッパー モード」をオンにする", None),
            ("3. 「パッケージ化されていない拡張機能を読み込む」を押し、\n"
             "    「フォルダー」の欄にこれを貼り付けて「フォルダーの選択」を押す", str(folder)),
            ("4. 「Kick 160p」が出たら、その Chrome を閉じる (自動で再開します)", None),
        )):
            look.label(frame, "Plate", text).grid(column=0, row=row * 2, columnspan=2, sticky="w", pady=(8, 0))
            if copy is not None:
                entry = ttk.Entry(frame, width=60, style="Plate.TEntry")
                entry.insert(0, copy)
                entry.config(state="readonly")
                entry.grid(column=0, row=row * 2 + 1, sticky="ew", padx=(16, 8), pady=4)
                look.button(
                    frame, "Plate", "コピー", height=40, command=lambda copy=copy: self._copy(copy)
                ).grid(column=1, row=row * 2 + 1)
        look.paint_title_bar(self)
        # Chrome opens at the same time, and would cover it
        self.attributes("-topmost", True)

    def _copy(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)


class KickTab:
    def __init__(
        self,
        card: ttk.Frame,
        side: ttk.Frame,
        footer: ttk.Frame,
        # these are on the page of the settings
        account: Account,
        section: Section,
        folder: Path,
        # how far it is, and if there's a reward to be claimed
        show_state: abc.Callable[[str, bool], None],
        # all of it, for the page of the inventory
        show_inventory: abc.Callable[[tuple[CampaignState, ...]], None],
        show_pictures: abc.Callable[[dict[str, Image]], None],
    ) -> None:
        self._root = card.winfo_toplevel()
        self._state_path = folder / "state.json"
        self._show_state = show_state
        self._show_inventory = show_inventory
        self._show_pictures = show_pictures
        # the ones that are there already
        self._pictures: set[str] = set()
        self._browser = Browser(folder / "chrome")
        self._results: queue.SimpleQueue[tuple[abc.Callable[[Any], None], Any]] = queue.SimpleQueue()
        self._running = False
        self._ticks = 0
        self._campaigns: list[Campaign] = []
        self._next_load = 0
        self._state = State.load(self._state_path)
        self._watch = Stopwatch()
        # what was counted since the stream was surely still coming in
        self._unsure = 0.0
        # what Kick knows the user by - it's never saved or logged
        self._token: str | None = None
        # set while the user has the browser, and while the login gets deleted
        self._signing_in = False
        # set when Kick doesn't know the user anymore
        self._logged_out = False
        self._has_quality = self._browser.has_quality()
        self._guide: QualityGuide | None = None
        # set for as long as the time comes from Kick
        self._known_at: datetime | None = None
        # campaigns that Kick says are watched to the end
        self._done: set[str] = set()
        self._next_progress = 0
        # set while the streams are opened automatically
        self._chooser: Chooser | None = None
        self._preparing = False
        self._next_check = 0
        self._way = HIDDEN
        self._stopped = 0
        # what's live, and what the user has picked out of that
        self._streams: list[Stream] = []
        self._picked: str | None = None
        # channels that can't be replaced with another one, but stop when they can't be seen
        self._visible: set[str] = set()
        self._stalled = False
        # set while a stream is known to be playing
        self._playing = False
        # goes in front of the next message about a stream
        self._notice = ''
        # rewards that the page was opened for, and when to do that for the next ones
        self._announced: set[tuple[str, int]] = set()
        self._page_at: int | None = None

        self._card = ProgressCard(card, "Kick")
        self._account = account
        self._sign_in = self._card.add_button(_("gui", "login", "button"), command=self.sign_in)
        self._start = self._card.add_button("始める", icon="start", command=self.start)
        self._stop = self._card.add_button("止める", icon="stop", command=self.stop)
        self._list = StreamList(side)
        self._help = make_help(side, KICK_HELP + KICK_WARNING)
        self._login_lamp, self._stream_lamp = Lamp(footer, 0), Lamp(footer, 1)
        self._make_options(section)
        self._loading = True
        # why the campaigns couldn't be read
        self._load_problem = ''
        self._say('')
        self._refresh()

    def _make_options(self, section: Section) -> None:
        option = section.add(
            "専用の Chrome の見方", "配信を再生する窓の置き方です。見ている間に変えると、配信を開き直します。"
        )
        look = get_look(option)
        self._way_box = option.put(Segments(option, "Plate", (WAY_NAMES[way] for way in WAYS), self._change_way))
        self._way_box.select(WAYS.index(self._state.way) if self._state.way in WAYS else 0)
        self._quality_option = option = section.add("画質")
        self._quality = option.put(look.button(option, "Plate", "160p にする", command=self.add_quality))
        self._has_quality_label = option.put(look.label(
            option, "Plate", "160p 設定済み", role="Muted", image=look.icon("check", "muted"), compound="left"
        ))

    def _change_way(self) -> None:
        self._save()
        if self._chooser is None:
            return
        self._way, self._stopped = WAYS[self._way_box.index], 0
        self._visible.clear()
        if not self._preparing and (channel := self._chooser.current) is not None:
            # it goes on with the same one
            self._count()
            self._open_stream(channel)
            self._refresh()

    # these are for the window around it

    def run(self) -> None:
        if not self._running:
            self._running = True
            self._run_ticks()
            self._run_results()

    def close(self) -> None:
        self._count()
        self._watch.stop()
        if self._running:
            self._save()
        self._chooser = None
        try:
            # it writes down the login and its other files when it's closed properly
            self._browser.close(3)
        except BrowserError:
            # it ends together with this program anyway
            pass

    def _run_ticks(self) -> None:
        delay = 60
        try:
            self.tick()
            delay = 1
        finally:
            # a problem doesn't stop it for good, but it doesn't have to be in the log every second either
            self._root.after(delay * 1000, self._run_ticks)

    def _run_results(self) -> None:
        # only this thread can touch the window
        try:
            while not self._results.empty():
                callback, result = self._results.get()
                callback(result)
        finally:
            # one that fails doesn't stop the other ones
            self._root.after(100, self._run_results)

    def _fetch(self, func: abc.Callable[[], Any], callback: abc.Callable[[Any], None]) -> None:
        """The callback gets the exception if it fails."""

        def work() -> None:
            try:
                self._results.put((callback, func()))
            except Exception as exc:
                self._results.put((callback, exc))

        threading.Thread(target=work, daemon=True).start()

    # the login

    def sign_in(self) -> None:
        if messagebox.askokcancel(TITLE, LOGIN_WARNING, parent=self._root):
            self._signing_in = True
            self._say("専用の Chrome で Kick にログインして、終わったらその Chrome を閉じてください。")
            self._fetch(self._browser.sign_in, self._on_sign_in)
            self._refresh()

    def _on_sign_in(self, result: Exception | None) -> None:
        self._signing_in = self._logged_out = False
        if self._on_browser(result):
            self.start()

    def add_quality(self) -> None:
        self.stop(close=False)
        self._signing_in = True
        try:
            self._browser.prepare_quality()
        except OSError as exc:
            self._on_quality(exc)
            return
        self._guide = QualityGuide(self._root, self._browser.quality_folder)
        self._say("開いた窓の手順で、専用の Chrome に「Kick 160p」を入れてください。")
        self._fetch(lambda: self._browser.hand_over("about:blank"), self._on_quality)
        self._refresh()

    def _on_quality(self, result: Exception | None) -> None:
        self._signing_in = False
        if self._guide is not None:
            self._guide.destroy()
            self._guide = None
        self._has_quality = self._browser.has_quality()
        if self._on_browser(result):
            self._notice = '' if self._has_quality else "「Kick 160p」は、まだ入っていません。"
            self.start()

    def sign_out(self) -> None:
        # this has to happen, no matter what else goes wrong
        self._token = self._known_at = None
        # nothing else can use the browser until it's done
        self._signing_in = True
        self._fetch(self._browser.delete, self._on_sign_out)
        self.stop(close=False)

    def _on_sign_out(self, result: Exception | None) -> None:
        self._signing_in = False
        self._on_browser(result)

    def _on_browser(self, result: Exception | None) -> bool:
        if result is not None:
            self._show_problem("専用の Chrome を動かせませんでした", result)
        self._refresh()
        return result is None

    def _show_problem(self, text: str, problem: Exception) -> None:
        reason = str(problem) if isinstance(problem, BrowserError) else (
            f"{text} (HTTP {problem.code})。" if isinstance(problem, HTTPError)
            else f"{text} ({type(problem).__name__})。"
        )
        logger.warning(f"Kick: {reason}")
        self._say(reason)

    def _say(self, text: str) -> None:
        self.message = text
        self._card.say(text or self._get_remark())

    # the campaigns

    def load(self) -> None:
        self._next_load = self._ticks + LOAD_INTERVAL
        self._fetch(kick_drops.fetch_campaigns, self._on_campaigns)

    def _on_campaigns(self, result: list[Campaign] | Exception) -> None:
        if isinstance(result, Exception):
            # what's known already stays
            self._loading = False
            self._next_load = self._ticks + CHECK_INTERVAL
            code = result.code if isinstance(result, HTTPError) else type(result).__name__
            logger.warning(f"Kick: the campaigns couldn't be read ({code})")
            self._load_problem = f"キャンペーンを読み取れませんでした ({code})。5 分後に調べ直します。"
            self._refresh()
        else:
            self.show(result)

    def show(self, campaigns: list[Campaign]) -> None:
        changed = {campaign.id for campaign in campaigns} != {campaign.id for campaign in self._campaigns}
        self._campaigns = campaigns
        self._loading = False
        self._load_problem = ''
        self._load_pictures()
        if changed:
            # only Kick knows if these have been claimed already
            self._announced = self._find_ready()
            if self._browser.ready and not self._signing_in and self._chooser is None and self._has_unclaimed():
                self.start()
        self._refresh()

    def _load_pictures(self) -> None:
        paths = {reward.picture for campaign in self._campaigns for reward in campaign.rewards if reward.picture}
        if not paths <= self._pictures:
            folder = self._state_path.with_name("pictures")
            self._fetch(lambda: kick_drops.load_pictures(folder, paths), self._on_pictures)

    def _on_pictures(self, result: dict[str, Image] | Exception) -> None:
        if isinstance(result, Exception):
            # the inventory can do without them, and the next time isn't far away
            logger.warning(f"Kick: the pictures couldn't be loaded ({type(result).__name__})")
        else:
            self._pictures.update(result)
            self._show_pictures(result)

    def _seconds(self, campaign: Campaign) -> float:
        return self._state.seconds.get(campaign.id, 0.0)

    def _find_active(self) -> list[Campaign]:
        now = datetime.now(timezone.utc)
        return [campaign for campaign in self._campaigns if campaign.is_active(now)]

    def _find_unfinished(self) -> list[Campaign]:
        return [
            campaign for campaign in self._find_active()
            if not self._is_claimed(campaign) and (
                campaign.id not in self._done if self._known_at is not None
                else self._seconds(campaign) < campaign.seconds + EXTRA_TIME
            )
        ]

    def _find_ready(self) -> set[tuple[str, int]]:
        return {
            (campaign.id, reward.seconds)
            for campaign in self._find_active() for reward in campaign.rewards
            if reward.seconds <= self._seconds(campaign)
            and reward.seconds not in self._state.claimed.get(campaign.id, ())
        }

    def _is_claimed(self, campaign: Campaign) -> bool:
        claimed = self._state.claimed.get(campaign.id, ())
        return all(reward.seconds in claimed for reward in campaign.rewards)

    def _has_unclaimed(self) -> bool:
        return not all(map(self._is_claimed, self._find_active()))

    def _open_claim_page(self) -> None:
        """Once for every reward, and not in the middle of a game."""
        new = self._find_ready() - self._announced
        if not new:
            self._page_at = None
        elif self._page_at is None:
            self._page_at = self._ticks + PAGE_DELAY
        elif self._ticks >= self._page_at and kick_drops.is_good_moment():
            self._page_at = None
            self._announced |= new
            webopen(CLAIM_URL)
            self._say(PAGE_OPENED)
            self._root.bell()

    # the time

    def _count(self) -> None:
        passed = self._watch.take()
        self._add_time(passed)
        self._unsure += passed

    def _add_time(self, seconds: float) -> None:
        channel = self._chooser.current if self._chooser is not None else None
        if channel is None or not seconds:
            return
        for campaign in self._find_active():
            if campaign.counts(channel):
                self._state.seconds[campaign.id] = max(0.0, self._seconds(campaign) + seconds)

    def _start_time(self) -> None:
        self._watch.start()
        self._stalled = False
        self._unsure = 0

    def _stop_time(self, *, take_back: bool = False) -> None:
        self._count()
        self._watch.stop()
        if take_back:
            self._add_time(-self._unsure)
        self._unsure = 0

    # the progress

    def start(self) -> None:
        """Nothing would count without a login, so that comes first."""
        self._chooser = chooser = Chooser()
        self._preparing = True
        self._way, self._stopped = WAYS[self._way_box.index], 0
        self._visible.clear()
        self._say("Kick のログインを確かめています...")
        self._fetch(self._browser.read_login, lambda result: self._on_login(chooser, result))
        self._refresh()

    def _on_login(self, chooser: Chooser, result: str | Exception | None) -> None:
        if chooser is not self._chooser:
            # stopped in the meantime
            return
        self._token = self._known_at = None
        if isinstance(result, Exception):
            self.stop()
            self._show_problem("Kick のログインを確かめられませんでした", result)
        elif result is None:
            self._logged_out = True
            self.stop()
            self._say("Kick のログインが見つかりません。「ログイン」を押して、ログインしてください。")
        else:
            self._token = result
            logs.hide(result)
            self.check_progress()
        self._refresh()

    def check_progress(self) -> None:
        self._next_progress = self._ticks + CHECK_INTERVAL
        if (token := self._token) is not None:
            self._fetch(
                lambda: kick_drops.fetch_progress(token),
                lambda result: self._on_progress(token, result),
            )

    def _on_progress(self, token: str, result: dict[str, Progress] | Exception) -> None:
        if token is not self._token:
            return
        if isinstance(result, Exception):
            self._known_at = None
            code = result.code if isinstance(result, HTTPError) else type(result).__name__
            logger.warning(f"Kick: the progress couldn't be read ({code})")
            if code in (401, 403, 429):
                # it doesn't insist
                self._token = None
        else:
            if self._known_at is None:
                self._announced.clear()
            self._known_at = datetime.now()
            self._unsure = 0
            for campaign in self._campaigns:
                progress = result.get(campaign.id, Progress())
                self._state.seconds[campaign.id] = progress.seconds
                self._state.claimed[campaign.id] = set(progress.claimed)
                self._done.discard(campaign.id)
                if progress.seconds >= campaign.seconds:
                    self._done.add(campaign.id)
            self._save()
        if self.message == PAGE_OPENED and not self._find_ready():
            # the user has done that in the meantime
            self._say('')
        if self._chooser is not None:
            if not self._find_unfinished():
                self.stop()
            elif self._preparing:
                self._preparing = False
                self._say("配信を探しています...")
                self._check_streams()
        self._refresh()

    # the streams

    def switch(self, name: str) -> None:
        """The user wants this one, for as long as it's live."""
        if (chooser := self._chooser) is not None and not self._preparing:
            # the time so far belongs to the current channel
            self._count()
            self._picked = name
            chooser.pick(name)
            self._on_streams(chooser, self._streams)

    def _check_streams(self) -> None:
        self._next_check = self._ticks + CHECK_INTERVAL
        chooser = self._chooser
        self._fetch(kick_drops.fetch_streams, lambda result: self._on_streams(chooser, result))

    def _on_streams(self, chooser: Chooser | None, result: list[Stream] | Exception) -> None:
        if chooser is None or chooser is not self._chooser:
            # stopped in the meantime
            return
        # the time so far belongs to the current channel
        self._count()
        live = []
        if not isinstance(result, Exception):
            self._streams = result
            live = [stream.name for stream in result]
            if self._picked not in live:
                self._picked = None
        if self._stalled and not self._browser.is_minimized():
            # it should be playing, so open it again
            chooser.current = None
        if isinstance(result, HTTPError) and result.code in (401, 403, 429):
            self.stop()
            self._show_problem("Kick に断られたので、やめました", result)
        elif isinstance(result, Exception):
            self._show_problem("配信の一覧を読めませんでした。5 分後に調べ直します", result)
        elif (
            channel := chooser.update(live, self._find_unfinished(), self._picked)
        ) is not None:
            self._open_stream(channel)
        elif chooser.current is None:
            self._stop_time()
            self._stalled = self._playing = False
            self._fetch(self._browser.close, self._on_browser)
            self._say("見られる配信がありません。5 分後に調べ直します。")
        self._refresh()

    def _get_way(self, channel: str | None) -> str:
        return CORNER if channel in self._visible else self._way

    def _open_stream(self, channel: str) -> None:
        self._start_time()
        self._playing = False
        chooser, url, way = self._chooser, CHANNEL_URL.format(channel), self._get_way(channel)
        self._say(f"{self._notice}「{channel}」を開いています...")
        logger.info(f"Kick: opening {channel} ({way})")
        self._fetch(
            lambda: self._browser.play(url, way), lambda result: self._on_play(chooser, channel, result)
        )

    def _on_play(self, chooser: Chooser | None, channel: str, result: bool | Exception | None) -> None:
        if chooser is None or chooser is not self._chooser or chooser.current != channel:
            # stopped in the meantime, or it's about another stream by now
            return
        way = self._get_way(channel)
        if isinstance(result, Exception):
            self.stop()
            self._show_problem("専用の Chrome を動かせませんでした", result)
        elif result is False and way != CORNER:
            self._leave_stream()
        elif result:
            self._stopped = 0
            self._playing = True
            self._say(self._notice + (
                "小さな窓を最小化したり、全部隠したりすると、止まることがあります。" if way == CORNER else ''
            ))
            self._notice = ''
            self._refresh()

    def _leave_stream(self) -> None:
        """It doesn't go on when it can't be seen, so there has to be another one, or a visible window."""
        assert self._chooser is not None
        channel = self._chooser.current
        self._stop_time(take_back=True)
        logger.info(f"Kick: {channel} has stopped ({self._get_way(channel)})")
        if channel == self._picked or any(
            channel in campaign.channels for campaign in self._find_unfinished()
        ):
            # no other one would do
            self._visible.add(channel)
            self._chooser.current = None
        else:
            self._stopped += 1
            self._chooser.skip()
            if self._stopped >= MAX_STOPPED:
                self._chooser, self._way = Chooser(), CORNER
                self._notice = f"隠すと止まるので、見方を「{WAY_NAMES[CORNER]}」に変えました。"
        self._check_streams()

    def _on_received(self, enough: bool | Exception) -> None:
        if isinstance(enough, Exception):
            # there's no telling
            return
        elif self._watch.running and not enough:
            if self._get_way(self._chooser.current if self._chooser is not None else None) != CORNER:
                self._leave_stream()
                return
            self._stop_time(take_back=True)
            self._stalled, self._playing = True, False
            self._say("配信が届いていないので、時間を止めました。小さな窓が、最小化されたり隠れたりしていないか見てください。")
            self._save()
        elif self._stalled and enough:
            self._start_time()
            self._playing = True
            self._say("配信が届き始めたので、また計っています。")
        elif self._watch.running:
            self._count()
            self._unsure = 0

    def stop(self, *, close: bool = True) -> None:
        if close and not self._preparing:
            # it closes by itself after the login was checked
            self._fetch(self._browser.close, self._on_browser)
        self._preparing = False
        self._stop_time()
        self._chooser = self._picked = None
        self._streams = []
        self._stalled = self._playing = False
        self._say('')
        self._save()
        self._refresh()

    def tick(self) -> None:
        """Runs once a second."""
        self._count()
        if self._ticks >= self._next_load:
            self.load()
        self._ticks += 1
        if self._ticks % RECEIVER_INTERVAL == 0 and (self._watch.running or self._stalled):
            self._fetch(self._browser.is_receiving, self._on_received)
        if self._watch.running and self._ticks % SAVE_INTERVAL == 0:
            self._save()
        if (
            self._token is not None and not self._preparing
            and self._ticks >= self._next_progress and self._has_unclaimed()
        ):
            self.check_progress()
        self._open_claim_page()
        if self._chooser is not None and not self._preparing:
            if not self._find_unfinished():
                self.stop()
            elif self._ticks >= self._next_check:
                self._check_streams()
        self._refresh()

    # the window

    def _save(self) -> None:
        self._state.way = WAYS[self._way_box.index]
        try:
            self._state_path.parent.mkdir(exist_ok=True)
            self._state.save(self._state_path)
        except OSError as exc:
            self._show_problem("Kick の時間を保存できませんでした", exc)

    def _refresh(self) -> None:
        # the one that's being watched
        channel = self._chooser.current if self._chooser is not None else None
        shown = next((
            campaign for campaign in self._find_unfinished()
            if channel is None or campaign.counts(channel)
        ), None) or next(iter(self._find_active()), None)
        self._show_channel(channel)
        self._card.say(self.message or self._get_remark())
        self._show_numbers(shown)
        rows = self._make_rows(shown)
        # what's waiting for the user matters the most, and after that, what's next
        self._card.rewards.show(rows, next((row.text for row in rows if row.icon == "gift"), self._card.title.text))
        self._list.show(self._make_stream_rows(channel))
        self._show_inventory(self._make_inventory())
        self._update_buttons()

    def _get_remark(self) -> str:
        """About the campaigns, for when there's nothing else to say"""
        if self._load_problem or self._loading:
            return self._load_problem
        elif not self._campaigns:
            return NO_CAMPAIGNS.format("Kick")
        elif self._chooser is None and self._find_active() and not self._find_unfinished():
            return ALL_WATCHED if self._has_unclaimed() else ALL_CLAIMED
        return ''

    @property
    def _signed_in(self) -> bool:
        """Only Kick knows for sure, and it's asked before anything is watched."""
        return self._browser.ready and not self._logged_out

    def _get_login(self) -> str:
        name = "logged_in" if self._signed_in else "logging_in" if self._signing_in else "logged_out"
        return _("gui", "login", name)

    def _show_channel(self, channel: str | None) -> None:
        if channel is not None and self._playing:
            self._card.show_state(channel, " を視聴中", watching=True)
            self._stream_lamp.set(WAY_STATES[self._get_way(channel)])
        else:
            self._card.show_state(
                self._get_login() if not self._signed_in
                else "準備しています" if self._chooser is not None or self._loading
                # it goes on by itself then, and isn't waiting for the user
                else "アイドル" if self._campaigns and not self._find_unfinished()
                else "止まっています", watching=False,
            )
            self._stream_lamp.set(
                "配信が届いていません" if self._stalled else "配信は開いていません", not self._stalled
            )
        self._login_lamp.set(f"Kick {self._get_login()}", self._signed_in)

    def _show_numbers(self, campaign: Campaign | None) -> None:
        percentage = ''
        if campaign is None:
            self._card.show_numbers(NOTHING, '', 0, '', '')
        else:
            seconds = self._seconds(campaign)
            reward = next((reward for reward in campaign.rewards if reward.seconds > seconds), None)
            # Kick has said that before, if all of them are claimed
            tail = " (目安)" if self._known_at is None and self._has_unclaimed() else ''
            if reward is None:
                share, minutes = 1.0, campaign.seconds // 60
                self._card.show_numbers(FINISHED, "0:00", share, "100%", f"{minutes} / {minutes} 分{tail}")
            else:
                share = seconds / reward.seconds
                self._card.show_numbers(
                    reward.name, clock(reward.seconds - seconds), share, f"{share:.1%}",
                    f"{int(seconds // 60)} / {reward.seconds // 60} 分{tail}",
                )
            percentage = f"{share:.0%}"
        self._show_state(percentage, bool(self._find_ready()))

    def _make_stream_rows(self, channel: str | None) -> list[Row]:
        rows, make = [], self._list.make_row
        for stream in self._streams:
            if stream.name == channel:
                rows.insert(0, make(stream.name, stream.viewers, platform="kick"))
            else:
                # Kick doesn't tell which ones have the Drops on, but these don't look like it
                rows.append(make(
                    stream.name, stream.viewers, switch=partial(self.switch, stream.name),
                    color="ink" if stream.drops else "muted",
                ))
        return rows

    def _make_rows(self, current: Campaign | None) -> list[Row]:
        now, ready, rows = datetime.now(timezone.utc), self._find_ready(), []
        button = Action(lambda: webopen(CLAIM_URL), OPEN_CLAIM_PAGE, "open", kind="Kick")
        # one of them is enough, because the page is the same for all of the rewards
        cell: Action | Cell = button
        for campaign in self._campaigns:
            name = f"{campaign.name} (配信者の指定あり)" if campaign.channels else campaign.name
            seconds, claimed = self._seconds(campaign), self._state.claimed.get(campaign.id, ())
            following = campaign is current
            left = time_left(campaign.starts_at, campaign.ends_at, now)
            if following and self._chooser is not None and seconds < campaign.seconds:
                done = sum(reward.seconds in claimed for reward in campaign.rewards)
                left = f"{done} / {len(campaign.rewards)} ・ 残り {clock(campaign.seconds - seconds)}"
            rows.append(Row(name, strong=True, heading=True, height=30, cells=(Cell(left, "muted"),)))
            for reward in campaign.rewards:
                if reward.seconds in claimed:
                    row = Row(reward.name, icon="done", icon_color="muted", color="muted", cells=(
                        Cell(CLAIMED, "muted"),
                    ))
                elif (campaign.id, reward.seconds) in ready:
                    row = Row(reward.name, icon="gift", icon_color="kick", strong=True, height=44, cells=(cell,))
                    cell = Cell("受け取れます" if self._known_at is not None else "受け取れるはず", strong=True)
                else:
                    share = f"{min(seconds / reward.seconds, 1):.1%}"
                    if following:
                        row = Row(reward.name, icon="now", icon_color="kick", strong=True, cells=(Cell(share, strong=True),))
                        following = False
                    else:
                        row = Row(reward.name, icon="later", icon_color="muted", color="muted", cells=(Cell(share, "muted"),))
                rows.append(row)
        if cell is button:
            # only Kick knows for sure, and there can be something left from an older campaign
            rows.append(Row('', height=44, cells=(replace(button, kind="Soft"),)))
        return rows

    def _make_inventory(self) -> tuple[CampaignState, ...]:
        ready = self._find_ready()
        return tuple(
            CampaignState(campaign, tuple(
                RewardState(
                    reward.name, reward.seconds // 60, round(min(1, self._seconds(campaign) / reward.seconds), 3),
                    reward.seconds in self._state.claimed.get(campaign.id, ()), (campaign.id, reward.seconds) in ready,
                ) for reward in campaign.rewards
            )) for campaign in self._campaigns
        )

    def _update_buttons(self) -> None:
        busy, ready = self._chooser is not None, self._browser.ready
        idle = not busy and not self._signing_in
        # only those that can be used right now are there
        shown = []
        for button, visible, enabled in (
            (self._sign_in, not busy and not self._signed_in, idle),
            # there's nothing to start when everything is finished
            (self._start, not busy and ready and bool(self._find_unfinished()), idle),
            (self._stop, busy, True),
            (self._quality, not self._has_quality, ready and not self._signing_in and not self._preparing),
        ):
            button.config(state="normal" if visible and enabled else "disabled")
            if visible:
                shown.append(button)
        self._card.show_buttons(*(button for button in (self._sign_in, self._start, self._stop) if button in shown))
        for widget, visible in (
            (self._quality, self._quality in shown), (self._has_quality_label, self._has_quality), (self._help, not ready)
        ):
            set_shown(widget, visible)
        self._quality_option.set(QUALITY_TEXTS[self._has_quality])
        self._account.show(self._get_login(), signed_in=self._signed_in)
        for button in (self._account.sign_in, self._account.sign_out):
            # the browser belongs to the user for as long as it's open for something like that
            button.config(state="disabled" if self._signing_in else "normal")
        self._way_box.enable(not self._signing_in)
