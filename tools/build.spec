# -*- mode: python ; coding: utf-8 -*-
from __future__ import annotations

import sys
import fnmatch
from pathlib import Path
from collections import abc
from traceback import format_exc
from typing import TypeAlias, TYPE_CHECKING

# PyInstaller defines the first one
ROOT = Path(SPECPATH).resolve().parent  # type: ignore[name-defined]  # noqa: F821
CODE_PATHS = [str(ROOT / name) for name in ("app", "jp")]
sys.path[:0] = CODE_PATHS

from unix import APP_ID
from version import JP_VERSION
from constants import DEFAULT_LANG

if TYPE_CHECKING:
    from PyInstaller.building.splash import Splash
    from PyInstaller.building.build_main import Analysis
    from PyInstaller.building.datastruct import _TOCTuple
    from PyInstaller.building.api import PYZ, EXE, COLLECT, BUNDLE


PYZTypeCOLLECT: TypeAlias = "abc.Iterable[_TOCTuple] | PYZ"
PYZTypeEXE: TypeAlias = "abc.Iterable[_TOCTuple] | PYZ | Splash"


# Simple configuration
upx: bool = False  # Use UPX compression (reduces file size, may increase AV detections)
console: bool = False  # True if you'd want to add a console window (useful for debugging)
one_dir: bool = True  # True for one-dir, False for one-file
optimize: int | None = None  # -1/None/0=none, 1=remove asserts, 2=also remove docstrings
app_name: str = "Rust Drops Miner JP"


# (source_path, dest_path, required)
to_add: list[tuple[Path, str, bool]] = [
    # icon files
    (ROOT / "app" / "icons" / "pickaxe.ico", "./icons", True),
    (ROOT / "app" / "icons" / "active.ico", "./icons", True),
    (ROOT / "app" / "icons" / "idle.ico", "./icons", True),
    (ROOT / "app" / "icons" / "error.ico", "./icons", True),
    (ROOT / "app" / "icons" / "maint.ico", "./icons", True),
]
for lang_filepath in ROOT.joinpath("app", "lang").glob("*.json"):
    if lang_filepath.stem != DEFAULT_LANG:
        to_add.append((lang_filepath, "lang", True))

# Ensure the required to-be-added data exists
datas: list[tuple[Path, str]] = []
for source_path, dest_path, required in to_add:
    if source_path.exists():
        datas.append((source_path, dest_path))
    elif required:
        raise FileNotFoundError(str(source_path))

hiddenimports: list[str] = [
    "PIL._tkinter_finder",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=CODE_PATHS,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=[
        # only for typing in a console, and it'd bring a GPL library along on Linux
        "readline",
        # for drawing texts with Pillow, which nothing in here does - it'd bring its own libraries for fonts along
        "PIL._imagingft",
    ],
)

# Exclude unneeded Linux libraries (supports globbing)
excluded_binaries = [
    "libicudata.so.*",
    "libicuuc.so.*",
]
a.binaries = [
    b for b in a.binaries
    if not any(fnmatch.fnmatch(b[0], pattern) for pattern in excluded_binaries)
]
if one_dir:
    exe_args: PYZTypeEXE = tuple()
    collect_args: PYZTypeCOLLECT = (a.datas, a.binaries)
else:
    exe_args = (a.datas, a.binaries)
    collect_args = tuple()

pyz = PYZ(a.pure)
try:
    exe = EXE(
        pyz,
        a.scripts,
        *exe_args,
        upx=upx,
        debug=False,
        name=app_name,
        console=console,
        optimize=optimize,
        exclude_binaries=one_dir,
        icon=str(ROOT / "app" / "icons" / "pickaxe.ico"),
    )
except PermissionError as exc:
    exc_text: str = format_exc()
    if any(t in exc_text for t in ("os.remove", "os.unlink")):
        raise PermissionError("Ensure the executable isn't running when rebuilding.") from exc
    raise
if one_dir:
    coll = COLLECT(
        exe,
        *collect_args,
        upx=upx,
        name=app_name,
    )

# macOS bundle support
if sys.platform == "darwin":
    source = coll if one_dir else exe
    app = BUNDLE(
        source,
        name=f'{app_name}.app',
        icon=str(ROOT / "app" / "icons" / "pickaxe.ico"),
        bundle_identifier=APP_ID,
        version=JP_VERSION,
    )
