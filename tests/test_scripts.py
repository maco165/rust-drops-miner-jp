"""
Runs the scripts for the source version from folders with awkward names. Nothing is installed:
the environment has a stand-in for pip, which only writes down how it was called.
"""
from __future__ import annotations

import os
import sys
import json
import time
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ["plain", "with space (1)", "日本語 フォルダ", "a & md injected & rem", "a&b"]
WINDOWS = sys.platform == "win32"
if WINDOWS:
    SETUP, START = "setup_env.bat", "run_dev.bat"
else:
    SETUP, START = "setup_env.sh", "run_dev.sh"
    FOLDERS.append("it's \"$HOME\" $(mkdir injected) `mkdir injected`")
RECORD = """
import sys, json
from pathlib import Path
with open(Path({root!r}, "calls.txt"), "a", encoding="utf8") as file:
    print(json.dumps([sys.argv[1:], sys.flags.ignore_environment]), file=file)
sys.exit(Path({root!r}, "fail").exists())
"""


@pytest.fixture(params=FOLDERS)
def folder(request, tmp_path) -> Path:
    root = tmp_path / request.param
    if WINDOWS:
        scripts, packages = root / "env" / "Scripts", root / "env" / "Lib" / "site-packages"
    else:
        version = f"python{sys.version_info.major}.{sys.version_info.minor}"
        scripts, packages = root / "env" / "bin", root / "env" / "lib" / version / "site-packages"
    scripts.mkdir(parents=True)
    packages.joinpath("pip").mkdir(parents=True)
    record = RECORD.format(root=str(root))
    packages.joinpath("pip", "__init__.py").touch()
    packages.joinpath("pip", "__main__.py").write_text(record, encoding="utf8")
    root.joinpath("main.py").write_text(record, encoding="utf8")
    environment = Path(sys.prefix)
    if not environment.joinpath("pyvenv.cfg").exists():
        pytest.skip("needs a virtual environment")
    shutil.copy(environment / "pyvenv.cfg", root / "env")
    if WINDOWS:
        for name in ("python.exe", "pythonw.exe"):
            shutil.copy(environment / "Scripts" / name, scripts)
    else:
        scripts.joinpath("python").symlink_to(Path(sys.executable).resolve())
    for name in (SETUP, START):
        shutil.copy(ROOT / name, root)
    return root


def run(folder: Path, script: str, answer: str = '') -> int:
    command = ["cmd.exe", "/d", "/c", f".\\{script}"] if WINDOWS else [f"./{script}"]
    return subprocess.run(
        command, cwd=folder, input=answer.encode(), capture_output=True, timeout=60,
    ).returncode


def calls(folder: Path) -> list:
    path = folder / "calls.txt"
    return [json.loads(line) for line in path.read_text("utf8").splitlines()] if path.exists() else []


def test_setup_checks_every_hash(folder):
    assert run(folder, SETUP) == 0
    assert [(args[0], args[-2:], "--require-hashes" in args) for args, _ in calls(folder)] == [
        ("install", ["-r", str(folder / "requirements" / "setup.lock.txt")], True),
        ("install", ["-r", str(folder / "requirements" / "app.lock.txt")], True),
    ]
    # building something would download the newest setuptools otherwise
    assert "--no-build-isolation" in calls(folder)[1][0]
    assert not list(folder.parent.rglob("injected"))


@pytest.mark.parametrize("folder", FOLDERS[1:2], indirect=True)
def test_setup_stops_when_a_hash_is_wrong(folder):
    (folder / "fail").touch()
    assert run(folder, SETUP) == 1
    # the second list isn't even tried
    assert len(calls(folder)) == 1


def test_start(folder):
    run(folder, START, "n\r\n")
    # it starts separately, so there's nothing to wait for
    end = time.monotonic() + 20
    while not calls(folder) and time.monotonic() < end:
        time.sleep(0.1)
    # -E is set, and nothing else is passed
    assert calls(folder) == [[[], 1]]
    assert not list(folder.parent.rglob("injected"))


@pytest.mark.skipif(WINDOWS, reason="the ones for Windows need the real PyInstaller")
@pytest.mark.parametrize("problem", [None, "uncommitted", "build", "license"])
def test_packing_stops_at_the_first_problem(tmp_path, problem):
    root = tmp_path / "it's (1)"
    for name in ("tools", "env/bin"):
        root.joinpath(name).mkdir(parents=True)
    for name in ("pack.sh", "build.sh"):
        shutil.copy(ROOT / "tools" / name, root / "tools")
    root.joinpath("env", "bin", "pyinstaller").touch()
    python = root / "env" / "bin" / "python"
    python.write_text(f"""#!/bin/sh
echo "$*" >> calls.txt
case "$*" in
    *--check) [ "{problem}" != uncommitted ];;
    *PyInstaller*) [ "{problem}" != build ];;
    *) [ "{problem}" != license ];;
esac
""")
    python.chmod(0o755)
    # it finds the folder on its own
    status = subprocess.run(
        [str(root / "tools" / "pack.sh"), "--nopause"], cwd=tmp_path, capture_output=True, timeout=60
    ).returncode
    assert (status == 0) == (problem is None)
    done = len((root / "calls.txt").read_text().splitlines())
    assert done == {"uncommitted": 1, "build": 2}.get(problem, 3)
