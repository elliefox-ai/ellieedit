"""Work tags router — HTTP surface over media_io.tags (design note Part 1,
step 2 of the work-tags MVP). All persistence goes through the media_io
module's ledger API; this router only jails/validates paths and tag names.

Paths are the same rel paths every other router uses, jailed under the
gallery roots (any bank), DUPE_ROOT, or LIBRARY_ROOT — the ledger keys the
ABSOLUTE path, matching the sidecar re-pointing media_io already does on
every move. Tag names must come from the configured named set
(media_io.config.work_tag_names — config-level extensible, never freeform).
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ..media_io import tags as _tags
from ..media_io.config import work_tag_names
from . import dupe as _dupe_mod
from . import gallery as _gallery_mod
from . import library as _library_mod

router = APIRouter(prefix="/api/worktags", tags=["worktags"])


def _resolve_anywhere(rel: str, bank: str | None) -> Path:
    """WRITES: resolve a rel path to its absolute ledger key, existence-
    required so a tag write always lands on a real file: with a bank
    given only that bank is consulted; without, the first root where the
    file EXISTS wins (primary, dupe, library). Raises 400 (unresolved)
    when the file is on no disk or the path escapes every jail — a failed
    read can never become a write to an unknown location (work-tag
    erasure fix, 2026-12-12). READS use _resolve_for_read, which keeps a
    ledger fallback for entries that pre-date this rule."""
    rel = str(rel or "")
    errors = []
    resolvers = []
    if bank:
        resolvers.append((f"bank:{bank}",
                          lambda r: _gallery_mod.bank_jailed(bank, r)))
    else:
        resolvers.append(("gallery",
                          lambda r: _gallery_mod.bank_jailed(None, r)))
        resolvers.append(("dupe", _dupe_mod.jailed))
        resolvers.append(("library", _library_mod.library_jailed))
    for label, jail in resolvers:
        try:
            p = jail(rel)
        except HTTPException as e:
            errors.append(f"{label}: {e.detail}")
            continue
        except Exception as e:  # bank list unavailable in sandboxed tests
            errors.append(f"{label}: {e}")
            continue
        if p.exists():
            return p
        errors.append(f"{label}: not found")
    raise HTTPException(400, "path unresolved in all known roots (" +
                        "; ".join(errors) + ")")


def _resolve_for_read(rel: str, bank: str | None):
    """READS: resolve like the single get must — existence-FIRST across
    roots (the named bank, when given, is consulted first; a same-rel
    file that only exists in another root answers with THAT root's tags,
    never silently empty and never unresolved when a real root has the
    file). Returns (abs_path, on_disk). When the file is on no disk the
    jail-legal candidate is still returned (its ledger entry may pre-date
    the file — Studio lineage carry) and on_disk is False; the batch
    endpoint surfaces that as "unresolved": true."""
    rel = str(rel or "")
    errors = []
    fallback = None
    resolvers = []
    if bank:
        resolvers.append((f"bank:{bank}",
                          lambda r: _gallery_mod.bank_jailed(bank, r)))
    resolvers.extend((
        ("gallery", lambda r: _gallery_mod.bank_jailed(None, r)),
        ("dupe", _dupe_mod.jailed),
        ("library", _library_mod.library_jailed)))
    for label, jail in resolvers:
        try:
            p = jail(rel)
        except HTTPException as e:
            errors.append(f"{label}: {e.detail}")
            continue
        except Exception as e:  # bank list unavailable in sandboxed tests
            errors.append(f"{label}: {e}")
            continue
        if p.exists():
            return p, True
        if fallback is None:
            fallback = p
        errors.append(f"{label}: not found")
    if fallback is not None:
        return fallback, False
    raise HTTPException(400, "path unresolved in all known roots (" +
                        "; ".join(errors) + ")")


def _validate_names(names: list[str]) -> list[str]:
    allowed = set(work_tag_names())
    bad = [n for n in names if n not in allowed]
    if bad:
        raise HTTPException(400, f"unknown work tag(s): {', '.join(bad)}")
    return list(names)


class TagSetBody(BaseModel):
    path: str
    tags: list[str]
    bank: str | None = None
    # merge-default (PR #71 change 4): a set UNIONS with the current
    # tags unless the caller explicitly asks to replace the whole set.
    # A partial list from a stale read must never erase live tags.
    replace: bool = False  # default MERGE (union with current); replace=True
    # restores old replace-whole-set semantics for explicit callers.


class TagRemoveBody(BaseModel):
    path: str
    tag: str
    bank: str | None = None


class BatchBody(BaseModel):
    paths: list[str]
    # resolve every path under this bank (same semantics as the single
    # GET's bank query); default None = same resolution as the single get
    bank: str | None = None


class BatchTagBody(BaseModel):
    paths: list[str]
    tag: str
    on: bool = True


@router.get("/names")
def tag_names():
    """The configured named tag set (drives picker + filter chips)."""
    return {"names": work_tag_names()}


@router.get("")
def get_tags(path: str = Query(...), bank: str | None = Query(None)):
    abs_path, _on_disk = _resolve_for_read(path, bank)
    out = _tags.get(abs_path)
    return {"path": path, "bank": bank, "tags": out["tags"]}


@router.post("/batch")
def get_tags_batch(body: BatchBody):
    """One round trip for views rendering chips/filter rows over many paths.
    Resolution is identical to the single get (_resolve_for_read). Paths
    whose file is on no disk — or that fail resolution entirely — come
    back with "unresolved": true (tags still shown when a ledger entry
    pre-dates the file), so a caller can tell "no tags" from "read
    failed" (work-tag erasure bug, 2026-12-12)."""
    out = []
    for p in body.paths:
        try:
            abs_path, on_disk = _resolve_for_read(p, body.bank)
            row = {"path": p, "tags": _tags.get(abs_path)["tags"]}
            if not on_disk:
                # resolves, but the file isn't on disk under the SAME
                # root/bank the view uses: a ledger-only read can't be
                # trusted as an authoritative view read — flag it so a
                # caller can tell "no tags" from "read failed"
                # (work-tag erasure bug, 2026-12-12).
                row["unresolved"] = True
            out.append(row)
        except HTTPException:
            out.append({"path": p, "tags": [], "unresolved": True})
    return {"results": out}


