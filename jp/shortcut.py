"""
Puts an icon for this application on the desktop, because the zip file has no installer that could do that.
"""
from __future__ import annotations

import sys
import ctypes
from uuid import UUID
from pathlib import Path
from typing import Any

from constants import IS_PACKAGED, SELF_PATH

# the main version has the same name otherwise
NAME = "Rust Drops Miner JP (Kick)"
# the source version is started in another way
AVAILABLE = sys.platform == "win32" and IS_PACKAGED

# https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nn-shobjidl_core-ishelllinkw
CLSID_SHELL_LINK = UUID("00021401-0000-0000-c000-000000000046").bytes_le
IID_SHELL_LINK = UUID("000214f9-0000-0000-c000-000000000046").bytes_le
IID_PERSIST_FILE = UUID("0000010b-0000-0000-c000-000000000046").bytes_le
FOLDERID_DESKTOP = UUID("b4bfcc3a-db2c-424c-b029-7fe99a87c641").bytes_le
CLSCTX_INPROC_SERVER = 1
COINIT_APARTMENTTHREADED = 2
# positions of the methods in the interfaces
QUERY_INTERFACE = 0
RELEASE = 2
SAVE = 6
SET_WORKING_DIRECTORY = 9
SET_PATH = 20


def find_desktop() -> Path:
    """It isn't always in the folder of the user. OneDrive likes to move it, for example."""
    pointer = ctypes.c_wchar_p()
    ctypes.OleDLL("shell32").SHGetKnownFolderPath(FOLDERID_DESKTOP, 0, None, ctypes.byref(pointer))
    try:
        assert pointer.value is not None
        return Path(pointer.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(pointer)


def _call(pointer: ctypes.c_void_p, index: int, *args: Any, restype: Any = None) -> None:
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    # NOTE: this one exists only on Windows
    restype = restype or ctypes.HRESULT
    prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *(type(arg) for arg in args))
    prototype(vtable[index])(pointer, *args)


def create(target: Path = SELF_PATH, folder: Path | None = None) -> Path:
    """An older one gets replaced. Failures are raised as OSError."""
    path = (find_desktop() if folder is None else folder) / f"{NAME}.lnk"
    ole32 = ctypes.OleDLL("ole32")
    try:
        ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        initialized = True
    except OSError:
        # already initialized in a different mode, which works too
        initialized = False
    link, file = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        ole32.CoCreateInstance(CLSID_SHELL_LINK, None, CLSCTX_INPROC_SERVER, IID_SHELL_LINK, ctypes.byref(link))
        _call(link, SET_PATH, ctypes.c_wchar_p(str(target)))
        _call(link, SET_WORKING_DIRECTORY, ctypes.c_wchar_p(str(target.parent)))
        _call(link, QUERY_INTERFACE, ctypes.c_char_p(IID_PERSIST_FILE), ctypes.pointer(file))
        _call(file, SAVE, ctypes.c_wchar_p(str(path)), ctypes.c_int(True))
    finally:
        for pointer in (file, link):
            if pointer:
                _call(pointer, RELEASE, restype=ctypes.c_ulong)
        if initialized:
            ole32.CoUninitialize()
    return path
