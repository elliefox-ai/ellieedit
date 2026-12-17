"""media_io.registry — writable work-tag name registry (2026-12-16).

The named set used to be closed/config-level; work queues let the
operator add a tag on the fly from the picker. Names live in their own
append-only JSONL (data/work-tag-names.jsonl, env
ELLIEEDIT_WORK_TAG_REGISTRY), one entry per creation:

    {ts, event:"add", name}

Assignments are untouched: they stay in the work-tags ledger, same
shapes, same fold (ARCHITECTURE.md). The effective named set is
config seeds + registry adds (creation order) + names already in use
in the ledger — so existing assignments keep working even if the seed
config changes, with no migration. Human-entered only; nothing here
ever invents a name. Rename/delete are deliberately not implemented
(deferred): an append-only registry makes them a fold question, and a
typo'd tag with zero assignments is harmless.
"""

import json
import os
import re
import threading

from .config import work_tag_registry

_LOCK = threading.Lock()

MAX_NAME_LEN = 40
# Letters/digits to start, then word chars, spaces, and a small
# punctuation set. No path separators, no leading punctuation, no
# control characters — a name is a label, never a path fragment.
_NAME_RE = re.compile(r"^[^\W_][\w &'+-]*$", re.UNICODE)


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def validate_name(raw) -> str:
    """Normalize + validate an operator-typed tag name. Raises
    ValueError with an operator-readable reason."""
    name = " ".join(str(raw or "").split())
    if not name:
        raise ValueError("tag name is empty")
    if len(name) > MAX_NAME_LEN:
        raise ValueError(f"tag name is longer than {MAX_NAME_LEN} characters")
    if not _NAME_RE.match(name):
        raise ValueError(
            "tag names start with a letter or digit and may contain "
            "letters, digits, spaces, - _ & ' +")
    return name


def _read_adds() -> list[str]:
    path = work_tag_registry()
    out = []
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("event") == "add" and isinstance(e.get("name"), str) and e["name"]:
            out.append(e["name"])
    return out


def names(seeds: list[str], in_use: list[str] | None = None) -> list[str]:
    """Effective named set: seeds (config order), then registry adds
    (creation order), then ledger in-use names not yet covered.
    Case-insensitive de-duplication keeps the first spelling."""
    out, seen = [], set()
    for n in list(seeds) + _read_adds() + list(in_use or []):
        key = str(n).casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(str(n))
    return out


def add(raw, seeds: list[str], in_use: list[str] | None = None):
    """Create a name on the fly. Returns (canonical, created, names).
    A case-insensitive match against the effective set returns the
    existing spelling with created=False and appends nothing — typing
    'facecycle' can never fork the FaceCycle queue."""
    name = validate_name(raw)
    with _LOCK:
        current = names(seeds, in_use)
        for n in current:
            if n.casefold() == name.casefold():
                return n, False, current
        path = work_tag_registry()
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"ts": _now_iso(), "event": "add", "name": name}
        with path.open("a") as fh:          # append-only by design
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return name, True, current + [name]
