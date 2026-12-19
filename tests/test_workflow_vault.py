"""Workflow vault tests (2026-12-19): embedded Comfy workflow rescue.

Fixtures are synthetic PNGs with PIL text chunks. Covers valid UI
workflow, prompt-only graph, invalid/absent rejection, dedupe by
hash, pair storage, export, delete, and jail honesty.
"""

import io
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from PIL.PngImagePlugin import PngInfo

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend.main import app
from backend.routers import gallery as gallery_mod
from backend.routers import library as library_mod
from backend.routers import workflow_vault as vault_mod

UI_WF = {"last_node_id": 2, "last_link_id": 1,
         "nodes": [{"id": 1, "type": "KSampler", "pos": [0, 0]},
                   {"id": 2, "type": "SaveImage", "pos": [200, 0]}],
         "links": [[1, 1, 0, 2, 0, "IMAGE"]], "version": 0.4}
API_WF = {"1": {"class_type": "KSampler", "inputs": {"seed": 7}},
          "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}}}


def _png(chunks=None):
    info = PngInfo()
    for k, v in (chunks or {}).items():
        info.add_text(k, v)
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (9, 9, 9)).save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    gal = tmp_path / "gallery"; gal.mkdir()
    lib = tmp_path / "library"; lib.mkdir()
    vault = tmp_path / "vault"
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", gal)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lib)
    monkeypatch.setenv("ELLIEEDIT_WORKFLOW_VAULT", str(vault))
    return {"gal": gal, "lib": lib, "vault": vault,
            "client": TestClient(app)}


def test_save_valid_ui_workflow_pair_and_export(env):
    (env["gal"] / "good.png").write_bytes(_png(
        {"workflow": json.dumps(UI_WF), "prompt": json.dumps(API_WF)}))
    r = env["client"].post("/api/workflow-vault/save",
                           json={"root": "gallery", "path": "good.png"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["saved"] is True and j["deduped"] is False
    e = j["entry"]
    assert e["workflow_kind"] == "workflow"  # UI chunk preferred
    assert e["node_count"] == 2
    assert e["source_root"] == "gallery" and e["source_path"] == "good.png"
    d = env["vault"] / e["id"]
    assert (d / "image.png").is_file()
    assert json.loads((d / "workflow.json").read_text()) == UI_WF
    assert json.loads((d / "meta.json").read_text())["name"] == "good"
    lst = env["client"].get("/api/workflow-vault/list").json()["entries"]
    assert [x["id"] for x in lst] == [e["id"]]
    exp = env["client"].get(e["export_url"])
    assert exp.status_code == 200
    assert json.loads(exp.content) == UI_WF
    assert "attachment" in exp.headers.get("content-disposition", "")
    img = env["client"].get(e["image_url"])
    assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_save_prompt_only_graph(env):
    (env["lib"] / "final.png").write_bytes(_png({"prompt": json.dumps(API_WF)}))
    r = env["client"].post("/api/workflow-vault/save",
                           json={"root": "library", "path": "final.png"})
    assert r.status_code == 200, r.text
    e = r.json()["entry"]
    assert e["workflow_kind"] == "prompt" and e["node_count"] == 2


def test_absent_and_invalid_rejected_honestly(env):
    (env["gal"] / "plain.png").write_bytes(_png())
    r = env["client"].post("/api/workflow-vault/save",
                           json={"root": "gallery", "path": "plain.png"})
    assert r.status_code == 422
    assert "no embedded Comfy workflow" in r.json()["detail"]
    (env["gal"] / "junk.png").write_bytes(_png({"workflow": "{not json"}))
    r = env["client"].post("/api/workflow-vault/save",
                           json={"root": "gallery", "path": "junk.png"})
    assert r.status_code == 422
    assert "does not parse" in r.json()["detail"]
    (env["gal"] / "shape.png").write_bytes(_png(
        {"workflow": json.dumps({"nodes": "nope"})}))
    r = env["client"].post("/api/workflow-vault/save",
                           json={"root": "gallery", "path": "shape.png"})
    assert r.status_code == 422
    assert env["client"].get("/api/workflow-vault/list").json() == {"entries": []}


def test_dedupe_same_workflow_hash(env):
    (env["gal"] / "a.png").write_bytes(_png({"workflow": json.dumps(UI_WF)}))
    (env["gal"] / "b.png").write_bytes(_png({"workflow": json.dumps(UI_WF)}))
    c = env["client"]
    first = c.post("/api/workflow-vault/save",
                   json={"root": "gallery", "path": "a.png"}).json()
    second = c.post("/api/workflow-vault/save",
                    json={"root": "gallery", "path": "b.png"}).json()
    assert second["deduped"] is True and second["saved"] is False
    assert second["entry"]["id"] == first["entry"]["id"]
    assert len(c.get("/api/workflow-vault/list").json()["entries"]) == 1


def test_delete_and_jail(env):
    (env["gal"] / "good.png").write_bytes(_png({"workflow": json.dumps(UI_WF)}))
    c = env["client"]
    e = c.post("/api/workflow-vault/save",
               json={"root": "gallery", "path": "good.png"}).json()["entry"]
    assert c.delete(f"/api/workflow-vault/{e['id']}").status_code == 200
    assert c.get("/api/workflow-vault/list").json() == {"entries": []}
    assert c.delete(f"/api/workflow-vault/{e['id']}").status_code == 404
    assert c.delete("/api/workflow-vault/..%2Fetc").status_code in (404, 405)
    r = c.post("/api/workflow-vault/save",
               json={"root": "gallery", "path": "../escape.png"})
    assert r.status_code in (400, 404)
    r = c.post("/api/workflow-vault/save",
               json={"root": "nope", "path": "good.png"})
    assert r.status_code == 400
