"""Env-gated heap diagnostics for the live service.

Enable with ELLIEEDIT_TRACEMALLOC=1 (systemd drop-in). While disabled the
debug endpoints return 404 and tracemalloc is never started, so the cost on
the normal serving path is zero. While enabled, /api/debug/heap returns the
top allocation sites grouped by source line plus current RSS — one
tracemalloc.take_snapshot() per request, nothing continuous.
"""

import os
import tracemalloc

from fastapi import APIRouter, HTTPException

router = APIRouter()

_TRACE_DEPTH = 25
_TOP_N = 30

_enabled = False


def maybe_start() -> None:
    """Start tracemalloc at startup if the env flag is set."""
    global _enabled
    if os.environ.get("ELLIEEDIT_TRACEMALLOC") == "1":
        tracemalloc.start(_TRACE_DEPTH)
        _enabled = True


def _require_enabled() -> None:
    if not _enabled:
        raise HTTPException(status_code=404, detail="heap profiling not enabled")


def _rss_mb() -> float:
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    return 0.0


@router.get("/api/debug/heap")
def heap_stats():
    _require_enabled()
    snap = tracemalloc.take_snapshot()
    stats = snap.statistics("lineno")
    total_traced = sum(s.size for s in stats)
    top = [
        {
            "site": f"{s.traceback[0].filename}:{s.traceback[0].lineno}",
            "count": s.count,
            "size_mb": round(s.size / (1024.0 * 1024.0), 2),
        }
        for s in stats[:_TOP_N]
    ]
    return {
        "enabled": True,
        "rss_mb": _rss_mb(),
        "traced_total_mb": round(total_traced / (1024.0 * 1024.0), 2),
        "top": top,
    }


@router.post("/api/debug/heap/reset")
def heap_reset():
    """Reset the tracemalloc baseline so growth between two dumps can be
    measured: stop() clears all traced history, start() re-begins tracking."""
    _require_enabled()
    tracemalloc.stop()
    tracemalloc.start(_TRACE_DEPTH)
    return {"ok": True, "baseline_reset": True}


@router.post("/api/debug/malloc_trim")
def malloc_trim_endpoint():
    """Return freed allocator arenas to the OS (glibc malloc_trim(0)).

    Experiment/cure for allocator churn: if RSS drops meaningfully here
    with no behavior change, transient buffers were the growth driver.
    Safe: malloc_trim only releases memory glibc has already freed."""
    _require_enabled()
    before = _rss_mb()
    released = 0
    try:
        import ctypes
        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim(0)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"malloc_trim unavailable: {exc}")
    after = _rss_mb()
    released = round(max(0.0, before - after), 1)
    return {
        "ok": True,
        "rss_before_mb": before,
        "rss_after_mb": after,
        "released_mb": released,
    }
