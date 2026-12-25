"""
The separate browser that plays the streams from Kick.

It's an ordinary Chrome with a folder of its own. The user logs in to Kick there by hand, once. Nothing in
here controls a page of Kick. The login is read to ask Kick for the progress, while only an empty page is open.

The window of a stream can be hidden or minimized. The page knows that nobody can see it then. It stops some of
the streams, and lets others go on. Nothing in here gets around that, it only finds out which kind it is. In a
small window in the corner, all of them go on.

The page also decides about the quality. A tiny extension can tell it to take the smallest one. Chrome only keeps
those that the user has added by hand, so that's up to them.
"""
from __future__ import annotations

import os
import json
import time
import winreg
import shutil
import threading
import subprocess
from pathlib import Path
from urllib.parse import unquote
from typing import Any, TYPE_CHECKING

import pythoncom
import win32api
import win32con
import win32gui
import win32job
import win32file
import win32pipe
import win32event
import win32process
import win32security
from win32com.client import GetObject

if TYPE_CHECKING:
    from _win32typing import PyHANDLE


HOME_URL = "https://kick.com/"
DOMAIN = "kick.com"
LOGIN_COOKIE = "session_token"
BROWSERS = "chrome.exe", "msedge.exe", "brave.exe"
HIDDEN, MINIMIZED, CORNER = WAYS = "hidden", "minimized", "corner"
# little more than the title bar - without any of the page below it, Chrome tells the page that it can't be seen
SIZE = 180, 60
# a stream doesn't start in a window that can't be seen, so that has to wait
START_TIME = 15  # seconds
# for as long, it could still be showing what it has already
SETTLE_TIME = 10  # seconds
WINDOW_TIME = 15  # seconds
CLOSE_TIME = 15  # seconds
# even the lowest quality needs several times as much
MINIMUM = 15_000  # bytes per second
QUALITY_FILES = {
    "manifest.json": json.dumps({
        "manifest_version": 3,
        "name": "Kick 160p",
        "version": "1.0",
        "description": "Kick の配信を、通信量の少ない 160p で再生します。",
        "content_scripts": [
            {"matches": ["https://kick.com/*"], "js": ["quality.js"], "run_at": "document_start"}
        ],
    }, ensure_ascii=False, indent=2),
    "quality.js": """\
// the player of Kick looks this up when it starts, and forgets it together with the window
sessionStorage.setItem("stream_quality", "160");
""",
}


class BrowserError(Exception):
    """The message is meant for the user."""


def find_browser() -> str:
    for name in BROWSERS:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}"
            try:
                path = winreg.QueryValue(root, key).strip('"')
            except OSError:
                continue
            if os.path.isfile(path):
                return path
    raise BrowserError("Chrome、Edge、Brave のどれも見つかりませんでした。")


