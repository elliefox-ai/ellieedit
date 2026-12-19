"""Workflow vault (2026-12-19, Alexander): rescue a good image's Comfy
workflow before anything happens to the image.

A save verifies the image carries an embedded Comfy workflow that
parses valid — the UI `workflow` chunk preferred (the layout Comfy
loads back), else the API-format `prompt` graph — and stores the
PAIR in the vault: a copy of the image (so what the workflow
produces stays visible) + the workflow JSON + meta. Absent or
invalid embedded data is rejected honestly; nothing is guessed.

Storage: data/workflow-vault/<id>/{image<ext>, workflow.json,
meta.json} (env ELLIEEDIT_WORKFLOW_VAULT). Dedupe by canonical
workflow hash: saving the same workflow again returns the existing
entry, never a second copy.
"""

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel

from . import gallery as _gallery_mod
from . import library as _library_mod

router = APIRouter(prefix="/api/workflow-vault", tags=["workflow-vault"])

MAX_WORKFLOW_BYTES = 8 * 1024 * 1024
_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_lock = threading.Lock()


def vault_dir() -> Path:
    return Path(os.environ.get(
        "ELLIEEDIT_WORKFLOW_VAULT",
        str(Path(__file__).resolve().parents[2] / "data" / "workflow-vault")))


# ------------------------------------------------------------ validation

def _valid_ui_workflow(obj) -> bool:
    """Comfy UI workflow: {nodes: [{id, type, ...}], links: [...]}."""
    if not isinstance(obj, dict):
        return False
    nodes = obj.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return False
    return all(isinstance(n, dict) and "id" in n
               and isinstance(n.get("type"), str) and n["type"]
               for n in nodes)


def _valid_api_prompt(obj) -> bool:
    """Comfy API/prompt graph: {node_id: {class_type, inputs}}."""
    if not isinstance(obj, dict) or not obj:
        return False
    return all(isinstance(v, dict)
               and isinstance(v.get("class_type"), str) and v["class_type"]
               and isinstance(v.get("inputs", {}), dict)
               for v in obj.values())


def extract_embedded_workflow(path: Path):
    """-> (kind, obj) with kind 'workflow'|'prompt', or raises
    HTTPException 422 with the honest reason. Never guesses."""
    try:
        with Image.open(path) as im:
            info = dict(im.info or {})
    except Exception:
        raise HTTPException(422, "image cannot be opened — no embedded "
                                 "workflow could be read")
    seen = []
    for kind, check in (("workflow", _valid_ui_workflow),
                        ("prompt", _valid_api_prompt)):
        raw = info.get(kind)
        if raw is None:
            continue
        seen.append(kind)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        if not isinstance(raw, str) or not raw.strip():
            continue
        if len(raw.encode("utf-8", "ignore")) > MAX_WORKFLOW_BYTES:
            raise HTTPException(422, f"embedded {kind} is too large to vault")
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if check(obj):
            return kind, obj
    if seen:
        raise HTTPException(
            422, "embedded Comfy data is present but does not parse as a "
                 "valid workflow — nothing saved")
    raise HTTPException(
        422, "this image carries no embedded Comfy workflow — nothing saved")


def workflow_hash(obj) -> str:
    canon = json.dumps(obj, sort_keys=True, ensure_ascii=False,
                       separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def node_count(kind: str, obj) -> int:
    return len(obj["nodes"]) if kind == "workflow" else len(obj)


# ------------------------------------------------------------ storage

def _entry_dir(entry_id: str) -> Path:
    if not _ID_RE.match(entry_id or ""):
        raise HTTPException(404, "no such vault entry")
    return vault_dir() / entry_id


def _read_meta(d: Path):
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) and meta.get("id") == d.name else None


def _entries() -> list[dict]:
    root = vault_dir()
    out = []
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir():
                meta = _read_meta(d)
                if meta:
                    out.append(meta)
    out.sort(key=lambda m: m.get("created_ts", 0), reverse=True)
    return out


