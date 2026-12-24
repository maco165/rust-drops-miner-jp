"""
The Drops for Rust on Kick, as far as it goes without a window.

The rewards come from the public page of Facepunch, and the list of live streams from Kick, both without a
login. Only the progress needs one, and that login goes nowhere else. The requests say what they are. If Kick
refuses one, that's it: nothing in here gets around that.
"""
from __future__ import annotations

import re
import sys
import json
import html
import time
import ctypes
import urllib.request
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import win32api

if TYPE_CHECKING:
    from collections import abc


PAGE_URL = "https://kick.facepunch.com/"
STREAMS_URL = "https://kick.com/category/rust"
CLAIM_URL = "https://kick.com/drops/inventory"
CHANNEL_URL = "https://kick.com/{}"
RUST_ID = 13
LIVE_URL = (
    "https://web.kick.com/api/v1/livestreams"
    f"?limit=100&sort=viewer_count_desc&category_id={RUST_ID}"
)
TIMEOUT = 15  # seconds
MAX_SIZE = 5 * 1024 * 1024
CAMPAIGNS_URL = "https://web.kick.com/api/v1/drops/campaigns"
PROGRESS_URL = "https://web.kick.com/api/v1/drops/progress"
UNITS = {"Minute": 60, "Hour": 60 * 60}
ACCEPTS_NOTIFICATIONS = 5  # QUNS_ACCEPTS_NOTIFICATIONS
# The page of a stream stops it when it can't be seen, if it has been live for longer than about a day.
# That's only what it looked like with a few of them.
YOUNG = timedelta(days=1)


@dataclass(frozen=True)
class Reward:
    name: str
    seconds: int  # of watching, counted from the start of the campaign


@dataclass(frozen=True)
class Campaign:
    name: str
    starts_at: datetime
    ends_at: datetime
    rewards: tuple[Reward, ...]

    @property
    def id(self) -> str:
        return f"{self.name}|{int(self.ends_at.timestamp())}"

    def is_active(self, now: datetime) -> bool:
        return self.starts_at <= now < self.ends_at


def parse_page(page: str) -> Campaign | None:
    """
    Returns None if there's no campaign, or if the page has changed too much to understand it.
    """
    title = re.search(r'class="event-title">([^<]+)<', page)
    dates = re.findall(r'class="date" data-date-id="[^"]*-(\d{9,11})"', page)
    rewards = re.findall(
        r'class="drop-type">([^<]+)</span>\s*<div class="drop-time">.*?'
        r'<span>(\d{1,4}) (Minute|Hour)s?</span>',
        page,
        re.S,
    )
    if title is None or len(dates) < 2 or not rewards:
        return None
    starts_at, ends_at = (datetime.fromtimestamp(int(date), timezone.utc) for date in dates[:2])
    return Campaign(
        html.unescape(title[1]).strip(),
        starts_at,
        ends_at,
        tuple(sorted(
            (Reward(html.unescape(name).strip(), int(n) * UNITS[unit]) for name, n, unit in rewards),
            key=lambda reward: reward.seconds,
        )),
    )


def parse_streams(text: str) -> list[str]:
    """
    Returns the names of the live channels. Kick doesn't tell which ones have the Drops on, but these
    usually say so in the title, and come first. After that, it goes by which ones are likely to go on in
    a minimized window, and then by the number of viewers.
    """
    data = json.loads(text)["data"]
    items = data["livestreams"] if isinstance(data, dict) else data
    found = [
        ("drop" not in str(item.get("title")).lower(), not _is_young(item.get("start_time")), name)
        for item in items
        # these ask something first, so they don't start by themselves
        if not item.get("is_mature")
        # it's going to be a part of an address
        and re.fullmatch(r"[\w-]{1,50}", name := str(item["channel"]["slug"]), re.ASCII)
    ]
    return [name for *_, name in sorted(found, key=lambda entry: entry[:2])]


def _is_young(start_time: object) -> bool:
    try:
        started_at = datetime.fromisoformat(str(start_time).replace('Z', "+00:00"))
        return datetime.now(timezone.utc) - started_at < YOUNG
    except (ValueError, TypeError):
        return False


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    # the login would go along to wherever it leads
    def redirect_request(self, *args: object) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _fetch(url: str, token: str | None = None) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "rust-kick-drops/1.0"})
    if token is not None:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with _opener.open(request, timeout=TIMEOUT) as response:
        return response.read(MAX_SIZE).decode("utf8", errors="replace")


