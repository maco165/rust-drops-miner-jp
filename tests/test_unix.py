"""
Checks what's different on macOS and Linux. Most of it can be tried on any system.
"""
from __future__ import annotations

import os
import sys
import stat
import plistlib
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import gui
import logs
import unix


@pytest.fixture
def umask():
    before = os.umask(0o022)
    os.umask(before)
    yield
    os.umask(before)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows doesn't have these permissions")
def test_files_are_private(tmp_path, umask):
    unix.prepare()
    folder = tmp_path / "logs"
    folder.mkdir()
    folder.joinpath("a.log").write_text("x")
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(folder.joinpath("a.log").stat().st_mode) == 0o600


@pytest.mark.parametrize("original", [None, "/opt/lib"])
def test_other_programs_get_their_own_libraries(monkeypatch, umask, original):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "_MEIPASS", "/app/_internal", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/app/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    if original is not None:
        monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", original)
    unix.prepare()
    assert os.environ.get("LD_LIBRARY_PATH") == original
    assert "LD_LIBRARY_PATH_ORIG" not in os.environ


@pytest.mark.parametrize("system, command", [("linux", "xdg-open"), ("darwin", "open")])
def test_opening_a_folder(monkeypatch, tmp_path, system, command):
    started = MagicMock()
    monkeypatch.setattr(unix.subprocess, "Popen", started)
    monkeypatch.setattr(sys, "platform", system)
    unix.open_folder(tmp_path)
    assert started.call_args.args == ([command, str(tmp_path)],)


def ask_constants(code: str, *names: str, **variables: str) -> list[str]:
    """These are set while importing, so it takes another process to see them change."""
    lines = ["import sys", code, "import unix", "unix.prepare()", "import constants"]
    lines.extend(f"print(constants.{name})" for name in names)
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-c", '\n'.join(lines)],
        env={**os.environ, **variables}, check=True, capture_output=True, encoding="utf8",
    ).stdout.splitlines()


def test_files_of_the_mac_application_survive_an_update(tmp_path):
    # an update replaces the entire .app folder
    application = tmp_path / "Applications" / "Rust Drops Miner JP.app" / "Contents"
    code = (
        "from pathlib import Path; sys.platform = 'darwin'\n"
        f"sys._MEIPASS = {str(application / 'Frameworks')!r}\n"
        f"sys.executable = {str(application / 'MacOS' / 'Rust Drops Miner JP')!r}\n"
        f"Path.home = lambda: Path({str(tmp_path)!r})"
    )
    names = "COOKIES_PATH", "SETTINGS_PATH", "LOGS_PATH", "CACHE_PATH", "LOCK_PATH"
    folder = tmp_path / "Library" / "Application Support" / "Rust Drops Miner JP"
    assert {Path(path).parent for path in ask_constants(code, *names)} == {folder}
    assert folder.is_dir()
    # these are a part of the application
    assert ask_constants(code, "LANG_PATH") == [str(application / "Frameworks" / "lang")]


@pytest.mark.parametrize("packaged", [False, True])
def test_started_from_the_appimage_of_another_program(tmp_path, packaged):
    other = tmp_path / "editor.AppImage"
    other.touch()
    main = tmp_path / "miner" / "main.py"
    code = f"sys.platform = 'linux'; sys.argv = [{str(main)!r}]\nimport os; os.umask = int"
    if packaged:
        code += f"\nsys.executable = {str(main)!r}; sys._MEIPASS = {str(main.with_name('_internal'))!r}"
    cookies, lang = ask_constants(code, "COOKIES_PATH", "LANG_PATH", APPIMAGE=str(other))
    assert Path(cookies) == main.with_name("cookies.jar")
    # it isn't next to main.py
    expected = main.with_name("_internal") if packaged else Path(unix.__file__).parents[1] / "app"
    assert Path(lang) == expected / "lang"


@pytest.mark.parametrize("text, masked", [
    ("/home/taro/app/main.py", "/home/***/app/main.py"),
    ('File "/Users/taro/app/main.py", line 1', 'File "/Users/***/app/main.py", line 1'),
    ("/mnt/c/Users/taro/app", "/mnt/c/Users/***/app"),
    ("file:///home/taro/app", "file:///home/***/app"),
    # external drives
    ("/media/taro/USB/app", "/media/***/USB/app"),
    ("/run/media/taro/USB/app", "/run/media/***/USB/app"),
    ("https://example.com/media/taro", "https://example.com/media/taro"),
    ("https://example.com/home/taro", "https://example.com/home/taro"),
])
def test_user_name_in_a_path_is_masked(text, masked):
    assert logs.mask(text) == masked


@pytest.mark.parametrize("system", ["linux", "darwin"])
def test_autostart(monkeypatch, tmp_path, system):
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    tab = gui.SettingsPanel.__new__(gui.SettingsPanel)
    tab._settings = SimpleNamespace(logging_level=40, autostart_tray=False)
    tab._vars = {"tray": MagicMock(get=lambda: 0), "autostart": MagicMock(get=lambda: 1)}
    assert not tab._query_autostart()
    # the folder doesn't have to exist
    tab.update_autostart()
    assert tab._query_autostart()
    file, = [path for path in tmp_path.rglob("*") if path.is_file()]
    if system == "darwin":
        data = plistlib.loads(file.read_bytes())
        assert file.stem == data["Label"] == unix.APP_ID
        python, *arguments = data["ProgramArguments"]
    else:
        command = file.read_text(encoding="utf8").partition("Exec=sh -c '")[2]
        python, _, arguments = command.strip('"').partition('" ')
    assert Path(python).name == "python" and "-E" in arguments
    tab._vars["autostart"].get = lambda: 0
    tab.update_autostart()
    assert not file.exists()
