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
# Where the index lives: PERSISTED in a sqlite sidecar,
# ``data/provenance-index.db`` (env ``ELLIEEDIT_PROVENANCE_INDEX_PATH``),
# next to the provenance log — NOT in memory. The old design rebuilt
# the whole index in memory whenever its fingerprint changed: a full
# ``rglob`` walk + per-file stat over the DrvFs mount, a 99k-entry
# fingerprint tuple, and a sha256 + embedded-record read per touched
# file, all retained as nested dicts. On the box that measured
# 67 MB -> 860 MB RSS in 22 minutes of browsing after a cold restart,
# and it is the mechanism behind the 3.6 GB (it grew with browsing,
# not rendering). This design keeps the per-file facts and the
# searchable entries in sqlite and answers search with SQL:
#   - ``files``: one row per image file — (path, bank, rel, basename,
#     size, mtime_ns, sha256, embedded record JSON). Keyed by path;
#     a row is valid while size+mtime_ns match the file, exactly the
#     (path, mtime_ns, size) key the old in-memory ``_file_cache``
#     used. The embedded record IS persisted per file: the winner
#     rule is per-file precedence in walk order (embedded, then
#     log-by-sha, then log-by-path), so an exact rebuild without
#     re-reading every file's PNG chunks needs the per-file record
#     on disk. Disk, not RAM, pays for it (~1 KB per recorded file).
#   - ``entries``: one row per sha256 with a record — the winning
#     record (JSON) + source + ts + denormalised search columns
#     (prompt, workflow, seed, loras_text, source_module) + the
#     locations JSON. Search is a SQL query over this table: no tree
#     walk, no materialised index, one page of rows at a time.
#   - Rebuild is a stat-only diff walk: the walk stats files, rows
#     whose size+mtime_ns still match are reused verbatim, and only
#     new/changed files are hashed + read. Entries are then recomputed
#     by streaming the ``files`` table grouped by sha256 — no file
#     I/O, no hashing — with the same winner rule the old build used.
#   - Search NEVER triggers a full-tree walk: it queries the sidecar
#     as built, and only runs a rebuild on a cold start (no store yet,
#     or the roots changed). Freshness after that is an explicit
#     refresh (``POST /api/provenance/refresh``) — see the router.
#     The full materialised index (``build_index``) remains for dedup
#     tooling and tests; it is NOT on the request path.
#
# Bounds (the sibling branch's 64 MB ``_file_cache`` byte budget,
# re-applied): the in-memory ``_file_cache`` that budget bounded no
# longer exists — nothing in this module retains per-file facts or
# entries in memory. The new in-memory side is the sqlite page cache,
# explicitly capped at the same 64 MB (``PRAGMA cache_size``), plus
# one search page (at most 200 rows) and the transient per-rebuild
# working set (the walked path set + the jsonl maps, freed after the
# call). At merge, the sibling branch's ``_file_cache`` budget code is
# superseded — the constant survives here as the page-cache cap.
#
# Store discipline (mirrors the dupe stores, backend/dupe_scan.py
# ``HashStore`` and backend/cluster_engine.py ``StoreV2``: sqlite,
# path-keyed rows, (size, mtime) validity, a schema version in
# ``store_meta``, "missing field -> recompute, never an error"):
# a missing or corrupt sidecar rebuilds cleanly from scratch and
# never fails a request; a schema mismatch retires the old rows
# wholesale. A fresh sqlite connection is opened per operation and
# a module lock serialises store access. Roots are the gallery banks
# + the library root; the gallery scratch dir (``ellieedit_tmp``) is
# never indexed — search results are real images, not intermediates.
#
# Record precedence for one file, highest first:
#   1. embedded record in the file itself ("embedded");
#   2. latest jsonl record with the same sha256 ("log");
#   3. latest jsonl record for the file's path ("log-path").
# A file with no record in any of those is not in the index at all —
# the per-file endpoint reports that honestly instead.

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

from . import provenance as _prov
from .provenance_embed import read_embedded_record

log = logging.getLogger("ellieedit.provenance_index")

