"""Provenance search (issue #14, A2): one global search over the
sha256-keyed index (backend/provenance_index.py).

GET /api/provenance/search?q=&seed=&lora=&workflow=&limit=
  - q: substring over prompt text, workflow/model, LoRA names,
    source module, and seed (case-insensitive).
  - seed: exact seed match. lora / workflow: substring matches.
  - Empty query + no filters browses the most recent records.
  - Results carry bank + path so the viewer that owns the file can
    open it; locations lists every current home of the same bytes.

POST /api/provenance/refresh
  - Starts an async rescan in a background thread and returns at
    once: 202 {"job_id", "status": "queued"}. Poll
    GET /api/provenance/refresh/{job_id} for running | done
    ({"result": {indexed, files, seconds}}) | error ({"error"}).
  - A second POST while a refresh runs returns the running job's
    id instead of starting a second rebuild.
  - Searches keep answering from the last published index while a
    refresh runs (stale-but-consistent); the fresh index swaps in
    atomically when the rebuild finishes.

Staleness (2026-12-07): a search never walks. It serves the last
published snapshot until it is older than INDEX_TTL_S (5 minutes),
then a background rebuild is kicked off and the stale snapshot
keeps answering meanwhile — so search results may be up to 5
minutes old. The "Refresh index" button (POST /refresh) forces a
rebuild on demand; a TTL-triggered rebuild already running is
waited on, never duplicated.

The index is in-memory (see provenance_index); a refresh is a full
walk + re-hash of changed files, so a cold build over ~99k files
takes 60s+ — that is why the endpoint is async. The old
synchronous contract (200 + the summary) blocked the caller for
the whole walk.
"""

import threading
import time
import uuid

from fastapi import APIRouter, HTTPException, Query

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


# Refresh jobs (2026-12-05): the update.py / puppet.py _jobs
# discipline, applied to the index rescan — an in-memory dict under
# its own lock, finished jobs pruned on activity (cap 50, TTL
# 30 minutes). The result is a tiny summary ({indexed, files,
# seconds}), not a payload, so unlike update.py's jobs it is kept
# after delivery: a later poll still sees it.
_refresh_jobs: dict[str, dict] = {}
_refresh_jobs_lock = threading.Lock()
_REFRESH_JOBS_MAX_FINISHED = 50
_REFRESH_JOBS_FINISHED_TTL_S = 30 * 60


def _refresh_job_finished_at(job: dict) -> float:
    """When a job finished (done/error); 0.0 when it never did, so an
    unfinished job sorts first and is never TTL-pruned."""
    try:
        return float(job.get("finished_at") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _prune_refresh_jobs_locked(now: float | None = None) -> None:
    """Drop finished jobs past the TTL, then oldest-first down to the
    count cap. Caller must hold _refresh_jobs_lock."""
    now = time.time() if now is None else now
    finished = [jid for jid, job in _refresh_jobs.items()
                if job.get("status") in ("done", "error")]
    for jid in finished:
        if now - _refresh_job_finished_at(_refresh_jobs[jid]) > _REFRESH_JOBS_FINISHED_TTL_S:
            _refresh_jobs.pop(jid, None)
    finished = [jid for jid, job in _refresh_jobs.items()
                if job.get("status") in ("done", "error")]
    if len(finished) > _REFRESH_JOBS_MAX_FINISHED:
        finished.sort(key=lambda jid: _refresh_job_finished_at(_refresh_jobs[jid]))
        for jid in finished[:len(finished) - _REFRESH_JOBS_MAX_FINISHED]:
            _refresh_jobs.pop(jid, None)


def _run_refresh_job(job_id: str, roots) -> None:
    """Background worker: run the rescan and record done/error.
    If a refresh is already running (a TTL-triggered rebuild, or
    another job), wait for it and report its summary instead of
    starting a second walk; _index.refresh() itself guards the same
    way, so the check here is the fast path, not the only one."""
    with _refresh_jobs_lock:
        _refresh_jobs[job_id]["status"] = "running"
    try:
        if _index.is_refreshing():
            _index.wait_refresh_finished()
            summary = _index.current_summary()
            if summary is None:
                # The running refresh failed before publishing and
                # there is still no snapshot: build inline.
                summary = _index.refresh(roots)
        else:
            summary = _index.refresh(roots)
    except HTTPException as e:
        with _refresh_jobs_lock:
            _refresh_jobs[job_id] = {"status": "error",
                                     "error": str(e.detail)[:2000],
                                     "finished_at": time.time()}
    except Exception as e:
        with _refresh_jobs_lock:
            _refresh_jobs[job_id] = {"status": "error",
                                     "error": str(e)[:2000],
                                     "finished_at": time.time()}
    else:
        with _refresh_jobs_lock:
            _refresh_jobs[job_id] = {"status": "done",
                                     "result": summary,
                                     "finished_at": time.time()}
    finally:
        with _refresh_jobs_lock:
            _prune_refresh_jobs_locked()


@router.post("/refresh", status_code=202)
def refresh_provenance():
    """Start an async index refresh and return at once with the job
    id — the rescan runs in a background thread. A second POST
    while a refresh is running returns the running job's id
    instead of starting a second rebuild."""
    with _refresh_jobs_lock:
        _prune_refresh_jobs_locked()
        for jid, job in _refresh_jobs.items():
            if job.get("status") in ("queued", "running"):
                return {"job_id": jid, "status": job["status"]}
        job_id = uuid.uuid4().hex[:16]
        _refresh_jobs[job_id] = {"status": "queued"}
    roots = _roots()
    threading.Thread(target=_run_refresh_job, args=(job_id, roots),
                     daemon=True).start()
    return {"job_id": job_id, "status": "queued"}


@router.get("/refresh/{job_id}")
def refresh_job_status(job_id: str):
    """Poll an async refresh job: {"job_id", "status", ...}. done
    carries "result": {indexed, files, seconds}; error carries
    "error". Unknown job: 404; malformed id: 400."""
    if not job_id.replace("-", "").isalnum():
        raise HTTPException(400, "bad job id")
    with _refresh_jobs_lock:
        job = _refresh_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, f"unknown refresh job: {job_id}")
        response = {"job_id": job_id, **job}
        _prune_refresh_jobs_locked()
    return response
