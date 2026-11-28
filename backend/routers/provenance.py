"""Provenance search (issue #14, A2): one global search over the
sha256-keyed index (backend/provenance_index.py).

GET /api/provenance/search?q=&seed=&lora=&workflow=&limit=
  - q: substring over prompt text, workflow/model, LoRA names,
    source module, and seed (case-insensitive).
  - seed: exact seed match. lora / workflow: substring matches.
  - Empty query + no filters browses the most recent records.
  - Results carry bank + path so the viewer that owns the file can
    open it; locations lists every current home of the same bytes.

Read-only. The index is in-memory and rebuilds when its fingerprint
changes (see provenance_index); a search never writes anything."""

from fastapi import APIRouter, Query

from .. import provenance_index as _index
from . import gallery as _gallery_mod
from . import library as _library_mod

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


def _roots():
    """(bank id, root) for every searchable tree: gallery banks +
    the library root. Scratch (ellieedit_tmp) is skipped by the
    index itself."""
    roots = [(b["id"], b["root"]) for b in _gallery_mod.get_banks()]
    roots.append(("library", _library_mod.LIBRARY_ROOT))
    return roots


@router.get("/search")
def search_provenance(q: str | None = Query(None),
                      seed: int | None = Query(None),
                      lora: str | None = Query(None),
                      workflow: str | None = Query(None),
                      limit: int = Query(50)):
    return _index.search(_roots(), q=q, seed=seed, lora=lora,
                         workflow=workflow, limit=limit)