REPO = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = 1
# The 64 MB byte budget, re-applied: the old in-memory _file_cache is
# gone, so the budget now caps the sqlite page cache — the only
# retained in-memory side of the store. (PRAGMA cache_size is negative
# KiB: -65536 == 64 MiB.)
_STORE_PAGE_CACHE_KIB = 64 * 1024

IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
SKIP_DIRS = {"ellieedit_tmp"}  # gallery scratch — never shown, never indexed

# The store is opened fresh per operation; one lock serialises access
# (rebuilds write, searches read). The stat walk itself runs outside
# the lock — only the sqlite reconcile holds it.
_store_lock = threading.RLock()


def index_path() -> Path:
    """Sidecar location: data/provenance-index.db next to the
    provenance log, env-overridable like ELLIEEDIT_PROVENANCE_PATH."""
    return Path(os.environ.get(
        "ELLIEEDIT_PROVENANCE_INDEX_PATH",
        str(REPO / "data" / "provenance-index.db")))


def _init_store(con: sqlite3.Connection) -> None:
    """Create the schema if absent; retire rows wholesale on a schema
    mismatch (same discipline as cluster_engine.StoreV2)."""
    con.execute("PRAGMA cache_size = %d" % (-_STORE_PAGE_CACHE_KIB))
    con.execute("CREATE TABLE IF NOT EXISTS store_meta "
                "(k TEXT PRIMARY KEY, v TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS files ("
                " path TEXT PRIMARY KEY, bank TEXT NOT NULL,"
                " rel TEXT NOT NULL, basename TEXT NOT NULL,"
                " size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,"
                " sha256 TEXT, embedded TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS files_sha "
                "ON files(sha256)")
    con.execute("CREATE TABLE IF NOT EXISTS entries ("
                " sha256 TEXT PRIMARY KEY, record TEXT NOT NULL,"
                " source TEXT NOT NULL, ts TEXT NOT NULL,"
                " prompt TEXT NOT NULL DEFAULT '',"
                " workflow TEXT NOT NULL DEFAULT '',"
                " seed INTEGER, seed_text TEXT NOT NULL DEFAULT '',"
                " loras_text TEXT NOT NULL DEFAULT '',"
                " source_module TEXT NOT NULL DEFAULT '',"
                " locations TEXT NOT NULL)")
    con.execute("CREATE INDEX IF NOT EXISTS entries_ts "
                "ON entries(ts DESC)")
    row = con.execute(
        "SELECT v FROM store_meta WHERE k='schema'").fetchone()
    if row is None:
        con.execute("INSERT INTO store_meta(k,v) VALUES('schema',?)",
                    (str(SCHEMA_VERSION),))
        con.commit()
    elif row[0] != str(SCHEMA_VERSION):
        con.execute("DELETE FROM files")
        con.execute("DELETE FROM entries")
        con.execute("DELETE FROM store_meta")
        con.execute("INSERT INTO store_meta(k,v) VALUES('schema',?)",
                    (str(SCHEMA_VERSION),))
        con.commit()


def _connect() -> sqlite3.Connection:
    """A fresh connection to the sidecar. A corrupt sidecar is deleted
    and recreated — a missing/corrupt store rebuilds from scratch and
    never fails a request."""
    path = index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        con = sqlite3.connect(str(path))
        _init_store(con)
        return con
    except sqlite3.DatabaseError:
        log.warning("provenance index sidecar corrupt, rebuilding: %s",
                    path, exc_info=True)
        try:
            con.close()
        except Exception:
            pass
        try:
            path.unlink()
        except OSError:
            pass
        con = sqlite3.connect(str(path))
        _init_store(con)
        return con


def clear_caches():
    """Compatibility shim: the old in-memory _file_cache / _index_cache
    no longer exist (the sidecar IS the cache), so there is nothing
    to clear. Tests call this between cases; the sidecar itself is
    isolated per test via ELLIEEDIT_PROVENANCE_INDEX_PATH and is
    deliberately NOT deleted here — persistence across calls is the
    point of the store."""
    return None


def _roots_signature(roots) -> str:
    return json.dumps([[b, str(r)] for b, r in roots],
                      ensure_ascii=False)


