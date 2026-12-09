# SQLite sidecar hash cache for the provenance index.
#
# The in-memory _file_cache in provenance_index.py dies with the
# process, so every restart (and every refresh that outgrew it) paid
# a full sha256 re-hash of ~95k files. This module persists the same
# facts to disk: one row per (path, mtime_ns, size) holding the
# file's sha256 and its embedded provenance record (or NULL). A key
# is trusted ONLY when all three components match exactly — path
# alone is never trusted (a moved or rewritten file must re-hash;
# that is the cache-poisoning failure mode this schema exists to
# prevent). Row semantics are identical to the in-memory cache:
# whatever _file_facts would have computed is what is stored, so a
# hit and a miss are indistinguishable downstream.
#
# Storage: a single SQLite file next to the provenance log
# (<log dir>/provenance_hash_cache.db), overridable with
# ELLIEEDIT_PROVENANCE_HASH_DB. WAL mode, one shared connection
# guarded by one lock — the provenance refresh machinery already
# guarantees at most one walk runs at a time (the _refreshing flag),
# so there is exactly one writer and this never blocks on itself.
# Writes are batched (executemany every _BATCH rows) and committed
# when end_refresh() is called.
#
# Corruption is not the refresh's problem: any sqlite3.DatabaseError
# on open/read causes a silent delete-and-recreate of the file, and a
# failure during a read just misses (re-hash that file). The refresh
# can never fail because of this cache.
#
# Growth control: prune() runs at the end of a successful refresh —
# the walk streamed every live path into a temp table, and one
# DELETE removes rows for paths that no longer exist in the tree.
# The set is never materialised in Python memory (the 99k-path set
# retention the index deliberately avoids).

import json
import logging
import os
import sqlite3
import threading
from pathlib import Path

log = logging.getLogger("ellieedit.provenance_hash_db")

_BATCH = 512

_lock = threading.Lock()
_con: sqlite3.Connection | None = None
_db_path_used: str | None = None
_pending: list = []
_seen_batch: list = []


def db_path() -> Path:
    env = os.environ.get("ELLIEEDIT_PROVENANCE_HASH_DB")
    if env:
        return Path(env)
    from . import provenance as _prov
    return _prov.provenance_path().parent / "provenance_hash_cache.db"


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS hashes ("
        " path TEXT NOT NULL, mtime_ns INTEGER NOT NULL,"
        " size INTEGER NOT NULL, sha256 TEXT, embedded TEXT,"
        " PRIMARY KEY (path, mtime_ns, size))")
    con.commit()
    return con


def _open_locked() -> sqlite3.Connection | None:
    """The shared connection, opened lazily; None when the disk
    cache is unusable (the caller treats None as always-miss)."""
    global _con, _db_path_used
    path = db_path()
    if _con is not None and _db_path_used == str(path):
        return _con
    if _con is not None:
        try:
            _con.close()
        except sqlite3.Error:
            pass
        _con = None
    try:
        _con = _connect(path)
        _db_path_used = str(path)
        return _con
    except (sqlite3.DatabaseError, OSError):
        # Unusable file (corrupt, undrillable dir): one silent
        # recreate attempt, then give up for this process — misses
        # forever is correct, a failing refresh is not.
        log.warning("provenance hash cache unusable at %s; recreating",
                    path)
        try:
            path.unlink(missing_ok=True)
            _con = _connect(path)
            _db_path_used = str(path)
            return _con
        except (sqlite3.DatabaseError, OSError):
            log.warning("provenance hash cache disabled (%s)", path)
            _con = None
            _db_path_used = None
            return None


def _reset_locked() -> None:
    global _con, _db_path_used
    if _con is not None:
        try:
            _con.close()
        except sqlite3.Error:
            pass
    _con = None
    _db_path_used = None
    _pending.clear()
    _seen_batch.clear()


def get(path: str, mtime_ns: int, size: int):
    """(sha256, embedded record dict or None) for an exact
    (path, mtime_ns, size) match, or None on any miss — including
    mtime/size mismatch, unreadable row, or no cache at all."""
    try:
        with _lock:
            con = _open_locked()
            if con is None:
                return None
            row = con.execute(
                "SELECT sha256, embedded FROM hashes"
                " WHERE path=? AND mtime_ns=? AND size=?",
                (path, mtime_ns, size)).fetchone()
    except sqlite3.DatabaseError:
        with _lock:
            _reset_locked()
        return None
    if row is None:
        return None
    sha, embedded = row
    if sha is None:
        return None
    record = None
    if embedded is not None:
        try:
            record = json.loads(embedded)
        except (ValueError, TypeError):
            record = None
    return sha, record


def put(path: str, mtime_ns: int, size: int, sha: str | None,
        record) -> None:
    """Stage one row; flushed in batches, committed by end_refresh().
    A None sha (unreadable file) is NOT stored — the absence of a row
    is the miss that re-hashes it next time."""
    if sha is None:
        return
    try:
        embedded = None if record is None else json.dumps(
            record, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        embedded = None
    with _lock:
        _pending.append((path, mtime_ns, size, sha, embedded))
        if len(_pending) >= _BATCH:
            _flush_locked()


def _flush_locked() -> None:
    con = _open_locked()
    if con is None:
        _pending.clear()
        return
    try:
        con.executemany(
            "INSERT OR REPLACE INTO hashes"
            "(path, mtime_ns, size, sha256, embedded)"
            " VALUES(?,?,?,?,?)", _pending)
        con.commit()
    except sqlite3.DatabaseError:
        _reset_locked()
        return
    _pending.clear()


def note_seen(path: str) -> None:
    """Record a live path for this refresh's prune set (batched into
    the same temp table used by prune())."""
    with _lock:
        _seen_batch.append((path,))
        if len(_seen_batch) >= _BATCH:
            _flush_seen_locked()


def _flush_seen_locked() -> None:
    con = _open_locked()
    if con is None:
        _seen_batch.clear()
        return
    try:
        con.execute("CREATE TEMP TABLE IF NOT EXISTS live_paths"
                    " (path TEXT PRIMARY KEY)")
        con.executemany("INSERT OR IGNORE INTO live_paths VALUES(?)",
                        _seen_batch)
    except sqlite3.DatabaseError:
        _reset_locked()
        return
    _seen_batch.clear()


def end_refresh() -> None:
    """Finish a refresh: flush staged rows, prune paths that the walk
    did not see, commit. Best-effort — a prune failure leaves stale
    rows (bounded: only rows for deleted paths), never an error."""
    with _lock:
        if _seen_batch:
            _flush_seen_locked()
        if _pending:
            _flush_locked()
        con = _open_locked()
        if con is None:
            return
        try:
            con.execute("CREATE TEMP TABLE IF NOT EXISTS live_paths"
                        " (path TEXT PRIMARY KEY)")
            con.execute("DELETE FROM hashes WHERE path NOT IN"
                        " (SELECT path FROM live_paths)")
            con.execute("DELETE FROM live_paths")
            con.commit()
        except sqlite3.DatabaseError:
            log.warning("provenance hash cache prune failed",
                        exc_info=True)


def clear() -> None:
    """Test hook: drop every cached row and close the connection
    (the file itself stays; an empty cache re-fills honestly)."""
    with _lock:
        if _con is not None:
            try:
                _con.execute("DELETE FROM hashes")
                _con.commit()
            except sqlite3.DatabaseError:
                pass
        _reset_locked()
