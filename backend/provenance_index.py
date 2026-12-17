# Provenance index + global search (issue #14, A2).
#
# The index is the searchable half of A2; the other half is the
# per-image embedded record (backend/provenance_embed.py). It is keyed
# by sha256 — the file's content hash — never by path, so a moved or
# renamed file still matches its record. The jsonl log
# (backend/provenance.py) stays the append-only backup of record: it
# is the fallback where a file carries no embedded record, and the
# index is built from embedded records first, jsonl second.
#
# Where the index lives: in memory. A search NEVER walks: it serves
# the last published snapshot. A rebuild happens only on explicit
# refresh (POST /api/provenance/refresh) or when the snapshot is
# older than INDEX_TTL_S — and then the rebuild runs in a background
# thread while searches keep answering from the stale snapshot.
# Cold start (no snapshot at all) still builds before the first
# search answers: if a refresh is already running the search waits
# for it; otherwise it starts one and waits. The fingerprint is
# (provenance-log mtime, the order-independent sum of per-entry
# sha256 digests of (path, mtime_ns, size) for every image file
# under the roots): it identifies the tree state a snapshot was
# built from. Per-file hashes and embedded reads are cached by
# (path, mtime_ns, size), so a rebuild re-reads only changed files.
# Nothing is persisted to disk: a persisted index would go stale the
# moment a file moved, and the whole point of this index is surviving
# moves. Roots are the gallery banks + the library root; the gallery
# scratch dir (``ellieedit_tmp``) is never indexed — search results
# are real images, not intermediates.
#
# Record precedence for one file, highest first:
#   1. embedded record in the file itself ("embedded");
#   2. latest jsonl record with the same sha256 ("log");
#   3. latest jsonl record for the file's path ("log-path").
# A file with no record in any of those is not in the index at all —
# the per-file endpoint reports that honestly instead.

import json
import os
import threading
import hashlib
import logging
import time
from pathlib import Path

from . import provenance as _prov
from . import provenance_hash_db as _hash_db
from .provenance_embed import read_embedded_record

log = logging.getLogger("ellieedit.provenance_index")

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
SKIP_DIRS = {"ellieedit_tmp"}  # gallery scratch — never shown, never indexed
_CACHE_MAX = 4096
# Memory retention (2026-12-05): the count cap alone does not bound
# the cache — each entry holds a full embedded record dict, and a
# pathological prompt/LoRA list makes one entry arbitrarily large.
# The cache is now capped on approximate retained bytes as well
# (64 MB — a normal library of a few thousand ~2 KB records stays
# far under it). Eviction is oldest-first on both caps; a single
# entry larger than the whole budget is still stored (it cannot be
# split), after evicting everything else. Sizes are tracked in a
# parallel dict under the same lock — the lock discipline from the
# f3baf5a fix is unchanged.
_FILE_CACHE_MAX_BYTES = 64 * 1024 * 1024

# (path, mtime_ns, size) -> (sha256, embedded record or None)
_file_cache: dict = {}
_file_cache_sizes: dict = {}  # key -> approximate retained bytes
_file_cache_bytes = 0  # running total of _file_cache_sizes, same lock
_file_cache_lock = threading.Lock()
# How stale a search result may be: the snapshot is served as-is
# until it is older than this, then a background rebuild is kicked
# off and the stale snapshot keeps answering meanwhile. Five minutes
# is the middle path for a personal browsing tool — long relative to
# a 60s+ full walk over ~99k files (so rebuilds stay rare), short
# enough that a just-saved image shows up soon without anyone
# pressing Refresh, and the "Refresh index" button forces a rebuild
# on demand regardless.
INDEX_TTL_S = 5 * 60