def _iter_images(roots):
    """Yield (bank, abspath, relpath, mtime_ns, size) for every image
    file under the roots, lazily — the rebuild streams this, it never
    holds the whole tree in a list. Hidden files/dirs and the scratch
    dir are skipped."""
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
            yield (bank, p, rel.as_posix(), st.st_mtime_ns, st.st_size)


def _sha256_file(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _read_facts(path: Path):
    """(sha256, embedded record) for one file, computed fresh — no
    in-memory cache; the sidecar is the cache. A file that cannot be
    hashed yields (None, embedded-or-None) and is skipped as an index
    entry, exactly as the old _file_facts behaved."""
    return (_sha256_file(path), read_embedded_record(path))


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


def _recompute_entries(con, roots, by_sha, by_path):
    """Recompute the entries table from the files table, streaming
    grouped by sha256 — one sha's files at a time, no file I/O, no
    hashing. The winner rule is the old build's: files in walk order
    (roots order, then rel), first file with a record wins, per-file
    precedence embedded > log-by-sha > log-by-path. Writes go through
    a second connection: sqlite cursors must not interleave writes
    with a streaming read on the same connection. Returns the entry
    count."""
    if roots:
        order = "CASE bank " + " ".join(
            "WHEN ? THEN %d" % i for i in range(len(roots))) + \
            " ELSE %d END" % len(roots)
        params = [b for b, _r in roots]
    else:
        order = "1"
        params = []
    cur = con.execute(
        "SELECT sha256, bank, rel, basename, embedded FROM files "
        "ORDER BY sha256, " + order + ", rel", params)
    wcon = _connect()
    try:
        indexed = 0
        current_sha = None
        group = []  # [(bank, rel, basename, embedded-dict-or-None)]
        for sha, bank, rel, basename, embedded_json in cur:
            if sha is None:
                continue
            if sha != current_sha:
                if current_sha is not None:
                    indexed += _upsert_entry(
                        wcon, current_sha, group, by_sha, by_path)
                current_sha = sha
                group = []
            group.append((bank, rel, basename,
                          json.loads(embedded_json)
                          if embedded_json else None))
        if current_sha is not None:
            indexed += _upsert_entry(wcon, current_sha, group,
                                     by_sha, by_path)
        # Entries whose sha has no files at all (deleted since the last
        # build) drop out. NOT EXISTS, not NOT IN: a files row with a
        # NULL sha256 (a file that failed to hash) would make NOT IN
        # match nothing at all, and stale entries would survive
        # forever.
        wcon.execute("DELETE FROM entries WHERE NOT EXISTS "
                     "(SELECT 1 FROM files "
                     "WHERE files.sha256 = entries.sha256)")
        wcon.commit()
    finally:
        wcon.close()
    return indexed


def _upsert_entry(con, sha, group, by_sha, by_path) -> int:
    """Write (or delete) one sha's entry row from its files group.
    Returns 1 when the entry exists, 0 when no file has a record."""
    record = None
    source = None
    locations = []
    for bank, rel, basename, embedded in group:
        rec = None
        src = None
        if embedded is not None:
            rec, src = embedded, "embedded"
        elif sha in by_sha:
            rec, src = by_sha[sha], "log"
        elif rel in by_path:
            rec, src = by_path[rel], "log-path"
        elif basename in by_path:
            rec, src = by_path[basename], "log-path"
        if rec is None:
            continue
        if record is None:
            record, source = rec, src
        locations.append({"bank": bank, "path": rel})
    if record is None:
        con.execute("DELETE FROM entries WHERE sha256=?", (sha,))
        return 0
    loras = record.get("loras") or []
    names = [(lo.get("name") or "") for lo in loras
             if isinstance(lo, dict)]
    seed = record.get("seed")
    con.execute(
        "INSERT OR REPLACE INTO entries"
        "(sha256, record, source, ts, prompt, workflow, seed, seed_text,"
        " loras_text, source_module, locations) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (sha, json.dumps(record, ensure_ascii=False),
         source, record.get("ts") or "",
         record.get("prompt") or "", record.get("workflow") or "",
         seed if isinstance(seed, int) else None,
         str(seed) if seed else "",
         "\x1f".join(names), record.get("source_module") or "",
         json.dumps(locations, ensure_ascii=False)))
    return 1


