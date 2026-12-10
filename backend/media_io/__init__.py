"""media_io — unified Media I/O module (backend skeleton, 2026-12-09).

Every tab hands off; one module resolves: destination + collision policy,
sidecar/ledger side-effects, and one consistent "what happened" report.
Design note: clawd/04_project_notes/work-tags-and-media-io-design.md.

Public API:
    media_io.save(img, dest, policy="save_as", lineage=None)
    media_io.move(paths, dest, jail=None, context=None)
    media_io.copy(paths, dest, jail=None, context=None)
    media_io.delete(paths, policy="trash")
    media_io.tags.get/set/remove(path)
    media_io.lineage.of(path)
"""

from .save import save
from .transfer import move, copy, delete
from . import tags, lineage

__all__ = ["save", "move", "copy", "delete", "tags", "lineage"]
