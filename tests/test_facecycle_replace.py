"""FaceCycle 'Replace sources' — result next to base, sources to the queue."""

import base64
import json
import struct

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import gallery as gallery_mod
from backend.routers import pending as pending_mod


def _png(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), color).save(path)


def _b64(tmp_path):
    p = tmp_path / "result.png"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(p)
    return base64.b64encode(p.read_bytes()).decode()


@pytest.fixture
def env(tmp_path, monkeypatch):
    groot = tmp_path / "gallery"
    _png(groot / "a" / "one.png", (200, 0, 0))
    _png(groot / "b" / "two.png", (0, 200, 0))
    droot = tmp_path / "dupe"
    _png(droot / "x.png", (9, 9, 9))
    _png(droot / "sub" / "y.png", (8, 8, 8))
    fams = droot / ".dupes" / "families"
    fams.mkdir(parents=True)
    (fams / "fam-aaaaaaaaaaaa.json").write_text(json.dumps({
        "format": "dupe-analyzer.family", "version": 1,
        "id": "fam-aaaaaaaaaaaa", "root": str(droot), "edges": [], "related": [],
        "members": [{"path": "x.png", "size": 1, "mtime": 1},
                    {"path": "sub/y.png", "size": 1, "mtime": 2}]}))
    (droot / ".dupes" / "index.json").write_text(json.dumps({
        "version": 1, "generated": "2026-10-03T01:08:59-07:00", "stats": {},
        "families": [{"id": "fam-aaaaaaaaaaaa", "size": 2, "tiers": [],
                      "first_member": "x.png", "authored": False}]}))
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", groot)
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", droot)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", droot / ".dupes")
    monkeypatch.setattr(dupe_mod, "LEDGER", tmp_path / "verdicts.jsonl")
    monkeypatch.setattr(pending_mod, "MANIFEST", tmp_path / "pending.json")
    monkeypatch.setattr(pending_mod, "AUDIT", tmp_path / "audit.jsonl")
    return groot, droot, tmp_path


@pytest.fixture
def client(env):
    return TestClient(app)


def test_gallery_result_lands_in_base_folder_sources_queued(env, client):
    groot, _, tmp = env
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "gallery", "base": "b/two.png",
        "sources": ["a/one.png", "b/two.png"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["saved_as"] == "b/two-fc.png"           # next to the BASE, not a/
    saved = groot / j["saved_as"]
    assert saved.is_file()
    assert (groot / "a" / "one.png").exists()        # nothing unlinked here
    assert set(pending_mod.load_manifest()) == {"a/one.png", "b/two.png"}
    assert "two-fc.png" not in "".join(pending_mod.load_manifest())
    # metadata is best-effort but present: PNG still opens, tEXt carries sources
    assert Image.open(saved).size == (16, 16)
    meta = json.loads(Image.open(saved).text["ellieedit"])
    assert meta["sources"] == ["one.png", "two.png"] and meta["base"] == "two.png"
    # never overwrites: a second run gets -2
    j2 = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "gallery", "base": "b/two.png",
        "sources": ["b/two.png"]}).json()
    assert j2["saved_as"] == "b/two-fc-2.png"


def test_dupe_family_ledger_and_queue(env, client):
    _, droot, tmp = env
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "dupe", "family": "fam-aaaaaaaaaaaa",
        "base": "sub/y.png", "sources": ["x.png", "sub/y.png"]})
    assert r.status_code == 200, r.text
    assert (droot / "sub" / "y-fc.png").is_file()
    assert set(pending_mod.load_manifest()) == {"x.png", "sub/y.png"}
    e = [json.loads(l) for l in dupe_mod.LEDGER.read_text().splitlines()][-1]
    assert e["family"] == "fam-aaaaaaaaaaaa"
    assert e["members"] == {"x.png": "kept", "sub/y.png": "kept"}
    assert e["meld_result"]


