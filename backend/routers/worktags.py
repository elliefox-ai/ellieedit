"""Work tags router — HTTP surface over media_io.tags + media_io.registry.

Paths are the same rel paths every other router uses, jailed under the
gallery roots (any bank), DUPE_ROOT, or LIBRARY_ROOT — the ledger keys
the ABSOLUTE path, matching the sidecar re-pointing media_io already
does on every move. A caller that knows which root it is viewing passes
`bank` (gallery) or `root` ('gallery'|'dupe'|'library') so reads/writes
never resolve existence-first into a same-rel file in another root
(the bank-blind batch bug, 2026-12-16 eval item 1).

Tag names: config seeds + the writable registry (operator adds a name
on the fly from the picker; Settings renames via an append-only
registry rename event, 2026-12-19) + names already in use in the
ledger. Assignment entries keep their original spelling; reads fold
names through renames so assignments follow. Renaming onto an
existing tag is a merge and needs explicit merge=true (409 without).

Queues (2026-12-16): a queue is one tag, UNIVERSAL across folders,
banks and roots, answered server-side from the ledger fold
(media_io.tags.all_tagged) — never a client filter over loaded items.
"""

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..media_io import registry as _registry
from ..media_io import tags as _tags
from ..media_io.config import work_tag_names
from . import dupe as _dupe_mod
from . import gallery as _gallery_mod
from . import library as _library_mod

router = APIRouter(prefix="/api/worktags", tags=["worktags"])

ROOTS = ("gallery", "dupe", "library")


def _resolvers(bank: str | None, root: str | None):
    """(label, jail) pairs in resolution order. An explicit bank or
    root restricts to exactly that jail — the caller knows where the
    file lives, so no other root may answer for it."""
    if root is not None and root not in ROOTS:
        raise HTTPException(400, f"unknown root: {root}")
    if bank:
        return [(f"bank:{bank}",
                 lambda r: _gallery_mod.bank_jailed(bank, r))]
    if root == "gallery":
        return [("gallery", lambda r: _gallery_mod.bank_jailed(None, r))]
    if root == "dupe":
        return [("dupe", _dupe_mod.jailed)]
    if root == "library":
        return [("library", _library_mod.library_jailed)]
    return [("gallery", lambda r: _gallery_mod.bank_jailed(None, r)),
            ("dupe", _dupe_mod.jailed),
            ("library", _library_mod.library_jailed)]


def _resolve_anywhere(rel: str, bank: str | None,
                      root: str | None = None) -> Path:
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
    for label, jail in _resolvers(bank, root):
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


def _resolve_for_read(rel: str, bank: str | None, root: str | None = None):
    """READS: existence-FIRST across the consulted roots (an explicit
    bank/root is consulted ONLY — a same-rel file in another root never
    answers for it; unqualified reads keep the legacy existence-first
    walk). Returns (abs_path, on_disk). When the file is on no disk the
    jail-legal candidate is still returned (its ledger entry may
    pre-date the file — Studio lineage carry) and on_disk is False; the
    batch endpoint surfaces that as "unresolved": true."""
    rel = str(rel or "")
    errors = []
    fallback = None
    resolvers = _resolvers(bank, root)
    if bank and root is None:
        # Legacy single-get semantics: a banked read whose file only
        # exists in another root answers with THAT root's tags, never
        # silently empty (pinned by test_batch_bank_matches_single_get).
        # The batch endpoint opts out via root='gallery' + bank when it
        # needs strict bank answers; the Gallery client sends both.
        resolvers = resolvers + _resolvers(None, None)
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


def _effective_names() -> list[str]:
    return _registry.names(work_tag_names(), _tags.names_in_use())


def _validate_names(names: list[str]) -> list[str]:
    """Canonicalize (rename-alias fold) + validate against the
    effective set. Callers MUST use the returned list: a stale client
    sending a renamed-away name lands on the current tag."""
    allowed = set(_effective_names())
    folder = _registry.name_folder()
    canonical = []
    for n in names:
        folded = folder(n)
        if folded not in canonical:
            canonical.append(folded)
    bad = [n for n in canonical if n not in allowed]
    if bad:
        raise HTTPException(400, f"unknown work tag(s): {', '.join(bad)}")
    return canonical


def _counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in _tags.all_tagged():
        for t in row["tags"]:
            counts[t] = counts.get(t, 0) + 1
    return counts


