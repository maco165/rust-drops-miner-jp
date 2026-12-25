"""
Keeps a record of what the application does in the logs folder, without any login information.
"""
from __future__ import annotations

import os
import re
import sys
import logging
import threading
import tkinter as tk
from pathlib import Path
from urllib.parse import quote
from contextlib import suppress
from datetime import date, timedelta
from typing import Any, TYPE_CHECKING

import unix
from constants import FILE_FORMATTER, IS_PACKAGED, LOGS_PATH

if TYPE_CHECKING:
    from twitch import Twitch
    from settings import Settings


KEEP_DAYS = 7
APP_NAME = "Rust Drops Miner JP"
ISSUES_URL = "https://github.com/maco165/rust-drops-miner-jp/issues"
MASK = "***"

# goes to the file only, never to the output on the screen
file_logger = logging.getLogger("RustDropsMinerJP")

# matches everything between a key and its value, in JSON, repr, headers and (encoded) URLs
_SEP = r"""(?:["'\\]|%22|%5C)*\s*(?:=|:|%3D|%3A)\s*(?:["'\\]|%22|%5C)*"""
_VALUE = r"""[^\s"'\\&,;%(){}<>\[\]]+"""
_PATTERNS: list[re.Pattern[str]] = [re.compile(p, re.IGNORECASE) for p in (
    # whole cookies, however they're written
    r"""(\b(?:set-)?cookies?["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\r\n]+)""",
    r"""(<SimpleCookie: )[^>]*""",
    r"""(<Morsel: [^=\s]+=)[^;>]*""",
    # playback token within an URL - it's an entire JSON, including the user ID and IP
    r"""([?&](?:token|sig|dna)=)[^&\s"'()]+""",
    r"""(/v1/(?:playlist|segment)/)[^\s"'.]+""",
    r"""(\b(?:OAuth|Bearer)(?:\s|%20|\+)+)[\w.~+/=|%-]{16,}""",
    r"""(\bAuthorization["'\\]*\s*[:=,]\s*["'\\]*(?:\w+\s+)?)[^\s"'\\,;]+""",
    rf"""((?:access|refresh|auth|api|csrf|session)[-_]?token{_SEP}){_VALUE}""",
    r"""((?<![\w-])token(?:=|["'\\]+\s*:\s*["'\\]*))[^\s"'\\&,;%(){}<>\[\]]+""",
    rf"""((?:device|session)[-_ ]?id{_SEP}){_VALUE}""",
    rf"""((?:device[-_]code|unique_id(?:_durable)?|persistent){_SEP}){_VALUE}""",
    rf"""(user[-_ ]?(?:id|ip){_SEP}){_VALUE}""",
    rf"""(client[-_]?secret{_SEP}){_VALUE}""",
    r"""(password["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|\S+)""",
    # user ID as a part of a websocket topic, and of a drop claim ID
    r"""((?:presence|user-drop-events|onsite-notifications|community-points-user-v1)\.)\d+""",
    r"""()\b\d+(?=(?:#|%23)[0-9a-f]{8}-[0-9a-f]{4}-)""",
    # proxy credentials
    r"""(://)[^\s/@]+(?=@)""",
    # name of the user within a path - it's often the real name of a person
    r"""(\b[a-z]:(?:\\\\|\\|/)users(?:\\\\|\\|/))[^\\/:*?"'<>|\r\n]+""",
    r"""((?:(?<![\w.:/-])|(?<=file://))(?:/mnt/[a-z])?/(?:home|users|media|run/media)/)[^\s/:"'<>|]+""",
)]

_client: Twitch | None = None
# login information that isn't a part of the client
_others: set[str] = set()
# NOTE: these are never forgotten, because an error can be recorded after the client clears them
_known: set[str] = set()
_known_pattern: re.Pattern[str] | None = None
# logger name -> the lowest level that's shown on the screen
_shown_levels: dict[str, int] = {}


def hide(value: str) -> None:
    """Keeps this out of the log as well, both as it is and as a part of a cookie or an URL."""
    # a real one is never that short, and it'd only hide ordinary numbers and words
    if len(value) >= 8:
        _others.update((value, quote(value, safe='')))


def _current_values() -> set[str]:
    if _client is None:
        return set(_others)
    auth = _client._auth_state
    values = {
        str(getattr(auth, name))
        for name in ("access_token", "user_id", "device_id", "session_id")
        if hasattr(auth, name)
    }
    # shorter IDs don't exist, and would only hide unrelated numbers
    values = {v for v in values if len(v) >= 4}
    if _client._session is not None:
        for cookie in list(getattr(_client._session.cookie_jar, "_cookies", {}).values()):
            # skip short ones, like "JP" or "true" - these aren't secret and appear everywhere
            values.update(m.value for m in list(cookie.values()) if len(m.value) >= 8)
    return values | _others


def _value_pattern(value: str) -> str:
    escaped = re.escape(value)
    if len(value) >= 16:
        return escaped
    # don't match in the middle of something else, but allow for "%22" in URLs
    return rf"(?:(?<![0-9A-Za-z])|(?<=%[0-9A-Fa-f]{{2}})){escaped}(?![0-9A-Za-z])"


def mask(text: str) -> str:
    """
    Removes login information: the values the client uses right now, and all that looks like one.
    """
    global _known_pattern
    with suppress(Exception):  # another thread could be changing these
        if new := _current_values() - _known:
            _known.update(new)
            _known_pattern = re.compile(
                '|'.join(map(_value_pattern, sorted(_known, key=len, reverse=True)))
            )
    if _known_pattern is not None:
        text = _known_pattern.sub(MASK, text)
    for pattern in _PATTERNS:
        text = pattern.sub(rf"\g<1>{MASK}", text)
    return text


class MaskedFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # this includes the traceback
        return mask(FILE_FORMATTER.format(record))


class DailyFileHandler(logging.FileHandler):
    """
    Writes to a separate file each day. Never raises, even if the folder can't be written to.
    """
    def __init__(self, folder: Path):
        super().__init__(
            folder / "today.log", encoding="utf-8", errors="backslashreplace", delay=True
        )
        self._folder = folder
        self._day: date | None = None
        self.failed: bool = False
        self.setLevel(logging.INFO)
        self.setFormatter(MaskedFormatter())

    def _change_day(self, day: date) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        if self.stream is not None:
            self.stream.close()
            self.stream = None  # type: ignore[assignment]
        self.baseFilename = os.path.abspath(self._folder / f"{day.isoformat()}.log")
        self._day = day
        for path in self._folder.glob("*.log"):
            # skip files that aren't ours, and ones that can't be deleted right now
            with suppress(ValueError, OSError):
                if date.fromisoformat(path.stem) <= day - timedelta(days=KEEP_DAYS):
                    path.unlink()

    def emit(self, record: logging.LogRecord) -> None:
        self.failed = False
        try:
            if (day := date.today()) != self._day:
                self._change_day(day)
            super().emit(record)
        except OSError:
            self.failed = True

    def handleError(self, record: logging.LogRecord) -> None:
        self.failed = True


_handler: DailyFileHandler | None = None


def install() -> None:
    """
    Starts recording, including the exceptions nothing else handles.
    """
    global _handler
    _handler = DailyFileHandler(LOGS_PATH)
    # NOTE: asyncio uses its logger to report exceptions from forgotten tasks and callbacks
    for name in ("TwitchDrops", "asyncio", file_logger.name):
        logging.getLogger(name).addHandler(_handler)
    file_logger.propagate = False
    file_logger.setLevel(logging.INFO)
    logging.getLogger("TwitchDrops").setLevel(logging.INFO)
    sys.excepthook = _main_hook
    threading.excepthook = _thread_hook
    tk.Tk.report_callback_exception = _tk_hook  # type: ignore[method-assign, assignment]


def set_shown_levels(settings: Settings) -> None:
    # NOTE: 0 means that the main level is used, same as it is for loggers
    _shown_levels.update({
        "TwitchDrops": settings.logging_level,
        "TwitchDrops.gql": settings.debug_gql,
        "TwitchDrops.websocket": settings.debug_ws,
    })


def is_shown(record: logging.LogRecord) -> bool:
    """
    The loggers let everything the file needs through, so this is what applies the -v option.
    """
    level = _shown_levels.get(record.name) or _shown_levels.get("TwitchDrops", 0)
    return record.levelno >= level


def set_client(client: Twitch) -> None:
    global _client
    _client = client


def _main_hook(exc_type: type[BaseException], exc: BaseException, tb: Any) -> None:
    if issubclass(exc_type, Exception):
        # nothing has handled this, so the application is about to disappear
        report(exc)
        if IS_PACKAGED:
            # exit right away, or the EXE shows another error window, in English
            sys.exit(1)
    sys.__excepthook__(exc_type, exc, tb)


def _thread_hook(args: threading.ExceptHookArgs) -> None:
    if args.exc_value is not None and not isinstance(args.exc_value, SystemExit):
        name = args.thread.name if args.thread is not None else "unknown"
        file_logger.error(f"Unhandled exception in thread: {name}", exc_info=args.exc_value)
    threading.__excepthook__(args)


def _tk_hook(root: tk.Tk, exc_type: type[BaseException], exc: BaseException, tb: Any) -> None:
    file_logger.error("Unhandled exception in a window callback", exc_info=exc)
    sys.__excepthook__(exc_type, exc, tb)


def describe(exc: BaseException, what: str) -> str:
    lines = str(exc).strip().splitlines()
    reason = mask(f"{type(exc).__name__}: {lines[0] if lines else ''}")[:200]
    # NOTE: the full path would show the name of the Windows user, and this gets shown to others
    if _handler is None or _handler.failed:
        location = f"{LOGS_PATH.name} に書き込めませんでした"
    else:
        location = str(Path(LOGS_PATH.name, Path(_handler.baseFilename).name))
    if IS_PACKAGED and sys.platform == "darwin":
        folder = "ホームの Library/Application Support/Rust Drops Miner JP"
    else:
        folder = "アプリのフォルダ"
    return f"{what}\n原因: {reason}\n記録: {folder}の {location}\n知らせる先: {ISSUES_URL}"


def report(exc: BaseException, what: str = "エラーが起きたため、アプリを終了します。") -> None:
    """
    Records an exception, and tells the user about it without using the application's window.
    """
    file_logger.critical("Unhandled exception", exc_info=exc)
    show_error(describe(exc, what))


def show_error(message: str) -> None:
    if sys.platform == "win32":
        import ctypes
        # works even if tkinter is what's broken
        MB_ICONERROR, MB_SETFOREGROUND = 0x10, 0x10000
        ctypes.windll.user32.MessageBoxW(
            None, message, APP_NAME, MB_ICONERROR | MB_SETFOREGROUND
        )
    else:
        from tkinter import messagebox
        messagebox.showerror(APP_NAME, message)


def open_folder() -> None:
    LOGS_PATH.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(LOGS_PATH)
    else:
        unix.open_folder(LOGS_PATH)
