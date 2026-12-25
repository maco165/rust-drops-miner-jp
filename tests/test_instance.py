"""
Checks what happens when the application is started again while it's running.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("it's only there on Windows", allow_module_level=True)

import win32con
import win32gui

import instance


def test_every_folder_has_its_own_message(monkeypatch):
    messages = []
    for folder in (r"C:\miner", r"c:\Miner", r"C:\other"):
        monkeypatch.setattr(instance, "WORKING_DIR", Path(folder))
        messages.append(instance.get_message())
    assert messages[0] == messages[1] != messages[2]
    # that's the range that Windows uses for these
    assert all(0xC000 <= message <= 0xFFFF for message in messages)


def test_the_other_one_is_told(monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr(win32gui, "PostMessage", lambda *args: sent.append(args))
    instance.show_running()
    assert sent == [(win32con.HWND_BROADCAST, instance.get_message(), 0, 0)]

    def fail(*args):
        raise win32gui.error(5, "PostMessage", "no")

    monkeypatch.setattr(win32gui, "PostMessage", fail)
    instance.show_running()