class TagSetBody(BaseModel):
    path: str
    tags: list[str]
    bank: str | None = None
    root: str | None = None
    # merge-default (PR #71 change 4): a set UNIONS with the current
    # tags unless the caller explicitly asks to replace the whole set.
    # A partial list from a stale read must never erase live tags.
    replace: bool = False  # default MERGE (union with current); replace=True
    # restores old replace-whole-set semantics for explicit callers.


class TagRemoveBody(BaseModel):
    path: str
    tag: str
    bank: str | None = None
    root: str | None = None


class BatchBody(BaseModel):
    paths: list[str]
    # resolve every path under this bank (same semantics as the single
    # GET's bank query); default None = same resolution as the single get
    bank: str | None = None
    # root restricts resolution to one jail ('gallery'|'dupe'|'library')
    # — the bank-blind batch fix: a Library/Dupe/Gallery view passes its
    # own root so a same-rel file elsewhere never answers for it.
    root: str | None = None


class BatchTagBody(BaseModel):
    paths: list[str]
    tag: str
    on: bool = True
    bank: str | None = None
    root: str | None = None


class NameBody(BaseModel):
    name: str


@router.get("/names")
def tag_names():
    """The effective named set: config seeds + writable registry +
    names already in use (drives picker + queue list), with queue
    counts for the Settings tag list."""
    names = _effective_names()
    counts = _counts()
    return {"names": names,
            "counts": {n: counts.get(n, 0) for n in names}}


@router.post("/names")
def add_tag_name(body: NameBody):
    """Add a tag name on the fly (picker type-to-create). Validated,
    case-insensitively de-duplicated against the effective set;
    human-entered only. Assignments are unaffected."""
    try:
        canonical, created, names = _registry.add(
            body.name, work_tag_names(), _tags.names_in_use())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"name": canonical, "created": created, "names": names}


class RenameBody(BaseModel):
    from_name: str = Field(alias="from")
    to: str
    # Renaming onto an existing tag merges the two queues; that
    # needs this explicit opt-in (409 without it).
    merge: bool = False

    model_config = {"populate_by_name": True}


@router.post("/names/rename")
def rename_tag_name(body: RenameBody):
    """Rename a work tag (Settings, 2026-12-19): appends ONE rename
    event to the registry; assignments follow via the read fold, no
    ledger entry is rewritten. Unknown source 404, merge without
    opt-in 409, invalid/reserved-alias name 400."""
    try:
        canonical_from, target, merged, renamed, names = _registry.rename(
            body.from_name, body.to, work_tag_names(),
            _tags.names_in_use(), merge=body.merge)
    except _registry.UnknownTag as e:
        raise HTTPException(404, str(e))
    except _registry.MergeRequired as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    counts = _counts()
    return {"from": canonical_from, "to": target, "merged": merged,
            "renamed": renamed, "names": names,
            "counts": {n: counts.get(n, 0) for n in names}}


@router.get("")
def get_tags(path: str = Query(...), bank: str | None = Query(None),
             root: str | None = Query(None)):
    abs_path, _on_disk = _resolve_for_read(path, bank, root)
    out = _tags.get(abs_path)
    return {"path": path, "bank": bank, "tags": out["tags"]}


@router.post("/batch")
def get_tags_batch(body: BatchBody):
    """One round trip for views rendering chips over many paths.
    Resolution is identical to the single get (_resolve_for_read) under
    the same bank/root qualifiers. Paths whose file is on no disk — or
    that fail resolution entirely — come back with "unresolved": true
    (tags still shown when a ledger entry pre-dates the file), so a
    caller can tell "no tags" from "read failed" (work-tag erasure
    bug, 2026-12-12)."""
    out = []
    for p in body.paths:
        try:
            abs_path, on_disk = _resolve_for_read(p, body.bank, body.root)
            row = {"path": p, "tags": _tags.get(abs_path)["tags"]}
            if not on_disk:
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
    body.tag = _validate_names([body.tag])[0]
    results, failed = [], []
    for p in body.paths:
        try:
            abs_path = str(_resolve_anywhere(p, body.bank, body.root))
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
    body.tags = _validate_names(body.tags)
    abs_path = str(_resolve_anywhere(body.path, body.bank, body.root))
    if body.replace:
        intended = body.tags
    else:
        cur = _tags.get(abs_path)["tags"]
        intended = sorted(set(cur) | set(body.tags))  # sorted union
    out = _tags.set(abs_path, intended)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}


