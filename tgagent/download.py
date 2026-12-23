"""Download a pinned file, check its SHA-256, and unpack zips safely."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from typing import Callable

import httpx

Progress = Callable[[int, int], None]   # (bytes done, bytes total)


class ChecksumError(Exception):
    pass


def sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def fetch(url: str, dest: Path, expected_sha256: str, progress: Progress | None = None, size: int | None = None) -> Path:
    """Download to dest (resuming a partial file), then verify. Skips the download if dest already matches."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and sha256(dest) == expected_sha256:
        if progress:
            progress(dest.stat().st_size, dest.stat().st_size)
        return dest
    part = dest.with_name(dest.name + ".part")
    done = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={done}-"} if done else {}
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=httpx.Timeout(60, read=300)) as r:
        if r.status_code == 200:          # server ignored the range: start again
            done = 0
        elif r.status_code != 206:
            r.raise_for_status()
        total = done + int(r.headers.get("content-length") or 0) or (size or 0)
        with part.open("ab" if done else "wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    got = sha256(part)
    if got != expected_sha256:
        part.unlink(missing_ok=True)
        raise ChecksumError(f"{dest.name}: checksum mismatch (got {got[:12]}…, expected {expected_sha256[:12]}…). "
                            "The file was deleted and not used.")
    part.replace(dest)
    return dest


def extract_zip(zip_path: Path, dest: Path) -> Path:
    """Unzip, refusing any entry that would land outside dest."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            target = (dest / name).resolve()
            if root != target and root not in target.parents:
                raise ValueError(f"Unsafe path in {zip_path.name}: {name}")
        z.extractall(dest)
    return dest