def _rebuild(roots) -> dict:
    """Incremental rebuild, persisted. The walk stats files; rows
    whose size+mtime_ns still match are reused verbatim, and only
    new/changed files are hashed + read. Entries are recomputed by
    streaming the files table (no file I/O). Returns
    {"files", "indexed", "hashed", "reused", "seconds"}."""
    t0 = time.time()
    sig = _roots_signature(roots)
    walked = {}  # str(path) -> (bank, rel, basename, mtime_ns, size)
    for bank, abspath, rel, mtime_ns, size in _iter_images(roots):
        walked[str(abspath)] = (bank, rel, abspath.name,
                                mtime_ns, size)
    hashed = reused = 0
    with _store_lock:
        con = _connect()
        try:
            stored = {row[0]: row[1:] for row in con.execute(
                "SELECT path, bank, rel, basename, size, mtime_ns,"
                " sha256, embedded FROM files")}
            for path, (bank, rel, basename, mtime_ns, size) in \
                    walked.items():
                row = stored.get(path)
                if (row is not None and row[3] == size
                        and row[4] == mtime_ns):
                    reused += 1
                    # Same bytes, but the bank/rel may have moved with
                    # a roots change — refresh the location, no re-hash.
                    if row[0:3] != (bank, rel, basename):
                        con.execute(
                            "UPDATE files SET bank=?, rel=?,"
                            " basename=? WHERE path=?",
                            (bank, rel, basename, path))
                    continue
                sha, embedded = _read_facts(Path(path))
                con.execute(
                    "INSERT OR REPLACE INTO files"
                    "(path, bank, rel, basename, size, mtime_ns,"
                    " sha256, embedded) VALUES(?,?,?,?,?,?,?,?)",
                    (path, bank, rel, basename, size, mtime_ns, sha,
                     json.dumps(embedded, ensure_ascii=False)
                     if embedded is not None else None))
                hashed += 1
            for path in stored:
                if path not in walked:
                    con.execute("DELETE FROM files WHERE path=?", (path,))
            # Commit the files reconcile before the entries recompute:
            # its write connection must see the reconciled files table.
            con.commit()
            by_sha, by_path = _jsonl_maps()
            indexed = _recompute_entries(con, roots, by_sha, by_path)
            con.execute("INSERT OR REPLACE INTO store_meta(k,v)"
                        " VALUES('roots',?)", (sig,))
            con.execute("INSERT OR REPLACE INTO store_meta(k,v)"
                        " VALUES('files',?)", (str(len(walked)),))
            con.execute("INSERT OR REPLACE INTO store_meta(k,v)"
                        " VALUES('indexed',?)", (str(indexed),))
            con.commit()
        finally:
            con.close()
    return {"files": len(walked), "indexed": indexed,
            "hashed": hashed, "reused": reused,
            "seconds": round(time.time() - t0, 2)}


def refresh(roots) -> dict:
    """Explicit refresh: run the incremental rebuild now and return
    its summary. This is the freshness trigger — search itself only
    rebuilds on a cold start, never on routine browsing."""
    return _rebuild(roots)


def build_index(roots) -> dict:
    """The index over the roots: {"entries", "indexed", "files"}.
    Entries are keyed by sha256; each carries its locations
    [{bank, path}], the winning record, and where it came from.
    This MATERIALISES the whole index in memory — it exists for
    dedup tooling and tests, not the request path. Search queries
    the sidecar with SQL instead and never calls this."""
    summary = _rebuild(roots)
    entries: dict[str, dict] = {}
    with _store_lock:
        con = _connect()
        try:
            for sha, record_json, source, ts, locations_json in \
                    con.execute("SELECT sha256, record, source, ts,"
                                " locations FROM entries"):
                entries[sha] = {
                    "sha256": sha,
                    "locations": json.loads(locations_json),
                    "record": json.loads(record_json),
                    "source": source,
                    "ts": ts,
                }
        finally:
            con.close()
    return {"entries": entries, "indexed": summary["indexed"],
            "files": summary["files"]}


