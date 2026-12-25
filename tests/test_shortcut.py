"""
Checks the icon for the desktop. Nothing is ever put on the real one.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("it's only there on Windows", allow_module_level=True)

import win32com.client

import shortcut


def read(path: Path) -> tuple[Path, Path]:
    link = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
    return Path(link.TargetPath), Path(link.WorkingDirectory)


def test_icon(tmp_path):
    folder = tmp_path / "新しいフォルダー (3)"
    folder.mkdir()
    targets = [folder / name / "Rust Drops Miner JP.exe" for name in ("古い", "新しい")]
    for target in targets:
        target.parent.mkdir()
        target.touch()
        path = shortcut.create(target, folder)
        # there's only one of them, and it's for the version that has created it last
        assert list(folder.glob("*.lnk")) == [path] and read(path) == (target, target.parent)
    # the main version has another name
    assert path.name == "Rust Drops Miner JP (Kick).lnk"
    with pytest.raises(OSError):
        shortcut.create(targets[0], folder / "missing")


def test_desktop_is_found():
    assert shortcut.find_desktop().is_dir()
    # the source version isn't started with a click
    assert not shortcut.AVAILABLE
