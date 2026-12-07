"""Env-gated heap-profiling debug endpoints (backend/heapdebug.py).

ELLIEEDIT_TRACEMALLOC=1 enables GET /api/debug/heap and
POST /api/debug/heap/reset; without the flag both return 404 and
tracemalloc is never started.
"""

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))


@pytest.fixture()
def client(monkeypatch):
    # Import (and app construction) per-test so the startup hook sees the
    # env var each time; reload main to re-run startup handlers.
    monkeypatch.delenv("ELLIEEDIT_TRACEMALLOC", raising=False)
    import importlib
    from backend import heapdebug, main
    importlib.reload(heapdebug)
    importlib.reload(main)
    with TestClient(main.app) as c:
        yield c
    import tracemalloc
    if tracemalloc.is_tracing():
        tracemalloc.stop()


def test_disabled_returns_404(client):
    assert client.get("/api/debug/heap").status_code == 404
    assert client.post("/api/debug/heap/reset").status_code == 404


def test_enabled_returns_valid_json(client, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_TRACEMALLOC", "1")
    # Re-run startup hook with the flag set (TestClient triggers startup
    # handlers; fixture already entered context, so call maybe_start direct).
    from backend.heapdebug import maybe_start
    maybe_start()
    r = client.get("/api/debug/heap")
    assert r.status_code == 200
    data = r.json()
    assert data["enabled"] is True
    for key in ("rss_mb", "traced_total_mb", "top"):
        assert key in data
    assert isinstance(data["top"], list) and len(data["top"]) <= 30
    for site in data["top"]:
        assert set(site) == {"site", "count", "size_mb"}
        assert site["size_mb"] >= 0 and site["count"] >= 1
    assert data["rss_mb"] > 0

    r2 = client.post("/api/debug/heap/reset")
    assert r2.status_code == 200
    assert r2.json()["baseline_reset"] is True
    # After reset the endpoint still works.
    assert client.get("/api/debug/heap").status_code == 200


def test_malloc_trim_endpoint(monkeypatch):
    """With tracing enabled, the trim endpoint returns before/after RSS."""
    monkeypatch.setenv("ELLIEEDIT_TRACEMALLOC", "1")
    from backend import heapdebug
    heapdebug._enabled = False
    heapdebug.maybe_start()
    from fastapi.testclient import TestClient
    client = TestClient(heapdebug.router)
    r = client.post("/api/debug/malloc_trim")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert d["rss_before_mb"] >= 0 and d["rss_after_mb"] >= 0
    assert d["released_mb"] >= 0
    heapdebug.tracemalloc.stop()
    heapdebug._enabled = False
