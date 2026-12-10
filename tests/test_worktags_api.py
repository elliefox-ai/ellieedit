"""Work tags API (step 2 MVP): /api/worktags over media_io.tags ledger.

Everything is sandboxed: ledger + all three roots live in tmp_path; no
real gallery/library/dupe tree is touched.
"""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app


def make_png_bytes():
    img = Image.new("RGB", (16, 16), (10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_WORK_TAGS", str(tmp_path / "work-tags.jsonl"))
    # All three jails under the sandbox.
    monkeypatch.setattr("backend.routers.gallery.GALLERY_ROOT", tmp_path / "gallery")
    monkeypatch.setattr("backend.routers.dupe.DUPE_ROOT", tmp_path / "dupe")
    monkeypatch.setattr("backend.routers.library.LIBRARY_ROOT", tmp_path / "library")
    for d in ("gallery", "dupe", "library"):
        (tmp_path / d).mkdir()
    (tmp_path / "gallery" / "a.png").write_bytes(make_png_bytes())
    (tmp_path / "library" / "b.png").write_bytes(make_png_bytes())
    return tmp_path


@pytest.fixture
def client(sandbox):
    return TestClient(app)


def test_names(client):
    r = client.get("/api/worktags/names")
    assert r.status_code == 200
    names = r.json()["names"]
    assert "FaceCycle" in names and "Fix Hands" in names
    assert len(names) == 4


def test_set_get_remove_roundtrip(client):
    r = client.post("/api/worktags", json={"path": "a.png",
                                           "tags": ["Needs Cleanup", "Fix Hands"]})
    assert r.status_code == 200
    assert sorted(r.json()["tags"]) == ["Fix Hands", "Needs Cleanup"]

    r = client.get("/api/worktags", params={"path": "a.png"})
    assert r.status_code == 200
    assert sorted(r.json()["tags"]) == ["Fix Hands", "Needs Cleanup"]

    r = client.request("DELETE", "/api/worktags",
                       json={"path": "a.png", "tag": "Fix Hands"})
    assert r.status_code == 200
    assert r.json()["tags"] == ["Needs Cleanup"]


def test_library_root_path(client):
    r = client.post("/api/worktags", json={"path": "b.png",
                                           "tags": ["FaceCycle"]})
    assert r.status_code == 200
    assert client.get("/api/worktags", params={"path": "b.png"}).json()["tags"] == ["FaceCycle"]


def test_rejects_freeform_tags(client):
    r = client.post("/api/worktags", json={"path": "a.png", "tags": ["my-cool-tag"]})
    assert r.status_code == 400


def test_rejects_remove_of_unknown_tag(client):
    r = client.request("DELETE", "/api/worktags",
                       json={"path": "a.png", "tag": "nope"})
    assert r.status_code == 400


def test_rejects_jail_escape(client):
    assert client.get("/api/worktags", params={"path": "../etc/passwd"}).status_code == 400
    assert client.post("/api/worktags",
                       json={"path": "/etc/passwd", "tags": ["FaceCycle"]}).status_code == 400


def test_batch_empty_tags_for_unresolvable(client):
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Needs Regen"]})
    r = client.post("/api/worktags/batch", json={"paths": ["a.png", "missing.png"]})
    assert r.status_code == 200
    res = {r_["path"]: r_["tags"] for r_ in r.json()["results"]}
    assert res["a.png"] == ["Needs Regen"]
    assert res["missing.png"] == []


def test_bank_qualified_path(client, sandbox, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS",
                       str(sandbox / "bankroot"))
    (sandbox / "bankroot").mkdir(exist_ok=True)
    (sandbox / "bankroot" / "c.png").write_bytes(make_png_bytes())
    r = client.post("/api/worktags",
                    json={"path": "c.png", "bank": "bankroot", "tags": ["FaceCycle"]})
    assert r.status_code == 200
    assert client.get("/api/worktags",
                      params={"path": "c.png", "bank": "bankroot"}).json()["tags"] == ["FaceCycle"]


def test_names_config_extensible(client, monkeypatch):
    import json
    monkeypatch.setenv("ELLIEEDIT_WORK_TAG_NAMES",
                       json.dumps(["FaceCycle", "Custom Ops"]))
    r = client.get("/api/worktags/names")
    assert r.json()["names"] == ["Custom Ops", "FaceCycle"]
    # The new named tag is accepted; old defaults now rejected.
    assert client.post("/api/worktags",
                       json={"path": "a.png", "tags": ["Custom Ops"]}).status_code == 200
    assert client.post("/api/worktags",
                       json={"path": "a.png", "tags": ["Fix Hands"]}).status_code == 400


# ── batch-tag (2026-12-09 dupe → FaceCycle send) ─────────────────────────

def test_batch_tag_add_preserves_existing(client):
    """batch-tag adds ONE tag per path without clobbering existing tags
    (media_io.tags.set replaces the whole set — batch-tag must merge)."""
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Needs Cleanup"]})
    r = client.post("/api/worktags/batch-tag",
                    json={"paths": ["a.png"], "tag": "FaceCycle", "on": True})
    assert r.status_code == 200
    assert r.json()["failed"] == []
    # Verified via the tags GET, not just the response body.
    assert client.get("/api/worktags", params={"path": "a.png"}).json()["tags"] == \
        ["FaceCycle", "Needs Cleanup"]


def test_batch_tag_many_paths_one_round_trip(client):
    r = client.post("/api/worktags/batch-tag",
                    json={"paths": ["a.png", "b.png"], "tag": "FaceCycle", "on": True})
    assert r.status_code == 200
    res = {r_["path"]: r_["tags"] for r_ in r.json()["results"]}
    assert res["a.png"] == ["FaceCycle"]
    assert res["b.png"] == ["FaceCycle"]
    assert client.get("/api/worktags", params={"path": "b.png"}).json()["tags"] == \
        ["FaceCycle"]


def test_batch_tag_toggle_removes(client):
    """on=false removes only the named tag, leaving the rest of the set."""
    client.post("/api/worktags/batch-tag",
                json={"paths": ["a.png"], "tag": "FaceCycle", "on": True})
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Fix Hands", "FaceCycle"]})
    r = client.post("/api/worktags/batch-tag",
                    json={"paths": ["a.png"], "tag": "FaceCycle", "on": False})
    assert r.status_code == 200
    assert client.get("/api/worktags", params={"path": "a.png"}).json()["tags"] == \
        ["Fix Hands"]


def test_batch_tag_idempotent_add(client):
    for _ in range(2):
        r = client.post("/api/worktags/batch-tag",
                        json={"paths": ["a.png"], "tag": "FaceCycle", "on": True})
        assert r.status_code == 200
    assert client.get("/api/worktags", params={"path": "a.png"}).json()["tags"] == \
        ["FaceCycle"]


def test_batch_tag_rejects_freeform_tag(client):
    assert client.post("/api/worktags/batch-tag",
                       json={"paths": ["a.png"], "tag": "nope", "on": True}).status_code == 400


def test_batch_tag_reports_unresolvable_not_fatal(client):
    # The jail does not require file existence (tags may pre-date the file);
    # only a jail escape is unresolvable. Strays are reported, not fatal.
    r = client.post("/api/worktags/batch-tag",
                    json={"paths": ["../escape.png"], "tag": "FaceCycle", "on": True})
    assert r.status_code == 200
    assert r.json()["results"] == []
    assert r.json()["failed"] == ["../escape.png"]
