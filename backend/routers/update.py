"""Update module — workflow-runner tab backend.

Design (operator spec, 2026-10-09):
  - The tab RUNS prepared ComfyUI workflows; workflows are JSON template
    files in workflows/ (env: ELLIEEDIT_WORKFLOWS_DIR), each with metadata
    (name, description) and a params block declaring the placeholder
    injection points: source image node, seed node, prompt node.
  - Width/height follow the source at runtime: presets keep the
    GetImageSize (110) -> EmptyFlux2LatentImage/Flux2Scheduler chain from
    the real run artifact, so nothing is hardcoded server-side.
  - Renders never touch the Library. Only the explicit save-family action
    writes: promote the chosen stack entry via the existing promote
    machinery, copy the stack original alongside (originals travel with
    finals), and append a version-family record to the library index.
  - Saved prompts: sidecar JSON store (data/saved-prompts.json,
    env: ELLIEEDIT_SAVED_PROMPTS), entries {name, text}.
  - No delete endpoints: destruction lives in Gallery/Dupe, not here.
"""

import base64
import copy
import io
import json
import os
import random
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel

from .. import comfy as _comfy
from .. import provenance as _prov
from ..provenance_embed import (
    apply_original_chunks as _apply_original_chunks,
    carry_text_chunks as _carry_text_chunks,
    harvest_original_chunks as _harvest_original_chunks,
)
from ..provenance_embed import record_embedded as _record_embedded
from . import gallery as _gallery_mod
from . import library as _library_mod

log = __import__("logging").getLogger("ellieedit.update")

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = Path(os.environ.get(
    "ELLIEEDIT_WORKFLOWS_DIR", str(REPO / "workflows")))
SAVED_PROMPTS_PATH = Path(os.environ.get(
    "ELLIEEDIT_SAVED_PROMPTS", str(REPO / "data" / "saved-prompts.json")))

COMFY_URL = _comfy.COMFY_URL
RUN_TIMEOUT_S = int(os.environ.get("ELLIEEDIT_UPDATE_TIMEOUT", "900"))

# Masked-inpaint denoise fence — deliberately the SAME 0.2–0.8 fence as
# Puppet's (puppet.py DENOISE_MIN/MAX, widened 2026-10-22 by Alexander):
# the inpaint recipe runs Puppet's Klein graph, so it inherits Puppet's
# fence. Kept as a local copy, not an import, so the two routers stay
# decoupled; if the fence ever moves, move both together.
INPAINT_DENOISE_MIN = 0.2
INPAINT_DENOISE_MAX = 0.8
INPAINT_DENOISE_DEFAULT = 0.45


def clamp_inpaint_denoise(v) -> float:
    try:
        d = float(v)
    except (TypeError, ValueError):
        return INPAINT_DENOISE_DEFAULT
    if d != d:  # NaN
        return INPAINT_DENOISE_DEFAULT
    return min(INPAINT_DENOISE_MAX, max(INPAINT_DENOISE_MIN, d))
# SaveImage prefix shared by the seeded presets: outputs land in the
# gallery-root tmp subfolder, addressable for the later promote, swept by
# the gallery tmp hygiene after 24h if never saved.
OUTPUT_PREFIX = "ellieedit_tmp/update"

router = APIRouter(prefix="/api/update", tags=["update"])


# ---------------------------------------------------------------------------
# Preset loading
# ---------------------------------------------------------------------------

def load_presets() -> list[dict]:
    """All valid preset templates: [{file, name, description}]."""
    out = []
    if not WORKFLOWS_DIR.is_dir():
        return out
    for p in sorted(WORKFLOWS_DIR.glob("*.json")):
        try:
            d = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and d.get("name") and isinstance(d.get("graph"), dict):
            out.append({"file": p.name, "name": d["name"],
                        "description": d.get("description", "")})
    return out


def load_preset(file: str) -> dict:
    """One preset, strictly jailed to WORKFLOWS_DIR; validates shape."""
    if not file or Path(file).name != file or not file.endswith(".json"):
        raise HTTPException(400, "invalid preset file name")
    p = WORKFLOWS_DIR / file
    if not p.is_file():
        raise HTTPException(404, f"preset not found: {file}")
    try:
        d = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise HTTPException(500, f"preset {file} is not valid JSON: {e}")
    if not isinstance(d.get("graph"), dict) or not d.get("name"):
        raise HTTPException(500, f"preset {file} missing name/graph")
    params = d.get("params") or {}
    for key in ("image", "seed", "prompt"):
        if not isinstance(params.get(key), dict):
            raise HTTPException(500, f"preset {file} missing params.{key}")
    return d


def build_run_graph(preset: dict, image_name: str, prompt: str, seed: int) -> dict:
    """Deep-copy the preset graph and inject placeholders.

    Pure (no HTTP) so preset/injection behavior is unit-testable.
    """
    params = preset["params"]
    wf = copy.deepcopy(preset["graph"])

    def _patch(node_id, input_name, value):
        node = wf.get(str(node_id))
        if node is None or "inputs" not in node:
            raise HTTPException(500, f"preset graph missing node {node_id}")
        node["inputs"][input_name] = value

    _patch(params["image"]["node"], params["image"]["input"], image_name)
    _patch(params["seed"]["node"], params["seed"]["input"], int(seed))
    _patch(params["prompt"]["node"], params["prompt"]["input"], prompt)
    # Belt and braces: any SaveImage in the graph writes to the tmp prefix
    # so renders are gallery-addressable but never pollute the root listing.
    for node in wf.values():
        if node.get("class_type") == "SaveImage":
            node["inputs"]["filename_prefix"] = OUTPUT_PREFIX
    return wf


# ---------------------------------------------------------------------------
# Saved prompts (sidecar JSON store)
# ---------------------------------------------------------------------------

def list_prompts() -> list[dict]:
    if not SAVED_PROMPTS_PATH.is_file():
        return []
    try:
        data = json.loads(SAVED_PROMPTS_PATH.read_text())
    except json.JSONDecodeError:
        return []
    return [e for e in data if isinstance(e, dict) and e.get("name")]


def save_prompts(entries: list[dict]) -> None:
    SAVED_PROMPTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SAVED_PROMPTS_PATH.write_text(
        json.dumps(entries, indent=1, ensure_ascii=False))