@router.delete("")
def remove_tag(body: TagRemoveBody):
    body.tag = _validate_names([body.tag])[0]
    abs_path = str(_resolve_anywhere(body.path, body.bank, body.root))
    out = _tags.remove(abs_path, body.tag)
    return {"path": body.path, "bank": body.bank, "tags": out["tags"]}


# ── queues (2026-12-16): one tag, universal, server-side ────────────────

@lru_cache(maxsize=1)
def _resolved_root_table():
    """_root_table() with roots resolved to absolute strings, cached —
    built once per process instead of per-row. Banks changing requires
    a restart to appear here, which is fine: the ledger keys are
    created from the same roots."""
    table = []
    for root, bank, label, root_path, writable in _root_table():
        try:
            rp = str(Path(root_path).resolve())
        except OSError:
            rp = str(root_path)
        table.append((root, bank, label, rp, writable))
    return tuple(table)


def _root_table():
    """[(root, bank_id, bank_label, root_path, writable)] — every jail a
    queue item can live in: gallery banks (primary + extras), dupe,
    library."""
    table = []
    for b in _gallery_mod.get_banks():
        table.append(("gallery", b["id"], b["label"], Path(b["root"]),
                      bool(b["writable"])))
    table.append(("dupe", None, "Dupe", Path(_dupe_mod.DUPE_ROOT), True))
    table.append(("library", None, "Library",
                  Path(_library_mod.LIBRARY_ROOT), True))
    return table


def _locate(abs_path: str) -> dict:
    """Absolute ledger key -> queue item location. Longest matching
    root wins (banks may nest inside another root). Outside every root
    the item still lists (root 'outside', path = the absolute key) so
    it can be manually cleared — it just cannot be opened.

    Perf (2026-12-17): the queue scan was paying ~7,000 realpath
    syscalls — p.resolve() per row AND root_path.resolve() per root
    per row, all against /mnt crossings that cost ~25ms each on WSL.
    The resolved root table is now cached (roots change rarely), and
    row matching is a string-prefix test against the cached roots —
    one stat per item instead of dozens of resolve round-trips. The
    ledger's own keys are produced from these same roots, so prefix
    matching is faithful; the resolve-based fallback remains only for
    the no-match probe."""
    p = Path(abs_path)
    sp = str(p)
    best = None
    for root, bank, label, rp, writable in _resolved_root_table():
        rp_prefix = rp.rstrip("/") + "/"
        if sp.startswith(rp_prefix):
            cand = (len(rp), root, bank, label,
                    sp[len(rp_prefix):], writable)
            if best is None or cand[0] > best[0]:
                best = cand
    if best is None:
        # No cached-prefix match: fall back to the resolve-based probe
        # (handles case/symlink drift) exactly as before.
        for root, bank, label, root_path, writable in _root_table():
            try:
                rel = p.resolve().relative_to(root_path.resolve()).as_posix()
            except (OSError, ValueError):
                continue
            cand = (len(str(root_path.resolve())), root, bank, label, rel,
                    writable)
            if best is None or cand[0] > best[0]:
                best = cand
    try:
        mt = p.stat().st_mtime
        exists = p.is_file()
    except OSError:
        mt, exists = 0.0, False
    if best is None:
        return {"root": "outside", "bank": None, "bank_label": None,
                "path": abs_path, "name": p.name, "mtime": mt,
                "exists": exists, "writable": False,
                "thumb_url": None, "file_url": None}
    _len, root, bank, label, rel, writable = best
    q = quote(rel)
    if root == "gallery":
        bq = f"&bank={quote(bank)}" if bank and bank != "primary" else ""
        thumb = f"/api/gallery/thumb?path={q}{bq}"
        file = f"/api/gallery/file?path={q}{bq}"
    elif root == "dupe":
        thumb, file = f"/api/dupe/thumb?path={q}", f"/api/dupe/file?path={q}"
    else:
        thumb = f"/api/library/thumb?path={q}"
        file = f"/api/library/file?path={q}"
    return {"root": root, "bank": bank, "bank_label": label, "path": rel,
            "name": p.name, "mtime": mt, "exists": exists,
            "writable": writable, "thumb_url": thumb, "file_url": file}


def _queue_items(tag: str | None = None) -> list[dict]:
    items = []
    for row in _tags.all_tagged():
        if tag is not None and tag not in row["tags"]:
            continue
        item = _locate(row["path"])
        item["tags"] = row["tags"]
        items.append(item)
    items.sort(key=lambda it: (-it["mtime"], it["path"]))
    return items


