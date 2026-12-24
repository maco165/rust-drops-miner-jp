"""
Checks how the login is encrypted on macOS and Linux. The values are made up.
"""
from __future__ import annotations

import os
import sys
import asyncio
import subprocess
from http.cookies import SimpleCookie
from pathlib import Path

import aiohttp
import pytest
from yarl import URL

if sys.platform == "win32":
    pytest.skip("Windows has its own way", allow_module_level=True)

import cookie_store
import secret_store

SECRET = "fake-token-abc"
# asks the real one, in a separate process each time
REAL = """
import sys, secret_store
if sys.platform == "darwin":
    secret_store._ITEM[secret_store.Security.kSecAttrService] = "test-only"
else:
    secret_store._ATTRIBUTES = {"application": "test-only"}
data = sys.stdin.buffer.read()
sys.stdout.buffer.write(getattr(secret_store, sys.argv[1])(data))
"""


@pytest.fixture(autouse=True)
def forget_key(monkeypatch):
    monkeypatch.setattr(secret_store, "_key", None)


def save_and_load(path: Path) -> dict[str, str]:
    async def main():
        jar = aiohttp.CookieJar()
        jar.update_cookies(SimpleCookie(f"auth-token={SECRET}"), URL("https://www.twitch.tv"))
        cookie_store.save_cookies(jar, path)
        loaded = aiohttp.CookieJar()
        if path.exists():
            cookie_store.load_cookies(loaded, path)
        return {morsel.key: morsel.value for morsel in loaded}

    return asyncio.run(main())


def test_nothing_is_saved_without_a_keyring(tmp_path, monkeypatch, caplog):
    def fail():
        raise RuntimeError(f"no keyring, and here's the {SECRET}")

    monkeypatch.setattr(secret_store, "_read_key", fail)
    assert save_and_load(tmp_path / "cookies.jar") == {}
    # not even in a different form
    assert not list(tmp_path.iterdir())
    assert "保存できませんでした" in caplog.text and SECRET not in caplog.text


def test_nothing_is_saved_if_the_key_can_not_be(tmp_path, monkeypatch):
    def fail(key):
        raise PermissionError

    monkeypatch.setattr(secret_store, "_read_key", lambda: None)
    monkeypatch.setattr(secret_store, "_save_key", fail)
    assert save_and_load(tmp_path / "cookies.jar") == {}
    assert not list(tmp_path.iterdir())
    # the next try has to begin from the start too
    assert secret_store._key is None


def test_key_is_made_once(tmp_path, monkeypatch):
    keys: list[bytes] = []
    monkeypatch.setattr(secret_store, "_read_key", lambda: keys[-1] if keys else None)
    monkeypatch.setattr(secret_store, "_save_key", keys.append)
    for _ in range(3):
        monkeypatch.setattr(secret_store, "_key", None)
        assert save_and_load(tmp_path / "cookies.jar") == {"auth-token": SECRET}
    assert len(keys) == 1
    # the file is useless without it
    assert keys[0] not in tmp_path.joinpath("cookies.jar").read_bytes()
    monkeypatch.setattr(secret_store, "_key", None)
    keys.clear()
    with pytest.raises(LookupError):
        secret_store.unprotect(tmp_path.joinpath("cookies.jar").read_bytes())


@pytest.mark.skipif(
    not os.environ.get("TEST_REAL_KEYRING"), reason="only where a keyring was made for the tests"
)
def test_real_keyring():
    def run(name: str, data: bytes) -> bytes:
        return subprocess.run(
            [sys.executable, "-c", REAL, name], input=data, capture_output=True, check=True,
            cwd=Path(secret_store.__file__).parent, timeout=60,
        ).stdout

    first, second = run("protect", SECRET.encode()), run("protect", SECRET.encode())
    assert first.startswith(secret_store.HEADER) and SECRET.encode() not in first
    assert first != second
    assert run("unprotect", first) == run("unprotect", second) == SECRET.encode()
