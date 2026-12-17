"""FaceCycle module router — ported from face_merge.py's /repaint relay.

Contract kept 1:1 with the original: JSON in {image_b64, mask_b64, prompt,
denoise, seed} → JSON out {image_b64}. Multiple variants are requested as
parallel calls from the client, exactly like the original UI does.
Optional `method` picks the engine: "krea" (Krea2 repaint, default) or
"klein" (Klein 9B inpaint — the Studio Mask engine).
"""

import base64
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import comfy
from ..provenance_embed import record_embedded as _record_embedded

log = logging.getLogger("ellieedit.facecycle")

router = APIRouter(prefix="/api/facecycle", tags=["facecycle"])


class RepaintRequest(BaseModel):
    image_b64: str
    mask_b64: str
    prompt: str = ""
    denoise: float = Field(0.5, ge=0.0, le=1.0)
    seed: int = 0
    # Engine choice (2026-11-18): "krea" is the original Krea2 repaint;
    # "klein" is the Studio Mask engine (Klein 9B inpaint + composite-back).
    # Literal, so an unknown method fails loudly (422) — never silent fallback.
    method: Literal["krea", "klein"] = "krea"


@router.post("/repaint")
def repaint(req: RepaintRequest):
    """Run one inpaint via ComfyUI. Blocking (long); runs in a worker thread.
    Krea2 repaint by default; method="klein" runs the Studio Mask engine
    (Klein 9B inpaint + composite-back). Denoise passes through unchanged."""
    try:
        if req.method == "klein":
            png = comfy.comfy_inpaint_klein(
                req.image_b64, req.mask_b64, req.prompt,
                denoise=req.denoise, seed=req.seed)
        else:
            png = comfy.comfy_repaint(
                req.image_b64, req.mask_b64, req.prompt,
                denoise=req.denoise, seed=req.seed)
    except Exception as e:
        log.error("[repaint] ERROR: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
    return {"image_b64": base64.b64encode(png).decode()}


# ---------------------------------------------------------------------------
# Replace sources (work order 2026-10-13, Task 8/9 revision)
#
# FaceCycle's finishing move: write the final image NEXT TO the selected base
# image, then send every source image to the EXISTING deletion queue (the
# pending-delete manifest — the only path to destruction is still
# /api/pending/confirm). No confirm step by design: the queue is the safety
# net. Provenance decides how the sources are retired:
#   gallery -> manifest entries, gallery-root-relative keys
#   dupe    -> same manifest + the family's ledger entry (ACCEPTED, exactly
#              what meld-save writes) so the family collapses on the spot
# ---------------------------------------------------------------------------

import json
import re
import struct
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

from . import gallery as _gallery_mod
from ..media_io import tags as _media_tags

REPLACE_MAX = 8
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


class ReplaceSourcesBody(BaseModel):
    image_b64: str                  # final PNG, base64 (no data: prefix)
    kind: str                       # 'gallery' | 'dupe' | 'library'
    base: str                       # the selected base image's path
    sources: list[str]              # every source path (base included)
    family: str | None = None       # required for kind='dupe'
    bank: str | None = None         # gallery bank (work queues, 2026-12-16)


def _png_with_text(data: bytes, key: str, text: str) -> bytes:
    """Insert one tEXt chunk right after IHDR. Best-effort: any trouble
    returns the original bytes untouched."""
    try:
        payload = key.encode("latin-1") + b"\x00" + text.encode("latin-1", "replace")
        chunk = (struct.pack(">I", len(payload)) + b"tEXt" + payload
                 + struct.pack(">I", zlib.crc32(b"tEXt" + payload) & 0xFFFFFFFF))
        ihdr_end = 8 + 8 + struct.unpack(">I", data[8:12])[0] + 4  # sig+len/type+data+crc
        return data[:ihdr_end] + chunk + data[ihdr_end:]
    except Exception:
        return data


def _unique_next_to(base: Path, stem: str, suffix: str = ".png") -> Path:
    """Never overwrite (library._unique_dest convention: stem, stem-2, ...)."""
    cand = base.parent / f"{stem}{suffix}"
    i = 2
    while cand.exists():
        cand = base.parent / f"{stem}-{i}{suffix}"
        i += 1
    return cand


@router.post("/replace-sources")
def replace_sources(body: ReplaceSourcesBody, request: Request = None):
    import base64 as _b64
    from .pending import _audit, _load, _save, manifest_lock
    from . import dupe as _dupe

    if body.kind not in ("gallery", "dupe", "library"):
        raise HTTPException(400, "kind must be 'gallery', 'dupe' or 'library'")
    srcs = list(dict.fromkeys(p.replace("\\", "/") for p in body.sources))
    base_rel = body.base.replace("\\", "/")
    if not srcs:
        raise HTTPException(400, "no sources")
    if len(srcs) > REPLACE_MAX:
        raise HTTPException(400, f"at most {REPLACE_MAX} sources")
    if base_rel not in srcs:
        raise HTTPException(400, "base must be one of the sources")
    try:
        data = _b64.b64decode(body.image_b64, validate=True)
    except Exception:
        raise HTTPException(400, "image_b64 is not valid base64")
    if not data.startswith(_PNG_SIG) or len(data) < 33:
        raise HTTPException(400, "result must be a PNG")

    # Work queues (2026-12-16): a queue item can live in any bank or
    # the Library. Banked gallery writes back into that bank (writable
    # banks only — a read-only bank result has nowhere honest to land);
    # library writes the result next to the final and retires NOTHING
    # (Library finals are never queued for deletion by a repaint).
    from . import library as _library_mod
    if body.kind == "library":
        jail = _library_mod.library_jailed
    elif body.kind == "gallery" and body.bank:
        bank = _gallery_mod.bank_by_id(body.bank)
        if bank is None:
            raise HTTPException(400, f"unknown gallery bank: {body.bank}")
        if not bank["writable"]:
            raise HTTPException(400, "bank is read-only — cannot write "
                                     "the result next to the base")
        jail = lambda r: _gallery_mod.bank_jailed(body.bank, r)
    elif body.kind == "gallery":
        jail = _gallery_mod.jailed
    else:
        jail = _dupe.jailed
    if body.kind == "dupe":
        if not body.family:
            raise HTTPException(400, "family is required for dupe provenance")
        fam = _dupe._load_family(body.family)   # 404 on unknown family
        known = {m["path"].replace("\\", "/") for m in fam.get("members", [])}
        bad = [p for p in srcs if p not in known]
        if bad:
            raise HTTPException(400, f"path not a family member: {bad[0]}")
    resolved: dict[str, Path] = {}
    for p in srcs:
        fp = jail(p)                            # 400 on any jail escape
        if not fp.is_file():
            raise HTTPException(404, f"source missing: {p}")
        resolved[p] = fp
    base_file = resolved[base_rel]

    meta = {"tool": "ellieedit-facecycle", "action": "replace-sources",
            "base": base_file.name, "sources": [resolved[p].name for p in srcs],
            "family": body.family,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    data = _png_with_text(data, "ellieedit", json.dumps(meta, ensure_ascii=False))

    dest = _unique_next_to(base_file, f"{base_file.stem}-fc")
    dest.write_bytes(data)

    # Queue sources on the existing manifest (same key rule as meld-save /
    # send-pending: gallery-root-relative when possible, else dupe-relative;
    # banked sources carry their manifest key). Library sources retire
    # nothing — the result simply lands beside the final.
    groot = _gallery_mod.GALLERY_ROOT.resolve()
    added_keys: list[str] = []
    m = {}
    if body.kind != "library":
        with manifest_lock:
            m = _load()
            now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
            for p in srcs:
                if body.kind == "gallery" and body.bank:
                    key = _gallery_mod.manifest_key(body.bank, p)
                else:
                    try:
                        key = resolved[p].resolve().relative_to(groot).as_posix()
                    except (OSError, ValueError):
                        key = p
                if key not in m:
                    m[key] = now
                    added_keys.append(key)
            _save(m)
        _audit("replace_sources", added_keys, request)

    if body.kind == "library":
        saved_rel = dest.resolve().relative_to(
            _library_mod.LIBRARY_ROOT.resolve()).as_posix()
    elif body.kind == "gallery" and body.bank:
        bank = _gallery_mod.bank_by_id(body.bank)
        saved_rel = dest.resolve().relative_to(
            Path(bank["root"]).resolve()).as_posix()
    else:
        try:
            saved_rel = dest.resolve().relative_to(groot).as_posix()
        except (OSError, ValueError):
            saved_rel = dest.name
    # Issue #14 A2: the composite is a generated image — record it,
    # embedded in the saved file first, logged with the final bytes'
    # sha256. It has no prompt/seed/workflow of its own (it is a
    # composite of the sources, not a generation), so those stay
    # absent; the sources and the base travel in extra, and the base
    # is the parent.
    _record_embedded(dest, saved_rel, "facecycle", parent_image=base_rel,
                     extra={"sources": srcs, "family": body.family})
    if body.kind == "dupe":
        entry = {"ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                 "family": body.family,
                 "members": {p: "kept" for p in srcs},
                 "note": f"replace-sources → {saved_rel}",
                 "meld_result": saved_rel}
        _dupe.LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with _dupe.LEDGER.open("a") as fh:      # append-only by design
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ── FaceCycle work-tag auto-clear (design note step 4, the loop closer):
    # when FaceCycle successfully writes its output for tagged images, the
    # FaceCycle tag clears via media_io.tags.remove — never the ledger
    # directly. Sibling tags are untouched; a FAILURE never reaches here, so
    # failed repaints keep the tag (they still need work)."""
    cleared: list[str] = []
    for p in srcs:
        try:
            if "FaceCycle" in _media_tags.get(str(resolved[p]))["tags"]:
                _media_tags.remove(str(resolved[p]), "FaceCycle")
                cleared.append(p)
        except OSError:
            pass

    return {"saved_as": saved_rel, "saved_dir": str(dest.parent),
            "pending_added": len(added_keys), "pending_count": len(m),
            "sources": srcs,
            "queue_cleared": len(cleared), "queue_cleared_paths": cleared,
            "queue_message": ("FaceCycle complete — queue tag cleared."
                              if cleared else None)}


# ---------------------------------------------------------------------------
# Work queue (design note step 4): every image carrying the FaceCycle work
# tag, grouped by dupe family when the tagged paths belong to one. Read-only
# listing — family grouping is presentation, never family-atomic processing.
# ---------------------------------------------------------------------------

_FAMILY_MAP_CACHE: tuple[float, dict] | None = None   # (families-dir mtime, abs->fid)


def _family_map() -> dict:
    """Absolute member path -> family id, cached on the families dir mtime.
    Family files are the membership source of truth (same files replace-sources
    validates against); the index rows don't carry member paths."""
    global _FAMILY_MAP_CACHE
    from . import dupe as _dupe
    fams_dir = _dupe.DUPE_DATA / "families"
    try:
        mt = fams_dir.stat().st_mtime
    except OSError:
        return {}
    if _FAMILY_MAP_CACHE and _FAMILY_MAP_CACHE[0] == mt:
        return _FAMILY_MAP_CACHE[1]
    out: dict[str, str] = {}
    if fams_dir.is_dir():
        for fp in fams_dir.glob("*.json"):
            try:
                fam = json.loads(fp.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            fid = fam.get("id") or fp.stem
            root = Path(fam.get("root") or _dupe.DUPE_ROOT)
            for m in fam.get("members", []):
                rel = m.get("path") if isinstance(m, dict) else None
                if not rel:
                    continue
                try:
                    out[str((root / rel).resolve())] = fid
                except OSError:
                    continue
    _FAMILY_MAP_CACHE = (mt, out)
    return out


@router.get("/queue")
def queue():
    """All images carrying the FaceCycle work tag, newest first, grouped by
    dupe family when the tagged paths belong to one (family id from the dupe
    family files). Items carry {root, path, name, mtime} so the frontend can
    build jailed thumb/file URLs per root. Ungrouped singles form their own
    family-less groups."""
    from . import dupe as _dupe
    from . import library as _library_mod
    roots = (("gallery", _gallery_mod.GALLERY_ROOT),
             ("dupe", _dupe.DUPE_ROOT),
             ("library", _library_mod.LIBRARY_ROOT))
    fam_map = _family_map()
    items = []
    for hit in _media_tags.all_with_tag("FaceCycle"):
        abs_path = Path(hit["path"])
        loc = None
        for name, root in roots:
            try:
                rel = abs_path.resolve().relative_to(Path(root).resolve()).as_posix()
                loc = (name, rel)
                break
            except (OSError, ValueError):
                continue
        if loc is None:
            continue    # ledger key outside every known root: not listable
        try:
            mt = abs_path.stat().st_mtime
        except OSError:
            mt = 0.0
        items.append({"root": loc[0], "path": loc[1],
                      "name": abs_path.name, "mtime": mt,
                      "family": fam_map.get(str(abs_path.resolve()))})
    items.sort(key=lambda it: it["mtime"], reverse=True)
    # Family grouping (read-only): members stay visually together; group order
    # = newest member first. Family-less items group under family: null.
    groups: dict[tuple, list] = {}
    for it in items:
        groups.setdefault((it["family"],), []).append(it)
    ordered = sorted(groups.values(),
                     key=lambda g: max(i["mtime"] for i in g), reverse=True)
    return {"tag": "FaceCycle", "count": len(items),
            "groups": [{"family": g[0]["family"], "items": g} for g in ordered]}
