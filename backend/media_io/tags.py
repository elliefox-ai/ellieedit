"""media_io.tags — persistence seam only (stub). Named work tags backed by
an append-only JSONL ledger (data/work-tags.jsonl, env
ELLIEEDIT_WORK_TAGS), same append conventions as the dupe verdicts ledger:
existing entries are never rewritten; latest entry wins on read; moves
append 'repoint' entries that get() follows.

No UI tonight — just get/set/remove over the ledger.
"""

import json
from pathlib import Path

from .config import work_tags_ledger
from .atomic import atomic_write_text


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _append(entry: dict) -> None:
    ledger = work_tags_ledger()
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a") as fh:            # append-only by design
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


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


def all_with_tag(tag: str) -> list[dict]:
    """Reverse lookup (FaceCycle queue, step 4): every CURRENT path whose
    latest tag set contains `tag`. Latest-entry-wins per original ledger key,
    then each key follows its repoint chain FORWARD to the post-move path —
    the exact inverse of get()'s backward walk. Read-only over the ledger;
    moved files surface at their new location, never their old key."""
    entries = _read_entries()
    latest: dict[str, list[str]] = {}
    for e in entries:
        if e.get("event") == "repoint":
            continue
        latest[e.get("path")] = list(e.get("tags", []))

    def _forward(key: str) -> str:
        cur = key
        for _ in range(len(entries) + 1):     # bounded: no cycle hangs us
            nxt = None
            for e in entries:
                if e.get("event") == "repoint" and e.get("from") == cur:
                    nxt = e.get("to", cur)
                    break
            if nxt is None:
                break
            cur = nxt
        return cur

    return [{"path": _forward(k), "tags": t}
            for k, t in latest.items() if str(tag) in t]