def _needs_build(roots) -> bool:
    """True when the sidecar was never built, or was built for
    different roots. A cheap meta read — no walk to detect."""
    try:
        con = _connect()
        try:
            row = con.execute(
                "SELECT v FROM store_meta WHERE k='roots'").fetchone()
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return True
    return row is None or row[0] != _roots_signature(roots)


def _like_param(value: str) -> str:
    """One LIKE substring operand: wildcards escaped, wrapped in %."""
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%") \
        .replace("_", "\\_") + "%"


def _search_rows(con, q, seed, lora, workflow, limit):
    """The search page + total count, straight from the entries
    table. q is a substring over prompt, workflow, source module,
    LoRA names and the seed text, exactly as the old in-memory
    matcher; seed is exact; lora/workflow are substrings."""
    conds = []
    params: list = []
    if seed is not None:
        conds.append("seed = ?")
        params.append(seed)
    if lora:
        conds.append("lower(loras_text) LIKE ? ESCAPE '\\'")
        params.append(_like_param(lora))
    if workflow:
        conds.append("lower(workflow) LIKE ? ESCAPE '\\'")
        params.append(_like_param(workflow))
    if q:
        pat = _like_param(q)
        conds.append(
            "(lower(prompt) LIKE ? ESCAPE '\\'"
            " OR lower(workflow) LIKE ? ESCAPE '\\'"
            " OR lower(source_module) LIKE ? ESCAPE '\\'"
            " OR lower(loras_text) LIKE ? ESCAPE '\\'"
            " OR seed_text LIKE ? ESCAPE '\\')")
        params.extend([pat] * 5)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    total = con.execute(
        "SELECT COUNT(*) FROM entries " + where, params).fetchone()[0]
    rows = con.execute(
        "SELECT sha256, record, source, ts, locations FROM entries "
        + where + " ORDER BY ts DESC, sha256 DESC LIMIT ?",
        params + [limit]).fetchall()
    return total, rows


def _result(sha: str, record: dict, source: str, ts: str,
            locations: list) -> dict:
    """One search result: the record's searchable fields plus where
    the file currently lives."""
    loc = locations[0]
    loras = record.get("loras") or []
    return {
        "sha256": sha,
        "bank": loc["bank"],
        "path": loc["path"],
        "locations": locations,
        "prompt": record.get("prompt"),
        "workflow": record.get("workflow"),
        "seed": record.get("seed"),
        "steps": record.get("steps"),
        "width": record.get("width"),
        "height": record.get("height"),
        "loras": loras if isinstance(loras, list) else [],
        "denoise": record.get("denoise"),
        "parent_image": record.get("parent_image"),
        "source_module": record.get("source_module"),
        "source": source,
        "ts": ts,
    }


def search(roots, q: str | None = None, seed: int | None = None,
           lora: str | None = None, workflow: str | None = None,
           limit: int = 50) -> dict:
    """Global search over the index. Empty query + no filters browses
    the most recent records. Returns {"results", "count", "indexed"}.
    The query runs against the persisted sidecar — it NEVER walks the
    tree. The only build it can trigger is a cold start (no store yet,
    or different roots); routine browsing reuses the sidecar as built,
    and freshness comes from an explicit refresh."""
    q = (q or "").strip().lower() or None
    lora = (lora or "").strip().lower() or None
    workflow = (workflow or "").strip().lower() or None
    limit = max(1, min(int(limit or 50), 200))
    if _needs_build(roots):
        _rebuild(roots)
    with _store_lock:
        con = _connect()
        try:
            total, rows = _search_rows(con, q, seed, lora, workflow,
                                       limit)
            indexed = con.execute(
                "SELECT COUNT(*) FROM entries").fetchone()[0]
        finally:
            con.close()
    return {"results": [_result(sha, json.loads(record_json), source,
                                ts, json.loads(locations_json))
                        for sha, record_json, source, ts,
                        locations_json in rows],
            "count": total, "indexed": indexed}


def record_for_file(abspath, log_paths=None) -> dict:
    """The provenance record for one file: embedded first, then the
    jsonl log (by the caller's path spellings, then by the file's
    sha256). Returns {"has_record", "source", "record", "sha256"} —
    has_record False is the honest no-record state, never an error.
    Single-file by design: it hashes and reads this one file only
    and never touches the index or the tree."""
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
