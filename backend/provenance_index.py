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
# Where the index lives: in memory, rebuilt when its fingerprint
# changes. The fingerprint is (provenance-log mtime, the sorted
# (path, mtime_ns, size) of every image file under the roots), so a
# rebuild only happens when something actually changed — the same
# mtime-cache discipline as provenance.read_records and the thumbnail
# cache. Per-file hashes and embedded reads are cached by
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
import threading
import hashlib
import logging
import time
from pathlib import Path

from . import provenance as _prov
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
# fingerprint -> {"entries": {sha256: entry}, "indexed": int, "files": int}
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
    global _file_cache_bytes, _index_cache
    _file_cache_bytes = 0
    _index_cache = None


def _iter_images(roots):
    """(bank, abspath, relpath, mtime_ns, size) for every image file
    under the roots. Hidden files/dirs and the scratch dir are skipped."""
    out = []
    for bank, root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if p.suffix.lower() not in IMAGE_EXTS:
                continue
            try:
                rel = p.relative_to(root)
            except ValueError:
                continue
            if any(part.startswith(".") or part in SKIP_DIRS
                   for part in rel.parts):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((bank, p, rel.as_posix(), st.st_mtime_ns, st.st_size))
    return out


def _sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _file_facts(path: Path, mtime_ns: int, size: int):
    """(sha256, embedded record) for one file, cached by path+mtime+size.

    The cache is module-global and requests run in a threadpool, so the
    get/evict/set sequence is lock-guarded: without it, two concurrent
    searches race `next(iter(_file_cache))` against an insert and one
    dies with 'dictionary changed size during iteration' (seen live
    2026-12-04 16:48 as a Studio workflow-selection failure)."""
    key = (str(path), mtime_ns, size)
    global _file_cache_bytes
    with _file_cache_lock:
        hit = _file_cache.get(key)
        if hit is not None:
            return hit
        facts = (_sha256_file(path), read_embedded_record(path))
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


def _jsonl_maps():
    """(by_sha256, by_path): latest jsonl record per sha256 / per path."""
    by_sha: dict[str, dict] = {}
    by_path: dict[str, dict] = {}
    for rec in _prov.read_records():
        sha = rec.get("sha256")
        if isinstance(sha, str) and sha:
            by_sha[sha] = rec
        path = rec.get("path")
        if isinstance(path, str) and path:
            by_path[path] = rec
    return by_sha, by_path


def _fingerprint(files) -> str:
    """The cache key for a walked file list: a sha256 digest of
    (provenance-log mtime, the sorted (path, mtime_ns, size) of every
    image file). Computing it requires the walk — that is why a search
    never recomputes it while a refresh is running (see build_index).
    Only the digest is retained: the entries are hashed one by one
    from their repr (unambiguous — repr escapes anything a filename
    could hold), so the stored key is 64 chars no matter how large
    the library is."""
    log_path = _prov.provenance_path()
    try:
        log_mtime = log_path.stat().st_mtime
    except OSError:
        log_mtime = -1.0
    h = hashlib.sha256()
    h.update(repr((str(log_path), log_mtime)).encode())
    for entry in sorted((str(p), m, s) for _b, p, _r, m, s in files):
        h.update(repr(entry).encode())
    return h.hexdigest()


def _assemble(files, fingerprint) -> dict:
    """Assemble the index dict from a walked file list. Touches
    _file_cache (its own lock) but never reads or writes _index_cache,
    so a background refresh can build without disturbing the live
    snapshot — the swap happens in refresh(), atomically."""
    by_sha, by_path = _jsonl_maps()
    entries: dict[str, dict] = {}
    for bank, abspath, rel, mtime_ns, size in files:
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
        elif abspath.name in by_path:
            record, source = by_path[abspath.name], "log-path"
        if record is None:
            continue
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
    return {"entries": entries, "indexed": len(entries),
            "files": len(files)}


def _build_fresh(roots) -> tuple:
    """Walk + fingerprint + assemble, cache-independent: the worker
    path for refresh(). It never reads _index_cache, so it always
    does the full walk — that is the point of a refresh."""
    files = _iter_images(roots)
    fingerprint = _fingerprint(files)
    return fingerprint, _assemble(files, fingerprint)


def build_index(roots) -> dict:
    """The index over the roots: {"entries", "indexed", "files"}.
    Entries are keyed by sha256; each carries its locations
    [{bank, path}], the winning record, and where it came from.

    A refresh in progress owns the rebuild: a search serves the last
    published snapshot instead of walking the tree a second time —
    the snapshot is stale-but-consistent by construction (it is only
    ever replaced wholesale, under _index_lock). A search that
    arrives with no snapshot at all while a refresh runs waits for
    the rebuild to finish rather than duplicating a 60s walk; the
    event is always set in refresh()'s finally, even on failure, so
    the wait is bounded by the rebuild itself."""
    global _index_cache
    with _index_lock:
        if _refreshing:
            if _index_cache is not None:
                return _index_cache["index"]
            wait_event = _refresh_finished
        else:
            wait_event = None
    if wait_event is not None:
        wait_event.wait()
        with _index_lock:
            if _index_cache is not None:
                return _index_cache["index"]
        # The refresh failed before publishing: fall through and
        # build inline, exactly as a search would have without it.
    files = _iter_images(roots)
    fingerprint = _fingerprint(files)
    with _index_lock:
        if _index_cache and _index_cache.get("fingerprint") == fingerprint:
            return _index_cache["index"]
    index = _assemble(files, fingerprint)
    with _index_lock:
        _index_cache = {"fingerprint": fingerprint, "index": index}
    return index


def refresh(roots) -> dict:
    """Explicit rescan (POST /api/provenance/refresh): build a fresh
    index and swap it in atomically, returning
    {"indexed", "files", "seconds"}. The live cached index stays in
    place until the swap, so searches keep answering from the old
    snapshot while a background refresh runs — they never block
    behind the walk, and never start a second walk of their own
    (see build_index). The _refreshing flag is owned by this
    function: set for the duration of the build, cleared in the
    finally even on failure.

    Restored 2026-12-05 — #56's implementation was dropped in the
    #55 merge resolution and /refresh 500'd with AttributeError.
    The clear-then-rebuild shape is gone with it: clearing first
    would have left searches with no snapshot at all while the
    rebuild ran."""
    global _index_cache, _refreshing
    t0 = time.time()
    with _index_lock:
        _refreshing = True
        _refresh_finished.clear()
    try:
        fingerprint, index = _build_fresh(roots)
        with _index_lock:
            _index_cache = {"fingerprint": fingerprint, "index": index}
        return {"indexed": index.get("indexed", 0),
                "files": index.get("files", 0),
                "seconds": round(time.time() - t0, 2)}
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
    index = build_index(roots)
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
    has_record False is the honest no-record state, never an error."""
    p = Path(abspath)
    sha = _sha256_file(p)
    embedded = read_embedded_record(p)
    if embedded is not None:
        return {"has_record": True, "source": "embedded",
                "record": embedded, "sha256": sha}
    _by_sha, by_path = _jsonl_maps()
    for cand in (log_paths or []):
        rec = by_path.get(str(cand))
        if rec is not None:
            return {"has_record": True, "source": "log",
                    "record": rec, "sha256": sha}
    if sha and sha in _by_sha:
        return {"has_record": True, "source": "log",
                "record": _by_sha[sha], "sha256": sha}
    return {"has_record": False, "source": "none",
            "record": None, "sha256": sha}
