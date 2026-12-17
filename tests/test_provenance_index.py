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
import threading
import time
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
def _fresh_caches():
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


def test_build_serves_stale_snapshot_within_ttl(roots, prov_path):
    """Within the TTL, build_index serves the last snapshot without
    walking: a new file is invisible until a refresh. (The old
    contract rebuilt on every fingerprint change; the TTL is the
    deliberate replacement — see build_index.)"""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    assert pidx.build_index(_roots_list(gallery, library))["indexed"] == 1
    _embed(gallery, "b.png", "second", 2)
    idx = pidx.build_index(_roots_list(gallery, library))
    assert idx["indexed"] == 1  # stale: b.png not visible yet
    summary = pidx.refresh(_roots_list(gallery, library))
    assert summary["indexed"] == 2
    assert pidx.build_index(_roots_list(gallery, library))["indexed"] == 2


def test_search_twice_after_one_snapshot_walks_once(roots, prov_path, monkeypatch):
    """A search never walks or blocks once a snapshot exists: the
    cold start kicks off the background build and answers "warming"
    at once (2026-12-11: the old cold search waited on the whole
    first walk, hanging the endpoint for minutes). After the first
    build lands, two searches over an unchanged tree walk exactly
    once."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    r = _roots_list(gallery, library)
    calls = {"n": 0}
    orig_iter = pidx._iter_images

    def _counting(roots):
        calls["n"] += 1
        yield from orig_iter(roots)

    monkeypatch.setattr(pidx, "_iter_images", _counting)
    warming = pidx.search(r, q="first")
    assert warming["warming"] is True and warming["count"] == 0
    assert pidx.wait_refresh_finished(timeout=30)
    assert calls["n"] == 1  # the walk ran in the background, started at once
    assert pidx.wait_refresh_finished(timeout=30)
    assert pidx.search(r, q="first")["count"] == 1
    assert calls["n"] == 1  # served the snapshot: no second walk
    assert pidx.search(r, q="second")["count"] == 1
    assert calls["n"] == 1


def test_cold_search_never_blocks_on_first_walk(roots, prov_path, monkeypatch):
    """The warming answer arrives before the first walk finishes:
    a deliberately slow cold build cannot hold the search endpoint.
    Fails on the pre-2026-12-11 cold path (wait_refresh_finished
    inline)."""
    import threading
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    walk_started = threading.Event()
    release_walk = threading.Event()
    orig_iter = pidx._iter_images

    def _slow(roots):
        walk_started.set()
        release_walk.wait(timeout=30)
        yield from orig_iter(roots)

    monkeypatch.setattr(pidx, "_iter_images", _slow)
    t0 = time.monotonic()
    out = pidx.search(r, q="first")
    elapsed = time.monotonic() - t0
    assert out["warming"] is True
    assert elapsed < 5.0  # answered without waiting on the walk
    assert pidx.is_refreshing() is True
    # A second search while the first walk runs (e.g. the startup
    # warm started it) must also answer "warming", not wait it out.
    t1 = time.monotonic()
    out2 = pidx.search(r, q="first")
    assert out2["warming"] is True
    assert time.monotonic() - t1 < 5.0
    release_walk.set()
    assert pidx.wait_refresh_finished(timeout=30)
    assert pidx.search(r, q="first")["count"] == 1


def test_ttl_expiry_kicks_off_background_rebuild_and_serves_stale(roots, prov_path, monkeypatch):
    """Past the TTL a search kicks off a background rebuild and
    answers from the stale snapshot meanwhile; the fresh snapshot
    lands after. Fails on the old code (the search walked and saw
    the new file at once)."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    # Warm the snapshot: the cold search no longer blocks (returns
    # "warming"), so the first build must be done before the TTL
    # arithmetic below means anything.
    assert pidx.refresh(r)["indexed"] == 1
    assert pidx.search(r, q="first")["count"] == 1
    builds = {"n": 0}
    orig_build = pidx._build_fresh

    def _counting(roots):
        builds["n"] += 1
        return orig_build(roots)

    monkeypatch.setattr(pidx, "_build_fresh", _counting)
    monkeypatch.setattr(pidx, "INDEX_TTL_S", 0)
    _embed(gallery, "b.png", "second", 2)
    out = pidx.search(r, q="second")
    assert out["count"] == 0  # stale snapshot: b.png not visible yet
    assert builds["n"] == 1  # exactly one background rebuild started
    assert pidx.wait_refresh_finished(timeout=10)
    assert pidx.search(r, q="second")["count"] == 1
    # The last search saw a TTL-0 snapshot and started another
    # background rebuild; drain it so no thread outlives the test
    # and publishes into the next one.
    assert pidx.wait_refresh_finished(timeout=10)
    assert pidx.is_refreshing() is False


