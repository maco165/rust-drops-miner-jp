"""
Starting the application again shows the window of the one that's running already. Without that, it'd look like
nothing happens while that one is in the tray.
"""
from __future__ import annotations

import sys
import hashlib

from constants import WORKING_DIR

if sys.platform == "win32":
    import ctypes
    import win32con
    import win32gui


def get_message() -> int:
    """Windows gives the same number to everyone who asks for this name, and every folder has its own."""
    name = hashlib.sha256(str(WORKING_DIR).lower().encode()).hexdigest()[:16]
    return win32gui.RegisterWindowMessage(f"RustDropsMinerJP-{name}")


def show_running() -> None:
    if sys.platform != "win32":
        return
    # only what the user has just started can put a window in front of the others, so it passes that on
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    try:
        win32gui.PostMessage(win32con.HWND_BROADCAST, get_message(), 0, 0)
    except win32gui.error:
        # it's still there, and can be opened from the tray
        pass
