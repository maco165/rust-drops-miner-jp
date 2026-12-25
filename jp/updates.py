"""
Tells the user about a newer release of this build. Nothing is downloaded or replaced here.
"""
from __future__ import annotations

import re
import asyncio
import logging
from datetime import timedelta
from typing import Any, TYPE_CHECKING

import aiohttp

from utils import task_wrapper
from version import JP_VERSION

if TYPE_CHECKING:
    from twitch import Twitch


logger = logging.getLogger("TwitchDrops")

API_URL = "https://api.github.com/repos/maco165/rust-drops-miner-jp/releases?per_page=100"
RELEASES_URL = "https://github.com/maco165/rust-drops-miner-jp/releases"
# The main version is in there too, and it's the only one that GitHub calls the latest one. What belongs to this
# build, and which version that is, can only be told from the names of the files.
FILE_PATTERN = re.compile(r"Rust-Drops-Miner-JP-Kick-v([\d.]+)-.+", re.ASCII)
CHECK_INTERVAL = timedelta(hours=24)
# after a failure, for example when there's no network yet right after Windows has started
RETRY_INTERVAL = timedelta(minutes=30)
# how often to look at the setting, so that switching it works without a restart
SETTING_INTERVAL = timedelta(minutes=1)
TIMEOUT = timedelta(seconds=10)


def parse_version(text: str) -> tuple[int, ...] | None:
    if (match := re.fullmatch(r"v?(\d{1,9}(?:\.\d{1,9})*)", text, re.ASCII)) is None:
        return None
    numbers = [int(number) for number in match[1].split('.')]
    # 1.1 and 1.1.0 are the same version
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def release_link(url: Any) -> str:
    # NOTE: only the exact shape is accepted, because "releases/../.." leads outside of it
    if isinstance(url, str) and re.fullmatch(
        re.escape(RELEASES_URL) + r"/tag/[\w.+-]+", url, re.ASCII
    ):
        return url
    return RELEASES_URL


async def fetch_release(proxy: Any = None) -> tuple[str, str] | None:
    """
    Returns the latest version and its page, or None if there isn't any yet.
    """
    # NOTE: this can't use the Twitch session, as nothing from there should be sent to GitHub
    async with aiohttp.ClientSession(
        cookie_jar=aiohttp.DummyCookieJar(),
        timeout=aiohttp.ClientTimeout(total=TIMEOUT.total_seconds()),
        headers={"User-Agent": f"rust-drops-miner-jp/{JP_VERSION}"},
    ) as session:
        async with session.get(API_URL, proxy=proxy or None) as response:
            response.raise_for_status()
            releases = await response.json()
    if not isinstance(releases, list):
        raise ValueError("Unexpected response")
    found = [
        (version, match[1], release_link(release.get("html_url")))
        for release in releases for asset in release["assets"]
        if (match := FILE_PATTERN.fullmatch(asset["name"])) is not None
        and (version := parse_version(match[1])) is not None
    ]
    return max(found)[1:] if found else None


async def check_release(twitch: Twitch, announced: set[str]) -> bool:
    """
    Returns False if it has to be repeated soon.
    """
    try:
        release = await fetch_release(twitch.settings.proxy)
    except Exception as exc:
        # NOTE: the message could include the proxy address, so log just the type
        logger.info(f"Update check failed: {type(exc).__name__}")
        return False
    if release is None:
        logger.info("Update check: no releases yet")
        return True
    name, link = release
    latest, current = parse_version(name), parse_version(JP_VERSION)
    if latest is None or current is None:
        logger.info("Update check: unknown version format")
        return True
    if latest <= current:
        twitch.gui.status.set_version("最新の版です")
        return True
    text = f"新しい版 {name} があります"
    twitch.gui.status.set_version(text, link)
    if name not in announced:
        announced.add(name)
        twitch.print(f"{text}：{link}")
    return True


@task_wrapper
async def watch_releases(twitch: Twitch) -> None:
    """
    Runs until cancelled.
    """
    loop = asyncio.get_running_loop()
    announced: set[str] = set()
    next_check = loop.time()
    while True:
        if twitch.settings.check_updates and loop.time() >= next_check:
            interval = CHECK_INTERVAL if await check_release(twitch, announced) else RETRY_INTERVAL
            next_check = loop.time() + interval.total_seconds()
        await asyncio.sleep(SETTING_INTERVAL.total_seconds())
