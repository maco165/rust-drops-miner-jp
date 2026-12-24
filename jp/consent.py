from __future__ import annotations

import gc
import tkinter as tk
from tkinter import ttk
from tkinter.font import nametofont
from typing import TYPE_CHECKING

from gui import LinkLabel

if TYPE_CHECKING:
    from settings import Settings


TITLE = "始める前に読んでください"
HEADING = "使うと、Twitch のアカウントが停止されるおそれがあります。"
# NOTE: Tk breaks Japanese text in odd places, so the lines are broken here instead
TEXT = """\
・このツールは映像を開かず、配信を見ているように見せる通信を
　自動で Twitch に送ります。
・Twitch の利用規約 10 条 xi は、自動化された手段でのアクセスを
　禁じています (2026-08-12 版で確認)。

停止されて困る場合は使わないでください。
次のページから対象の配信をブラウザで見れば、このツールなしで受け取れます。"""
LINK = "https://twitch.facepunch.com/"
CHECKBOX = "停止されるおそれがあることを理解しました"


class ConsentWindow(tk.Toplevel):
    def __init__(self, root: tk.Tk, *, dark: bool) -> None:
        super().__init__(root)
        # stay hidden until everything is in place
        self.withdraw()
        self.title(TITLE)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.accepted: bool = False
        self._understood = tk.BooleanVar(self, False)
        self._set_style(dark)

        frame = ttk.Frame(self, padding=16)
        frame.grid(column=0, row=0, sticky="nsew")
        ttk.Label(frame, text=HEADING, font=self._bold).grid(column=0, row=0, sticky="w")
        ttk.Label(frame, text=TEXT).grid(column=0, row=1, sticky="w", pady=(12, 0))
        LinkLabel(frame, text=f"Rust の Drops のページ ({LINK})", link=LINK).grid(
            column=0, row=2, sticky="w"
        )
        self.checkbox = ttk.Checkbutton(
            frame, text=CHECKBOX, variable=self._understood, command=self._update_button
        )
        self.checkbox.grid(column=0, row=3, sticky="w", pady=(16, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(column=0, row=4, sticky="e", pady=(16, 0))
        self.start_button = ttk.Button(
            buttons, text="始める", command=self._accept, state="disabled"
        )
        self.start_button.grid(column=0, row=0)
        self.quit_button = ttk.Button(buttons, text="やめる", command=self.destroy)
        self.quit_button.grid(column=1, row=0, padx=(8, 0))

        self.update_idletasks()
        x = (self.winfo_screenwidth() - self.winfo_reqwidth()) // 2
        y = (self.winfo_screenheight() - self.winfo_reqheight()) // 3
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()
        self.checkbox.focus_force()

    def _set_style(self, dark: bool) -> None:
        # NOTE: these die together with the dummy root, so the main window isn't affected
        style = ttk.Style(self)
        default_font = nametofont("TkDefaultFont", self)
        self._bold = default_font.copy()
        self._bold.config(weight="bold")
        self._underlined = default_font.copy()
        self._underlined.config(underline=True)
        if not dark:
            style.configure("Link.TLabel", font=self._underlined, foreground="blue")
            return
        # same colors as in GUIManager.apply_theme
        bg, fg, surface, border, muted = "#1e1e1e", "#e6e6e6", "#252525", "#3c3c3c", "#b3b3b3"
        style.theme_use("clam")
        style.configure("Link.TLabel", font=self._underlined, foreground="#4ea3ff")
        style.configure(".", background=bg, foreground=fg, bordercolor=border, focuscolor=muted)
        style.configure("TButton", background=surface)
        style.map(
            "TButton",
            background=[("active", "#2a2a2a"), ("pressed", border)],
            foreground=[("disabled", "#777777")],
        )
        style.map("TCheckbutton", background=[("active", bg)])

    def _update_button(self) -> None:
        self.start_button.config(state="normal" if self._understood.get() else "disabled")

    def _accept(self) -> None:
        self.accepted = True
        self.destroy()


def confirm_risk(root: tk.Tk, settings: Settings) -> bool:
    """
    Shows the risks until they're accepted once. Returns False if the user decided to quit.
    """
    if settings.risk_accepted:
        return True
    window = ConsentWindow(root, dark=settings.dark_mode)
    root.wait_window(window)
    accepted = window.accepted
    # tkinter objects reference each other, so they'd stay around until the garbage collector runs.
    # It has to be now, as Tcl aborts the application if that ends up happening in another thread.
    del window
    gc.collect()
    if accepted:
        settings.risk_accepted = True
        settings.save()
    return accepted
