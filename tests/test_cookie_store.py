"""
Checks how the login is saved. All of the values are made up.
"""
from __future__ import annotations

import sys
import json
import time
import pickle
import asyncio
import logging
from http.cookies import SimpleCookie
from pathlib import Path

import pytest
import aiohttp
from yarl import URL

import cookie_store
from cookie_store import load_cookies, save_cookies

if sys.platform == "win32":
    HEADER = cookie_store.HEADER
else:
    import secret_store
    HEADER = secret_store.HEADER

SITE = URL("https://www.twitch.tv")
VALUES = {"auth-token": "fake-token-abc", "persistent": "987654321", "unique_id": "fake-device-xyz"}

windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="files in use can be replaced on other systems"
)


@pytest.fixture(autouse=True)
def vault(monkeypatch) -> list[bytes]:
    """Stands in for the keychain, or for the keyring of the desktop."""
    keys: list[bytes] = []
    if sys.platform != "win32":
        monkeypatch.setattr(secret_store, "_key", None)
        monkeypatch.setattr(secret_store, "_read_key", lambda: keys[-1] if keys else None)
        monkeypatch.setattr(secret_store, "_save_key", keys.append)
    return keys


def break_encryption(monkeypatch, name: str, func) -> None:
    if sys.platform == "win32":
        monkeypatch.setattr(cookie_store.win32crypt, f"Crypt{name.title()}Data", func)
    else:
        monkeypatch.setattr(secret_store, name, func)


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "cookies.jar"


def run(func):
    # older versions of aiohttp can't create a jar without a running loop
    async def main():
        return func()

    return asyncio.run(main())


def make_jar() -> aiohttp.CookieJar:
    jar = aiohttp.CookieJar()
    # the first one comes from Twitch, and the client adds the other two
    response = SimpleCookie()
    response.load(
        f"unique_id={VALUES['unique_id']}; Domain=.twitch.tv; Path=/; Max-Age=1000; Secure"
    )
    jar.update_cookies(response, SITE)
    cookie = jar.filter_cookies(SITE)
    cookie["auth-token"] = VALUES["auth-token"]
    cookie["persistent"] = VALUES["persistent"]
    jar.update_cookies(cookie, SITE)
    return jar


def values(jar: aiohttp.CookieJar, url: URL = SITE) -> dict[str, str]:
    return {name: morsel.value for name, morsel in jar.filter_cookies(url).items()}


def load(path: Path) -> aiohttp.CookieJar:
    jar = aiohttp.CookieJar()
    load_cookies(jar, path)
    return jar


def assert_encrypted(path: Path) -> None:
    data = path.read_bytes()
    assert data.startswith(HEADER)
    for name, value in VALUES.items():
        assert name.encode() not in data
        assert value.encode() not in data
    # nothing else is left next to it
    assert list(path.parent.iterdir()) == [path]


def test_round_trip(path):
    def check():
        save_cookies(make_jar(), path)
        assert values(load(path)) == VALUES
        # and again, because it's saved each time the application closes
        save_cookies(load(path), path)
        assert values(load(path)) == VALUES

    run(check)


def test_file_has_no_plain_values(path):
    run(lambda: save_cookies(make_jar(), path))
    assert_encrypted(path)


def test_plain_values_never_reach_the_disk(path, monkeypatch):
    written: list[bytes] = []
    # everything has to go through here before it replaces the file
    monkeypatch.setattr(cookie_store.os, "fsync", lambda fd: written.append(
        path.with_name("cookies.jar.new").read_bytes()
    ))
    monkeypatch.setattr(aiohttp.CookieJar, "save", lambda *args: pytest.fail("saved by aiohttp"))
    run(lambda: save_cookies(make_jar(), path))
    assert len(written) == 1
    assert not [value for value in VALUES.values() if value.encode() in written[0]]


def test_scope_and_expiration_are_kept(path):
    def check():
        jar = aiohttp.CookieJar()
        response = SimpleCookie()
        response.load("everywhere=1; Domain=twitch.tv; Path=/; Max-Age=1000")
        response.load("here=2; Path=/some/path; Max-Age=2")
        jar.update_cookies(response, SITE)
        save_cookies(jar, path)
        loaded = load(path)
        assert values(loaded, SITE / "some/path") == {"everywhere": "1", "here": "2"}
        assert values(loaded) == {"everywhere": "1"}
        for host in ("other.twitch.tv", "sub.www.twitch.tv"):
            assert values(loaded, URL(f"https://{host}/some/path")) == {"everywhere": "1"}
        # the time left can't start over with each load
        time.sleep(2.1)
        assert values(load(path), SITE / "some/path") == {"everywhere": "1"}

    run(check)


@pytest.mark.parametrize("kind", ["current", "pickle"])
def test_plain_file_is_encrypted_after_loading(path, kind):
    def check():
        jar = make_jar()
        if kind == "current":
            jar.save(path)
        else:
            # what older versions of aiohttp save
            path.write_bytes(pickle.dumps(jar._cookies, pickle.HIGHEST_PROTOCOL))
        assert VALUES["auth-token"].encode() in path.read_bytes()
        assert values(load(path)) == VALUES
        assert_encrypted(path)
        assert values(load(path)) == VALUES

    run(check)