def test_refresh_waits_when_one_already_running(roots, prov_path, monkeypatch):
    """refresh() called while another refresh runs waits for it and
    returns its summary instead of starting a second walk. Fails on
    the old code (both refreshes walked; _build_fresh ran twice)."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    builds = {"n": 0}
    orig_build = pidx._build_fresh

    def _counting(roots):
        builds["n"] += 1
        return orig_build(roots)

    monkeypatch.setattr(pidx, "_build_fresh", _counting)
    started = threading.Event()
    release = threading.Event()
    _slow_hash(monkeypatch, started, release)
    threading.Timer(0.5, release.set).start()
    t = threading.Thread(target=pidx.refresh, args=(r,), daemon=True)
    try:
        t.start()
        assert started.wait(timeout=10)
        summary = pidx.refresh(r)  # blocks until the first finishes
        assert summary["indexed"] == 1 and summary["files"] == 1
        assert builds["n"] == 1
    finally:
        release.set()
        t.join(timeout=10)
    assert not t.is_alive()
    assert builds["n"] == 1


def test_fingerprint_is_a_digest_not_the_listing(roots, prov_path):
    """Memory retention (2026-12-06): the stored fingerprint used to be
    the full sorted (path, mtime_ns, size) tuple for every file — ~15-25 MB
    retained in _index_cache for a 99k-file library, past its only use
    (the equality comparison in build_index). It is now a sha256 digest:
    64 chars no matter how large the library is. Fails on the old code
    (the fingerprint is a tuple); a changed tree must still rebuild
    (covered by the companion test above)."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    pidx.build_index(_roots_list(gallery, library))
    fp = pidx._index_cache["fingerprint"]
    assert isinstance(fp, str) and len(fp) == 64
    assert all(c in "0123456789abcdef" for c in fp)
    # A second build over the unchanged tree still hits the cache.
    assert pidx.build_index(_roots_list(gallery, library))["indexed"] == 2