def add_prompt(name: str, text: str) -> list[dict]:
    name = (name or "").strip()
    if not name:
        raise HTTPException(400, "prompt name required")
    entries = [e for e in list_prompts() if e["name"] != name]
    entries.append({"name": name, "text": text or ""})
    entries.sort(key=lambda e: e["name"].lower())
    save_prompts(entries)
    return entries


def delete_prompt(name: str) -> list[dict]:
    entries = [e for e in list_prompts() if e["name"] != name]
    save_prompts(entries)
    return entries


# ---------------------------------------------------------------------------
# Comfy submit + poll (generic pattern from backend/comfy.py)
# ---------------------------------------------------------------------------

def comfy_submit(wf: dict) -> str:
    req = urllib.request.Request(
        COMFY_URL + "/prompt", data=json.dumps({"prompt": wf}).encode(),
        method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        raise HTTPException(502, f"ComfyUI rejected workflow: {detail[:2000]}")
    if "prompt_id" not in resp:
        raise HTTPException(502, f"ComfyUI did not queue: {json.dumps(resp)[:2000]}")
    return resp["prompt_id"]


def comfy_poll(pid: str, timeout: int = RUN_TIMEOUT_S) -> dict:
    """Poll history until outputs exist. Returns the image entry
    {filename, subfolder, type} of the first output-type image."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        with urllib.request.urlopen(COMFY_URL + f"/history/{pid}",
                                    timeout=30) as r:
            hist = json.loads(r.read())
        if pid not in hist:
            continue
        entry = hist[pid]
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            raise HTTPException(502, f"ComfyUI run errored: {json.dumps(status)[:2000]}")
        for node_out in entry.get("outputs", {}).values():
            for im in node_out.get("images", []):
                if im.get("type") == "output":
                    return im
        # outputs present but no output-type image: silent prune guard
        if entry.get("outputs"):
            raise HTTPException(502, "run finished without an output image")
    raise HTTPException(504, f"update run timed out after {timeout}s (pid {pid})")


def comfy_fetch_image(im: dict) -> bytes:
    url = (f"{COMFY_URL}/view?filename={urllib.parse.quote(im['filename'])}"
           f"&subfolder={urllib.parse.quote(im.get('subfolder', ''))}&type=output")
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


# ---------------------------------------------------------------------------
# Source resolution + save-family
# ---------------------------------------------------------------------------

def _foxden_output_path(rel: str):
    """Resolve a foxden/Comfy output rel (``subfolder/name`` or bare name)
    to its delivered copy under the foxden delivery dir (foxden delivers
    every render there). Returns None when no delivered copy exists —
    never a blind fetch, so truly-missing sources still 404."""
    from .foxden import delivery_dir
    name = rel.split('/')[-1]
    p = delivery_dir() / name
    return p if p.is_file() else None


def resolve_source(rel: str) -> Path:
    """Jail a client path against gallery, then dupe, then library roots."""
    p = _gallery_mod.jailed(rel)
    if p.is_file():
        return p
    from .dupe import jailed as _dupe_jailed
    p = _dupe_jailed(rel)
    if p.is_file():
        return p
    try:
        p = _library_mod.library_jailed(rel)
        if p.is_file():
            return p
    except HTTPException:
        pass
    # foxden outputs live outside all three roots (decision §7.1: the
    # save module must work on fresh Studio generations with no source)
    p = _foxden_output_path(rel)
    if p is not None:
        return p
    raise HTTPException(404, "source not found under gallery/dupe/library roots")


def _root_of(rel: str) -> tuple[str, Path]:
    """First root (gallery, then dupe, then library) holding rel.

    resolve_source() already jails each root, so a path outside all
    three raises 404 here instead of ever reaching a write.
    """
    for root_name, jail in (
            ("gallery", _gallery_mod.jailed),
            ("dupe", None),
            ("library", None)):
        try:
            if root_name == "dupe":
                from .dupe import jailed as _dupe_jailed
                p = _dupe_jailed(rel)
            elif root_name == "library":
                p = _library_mod.library_jailed(rel)
            else:
                p = jail(rel)
        except HTTPException:
            continue
        if p.is_file():
            return root_name, p
    raise HTTPException(404, "source not found under gallery/dupe/library roots")


def save_back(render_rel: str, source_rel: str) -> dict:
    """Overwrite the source file in place with the viewed render.

    No new file is created — that is the point (see issue #7: reducing
    file bloat is a core intention). Paths outside gallery/dupe/library
    roots are rejected by _root_of, and a render overwriting itself is
    rejected as a no-op.

    Library finals are NOT overwritten in place: the Library index
    records a sha256 per path, and silently changing the bytes under
    an indexed path would leave the index stale. That case returns
    409, and the caller should offer Save as new or Promote instead.
    Whether Library finals should ever be overwritable (with an index
    refresh) is an open implementation question for Ellie.
    """
    render_src = resolve_source(render_rel)
    root_name, source_dest = _root_of(source_rel)
    if root_name == "library":
        raise HTTPException(
            409, "Library finals are not overwritten in place from Update "
                 "(the Library index would go stale); use Save as new or Promote")
    if render_src.resolve() == source_dest.resolve():
        raise HTTPException(400, "render and source are the same file")
    # Preserve the source's own generation metadata (ComfyUI
    # `prompt`/`workflow`, A1111 `parameters`, ...) before the copyfile
    # destroys those bytes — the harvest must happen pre-copy because
    # source_dest IS the source file being overwritten. The chunks land
    # under `original_*` keywords AFTER the copy, still before the
    # provenance embed (which replaces only `ellieedit_provenance`, so
    # both survive; the provenance embed's record is the last word on
    # its own keyword).
    harvested = _harvest_original_chunks(source_dest)
    shutil.copyfile(render_src, source_dest)
    if harvested:
        _apply_original_chunks(source_dest, harvested)
    # Issue #14 A2: the overwritten file keeps the render's recipe (or,
    # with no render record, a record that links it to the render) —
    # embedded in the file first, logged with the final bytes' sha256.
    _record_embedded(source_dest, source_rel, "update-save-back",
                     **_prov.carry_fields([render_rel]))
    log.info("save-back %s -> %s", render_rel, source_rel)
    return {"ok": True, "overwritten": source_rel, "root": root_name,
            "bytes": source_dest.stat().st_size}


def save_new(render_rel: str, source_rel: str) -> dict:
    """Save the viewed render as a new version next to its source.

    The only case that deliberately creates a duplicate. Library
    originals save into the gallery root instead, so a new version
    never lands in the Library without going through promote/index.

    new_path is always a value the client can re-resolve through the
    same jails that accepted the source — never a bare filename, which
    would resolve under DUPE_ROOT to a different file or none at all:
    gallery-relative for gallery saves (and library originals, which
    are redirected to the gallery root above), dupe-relative for dupe
    saves under DUPE_ROOT, and the full absolute path for dupe saves
    under an allowlisted member root outside DUPE_ROOT (the dupe jail
    accepts absolute paths under member roots, so that value resolves).
    """
    render_src = resolve_source(render_rel)
    try:
        root_name, source_dest = _root_of(source_rel)
    except HTTPException as e:
        if e.status_code != 404:
            raise
        # standalone save (decision §7.1): the render has no gallery
        # source — "save as new" lands a fresh file in the gallery root
        root_name = "gallery"
        source_dest = _gallery_mod.GALLERY_ROOT / Path(source_rel).name
    dest_dir = source_dest.parent if root_name != "library" else _gallery_mod.GALLERY_ROOT
    # The render is always PNG bytes (ComfyUI output); naming the save
    # with the SOURCE's suffix produced files like 2736-update.jpg that
    # were actually PNG data (found 2026-11-28). Use the render's own
    # suffix — adjacency by stem is what matters, not extension mimicry.
    dest = _unique_dest(dest_dir, f"{source_dest.stem}-update{render_src.suffix}")
    # Carry the source's generation metadata into the new sibling under
    # `original_*` keywords — same preservation as save-over. Semantic
    # difference to note: here the source is NOT consumed (save-over
    # rescues bytes about to be overwritten); this duplicates DNA into a
    # sibling so the new version carries the full ancestry of its
    # pixels. Harvest pre-copy, apply post-copy (see save_back). If the
    # render's parent IS the source, harvest yields the parent's raw
    # chunks (full workflow text) while carry_fields only summarizes
    # named fields — no collision: harvest skips `ellieedit_provenance`
    # (which the record embed replaces), and `original_*` keywords are
    # prefixed without ever overwriting the provenance chunk.
    harvest = _harvest_original_chunks(source_dest)
    shutil.copyfile(render_src, dest)
    if harvest:
        _apply_original_chunks(dest, harvest)
    if root_name in ("gallery", "library"):
        new_rel = dest.relative_to(_gallery_mod.GALLERY_ROOT).as_posix()
    else:
        from .dupe import DUPE_ROOT as _dupe_root
        try:
            new_rel = dest.relative_to(_dupe_root).as_posix()
        except ValueError:
            new_rel = dest.as_posix()
    # Issue #14 A2: the new version carries the render's recipe —
    # embedded in the file first, logged with the final bytes' sha256.
    _record_embedded(dest, new_rel, "update-save-new",
                     **_prov.carry_fields([render_rel]))
    log.info("save-new %s -> %s", render_rel, new_rel)
    return {"ok": True, "new_path": new_rel, "root": root_name}


# Reveal-commit temp files: `.<name>.ee-reveal-<pid>.tmp` beside the
# dest. A crash between write and os.replace orphans one. It can
# never surface or be saved — gallery/dupe/library/provenance walks
# skip dotfiles, image listings also filter by extension (.tmp is
# not one), and foxden save-outputs skips dot names — but orphans
# should not accumulate either (PR #86 review): swept at startup
# over the bounded staging dirs (foxden delivery, gallery tmp tree)
# and opportunistically in the dest directory on every commit,
# which covers dests under any root. Age-guarded so a concurrent
# commit's live temp (write+replace is seconds) is never unlinked.
REVEAL_TMP_RE = re.compile(r"^\..*\.ee-reveal-\d+\.tmp$")
REVEAL_ORPHAN_MAX_AGE_S = 300


def sweep_reveal_orphans(dirs, *, recursive: bool = False,
                         max_age_s: float = REVEAL_ORPHAN_MAX_AGE_S,
                         now: float | None = None) -> int:
    """Unlink aged reveal-commit temp orphans in dirs. Best-effort,
    tolerates missing dirs; returns files removed."""
    removed = 0
    cutoff = (time.time() if now is None else now) - max_age_s
    for base in dirs:
        try:
            base = Path(base)
            if not base.is_dir():
                continue
            if recursive:
                candidates = []
                for dirpath, _dirnames, filenames in os.walk(base):
                    candidates.extend(Path(dirpath) / n for n in filenames)
            else:
                candidates = list(base.iterdir())
        except OSError:
            continue
        for p in candidates:
            if not REVEAL_TMP_RE.match(p.name):
                continue
            try:
                if p.is_file() and p.stat().st_mtime <= cutoff:
                    p.unlink()
                    removed += 1
            except OSError:
                continue
    if removed:
        log.info("reveal orphan sweep: removed %d temp file(s)", removed)
    return removed


def _fingerprint_key_matches(key: str, dest_abs: str) -> bool:
    """Does a dupe cache.db key name the file at dest_abs?

    Keys are ``<label>:<rel>`` (dupe/gather/lib/rootN/gallery-<bank>-
    <hash> folder scans), label-less canonical rels, or absolute
    paths. The label's root is not always derivable here (folder-scan
    and rootN labels), so a relative key matches when dest_abs ends
    with ``/<rel>``. That can over-match a same-suffix file under a
    different root — harmless: a deleted fingerprint row only forces
    a re-hash on the next scan, never a wrong verdict."""
    key = str(key).replace("\\", "/")
    if key == dest_abs:
        return True
    rel = key.split(":", 1)[1] if ":" in key else key
    if Path(rel).is_absolute():
        return rel == dest_abs
    rel = rel.lstrip("/")
    return bool(rel) and dest_abs.endswith("/" + rel)


def _invalidate_dupe_fingerprints(dest: Path) -> int:
    """Drop dupe hash-cache rows naming dest (PR #86 review).

    Reveal-commit replaces bytes in place, possibly under the dupe
    root. The scan stores validate rows on (size, whole-second
    mtime), so a same-size commit inside the same second as the
    cached row would be trusted stale; the similar-search universe
    reads cache.db rows with NO size/mtime validation at all. Either
    way the old pixels' hashes must not survive the commit. Both
    tables (hashes, hashes_v2) are pruned by key match; deleting the
    rows also changes cache.db's file key, so the in-memory similar
    universe rebuilds. Family JSONs keep their member hashes — a
    claimed member's family was formed on the old pixels and is not
    rewritten here. Best-effort: the commit already landed, a sick
    cache must not fail it. Returns rows removed."""
    try:
        from .dupe import DUPE_DATA
        db = DUPE_DATA / "cache.db"
        if not db.is_file():
            return 0
        dest_abs = str(Path(dest).resolve()).replace("\\", "/")
        import sqlite3
        removed = 0
        con = sqlite3.connect(str(db))
        try:
            tables = {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ("hashes", "hashes_v2"):
                if table not in tables:
                    continue
                keys = [r[0] for r in con.execute(
                    f"SELECT path FROM {table}")]
                for key in keys:
                    if _fingerprint_key_matches(key, dest_abs):
                        cur = con.execute(
                            f"DELETE FROM {table} WHERE path=?", (key,))
                        removed += cur.rowcount
            con.commit()
        finally:
            con.close()
        return removed
    except Exception:
        log.warning("reveal-commit: dupe fingerprint invalidation "
                    "failed for %s", dest, exc_info=True)
        return 0


def reveal_commit(render_rel: str, image_b64: str) -> dict:
    """Reveal-original commit (2026-12-22, Alexander): flatten the
    painted mix INTO the current result, in place.

    B was generated off A; painting A back through parts of B and
    committing makes the mix the new B — same path, same candidate
    identity, no new file, no History entry, and NO extra provenance
    record: this function deliberately never calls _record_embedded
    or the provenance log. Provenance is written at save, exactly as
    for any other B (save-back/save-new/save-family carry B's recipe
    by path). B's own embedded text chunks (ComfyUI workflow/prompt,
    ellieedit_provenance, carried original_*) are spliced verbatim
    into the new pixel bytes — still B's metadata, under B's keywords.

    Fences: PNG only, dimensions must equal the existing result's
    (commit never resizes the result), Library finals are refused
    (same stale-index rationale as save_back), paths jailed through
    the same roots as save (gallery/dupe, foxden delivery fallback).
    Write is atomic (temp in the same directory + os.replace)."""
    raw_s = (image_b64 or "").strip()
    if raw_s.startswith("data:"):
        if "," not in raw_s:
            raise HTTPException(400, "reveal image data URL is malformed")
        raw_s = raw_s.split(",", 1)[1]
    try:
        png = base64.b64decode(raw_s, validate=True)
    except Exception:
        raise HTTPException(400, "reveal image is not valid base64")
    if len(png) > 64 * 1024 * 1024:
        raise HTTPException(400, "reveal image is too large")
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise HTTPException(400, "reveal commit image must be PNG")
    try:
        with Image.open(io.BytesIO(png)) as im:
            im.load()
            # EXIF-transposed on BOTH sides (PR #86 review): the
            # dimension check compares displayed sizes, so an
            # orientation-carrying mix or result is measured the
            # same way. Canvas PNGs carry no orientation (no-op).
            new_size = ImageOps.exif_transpose(im).size
    except Exception:
        raise HTTPException(400, "reveal image is not a valid image")
    try:
        root_name, dest = _root_of(render_rel)
    except HTTPException as e:
        if e.status_code != 404:
            raise
        # FoxDen generation outputs: the delivered copy is the file
        # save resolves through, so it is the file commit replaces.
        dest = _foxden_output_path(render_rel)
        if dest is None:
            raise
        root_name = "foxden-delivery"
    if root_name == "library":
        raise HTTPException(
            409, "Library finals are not overwritten in place "
                 "(the Library index would go stale); reveal-commit "
                 "only flattens into a fresh result")
    old_bytes = dest.read_bytes()
    try:
        with Image.open(io.BytesIO(old_bytes)) as im:
            old_size = ImageOps.exif_transpose(im).size
    except Exception:
        raise HTTPException(400, "existing result is not a readable image")
    if new_size != old_size:
        raise HTTPException(
            400, f"reveal mix is {new_size[0]}x{new_size[1]} but the "
                 f"result is {old_size[0]}x{old_size[1]} — commit "
                 "never resizes the result; nothing was written")
    final = _carry_text_chunks(old_bytes, png)
    # Pre-replacement fingerprint, for thumb invalidation below.
    try:
        _pre = dest.stat()
        pre_mtime_ns, pre_size = _pre.st_mtime_ns, _pre.st_size
    except OSError:
        pre_mtime_ns, pre_size = 0, len(old_bytes)
    # Opportunistic orphan sweep in the dest directory (any root):
    # a previous crash's temp here is cleaned by the next commit.
    sweep_reveal_orphans([dest.parent])
    tmp = dest.with_name(f".{dest.name}.ee-reveal-{os.getpid()}.tmp")
    try:
        tmp.write_bytes(final)
        os.replace(tmp, dest)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise HTTPException(500, f"reveal commit write failed: {e}")
    # Bytes changed under a stable path: nothing keyed on the old
    # bytes may serve them again (PR #86 review). Dupe fingerprint
    # rows naming this file are dropped (scan stores validate on
    # size+whole-second mtime; similar-search trusts rows outright),
    # and the cached thumbnail under the pre-commit fingerprint is
    # unlinked (the thumb cache is path+mtime_ns+size keyed, so this
    # is belt-and-braces for coarse filesystem ticks).
    pruned = _invalidate_dupe_fingerprints(dest)
    try:
        _gallery_mod.invalidate_thumbnail(dest, pre_mtime_ns, pre_size)
    except Exception:
        log.warning("reveal-commit: thumb invalidation failed for %s",
                    dest, exc_info=True)
    log.info("reveal-commit %s (%dx%d, %d bytes, no provenance record, "
             "%d dupe fingerprint row(s) invalidated)",
             render_rel, new_size[0], new_size[1], len(final), pruned)
    return {"ok": True, "path": render_rel, "root": root_name,
            "bytes": len(final),
            "width": new_size[0], "height": new_size[1],
            "dupe_fingerprints_invalidated": pruned}


def _unique_dest(dest_dir: Path, name: str) -> Path:
    dest = dest_dir / name
    if not dest.exists():
        return dest
    stem, suffix = Path(name).stem, Path(name).suffix
    for i in range(1, 1000):
        cand = dest_dir / f"{stem}-{i}{suffix}"
        if not cand.exists():
            return cand
    raise HTTPException(409, "could not find unique destination name")


def save_family(render_rel: str, original_path: str, tag: str | None,
                intermediates: list[str] | None = None,
                recipe: str | None = None, masked: bool = False) -> dict:
    """Promote the chosen render via the existing promote machinery, copy
    the stack original into the library alongside it, and append a
    version-family record so originals travel with finals. recipe/masked
    (2026-10-24) note how the final was made — a masked-inpaint final
    records recipe='masked-inpaint', masked=True — additive fields only,
    so old records stay valid."""
    render_src = resolve_source(render_rel)
    # Issue #14 A1: the render's recipe travels into the Library with it
    # (promote_move embeds it in the index record and the provenance log).
    record = _library_mod.promote_move(
        render_src, (tag or "").strip().lower() or None,
        recipe=_prov.recipe_fields(_prov.lookup_parent([render_rel])))
    final_rel = record["path"]
    family_id = uuid.uuid4().hex[:12]
    tag_dir = _library_mod.LIBRARY_ROOT / Path(final_rel).parent.name
    tag_dir.mkdir(parents=True, exist_ok=True)
    orig_src = resolve_source(original_path)
    orig_dest = _unique_dest(tag_dir, f"{Path(final_rel).stem}-original{orig_src.suffix}")
    # Carry the travelling original's own generation metadata through
    # the copy (harvest pre-copy, apply post-copy — see save_back).
    orig_harvest = _harvest_original_chunks(orig_src)
    shutil.copyfile(orig_src, orig_dest)
    if orig_harvest:
        _apply_original_chunks(orig_dest, orig_harvest)
    orig_rel = orig_dest.relative_to(_library_mod.LIBRARY_ROOT).as_posix()
    # Issue #14 A2: the travelling original keeps the source's recipe —
    # embedded in the file first, logged with the final bytes' sha256.
    _record_embedded(
        orig_dest, orig_rel, "update-save-family-original",
        **_prov.carry_fields([original_path]))
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    _library_mod.append_index({
        "path": orig_rel, "tags": record["tags"],
        "promoted_from": orig_src.name, "ts": now,
        "sha256": _library_mod.sha256_of(orig_dest),
        "kind": "version-original", "family_id": family_id,
    })
    final_rec = {
        "path": final_rel, "tags": record["tags"],
        "promoted_from": record.get("promoted_from", ""), "ts": now,
        "sha256": record.get("sha256", ""),
        "kind": "version-family", "family_id": family_id,
        "original": orig_rel, "final": final_rel,
        "intermediates": list(intermediates or []),
    }
    if recipe is not None:   # additive: old callers omit it, records stay valid
        final_rec["recipe"] = recipe
        final_rec["masked"] = bool(masked)
    if record.get("provenance"):   # Issue #14 A1: recipe carried by promote
        final_rec["provenance"] = record["provenance"]
    _library_mod.append_index(final_rec)
    log.info("save-family %s: original=%s final=%s tag=%s",
             family_id, orig_rel, final_rel, record["tags"])
    return {"ok": True, "family_id": family_id, "final": final_rel,
            "original": orig_rel, "tags": record["tags"]}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

class RunBody(BaseModel):
    preset: str
    path: str
    prompt: str = ""
    seed: int | None = None
    random: bool = True


@router.get("/presets")
def presets_endpoint():
    return {"presets": load_presets()}


# ---------------------------------------------------------------------------
# Async jobs (FoxDen-style submit/poll, 2026-10-24)
#
# /run used to block the request up to 900 s (Claude flagged it). The
# async endpoints below are the new path: submit returns a job_id at
# once, the client polls /jobs/{id}. The synchronous /run stays as a
# thin wrapper over the same _execute_run so old callers and tests keep
# working until the async variant is proven, then it can go away.
# Jobs are in-memory only (a restart drops them — same tradeoff as
# FoxDen's pending meta); no temp files are written per poll or per
# attempt, and a job's only disk write is its single result file.
# ---------------------------------------------------------------------------

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()

# Memory retention (2026-12-05): _jobs used to grow without bound and
# each finished job held its full render as a base64 data URL — the
# backend hit 3.6 GB RSS in 21 hours. Finished jobs are now pruned on
# every submit / poll / completion (amortized, lock-held): a finished
# job is dropped once it is older than _JOBS_FINISHED_TTL_S, and the
# finished set is capped at _JOBS_MAX_FINISHED (oldest first). Queued
# and running jobs are never pruned. The two rules together bound the
# retained payloads to the last ~50 finishes inside a 30-minute window;
# a job nobody collects is still dropped by the same rules. A prune
# pass only runs on job activity, so an idle backend keeps its last
# finished set until the next submit/poll — the count cap is the hard
# bound on that set.
_JOBS_MAX_FINISHED = 50
_JOBS_FINISHED_TTL_S = 30 * 60


def _prune_jobs_locked(now: float | None = None) -> None:
    """Drop finished jobs past the TTL, then oldest-first down to the
    count cap. Caller must hold _jobs_lock."""
    now = time.time() if now is None else now
    finished = [jid for jid, job in _jobs.items()
                if job.get("status") in ("done", "error")]
    for jid in finished:
        if now - job_finished_at(_jobs[jid]) > _JOBS_FINISHED_TTL_S:
            _jobs.pop(jid, None)
    finished = [jid for jid, job in _jobs.items()
                if job.get("status") in ("done", "error")]
    if len(finished) > _JOBS_MAX_FINISHED:
        finished.sort(key=lambda jid: job_finished_at(_jobs[jid]))
        for jid in finished[:len(finished) - _JOBS_MAX_FINISHED]:
            _jobs.pop(jid, None)


def job_finished_at(job: dict) -> float:
    """When a job finished (done/error); 0.0 when it never did, so an
    unfinished job sorts first and is never TTL-pruned."""
    try:
        return float(job.get("finished_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _job_new() -> str:
    jid = uuid.uuid4().hex[:16]
    with _jobs_lock:
        _prune_jobs_locked()
        _jobs[jid] = {"status": "queued"}
    return jid


def _job_run(jid: str, fn) -> None:
    with _jobs_lock:
        _jobs[jid]["status"] = "running"
    try:
        result = fn()
    except HTTPException as e:
        with _jobs_lock:
            _jobs[jid] = {"status": "error",
                          "error": str(e.detail)[:2000],
                          "finished_at": time.time()}
    except Exception as e:
        with _jobs_lock:
            _jobs[jid] = {"status": "error", "error": str(e)[:2000],
                          "finished_at": time.time()}
    else:
        with _jobs_lock:
            _jobs[jid] = {"status": "done", "result": result,
                          "finished_at": time.time()}
    finally:
        with _jobs_lock:
            _prune_jobs_locked()


def _start_job(fn) -> str:
    jid = _job_new()
    threading.Thread(target=_job_run, args=(jid, fn), daemon=True).start()
    return jid


@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    if not job_id.replace("-", "").isalnum():
        raise HTTPException(400, "bad job id")
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(404, f"unknown job: {job_id}")
        # First delivery hands the poller the full result — both live
        # consumers (Update's pollJob, Studio's runMask) use data.image
        # as the canvas/candidate URL on that first done poll — then
        # the base64 payload is dropped from the stored job so it is
        # never retained past delivery. render_path (the filename)
        # stays, so a later poll can still name the file on disk. The
        # response keeps the pre-strip result: the stored dict is
        # replaced, never mutated, so the returned payload is intact.
        response = {"job_id": job_id, **job}
        if job.get("status") == "done":
            result = job.get("result")
            if isinstance(result, dict) and "image" in result:
                job["result"] = {k: v for k, v in result.items()
                                 if k != "image"}
        _prune_jobs_locked()
    return response


def _execute_run(body: RunBody) -> dict:
    """One preset run, factored out of /run so the async job runs the
    identical code path (same return shape, same upload/poll/fetch)."""
    preset = load_preset(body.preset)
    src = resolve_source(body.path)
    seed = random.getrandbits(48) if (body.random or body.seed is None) else int(body.seed)
    try:
        image_name = _comfy._comfy_upload(
            src.read_bytes(), f"update_{uuid.uuid4().hex[:8]}{src.suffix or '.png'}")
    except RuntimeError as e:
        # Upload failures (incl. the full-drive 500) surface as a 502
        # with the named cause, not a bare 500.
        raise HTTPException(502, str(e))
    wf = build_run_graph(preset, image_name, body.prompt, seed)
    pid = comfy_submit(wf)
    log.info("update run queued %s preset=%s seed=%d src=%s", pid, body.preset, seed, body.path)
    im = comfy_poll(pid)
    data = comfy_fetch_image(im)
    render_rel = None
    # Outputs land in the shared comfy output root (= gallery root); expose
    # the gallery-relative path so the render can be promoted later.
    sub = im.get("subfolder", "")
    cand = (_gallery_mod.GALLERY_ROOT / sub / im["filename"])
    if cand.is_file():
        render_rel = (Path(sub) / im["filename"]).as_posix()
    # Issue #14 A2: the first recipe record an Update render ever gets.
    # Steps/size/LoRAs are not exposed by the preset graph in a standard
    # way, so they stay absent — never invented. Embedded in the render
    # file first, logged with the final bytes' sha256.
    if render_rel:
        _record_embedded(cand, render_rel, "update", prompt=body.prompt,
                         workflow=body.preset, seed=seed,
                         parent_image=body.path)
    return {"ok": True, "prompt_id": pid, "seed": seed,
            "image": "data:image/png;base64," + base64.b64encode(data).decode(),
            "render_path": render_rel, "recipe": body.preset, "masked": False}


@router.post("/run")
def run(body: RunBody):
    return _execute_run(body)


@router.post("/run-async")
def run_async(body: RunBody):
    """Submit a preset run; poll /jobs/{job_id} for the result."""
    return {"job_id": _start_job(lambda: _execute_run(body))}


# ---------------------------------------------------------------------------
# Masked inpaint (2026-10-24) — the FIRST brick of the shared ComfyUI
# engine layer, and deliberately NOT a fourth inpaint graph.
#
# The recipe runs Puppet Theater's existing, test-pinned machinery in
# backend/comfy.py — comfy_inpaint_klein: the Klein mask-fenced INPAINT
# graph (BasicScheduler denoise + SetLatentNoiseMask, prompt in charge
# inside the mask, no ReferenceLatent/ColorMatchV2) plus host-side
# composite_back, which keeps every unmasked pixel pixel-exact. This
# endpoint is only the Update-side recipe and mask plumbing around it:
# mask decode/normalize, denoise fence, async job, result file.
#
# Temp-write discipline (2026-10-24 disk-full lesson): the whole path is
# in-memory bytes — source read, mask decoded, uploads to Comfy, result
# fetched — plus exactly ONE bounded write: the result PNG under
# ellieedit_tmp/update, the same lifecycle class as /run renders, so the
# render can be saved to the Library later. No per-poll, per-attempt,
# or per-chunk files anywhere.
# ---------------------------------------------------------------------------

class InpaintLoraSpec(BaseModel):
    name: str
    strength_model: float = 1.0


class InpaintBody(BaseModel):
    path: str
    prompt: str = ""
    mask_b64: str = ""     # data URL or bare base64 PNG; WHITE = regenerate
    denoise: float | None = None
    seed: int | None = None
    random: bool = True
    # Mask engine selector (2026-12-17): 'klein-4b' (default) and legacy
    # 'klein' route to comfy_inpaint_klein; 'klein_9b_v2' routes to the
    # two-reference Klein 9B v2 graph (subject/style refs + mask fence).
    workflow: str = "klein-4b"
    # Detail crop (2026-12-18, port of FaceCycle's Detail Crop): run the
    # engine on a bbox+ring crop of the mask enlarged 1.5× (longest side
    # clamped to 2048) instead of the full frame — more latent pixels
    # under the mask, finer detail. Result composites back at the exact
    # crop rect.
    detail_crop: bool = False
    # Shared Studio LoRA stack (2026-12-18): the same pins Generate
    # sends, chained into the mask graph by comfy.apply_loras.
    loras: list[InpaintLoraSpec] = []


def _decode_mask(mask_b64: str) -> bytes:
    s = (mask_b64 or "").strip()
    if s.startswith("data:"):
        if "," not in s:
            raise HTTPException(400, "mask data URL is malformed")
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s, validate=True)
    except Exception:
        raise HTTPException(400, "mask is not valid base64")
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
    except Exception:
        raise HTTPException(400, "mask is not a valid image")
    return raw


def _oriented_png(src_png: bytes) -> bytes:
    """Source bytes with EXIF orientation applied, re-encoded as PNG.

    Browsers auto-rotate displayed JPEGs by EXIF; PIL does not. The
    mask canvas is sized from the displayed (rotated) image, so an
    unrotated source made _normalize_mask measure the wrong size and
    the painted region land rotated/offset. Transposing here — before
    mask sizing, the Comfy upload, and composite_back — keeps all three
    in the displayed orientation. No-op for images without EXIF.
    """
    with Image.open(io.BytesIO(src_png)) as im:
        oriented = ImageOps.exif_transpose(im)
        buf = io.BytesIO()
        oriented.save(buf, "PNG")
        return buf.getvalue()


def _normalize_mask(mask_raw: bytes, src_png: bytes) -> str:
    """Mask to source size (BILINEAR), grayscale, feathered, base64.
    Raises 400 when the mask is all black — nothing painted means
    nothing to regenerate, and a no-op Comfy run would burn a
    generation for nothing.

    Feather (2026-12-17): the painted mask used to ship raw — crisp
    brush stroke, crisp seam, because composite_back restores original
    pixels outside the mask pixel-exact. Now: hard-threshold at 128,
    grow the white region ~3px (MaxFilter 7) so regeneration extends
    slightly UNDER the original edge, then GaussianBlur(6) to fade the
    boundary. Image.composite treats soft mask values as alpha, so the
    result blends instead of cutting. FaceCycle has had this contract
    since Meld salvage §2; the Studio mask path never did."""
    with Image.open(io.BytesIO(src_png)) as im:
        size = ImageOps.exif_transpose(im).size
    with Image.open(io.BytesIO(mask_raw)) as im:
        mask = im.convert("L")
    if mask.size != size:
        mask = mask.resize(size, Image.BILINEAR)
    if mask.getextrema()[1] == 0:
        raise HTTPException(400, "mask is empty — paint a region to regenerate first")
    mask = mask.point(lambda p: 255 if p >= 128 else 0)
    mask = mask.filter(ImageFilter.MaxFilter(7))
    mask = mask.filter(ImageFilter.GaussianBlur(6))
    buf = io.BytesIO()
    mask.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _store_update_render(png: bytes) -> str | None:
    """Single bounded result write, mirroring /run's render lifecycle:
    ellieedit_tmp/update under the gallery root (gallery-addressable for
    save-family). Returns the gallery-relative path, or None on failure
    (the base64 result still returns — the stack entry just can't save
    until it has a path)."""
    try:
        d = _gallery_mod.GALLERY_ROOT / "ellieedit_tmp" / "update"
        d.mkdir(parents=True, exist_ok=True)
        name = f"inpaint-{uuid.uuid4().hex[:10]}.png"
        (d / name).write_bytes(png)
        return f"ellieedit_tmp/update/{name}"
    except OSError as e:
        log.warning("[update inpaint] render store failed: %s", e)
        return None


def _detail_crop(src_png: bytes, mask_png: bytes):
    """FaceCycle Detail Crop math, server-side. Crop to the mask's white
    bbox plus a 32% context ring, enlarge so the longest crop side is
    min(2048, 1.5× native) (even dims), return (crop_png, crop_mask_png,
    rect). rect is None when the mask is empty or the crop wouldn't
    enlarge — caller falls back to native."""
    import io
    src = Image.open(io.BytesIO(src_png)).convert("RGB")
    mask = Image.open(io.BytesIO(mask_png)).convert("L")
    bbox = mask.point(lambda p: 255 if p > 32 else 0).getbbox()
    if not bbox:
        return src_png, mask_png, None
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    pad = round(0.32 * max(w, h))
    cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
    cx1, cy1 = min(src.width, x1 + pad), min(src.height, y1 + pad)
    cw, ch = cx1 - cx0, cy1 - cy0
    target = min(2048, round(max(cw, ch) * 1.5))
    scale = target / max(cw, ch)
    if scale <= 1.01:
        return src_png, mask_png, None
    even = lambda n: max(2, int(n // 2) * 2)
    cw2, ch2 = even(cw * scale), even(ch * scale)
    buf = io.BytesIO()
    src.crop((cx0, cy0, cx1, cy1)).resize((cw2, ch2), Image.LANCZOS).save(buf, "PNG")
    crop_png = buf.getvalue()
    buf = io.BytesIO()
    mask.crop((cx0, cy0, cx1, cy1)).resize((cw2, ch2), Image.LANCZOS).save(buf, "PNG")
    return crop_png, buf.getvalue(), (cx0, cy0, cx1, cy1)


def _paste_back(render_png: bytes, full_png: bytes, rect, mask_png: bytes) -> bytes:
    """Composite a detail-crop render back into the full image at rect,
    through the (slightly feathered) mask so the Krea full-frame
    regeneration keeps clean seams; for the Klein engines the paste is
    pixel-identical outside the mask because the engine already restored
    the original crop pixels there."""
    import io
    full = Image.open(io.BytesIO(full_png)).convert("RGB")
    crop = Image.open(io.BytesIO(render_png)).convert("RGB").resize(
        (rect[2] - rect[0], rect[3] - rect[1]), Image.LANCZOS)
    m = Image.open(io.BytesIO(mask_png)).convert("L").crop(rect).filter(
        ImageFilter.GaussianBlur(2))
    full.paste(crop, (rect[0], rect[1]), m)
    buf = io.BytesIO()
    full.save(buf, "PNG")
    return buf.getvalue()


def _validate_inpaint_loras(loras) -> list[dict]:
    # Same fence as foxden/generate: at most 8, strength ±5, known
    # names only when the LoRA dir is readable.
    if len(loras) > 8:
        raise HTTPException(400, "at most 8 LoRAs")
    from .foxden import scan_loras
    avail = set(scan_loras())
    out = []
    for lo in loras:
        if not -5.0 <= lo.strength_model <= 5.0:
            raise HTTPException(400, f"strength out of range: {lo.name}")
        if avail and lo.name not in avail:
            raise HTTPException(400, f"unknown LoRA: {lo.name}")
        out.append({"name": lo.name,
                    "strength_model": float(lo.strength_model)})
    return out


def _execute_inpaint(body: InpaintBody) -> dict:
    loras = _validate_inpaint_loras(body.loras)
    src = resolve_source(body.path)
    # EXIF orientation applied once, upstream of mask sizing (which
    # also transposes) and the Comfy upload, so all three agree.
    src_png = _oriented_png(src.read_bytes())
    mask_b64 = _normalize_mask(_decode_mask(body.mask_b64), src_png)
    # Detail crop (FaceCycle port): crop to mask bbox + 32% ring, enlarge
    # 1.5×, run the engine on the crop, paste back at the exact rect.
    # Fails soft to native when the mask is empty or the crop wouldn't
    # grow (already ≥ target). rect stays None on the native path.
    crop_rect = None
    mask_png = base64.b64decode(mask_b64.split(",")[-1])
    full_png = src_png   # native frame kept for paste-back
    if body.detail_crop:
        try:
            crop_png, crop_mask_png, crop_rect = _detail_crop(src_png, mask_png)
            if crop_rect:
                src_png = crop_png
                mask_b64 = base64.b64encode(crop_mask_png).decode()
        except Exception as e:
            log.warning("[update inpaint] detail crop skipped: %s", e)
            crop_rect = None
    seed = random.getrandbits(48) if (body.random or body.seed is None) else int(body.seed)
    denoise = clamp_inpaint_denoise(body.denoise)
    # Empty stack keeps the pre-LoRA engine call shape exactly.
    lora_kw = {"loras": loras} if loras else {}
    try:
        if body.workflow == "klein_9b_v2":
            png = _comfy.comfy_inpaint_klein_9b_v2(
                base64.b64encode(src_png).decode(), mask_b64,
                body.prompt or "", denoise=denoise, seed=seed, **lora_kw)
            wf_id = "klein_9b_v2"
        elif body.workflow == "krea2-ref":
            # Krea2 repaint engine (2026-12-18): the FaceCycle Repaint
            # default (comfy_repaint / build_repaint_workflow), now wired
            # as a Studio mask engine so the Mask picker can enable the
            # schema's krea2 turbo edit model. Denoise passes through;
            # 0.45 default reads higher on Krea — FaceCycle ships 0.5.
            png = _comfy.comfy_repaint(
                base64.b64encode(src_png).decode(), mask_b64,
                body.prompt or "", denoise=denoise, seed=seed, **lora_kw)
            wf_id = "krea2-ref"
        else:   # 'klein-4b' (default) and legacy 'klein'
            png = _comfy.comfy_inpaint_klein(
                base64.b64encode(src_png).decode(), mask_b64,
                body.prompt or "", denoise=denoise, seed=seed, **lora_kw)
            wf_id = "klein-4b"
    except Exception as e:
        log.error("[update inpaint] ERROR: %s", e)
        raise HTTPException(502, f"masked inpaint failed: {e}")
    if crop_rect:
        try:
            png = _paste_back(png, full_png, crop_rect, mask_png)
        except Exception as e:
            log.error("[update inpaint] paste-back failed: %s", e)
            raise HTTPException(502, f"detail-crop paste-back failed: {e}")
    render_path = _store_update_render(png)
    # Issue #14 A2: recipe record for the inpaint render — embedded in
    # the stored render first, logged with the final bytes' sha256.
    if render_path:
        _record_embedded(
            _gallery_mod.GALLERY_ROOT / render_path, render_path, "update",
            prompt=body.prompt, workflow="masked-inpaint", seed=seed,
            denoise=denoise, parent_image=body.path, loras=loras,
            extra={"mask_engine": wf_id, "detail_crop": bool(crop_rect)})
    return {"ok": True, "seed": seed, "denoise": denoise,
            "workflow": wf_id,
            "image": "data:image/png;base64," + base64.b64encode(png).decode(),
            "image": "data:image/png;base64," + base64.b64encode(png).decode(),
            "render_path": render_path,
            "recipe": "masked-inpaint", "masked": True}


@router.post("/inpaint-async")
def inpaint_async(body: InpaintBody):
    """Submit a masked inpaint; poll /jobs/{job_id} for the result."""
    return {"job_id": _start_job(lambda: _execute_inpaint(body))}


@router.get("/prompts")
def prompts_get():
    return {"prompts": list_prompts()}


class PromptBody(BaseModel):
    name: str
    text: str = ""


@router.post("/prompts")
def prompts_post(body: PromptBody):
    return {"prompts": add_prompt(body.name, body.text)}


@router.delete("/prompts")
def prompts_delete(name: str = Query(...)):
    return {"prompts": delete_prompt(name)}


class SaveFamilyBody(BaseModel):
    render_path: str
    original_path: str
    tag: str | None = None
    intermediates: list[str] = []
    recipe: str | None = None
    masked: bool = False


@router.post("/save-family")
def save_family_endpoint(body: SaveFamilyBody):
    return save_family(body.render_path, body.original_path, body.tag,
                       body.intermediates, body.recipe, body.masked)


class SaveBackBody(BaseModel):
    render_path: str
    source_path: str


@router.post("/save-back")
def save_back_endpoint(body: SaveBackBody):
    return save_back(body.render_path, body.source_path)


class SaveNewBody(BaseModel):
    render_path: str
    source_path: str


@router.post("/save-new")
def save_new_endpoint(body: SaveNewBody):
    return save_new(body.render_path, body.source_path)


class RevealCommitBody(BaseModel):
    render_path: str
    image_b64: str = ""     # data URL or bare base64 PNG, result-sized


@router.post("/reveal-commit")
def reveal_commit_endpoint(body: RevealCommitBody):
    return reveal_commit(body.render_path, body.image_b64)
