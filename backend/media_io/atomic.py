"""Shared primitives for media_io: atomic writes, hashing, collision-safe
target naming. Every byte-write in this package goes through atomic_write()
(temp file in the same directory + os.replace) so a crash never leaves a
half-written image or sidecar.
"""

import hashlib
import os
from pathlib import Path


def sha256_of(path: Path) -> str:
    """Streaming sha256 hex digest of a file."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(dest: Path, data: bytes) -> Path:
    """Write data to dest atomically (temp + rename, same directory)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".media_io.tmp")
    with tmp.open("wb") as fh:
        fh.write(data)
    os.replace(tmp, dest)
    return dest


def atomic_write_text(dest: Path, text: str) -> Path:
    return atomic_write_bytes(dest, text.encode("utf-8"))


def unique_target(dst_dir: Path, name: str) -> Path:
    """dst_dir/name, or name-1.ext / name-2.ext ... on collision.
    Never returns an existing path — callers can never silently overwrite."""
    cand = Path(dst_dir) / name
    if not cand.exists():
        return cand
    stem, ext = os.path.splitext(name)
    for i in range(1, 1000):
        cand = Path(dst_dir) / f"{stem}-{i}{ext}"
        if not cand.exists():
            return cand
    raise FileExistsError(f"no free target name after 1000 collision "
                          f"suffixes: {Path(dst_dir) / name}")