def test_plain_file_does_not_stay_when_it_can_not_be_encrypted(path, monkeypatch, caplog):
    def fail(*args):
        raise OSError(VALUES["auth-token"])

    def check():
        make_jar().save(path)
        break_encryption(monkeypatch, "protect", fail)
        # the login still works until the application ends
        jar = load(path)
        assert values(jar) == VALUES
        assert not list(path.parent.iterdir())
        save_cookies(jar, path)
        assert not list(path.parent.iterdir())

    run(check)
    assert ["消しました" in record.message for record in caplog.records] == [True, False]
    assert VALUES["auth-token"] not in caplog.text


@pytest.mark.parametrize("broken", ["replace", "unlink"])
def test_tells_when_a_plain_file_stays(path, monkeypatch, caplog, broken):
    def fail(*args, **kwargs):
        raise PermissionError

    def check():
        make_jar().save(path)
        monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
        if broken == "unlink":
            break_encryption(monkeypatch, "protect", fail)
        with monkeypatch.context() as context:
            context.setattr(Path, broken, fail)
            assert values(load(path)) == VALUES
        assert path.exists()

    run(check)
    record, = caplog.records
    assert "残っています" in record.message


def test_failed_save_keeps_the_previous_file(path, monkeypatch):
    def fail(*args):
        raise PermissionError

    run(lambda: save_cookies(make_jar(), path))
    before = path.read_bytes()
    monkeypatch.setattr(Path, "replace", fail)
    monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
    run(lambda: save_cookies(make_jar(), path))
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def damage(data: bytes) -> bytes:
    # stands in for the key of another user too, as both make the decryption fail
    middle = len(data) // 2
    return data[:middle] + bytes([data[middle] ^ 0xFF]) + data[middle + 1:]


@pytest.mark.parametrize("change", [
    damage,
    lambda data: data[:len(data) // 2],
    lambda data: HEADER,
    lambda data: b"",
    lambda data: b"\x00garbage" * 20,
    lambda data: json.dumps([VALUES]).encode(),
], ids=["damaged", "cut", "header_only", "empty", "garbage", "wrong_json"])
def test_unreadable_file_means_logged_out(path, change, caplog):
    def check():
        save_cookies(make_jar(), path)
        path.write_bytes(change(path.read_bytes()))
        jar = make_jar()
        load_cookies(jar, path)
        assert values(jar) == {}
        assert len(list(jar)) == 0

    with caplog.at_level(logging.WARNING, "TwitchDrops"):
        run(check)
    records = [r for r in caplog.records if r.name == "TwitchDrops"]
    assert len(records) == 1
    assert "\n" not in records[0].getMessage()
    assert not [value for value in VALUES.values() if value in caplog.text]


@windows_only
def test_file_in_use_does_not_stop_the_application(path, monkeypatch, caplog):
    monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
    run(lambda: save_cookies(make_jar(), path))
    before = path.read_bytes()
    with path.open("rb"):  # what an antivirus does
        run(lambda: save_cookies(make_jar(), path))
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]
    assert "保存できませんでした" in caplog.text
    assert not any(value in caplog.text for value in VALUES.values())


def test_file_in_use_for_a_moment(path, monkeypatch):
    monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
    calls = {"replace": 0, "read_bytes": 0}

    def fail_twice(name):
        original = getattr(Path, name)

        def wrapper(*args):
            calls[name] += 1
            if calls[name] <= 2:
                raise PermissionError(13, "in use")
            return original(*args)

        monkeypatch.setattr(Path, name, wrapper)

    fail_twice("replace")
    fail_twice("read_bytes")
    run(lambda: save_cookies(make_jar(), path))
    assert run(lambda: values(load(path))) == VALUES


@pytest.mark.parametrize("reason", ["in use", "from another PC"])
def test_unreadable_login_is_not_overwritten(path, monkeypatch, reason):
    monkeypatch.setattr(cookie_store, "ATTEMPT_DELAY", 0)
    run(lambda: save_cookies(make_jar(), path))
    before = path.read_bytes()

    def open_and_close(login: bool):
        with monkeypatch.context() as patch:
            def fail(*args):
                raise PermissionError

            if reason == "in use":
                patch.setattr(Path, "read_bytes", fail)
            else:
                break_encryption(patch, "unprotect", fail)
            jar = load(path)
        assert not values(jar)
        # the client always has something from Twitch, even without a login
        jar.update_cookies(SimpleCookie("unique_id=new-device"), SITE)
        if login:
            jar.update_cookies(SimpleCookie("auth-token=new-token"), SITE)
        save_cookies(jar, path)

    run(lambda: open_and_close(login=False))
    assert path.read_bytes() == before
    # a new login does replace it
    run(lambda: open_and_close(login=True))
    assert run(lambda: values(load(path)))["auth-token"] == "new-token"


def test_very_late_expiration(path):
    def main():
        jar = make_jar()
        jar.update_cookies(SimpleCookie("late=x; Expires=Fri, 31 Dec 9999 23:59:59 GMT"), SITE)
        save_cookies(jar, path)
        return values(load(path))

    assert run(main) == {**VALUES, "late": "x"}
