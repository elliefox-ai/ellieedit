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
    """Append-only JSONL ledger backing media_io.tags (stub seam)."""
    return Path(os.environ.get(
        "ELLIEEDIT_WORK_TAGS", str(_REPO / "data" / "work-tags.jsonl")))
