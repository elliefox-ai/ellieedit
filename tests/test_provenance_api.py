"""Issue #14 A2 — provenance HTTP surface: the global search endpoint
plus the per-file record endpoints in both viewers. All fixtures are
synthetic images in temp roots; no real gallery/library tree is ever
touched.
"""

import io
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend import provenance as prov
from backend import provenance_index as pidx
from backend.main import app
from backend.provenance_embed import record_embedded
from backend.routers import gallery as gallery_mod
from backend.routers import library as library_mod
from backend.routers import provenance as prov_router


def _png_bytes(color=(10, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _fresh_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_INDEX_PATH",
                       str(tmp_path / "index.db"))
    pidx.clear_caches()
    prov_router._refresh_jobs.clear()
    yield
    pidx.clear_caches()
    prov_router._refresh_jobs.clear()


def _poll_refresh_job(client, job_id, timeout=30):
    """Poll GET /api/provenance/refresh/{job_id} until done/error."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        job = client.get(f"/api/provenance/refresh/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError(
        f"refresh job {job_id} did not finish in {timeout}s")


@pytest.fixture
def env(tmp_path, monkeypatch):
    gallery = tmp_path / "gallery"
    library = tmp_path / "library"
    gallery.mkdir()
    library.mkdir()
    log = tmp_path / "data" / "provenance.jsonl"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(log))
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_INDEX_PATH",
                       str(tmp_path / "index.db"))
    monkeypatch.setattr(prov, "_records_cache", None)
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", gallery)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", library)
    return gallery, library, log


def _embed(root, name, prompt, seed, loras=None, workflow="base"):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(_png_bytes())
    record_embedded(p, name, "foxden", prompt=prompt, seed=seed,
                    workflow=workflow, loras=loras)
    return p


def _seed(env):
    gallery, library, _log = env
    _embed(gallery, "wisp.png", "a wisp in a night market", 42,
           loras=[{"name": "wisp-lora", "strength": 0.8}],
           workflow="krea-base")
    _embed(gallery, "fox.png", "a fox den at dusk", 7,
           workflow="foxden-repaint")
    _embed(library, "wisp2.png", "another wisp, same market", 43,
           workflow="krea-base")
    (gallery / "plain.png").write_bytes(_png_bytes())
    # Warm the snapshot: a cold search answers "warming" instead of
    # blocking (2026-12-11), so tests that assert results build first.
    from backend.routers.provenance import _roots
    pidx.refresh(_roots())
    return gallery, library


# ------------------------------------------------------- global search

def test_search_prompt_seed_lora_workflow(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/provenance/search", params={"q": "wisp"}).json()
    assert out["count"] == 2 and out["indexed"] == 3
    assert {r["path"] for r in out["results"]} == {"wisp.png", "wisp2.png"}
    assert c.get("/api/provenance/search",
                 params={"seed": 7}).json()["results"][0]["path"] == "fox.png"
    assert c.get("/api/provenance/search",
                 params={"lora": "wisp-lora"}).json()["count"] == 1
    assert {r["path"] for r in c.get(
        "/api/provenance/search",
        params={"workflow": "krea"}).json()["results"]} == {
        "wisp.png", "wisp2.png"}


def test_search_empty_query_browses_and_no_match(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/provenance/search").json()
    assert out["count"] == 3 and len(out["results"]) == 3
    assert out["results"][0]["bank"] in ("primary", "library")
    out = c.get("/api/provenance/search",
                params={"q": "nothing matches this"}).json()
    assert out["count"] == 0 and out["results"] == []


def test_search_limit_is_respected(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/provenance/search", params={"limit": 1}).json()
    assert out["count"] == 3 and len(out["results"]) == 1


def test_search_result_carries_bank_and_record_fields(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    row = c.get("/api/provenance/search",
                params={"q": "another wisp"}).json()["results"][0]
    assert row["bank"] == "library" and row["path"] == "wisp2.png"
    assert row["seed"] == 43 and row["source"] == "embedded"
    assert row["workflow"] == "krea-base"
    assert row["sha256"]


# ------------------------------------------------------- per-file record

def test_gallery_provenance_embedded(env):
    gallery, _library = _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/gallery/provenance",
                params={"path": "wisp.png"}).json()
    assert out["has_record"] is True and out["source"] == "embedded"
    assert out["record"]["prompt"] == "a wisp in a night market"
    assert out["record"]["seed"] == 42
    assert out["sha256"]


def test_gallery_provenance_honest_no_record(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/gallery/provenance",
                params={"path": "plain.png"}).json()
    assert out["has_record"] is False and out["source"] == "none"
    assert out["record"] is None


def test_gallery_provenance_missing_file_404s(env):
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/gallery/provenance",
                 params={"path": "ghost.png"}).status_code == 404


def test_library_provenance_embedded_and_no_record(env):
    gallery, library = _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/library/provenance",
                params={"path": "wisp2.png"}).json()
    assert out["has_record"] is True and out["source"] == "embedded"
    assert out["record"]["prompt"] == "another wisp, same market"
    (library / "plain.png").write_bytes(_png_bytes())
    out = c.get("/api/library/provenance",
                params={"path": "plain.png"}).json()
    assert out["has_record"] is False
    assert c.get("/api/library/provenance",
                 params={"path": "ghost.png"}).status_code == 404


def test_gallery_provenance_log_fallback_after_move(env):
    """A file whose record lives only in the jsonl (by sha256) still
    reports it after a rename — the viewer surface is keyed by bytes,
    not by the old path."""
    gallery, _library = _seed(env)
    import hashlib
    p = gallery / "plain.png"
    prov.append_record(prov.build_record(
        "plain.png", "foxden", prompt="jsonl only", seed=5,
        sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
    prov._records_cache = None
    p.rename(gallery / "renamed.png")
    c = TestClient(app, raise_server_exceptions=False)
    out = c.get("/api/gallery/provenance",
                params={"path": "renamed.png"}).json()
    assert out["has_record"] is True and out["source"] == "log"
    assert out["record"]["prompt"] == "jsonl only"

# ------------------------------------------------------- refresh endpoint

def test_search_is_stale_until_refresh(env):
    """Search serves the last snapshot: a new file is invisible
    until a refresh (or the TTL) rebuilds. POST /refresh still
    works, now async: it returns 202 + a job id, and polling
    reaches done with the summary."""
    gallery, _library = _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2
    _embed(gallery, "wisp3.png", "a third wisp at the market", 44,
           workflow="krea-base")
    out = c.get("/api/provenance/search",
                params={"q": "wisp"}).json()
    assert out["count"] == 2  # stale: wisp3.png not visible yet
    r = c.post("/api/provenance/refresh")
    assert r.status_code == 202, r.text
    job = _poll_refresh_job(c, r.json()["job_id"])
    assert job["status"] == "done"
    assert job["result"]["indexed"] == 4 and job["result"]["files"] == 5
    out = c.get("/api/provenance/search",
                params={"q": "wisp"}).json()
    assert out["count"] == 3
    assert {row["path"] for row in out["results"]} == {
        "wisp.png", "wisp2.png", "wisp3.png"}


# ------------------------------------------- async refresh (2026-12-05)
# POST /refresh returns 202 + a job id at once; the rescan runs in a
# background thread. Poll GET /refresh/{job_id} for the outcome.

def test_refresh_post_returns_immediately_and_polls_to_done(env):
    """The old synchronous contract (200 + the summary) is gone: a
    cold build over ~99k files took 60s+ with the caller blocked.
    POST now returns 202 + a job id at once, and polling reaches
    done with the summary — which a later poll still sees (a tiny
    payload: kept after delivery, not dropped)."""
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    r = c.post("/api/provenance/refresh")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["job_id"] and body["status"] in ("queued", "running")
    job = _poll_refresh_job(c, body["job_id"])
    assert job["status"] == "done"
    assert job["result"]["indexed"] == 3 and job["result"]["files"] == 4
    assert job["result"]["seconds"] >= 0
    again = c.get(f"/api/provenance/refresh/{body['job_id']}").json()
    assert again["status"] == "done" and again["result"]["indexed"] == 3


def test_refresh_second_post_returns_running_job(env, monkeypatch):
    """A second POST while a refresh runs returns the running job's
    id instead of starting a second rebuild."""
    started = threading.Event()
    release = threading.Event()
    orig_refresh = pidx.refresh

    def _blocked_refresh(roots):
        started.set()
        assert release.wait(timeout=10)
        return orig_refresh(roots)

    _seed(env)  # warm before the stub: the seed's snapshot build must use the real refresh
    monkeypatch.setattr(pidx, "refresh", _blocked_refresh)
    c = TestClient(app, raise_server_exceptions=False)
    try:
        r1 = c.post("/api/provenance/refresh")
        assert r1.status_code == 202
        job_id = r1.json()["job_id"]
        assert started.wait(timeout=10)
        r2 = c.post("/api/provenance/refresh")
        assert r2.status_code == 202
        assert r2.json()["job_id"] == job_id
        assert r2.json()["status"] in ("queued", "running")
    finally:
        release.set()
    assert _poll_refresh_job(c, job_id)["status"] == "done"


def test_refresh_search_during_rebuild_serves_stale_snapshot(env, monkeypatch):
    """A search issued while a background refresh runs returns at
    once from the last published snapshot — it never blocks behind
    the walk and never starts a second walk of its own. Only after
    the job finishes does the new file become visible."""
    gallery, _library = _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2
    _embed(gallery, "wisp3.png", "a third wisp at the market", 44,
           workflow="krea-base")
    started = threading.Event()
    release = threading.Event()
    orig_hash = pidx._sha256_file

    def _slow_hash(path):
        # Only the new file needs hashing (the seeded files are
        # cached), so the rebuild blocks on its first hash call.
        started.set()
        assert release.wait(timeout=10)
        return orig_hash(path)

    monkeypatch.setattr(pidx, "_sha256_file", _slow_hash)
    try:
        r = c.post("/api/provenance/refresh")
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        assert started.wait(timeout=10)
        # The rebuild is blocked inside its first hash: if the search
        # walked or waited, it would hang on the same event.
        out = c.get("/api/provenance/search",
                    params={"q": "wisp"}).json()
        assert out["count"] == 2  # wisp3 not visible yet
        assert c.get(f"/api/provenance/refresh/{job_id}").json()["status"] in (
            "queued", "running")
    finally:
        release.set()
    assert _poll_refresh_job(c, job_id)["status"] == "done"
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 3


def test_refresh_failure_surfaces_on_poll(env, monkeypatch):
    """A failing rebuild surfaces as error on poll, with the message
    — and the old index keeps serving afterwards."""
    _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2

    def _boom(roots):
        raise RuntimeError("boom")

    monkeypatch.setattr(pidx, "refresh", _boom)
    r = c.post("/api/provenance/refresh")
    assert r.status_code == 202
    job = _poll_refresh_job(c, r.json()["job_id"])
    assert job["status"] == "error"
    assert "boom" in job["error"]
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2


def test_refresh_job_unknown_and_bad_id(env):
    """Unknown refresh job: 404; malformed id: 400."""
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/provenance/refresh/deadbeefdeadbeef").status_code == 404
    assert c.get("/api/provenance/refresh/bad!id").status_code == 400
