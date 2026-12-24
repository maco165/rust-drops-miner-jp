"""
Encrypts the login on macOS and Linux, because these don't have anything like DPAPI of Windows.
The key is never written to a file. It's in the keychain on macOS, and on Linux in the keyring
of the desktop (GNOME Keyring, KDE Wallet, KeePassXC and others).

If there's no such place, everything in here raises an exception. That's on purpose: the caller
has to go on without saving, instead of saving something that others can read.
"""
from __future__ import annotations

import sys

from cryptography.fernet import Fernet

from unix import APP_ID, APP_NAME


# tells the encrypted files apart from the ones saved by aiohttp
HEADER = b"RustDropsMinerJP-KEYRING-1\n"
LABEL = f"{APP_NAME} (ログイン情報の鍵)"
# how long to wait for the user to unlock the keyring
UNLOCK_TIMEOUT = 120  # seconds

_key: bytes | None = None


if sys.platform == "darwin":
    import Security

    _ITEM = {
        Security.kSecClass: Security.kSecClassGenericPassword,
        Security.kSecAttrService: APP_ID,
        Security.kSecAttrAccount: "cookies.jar",
    }

    def _read_key() -> bytes | None:
        status, data = Security.SecItemCopyMatching(
            {**_ITEM, Security.kSecReturnData: True}, None
        )
        if status == Security.errSecItemNotFound:
            return None
        elif status != Security.errSecSuccess:
            raise OSError(f"Keychain error {status}")
        return bytes(data)

    def _save_key(key: bytes) -> None:
        status, _ = Security.SecItemAdd({
            **_ITEM,
            Security.kSecAttrLabel: LABEL,
            Security.kSecValueData: key,
            # not a part of backups that can be restored on another Mac, and never synchronized
            Security.kSecAttrAccessible: Security.kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
        }, None)
        if status != Security.errSecSuccess:
            raise OSError(f"Keychain error {status}")

elif sys.platform != "win32":
    from contextlib import closing

    import secretstorage

    _ATTRIBUTES = {"application": APP_ID}

    def _unlock(target: secretstorage.Collection | secretstorage.Item) -> None:
        # returns True if the user has closed the window that asks for the password
        if target.is_locked() and target.unlock(timeout=UNLOCK_TIMEOUT):
            raise PermissionError("The keyring is locked")

    def _read_key() -> bytes | None:
        with closing(secretstorage.dbus_init()) as connection:
            collection = secretstorage.get_default_collection(connection)
            _unlock(collection)
            for item in collection.search_items(_ATTRIBUTES):
                _unlock(item)
                return item.get_secret()
        return None

    def _save_key(key: bytes) -> None:
        with closing(secretstorage.dbus_init()) as connection:
            collection = secretstorage.get_default_collection(connection)
            _unlock(collection)
            collection.create_item(LABEL, _ATTRIBUTES, key, replace=True)


def _load_key() -> bytes | None:
    global _key
    if _key is None:
        _key = _read_key()
    return _key


def protect(data: bytes) -> bytes:
    global _key
    if (key := _load_key()) is None:
        key = Fernet.generate_key()
        _save_key(key)
        # remember it only after it's saved, or the file couldn't be read ever again
        _key = key
    return HEADER + Fernet(key).encrypt(data)


def unprotect(data: bytes) -> bytes:
    if (key := _load_key()) is None:
        raise LookupError("The key isn't on this computer")
    return Fernet(key).decrypt(data[len(HEADER):])