def test_iter_images_is_a_stream_not_a_list(roots, prov_path):
    """The walk is a generator: no sorted list of ~99k Paths is ever
    built. Fails on the old code (_iter_images returned a list)."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    it = pidx._iter_images(_roots_list(gallery, library))
    assert iter(it) is it  # a list's iter() is a separate iterator


def _expected_walk(gallery, library):
    """The old rglob listing, computed independently in the test:
    the scandir walk must yield exactly the same entries."""
    out = set()
    for bank, root in (("primary", gallery), ("library", library)):
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() not in pidx.IMAGE_EXTS:
                continue
            rel = p.relative_to(root)
            if any(part.startswith(".") or part in pidx.SKIP_DIRS
                   for part in rel.parts):
                continue
            st = p.stat()
            out.add((bank, str(p), rel.as_posix(),
                     st.st_mtime_ns, st.st_size))
    return out


def test_scandir_walk_matches_rglob_listing(roots, prov_path):
    """Scandir recursion yields the identical listing to the old
    sorted rglob walk: hidden files/dirs skipped, scratch dir
    skipped, non-image exts skipped, nested dirs and uppercase exts
    included. A regression pin — it passes on the old code too."""
    import shutil
    gallery, library = roots
    (gallery / "a.png").write_bytes(_png_bytes())
    (gallery / ".hidden.png").write_bytes(_png_bytes())
    hidden = gallery / ".hiddendir"
    hidden.mkdir()
    (hidden / "b.png").write_bytes(_png_bytes())
    scratch = gallery / "ellieedit_tmp"
    scratch.mkdir()
    (scratch / "tmp.png").write_bytes(_png_bytes())
    sub = gallery / "sub"
    sub.mkdir()
    (sub / "c.png").write_bytes(_png_bytes())
    (sub / "note.txt").write_text("not an image")
    (gallery / "UPPER.JPG").write_bytes(_png_bytes())
    (library / "d.png").write_bytes(_png_bytes())
    shutil.copyfile(gallery / "a.png", library / "e.png")
    r = _roots_list(gallery, library)
    # str() the path element: the old walk yielded Paths, the new one
    # yields strs — the listing itself must be identical either way.
    got = {(b, str(p), rel, m, s)
           for b, p, rel, m, s in pidx._iter_images(r)}
    assert got == _expected_walk(gallery, library)
    assert {rel for _b, _p, rel, _m, _s in got} == {
        "a.png", "sub/c.png", "UPPER.JPG", "d.png", "e.png"}


def test_fingerprint_is_order_independent(roots, prov_path):
    """The fingerprint is a sum of per-entry digests, so the same
    tree walked in any order gives the same fingerprint — with no
    sorting anywhere in the path. Fails on the old code
    (_assemble's contract was a list in, fingerprint arg required)."""
    import random
    gallery, library = roots
    for name in ("a.png", "b.png", "c.png"):
        _embed(gallery, name, f"prompt {name}", 1)
    _embed(library, "d.png", "library one", 2)
    r = _roots_list(gallery, library)
    entries = list(pidx._iter_images(r))
    assert len(entries) == 4
    fp1, _idx1 = pidx._assemble(iter(entries))
    shuffled = entries[:]
    random.Random(7).shuffle(shuffled)
    assert [e[2] for e in shuffled] != [e[2] for e in entries]
    fp2, _idx2 = pidx._assemble(iter(shuffled))
    assert fp1 == fp2
    assert isinstance(fp1, str) and len(fp1) == 64


def test_fingerprint_changes_on_add_remove_mtime_change(roots, prov_path):
    """Any add/remove/mtime change moves the fingerprint (a pin: the
    old sorted fingerprint had the same property)."""
    gallery, library = roots
    a = _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    fp0, _ = pidx._build_fresh(r)
    _embed(gallery, "b.png", "second", 2)
    fp1, _ = pidx._build_fresh(r)
    assert fp1 != fp0
    (gallery / "b.png").unlink()
    fp2, _ = pidx._build_fresh(r)
    assert fp2 != fp1  # removal moves it (fp2 != fp0 too: the log grew
    # when b.png was embedded, and the fingerprint covers the log)
    os.utime(a, (1_700_000_000, 1_700_000_000))
    fp3, _ = pidx._build_fresh(r)
    assert fp3 != fp2  # the log is unchanged here: only a.png's mtime moved


def test_index_entry_stores_only_searchable_fields(roots, prov_path):
    """Index entries store the projection, not the whole record: a
    record carrying extra non-searchable fields (path, sha256,
    writer extras) yields identical search results, and the stored
    entry drops those fields. Fails on the old code (the full record
    was stored)."""
    from backend.provenance_embed import read_embedded_record
    gallery, library = roots
    p = gallery / "a.png"
    p.write_bytes(_png_bytes())
    record_embedded(p, "a.png", "foxden",
                    prompt="a wisp in a night market", seed=42,
                    workflow="krea-base", steps=20, width=1024,
                    height=1024,
                    loras=[{"name": "wisp-lora", "strength_model": 0.8}],
                    denoise=0.7, parent_image="parent.png",
                    extra={"project": "puppet-7", "mask_used": True,
                           "sources": ["a.png", "b.png"],
                           "family": "klein"})
    idx = pidx.build_index(_roots_list(gallery, library))
    entry = next(iter(idx["entries"].values()))
    assert set(entry["record"]) == set(pidx._SEARCH_FIELDS)
    for dropped in ("path", "sha256", "version", "input_image",
                    "project", "mask_used", "sources", "family"):
        assert dropped not in entry["record"]
    # The projection is a copy: the embedded record on disk still
    # carries the extras, and record_for_file still returns them.
    embedded = read_embedded_record(p)
    assert embedded["project"] == "puppet-7"
    assert pidx.record_for_file(p)["record"]["project"] == "puppet-7"
    # Search results are unchanged: every field _result reads is kept.
    row = pidx.search(_roots_list(gallery, library),
                      q="wisp")["results"][0]
    assert row["prompt"] == "a wisp in a night market"
    assert row["seed"] == 42 and row["workflow"] == "krea-base"
    assert row["steps"] == 20 and row["width"] == 1024
    assert row["height"] == 1024 and row["denoise"] == 0.7
    assert row["parent_image"] == "parent.png"
    assert row["source_module"] == "foxden"
    assert row["loras"] == [{"name": "wisp-lora",
                             "strength_model": 0.8}]
    assert row["ts"] == entry["ts"] and row["ts"]


def test_jsonl_maps_cached_while_log_unchanged(roots, prov_path):
    """_jsonl_maps() rebuilds its two dicts only when the log
    changes: repeated calls with an unchanged log return the same
    dict objects, and an append rebuilds them with the new record.
    Fails on the old code (every call built new dicts)."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    by_sha1, by_path1 = pidx._jsonl_maps()
    by_sha2, by_path2 = pidx._jsonl_maps()
    assert by_sha2 is by_sha1 and by_path2 is by_path1
    assert by_sha1  # non-empty: the maps actually hold the record
    prov.append_record(prov.build_record(
        "b.png", "foxden", prompt="second", seed=2, sha256="abc"))
    by_sha3, by_path3 = pidx._jsonl_maps()
    assert by_sha3 is not by_sha1 and by_path3 is not by_path1
    assert by_path3.get("b.png", {}).get("prompt") == "second"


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
    # Stale within the TTL: the old location is still listed.
    assert entry["locations"] == [{"bank": "primary", "path": "a.png"}]
    pidx.refresh(_roots_list(gallery, library))
    idx = pidx.build_index(_roots_list(gallery, library))
    entry = next(iter(idx["entries"].values()))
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
    # Stale within the TTL: the old location is still listed.
    assert next(iter(idx["entries"].values()))["locations"] == [
        {"bank": "primary", "path": "plain.png"}]
    pidx.refresh(_roots_list(gallery, library))
    idx = pidx.build_index(_roots_list(gallery, library))
    assert next(iter(idx["entries"].values()))["locations"] == [
        {"bank": "primary", "path": "moved.png"}]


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
    r = _roots_list(gallery, library)
    # Warm the snapshot: a cold search answers "warming" instead of
    # blocking (2026-12-11), so tests that assert results build first.
    pidx.refresh(r)
    return r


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
    # Q2 (2026-12-17): embedded hits no longer pay the full-file hash —
    # the lightbox path calls this per image open over the slow mount.
    assert out["sha256"] is None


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


# ------------------------------------------- _file_cache byte budget (2026-12-05)

def test_file_cache_byte_budget_evicts_oldest(roots, monkeypatch):
    """Byte budget: the count cap alone does not bound the cache, since
    each entry holds a full embedded record dict. With a budget between
    one and two entries' sizes, inserting a second file evicts the
    first — and search stays correct (evicted facts are re-read from
    disk on demand)."""
    gallery, library = roots
    p1 = _embed(gallery, "a.png", "first " + "x" * 120, 1)
    p2 = _embed(gallery, "b.png", "second " + "y" * 120, 2)
    st1 = p1.stat()
    pidx._file_facts(p1, st1.st_mtime_ns, st1.st_size)
    # One entry fits, two do not.
    monkeypatch.setattr(pidx, "_FILE_CACHE_MAX_BYTES",
                        pidx._file_cache_bytes + 10)
    st2 = p2.stat()
    pidx._file_facts(p2, st2.st_mtime_ns, st2.st_size)
    assert len(pidx._file_cache) == 1
    assert (str(p2), st2.st_mtime_ns, st2.st_size) in pidx._file_cache
    assert pidx._file_cache_bytes <= pidx._FILE_CACHE_MAX_BYTES
    # Search still finds both files: the evicted entry is re-read.
    r = _roots_list(gallery, library)
    assert pidx.refresh(r)["indexed"] == 2  # warm: cold search warms, not resolves
    assert pidx.search(r, q="first")["count"] == 1
    assert pidx.search(r, q="second")["count"] == 1


# ------------------------------------------- async refresh (2026-12-05)
# A background refresh builds a fresh index and swaps it in
# atomically; searches serve the last published snapshot until
# the swap instead of blocking behind (or duplicating) the walk.

def _slow_hash(monkeypatch, started, release):
    """Patch _sha256_file so the first hash call blocks until the
    test releases it — a deterministic slow rebuild, no sleeps."""
    orig_hash = pidx._sha256_file

    def _blocked(path):
        started.set()
        assert release.wait(timeout=10)
        return orig_hash(path)

    monkeypatch.setattr(pidx, "_sha256_file", _blocked)


def test_search_during_refresh_serves_stale_snapshot(roots, prov_path, monkeypatch):
    """A search issued while a background refresh runs answers at
    once from the last published snapshot — it never blocks behind
    the walk and never starts a second walk of its own."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    _embed(gallery, "b.png", "second", 2)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 2
    _embed(gallery, "c.png", "third", 3)
    started = threading.Event()
    release = threading.Event()
    _slow_hash(monkeypatch, started, release)
    # Only the new file needs hashing (a/b are cached), so the
    # rebuild blocks on its first hash call.
    t = threading.Thread(target=pidx.refresh, args=(r,), daemon=True)
    try:
        t.start()
        assert started.wait(timeout=10)
        out = pidx.search(r, q="third")
        assert out["count"] == 0  # c.png not visible yet
        assert t.is_alive()  # the search returned while it runs
    finally:
        release.set()
        t.join(timeout=10)
    assert not t.is_alive()
    assert pidx.search(r, q="third")["count"] == 1


def test_search_waits_when_no_cache_and_refresh_running(roots, prov_path, monkeypatch):
    """Cold start with a refresh already running: a search with no
    snapshot answers "warming" at once (2026-12-11: it used to wait
    out the whole first walk inline, hanging the endpoint). The
    walk is not duplicated — one refresh owns it — and once it
    lands the search answers from the fresh index."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    started = threading.Event()
    release = threading.Event()
    _slow_hash(monkeypatch, started, release)
    threading.Timer(0.5, release.set).start()
    t = threading.Thread(target=pidx.refresh, args=(r,), daemon=True)
    t.start()
    assert started.wait(timeout=10)
    # No snapshot exists yet: the search answers "warming" instead
    # of waiting for the rebuild.
    import time as _time
    t0 = _time.monotonic()
    out = pidx.search(r, q="first")
    assert out["warming"] is True
    assert _time.monotonic() - t0 < 5.0
    t.join(timeout=10)
    assert not t.is_alive()
    assert pidx.search(r, q="first")["count"] == 1


def test_refresh_failure_keeps_old_index(roots, prov_path, monkeypatch):
    """A refresh that raises leaves the old index in place — and the
    _refreshing flag is cleared, so the next search builds normally
    instead of waiting forever."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 1

    def _boom(roots):
        raise RuntimeError("boom")

    monkeypatch.setattr(pidx, "_build_fresh", _boom)
    with pytest.raises(RuntimeError, match="boom"):
        pidx.refresh(r)
    assert pidx._refreshing is False
    assert pidx.search(r, q="first")["count"] == 1


def test_refresh_swaps_atomically(roots, prov_path):
    """A finished refresh publishes the fresh index wholesale: the
    summary matches the new tree, and a search right after sees it."""
    gallery, library = roots
    _embed(gallery, "a.png", "first", 1)
    r = _roots_list(gallery, library)
    assert pidx.build_index(r)["indexed"] == 1
    _embed(gallery, "b.png", "second", 2)
    summary = pidx.refresh(r)
    assert summary["indexed"] == 2 and summary["files"] == 2
    assert summary["seconds"] >= 0
    assert pidx.search(r, q="second")["count"] == 1
