"""Issue #14 A2 — the sha256-keyed provenance index + search
(backend/provenance_index.py). The index is in-memory, built from
embedded records first and the jsonl log second, and rebuilt when its
fingerprint changes. All fixtures are synthetic images in temp roots;
no real gallery/library tree is ever touched.
"""

import hashlib
import io
import json
import os
import sys
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend import provenance as prov
from backend import provenance_index as pidx
from backend.provenance_embed import record_embedded


def _png_bytes(color=(10, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _fresh_caches(tmp_path, monkeypatch):
    # The sidecar is isolated per test, like the provenance log:
    # without this, tests would share (and pollute) the repo-default
    # data/provenance-index.db.
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_INDEX_PATH",
                       str(tmp_path / "index.db"))
    pidx.clear_caches()
    yield
    pidx.clear_caches()


@pytest.fixture
def prov_path(tmp_path, monkeypatch):
    p = tmp_path / "data" / "provenance.jsonl"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(p))
    monkeypatch.setattr(prov, "_records_cache", None)
    return p


@pytest.fixture
def roots(tmp_path):
    gallery = tmp_path / "gallery"
    library = tmp_path / "library"
    gallery.mkdir()
    library.mkdir()
    return gallery, library


def _roots_list(gallery, library):
    return [("primary", gallery), ("library", library)]


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _embed(gallery, name, prompt, seed, loras=None, workflow="base"):
    p = gallery / name
    p.write_bytes(_png_bytes())
    record_embedded(p, name, "foxden", prompt=prompt, seed=seed,
                    workflow=workflow, loras=loras)
    return p


# ------------------------------------------------------- build

def test_build_empty_roots(roots):
    gallery, library = roots
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 0 and idx["files"] == 0


def test_build_embedded_record_source(roots, prov_path):
    gallery, library = roots
    _embed(gallery, "a.png", "a wisp in a night market", 42,
           loras=[{"name": "wisp-lora", "strength": 0.8}])
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1 and idx["files"] == 1
    entry = next(iter(idx["entries"].values()))
    assert entry["source"] == "embedded"
    assert entry["record"]["prompt"] == "a wisp in a night market"
    assert entry["record"]["seed"] == 42
    assert entry["locations"] == [{"bank": "primary", "path": "a.png"}]


def test_build_excludes_files_without_a_record(roots):
    gallery, library = roots
    (gallery / "plain.png").write_bytes(_png_bytes())
    _embed(gallery, "with.png", "has a record", 1)
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1 and idx["files"] == 2


def test_build_skips_scratch_dir(roots, prov_path):
    gallery, library = roots
    scratch = gallery / "ellieedit_tmp"
    scratch.mkdir()
    _embed(scratch, "tmp.png", "an intermediate", 9)
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 0 and idx["files"] == 0


