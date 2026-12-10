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
    """Jail a rel path under gallery (any bank) / dupe / library roots.
    Returns the absolute path for the ledger. Raises 400 on jail escape.
    File existence is NOT required: tags may be set on a path the operator
    is about to create (Studio lineage carry writes the file right after)."""
    rel = str(rel or "")
    errors = []
    # Gallery (primary + banks) — read-only banks still resolve; writing a
    # tag is ledger-only and never touches the file bytes.
    try:
        return _gallery_mod.bank_jailed(bank, rel)
    except HTTPException as e:
        errors.append(e.detail)
    except Exception as e:  # bank list unavailable in sandboxed tests
        errors.append(str(e))
    for jail, root_name in (
            (_dupe_mod.jailed, "dupe"),
            (_library_mod.library_jailed, "library")):
        try:
            return jail(rel)
        except HTTPException as e:
            errors.append(f"{root_name}: {e.detail}")
        except Exception as e:
            errors.append(f"{root_name}: {e}")
    raise HTTPException(400, "path escapes all known roots (" + "; ".join(errors) + ")")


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


class TagRemoveBody(BaseModel):
    path: str
    tag: str
    bank: str | None = None


class BatchBody(BaseModel):
    paths: list[str]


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
    abs_path = str(_resolve_anywhere(path, bank))
    out = _tags.get(abs_path)
    return {"path": path, "bank": bank, "tags": out["tags"]}


@router.post("/batch")
def get_tags_batch(body: BatchBody):
    """One round trip for views rendering chips/filter rows over many paths.
    Unresolvable paths come back with an empty tag list, not an error, so
    one stray row never blanks a whole grid filter."""
    out = []
    for p in body.paths:
        try:
            abs_path = str(_resolve_anywhere(p, None))
            out.append({"path": p, "tags": _tags.get(abs_path)["tags"]})
        except HTTPException:
            out.append({"path": p, "tags": []})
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
    _validate_names(body.tags)
    abs_path = str(_resolve_anywhere(body.path, body.bank))
    out = _tags.set(abs_path, body.tags)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}


@router.delete("")
def remove_tag(body: TagRemoveBody):
    _validate_names([body.tag])
    abs_path = str(_resolve_anywhere(body.path, body.bank))
    out = _tags.remove(abs_path, body.tag)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}
