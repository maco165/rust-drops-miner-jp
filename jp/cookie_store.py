"""
Keeps the saved login unreadable to anyone but the user who made it.
Windows does the encryption by itself, and 'secret_store' does it on other systems.
Also removes the login that's left behind by the browser.
"""
from __future__ import annotations

import os
import sys
import json
import time
import shutil
import asyncio
import logging
from pathlib import Path
from contextlib import suppress
from http.cookies import Morsel
from email.utils import formatdate
from typing import Any, TypeVar, TYPE_CHECKING

from yarl import URL

if sys.platform == "win32":
    import win32crypt
else:
    import secret_store

if TYPE_CHECKING:
    from collections import abc
    from aiohttp import CookieJar

_T = TypeVar("_T")

logger = logging.getLogger("TwitchDrops")

# tells the encrypted files apart from the ones saved by aiohttp
HEADER = b"RustDropsMinerJP-DPAPI-1\n"
# fail instead of showing a system prompt (missing from win32crypt)
CRYPTPROTECT_UI_FORBIDDEN = 0x1
# the end of year 3000 - Windows can't convert anything much later than that
MAX_TIME = 32535215999
# other applications, like an antivirus, can keep the file open for a moment
ATTEMPTS = 5
ATTEMPT_DELAY = 0.1  # seconds
# the browser can take a moment to let go of its files
PROFILE_ATTEMPTS = 10
PROFILE_DELAY = 0.5  # seconds


def _dump(jar: CookieJar) -> bytes:
    # NOTE: aiohttp can only save straight to a file, and has no public way of getting these two.
    # Without them, a cookie would be sent to more hosts, or live longer than it should.
    # Depending on the version, the host-only keys are (domain, name) or (domain, path, name).
    host_only = {(key[0], key[-1]) for key in jar._host_only_cookies}
    expirations = {
        (domain, path.rstrip("/"), name): when
        for (domain, path, name), when in jar._expirations.items()
    }
    cookies: list[dict[str, Any]] = []
    for morsel in jar:
        domain: str = morsel["domain"]
        attrs = {key: value for key, value in morsel.items() if value}
        if (domain, morsel.key) in host_only:
            attrs.pop("domain", None)
        when = expirations.get((domain, morsel["path"].rstrip("/"), morsel.key))
        if when is not None:
            # "max-age" would start counting from zero after each load
            attrs.pop("max-age", None)
            attrs["expires"] = formatdate(min(when, MAX_TIME), usegmt=True)
        cookies.append({
            "host": domain,
            "key": morsel.key,
            "value": morsel.value,
            "coded_value": morsel.coded_value,
            "attrs": attrs,
        })
    return json.dumps(cookies).encode("utf8")


def _restore(jar: CookieJar, data: bytes) -> None:
    for cookie in json.loads(data):
        morsel: Morsel[str] = Morsel()
        # unlike 'set', this accepts every name that aiohttp does
        morsel.__setstate__(  # type: ignore[attr-defined]
            {key: cookie[key] for key in ("key", "value", "coded_value")}
        )
        morsel.update(cookie["attrs"])
        host: str = cookie["host"]
        url = URL.build(scheme="https", host=host) if host else URL()
        jar.update_cookies({morsel.key: morsel}, url)


def _retry(func: abc.Callable[[], _T]) -> _T:
    for _ in range(ATTEMPTS - 1):
        try:
            return func()
        except PermissionError:
            time.sleep(ATTEMPT_DELAY)
    return func()


def _encrypt(jar: CookieJar) -> bytes:
    if sys.platform == "win32":
        return HEADER + win32crypt.CryptProtectData(
            _dump(jar), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN
        )
    return secret_store.protect(_dump(jar))


def _write(data: bytes, path: Path) -> None:
    new_path = path.with_name(f"{path.name}.new")
    try:
        with new_path.open("wb") as file:
            file.write(data)
            # don't let a power loss leave an empty file behind
            file.flush()
            os.fsync(file.fileno())
        _retry(lambda: new_path.replace(path))
    except OSError:
        new_path.unlink(missing_ok=True)
        raise


def save_cookies(jar: CookieJar, path: Path) -> None:
    """
    Never raises, because the application can go on without saving.
    """
    try:
        if path.exists() and not any(morsel.key == "auth-token" for morsel in jar):
            # The saved login couldn't be read this time, or was made on another PC.
            # Leave it alone until there's a new one to replace it with.
            return
        _write(_encrypt(jar), path)
    except Exception as exc:
        logger.error(
            "ログイン情報を保存できませんでした。次の起動で、もう一度ログインが必要になることがあります "
            f"({type(exc).__name__})"
        )


def delete_cookies(path: Path) -> bool:
    """
    Returns if they're really gone. Another program, like an antivirus, could be reading the file right now.
    """
    with suppress(OSError):
        _retry(lambda: path.unlink(missing_ok=True))
    return not path.exists()


def load_cookies(jar: CookieJar, path: Path) -> None:
    """
    Leaves the jar empty if the file can't be read, which means having to log in again.
    """
    # NOTE: only the type of an error is logged, because its message could include the cookies
    try:
        data = _retry(path.read_bytes)
        if sys.platform != "win32":
            if data.startswith(secret_store.HEADER):
                _restore(jar, secret_store.unprotect(data))
                return
        elif data.startswith(HEADER):
            _restore(jar, win32crypt.CryptUnprotectData(
                data[len(HEADER):], None, None, None, CRYPTPROTECT_UI_FORBIDDEN
            )[1])
            return
        # saved by the original application, or an older version of this one
        jar.load(path)
    except Exception as exc:
        jar.clear()
        logger.error(
            "保存したログイン情報を読めないため、もう一度ログインが必要です "
            f"(壊れているか、ほかの PC やユーザーのものです: {type(exc).__name__})"
        )
        return
    # the login itself is fine from here on, and saving is going to be tried again on exit
    try:
        encrypted = _encrypt(jar)
    except Exception as exc:
        # it might never work, for example without a keyring on Linux, so the file can't stay
        try:
            _retry(path.unlink)
            result = "保存してあった分を消しました。次の起動で、もう一度ログインが必要になることがあります"
        except OSError:
            result = "暗号化していないものが残っています。アプリを終えてから cookies.jar を消してください"
        logger.error(f"ログイン情報を暗号化できないため、{result} ({type(exc).__name__})")
        return
    try:
        _write(encrypted, path)
    except Exception as exc:
        logger.error(
            "ログイン情報を暗号化して保存できませんでした。暗号化していない cookies.jar が残っています "
            f"({type(exc).__name__})"
        )


async def remove_browser_profile(folder: str) -> str | None:
    """
    The browser's temporary folder is still logged in to Twitch. The browser library tries
    to delete it, but doesn't tell if that fails. Returns a message for the user in such case.
    """
    for _ in range(PROFILE_ATTEMPTS):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            return None
        await asyncio.sleep(PROFILE_DELAY)
    message = "ログインに使ったブラウザの一時フォルダを消せませんでした。ログインした状態が残っています。"
    if sys.platform != "win32":
        return f"{message}{folder} を消してください。"
    return (
        f"{message}エクスプローラーの場所の欄に %TEMP% と入力して開き、"
        f"{os.path.basename(folder)} を消してください。"
    )