def test_build_rebuilds_when_fingerprint_changes(roots, prov_path):
    """The index cache invalidates when a file appears."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    assert pidx.build_index(_roots_list(gallery, library))["indexed"] == 1
    _embed(gallery, "b.png", "second", 2)
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 2


# ------------------------------------------------------- moved / renamed

def test_moved_file_still_matches_via_sha256(roots, prov_path):
    """The index is keyed by content hash, not path: a rename keeps
    the record."""
    gallery, library = roots
    p = _embed(gallery, "a.png", "a wisp in a night market", 42)
    assert pidx.build_index(_roots_list(gallery, library))["indexed"] == 1
    moved = gallery / "renamed.png"
    p.rename(moved)
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1
    entry = next(iter(idx["entries"].values()))
    assert entry["record"]["prompt"] == "a wisp in a night market"
    assert entry["locations"] == [{"bank": "primary",
                                   "path": "renamed.png"}]


def test_same_bytes_in_two_locations_share_one_entry(roots, prov_path):
    gallery, library = roots
    p = _embed(gallery, "a.png", "a wisp in a night market", 42)
    (library / "kept").mkdir()
    import shutil
    shutil.copyfile(p, library / "kept" / "a.png")
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1
    entry = next(iter(idx["entries"].values()))
    # Primary location first: the gallery is where the user browses.
    assert entry["locations"][0] == {"bank": "primary", "path": "a.png"}
    assert entry["locations"][1] == {"bank": "library",
                                     "path": "kept/a.png"}


# ------------------------------------------------------- jsonl fallback

def test_jsonl_fallback_by_sha256_after_move(roots, prov_path):
    """A file with no embedded record but a jsonl record (by sha256)
    still indexes — and still matches after a rename."""
    gallery, library = roots
    p = gallery / "plain.png"
    p.write_bytes(_png_bytes())
    prov.append_record(prov.build_record(
        "plain.png", "foxden", prompt="jsonl only", seed=5,
        sha256=_sha(p)))
    prov._records_cache = None
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1
    entry = next(iter(idx["entries"].values()))
    assert entry["source"] == "log"
    assert entry["record"]["prompt"] == "jsonl only"
    p.rename(gallery / "moved.png")
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1
    assert next(iter(idx["entries"].values()))["source"] == "log"


def test_jsonl_fallback_by_path(roots, prov_path):
    """A jsonl record for the file's path (no sha256 recorded, e.g. an
    older A1 record) matches by path."""
    gallery, library = roots
    p = gallery / "old.png"
    p.write_bytes(_png_bytes())
    prov.append_record(prov.build_record(
        "old.png", "foxden", prompt="path only", seed=6, sha256=None))
    prov._records_cache = None
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1
    assert next(iter(idx["entries"].values()))["source"] == "log-path"


def test_embedded_beats_jsonl(roots, prov_path):
    """Where both exist, the embedded record wins (it is the file's
    own copy, so it cannot be stale after a move)."""
    gallery, library = roots
    p = _embed(gallery, "a.png", "embedded prompt", 42)
    prov.append_record(prov.build_record(
        "a.png", "foxden", prompt="stale log prompt", seed=99,
        sha256=_sha(p)))
    prov._records_cache = None
    idx = pidx.build_index(_roots_list(gallery, library))
    entry = next(iter(idx["entries"].values()))
    assert entry["source"] == "embedded"
    assert entry["record"]["prompt"] == "embedded prompt"


# ------------------------------------------------------- search

def _seeded(roots, prov_path):
    gallery, library = roots
    _embed(gallery, "wisp.png", "a wisp in a night market", 42,
           loras=[{"name": "wisp-lora", "strength": 0.8}],
           workflow="krea-base")
    _embed(gallery, "fox.png", "a fox den at dusk", 7,
           loras=[{"name": "den-lora", "strength": 0.5}],
           workflow="foxden-repaint")
    _embed(library, "wisp2.png", "another wisp, same market", 43,
           workflow="krea-base")
    return _roots_list(gallery, library)


def test_search_prompt_substring_case_insensitive(roots, prov_path):
    r = _seeded(roots, prov_path)
    out = pidx.search(r, q="WISP")
    assert out["count"] == 2 and out["indexed"] == 3
    assert {row["path"] for row in out["results"]} == {
        "wisp.png", "wisp2.png"}


def test_search_seed_exact_and_lora_and_workflow(roots, prov_path):
    r = _seeded(roots, prov_path)
    assert [row["path"] for row in pidx.search(r, seed=7)["results"]] == [
        "fox.png"]
    assert [row["path"] for row in pidx.search(r, lora="wisp-lora")["results"]] == [
        "wisp.png"]
    assert {row["path"] for row in
            pidx.search(r, workflow="krea")["results"]} == {
        "wisp.png", "wisp2.png"}
    assert pidx.search(r, q="wisp", seed=43)["count"] == 1


def test_search_empty_query_browses_most_recent(roots, prov_path):
    r = _seeded(roots, prov_path)
    out = pidx.search(r)
    assert out["count"] == 3
    # Most recent first (ts desc).
    assert out["results"][0]["ts"] >= out["results"][-1]["ts"]


def test_search_no_match(roots, prov_path):
    r = _seeded(roots, prov_path)
    out = pidx.search(r, q="does not exist anywhere")
    assert out["count"] == 0 and out["results"] == []


def test_search_result_carries_bank_and_locations(roots, prov_path):
    r = _seeded(roots, prov_path)
    row = pidx.search(r, q="another wisp")["results"][0]
    assert row["bank"] == "library" and row["path"] == "wisp2.png"
    assert row["locations"] == [{"bank": "library", "path": "wisp2.png"}]
    assert row["seed"] == 43 and row["source"] == "embedded"


# ------------------------------------------------------- record_for_file

def test_record_for_file_embedded(roots, prov_path):
    gallery, library = roots
    p = _embed(gallery, "a.png", "a wisp", 42)
    out = pidx.record_for_file(p)
    assert out["has_record"] is True and out["source"] == "embedded"
    assert out["record"]["prompt"] == "a wisp"
    assert out["sha256"] == _sha(p)


def test_record_for_file_log_by_sha(roots, prov_path):
    gallery, library = roots
    p = gallery / "plain.png"
    p.write_bytes(_png_bytes())
    prov.append_record(prov.build_record(
        "elsewhere.png", "foxden", prompt="by sha", seed=5,
        sha256=_sha(p)))
    prov._records_cache = None
    out = pidx.record_for_file(p, log_paths=["plain.png"])
    assert out["has_record"] is True and out["source"] == "log"
    assert out["record"]["prompt"] == "by sha"


def test_record_for_file_honest_no_record(roots, prov_path):
    gallery, library = roots
    p = gallery / "plain.png"
    p.write_bytes(_png_bytes())
    out = pidx.record_for_file(p)
    assert out == {"has_record": False, "source": "none",
                   "record": None, "sha256": _sha(p)}

# ------------------------------------------------- incremental + persisted
# (2026-12-05): the index lives in a sqlite sidecar; rebuilds are a
# stat-only diff walk (unchanged files reuse persisted hashes), and
# search queries the sidecar — it never walks the tree.

import subprocess
import sys


def _counting(monkeypatch, name):
    """Wrap a pidx file-read helper with a call counter."""
    orig = getattr(pidx, name)
    calls = []

    def wrapper(*args, **kwargs):
        calls.append(1)
        return orig(*args, **kwargs)

    monkeypatch.setattr(pidx, name, wrapper)
    return calls


def _entries_snapshot(idx):
    """Entries as comparable plain data: sha -> (record, source,
    locations)."""
    return {sha: (json.dumps(e["record"], sort_keys=True),
                  e["source"],
                  json.dumps(e["locations"], sort_keys=True))
            for sha, e in idx["entries"].items()}


def test_second_build_rehashes_nothing(roots, prov_path, monkeypatch):
    """A second build over unchanged files hashes nothing and reads
    no embedded records — the rebuild is stat-only."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 2
    hashes = _counting(monkeypatch, "_sha256_file")
    reads = _counting(monkeypatch, "read_embedded_record")
    idx = pidx.build_index(r)
    assert idx["indexed"] == 2
    assert len(hashes) == 0 and len(reads) == 0


