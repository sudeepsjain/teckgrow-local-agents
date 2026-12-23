"""Each agent's records, encrypted on disk, plus an append-only audit log.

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


def _key() -> bytes:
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


class Store:
    def __init__(self, agent_id: str):
        self.agent_id = agent_id
        self.dir = paths.agent_data(agent_id)
        self.vault = self.dir / "vault"
        self.outbox = self.vault / "outbox"
        self.inbox = self.dir / "inbox"

    @property
    def file(self) -> Path:
        return self.vault / "store.enc"

    def exists(self) -> bool:
        return self.file.exists()

    def save(self, data: dict) -> None:
        blob = Fernet(_key()).encrypt(json.dumps(data, default=str).encode("utf-8"))
        tmp = self.file.with_suffix(".tmp")
        tmp.write_bytes(blob)
        tmp.replace(self.file)

    def load(self) -> dict:
        if not self.file.exists():
            raise FileNotFoundError("No data yet: add files to the agent's inbox and read them first.")
        return json.loads(Fernet(_key()).decrypt(self.file.read_bytes()))

    def audit(self, event: dict) -> None:
        with (self.vault / "audit.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **event}, default=str) + "\n")

    def audit_tail(self, n: int = 50) -> list[dict]:
        p = self.vault / "audit.jsonl"
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()[-n:]]