@router.get("/queues")
def queues():
    """Every queue with its count — one per named tag, including empty
    ones, so the queue drawer can show 'Fix Hands (0)'. Counts are the
    universal server-side fold, identical to the queue view's rows."""
    counts = _counts()
    names = _effective_names()
    return {"queues": [{"tag": n, "count": counts.get(n, 0)}
                       for n in names],
            "total": sum(counts.values())}


@router.get("/queue")
def queue(tag: str = Query(...)):
    """One queue, universal: every image carrying `tag`, across all
    folders, banks and roots, newest first. Missing files list with
    exists:false (manually clearable, not openable)."""
    tag = _validate_names([tag])[0]
    items = _queue_items(tag)
    return {"tag": tag, "count": len(items), "items": items}


class QueueRef(BaseModel):
    path: str
    bank: str | None = None
    root: str | None = None


class QueueClearBody(QueueRef):
    tag: str


def _abs_for_ref(ref: QueueRef) -> str:
    """Queue-item ref -> absolute ledger key. 'outside' items carry
    their absolute key as path; it is honoured ONLY when that key is
    in the ledger (clearing a tag is the only act it can drive).
    Otherwise resolve under the item's own bank/root, existence NOT
    required — a missing file must still be clearable."""
    if ref.root == "outside":
        if any(row["path"] == ref.path for row in _tags.all_tagged()):
            return ref.path
        raise HTTPException(400, "outside path is not a ledger key")
    abs_path, _on_disk = _resolve_for_read(ref.path, ref.bank, ref.root)
    return str(abs_path)


@router.post("/queue/clear")
def queue_clear(body: QueueClearBody):
    """Manual clear: remove one queue tag from one item, wherever it
    lives (missing/outside items included). Sibling tags untouched."""
    body.tag = _validate_names([body.tag])[0]
    abs_path = _abs_for_ref(body)
    out = _tags.remove(abs_path, body.tag)
    return {"tag": body.tag, "path": body.path, "tags": out["tags"],
            "cleared": body.tag not in out["tags"]}


class QueueCompleteBody(BaseModel):
    # The queue context, carried explicitly: without tag+source there
    # is no completion and no clear (save without queue context has no
    # queue effects — the client simply never calls this).
    tag: str
    source: QueueRef
    # Extra items cleared with the source (FaceCycle family batch).
    also_clear: list[QueueRef] = []
    # Where the saved result landed; defaults to the source itself.
    saved: QueueRef | None = None
    # clear | promote | set
    destination: str = "clear"
    promote_tag: str | None = None   # Library tag/project (promote/set)
    set_id: str | None = None        # existing Library set (set)
    set_name: str | None = None      # or create one by name (set)
    # Multi-tag finish (2026-12-17 queue panel): every work tag on the
    # item is resolve-or-keep at finish time. resolve_tags defaults to
    # [tag] (legacy single-tag completion); an explicit [] resolves
    # nothing (everything sent back). keep_tags stay queued — on the
    # SAVED file (transferred off the source when they differ, so one
    # queued file per kept tag, never source+saved duplicates) — and
    # any keep blocks promote/set destinations: still needs work means
    # no Library final yet.
    resolve_tags: list[str] | None = None
    keep_tags: list[str] = []


