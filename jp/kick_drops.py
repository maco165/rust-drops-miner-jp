"""
The Drops for Rust on Kick, as far as it goes without a window.

The campaigns, their pictures and the list of live streams are public. Only the progress needs a login, and that
login goes nowhere else. The requests say what they are. If Kick refuses one, that's it: nothing in here gets around
that.
"""
from __future__ import annotations

import io
import re
import sys
import json
import time
import ctypes
import hashlib
import logging
import urllib.request
from pathlib import Path
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import win32api
from PIL import Image

if TYPE_CHECKING:
    from collections import abc


logger = logging.getLogger("TwitchDrops.kick")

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
PICTURE_URL = "https://ext.cdn.kick.com/{}"
PICTURE_SIZE = 80, 80
# some of the other ones start another program to read them
PICTURE_FORMATS = "PNG", "JPEG", "GIF", "WEBP"
ACCEPTS_NOTIFICATIONS = 5  # QUNS_ACCEPTS_NOTIFICATIONS
# The page of a stream stops it when it can't be seen, if it has been live for longer than about a day.
# That's only what it looked like with a few of them.
YOUNG = timedelta(days=1)


@dataclass(frozen=True)
class Reward:
    name: str
    seconds: int  # of watching, counted from the start of the campaign
    picture: str = ''  # a part of its address


@dataclass(frozen=True)
class Campaign:
    id: str
    name: str
    starts_at: datetime
    ends_at: datetime
    rewards: tuple[Reward, ...]
    # if there are none, every stream of the game counts
    channels: frozenset[str] = frozenset()

    @property
    def seconds(self) -> int:
        return self.rewards[-1].seconds

    def is_active(self, now: datetime) -> bool:
        return self.starts_at <= now < self.ends_at

    def counts(self, channel: str) -> bool:
        return not self.channels or channel in self.channels


def _parse_date(text: str) -> datetime:
    return datetime.fromisoformat(text.replace('Z', "+00:00"))


def _parse_picture(path: object) -> str:
    """It has to stay on the server that it's meant for."""
    match = re.fullmatch(r"drops(?:/[\w-]+)+\.\w{3,4}", str(path), re.ASCII)
    return match[0] if match is not None else ''


def parse_campaigns(text: str) -> list[Campaign]:
    """
    Returns the ones for Rust that aren't over. Those that need certain streamers come first, because
    these aren't always live.
    """
    found: list[Campaign] = []
    for item in json.loads(text)["data"] or ():
        if (item.get("category") or {}).get("id") != RUST_ID or item.get("status") == "expired":
            continue
        rewards = sorted(
            (Reward(
                str(reward["name"]).strip(), int(reward["required_units"]) * 60, _parse_picture(reward.get("image_url"))
            ) for reward in item.get("rewards") or ()),
            key=lambda reward: reward.seconds,
        )
        if rewards:
            found.append(Campaign(
                str(item["id"]),
                str(item["name"]).strip(),
                _parse_date(item["starts_at"]),
                _parse_date(item["ends_at"]),
                tuple(rewards),
                frozenset(str(channel["slug"]).lower() for channel in item.get("channels") or ()),
            ))
    return sorted(found, key=lambda campaign: (not campaign.channels, campaign.ends_at))


@dataclass(frozen=True)
class Stream:
    name: str
    viewers: int
    drops: bool  # at least, its title says so


def parse_streams(text: str) -> list[Stream]:
    """
    Returns the live channels. Kick doesn't tell which ones have the Drops on, but these usually say so in
    the title, and come first. After that, it goes by which ones are likely to go on in a minimized window,
    and then by the number of viewers.
    """
    data = json.loads(text)["data"]
    items = data["livestreams"] if isinstance(data, dict) else data
    found = [
        (Stream(name, int(item.get("viewer_count") or 0), "drop" in str(item.get("title")).lower()),
         _is_young(item.get("start_time")))
        for item in items
        # these ask something first, so they don't start by themselves
        if not item.get("is_mature")
        # it's going to be a part of an address
        and re.fullmatch(r"[\w-]{1,50}", name := str(item["channel"]["slug"]).lower(), re.ASCII)
    ]
    return [stream for stream, young in sorted(found, key=lambda entry: (not entry[0].drops, not entry[1]))]


def _is_young(start_time: object) -> bool:
    try:
        return datetime.now(timezone.utc) - _parse_date(str(start_time)) < YOUNG
    except (ValueError, TypeError):
        return False


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    # the login would go along to wherever it leads
    def redirect_request(self, *args: object) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _read(url: str, token: str | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "rust-kick-drops/1.0"})
    if token is not None:
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with _opener.open(request, timeout=TIMEOUT) as response:
        return response.read(MAX_SIZE)


def _fetch(url: str, token: str | None = None) -> str:
    return _read(url, token).decode("utf8", errors="replace")


def fetch_campaigns() -> list[Campaign]:
    return parse_campaigns(_fetch(CAMPAIGNS_URL))


def fetch_streams() -> list[Stream]:
    return parse_streams(_fetch(LIVE_URL))


def load_pictures(folder: Path, paths: abc.Iterable[str]) -> dict[str, Image.Image]:
    """
    Each of them is downloaded only once, and stays in the folder until others are needed. Those that can't be
    read are missing.
    """
    files = {path: folder / f"{hashlib.sha256(path.encode()).hexdigest()[:32]}.png" for path in paths}
    pictures: dict[str, Image.Image] = {}
    for path, file in files.items():
        try:
            pictures[path] = _load_picture(path, file)
        except Exception as exc:
            # there are many ways for a picture to be broken, and none of them matters for the other ones
            logger.warning(f"Kick: a picture couldn't be read ({type(exc).__name__})")
    for file in set(folder.glob("*.png")).difference(files.values()):
        try:
            file.unlink()
        except OSError as exc:
            logger.warning(f"Kick: an old picture couldn't be deleted ({type(exc).__name__})")
    return pictures