def fetch_campaign() -> Campaign | None:
    return parse_page(_fetch(PAGE_URL))


def fetch_streams() -> list[str]:
    return parse_streams(_fetch(LIVE_URL))


@dataclass(frozen=True)
class Progress:
    """What Kick itself says about the current campaign."""
    seconds: int = 0
    # rewards are told apart by the time they need
    claimed: frozenset[int] = frozenset()


def parse_progress(campaigns: str, progress: str) -> Progress:
    current = {
        item["id"] for item in json.loads(campaigns)["data"] or ()
        if (item.get("category") or {}).get("id") == RUST_ID and item.get("status") == "active"
    }
    for item in json.loads(progress)["data"] or ():
        if item["id"] in current:
            return Progress(
                int(item.get("progress_units") or 0) * 60,
                frozenset(
                    int(reward["required_units"]) * 60
                    for reward in item.get("rewards") or () if reward.get("claimed")
                ),
            )
    # nothing has been watched yet
    return Progress()


def fetch_progress(token: str) -> Progress:
    return parse_progress(_fetch(CAMPAIGNS_URL), _fetch(PROGRESS_URL, token))


class Chooser:
    """
    Keeps to one stream for as long as it's live. Kick only counts one at a time anyway.
    """
    def __init__(self) -> None:
        self.current: str | None = None
        self._skipped: set[str] = set()

    def update(self, live: list[str]) -> str | None:
        """
        Returns the channel that has to be opened now, if there is one.
        """
        if self.current in live:
            return None
        self.current = next((name for name in live if name not in self._skipped), None)
        return self.current

    def skip(self) -> None:
        if self.current is not None:
            self._skipped.add(self.current)
            self.current = None


def awake_time() -> float:
    """
    In seconds. It stops while the computer is asleep, because nothing is being watched then.
    """
    if sys.platform != "win32":
        return time.monotonic()
    value = ctypes.c_ulonglong()
    ctypes.windll.kernel32.QueryUnbiasedInterruptTime(ctypes.byref(value))
    return value.value / 10**7


def is_good_moment() -> bool:
    """The user is there, and isn't in the middle of a game or something else that fills the screen."""
    state = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    # the difference stays right even when the counter of Windows starts over
    idle = (win32api.GetTickCount() - win32api.GetLastInputInfo()) % 2**32 / 1000
    return state.value == ACCEPTS_NOTIFICATIONS and idle < 60


class WatchTimer:
    """
    Counts in between the answers from Kick, or on its own if there are none.
    """
    def __init__(self, seconds: float = 0, clock: abc.Callable[[], float] = awake_time) -> None:
        self.seconds = seconds
        self._clock = clock
        self._last: float | None = None

    @property
    def running(self) -> bool:
        return self._last is not None

    def start(self) -> None:
        if self._last is None:
            self._last = self._clock()

    def stop(self) -> None:
        self.tick()
        self._last = None

    def tick(self) -> None:
        if self._last is None:
            return
        now = self._clock()
        self.seconds += now - self._last
        self._last = now

    def correct(self, seconds: float) -> None:
        self.tick()
        self.seconds = seconds


@dataclass
class State:
    """What has to survive closing the window."""
    campaign_id: str = ''
    seconds: float = 0
    claimed: set[str] = field(default_factory=set)
    # of showing a stream
    way: str = ''

    @classmethod
    def load(cls, path: Path, campaign: Campaign) -> State:
        try:
            data = json.loads(path.read_text(encoding="utf8"))
            state = cls(
                data["campaign_id"], max(0.0, float(data["seconds"])), set(data["claimed"]),
                str(data.get("way", '')),
            )
        except (OSError, ValueError, KeyError, TypeError):
            state = cls()
        # the time starts over with every campaign
        return state if state.campaign_id == campaign.id else cls(campaign.id, way=state.way)

    def save(self, path: Path) -> None:
        new_path = path.with_name(f"{path.name}.new")
        new_path.write_text(json.dumps({
            "campaign_id": self.campaign_id,
            "seconds": round(self.seconds, 1),
            "claimed": sorted(self.claimed),
            "way": self.way,
        }, ensure_ascii=False, indent=4), encoding="utf8")
        new_path.replace(path)