@router.post("/queue/complete")
def queue_complete(body: QueueCompleteBody):
    """Save-completion from queue context. Destination runs FIRST and
    the queue tag clears LAST: a failed promote/set leaves the item
    queued (work is never lost to a destination error).

    - clear:   just clear the queue tag.
    - promote: move the saved file into the Library under
      promote_tag (existing promote flow); a saved file already in
      the Library is retagged instead.
    - set:     add the saved file to a Library set, promoting it
      first when it is not in the Library yet (sets hold Library
      references only).
    The queue tag is also removed from the saved file when lineage
    carry put it there — the finished image must not re-queue itself.

    Multi-tag: resolved tags clear from source/also_clear/saved;
    kept tags remain queued on the saved file (see QueueCompleteBody)
    and gate promote/set off entirely. All validation and the gate
    run BEFORE the destination, so a rejected completion writes
    nothing and leaves the item fully queued.
    """
    resolve_tags = ([body.tag] if body.resolve_tags is None
                    else list(dict.fromkeys(body.resolve_tags)))
    keep_tags = list(dict.fromkeys(body.keep_tags))
    body.tag = _validate_names([body.tag])[0]
    resolve_tags = _validate_names(resolve_tags)
    keep_tags = _validate_names(keep_tags)
    overlap = sorted(set(resolve_tags) & set(keep_tags))
    if overlap:
        raise HTTPException(
            400, f"tag(s) both resolved and kept: {', '.join(overlap)}")
    if body.destination not in ("clear", "promote", "set"):
        raise HTTPException(400, "destination must be clear|promote|set")
    if keep_tags and body.destination in ("promote", "set"):
        raise HTTPException(
            400, "still needs work (" + ", ".join(keep_tags) +
            " kept queued) — promote is off until every tag resolves")
    saved_ref = body.saved or body.source
    library_path = None
    set_info = None
    # A kept tag must land on the saved file; prove that ref resolves
    # before anything writes (outside-ledger refs cannot carry it).
    saved_abs = None
    if keep_tags:
        saved_abs = _abs_for_ref(saved_ref)
    # Set target validated/created BEFORE the promote move, so a bad
    # set_id cannot strand a moved file with the item still queued.
    set_target = None
    if body.destination == "set":
        if body.set_id:
            set_target = _library_mod.get_set_or_404(body.set_id)
        elif (body.set_name or "").strip():
            set_target = _library_mod.create_set(body.set_name.strip())
        else:
            raise HTTPException(400, "set destination needs set_id "
                                     "or set_name")

    if body.destination in ("promote", "set"):
        tag = (body.promote_tag or "").strip().lower() or None
        if saved_ref.root == "library":
            # Already a Library final: retag (promote) / use as-is (set).
            if body.destination == "promote" and tag:
                _library_mod.retag(saved_ref.path, [tag])
            library_path = saved_ref.path
        elif saved_ref.root == "outside":
            raise HTTPException(400, "saved file is outside every root")
        else:
            src = _resolve_anywhere(saved_ref.path, saved_ref.bank,
                                    saved_ref.root)
            if saved_ref.root == "gallery" and saved_ref.bank:
                bank = _gallery_mod.bank_by_id(saved_ref.bank)
                if bank is not None and not bank["writable"]:
                    raise HTTPException(
                        400, "saved file is on a read-only bank — "
                             "cannot promote (move)")
            record = _library_mod.promote_move(src, tag)
            library_path = record["path"]
        if body.destination == "set":
            target = _library_mod.add_set_members(set_target["id"],
                                                  [library_path])
            set_info = {"id": target["id"], "name": target["name"],
                        "member_count": len(target.get("members", []))}

    cleared = []
    refs = [body.source] + list(body.also_clear)
    # The saved file may carry a resolved tag via lineage carry; clear
    # it too (unless it IS the source, already in the list). A promoted
    # saved file moved: its ledger key repoints on promote only when
    # the move went through media_io — promote_move does not repoint,
    # so clear by the pre-move key as well as the Library key.
    extra_refs = []
    if saved_ref is not body.source:
        extra_refs.append(saved_ref)
    if library_path:
        extra_refs.append(QueueRef(path=library_path, root="library"))
    for ref in refs + extra_refs:
        try:
            abs_path = _abs_for_ref(ref)
        except HTTPException:
            continue
        for t in resolve_tags:
            if t in _tags.get(abs_path)["tags"]:
                _tags.remove(abs_path, t)
                if ref.path not in cleared:
                    cleared.append(ref.path)
    # Kept tags: the saved file is the one that still needs work, so
    # it carries them and the source/also_clear originals drop them —
    # exactly one queued file per kept tag. (Promote/set never reach
    # here with keeps: gated above, before any write.)
    if keep_tags and saved_abs is not None:
        cur = _tags.get(saved_abs)["tags"]
        _tags.set(saved_abs, sorted(set(cur) | set(keep_tags)))
        for ref in refs:
            try:
                abs_path = _abs_for_ref(ref)
            except HTTPException:
                continue
            if abs_path == saved_abs:
                continue
            for t in keep_tags:
                if t in _tags.get(abs_path)["tags"]:
                    _tags.remove(abs_path, t)
    return {"tag": body.tag, "destination": body.destination,
            "cleared": cleared, "library_path": library_path,
            "set": set_info, "resolved_tags": resolve_tags,
            "kept_tags": keep_tags,
            "kept_on": saved_ref.path if keep_tags else None}
