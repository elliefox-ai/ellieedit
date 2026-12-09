"""SQLite hash-cache sidecar (backend/provenance_hash_db.py + its use
in provenance_index._file_facts). Proves the four required behaviors
with a tiny fixture tree: an unchanged file skips re-hashing across a
simulated restart, a changed file re-hashes (and only that one), a
moved file re-hashes, and a corrupt cache DB recovers silently —
while the assembled index stays byte-identical in its sha256 facts.
Re-hashing is observed by counting calls to the real
provenance_index._sha256_file."""

import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os_environ_ok = True

import os
os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend import provenance as prov
from backend import provenance_hash_db as hash_db
from backend import provenance_index as pidx


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    db = tmp_path / "cache" / "provenance_hash_cache.db"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_HASH_DB", str(db))
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH",
                       str(tmp_path / "data" / "provenance.jsonl"))
    monkeypatch.setattr(prov, "_records_cache", None)
    pidx.clear_caches()
    hash_db.clear()
    yield db
    hash_db.clear()
    pidx.clear_caches()


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "gallery"
    root.mkdir()
    return root


def _png(color=(10, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, "PNG")
    return buf.getvalue()


def _write(root, name, color=(10, 120, 200), record=True):
    p = root / name
    p.write_bytes(_png(color))
    if record:
        from backend.provenance_embed import record_embedded
        record_embedded(p, name, "foxden", prompt=f"record for {name}",
                        seed=7, workflow="base")
    return p


class _HashCounter:
    """Counts real hash computations by wrapping _sha256_file."""

    def __init__(self, monkeypatch):
        self.calls = []
        real = pidx._sha256_file
        monkeypatch.setattr(pidx, "_sha256_file",
                            lambda p: (self.calls.append(str(p)),
                                       real(p))[1])

    def n(self):
        return len(self.calls)


def _search(roots):
    idx = pidx.build_index(roots)
    return {e["sha256"]: sorted(l["path"] for l in e["locations"])
            for e in idx["entries"].values()}


def _fresh_roots(tree):
    pidx._index_cache = None  # force the next build to walk
    return [("primary", tree)]


# ------------------------------------------------- unchanged skips hash

def test_unchanged_files_skip_rehash(tree, monkeypatch):
    a = _write(tree, "a.png")
    b = _write(tree, "b.png", (250, 10, 10))
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    first = _search(roots)

    # Simulate a restart: the in-memory cache is empty, only the
    # SQLite sidecar knows the files.
    pidx.clear_caches()
    counter = _HashCounter(monkeypatch)
    second = pidx.refresh(roots)
    assert counter.n() == 0  # zero real hashes: every file was a hit
    assert second["files"] == 2
    assert _search(roots) == first
    # And the shas are the true content hashes, not cached junk.
    import hashlib
    for p in (a, b):
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        assert sha in _search(roots)


# --------------------------------------------------- change re-hashes

def test_changed_file_rehashes_only_that_file(tree, monkeypatch):
    _write(tree, "a.png")
    b = _write(tree, "b.png", (250, 10, 10))
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    pidx.clear_caches()

    b.write_bytes(_png((1, 2, 3)))  # new content: new mtime_ns and size
    counter = _HashCounter(monkeypatch)
    pidx.refresh(roots)
    assert counter.n() == 1
    assert counter.calls[0].endswith("b.png")
    import hashlib
    assert hashlib.sha256(b.read_bytes()).hexdigest() in _search(roots)


def test_same_path_different_size_misses(tree):
    """Same path, same mtime_ns would be a hit; a size change is a
    miss — the key is the full triple, never path alone."""
    p = _write(tree, "a.png")
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    st = p.stat()
    sha, record = hash_db.get(str(p), st.st_mtime_ns, st.st_size)
    assert sha == hash_db.get(str(p), st.st_mtime_ns, st.st_size)[0]
    assert hash_db.get(str(p), st.st_mtime_ns, st.st_size + 1) is None
    assert hash_db.get(str(p), st.st_mtime_ns + 1, st.st_size) is None
    assert hash_db.get(str(p) + "x", st.st_mtime_ns, st.st_size) is None


# ------------------------------------------------------ moved re-hashes

def test_moved_file_rehashes(tree, monkeypatch):
    a = _write(tree, "a.png")
    _write(tree, "b.png", (250, 10, 10))
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    pidx.clear_caches()

    moved = tree / "sub"
    moved.mkdir()
    a.rename(moved / "renamed.png")  # same bytes, new path: new key
    counter = _HashCounter(monkeypatch)
    pidx.refresh(roots)
    assert counter.n() == 1
    assert counter.calls[0].endswith("renamed.png")
    by_sha = _search(roots)
    assert "sub/renamed.png" in [loc for locs in by_sha.values()
                                 for loc in locs]

# ---------------------------------------------------- corrupt DB recovers

def test_corrupt_db_recovers_silently(tree, _fresh):
    _write(tree, "a.png")
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    good = _search(roots)

    hash_db.clear()
    _fresh.write_bytes(b"this is not a sqlite database" * 10)
    # A fresh process state: nothing usable in memory or on disk.
    pidx.clear_caches()
    summary = pidx.refresh(roots)  # must not raise
    assert summary["files"] == 1
    assert _search(roots) == good
    # The recreated DB answers again on the next rebuild.
    pidx.clear_caches()
    assert pidx.refresh(roots)["files"] == 1


def test_unwritable_db_never_fails_refresh(tree, monkeypatch, tmp_path):
    _write(tree, "a.png")
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_HASH_DB",
                       str(tmp_path / "nodir" / "x" / "c.db"))
    hash_db.clear()
    summary = pidx.refresh(_fresh_roots(tree))
    assert summary["files"] == 1  # disabled cache, refresh still fine


# ------------------------------------------------------------- pruning

def test_prune_drops_rows_for_deleted_paths(tree):
    a = _write(tree, "a.png")
    b = _write(tree, "b.png")
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    st = b.stat()
    assert hash_db.get(str(b), st.st_mtime_ns, st.st_size) is not None

    b.unlink()
    pidx.refresh(roots)
    assert hash_db.get(str(b), st.st_mtime_ns, st.st_size) is None
    st = a.stat()
    assert hash_db.get(str(a), st.st_mtime_ns, st.st_size) is not None


# -------------------------------------------------- record fidelity

def test_embedded_record_survives_disk_roundtrip(tree):
    from backend.provenance_embed import record_embedded
    p = _write(tree, "a.png")
    record_embedded(p, "a.png", "foxden", prompt="a red square",
                    seed=42, workflow="base")
    roots = _fresh_roots(tree)
    pidx.refresh(roots)
    st = p.stat()
    sha, record = hash_db.get(str(p), st.st_mtime_ns, st.st_size)
    assert record is not None and record["prompt"] == "a red square"
    assert record["seed"] == 42
    # And the index built from the disk cache finds the embedded
    # record exactly as a cold build would.
    pidx.clear_caches()
    idx = pidx.build_index(roots)
    entry = idx["entries"][sha]
    assert entry["source"] == "embedded"
    assert entry["record"]["prompt"] == "a red square"
