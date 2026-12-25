"""
Checks that the risks have to be accepted once, before anything else starts.
"""
from __future__ import annotations

import os
import sys
import json
import tkinter as tk
from types import SimpleNamespace

import pytest

import gui
import consent
import shortcut
import settings as settings_module
from settings import Settings

pytestmark = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", path)
    return path


# NOTE: starting Tk sometimes fails under pytest on Windows, so it's done only once here
@pytest.fixture(scope="module")
def root():
    # same as the dummy window in main.py
    root = tk.Tk()
    root.overrideredirect(True)
    root.withdraw()
    root.update()
    yield root
    root.destroy()


def load_settings() -> Settings:
    return Settings(SimpleNamespace())


def confirm(root, settings, action) -> bool:
    """Shows the window, and calls the action with it as soon as it's open."""
    errors: list[BaseException] = []

    def act():
        window, = (w for w in root.winfo_children() if isinstance(w, consent.ConsentWindow))
        try:
            window.update()
            action(window)
        except BaseException as exc:
            errors.append(exc)
        finally:
            # never leave the test waiting
            if window.winfo_exists():
                window.destroy()

    root.after(50, act)
    result = consent.confirm_risk(root, settings)
    if errors:
        raise errors[0]
    return result


@pytest.fixture(autouse=True)
def icons(monkeypatch) -> list[str]:
    """Nothing is put on the real desktop."""
    created: list[str] = []
    monkeypatch.setattr(shortcut, "create", lambda: created.append("icon"))
    return created


def accept(window) -> None:
    window.checkbox.invoke()
    window.start_button.invoke()


@pytest.mark.parametrize("dark", [False, True])
def test_start_needs_the_checkbox(path, root, dark):
    def action(window):
        assert window.winfo_viewable()
        assert window.title() == "始める前に読んでください"
        assert window.start_button.instate(["disabled"])
        # a disabled button ignores this
        window.start_button.invoke()
        assert window.winfo_exists() and not window.accepted
        window.checkbox.invoke()
        assert window.start_button.instate(["!disabled"])
        window.checkbox.invoke()
        assert window.start_button.instate(["disabled"])

    settings = load_settings()
    settings.dark_mode = dark
    assert not confirm(root, settings, action)


def test_accepting_is_saved_and_asked_only_once(path, root, monkeypatch):
    assert confirm(root, load_settings(), accept)
    assert json.loads(path.read_text(encoding="utf8"))["risk_accepted"] is True
    monkeypatch.setattr(consent, "ConsentWindow", lambda *a, **kw: pytest.fail("asked again"))
    assert consent.confirm_risk(root, load_settings())


@pytest.mark.parametrize("close", [
    lambda window: window.quit_button.invoke(),
    # what the X button of the window does
    lambda window: window.tk.call(*window.tk.splitlist(window.protocol("WM_DELETE_WINDOW"))),
], ids=["button", "x"])
def test_quitting_saves_nothing(path, root, close):
    def action(window):
        window.checkbox.invoke()
        close(window)
        assert not window.winfo_exists()

    settings = load_settings()
    assert not confirm(root, settings, action)
    assert not settings.risk_accepted
    assert not path.exists()


def test_icon_for_the_desktop(path, root, monkeypatch, icons, caplog):
    def refuse(window):
        assert window.icon_checkbox.winfo_ismapped() and window.icon_checkbox.instate(["selected"])
        window.quit_button.invoke()

    def without(window):
        window.icon_checkbox.invoke()
        accept(window)

    # there's nothing to click on in the source version
    assert not shortcut.AVAILABLE
    assert confirm(root, load_settings(), lambda window: (
        accept(window) if not window.icon_checkbox.winfo_ismapped() else pytest.fail("shown")
    ))
    path.unlink()
    monkeypatch.setattr(shortcut, "AVAILABLE", True)
    assert not confirm(root, load_settings(), refuse)
    assert confirm(root, load_settings(), without)
    assert not icons
    path.unlink()
    assert confirm(root, load_settings(), accept)
    assert icons == ["icon"]
    # it's not worth stopping for that
    path.unlink()

    def fail():
        raise PermissionError

    monkeypatch.setattr(shortcut, "create", fail)
    assert confirm(root, load_settings(), accept) and "PermissionError" in caplog.text


def test_link_opens_the_drops_page(path, root, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(gui, "webopen", opened.append)

    def action(window):
        frame, = (w for w in window.winfo_children() if w.winfo_class() == "TFrame")
        link, = (w for w in frame.winfo_children() if isinstance(w, gui.LinkLabel))
        link.event_generate("<ButtonRelease-1>")

    confirm(root, load_settings(), action)
    assert opened == ["https://twitch.facepunch.com/"]
