"""Path configuration for media_io. All locations are env-overridable so
tests can point the module at a sandbox tree (same convention as the
existing routers and dupe_cleanup.py).
"""

import os
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def trash_root() -> Path:
    """Staging area for media_io.delete — nothing is ever hard-deleted;
    files are moved here and can be restored by moving them back."""
    return Path(os.environ.get(
        "ELLIEEDIT_MEDIA_TRASH", str(_REPO / "data" / "trash")))


def work_tags_ledger() -> Path:
    """Append-only JSONL ledger backing media_io.tags."""
    return Path(os.environ.get(
        "ELLIEEDIT_WORK_TAGS", str(_REPO / "data" / "work-tags.jsonl")))


def work_tag_registry() -> Path:
    """Append-only JSONL registry of operator-created work-tag names
    (2026-12-16 work queues). Defaults beside the assignments ledger so
    a sandboxed ledger (tests) sandboxes the registry with it."""
    raw = (os.environ.get("ELLIEEDIT_WORK_TAG_REGISTRY") or "").strip()
    if raw:
        return Path(raw)
    return work_tags_ledger().parent / "work-tag-names.jsonl"


DEFAULT_WORK_TAG_NAMES = ["FaceCycle", "Needs Cleanup", "Needs Regen", "Fix Hands"]


def work_tag_names() -> list[str]:
    """Seed workflow tags. Since the 2026-12-16 work queues these are
    only the SEEDS: the operator adds names on the fly into the writable
    registry (media_io.registry), and the effective named set is
    seeds + registry + names already in use in the ledger. Override the
    seeds with ELLIEEDIT_WORK_TAG_NAMES as a JSON list."""
    raw = (os.environ.get("ELLIEEDIT_WORK_TAG_NAMES") or "").strip()
    if not raw:
        return list(DEFAULT_WORK_TAG_NAMES)
    try:
        import json
        names = json.loads(raw)
        if isinstance(names, list) and names and all(
                isinstance(n, str) and n.strip() for n in names):
            return sorted({n.strip() for n in names})
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    return list(DEFAULT_WORK_TAG_NAMES)