def _load_picture(path: str, file: Path) -> Image.Image:
    if file.exists():
        try:
            with Image.open(file, formats=("PNG",)) as image:
                return image.convert("RGBA")
        except Exception:
            # it's going to be replaced
            pass
    with Image.open(io.BytesIO(_read(PICTURE_URL.format(path))), formats=PICTURE_FORMATS) as image:
        picture = image.convert("RGBA").resize(PICTURE_SIZE, Image.Resampling.LANCZOS)
    file.parent.mkdir(parents=True, exist_ok=True)
    picture.save(file)
    return picture


@dataclass(frozen=True)
class Progress:
    """What Kick itself says about a campaign."""
    seconds: int = 0
    # rewards are told apart by the time they need
    claimed: frozenset[int] = frozenset()


def parse_progress(text: str) -> dict[str, Progress]:
    """By the ID of the campaign. The ones that weren't watched yet are missing."""
    return {
        str(item["id"]): Progress(
            int(item.get("progress_units") or 0) * 60,
            frozenset(
                int(reward["required_units"]) * 60
                for reward in item.get("rewards") or () if reward.get("claimed")
            ),
        )
        for item in json.loads(text)["data"] or ()
    }


def fetch_progress(token: str) -> dict[str, Progress]:
    return parse_progress(_fetch(PROGRESS_URL, token))


@dataclass
class Wanted:
    """A channel that the user has asked for."""
    name: str
    minutes: int = 0  # for as long as it's live, if there are none
    seconds: float = 0  # watched so far

    @property
    def finished(self) -> bool:
        return 0 < self.minutes * 60 <= self.seconds


def parse_channel(text: str) -> str | None:
    """Accepts a name or an address."""
    match = re.fullmatch(r"(?:(?:https?://)?(?:www\.)?kick\.com/)?@?([\w-]{1,50})/?(?:\?.*)?", text.strip(), re.ASCII)
    return match[1].lower() if match is not None else None


@dataclass(frozen=True)
class RewardState:
    name: str
    minutes: int
    progress: float
    claimed: bool
    ready: bool  # the user can claim it


@dataclass(frozen=True)
class CampaignState:
    """What's known about a campaign and its rewards right now"""
    campaign: Campaign
    rewards: tuple[RewardState, ...]

    @property
    def finished(self) -> bool:
        return all(reward.claimed for reward in self.rewards)


class Chooser:
    """
    Keeps to one stream for as long as that makes sense. Kick only counts one at a time anyway.
    """
    def __init__(self) -> None:
        self.current: str | None = None
        self._skipped: set[str] = set()

    def update(
        self, live: list[str], campaigns: abc.Iterable[Campaign], wanted: abc.Iterable[str] = ()
    ) -> str | None:
        """
        Returns the channel that has to be opened now, if there is one. Only what isn't finished counts.
        What the user has asked for comes first, and after that, one campaign after the other.
        """
        good = [name for name in live if name not in self._skipped]
        groups = [[name for name in wanted if name in good]]
        groups += [[name for name in good if campaign.counts(name)] for campaign in campaigns]
        best = next((group for group in groups if group), [])
        if self.current in best:
            return None
        self.current = best[0] if best else None
        return self.current

    def skip(self) -> None:
        if self.current is not None:
            self._skipped.add(self.current)
            self.current = None

    def pick(self, name: str) -> None:
        """Lets the next update choose this one, if it's the first one that's wanted."""
        self._skipped.discard(name)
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


class Stopwatch:
    def __init__(self, clock: abc.Callable[[], float] = awake_time) -> None:
        self._clock = clock
        self._last: float | None = None

    @property
    def running(self) -> bool:
        return self._last is not None

    def start(self) -> None:
        if self._last is None:
            self._last = self._clock()

    def stop(self) -> None:
        self._last = None

    def take(self) -> float:
        """How many seconds have passed since the last call"""
        if self._last is None:
            return 0
        now = self._clock()
        passed, self._last = now - self._last, now
        return passed


@dataclass
class State:
    """What has to survive closing the window. Everything about a campaign goes by its ID."""
    seconds: dict[str, float] = field(default_factory=dict)
    # rewards are told apart by the time they need
    claimed: dict[str, set[int]] = field(default_factory=dict)
    # of showing a stream
    way: str = ''
    wanted: list[Wanted] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> State:
        try:
            data = json.loads(path.read_text(encoding="utf8"))
            return cls(
                {str(key): max(0.0, float(value)) for key, value in data["seconds"].items()},
                {str(key): {int(value) for value in values} for key, values in data["claimed"].items()},
                str(data["way"]),
                [
                    Wanted(channel, max(0, int(minutes)), max(0.0, float(seconds)))
                    for name, minutes, seconds in data["wanted"]
                    if (channel := parse_channel(name)) is not None
                ],
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return cls()

    def save(self, path: Path) -> None:
        new_path = path.with_name(f"{path.name}.new")
        new_path.write_text(json.dumps({
            "seconds": {key: round(value, 1) for key, value in self.seconds.items()},
            "claimed": {key: sorted(values) for key, values in self.claimed.items()},
            "way": self.way,
            "wanted": [[item.name, item.minutes, round(item.seconds, 1)] for item in self.wanted],
        }, ensure_ascii=False, indent=4), encoding="utf8")
        new_path.replace(path)