@pytest.mark.parametrize("body,code", [
    ({"kind": "nope", "base": "a/one.png", "sources": ["a/one.png"]}, 400),
    ({"kind": "gallery", "base": "b/two.png", "sources": ["a/one.png"]}, 400),
    ({"kind": "gallery", "base": "../x.png", "sources": ["../x.png"]}, 400),
    ({"kind": "gallery", "base": "a/gone.png", "sources": ["a/gone.png"]}, 404),
    ({"kind": "gallery", "base": "a/one.png", "sources": []}, 400),
    ({"kind": "dupe", "base": "x.png", "sources": ["x.png"]}, 400),   # no family
    ({"kind": "dupe", "family": "fam-aaaaaaaaaaaa", "base": "x.png",
      "sources": ["x.png", "a/one.png"]}, 400),                        # not member
    ({"kind": "dupe", "family": "fam-ffffffffffff", "base": "x.png",
      "sources": ["x.png"]}, 404),
])
def test_rejections_write_and_queue_nothing(env, client, body, code):
    groot, _, tmp = env
    r = client.post("/api/facecycle/replace-sources",
                    json={"image_b64": _b64(tmp), **body})
    assert r.status_code == code, r.text
    assert pending_mod.load_manifest() == {}
    assert not list(groot.rglob("*-fc*.png"))


def test_not_a_png_rejected(env, client):
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": base64.b64encode(b"x" * 64).decode(), "kind": "gallery",
        "base": "a/one.png", "sources": ["a/one.png"]})
    assert r.status_code == 400 and pending_mod.load_manifest() == {}


# ── Step 4 (2026-12-10): FaceCycle consumes the work tag — auto-clear on
# success, queue listing grouped by family. Ledger sandboxed like the
# worktags API tests. ──────────────────────────────────────────────────────

from backend.media_io import tags as media_tags


@pytest.fixture
def tag_env(env, monkeypatch):
    groot, droot, tmp = env
    monkeypatch.setenv("ELLIEEDIT_WORK_TAGS", str(tmp / "work-tags.jsonl"))
    return groot, droot, tmp


def _tag(path, *names):
    media_tags.set(str(path), list(names))


def _tags_of(path):
    return media_tags.get(str(path))["tags"]


def test_success_clears_facetag_keeps_siblings(tag_env, client):
    groot, droot, tmp = tag_env
    _tag(droot / "x.png", "FaceCycle", "Fix Hands")
    _tag(droot / "sub/y.png", "FaceCycle")
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "dupe", "family": "fam-aaaaaaaaaaaa",
        "base": "x.png", "sources": ["x.png", "sub/y.png"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["queue_cleared"] == 2
    assert j["queue_message"] == "FaceCycle complete — queue tag cleared."
    # only the FaceCycle tag cleared; siblings never touched
    assert _tags_of(droot / "x.png") == ["Fix Hands"]
    assert _tags_of(droot / "sub/y.png") == []


def test_failure_keeps_facetag(tag_env, client):
    groot, droot, tmp = tag_env
    _tag(droot / "x.png", "FaceCycle")
    # invalid body (not a PNG) → 400 → no clear anywhere
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": "bm90LWFwcGxl", "kind": "dupe", "family": "fam-aaaaaaaaaaaa",
        "base": "x.png", "sources": ["x.png"]})
    assert r.status_code == 400
    assert _tags_of(droot / "x.png") == ["FaceCycle"]


