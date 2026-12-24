from __future__ import annotations

import sys
import ctypes
from uuid import UUID
from typing import Any, TYPE_CHECKING

from constants import IS_PACKAGED

if TYPE_CHECKING:
    from gui import GUIManager


# https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nn-shobjidl_core-itaskbarlist3
CLSID_TASKBAR_LIST = UUID("56fdf344-fd6d-11d0-958a-006097c9a090").bytes_le
IID_TASKBAR_LIST_3 = UUID("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf").bytes_le
CLSCTX_INPROC_SERVER = 1
COINIT_APARTMENTTHREADED = 2
# positions of the methods in the interface
RELEASE = 2
HR_INIT = 3
SET_PROGRESS_VALUE = 9
SET_PROGRESS_STATE = 10
# progress states
NO_PROGRESS = 0
NORMAL = 2
ERROR = 4
APP_ID = "RustDropsMinerJP"


def set_app_id() -> None:
    """
    Gives the source version a taskbar button of its own, which shows the icon of the window.
    Otherwise Windows takes it for Python and shows that icon. The exe already has its own one.
    This has to be called before the first window is created.
    """
    if sys.platform == "win32" and not IS_PACKAGED:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


class TaskbarList:
    """The few parts of ITaskbarList3 that are needed here. Failures are raised as OSError."""

    def __init__(self) -> None:
        self._ole32 = ctypes.OleDLL("ole32")
        self._pointer = ctypes.c_void_p()
        try:
            self._ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
            self._initialized = True
        except OSError:
            # already initialized in a different mode, which works too
            self._initialized = False
        try:
            self._ole32.CoCreateInstance(
                CLSID_TASKBAR_LIST,
                None,
                CLSCTX_INPROC_SERVER,
                IID_TASKBAR_LIST_3,
                ctypes.byref(self._pointer),
            )
            self._call(HR_INIT)
        except OSError:
            self.close()
            raise

    def _call(self, index: int, *args: Any, restype: Any = None) -> None:
        vtable = ctypes.cast(
            self._pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
        ).contents
        # NOTE: this one exists only on Windows, so it can't be the default above
        restype = restype or ctypes.HRESULT
        prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *(type(arg) for arg in args))
        prototype(vtable[index])(self._pointer, *args)

    def set_value(self, hwnd: int, completed: int, total: int) -> None:
        self._call(
            SET_PROGRESS_VALUE,
            ctypes.c_void_p(hwnd),
            ctypes.c_ulonglong(completed),
            ctypes.c_ulonglong(total),
        )

    def set_state(self, hwnd: int, state: int) -> None:
        self._call(SET_PROGRESS_STATE, ctypes.c_void_p(hwnd), ctypes.c_int(state))

    def close(self) -> None:
        if self._pointer:
            self._call(RELEASE, restype=ctypes.c_ulong)
            self._pointer = ctypes.c_void_p()
        if self._initialized:
            self._ole32.CoUninitialize()
            self._initialized = False


class TaskbarProgress:
    """Shows the drop progress on the taskbar button. Does nothing where that's not possible."""
    TOTAL = 1000

    def __init__(self, manager: GUIManager):
        self._manager = manager
        self._list: TaskbarList | None = None
        self._progress: float | None = None
        self._error: bool = False
        # Windows sends this message each time it creates a button for the window:
        # at first, after coming back from the tray, and after Explorer restarts
        self.created_message: int | None = None
        if sys.platform == "win32":
            self.created_message = ctypes.windll.user32.RegisterWindowMessageW(
                "TaskbarButtonCreated"
            )

    def update(self, progress: float | None) -> None:
        self._progress = progress
        self.refresh()

    def set_error(self, error: bool) -> None:
        if error is not self._error:
            self._error = error
            self.refresh()

    def refresh(self) -> None:
        if sys.platform != "win32":
            return
        visible: bool = (
            (self._error or self._progress is not None)
            and self._manager._twitch.settings.taskbar_progress
        )
        hwnd = self._manager._handle
        try:
            if not visible:
                if self._list is not None:
                    self._list.set_state(hwnd, NO_PROGRESS)
                return
            if self._list is None:
                self._list = TaskbarList()
            # an empty bar has no color, so fill it if there's only the error to show
            progress = 1.0 if self._progress is None else self._progress
            self._list.set_value(hwnd, round(progress * self.TOTAL), self.TOTAL)
            self._list.set_state(hwnd, ERROR if self._error else NORMAL)
        except OSError:
            # there's no taskbar, or the button isn't there yet
            pass

    def button_created(self) -> None:
        # the old object may still point to the previous Explorer
        old_list, self._list = self._list, None
        self.refresh()
        if old_list is not None:
            old_list.close()

    def close(self) -> None:
        self._error = False
        self.update(None)
        if self._list is not None:
            self._list.close()
            self._list = None