def _public(meta: dict) -> dict:
    eid = meta["id"]
    return {**meta,
            "image_url": f"/api/workflow-vault/{eid}/image",
            "thumb_url": f"/api/workflow-vault/{eid}/thumb",
            "export_url": f"/api/workflow-vault/{eid}/export"}


def _resolve_source(root: str, path: str, bank: str) -> Path:
    if root == "gallery":
        src = (_gallery_mod.bank_jailed(bank, path) if bank != "primary"
               else _gallery_mod.resolve_flex(path))
    elif root == "library":
        src = _library_mod.library_jailed(path)
    elif root == "studio":
        from .update import resolve_source
        src = resolve_source(path)
    else:
        raise HTTPException(400, f"unknown source root: {root}")
    if not src.is_file():
        raise HTTPException(404, "source image not found")
    return src


class SaveBody(BaseModel):
    root: str
    path: str
    bank: str = "primary"
    name: str | None = None


@router.post("/save")
def save(body: SaveBody):
    src = _resolve_source(body.root, body.path, body.bank)
    kind, obj = extract_embedded_workflow(src)
    digest = workflow_hash(obj)
    with _lock:
        for meta in _entries():
            if meta.get("workflow_hash") == digest:
                return {"saved": False, "deduped": True,
                        "entry": _public(meta)}
        entry_id = uuid.uuid4().hex[:16]
        root = vault_dir()
        root.mkdir(parents=True, exist_ok=True)
        tmp = root / f".tmp-{entry_id}"
        final = root / entry_id
        ext = src.suffix.lower() if src.suffix.lower() in _gallery_mod.EXTS else ".png"
        name = " ".join((body.name or "").split())[:80] or src.stem
        meta = {
            "id": entry_id, "name": name,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "created_ts": time.time(),
            "source_root": body.root, "source_path": body.path,
            "source_name": src.name, "bank": body.bank,
            "workflow_kind": kind, "workflow_hash": digest,
            "node_count": node_count(kind, obj),
            "image_ext": ext, "bytes": src.stat().st_size,
        }
        try:
            tmp.mkdir(parents=True)
            shutil.copyfile(src, tmp / f"image{ext}")
            (tmp / "workflow.json").write_text(
                json.dumps(obj, ensure_ascii=False, indent=2),
                encoding="utf-8")
            (tmp / "meta.json").write_text(
                json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, final)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    return {"saved": True, "deduped": False, "entry": _public(meta)}


@router.get("/list")
def list_entries():
    return {"entries": [_public(m) for m in _entries()]}


def _image_path(entry_id: str) -> Path:
    d = _entry_dir(entry_id)
    meta = _read_meta(d)
    if not meta:
        raise HTTPException(404, "no such vault entry")
    p = d / f"image{meta.get('image_ext', '.png')}"
    if not p.is_file():
        raise HTTPException(404, "vault image missing")
    return p


@router.get("/{entry_id}/image")
def image(entry_id: str):
    return FileResponse(_image_path(entry_id))


@router.get("/{entry_id}/thumb")
def thumb(entry_id: str):
    tp = _gallery_mod.get_thumbnail(_image_path(entry_id))
    return FileResponse(tp, media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=86400"})


@router.get("/{entry_id}/export")
def export(entry_id: str):
    d = _entry_dir(entry_id)
    meta = _read_meta(d)
    wf = d / "workflow.json"
    if not meta or not wf.is_file():
        raise HTTPException(404, "no such vault entry")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", meta.get("name") or entry_id)
    return FileResponse(
        wf, media_type="application/json",
        filename=f"{safe or entry_id}.workflow.json")


@router.delete("/{entry_id}")
def delete(entry_id: str):
    with _lock:
        d = _entry_dir(entry_id)
        if not _read_meta(d):
            raise HTTPException(404, "no such vault entry")
        shutil.rmtree(d)
    return {"deleted": entry_id}
