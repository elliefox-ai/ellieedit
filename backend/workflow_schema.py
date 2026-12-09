"""Machine-readable workflow schema — the editor-facing manifest.

Derived from the backend's own registry maps so it cannot drift from
reality. Deliberately contains NO graph internals: no node ids, no
class_types, no filenames beyond the file-existence flag. An editor
(echo, a collaborator, a client UI) may know everything it needs to
DRIVE the workflows and nothing about what is inside them.

Human-readable companion: docs/workflow-contract.md.
Regenerate the committed manifest: python scripts/gen_workflow_manifest.py
"""
from __future__ import annotations

from .routers.foxden import (WORKFLOW_FILES, WORKFLOW_FAMILIES,
                             WORKFLOW_FAMILY_ALIASES, EDIT_WORKFLOWS,
                             workflows_dir)

GENERATE_ENDPOINT = "/api/foxden/generate"
STATUS_ENDPOINT = "/api/foxden/status/{prompt_id}"
UPLOAD_ENDPOINT = "/api/foxden/upload"

# The input contract of POST /api/foxden/generate, mirroring GenerateBody
# and the generate() validator. Every workflow accepts these; per-workflow
# entries only add the edit/graph-driven caveats.
COMMON_INPUTS = [
    {"name": "prompt", "type": "string", "required": True,
     "note": "non-empty; injected into the positive conditioning literal"},
    {"name": "seed", "type": "int", "required": False,
     "range": [0, 2**31 - 1],
     "note": "omit for a random seed; response carries the seed used"},
    {"name": "width", "type": "int", "required": False,
     "note": "graph may be size-link-driven and ignore it; snapped to /16"},
    {"name": "height", "type": "int", "required": False,
     "note": "graph may be size-link-driven and ignore it; snapped to /16"},
    {"name": "steps", "type": "int", "required": False, "range": [1, 150]},
    {"name": "denoise", "type": "float", "required": True, "range": [0.0, 1.0],
     "default": 1.0,
     "note": "always sent; whether the graph consumes it is wire_denoise's business"},
    {"name": "input_image", "type": "string", "required": False,
     "note": "name from /api/foxden/inputs or /upload; "
             "REQUIRED for edit workflows (see per-workflow edit flag)"},
    {"name": "input_image2", "type": "string", "required": False,
     "note": "reference 2, name from /api/foxden/inputs or /upload; "
             "REQUIRED for workflows whose /api/foxden/config caps say "
             "refs >= 2 (a missing one is a 400), unread by every other "
             "workflow; needs input_image — the order is fixed"},
    {"name": "scale_mode", "type": "string", "required": False,
     "choices": ["rescale", "resize"], "default": "rescale",
     "note": "latent sizing, consumed only by workflows whose "
             "/api/foxden/config caps say scale_mode: rescale = reference "
             "1's fitted dims, resize = width/height; resize applies at "
             "denoise 1.0 only (img2img always rescales)"},
    {"name": "parent_image", "type": "string", "required": False,
     "note": "optional provenance link (gallery/library path)"},
    {"name": "loras", "type": "array[{name,strength_model}]", "required": False,
     "note": "max 8; strength_model -5.0..5.0"},
    {"name": "suspended_loras", "type": "array[{name,strength_model}]",
     "required": False,
     "note": "never reach the graph; recorded for ReUse only"},
]


def _family_of(wid: str) -> str:
    plain = WORKFLOW_FAMILY_ALIASES.get(wid, wid)
    for fam, fd in WORKFLOW_FAMILIES.items():
        for model, variants in fd["models"].items():
            for role, cid in variants.items():
                if cid == plain:
                    return fam
    return wid


def workflow_is_edit(wid: str) -> bool:
    """Legacy EDIT_WORKFLOWS membership OR any family role maps to wid as
    "edit" (denoise-gated klein: gen and edit share one workflow id, and
    _model_and_role only reports the FIRST role)."""
    return wid in EDIT_WORKFLOWS or any(
        r == "edit"
        for fd in WORKFLOW_FAMILIES.values()
        for variants in fd["models"].values()
        for r, cid in variants.items() if cid == wid)


def _model_and_role(wid: str) -> tuple[str | None, str]:
    plain = WORKFLOW_FAMILY_ALIASES.get(wid, wid)
    for fam, fd in WORKFLOW_FAMILIES.items():
        for model, variants in fd["models"].items():
            for role, cid in variants.items():
                if cid == plain:
                    return model, role
    return None, ("edit" if wid in EDIT_WORKFLOWS else "gen")


def build_manifest() -> dict:
    workflows = {}
    for wid, fname in WORKFLOW_FILES.items():
        model, role = _model_and_role(wid)
        workflows[wid] = {
            "family": _family_of(wid),
            "model": model,
            "role": role,                       # "gen" | "edit" | legacy roles
            "edit": workflow_is_edit(wid),   # requires input_image
            "available": (workflows_dir() / fname).is_file(),
            "inputs": COMMON_INPUTS,
            "aliases": [k for k, v in WORKFLOW_FAMILY_ALIASES.items() if v == wid],
        }
    return {
        "schema_version": 1,
        "generated_by": "backend/workflow_schema.py (regenerate: scripts/gen_workflow_manifest.py)",
        "endpoints": {
            "generate": GENERATE_ENDPOINT,
            "status": STATUS_ENDPOINT,
            "upload": UPLOAD_ENDPOINT,
            "inputs": "/api/foxden/inputs",
            "view": "/api/foxden/view",
        },
        "families": WORKFLOW_FAMILIES,
        "workflows": workflows,
    }