def test_queue_lists_tagged_grouped_by_family(tag_env, client):
    groot, droot, tmp = tag_env
    _tag(droot / "x.png", "FaceCycle")
    _tag(droot / "sub/y.png", "FaceCycle")
    _tag(groot / "a" / "one.png", "FaceCycle", "Needs Cleanup")
    _tag(groot / "b" / "two.png", "Needs Cleanup")     # not queued
    r = client.get("/api/facecycle/queue")
    assert r.status_code == 200
    j = r.json()
    assert j["tag"] == "FaceCycle"
    assert j["count"] == 3
    fam_groups = [g for g in j["groups"] if g["family"] == "fam-aaaaaaaaaaaa"]
    assert len(fam_groups) == 1 and len(fam_groups[0]["items"]) == 2
    solo = [g for g in j["groups"] if g["family"] is None]
    assert len(solo) == 1 and solo[0]["items"][0]["path"] == "a/one.png"
    assert solo[0]["items"][0]["root"] == "gallery"
    # every item carries what the frontend needs for jailed thumbs
    for g in j["groups"]:
        for it in g["items"]:
            assert it["root"] in ("gallery", "dupe", "library") and it["name"]


def test_queue_empty_then_cleared_item_disappears(tag_env, client):
    groot, droot, tmp = tag_env
    r = client.get("/api/facecycle/queue")
    assert r.json()["count"] == 0
    _tag(droot / "x.png", "FaceCycle")
    assert client.get("/api/facecycle/queue").json()["count"] == 1
    client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "dupe", "family": "fam-aaaaaaaaaaaa",
        "base": "x.png", "sources": ["x.png"]})
    assert client.get("/api/facecycle/queue").json()["count"] == 0


def test_media_tags_all_with_tag_follows_moves(tag_env, client):
    groot, droot, tmp = tag_env
    _tag(droot / "x.png", "FaceCycle")
    # a move appends a repoint; the reverse lookup surfaces the NEW path
    (droot / "moved").mkdir()
    (droot / "x.png").rename(droot / "moved" / "x.png")
    media_tags._append({"ts": "test", "event": "repoint",
                        "from": str(droot / "x.png"), "to": str(droot / "moved/x.png")})
    hits = media_tags.all_with_tag("FaceCycle")
    assert [h["path"] for h in hits] == [str(droot / "moved/x.png")]


# ── Work queues (2026-12-16): bank + library replace-sources ────────────

def test_replace_sources_library_writes_beside_final_retires_nothing(
        env, client, monkeypatch):
    from backend.routers import library as library_mod
    groot, _, tmp = env
    lroot = tmp / "library"
    _png(lroot / "finals" / "hero.png", (3, 3, 3))
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lroot)
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "library",
        "base": "finals/hero.png", "sources": ["finals/hero.png"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["saved_as"] == "finals/hero-fc.png"
    assert (lroot / "finals" / "hero-fc.png").is_file()
    assert (lroot / "finals" / "hero.png").is_file()   # final untouched
    assert j["pending_added"] == 0
    assert pending_mod.load_manifest() == {}


def test_replace_sources_banked_gallery_writes_into_bank(
        env, client, monkeypatch):
    groot, _, tmp = env
    bankroot = tmp / "bankroot"
    _png(bankroot / "c.png", (4, 4, 4))
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS",
                       '[{"label": "Bankroot", "root": "%s", '
                       '"writable": true}]' % bankroot)
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "gallery", "bank": "bankroot",
        "base": "c.png", "sources": ["c.png"]})
    assert r.status_code == 200, r.text
    assert r.json()["saved_as"] == "c-fc.png"
    assert (bankroot / "c-fc.png").is_file()
    assert not (groot / "c-fc.png").exists()
    assert set(pending_mod.load_manifest()) == {"bank:bankroot:c.png"}


def test_replace_sources_readonly_bank_rejected(env, client, monkeypatch):
    _, _, tmp = env
    bankroot = tmp / "bankroot"
    _png(bankroot / "c.png", (4, 4, 4))
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", str(bankroot))
    r = client.post("/api/facecycle/replace-sources", json={
        "image_b64": _b64(tmp), "kind": "gallery", "bank": "bankroot",
        "base": "c.png", "sources": ["c.png"]})
    assert r.status_code == 400
    assert not (bankroot / "c-fc.png").exists()
    assert pending_mod.load_manifest() == {}
