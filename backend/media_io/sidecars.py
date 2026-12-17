"""Sidecar registry: every registered sidecar/ledger that references image
paths gets re-pointed by media_io.move()/copy() so references never dangle.

Design rule (from the design note + operator): the module does NOT
reimplement sidecar accessors — each adapter routes through the existing
reader/writer code:

  1. provenance hash cache  -> backend.provenance_hash_db.get/put
     (keyed path+mtime_ns+size; a move re-keys the row to the new path)
  2. dupe verdicts ledger   -> append-only note appended to the router's
     LEDGER (never read-modified; history untouched, same convention as
     routers/dupe._log_move_note)
  3. proposals store        -> family JSONs + index.json under DUPE_DATA,
     rewritten atomically (tmp + replace) exactly like
     routers/dupe._rewrite_moved_paths
  4. work-tag ledger        -> append-only 'repoint' entry in
     data/work-tags.jsonl (media_io.tags resolves repoints on read)

Adapter failures are collected as warnings and never break the file
operation itself.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import work_tags_ledger


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------- adapters ----

def _repoint_hash_cache(moves, warnings, context):
    """Re-key provenance hash cache rows (path+mtime_ns+size) to the new
    path via the existing get/put API."""
    try:
        from backend import provenance_hash_db as db
    except Exception as e:  # pragma: no cover
        warnings.append(f"hash cache unavailable: {e}")
        return
    for mv in moves:
        try:
            got = db.get(mv["from_abs"], mv["from_mtime_ns"], mv["from_size"])
            if got is None:
                continue                      # never cached; nothing to move
            sha, record = got
            new_stat = Path(mv["to_abs"]).stat()
            db.put(mv["to_abs"], new_stat.st_mtime_ns, new_stat.st_size,
                   sha, record)
            db.note_seen(mv["to_abs"])   # keep the new row through next prune
        except Exception as e:
            warnings.append(f"hash cache re-point failed for "
                            f"{mv['from_abs']}: {e}")


def _repoint_verdict_ledger(moves, warnings, context):
    """Append an audit note to the dupe verdicts ledger (append-only by
    design — existing records are never rewritten). One note per move
    batch, same shape as routers/dupe._log_move_note."""
    try:
        from backend.routers import dupe as dupe_mod
    except Exception as e:  # pragma: no cover
        warnings.append(f"verdict ledger unavailable: {e}")
        return
    ledger = Path(dupe_mod.LEDGER)
    label = (context or {}).get("note_label")
    if label is None:
        return                          # no ledger note requested
    if not ledger.parent.exists():
        return                          # ledger not provisioned; skip quietly
    note = label + ": " + "; ".join(
        f"{mv['from_rel']} -> {mv['to_rel']}" for mv in moves)
    entry = {"ts": _now_iso(), "family": (context or {}).get("family", ""),
             "members": {}, "note": note[:500]}
    try:
        with ledger.open("a") as fh:    # append-only by design
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        warnings.append(f"verdict ledger note failed: {e}")


def _rewrite_family_file(p: Path, new_rel_by_old: dict, warnings) -> bool:
    """Update one family JSON's member paths in place (atomic rewrite).
    Returns True when the file changed."""
    try:
        fam = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as e:
        warnings.append(f"family read failed {p.name}: {e}")
        return False
    changed = False
    for m in fam.get("members", []):
        rel = new_rel_by_old.get(m.get("path", ""))
        if rel:
            m["path"] = rel
            m["abs_path"] = rel
            changed = True
    if not changed:
        return False
    if fam.get("members"):
        fam["first_member"] = fam["members"][0].get("path", "")
    tmp = p.with_suffix(".json.tmp")
    try:
        tmp.write_text(json.dumps(fam, indent=1))
        tmp.replace(p)
    except OSError as e:
        warnings.append(f"family write failed {p.name}: {e}")
        return False
    return fam.get("id", "")


def _repoint_proposals(moves, warnings, context):
    """Re-point dupe family JSONs + index.json rows that reference the
    moved paths (same rewrite discipline as routers/dupe._rewrite_moved_paths)."""
    try:
        from backend.routers import dupe as dupe_mod
    except Exception as e:  # pragma: no cover
        warnings.append(f"proposals store unavailable: {e}")
        return
    dupe_data = Path(dupe_mod.DUPE_DATA)
    families_dir = dupe_data / "families"
    if not families_dir.is_dir():
        return
    new_rel_by_old = {mv["from_rel"]: mv["to_rel"] for mv in moves
                      if mv["from_rel"] != mv["to_rel"]}
    if not new_rel_by_old:
        return
    changed_ids = set()
    for p in sorted(families_dir.glob("*.json")):
        fid = _rewrite_family_file(p, new_rel_by_old, warnings)
        if fid:
            changed_ids.add(fid)
    if not changed_ids:
        return
    # index.json: refresh first_member for changed families (best-effort)
    try:
        idx = json.loads((dupe_data / "index.json").read_text())
        touched = False
        for row in idx.get("families", []):
            if row.get("id") in changed_ids:
                fp = families_dir / f"{row['id']}.json"
                try:
                    fam = json.loads(fp.read_text())
                except (OSError, json.JSONDecodeError):
                    continue
                if fam.get("members"):
                    row["first_member"] = fam["members"][0].get("path", "")
                    touched = True
        if touched:
            # unique tmp name (#70): a fixed "index.json.tmp" collides
            # across concurrent index writers and can rename a
            # half-written index
            itmp = dupe_data / f"index.json.tmp-{os.getpid()}-{time.time_ns()}"
            itmp.write_text(json.dumps(idx, indent=1))
            itmp.replace(dupe_data / "index.json")
    except (OSError, json.JSONDecodeError) as e:
        warnings.append(f"index first_member refresh failed: {e}")


def _repoint_work_tags(moves, warnings, context):
    """Append 'repoint' entries to the work-tags ledger; tags.get() follows
    the chain on read. Append-only, same JSONL conventions as the verdicts
    ledger."""
    ledger = work_tags_ledger()
    if not ledger.parent.exists():
        return
    try:
        with ledger.open("a") as fh:
            for mv in moves:
                if mv["from_abs"] == mv["to_abs"]:
                    continue
                fh.write(json.dumps({
                    "ts": _now_iso(), "event": "repoint",
                    "from": mv["from_abs"], "to": mv["to_abs"],
                }, ensure_ascii=False) + "\n")
    except OSError as e:
        warnings.append(f"work-tags repoint failed: {e}")


# ------------------------------------------------------------ registry ----

# Ordered; each adapter receives (moves, warnings, context).
ADAPTERS = [
    ("provenance_hash_cache", _repoint_hash_cache),
    ("dupe_verdicts_ledger", _repoint_verdict_ledger),
    ("dupe_proposals_store", _repoint_proposals),
    ("work_tags_ledger", _repoint_work_tags),
]


def repoint_all(moves: list[dict], context: dict | None = None) -> dict:
    """Run every registered sidecar adapter over a completed move batch.
    `moves` entries: {from_abs, to_abs, from_rel, to_rel}. Returns the
    per-sidecar status map for the structured report."""
    sidecars = {}
    for name, adapter in ADAPTERS:
        warns: list[str] = []
        try:
            adapter(moves, warns, context or {})
            sidecars[name] = {"ok": not warns, "warnings": warns}
        except Exception as e:                  # never break the operation
            sidecars[name] = {"ok": False, "warnings": [f"{type(e).__name__}: {e}"]}
    return sidecars


def register_hash_cache_entries(paths: list[str], warnings: list) -> None:
    """After a copy(): stage fresh hash-cache rows for the new paths so the
    cache stays warm without a full rescan. Best-effort."""
    try:
        from backend import provenance_hash_db as db
    except Exception as e:
        warnings.append(f"hash cache unavailable: {e}")
        return
    for p in paths:
        try:
            st = Path(p).stat()
            from .atomic import sha256_of
            db.put(p, st.st_mtime_ns, st.st_size, sha256_of(p), None)
        except OSError as e:
            warnings.append(f"hash cache stage failed for {p}: {e}")