def test_changed_file_rehashes_only_it(roots, prov_path, monkeypatch):
    """Rewriting one file re-hashes exactly that file; the other
    file's persisted facts are reused."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    r = _roots_list(gallery, library)
    pidx.build_index(r)
    # New bytes (different color + size) so size and mtime both move.
    p = gallery / "a.png"
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), (200, 30, 30)).save(buf, "PNG")
    p.write_bytes(buf.getvalue())
    from backend.provenance_embed import record_embedded as _re
    _re(p, "a.png", "foxden", prompt="first", seed=1)
    hashes = _counting(monkeypatch, "_sha256_file")
    reads = _counting(monkeypatch, "read_embedded_record")
    idx = pidx.build_index(r)
    assert idx["indexed"] == 2
    assert len(hashes) == 1 and len(reads) == 1


def test_new_file_hashed_on_demand(roots, prov_path, monkeypatch):
    """A file added after the first build is hashed on the next
    build; the old file is not re-hashed."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    pidx.build_index(r)
    _embed(gallery, "b.png", "second", 2)
    hashes = _counting(monkeypatch, "_sha256_file")
    idx = pidx.build_index(r)
    assert idx["indexed"] == 2
    assert len(hashes) == 1


def test_deleted_file_drops_from_index(roots, prov_path):
    """Deleting a file drops its entry; deleting one copy of
    duplicated bytes keeps the entry with the surviving location."""
    import shutil
    gallery, library = roots
    p = _embed(gallery, "a.png", "first", 1)
    (library / "kept").mkdir()
    shutil.copyfile(p, library / "kept" / "a.png")
    _embed(gallery, "b.png", "second", 2)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 2
    p.unlink()
    idx = pidx.build_index(r)
    assert idx["indexed"] == 2  # b.png + the library copy of a.png
    entry = next(e for e in idx["entries"].values()
                 if e["record"]["prompt"] == "first")
    assert entry["locations"] == [{"bank": "library",
                                   "path": "kept/a.png"}]
    (library / "kept" / "a.png").unlink()
    idx = pidx.build_index(r)
    assert idx["indexed"] == 1
    assert all(e["record"]["prompt"] != "first"
               for e in idx["entries"].values())


