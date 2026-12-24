"""
The tab for the Drops for Rust on Kick. It has nothing to do with Twitch, and only shares the window with it.
"""
from __future__ import annotations

import queue
import logging
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING
from urllib.error import HTTPError

import kick_drops
from utils import webopen
from kick_browser import CORNER, HIDDEN, MINIMIZED, WAYS, Browser, BrowserError
from kick_drops import (
    CHANNEL_URL, CLAIM_URL, Campaign, Chooser, Progress, State, Stopwatch, Wanted, parse_channel
)

if TYPE_CHECKING:
    from pathlib import Path
    from collections import abc


logger = logging.getLogger("TwitchDrops.kick")

TITLE = "Kick"
WAY_NAMES = {HIDDEN: "窓を隠す", MINIMIZED: "最小化する", CORNER: "右下に出しておく"}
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


def duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60}:{minutes % 60:02}"


def time_left(campaign: Campaign, now: datetime) -> str:
    if now >= campaign.ends_at:
        return "終わりました"
    elif now < campaign.starts_at:
        return "まだ始まっていません"
    left = campaign.ends_at - now
    return f"あと {left.days} 日" if left.days else f"あと {left.seconds // 3600} 時間"


class QualityGuide(tk.Toplevel):
    """Shows how to add the extension. Chrome wants the user to do that."""
    def __init__(self, master: tk.Misc, folder: Path) -> None:
        super().__init__(master)
        self.title("Kick を 160p で見る手順")
        self.resizable(False, False)
        frame = ttk.Frame(self, padding=12)
        frame.grid()
        for row, (text, copy) in enumerate((
            ("1. いま開いた Chrome のアドレス欄に、これを貼り付けて Enter を押す", "chrome://extensions"),
            ("2. 右上の「デベロッパー モード」をオンにする", None),
            ("3. 「パッケージ化されていない拡張機能を読み込む」を押し、\n"
             "    「フォルダー」の欄にこれを貼り付けて「フォルダーの選択」を押す", str(folder)),
            ("4. 「Kick 160p」が出たら、その Chrome を閉じる (自動で再開します)", None),
        )):
            ttk.Label(frame, text=text).grid(column=0, row=row * 2, columnspan=2, sticky="w", pady=(6, 0))
            if copy is not None:
                entry = ttk.Entry(frame, width=64)
                entry.insert(0, copy)
                entry.config(state="readonly")
                entry.grid(column=0, row=row * 2 + 1, sticky="ew", padx=(16, 4), pady=2)
                ttk.Button(
                    frame, text="コピー", command=lambda copy=copy: self._copy(copy)
                ).grid(column=1, row=row * 2 + 1)
        # Chrome opens at the same time, and would cover it
        self.attributes("-topmost", True)

    def _copy(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)


