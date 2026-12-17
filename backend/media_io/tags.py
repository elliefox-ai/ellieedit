"""media_io.tags — persistence seam only (stub). Named work tags backed by
an append-only JSONL ledger (data/work-tags.jsonl, env
ELLIEEDIT_WORK_TAGS), same append conventions as the dupe verdicts ledger:
existing entries are never rewritten; latest entry wins on read; moves
append 'repoint' entries that get() follows.

No UI tonight — just get/set/remove over the ledger.
"""

import builtins
import json
import os
import threading
from pathlib import Path

from .config import work_tags_ledger
from .atomic import atomic_write_text


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


_LOCK = threading.Lock()


def _append(entry: dict) -> None:
    # One locked, fsynced append per entry: a queue clear racing a tag
    # set can interleave entries but never tear a line.
    with _LOCK:
        ledger = work_tags_ledger()
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a") as fh:        # append-only by design
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def _resolve_path(path: str, entries: list[dict]) -> str:
    """Follow the latest 'repoint' chain to the ORIGINAL key for path
    (set/remove entries are keyed by the pre-move path; a query for the
    post-move path walks the chain backwards)."""
    cur = str(path)
    for _ in range(len(entries) + 1):        # bounded: no cycle hangs us
        prev = cur
        for e in entries:
            if e.get("event") == "repoint" and e.get("to") == cur:
                cur = e.get("from", cur)
                break
        if prev == cur:
            break
    return cur


def _read_entries() -> list[dict]:
    ledger = work_tags_ledger()
    out = []
    try:
        for line in ledger.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return out


def get(path: str) -> dict:
    entries = _read_entries()
    key = _resolve_path(str(path), entries)
    tags: list[str] = []
    for e in entries:
        if e.get("event") != "repoint" and e.get("path") == key:
            tags = list(e.get("tags", []))   # latest entry wins
    return {"path": key, "tags": tags}


def set(path: str, tags: list[str]) -> dict:
    tags = sorted({str(t) for t in tags})
    _append({"ts": _now_iso(), "event": "set", "path": str(path), "tags": tags})
    return {"path": str(path), "tags": tags}


def remove(path: str, tag: str) -> dict:
    cur = get(path)
    tags = [t for t in cur["tags"] if t != str(tag)]
    _append({"ts": _now_iso(), "event": "remove", "path": cur["path"],
             "tags": tags, "removed": str(tag)})
    return {"path": cur["path"], "tags": tags}


def all_tagged() -> list[dict]:
    """Every CURRENT tagged path: latest-entry-wins per original ledger
    key (merge-default `set` entries already record the merged result,
    so the fold is plain latest-wins), then each key follows its
    repoint chain FORWARD to the post-move path — the exact inverse of
    get()'s backward walk. Two keys forwarding to the same path union
    their tags (a moved file tagged under both keys is one queue
    item). Read-only; moved files surface at their new location, never
    their old key. This is the universal queue query's source: no
    folder/bank scoping happens here."""
    entries = _read_entries()
    latest: dict[str, list[str]] = {}
    for e in entries:
        if e.get("event") == "repoint" or not e.get("path"):
            continue
        latest[e.get("path")] = list(e.get("tags", []))

    # Forward repoint map, latest repoint per source wins.
    forward_map: dict[str, str] = {}
    for e in entries:
        if e.get("event") == "repoint" and e.get("from") and e.get("to"):
            forward_map[e["from"]] = e["to"]

    def _forward(key: str) -> str:
        cur, seen = key, builtins.set()
        while cur in forward_map and cur not in seen:
            seen.add(cur)
            cur = forward_map[cur]
        return cur

    merged: dict[str, list[str]] = {}
    for k, t in latest.items():
        if not t:
            continue
        dest = _forward(k)
        merged[dest] = sorted(builtins.set(merged.get(dest, [])) | builtins.set(t))
    return [{"path": p, "tags": t} for p, t in sorted(merged.items())]


def names_in_use() -> list[str]:
    """Tag names carried by at least one current assignment, sorted.
    Keeps pre-registry assignments addressable if the seed config
    changes (no migration)."""
    return sorted(builtins.set(t for row in all_tagged() for t in row["tags"]))


def all_with_tag(tag: str) -> list[dict]:
    """Reverse lookup (FaceCycle queue, step 4): every CURRENT path
    whose latest tag set contains `tag`."""
    return [row for row in all_tagged() if str(tag) in row["tags"]]
