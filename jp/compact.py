from __future__ import annotations

import re
from tkinter import ttk
from typing import TYPE_CHECKING
from tkinter.font import nametofont

from constants import WINDOW_TITLE

if TYPE_CHECKING:
    from gui import GUIManager
    from inventory import TimedDrop


def window_title(drop: TimedDrop | None, *, subone: bool = False) -> str:
    if drop is None:
        return WINDOW_TITLE
    minutes = drop.remaining_minutes
    if subone and minutes > 0:
        # the main tab already shows this minute as substracted
        minutes -= 1
    hours, minutes = divmod(minutes, 60)
    return f"{drop.progress:.0%} 残り {hours}:{minutes:02} - {WINDOW_TITLE}"


class ShortLabel(ttk.Label):
    """
    A single-line label that never asks for more space than it's given.
    Text that doesn't fit ends with an ellipsis.
    """
    def __init__(self, master: ttk.Widget):
        super().__init__(master, width=1)
        self._full_text: str = ''
        self.bind("<Configure>", lambda event: self._shorten(event.width))

    def set(self, text: str) -> None:
        text = ' '.join(text.split())
        if text != self._full_text:
            self._full_text = text
            self._shorten(self.winfo_width())

    def _shorten(self, width: int) -> None:
        font = nametofont("TkDefaultFont")
        # leave some space for the label's own padding
        width -= 4
        text = self._full_text
        if font.measure(text) > width:
            while text and font.measure(text + '…') > width:
                text = text[:-1]
            text = text.rstrip() + '…'
        self.config(text=text)


class CompactView:
    """
    Shows only the current drop, by swapping the contents of the main window.

    NOTE: Don't use 'resizable' in here. It makes Tk replace the native window,
    and that disconnects GUIManager.wnd_proc from it.
    """
    WIDTH = 344
    STATUS_INTERVAL = 250  # ms

    def __init__(self, manager: GUIManager, full_frame: ttk.Frame, buttons_frame: ttk.Frame):
        self._manager = manager
        self._root = root = manager._root
        self._full_frame = full_frame
        self._status_timer: str | None = None
        self.shown: bool = False
        # state of the full window, filled in when switching
        self._zoomed: bool = False
        self._geometry: tuple[str, str] = ('', '')  # size, position
        self._minsize: tuple[int, int] = (1, 1)
        self._maxsize: tuple[int, int] = (1, 1)
        ttk.Button(
            buttons_frame, text="小さく表示", command=self.show
        ).grid(column=0, row=0)

        self._frame = frame = ttk.Frame(root, padding=8)
        frame.columnconfigure(0, weight=1)
        drop_vars = manager.progress._vars["drop"]
        self._rewards = ShortLabel(frame)
        self._rewards.grid(column=0, row=0, sticky="ew")
        ttk.Button(
            frame, text="元に戻す", command=self.hide
        ).grid(column=1, row=0, sticky="e", padx=(4, 0))
        ttk.Label(
            frame, textvariable=drop_vars["percentage"]
        ).grid(column=0, row=1, sticky="w")
        ttk.Label(
            frame, textvariable=drop_vars["remaining"]
        ).grid(column=0, row=1, columnspan=2, sticky="e")
        ttk.Progressbar(
            frame,
            mode="determinate",
            length=self.WIDTH,
            maximum=1,
            variable=drop_vars["progress"],
        ).grid(column=0, row=2, columnspan=2, pady=2)
        self._campaign = ShortLabel(frame)
        self._campaign.grid(column=0, row=3, sticky="ew")
        self._claimed = ttk.Label(frame)
        self._claimed.grid(column=1, row=3, sticky="e")
        self._status = ShortLabel(frame)
        self._status.grid(column=0, row=4, columnspan=2, sticky="ew")
        self.update(None)

    def update(self, drop: TimedDrop | None) -> None:
        # NOTE: CampaignProgress has to be updated first
        progress_vars = self._manager.progress._vars
        self._rewards.set(progress_vars["drop"]["rewards"].get())
        self._campaign.set(progress_vars["campaign"]["name"].get())
        if drop is None:
            self._claimed.config(text='')
        else:
            campaign = drop.campaign
            self._claimed.config(text=f"({campaign.claimed_drops}/{campaign.total_drops})")

    def _update_status(self) -> None:
        self._status.set(str(self._manager.status._label.cget("text")))
        self._status_timer = self._root.after(self.STATUS_INTERVAL, self._update_status)

    def fit(self) -> None:
        # the height depends on the theme
        if not self.shown:
            return
        root = self._root
        root.update_idletasks()
        size = (self._frame.winfo_reqwidth(), self._frame.winfo_reqheight())
        root.minsize(*size)
        root.maxsize(*size)
        root.geometry("{}x{}".format(*size))

    def _is_zoomed(self) -> bool:
        # NOTE: on Linux, this is an attribute instead of a state
        if self._root.tk.call("tk", "windowingsystem") == "x11":
            return bool(self._root.attributes("-zoomed"))
        return self._root.state() == "zoomed"

    def _set_zoomed(self, zoomed: bool) -> None:
        if self._root.tk.call("tk", "windowingsystem") == "x11":
            # the window manager refuses it, unless it has the new size limits already
            self._root.update_idletasks()
            self._root.attributes("-zoomed", zoomed)
        else:
            self._root.state("zoomed" if zoomed else "normal")

    def show(self) -> None:
        if self.shown:
            return
        root = self._root
        self._zoomed = self._is_zoomed()
        if self._zoomed:
            self._set_zoomed(False)
        root.update_idletasks()
        self._minsize = root.minsize()
        self._maxsize = root.maxsize()
        match = re.match(r"((\d+)x(\d+))(.*)", root.geometry())
        assert match is not None
        size, width, height, position = match.groups()
        if (int(width), int(height)) == (
            max(root.winfo_reqwidth(), self._minsize[0]),
            max(root.winfo_reqheight(), self._minsize[1]),
        ):
            # not resized by the user, so let it keep on following the contents
            size = ''
        self._geometry = (size, position)
        self.shown = True
        self._full_frame.grid_remove()
        self._frame.grid(column=0, row=0, sticky="nsew")
        self.fit()
        root.attributes("-topmost", True)
        self._update_status()

    def _on_screen(self, position: str) -> bool:
        # the monitor it was on could be disconnected by now
        root = self._root
        match = re.fullmatch(r"\+(-?\d+)\+(-?\d+)", position)
        if match is None:
            return False
        x, y = int(match[1]) - root.winfo_vrootx(), int(match[2]) - root.winfo_vrooty()
        # leave enough of the title bar to be able to grab it
        return -400 < x < root.winfo_vrootwidth() - 100 and -20 < y < root.winfo_vrootheight() - 50

    def hide(self) -> None:
        if not self.shown:
            return
        root = self._root
        self.shown = False
        if self._status_timer is not None:
            root.after_cancel(self._status_timer)
            self._status_timer = None
        if self._is_zoomed():
            self._set_zoomed(False)
        root.attributes("-topmost", False)
        self._frame.grid_remove()
        self._full_frame.grid()
        root.maxsize(*self._maxsize)
        root.minsize(*self._minsize)
        size, position = self._geometry
        root.geometry(size)
        if self._on_screen(position):
            root.geometry(position)
        if self._zoomed:
            self._set_zoomed(True)