def test_stale_entries_drop_when_a_file_is_unhashable(
        roots, prov_path, monkeypatch):
    """A file that cannot be hashed (its files row carries a NULL
    sha256) must not disable stale-entry cleanup: SQL NOT IN with a
    NULL in the set matches nothing, so the old DELETE left deleted
    files' entries behind forever. NOT EXISTS has no such hole."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    _embed(gallery, "c.png", "third", 3)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 3
    (gallery / "a.png").unlink()
    # A new file that fails to hash: its files row carries a NULL sha.
    (gallery / "unreadable.png").write_bytes(_png_bytes())
    orig_hash = pidx._sha256_file

    def _hash_maybe(path):
        if Path(path).name == "unreadable.png":
            return None
        return orig_hash(path)

    monkeypatch.setattr(pidx, "_sha256_file", _hash_maybe)
    idx = pidx.build_index(r)
    assert idx["indexed"] == 2
    assert all(e["record"]["prompt"] != "first"
               for e in idx["entries"].values())


def test_search_performs_no_tree_walk(roots, prov_path, monkeypatch):
    """Search never walks the tree: with the walk rigged to raise,
    a search over an already-built store still answers."""
    r = _seeded(roots, prov_path)
    assert pidx.search(r, q="wisp")["count"] == 2
    monkeypatch.setattr(pidx, "_iter_images",
                        lambda roots: (_ for _ in ()).throw(
                            AssertionError("tree walk during search")))
    out = pidx.search(r, q="wisp")
    assert out["count"] == 2 and out["indexed"] == 3
    assert {row["path"] for row in out["results"]} == {
        "wisp.png", "wisp2.png"}


def test_incremental_and_full_builds_agree(roots, prov_path):
    """An incremental build (with adds, a rename and a delete since
    the first build) produces exactly the entries a from-scratch
    rebuild does, entry for entry."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    p = gallery / "plain.png"
    p.write_bytes(_png_bytes())
    prov.append_record(prov.build_record(
        "plain.png", "foxden", prompt="jsonl only", seed=5,
        sha256=_sha(p)))
    prov._records_cache = None
    r = _roots_list(gallery, library)
    pidx.build_index(r)
    (gallery / "a.png").rename(gallery / "renamed.png")
    _embed(gallery, "c.png", "third", 3)
    (gallery / "b.png").unlink()
    incremental = pidx.build_index(r)
    # From scratch: delete the sidecar and rebuild. Three entries
    # survive the churn (renamed "first", new "third", log-only
    # "jsonl only"; deleted "second" is gone).
    pidx.index_path().unlink()
    full = pidx.build_index(r)
    assert full["indexed"] == incremental["indexed"] == 3
    assert _entries_snapshot(full) == _entries_snapshot(incremental)


def test_sidecar_survives_fresh_process(roots, prov_path, tmp_path):
    """The sidecar persists across processes: a fresh interpreter
    answers search from the store without rebuilding (its mtime
    does not move), and finds the same entries."""
    r = _seeded(roots, prov_path)
    assert pidx.search(r)["count"] == 3
    sidecar = pidx.index_path()
    before = sidecar.stat().st_mtime_ns
    gallery, library = roots
    script = (
        "import json, sys\n"
        "sys.path.insert(0, sys.argv[3])\n"
        "from backend import provenance_index as pidx\n"
        "roots = [('primary', sys.argv[1]), ('library', sys.argv[2])]\n"
        "out = pidx.search(roots, q='wisp')\n"
        "print(json.dumps({'count': out['count'], 'indexed': "
        "out['indexed'], 'paths': sorted(x['path'] for x in "
        "out['results'])}))\n")
    proc = subprocess.run(
        [sys.executable, "-c", script, str(gallery), str(library),
         str(REPO)],
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip())
    assert out == {"count": 2, "indexed": 3,
                   "paths": ["wisp.png", "wisp2.png"]}
    assert sidecar.stat().st_mtime_ns == before


def test_in_memory_side_bounded(roots, prov_path):
    """The old retained dicts are gone: no _file_cache, no
    _index_cache. The in-memory side is now the sqlite page cache,
    capped at the 64 MB budget, plus one search page at a time."""
    r = _seeded(roots, prov_path)
    pidx.build_index(r)
    pidx.search(r, q="wisp")
    assert not hasattr(pidx, "_file_cache")
    assert not hasattr(pidx, "_index_cache")
    con = pidx._connect()
    try:
        assert con.execute("PRAGMA cache_size").fetchone()[0] == -65536
    finally:
        con.close()
    assert len(pidx.search(r, limit=1)["results"]) == 1


def test_corrupt_and_missing_sidecar_rebuild_cleanly(roots, prov_path):
    """A corrupt sidecar (garbage bytes) and a missing sidecar both
    rebuild from scratch and never fail a request."""
    r = _seeded(roots, prov_path)
    assert pidx.build_index(r)["indexed"] == 3
    pidx.index_path().write_bytes(b"this is not sqlite at all" * 64)
    out = pidx.search(r, q="wisp")
    assert out["count"] == 2 and out["indexed"] == 3
    pidx.index_path().unlink()
    out = pidx.search(r, q="wisp")
    assert out["count"] == 2 and out["indexed"] == 3
