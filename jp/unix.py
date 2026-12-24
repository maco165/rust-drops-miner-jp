"""
What macOS and Linux need for being as careful as this build is on Windows.
'constants' uses this, so it can't be imported from here.
"""
from __future__ import annotations

import os
import sys
import subprocess
from pathlib import Path


APP_NAME = "Rust Drops Miner JP"
# also used for the login in the keychain, so changing it means having to log in again
APP_ID = "io.github.maco165.rust-drops-miner-jp"


def prepare() -> None:
    """
    Has to run before any file is written, and any other program is started.
    """
    if sys.platform == "win32":
        return
    # the settings, the records and the login are nobody else's business
    os.umask(0o077)
    # Set by the AppImage of another program, like an editor that this one was started from.
    # 'constants' would look for the files of this application next to that one.
    os.environ.pop("APPIMAGE", None)
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller makes programs use the libraries bundled with the application. That's already
        # done for this one, but the others, like the browser for the login, need their own ones.
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is not None:
            os.environ["LD_LIBRARY_PATH"] = original
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)


def data_folder() -> Path:
    """
    Where the application for macOS keeps its files. Its own folder is replaced by each new version.
    """
    folder = Path.home() / "Library" / "Application Support" / APP_NAME
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def open_folder(folder: Path) -> None:
    command = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen(
        [command, str(folder)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
