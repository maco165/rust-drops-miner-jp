"""
Runs the scripts for the source version from folders with awkward names. Nothing is installed:
the environment has a stand-in for pip, which only writes down how it was called.
"""
from __future__ import annotations

import sys
import json
import time
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ["plain", "with space (1)", "日本語 フォルダ", "a & md injected & rem", "a&b"]
RECORD = """
import sys, json
from pathlib import Path
with open(Path({root!r}, "calls.txt"), "a", encoding="utf8") as file:
    print(json.dumps([sys.argv[1:], sys.flags.ignore_environment]), file=file)
"""
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")


@pytest.fixture(params=FOLDERS)
def folder(request, tmp_path) -> Path:
    root = tmp_path / request.param
    scripts, packages = root / "env" / "Scripts", root / "env" / "Lib" / "site-packages"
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
    for name in ("python.exe", "pythonw.exe"):
        shutil.copy(environment / "Scripts" / name, scripts)
    for name in ("setup_env.bat", "run_dev.bat"):
        shutil.copy(ROOT / name, root)
    return root


def run(folder: Path, script: str, answer: str = '') -> int:
    return subprocess.run(
        ["cmd.exe", "/d", "/c", f".\\{script}"],
        cwd=folder, input=answer.encode(), capture_output=True, timeout=60,
    ).returncode


def calls(folder: Path) -> list:
    path = folder / "calls.txt"
    return [json.loads(line) for line in path.read_text("utf8").splitlines()] if path.exists() else []


def test_setup_checks_every_hash(folder):
    assert run(folder, "setup_env.bat") == 0
    assert [(args[0], args[-2:], "--require-hashes" in args) for args, _ in calls(folder)] == [
        ("install", ["-r", str(folder / "requirements" / "setup.lock.txt")], True),
        ("install", ["-r", str(folder / "requirements" / "app.lock.txt")], True),
    ]
    # building something would download the newest setuptools otherwise
    assert "--no-build-isolation" in calls(folder)[1][0]
    assert not list(folder.parent.rglob("injected"))


def test_start(folder):
    run(folder, "run_dev.bat", "n\r\n")
    # it starts separately, so there's nothing to wait for
    end = time.monotonic() + 20
    while not calls(folder) and time.monotonic() < end:
        time.sleep(0.1)
    # -E is set, and nothing else is passed
    assert calls(folder) == [[[], 1]]
    assert not list(folder.parent.rglob("injected"))
