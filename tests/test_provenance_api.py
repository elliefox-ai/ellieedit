"""Issue #14 A2 — provenance HTTP surface: the global search endpoint
plus the per-file record endpoints in both viewers. All fixtures are
synthetic images in temp roots; no real gallery/library tree is ever
touched.
"""

import io
import json
import os
import sys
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


def _png_bytes(color=(10, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _fresh_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_INDEX_PATH",
                       str(tmp_path / "index.db"))
    pidx.clear_caches()
    yield
    pidx.clear_caches()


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

def test_refresh_rebuilds_and_search_stays_stale_until_then(env):
    """Search serves the persisted sidecar and never walks: a file
    added after the first search stays invisible until an explicit
    POST /api/provenance/refresh rebuilds."""
    gallery, _library = _seed(env)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2
    _embed(gallery, "wisp3.png", "a third wisp at the market", 44,
           workflow="krea-base")
    assert c.get("/api/provenance/search",
                 params={"q": "wisp"}).json()["count"] == 2
    r = c.post("/api/provenance/refresh")
    assert r.status_code == 200, r.text
    assert r.json()["indexed"] == 4 and r.json()["files"] == 5
    out = c.get("/api/provenance/search",
                params={"q": "wisp"}).json()
    assert out["count"] == 3
    assert {row["path"] for row in out["results"]} == {
        "wisp.png", "wisp2.png", "wisp3.png"}
