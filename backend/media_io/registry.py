"""media_io.registry — writable work-tag name registry (2026-12-16).

The named set used to be closed/config-level; work queues let the
operator add a tag on the fly from the picker. Names live in their own
append-only JSONL (data/work-tag-names.jsonl, env
ELLIEEDIT_WORK_TAG_REGISTRY), one entry per creation:

    {ts, event:"add", name}
    {ts, event:"rename", from, to, merge}   (2026-12-19)

Assignments are untouched: they stay in the work-tags ledger, same
shapes — but their tag NAMES now fold through the registry's rename
events on read (media_io.tags), so assignments follow a rename with
no ledger rewrite. This is a ledger-shape change for the registry
(new event) and a fold change for every assignments reader; see
ARCHITECTURE.md. The effective named set is config seeds + registry
adds (creation order) + names already in use in the ledger, each
folded through renames — so existing assignments keep working even
if the seed config changes, with no migration. Human-entered only;
nothing here ever invents a name. Delete is still deferred.

Rename semantics (2026-12-19): events fold SEQUENTIALLY — a
historical name is rewritten by each rename whose `from` matches it
(case-insensitively) in append order, which makes chains
(A->B->C) and rename-back (A->B->A) both land correctly. Renaming
onto another existing tag is a MERGE (assignments union under the
target) and requires merge=True explicitly; without it the rename
is refused. A renamed-away name stays reserved as an alias: adding
it returns the current canonical tag instead of forking, and
renaming a different tag onto it is refused (the fold could not
tell the two identities' assignments apart) — renaming the same
tag back onto its own alias is the one exception.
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


class UnknownTag(ValueError):
    """Rename source is not in the effective named set."""


class MergeRequired(ValueError):
    """Rename target already exists; merging needs explicit opt-in."""


def _read_events() -> list[dict]:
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
        if isinstance(e, dict):
            out.append(e)
    return out


def _read_adds(events: list[dict] | None = None) -> list[str]:
    return [e["name"] for e in (events if events is not None else _read_events())
            if e.get("event") == "add"
            and isinstance(e.get("name"), str) and e["name"]]


def rename_events(events: list[dict] | None = None) -> list[tuple[str, str]]:
    """(from, to) rename pairs in append order, malformed rows skipped."""
    out = []
    for e in (events if events is not None else _read_events()):
        if (e.get("event") == "rename"
                and isinstance(e.get("from"), str) and e["from"]
                and isinstance(e.get("to"), str) and e["to"]):
            out.append((e["from"], e["to"]))
    return out


def fold_name(name, renames: list[tuple[str, str]] | None = None) -> str:
    """One historical name through the sequential rename fold."""
    cur = str(name)
    for src, dst in (renames if renames is not None else rename_events()):
        if cur.casefold() == src.casefold():
            cur = dst
    return cur


def name_folder():
    """A fold function over one registry read — batch readers
    (assignments fold) load the events once, not per tag."""
    renames = rename_events()
    return lambda name: fold_name(name, renames)


def names(seeds: list[str], in_use: list[str] | None = None) -> list[str]:
    """Effective named set: seeds (config order), then registry adds
    (creation order), then ledger in-use names not yet covered —
    every entry folded through renames, so a renamed tag keeps its
    original position under its new name. Case-insensitive
    de-duplication keeps the first spelling."""
    events = _read_events()
    renames = rename_events(events)
    out, seen = [], set()
    for n in list(seeds) + _read_adds(events) + list(in_use or []):
        folded = fold_name(n, renames)
        key = folded.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(folded)
    return out


def _append(entry: dict) -> None:
    path = work_tag_registry()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:          # append-only by design
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def add(raw, seeds: list[str], in_use: list[str] | None = None):
    """Create a name on the fly. Returns (canonical, created, names).
    A case-insensitive match against the effective set returns the
    existing spelling with created=False and appends nothing — typing
    'facecycle' can never fork the FaceCycle queue. A renamed-away
    alias likewise returns its current canonical tag, never a fork."""
    name = validate_name(raw)
    with _LOCK:
        current = names(seeds, in_use)
        folded = fold_name(name)
        for n in current:
            if n.casefold() == folded.casefold():
                return n, False, current
        _append({"ts": _now_iso(), "event": "add", "name": folded})
        return folded, True, current + [folded]


def rename(raw_from, raw_to, seeds: list[str],
           in_use: list[str] | None = None, merge: bool = False):
    """Rename a tag by appending one rename event. Returns
    (canonical_from, canonical_to, merged, renamed, names).
    Assignments follow via the read fold; nothing is rewritten.
    Renaming onto an existing tag merges the two queues and needs
    merge=True (MergeRequired otherwise). Case-only renames are
    allowed; an exact no-op appends nothing (renamed=False)."""
    to_typed = validate_name(raw_to)
    from_typed = validate_name(raw_from)
    with _LOCK:
        current = names(seeds, in_use)
        canonical_from = next(
            (n for n in current if n.casefold() == from_typed.casefold()), None)
        if canonical_from is None:
            raise UnknownTag(f"unknown work tag: {from_typed}")
        if to_typed == canonical_from:
            return canonical_from, canonical_from, False, False, current
        merged = False
        if to_typed.casefold() == canonical_from.casefold():
            target = to_typed                    # case-only rename
        else:
            existing = next(
                (n for n in current
                 if n.casefold() == to_typed.casefold()), None)
            if existing is not None:
                if not merge:
                    raise MergeRequired(
                        f"{to_typed} already exists — renaming "
                        f"{canonical_from} onto it would merge the two "
                        f"queues; confirm the merge to proceed")
                target, merged = existing, True
            else:
                folded = fold_name(to_typed)
                if (folded.casefold() != to_typed.casefold()
                        and folded.casefold() != canonical_from.casefold()):
                    raise ValueError(
                        f"{to_typed} is a renamed-away alias of {folded} "
                        f"and stays reserved — pick another name")
                target = to_typed
        _append({"ts": _now_iso(), "event": "rename",
                 "from": canonical_from, "to": target, "merge": merged})
        return canonical_from, target, merged, True, names(seeds, in_use)
