"""Encrypted files: the records each source brings in, and each agent's own derived data.

Records are encrypted with Fernet (AES-128-CBC with HMAC-SHA256). The key is kept in
keys/, wrapped with Windows DPAPI, so it only opens for the same Windows user on the
same machine. Copying the data folder, or even the key file, to another account gives
an attacker ciphertext only.
"""
from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from cryptography.fernet import Fernet

from . import paths


# ---- Windows DPAPI -----------------------------------------------------------------
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):   # 0x1: no UI
        raise OSError("Windows couldn't protect or unlock the store key for this user")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def key() -> bytes:
    paths.KEYS.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        kf = paths.KEYS / "store.key.dpapi"
        if not kf.exists():
            kf.write_bytes(_dpapi(Fernet.generate_key(), protect=True))
        return _dpapi(kf.read_bytes(), protect=False)
    kf = paths.KEYS / "store.key"          # other systems: plain file in the user's folder
    if not kf.exists():
        kf.write_bytes(Fernet.generate_key())
        kf.chmod(0o600)
    return kf.read_bytes()


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = Fernet(key()).encrypt(json.dumps(data, default=str).encode("utf-8"))
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(blob)
    tmp.replace(path)


def read(path: Path):
    return json.loads(Fernet(key()).decrypt(path.read_bytes()))


class Store:
    """An agent's own encrypted state (for example, how it sorted your transactions) and its outbox."""

    def __init__(self, agent_id: str):
        self.agent_id = agent_id
        self.dir = paths.agent_data(agent_id)
        self.outbox = self.dir / "outbox"

    @property
    def file(self) -> Path:
        return self.dir / "state.enc"

    def exists(self) -> bool:
        return self.file.exists()

    def save(self, data: dict) -> None:
        write(self.file, data)

    def load(self) -> dict:
        return read(self.file) if self.file.exists() else {}

    def audit(self, event: dict) -> None:
        from . import audit
        audit.log(event.pop("event", "agent"), agent=self.agent_id, **event)