@router.post("/batch-tag")
def batch_tag(body: BatchTagBody):
    """One round trip for a per-family action: add or remove ONE named tag
    on many paths at once (dupe → FaceCycle send, 2026-12-09 — accepted
    family members get the tag so the family stays together for FaceCycle).
    media_io.tags.set REPLACES the whole set, so each path carries its
    current tags +/− the one tag. Unresolvable paths are reported in
    `failed`, not fatal — one stray row never blanks the whole action."""
    _validate_names([body.tag])
    results, failed = [], []
    for p in body.paths:
        try:
            abs_path = str(_resolve_anywhere(p, None))
            if body.on:
                cur = _tags.get(abs_path)["tags"]
                tags = _tags.set(abs_path, cur + [body.tag])["tags"]
            else:
                tags = _tags.remove(abs_path, body.tag)["tags"]
            results.append({"path": p, "tags": tags})
        except HTTPException:
            failed.append(p)
    return {"results": results, "failed": failed}


@router.post("")
def set_tags(body: TagSetBody):
    """Merge by default: the written set is the union of the intended tags
    and the tags already on the path. A stale/partial client write (e.g. a
    failed batch read followed by 'current + one change') can no longer
    silently erase the operator's real tags (live erasure, 2026-12-12).
    replace=True keeps explicit replace semantics for callers that mean it."""
    _validate_names(body.tags)
    abs_path = str(_resolve_anywhere(body.path, body.bank))
    if body.replace:
        intended = body.tags
    else:
        cur = _tags.get(abs_path)["tags"]
        intended = sorted(set(cur) | set(body.tags))  # sorted union
    out = _tags.set(abs_path, intended)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}


@router.delete("")
def remove_tag(body: TagRemoveBody):
    _validate_names([body.tag])
    abs_path = str(_resolve_anywhere(body.path, body.bank))
    out = _tags.remove(abs_path, body.tag)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}