class Browser:
    """Opening, closing and deleting take a while, so they don't belong into the thread of the window."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        # Chrome loads the extension from here every time, so it has to stay
        self.quality_folder = folder.with_name("160p")
        self._lock = threading.Lock()
        # goes up with everything that's opened or closed
        self._number = 0
        self._last = 0.0, 0
        # where the user has moved the window to
        self._place: tuple[int, int, int, int] | None = None
        self._hidden: list[int] = []
        # nobody can see that a hidden one has been left behind, so Windows ends it together with this program
        self._job = win32job.CreateJobObject(None, '')
        limits = win32job.QueryInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            # the rest of Chrome ends by itself then, but another program that was started from it stays
            | win32job.JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK
        )
        win32job.SetInformationJobObject(self._job, win32job.JobObjectExtendedLimitInformation, limits)

    @property
    def ready(self) -> bool:
        """The user has opened it to log in. Only Kick knows if they really did."""
        return self._folder.joinpath("Default", "Network", "Cookies").is_file()

    def _find_process(self) -> int | None:
        # every browser of this kind has an invisible window that's named after its folder
        window = win32gui.FindWindowEx(
            win32con.HWND_MESSAGE, 0, "Chrome_MessageWindow", str(self._folder)
        )
        return win32process.GetWindowThreadProcessId(window)[1] if window else None

    def _find_windows(self) -> list[int]:
        process = self._find_process()
        found: list[int] = []

        def check(window: int, _: object) -> bool:
            if (
                process is not None
                and win32process.GetWindowThreadProcessId(window)[1] == process
                and win32gui.IsWindowVisible(window)
                and win32gui.GetClassName(window) == "Chrome_WidgetWin_1"
            ):
                found.append(window)
            return True

        win32gui.EnumWindows(check, None)
        return found

    def _start(self, url: str, show: int, *options: str, inherit: bool = False) -> PyHANDLE:
        """Only one thread at a time can do this."""
        self.close()
        self._folder.parent.mkdir(exist_ok=True)
        info = win32process.STARTUPINFO()
        info.dwFlags = win32con.STARTF_USESHOWWINDOW
        info.wShowWindow = show
        command = [
            # everything in here is only about this profile, so another one can't be the one that's opened
            find_browser(), f"--user-data-dir={self._folder}", "--profile-directory=Default",
            "--no-first-run", "--no-default-browser-check", *options, url,
        ]
        process, thread, *_ = win32process.CreateProcess(
            None, subprocess.list2cmdline(command), None, None, inherit,
            win32con.CREATE_SUSPENDED, None, None, info,
        )
        win32job.AssignProcessToJobObject(self._job, process)
        win32process.ResumeThread(thread)
        self._last = time.monotonic(), 0
        return process

    def _open(self, url: str, show: int, *options: str) -> int:
        with self._lock:
            self._start(url, show, *options)
            end = time.monotonic() + WINDOW_TIME
            while not self._find_windows():
                if time.monotonic() > end:
                    raise BrowserError("専用の Chrome を開けませんでした。")
                time.sleep(0.1)
            return self._number

    def hand_over(self, url: str) -> None:
        """Waits for the user to close it."""
        number = self._open(url, win32con.SW_SHOWNORMAL)
        while number == self._number and self._find_process() is not None:
            time.sleep(0.5)

    def sign_in(self) -> None:
        self.hand_over(HOME_URL)

    def prepare_quality(self) -> None:
        self.quality_folder.mkdir(parents=True, exist_ok=True)
        for name, text in QUALITY_FILES.items():
            self.quality_folder.joinpath(name).write_text(text, "utf8", newline="\n")

    def has_quality(self) -> bool:
        """Chrome writes down in here where its extensions are."""
        try:
            text = self._folder.joinpath("Default", "Secure Preferences").read_text("utf8")
        except (OSError, ValueError):
            return False
        return json.dumps(str(self.quality_folder), ensure_ascii=False) in text

    def read_login(self) -> str | None:
        """
        Returns what Kick knows the user by, or None if they aren't logged in. No website is open while the
        browser can be controlled, and it ends right after that. It only listens to this program: if it used a
        port, every other one on this computer could ask it as well, even that of another user.
        """
        with self._lock:
            attributes = win32security.SECURITY_ATTRIBUTES()
            attributes.bInheritHandle = True
            # one for each direction, and both of them have an end for reading and one for writing
            their_input, output = win32pipe.CreatePipe(attributes, 0)
            answers, their_output = win32pipe.CreatePipe(attributes, 0)
            process = None
            try:
                for handle in (output, answers):
                    win32api.SetHandleInformation(handle, win32con.HANDLE_FLAG_INHERIT, 0)
                process = self._start(
                    "about:blank", win32con.SW_HIDE, "--headless=new", "--remote-debugging-pipe",
                    f"--remote-debugging-io-pipes={int(their_input)},{int(their_output)}", inherit=True,
                )
                # it has its own ones by now
                their_input.Close()
                their_output.Close()
                self._tell(output, "Storage.getCookies")
                cookies = self._get_answer(answers)["cookies"]
                self._tell(output, "Browser.close")
                return next((
                    unquote(cookie["value"]) for cookie in cookies
                    if cookie["name"] == LOGIN_COOKIE and cookie["domain"].lstrip('.') == DOMAIN and cookie["value"]
                ), None)
            except (win32api.error, ValueError, LookupError, TypeError) as exc:
                # without the details, because they could contain the login
                raise BrowserError(f"ログインを確かめられませんでした ({type(exc).__name__})。") from None
            finally:
                for handle in (their_input, their_output, output, answers):
                    handle.Close()
                if process is not None and (
                    win32event.WaitForSingleObject(process, CLOSE_TIME * 1000) != win32event.WAIT_OBJECT_0
                ):
                    # nobody could close this one by hand, because it has no window
                    win32process.TerminateProcess(process, 1)
                    win32event.WaitForSingleObject(process, CLOSE_TIME * 1000)

    @staticmethod
    def _tell(output: PyHANDLE, method: str) -> None:
        win32file.WriteFile(output, json.dumps({"id": 1, "method": method}).encode() + b'\0')

    @staticmethod
    def _get_answer(answers: PyHANDLE) -> Any:
        data, end = b'', time.monotonic() + WINDOW_TIME
        while b'\0' not in data:
            if time.monotonic() > end:
                raise BrowserError("専用の Chrome から返事がありませんでした。")
            # reading would wait forever if there was nothing
            if available := win32pipe.PeekNamedPipe(answers, 0)[1]:
                data += win32file.ReadFile(answers, available)[1]
            else:
                time.sleep(0.05)
        return json.loads(data.partition(b'\0')[0])["result"]

    def play(self, url: str, way: str) -> bool | None:
        """
        The window is in front of the others until it's minimized, but doesn't get in the way of typing.
        Returns if the stream goes on, or None if something else was opened or closed in the meantime.
        """
        number = self._open(f"--app={url}", win32con.SW_SHOWNOACTIVATE, "--mute-audio")
        for window in self._find_windows():
            if self._place is None:
                area = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))["Work"]
                self._place = area[2] - SIZE[0], area[3] - SIZE[1], area[2], area[3]
            left, top, right, bottom = self._place
            win32gui.SetWindowPos(
                window, win32con.HWND_TOPMOST, left, top, right - left, bottom - top,
                win32con.SWP_NOACTIVATE,
            )
        time.sleep(START_TIME)
        if way != CORNER and number == self._number:
            flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
            for window in self._find_windows():
                self._place = win32gui.GetWindowRect(window)
                win32gui.SetWindowPos(window, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)
                if way == HIDDEN:
                    self._hidden.append(window)
                    win32gui.ShowWindow(window, win32con.SW_HIDE)
                else:
                    win32gui.ShowWindow(window, win32con.SW_SHOWMINNOACTIVE)
        time.sleep(SETTLE_TIME)
        before = self._count_received()
        time.sleep(SETTLE_TIME)
        enough = self._count_received() - before >= MINIMUM * SETTLE_TIME
        return enough if number == self._number else None

    def is_minimized(self) -> bool:
        return any(win32gui.IsIconic(window) for window in self._find_windows())

    def _count_received(self) -> int:
        """In bytes, since it was opened"""
        total = 0
        if (process := self._find_process()) is not None:
            # it runs outside of the window's thread
            pythoncom.CoInitialize()
            # what this one gets from the network, it writes down for the others
            for item in GetObject("winmgmts:").ExecQuery(
                "SELECT WriteTransferCount FROM Win32_Process"
                f" WHERE ParentProcessId = {process} AND CommandLine LIKE '%NetworkService%'"
            ):
                total += int(item.WriteTransferCount)
        return total

    def is_receiving(self) -> bool:
        """Whether a stream can have been playing since the last call, or since it was opened."""
        total = self._count_received()
        now, (last_time, last_total) = time.monotonic(), self._last
        self._last = now, total
        return total - last_total >= MINIMUM * (now - last_time)

    def close(self, timeout: float = CLOSE_TIME) -> None:
        self._number += 1
        if (process := self._find_process()) is None:
            return
        handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, process)
        for window in self._find_windows():
            if self._place is not None and not win32gui.IsIconic(window):
                self._place = win32gui.GetWindowRect(window)
            win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
        for window in self._hidden:
            if win32gui.IsWindow(window) and win32process.GetWindowThreadProcessId(window)[1] == process:
                win32gui.PostMessage(window, win32con.WM_CLOSE, 0, 0)
        self._hidden.clear()
        if win32event.WaitForSingleObject(handle, int(timeout * 1000)) != win32event.WAIT_OBJECT_0:
            raise BrowserError("専用の Chrome が閉じません。手で閉じてから、もう一度試してください。")

    def delete(self) -> None:
        """
        The login, together with everything else that websites have left behind. Only the settings of Chrome
        stay, so that the user doesn't have to add the extension again.
        """
        with self._lock:
            self.close()
            # it can take a moment to let go of its files
            for _ in range(20):
                left = [
                    path for path in self._folder.joinpath("Default").glob('*')
                    if path.name not in ("Preferences", "Secure Preferences")
                ]
                # the user could have added more of them
                left += self._folder.glob("Profile *")
                if not left:
                    return
                for path in left:
                    if path.is_dir():
                        shutil.rmtree(path, ignore_errors=True)
                    else:
                        try:
                            path.unlink()
                        except OSError:
                            pass
                time.sleep(0.5)
        raise BrowserError(f"ログインを消せませんでした。{self._folder} のフォルダを消してください。")
