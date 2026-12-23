"""
Keeps the saved login unreadable to anyone but the Windows user who made it.
Other systems keep using the file format of aiohttp.
"""
from __future__ import annotations

import sys
import json
import logging
from pathlib import Path
from http.cookies import Morsel
from email.utils import formatdate
from typing import Any, TYPE_CHECKING

from yarl import URL

if sys.platform == "win32":
    import win32crypt

if TYPE_CHECKING:
    from aiohttp import CookieJar


logger = logging.getLogger("TwitchDrops")

# tells the encrypted files apart from the ones saved by aiohttp
HEADER = b"RustDropsMinerJP-DPAPI-1\n"
# fail instead of showing a system prompt (missing from win32crypt)
CRYPTPROTECT_UI_FORBIDDEN = 0x1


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
            attrs["expires"] = formatdate(when, usegmt=True)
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


def save_cookies(jar: CookieJar, path: Path) -> None:
    if sys.platform != "win32":
        jar.save(path)
        return
    data = HEADER + win32crypt.CryptProtectData(
        _dump(jar), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN
    )
    new_path = path.with_name(f"{path.name}.new")
    try:
        new_path.write_bytes(data)
        new_path.replace(path)
    except OSError:
        new_path.unlink(missing_ok=True)
        raise


def load_cookies(jar: CookieJar, path: Path) -> None:
    """
    Leaves the jar empty if the file can't be read, which means having to log in again.
    """
    # NOTE: only the type of an error is logged, because its message could include the cookies
    try:
        if sys.platform != "win32":
            jar.load(path)
            return
        data = path.read_bytes()
        if data.startswith(HEADER):
            _restore(jar, win32crypt.CryptUnprotectData(
                data[len(HEADER):], None, None, None, CRYPTPROTECT_UI_FORBIDDEN
            )[1])
            return
        # saved by the original application, or an older version of this one
        jar.load(path)
    except Exception as exc:
        jar.clear()
        logger.warning(
            "保存したログイン情報を読めないため、もう一度ログインが必要です "
            f"(壊れているか、ほかの PC やユーザーのものです: {type(exc).__name__})"
        )
        return
    try:
        save_cookies(jar, path)
    except Exception as exc:
        # the login itself is fine, and saving is going to be tried again on exit
        logger.warning(f"ログイン情報を暗号化して保存できませんでした ({type(exc).__name__})")