# fingerprint -> {"fingerprint", "index", "built_at", "summary"}
# "built_at" is time.monotonic() (TTL arithmetic); "summary" is the
# last refresh's {"indexed", "files", "seconds"}.
# The fingerprint is a sha256 DIGEST of the listing, not the listing
# itself (2026-12-06): the old code kept the full sorted
# (path, mtime_ns, size) tuple for ~99k files in _index_cache
# indefinitely — ~15-25 MB retained past its only use, which is the
# equality comparison in build_index(). A digest compares identically
# (same canonical bytes in, same digest out) and retains 64 chars.
_index_cache: dict | None = None
# Serialises the live-index snapshot: the swap in refresh() and the
# stale-snapshot read in build_index() both take it, briefly, and
# never hold it across a walk or a hash. A refresh in progress sets
# _refreshing; searches serve the last published snapshot until the
# swap instead of starting a second walk of their own. _refresh_finished
# is set whenever no refresh is running, and is cleared for the
# duration of one — a search that arrives with no snapshot at all
# while a refresh runs waits on it rather than duplicating the walk.
_index_lock = threading.Lock()
_refreshing = False
_refresh_finished = threading.Event()
_refresh_finished.set()


def _entry_bytes(facts) -> int:
    """Approximate retained bytes of one _file_facts value: the sha256
    plus the embedded record serialised. json.dumps length is the
    honest measure for text-heavy records; repr is the fallback."""
    sha, record = facts
    n = len(sha) if isinstance(sha, str) else 0
    if record is None:
        return n
    try:
        n += len(json.dumps(record, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        n += len(repr(record))
    return n


def clear_caches():
    _file_cache.clear()
    _file_cache_sizes.clear()
    _jsonl_maps_cache.update({"key": None, "by_sha": None,
                              "by_path": None})
    global _file_cache_bytes, _index_cache
    _file_cache_bytes = 0
    _index_cache = None


def _iter_images(roots):
    """Yield (bank, abspath, relpath, mtime_ns, size) for every image
    file under the roots, via os.scandir recursion — no Path objects
    and no sorted list (the old code built a sorted list of ~99k
    Paths per walk, then sorted the (path, mtime, size) tuples again
    for the fingerprint). Hidden files/dirs and the scratch dir are
    skipped; symlinked dirs are not followed (as rglob), symlinked
    files are (as Path.is_file). abspath is a str."""
    for bank, root in roots:
        root_path = Path(root)
        if not root_path.is_dir():
            continue
        yield from _iter_dir(bank, os.fspath(root_path), "")


def _iter_dir(bank, root_str, rel_dir):
    """Yield the walk entries under one directory (rel_dir is its
    posix path relative to the root, "" at the root)."""
    try:
        it = os.scandir(os.path.join(root_str, rel_dir)
                        if rel_dir else root_str)
    except OSError:
        return
    with it:
        for entry in it:
            name = entry.name
            if name.startswith("."):
                continue
            if entry.is_dir(follow_symlinks=False):
                if name in SKIP_DIRS:
                    continue
                rel = f"{rel_dir}/{name}" if rel_dir else name
                yield from _iter_dir(bank, root_str, rel)
            elif entry.is_file():
                if os.path.splitext(name)[1].lower() not in IMAGE_EXTS:
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                rel = f"{rel_dir}/{name}" if rel_dir else name
                yield (bank, entry.path, rel, st.st_mtime_ns, st.st_size)


def _sha256_file(path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _file_facts(path: Path, mtime_ns: int, size: int):
    """(sha256, embedded record) for one file, cached by path+mtime+size.

    Two tiers. The in-memory cache is module-global and requests run
    in a threadpool, so the get/evict/set sequence is lock-guarded:
    without it, two concurrent searches race
    `next(iter(_file_cache))` against an insert and one dies with
    'dictionary changed size during iteration' (seen live
    2026-12-04 16:48 as a Studio workflow-selection failure).

    Between memory and the hash sits the SQLite sidecar
    (provenance_hash_db): same (path, mtime_ns, size) key, persisted
    across restarts, so a rebuild re-hashes only files that actually
    changed (including files whose old in-memory entries were evicted
    or lost to a restart). It stores exactly what this function would
    have computed — sha256 plus embedded record — so a hit and a
    miss are indistinguishable downstream. A miss falls through to
    the real hash + embed read, which is then stored in BOTH tiers."""
    key = (str(path), mtime_ns, size)
    global _file_cache_bytes
    with _file_cache_lock:
        hit = _file_cache.get(key)
        if hit is not None:
            return hit
    disk = _hash_db.get(key[0], key[1], key[2])
    if disk is not None:
        facts = disk
    else:
        facts = (_sha256_file(path), read_embedded_record(path))
        _hash_db.put(key[0], key[1], key[2], facts[0], facts[1])
    with _file_cache_lock:
        nbytes = _entry_bytes(facts)
        # Evict oldest-first until BOTH caps admit the new entry.
        # The byte total is a running counter, so eviction is
        # O(evicted), not O(cache).
        while ((_file_cache and len(_file_cache) >= _CACHE_MAX)
               or (_file_cache_bytes + nbytes > _FILE_CACHE_MAX_BYTES)):
            oldest = next(iter(_file_cache))
            _file_cache.pop(oldest)
            _file_cache_bytes -= _file_cache_sizes.pop(oldest, 0)
            if not _file_cache:
                break
        _file_cache[key] = facts
        _file_cache_sizes[key] = nbytes
        _file_cache_bytes += nbytes
        return facts


# _jsonl_maps() cache (2026-12-07): the maps used to be rebuilt from
# the whole log on every _assemble and every record_for_file call,
# even when the log had not changed. They are now cached under the
# same identity read_records uses (log path, ino, mtime_ns, size),
# stat'ed BEFORE the read so the maps are never older than the key:
# an append between the stat and the read only makes the next call
# rebuild — the safe direction. Callers use the maps read-only
# (they only look up), like _records_cache's list.
_jsonl_maps_cache: dict = {"key": None, "by_sha": None, "by_path": None}


def _jsonl_maps():
    """(by_sha256, by_path): latest jsonl record per sha256 / per path.
    Cached while the log is unchanged; rebuilt when it grows, shrinks,
    or is replaced."""
    log_path = _prov.provenance_path()
    try:
        st = log_path.stat()
        key = (str(log_path), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        key = ("missing", str(log_path))
    cached = _jsonl_maps_cache
    if cached["key"] == key and cached["by_sha"] is not None:
        return cached["by_sha"], cached["by_path"]
    by_sha: dict[str, dict] = {}
    by_path: dict[str, dict] = {}
    for rec in _prov.read_records():
        sha = rec.get("sha256")
        if isinstance(sha, str) and sha:
            by_sha[sha] = rec
        path = rec.get("path")
        if isinstance(path, str) and path:
            by_path[path] = rec
    cached["key"] = key
    cached["by_sha"] = by_sha
    cached["by_path"] = by_path
    return by_sha, by_path


def _entry_digest(abspath, mtime_ns: int, size: int) -> int:
    """One entry's contribution to the fingerprint: sha256 of
    repr((abspath, mtime_ns, size)) as an int. The path is inside the
    digest, so swapping mtimes between two files changes both
    digests — and the sum. repr escapes anything a filename could
    hold, so the digest is unambiguous."""
    h = hashlib.sha256()
    h.update(repr((str(abspath), mtime_ns, size)).encode())
    return int.from_bytes(h.digest(), "big")


def _fingerprint(digest_sum: int) -> str:
    """The cache key for a walked tree: sha256 of (provenance-log
    identity, the order-independent sum of the per-entry digests).
    No sorting anywhere in the walk/fingerprint path — the sum is
    commutative, so the same tree in any walk order gives the same
    fingerprint, and any add/remove/mtime/size change moves it.
    Only the digest is retained: 64 chars no matter how large the
    library is."""
    log_path = _prov.provenance_path()
    try:
        log_mtime = log_path.stat().st_mtime
    except OSError:
        log_mtime = -1.0
    h = hashlib.sha256()
    h.update(repr((str(log_path), log_mtime)).encode())
    h.update((digest_sum % (1 << 256)).to_bytes(32, "big"))
    return h.hexdigest()


# The only record fields _matches() and _result() read. The index
# stores the projection, not the whole record (2026-12-07): a record
# also carries version/path/input_image/sha256 plus writer extras
# (project, mask_used, sources, ...) that search never touches.
# record_for_file is a different path and keeps returning the full
# record — it never goes through here.
_SEARCH_FIELDS = ("prompt", "workflow", "seed", "steps", "width",
                  "height", "loras", "denoise", "parent_image",
                  "source_module", "ts")


def _project_record(record: dict) -> dict:
    """A new dict with only the searchable fields. Never mutates the
    input: the same record object is shared with _file_cache and the
    jsonl tail cache."""
    return {k: record.get(k) for k in _SEARCH_FIELDS}


def _assemble(entries_iter) -> tuple:
    """Assemble the index dict from a walked file stream, computing
    the fingerprint in the same single pass: no intermediate sorted
    list of tuples and no second sorted pass. Touches _file_cache
    (its own lock) but never reads or writes _index_cache, so a
    background refresh can build without disturbing the live
    snapshot — the swap happens in refresh(), atomically. Returns
    (fingerprint, {"entries", "indexed", "files"})."""
    by_sha, by_path = _jsonl_maps()
    entries: dict[str, dict] = {}
    total = 0
    nfiles = 0
    for bank, abspath, rel, mtime_ns, size in entries_iter:
        total = (total + _entry_digest(abspath, mtime_ns, size)) % (1 << 256)
        nfiles += 1
        _hash_db.note_seen(abspath)
        sha, embedded = _file_facts(abspath, mtime_ns, size)
        if sha is None:
            continue
        record = None
        source = None
        if embedded is not None:
            record, source = embedded, "embedded"
        elif sha in by_sha:
            record, source = by_sha[sha], "log"
        elif rel in by_path:
            record, source = by_path[rel], "log-path"
        elif os.path.basename(abspath) in by_path:
            record, source = by_path[os.path.basename(abspath)], "log-path"
        if record is None:
            continue
        record = _project_record(record)
        entry = entries.get(sha)
        if entry is None:
            entry = {"sha256": sha, "locations": [], "record": record,
                     "source": source,
                     "ts": record.get("ts") or ""}
            entries[sha] = entry
        entry["locations"].append({"bank": bank, "path": rel})
    # Primary location first: a gallery bank beats the library, so a
    # result opens where the user browses.
    for entry in entries.values():
        entry["locations"].sort(
            key=lambda loc: (0 if loc["bank"] != "library" else 1,
                             loc["path"]))
    return _fingerprint(total), {"entries": entries,
                                 "indexed": len(entries), "files": nfiles}


def _build_fresh(roots) -> tuple:
    """Walk + fingerprint + assemble in one streaming pass,
    cache-independent: the worker path for refresh(). It never reads
    _index_cache, so it always does the full walk — that is the point
    of a refresh."""
    return _assemble(_iter_images(roots))


def _publish(fingerprint, index, seconds) -> None:
    """Publish a freshly built index as the live snapshot, with its
    build time (TTL arithmetic) and summary. Wholesale swap under
    _index_lock — searches never see a half-built index."""
    global _index_cache
    with _index_lock:
        _index_cache = {"fingerprint": fingerprint, "index": index,
                        "built_at": time.monotonic(),
                        "summary": {"indexed": index.get("indexed", 0),
                                    "files": index.get("files", 0),
                                    "seconds": round(seconds, 2)}}


def _do_refresh(roots) -> dict:
    """Build a fresh index and swap it in atomically, returning the
    summary. Assumes the _refreshing flag is already held by the
    caller (refresh() or start_background_refresh()); it never
    touches the flag or the event itself."""
    t0 = time.time()
    fingerprint, index = _build_fresh(roots)
    _publish(fingerprint, index, time.time() - t0)
    _hash_db.end_refresh()
    summary = current_summary()
    return summary if summary is not None else {"indexed": 0, "files": 0,
                                                 "seconds": 0.0}


def _claim_or_wait():
    """(claimed, event): claim the refresh flag for the caller, or
    return the event to wait on when a refresh is already running.
    The one canonical rebuild entry — every path that starts a
    rebuild goes through here, so at most one walk ever runs."""
    global _refreshing
    with _index_lock:
        if _refreshing:
            return False, _refresh_finished
        _refreshing = True
        _refresh_finished.clear()
        return True, None


def is_refreshing() -> bool:
    """True while a rebuild is running (router + TTL trigger)."""
    with _index_lock:
        return _refreshing


def wait_refresh_finished(timeout=None) -> bool:
    """Wait for a running refresh; True when none is running."""
    return _refresh_finished.wait(timeout=timeout)


def current_summary() -> dict | None:
    """The last published refresh summary, or None when no snapshot
    exists yet."""
    with _index_lock:
        if _index_cache is None:
            return None
        return dict(_index_cache.get("summary") or {})


def _background_refresh(roots) -> None:
    """TTL-triggered rebuild worker: build + swap, log a failure,
    and always release the flag. A failed background rebuild leaves
    the old snapshot in place; searches never see the failure."""
    global _refreshing
    try:
        _do_refresh(roots)
    except Exception:
        log.exception("background provenance refresh failed")
    finally:
        with _index_lock:
            _refreshing = False
            _refresh_finished.set()


def start_background_refresh(roots) -> bool:
    """Start a rebuild in a daemon thread unless one is already
    running. Returns True when a rebuild was started."""
    claimed, _event = _claim_or_wait()
    if not claimed:
        return False
    threading.Thread(target=_background_refresh, args=(roots,),
                     daemon=True).start()
    return True


def build_index(roots, block=True) -> dict | None:
    """The index over the roots: {"entries", "indexed", "files"}.
    With block=True (the default, for direct callers like tests and
    scripts) the cold start waits for the first snapshot and falls
    back to an inline build. With block=False (the search path)
    a cold start starts the background rebuild and returns None at
    once: the caller answers "warming". Either way a search NEVER
    walks while a snapshot exists: it is served as-is until it is
    older than INDEX_TTL_S; past the TTL a background rebuild is
    kicked off and the stale snapshot keeps answering meanwhile. A
    refresh in progress owns the rebuild: a search serves the last
    published snapshot instead of starting a second walk — the
    snapshot is stale-but-consistent by construction (it is only
    ever replaced wholesale, under _index_lock). Waiting inline for
    the first walk blocked the endpoint thread for minutes
    (2026-12-11: a cold search over ~99k files hung the suite);
    the search path no longer waits. is_refreshing()/
    wait_refresh_finished() remain the way to observe the first
    build."""
    with _index_lock:
        snap = _index_cache
        if _refreshing:
            if snap is not None:
                return snap["index"]
            # No snapshot yet and a rebuild is running (cold start,
            # possibly via the startup warm): a non-blocking caller
            # answers "warming" instead of waiting out the walk.
            if not block:
                return None
            need_wait = True
            need_start = False
            stale = None
        elif snap is not None and \
                (time.monotonic() - (snap.get("built_at") or 0)) <= INDEX_TTL_S:
            return snap["index"]
        elif snap is not None:
            # TTL expired: rebuild in the background, serve stale.
            need_wait = False
            need_start = True
            stale = snap["index"]
        else:
            # Cold start: no snapshot at all.
            need_wait = False
            need_start = True
            stale = None
    if need_start:
        start_background_refresh(roots)  # no-op when one runs already
        if stale is not None:
            return stale
        # Cold start: block callers that asked to; the search path
        # (block=False) answers None (warming) at once.
        if not block:
            return None
        need_wait = True
    if need_wait:
        _refresh_finished.wait()
        with _index_lock:
            if _index_cache is not None:
                return _index_cache["index"]
        if not block:
            # The refresh failed before publishing: report warming
            # rather than blocking on an inline build.
            return None
        # Fall through and build inline, exactly as a blocking
        # caller would have without the background attempt.
    t0 = time.time()
    fingerprint, index = _build_fresh(roots)
    _publish(fingerprint, index, time.time() - t0)
    return index


def refresh(roots) -> dict:
    """Explicit rescan (POST /api/provenance/refresh): build a fresh
    index and swap it in atomically, returning
    {"indexed", "files", "seconds"}. The live cached index stays in
    place until the swap, so searches keep answering from the old
    snapshot while a background refresh runs — they never block
    behind the walk, and never start a second walk of their own
    (see build_index). If a refresh is already running (a
    TTL-triggered rebuild, or another caller), wait for it and
    return its summary instead of starting a second walk; if it
    failed before publishing and there is still no snapshot, build
    inline. The _refreshing flag is owned by this function: set for
    the duration of the build, cleared in the finally even on
    failure.

    Restored 2026-12-05 — #56's implementation was dropped in the
    #55 merge resolution and /refresh 500'd with AttributeError.
    The clear-then-rebuild shape is gone with it: clearing first
    would have left searches with no snapshot at all while the
    rebuild ran."""
    global _refreshing
    claimed, event = _claim_or_wait()
    while not claimed:
        event.wait()
        summary = current_summary()
        if summary is not None:
            return summary
        claimed, event = _claim_or_wait()
    try:
        return _do_refresh(roots)
    finally:
        with _index_lock:
            _refreshing = False
            _refresh_finished.set()


def _result(entry: dict) -> dict:
    """One search result: the record's searchable fields plus where
    the file currently lives."""
    rec = entry["record"]
    loc = entry["locations"][0]
    loras = rec.get("loras") or []
    return {
        "sha256": entry["sha256"],
        "bank": loc["bank"],
        "path": loc["path"],
        "locations": entry["locations"],
        "prompt": rec.get("prompt"),
        "workflow": rec.get("workflow"),
        "seed": rec.get("seed"),
        "steps": rec.get("steps"),
        "width": rec.get("width"),
        "height": rec.get("height"),
        "loras": loras if isinstance(loras, list) else [],
        "denoise": rec.get("denoise"),
        "parent_image": rec.get("parent_image"),
        "source_module": rec.get("source_module"),
        "source": entry["source"],
        "ts": entry["ts"],
    }


def _matches(entry: dict, q: str | None, seed: int | None,
             lora: str | None, workflow: str | None) -> bool:
    rec = entry["record"]
    if seed is not None and rec.get("seed") != seed:
        return False
    if lora:
        names = [ (lo.get("name") or "") for lo in (rec.get("loras") or [])
                  if isinstance(lo, dict) ]
        if not any(lora in n.lower() for n in names):
            return False
    if workflow:
        if workflow not in (rec.get("workflow") or "").lower():
            return False
    if q:
        hay = " ".join([
            rec.get("prompt") or "",
            rec.get("workflow") or "",
            rec.get("source_module") or "",
            " ".join((lo.get("name") or "") for lo in (rec.get("loras") or [])
                     if isinstance(lo, dict)),
            str(rec.get("seed") or ""),
        ]).lower()
        if q not in hay:
            return False
    return True


def search(roots, q: str | None = None, seed: int | None = None,
           lora: str | None = None, workflow: str | None = None,
           limit: int = 50) -> dict:
    """Global search over the index. Empty query + no filters browses
    the most recent records. Returns {"results", "count", "indexed"}."""
    index = build_index(roots, block=False)
    if index is None:
        # Cold start, first walk still running: answer at once so the
        # endpoint thread is never held by the initial build.
        return {"results": [], "count": 0, "indexed": 0, "warming": True}
    q = (q or "").strip().lower() or None
    lora = (lora or "").strip().lower() or None
    workflow = (workflow or "").strip().lower() or None
    limit = max(1, min(int(limit or 50), 200))
    hits = [e for e in index["entries"].values()
            if _matches(e, q, seed, lora, workflow)]
    hits.sort(key=lambda e: (e["ts"] or "", e["sha256"]), reverse=True)
    return {"results": [_result(e) for e in hits[:limit]],
            "count": len(hits), "indexed": index["indexed"]}


def record_for_file(abspath, log_paths=None) -> dict:
    """The provenance record for one file: embedded first, then the
    jsonl log (by the caller's path spellings, then by the file's
    sha256). Returns {"has_record", "source", "record", "sha256"} —
    has_record False is the honest no-record state, never an error.
    sha256 is None unless the hash was actually needed (by-sha lookup
    or no record): the lightbox call path pays this per image open,
    and a full-file sha256 over the /mnt mount serializes browsing
    (Q2, backend efficiency audit 2026-12-17). Callers that need the
    hash for an embedded/log-path record can hash on demand."""
    p = Path(abspath)
    embedded = read_embedded_record(p)
    if embedded is not None:
        return {"has_record": True, "source": "embedded",
                "record": embedded, "sha256": None}
    _by_sha, by_path = _jsonl_maps()
    for cand in (log_paths or []):
        rec = by_path.get(str(cand))
        if rec is not None:
            return {"has_record": True, "source": "log",
                    "record": rec, "sha256": None}
    sha = _sha256_file(p)
    if sha and sha in _by_sha:
        return {"has_record": True, "source": "log",
                "record": _by_sha[sha], "sha256": sha}
    return {"has_record": False, "source": "none",
            "record": None, "sha256": sha}