class KickTab:
    def __init__(
        self, master: ttk.Frame, folder: Path, show_ready: abc.Callable[[bool], None]
    ) -> None:
        self._root = master.winfo_toplevel()
        self._state_path = folder / "state.json"
        self._show_ready = show_ready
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
        # set while the user has the browser
        self._signing_in = False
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
        # channels that can't be replaced with another one, but stop when they can't be seen
        self._visible: set[str] = set()
        self._stalled = False
        # goes in front of the next message about a stream
        self._notice = ''
        # rewards that the page was opened for, and when to do that for the next ones
        self._announced: set[tuple[str, int]] = set()
        self._page_at: int | None = None

        master.columnconfigure(0, weight=1)
        master.columnconfigure(1, weight=1)
        master.rowconfigure(1, weight=1)
        top = ttk.LabelFrame(master, text="Kick を見る専用の Chrome", padding=(4, 0, 4, 4))
        top.grid(column=0, row=0, columnspan=2, sticky="nsew", padx=2)
        top.columnconfigure(0, weight=1)
        self._login_state = ttk.Label(top)
        self._login_state.grid(column=0, row=0, sticky="w")
        ttk.Label(top, text="見方:").grid(column=1, row=0)
        self._way_box = ttk.Combobox(
            top, values=list(WAY_NAMES.values()), state="readonly", width=16
        )
        self._way_box.current(WAYS.index(self._state.way) if self._state.way in WAYS else 0)
        self._way_box.grid(column=2, row=0, padx=4)
        self._way_box.bind("<<ComboboxSelected>>", lambda event: self._save())
        self._sign_in = ttk.Button(top, command=self.sign_in)
        self._sign_in.grid(column=3, row=0)
        self._sign_out = ttk.Button(top, text="ログインを消す", command=self.sign_out)
        self._sign_out.grid(column=4, row=0)
        self._quality = ttk.Button(top, command=self.add_quality)
        self._quality.grid(column=5, row=0, padx=(4, 0))

        left = ttk.LabelFrame(master, text="Kick の報酬", padding=(4, 0, 4, 4))
        left.grid(column=0, row=1, sticky="nsew", padx=2)
        left.columnconfigure(0, weight=1)
        self._table = ttk.Treeview(left, columns=("time", "state"), height=8, selectmode="none")
        for column, text, width, anchor in (
            ("#0", "名前", 210, "w"),
            ("time", "必要な時間", 90, "center"),
            ("state", "状態", 130, "center"),
        ):
            self._table.heading(column, text=text)
            self._table.column(column, width=width, anchor=anchor)
        self._table.grid(column=0, row=0, sticky="nsew", pady=4)
        left.rowconfigure(0, weight=1)
        self._table_message = ttk.Label(left, text="読み込んでいます...")
        self._table_message.grid(column=0, row=1, sticky="w")
        ttk.Button(
            left, text="受け取りのページを開く", command=lambda: webopen(CLAIM_URL)
        ).grid(column=0, row=2, sticky="e")

        side = ttk.Frame(master)
        side.grid(column=1, row=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        right = ttk.LabelFrame(side, text="見た時間", padding=(4, 0, 4, 4))
        right.grid(column=0, row=0, sticky="nsew", padx=2)
        right.columnconfigure(3, weight=1)
        self._watched = ttk.Label(right)
        self._watched.grid(column=0, row=0, columnspan=4, sticky="w")
        self._bar = ttk.Progressbar(right, maximum=1)
        self._bar.grid(column=0, row=1, columnspan=4, sticky="ew", pady=4)
        self._start = ttk.Button(right, text="始める", command=self.start)
        self._start.grid(column=0, row=2)
        self._skip = ttk.Button(right, text="次の配信", command=self.skip)
        self._skip.grid(column=1, row=2, padx=4)
        self._stop = ttk.Button(right, text="止める", command=self.stop)
        self._stop.grid(column=2, row=2)
        self._message = ttk.Label(right, wraplength=380)
        self._message.grid(column=0, row=3, columnspan=4, sticky="w", pady=(4, 0))

        wanted = ttk.LabelFrame(
            side, text="見たい配信者 (上から順に見ます。空なら自動で選びます)", padding=(4, 0, 4, 4)
        )
        wanted.grid(column=0, row=1, sticky="nsew", padx=2)
        wanted.columnconfigure(1, weight=1)
        wanted.rowconfigure(0, weight=1)
        self._wanted = ttk.Treeview(
            wanted, columns=("minutes", "watched"), height=4, selectmode="browse"
        )
        for column, text, width, anchor in (
            ("#0", "配信者", 170, "w"), ("minutes", "見る時間", 100, "center"), ("watched", "見た時間", 100, "center")
        ):
            self._wanted.heading(column, text=text)
            self._wanted.column(column, width=width, anchor=anchor)
        self._wanted.grid(column=0, row=0, columnspan=7, sticky="nsew", pady=4)
        self._wanted.bind("<<TreeviewSelect>>", lambda event: self._update_buttons())
        ttk.Label(wanted, text="名前:").grid(column=0, row=1)
        self._wanted_name = ttk.Entry(wanted, width=14)
        self._wanted_name.grid(column=1, row=1, sticky="ew", padx=2)
        self._wanted_name.bind("<Return>", lambda event: self.add_wanted())
        self._wanted_minutes = ttk.Entry(wanted, width=5, justify="right")
        self._wanted_minutes.insert(0, "0")
        self._wanted_minutes.grid(column=2, row=1)
        self._wanted_minutes.bind("<Return>", lambda event: self.add_wanted())
        ttk.Label(wanted, text="分").grid(column=3, row=1, padx=2)
        ttk.Button(wanted, text="足す", width=5, command=self.add_wanted).grid(column=4, row=1)
        self._raise = ttk.Button(wanted, text="上へ", width=5, command=self.raise_wanted)
        self._raise.grid(column=5, row=1, padx=2)
        self._remove = ttk.Button(wanted, text="消す", width=5, command=self.remove_wanted)
        self._remove.grid(column=6, row=1)

        ttk.Label(side, wraplength=390, text=(
            "ログインすると、次からは開くだけで始まります。はじめの 15 秒ほどは、右下に小さな窓が出ます。"
            "報酬の時間になると、受け取りのページをいつものブラウザで開くので、「受け取る」を押してください。"
            "Kick の規約は自動のアクセスを禁じているので、アカウントが停止されるおそれがあります。"
        )).grid(column=0, row=2, sticky="w", padx=4, pady=(4, 0))
        self._show_wanted()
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
        self.tick()
        self._root.after(1000, self._run_ticks)

    def _run_results(self) -> None:
        # only this thread can touch the window
        while not self._results.empty():
            callback, result = self._results.get()
            callback(result)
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
            self._message.config(
                text="専用の Chrome で Kick にログインして、終わったらその Chrome を閉じてください。"
            )
            self._fetch(self._browser.sign_in, self._on_sign_in)
            self._refresh()

    def _on_sign_in(self, result: Exception | None) -> None:
        self._signing_in = False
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
        self._message.config(text="開いた窓の手順で、専用の Chrome に「Kick 160p」を入れてください。")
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
        if messagebox.askokcancel(
            TITLE, "専用の Chrome と、その中の Kick のログインを消します。", parent=self._root
        ):
            self._token = self._known_at = None
            self._has_quality = False
            self._fetch(self._browser.delete, self._on_browser)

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
        self._message.config(text=reason)

    # the campaigns

    def load(self) -> None:
        self._next_load = self._ticks + LOAD_INTERVAL
        self._fetch(kick_drops.fetch_campaigns, self._on_campaigns)

    def _on_campaigns(self, result: list[Campaign] | Exception) -> None:
        if isinstance(result, Exception):
            # what's known already stays
            self._next_load = self._ticks + CHECK_INTERVAL
            code = result.code if isinstance(result, HTTPError) else type(result).__name__
            logger.warning(f"Kick: the campaigns couldn't be read ({code})")
            self._table_message.config(text=f"キャンペーンを読み取れませんでした ({code})。5 分後に調べ直します。")
        else:
            self.show(result)

    def show(self, campaigns: list[Campaign]) -> None:
        changed = {campaign.id for campaign in campaigns} != {campaign.id for campaign in self._campaigns}
        self._campaigns = campaigns
        self._table_message.config(text='' if campaigns else "いまは、Kick の Rust の Drops はありません。")
        self._table.delete(*self._table.get_children())
        for campaign in campaigns:
            name = f"{campaign.name} (配信者の指定あり)" if campaign.channels else campaign.name
            self._table.insert('', "end", iid=campaign.id, text=name, open=True)
            for index, reward in enumerate(campaign.rewards):
                self._table.insert(campaign.id, "end", iid=f"{campaign.id}/{index}", text=reward.name)
        if changed:
            # only Kick knows if these have been claimed already
            self._announced = self._find_ready()
            if self._browser.ready and self._chooser is None and self._has_unclaimed():
                self.start()
        self._refresh()

    def _seconds(self, campaign: Campaign) -> float:
        return self._state.seconds.get(campaign.id, 0.0)

    def _find_active(self) -> list[Campaign]:
        now = datetime.now(timezone.utc)
        return [campaign for campaign in self._campaigns if campaign.is_active(now)]

    def _find_unfinished(self) -> list[Campaign]:
        return [
            campaign for campaign in self._find_active()
            if (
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

    def _has_unclaimed(self) -> bool:
        return any(
            reward.seconds not in self._state.claimed.get(campaign.id, ())
            for campaign in self._find_active() for reward in campaign.rewards
        )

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
            self._message.config(text="受け取りのページを開きました。「受け取る」を押してください。")
            self._root.bell()

    # the channels that the user has asked for

    def add_wanted(self) -> None:
        name = parse_channel(self._wanted_name.get())
        if name is None:
            self._message.config(text="配信者の名前か、Kick の配信のページのアドレスを入れてください。")
            return
        try:
            minutes = max(0, int(self._wanted_minutes.get()))
        except ValueError:
            minutes = 0
        self._state.wanted = [item for item in self._state.wanted if item.name != name]
        self._state.wanted.append(Wanted(name, minutes))
        self._wanted_name.delete(0, "end")
        self._wanted_changed()

    def raise_wanted(self) -> None:
        for name in self._wanted.selection():
            wanted = self._state.wanted
            index = next(index for index, item in enumerate(wanted) if item.name == name)
            if index > 0:
                wanted.insert(index - 1, wanted.pop(index))
        self._wanted_changed()

    def remove_wanted(self) -> None:
        selected = self._wanted.selection()
        self._state.wanted = [item for item in self._state.wanted if item.name not in selected]
        self._wanted_changed()

    def _wanted_changed(self) -> None:
        self._save()
        self._show_wanted()
        self._refresh()
        if self._chooser is not None and not self._preparing:
            self._check_streams()

    def _show_wanted(self) -> None:
        selected = self._wanted.selection()
        self._wanted.delete(*self._wanted.get_children())
        for item in self._state.wanted:
            self._wanted.insert('', "end", iid=item.name, text=item.name)
        self._wanted.selection_set([name for name in selected if self._wanted.exists(name)])

    def _find_wanted(self) -> list[str]:
        return [item.name for item in self._state.wanted if not item.finished]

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
        for item in self._state.wanted:
            if item.name == channel:
                item.seconds = max(0.0, item.seconds + seconds)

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
        self._way, self._stopped = WAYS[self._way_box.current()], 0
        self._visible.clear()
        self._message.config(text="Kick のログインを確かめています...")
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
            self.stop()
            self._message.config(
                text="Kick にログインしていません。「Kick にログイン」から、ログインしてください。"
            )
        else:
            self._token = result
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
        if self._chooser is not None:
            if not self._find_unfinished():
                self._finish()
            elif self._preparing:
                self._preparing = False
                self._message.config(text="配信を探しています...")
                self._check_streams()
        self._refresh()

    def _finish(self) -> None:
        self.stop()
        self._message.config(
            text="いまある報酬の時間は、全部見終わりました。受け取りのページで、残りを受け取ってください。"
        )

    # the streams

    def skip(self) -> None:
        if self._chooser is not None and not self._preparing:
            self._chooser.skip()
            self._check_streams()

    def _check_streams(self) -> None:
        self._next_check = self._ticks + CHECK_INTERVAL
        chooser = self._chooser
        self._fetch(kick_drops.fetch_streams, lambda result: self._on_streams(chooser, result))

    def _on_streams(self, chooser: Chooser | None, result: list[str] | Exception) -> None:
        if chooser is None or chooser is not self._chooser:
            # stopped in the meantime
            return
        # the time so far belongs to the current channel
        self._count()
        if self._stalled and not self._browser.is_minimized():
            # it should be playing, so open it again
            chooser.current = None
        if isinstance(result, HTTPError) and result.code in (401, 403, 429):
            self.stop()
            self._show_problem("Kick に断られたので、やめました", result)
        elif isinstance(result, Exception):
            self._show_problem("配信の一覧を読めませんでした。5 分後に調べ直します", result)
        elif (
            channel := chooser.update(result, self._find_unfinished(), self._find_wanted())
        ) is not None:
            self._open_stream(channel)
        elif chooser.current is None:
            self._stop_time()
            self._stalled = False
            self._fetch(self._browser.close, self._on_browser)
            self._message.config(text="見られる配信がありません。5 分後に調べ直します。")
        self._refresh()

    def _get_way(self, channel: str | None) -> str:
        return CORNER if channel in self._visible else self._way

    def _open_stream(self, channel: str) -> None:
        self._start_time()
        chooser, url, way = self._chooser, CHANNEL_URL.format(channel), self._get_way(channel)
        self._message.config(text=f"{self._notice}「{channel}」を開いています...")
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
            self._message.config(text=f"{self._notice}「{channel}」を" + {
                HIDDEN: "窓を隠して見ています。",
                MINIMIZED: "最小化して見ています。",
                CORNER: "小さな窓で見ています。最小化したり、全部隠したりすると止まることがあります。",
            }[way])
            self._notice = ''

    def _leave_stream(self) -> None:
        """It doesn't go on when it can't be seen, so there has to be another one, or a visible window."""
        assert self._chooser is not None
        channel = self._chooser.current
        self._stop_time(take_back=True)
        logger.info(f"Kick: {channel} has stopped ({self._get_way(channel)})")
        if channel in self._find_wanted() or any(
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
            self._stalled = True
            self._message.config(text=(
                "配信が届いていないので、時間を止めました。小さな窓が、最小化されたり隠れたりしていないか見てください。"
            ))
            self._save()
        elif self._stalled and enough:
            self._start_time()
            self._message.config(text="配信が届き始めたので、また計っています。")
        elif self._watch.running:
            self._count()
            self._unsure = 0

    def stop(self, *, close: bool = True) -> None:
        if close and not self._preparing:
            # it closes by itself after the login was checked
            self._fetch(self._browser.close, self._on_browser)
        self._preparing = False
        self._stop_time()
        self._chooser = None
        self._stalled = False
        self._message.config(text='')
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
                self._finish()
            elif self._ticks >= self._next_check:
                self._check_streams()
        self._refresh()

    # the window

    def _save(self) -> None:
        self._state.way = WAYS[self._way_box.current()]
        try:
            self._state_path.parent.mkdir(exist_ok=True)
            self._state.save(self._state_path)
        except OSError as exc:
            self._show_problem("Kick の時間を保存できませんでした", exc)

    def _refresh(self) -> None:
        now, ready = datetime.now(timezone.utc), self._find_ready()
        for campaign in self._campaigns:
            self._table.set(campaign.id, "time", f"{campaign.ends_at.astimezone():%m/%d %H:%M} まで")
            self._table.set(campaign.id, "state", time_left(campaign, now))
            seconds, claimed = self._seconds(campaign), self._state.claimed.get(campaign.id, ())
            for index, reward in enumerate(campaign.rewards):
                if reward.seconds in claimed:
                    state = "受け取り済み ✔"
                elif (campaign.id, reward.seconds) in ready:
                    state = "受け取れます" if self._known_at is not None else "受け取れるはず"
                else:
                    # rounded up, so that it doesn't get to zero too early
                    state = f"あと {duration(max(0, reward.seconds - seconds) + 59)}"
                row = f"{campaign.id}/{index}"
                self._table.set(row, "time", duration(reward.seconds))
                self._table.set(row, "state", state)
        for item in self._state.wanted:
            self._wanted.set(item.name, "minutes", duration(item.minutes * 60) if item.minutes else "終わるまで")
            self._wanted.set(item.name, "watched", duration(item.seconds) + (" ✔" if item.finished else ''))
        # the one that's being watched
        channel = self._chooser.current if self._chooser is not None else None
        shown = [
            campaign for campaign in self._find_unfinished()
            if channel is None or campaign.counts(channel)
        ] or self._find_active()
        if shown:
            seconds, total = self._seconds(shown[0]), shown[0].seconds
            self._bar.config(value=min(seconds / total, 1))
            self._watched.config(text=f"{duration(seconds)} / {duration(total)}" + (
                f"  ({self._known_at:%H:%M} に Kick の値に合わせました)" if self._known_at is not None
                else "  (目安です)"
            ))
        else:
            self._bar.config(value=0)
            self._watched.config(text="-")
        self._show_ready(bool(ready))
        self._update_buttons()

    def _update_buttons(self) -> None:
        busy, signed_in = self._chooser is not None, self._token is not None
        idle = not busy and not self._signing_in
        self._login_state.config(text=(
            "ログイン済み。視聴は裏で自動で進みます。" if signed_in
            else "Kick のログインを確かめます。" if self._browser.ready
            else "先に Kick にログインすると、視聴が裏で自動で進みます。"
        ))
        self._sign_in.config(
            text="ログイン済み" if signed_in else "Kick にログイン",
            state="normal" if idle and not signed_in else "disabled",
        )
        self._sign_out.config(state="normal" if idle and self._browser.ready else "disabled")
        self._way_box.config(state="readonly" if idle else "disabled")
        self._quality.config(
            text="160p 設定済み" if self._has_quality else "160p にする",
            state=(
                "disabled" if self._has_quality or self._signing_in or self._preparing
                or not self._browser.ready else "normal"
            ),
        )
        self._start.config(state=(
            "normal" if idle and self._browser.ready and self._find_active() else "disabled"
        ))
        self._skip.config(state="normal" if busy and not self._preparing else "disabled")
        self._stop.config(state="normal" if busy else "disabled")
        for button in (self._raise, self._remove):
            button.config(state="normal" if self._wanted.selection() else "disabled")
