"""Work-tag queues (2026-12-16): writable registry, universal
server-side queue query + counts, manual clear, save-completion
destinations, root-qualified batch reads. Sandboxed like
test_worktags_api: ledger, registry and all roots in tmp_path."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app


def png():
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_WORK_TAGS", str(tmp_path / "work-tags.jsonl"))
    monkeypatch.setattr("backend.routers.gallery.GALLERY_ROOT",
                        tmp_path / "gallery")
    monkeypatch.setattr("backend.routers.dupe.DUPE_ROOT", tmp_path / "dupe")
    monkeypatch.setattr("backend.routers.library.LIBRARY_ROOT",
                        tmp_path / "library")
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", str(tmp_path / "bankroot"))
    for d in ("gallery", "gallery/sub", "dupe", "library", "bankroot"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "gallery" / "a.png").write_bytes(png())
    (tmp_path / "gallery" / "sub" / "deep.png").write_bytes(png())
    (tmp_path / "dupe" / "d.png").write_bytes(png())
    (tmp_path / "library" / "b.png").write_bytes(png())
    (tmp_path / "bankroot" / "c.png").write_bytes(png())
    # same-rel file in gallery + library for root-qualification checks
    (tmp_path / "gallery" / "same.png").write_bytes(png())
    (tmp_path / "library" / "same.png").write_bytes(png())
    return tmp_path


@pytest.fixture
def client(sandbox):
    return TestClient(app)


def tag(client, path, tags, **kw):
    r = client.post("/api/worktags", json={"path": path, "tags": tags, **kw})
    assert r.status_code == 200, r.text
    return r


# ── registry ─────────────────────────────────────────────────────────────

def test_registry_add_on_the_fly_then_assign(client):
    r = client.post("/api/worktags/names", json={"name": "Faces"})
    assert r.status_code == 200
    assert r.json()["created"] is True
    assert "Faces" in r.json()["names"]
    assert "Faces" in client.get("/api/worktags/names").json()["names"]
    tag(client, "a.png", ["Faces"])
    q = client.get("/api/worktags/queue", params={"tag": "Faces"}).json()
    assert [i["path"] for i in q["items"]] == ["a.png"]


def test_registry_add_is_case_insensitively_deduped(client):
    r = client.post("/api/worktags/names", json={"name": "facecycle"})
    assert r.json() == {"name": "FaceCycle", "created": False,
                        "names": r.json()["names"]}
    assert r.json()["names"].count("FaceCycle") == 1


@pytest.mark.parametrize("bad", ["", "   ", "x" * 41, "../escape",
                                 "a/b", "-leading", "semi;colon",
                                 "tab\tname\n", "emoji🏷"])
def test_registry_validation_rejects_bad_names(client, bad):
    # note: whitespace collapses, so "tab\tname\n" -> "tab name" is
    # actually VALID; keep it out of the reject set below.
    if bad == "tab\tname\n":
        assert client.post("/api/worktags/names",
                           json={"name": bad}).status_code == 200
        return
    assert client.post("/api/worktags/names",
                       json={"name": bad}).status_code == 400


def test_registry_name_normalizes_whitespace(client):
    r = client.post("/api/worktags/names", json={"name": "  Needs   Love "})
    assert r.json()["name"] == "Needs Love"


def test_existing_ledger_names_survive_seed_change(client, monkeypatch):
    tag(client, "a.png", ["Fix Hands"])
    monkeypatch.setenv("ELLIEEDIT_WORK_TAG_NAMES", '["FaceCycle"]')
    names = client.get("/api/worktags/names").json()["names"]
    assert "Fix Hands" in names          # in use -> still addressable
    q = client.get("/api/worktags/queue",
                   params={"tag": "Fix Hands"}).json()
    assert q["count"] == 1


# ── universal queue + counts ─────────────────────────────────────────────

def test_queue_is_universal_across_folders_banks_roots(client):
    tag(client, "a.png", ["Fix Hands"])
    tag(client, "sub/deep.png", ["Fix Hands"])
    tag(client, "d.png", ["Fix Hands"], root="dupe")
    tag(client, "b.png", ["Fix Hands"], root="library")
    tag(client, "c.png", ["Fix Hands"], bank="bankroot", root="gallery")
    q = client.get("/api/worktags/queue",
                   params={"tag": "Fix Hands"}).json()
    assert q["count"] == 5
    by_path = {i["path"]: i for i in q["items"]}
    assert by_path["a.png"]["root"] == "gallery"
    assert by_path["sub/deep.png"]["root"] == "gallery"
    assert by_path["d.png"]["root"] == "dupe"
    assert by_path["b.png"]["root"] == "library"
    assert by_path["c.png"]["bank"] == "bankroot"
    assert "bank=bankroot" in by_path["c.png"]["file_url"]
    assert all(i["exists"] for i in q["items"])


def test_queues_counts_include_empty_and_match_rows(client):
    tag(client, "a.png", ["Fix Hands", "FaceCycle"])
    tag(client, "b.png", ["Fix Hands"], root="library")
    d = client.get("/api/worktags/queues").json()
    counts = {q["tag"]: q["count"] for q in d["queues"]}
    assert counts["Fix Hands"] == 2
    assert counts["FaceCycle"] == 1
    assert counts["Needs Regen"] == 0
    for q in d["queues"]:
        rows = client.get("/api/worktags/queue",
                          params={"tag": q["tag"]}).json()
        assert rows["count"] == q["count"]


def test_queue_unknown_tag_rejected(client):
    assert client.get("/api/worktags/queue",
                      params={"tag": "nope"}).status_code == 400


def test_queue_lists_missing_file_as_clearable(client, sandbox):
    tag(client, "a.png", ["Needs Cleanup"])
    (sandbox / "gallery" / "a.png").unlink()
    q = client.get("/api/worktags/queue",
                   params={"tag": "Needs Cleanup"}).json()
    assert q["count"] == 1
    assert q["items"][0]["exists"] is False
    r = client.post("/api/worktags/queue/clear", json={
        "tag": "Needs Cleanup", "path": "a.png", "root": "gallery"})
    assert r.status_code == 200 and r.json()["cleared"] is True
    assert client.get("/api/worktags/queue",
                      params={"tag": "Needs Cleanup"}).json()["count"] == 0


def test_manual_clear_keeps_sibling_tags(client):
    tag(client, "a.png", ["Fix Hands", "FaceCycle"])
    client.post("/api/worktags/queue/clear", json={
        "tag": "Fix Hands", "path": "a.png", "root": "gallery"})
    got = client.get("/api/worktags",
                     params={"path": "a.png", "root": "gallery"}).json()
    assert got["tags"] == ["FaceCycle"]


# ── root-qualified reads (bank-blind batch fix) ──────────────────────────

def test_batch_root_qualification_never_crosses_roots(client):
    tag(client, "same.png", ["FaceCycle"], root="gallery")
    # Library view of same.png must NOT see the gallery file's tags.
    r = client.post("/api/worktags/batch",
                    json={"paths": ["same.png"], "root": "library"})
    assert r.json()["results"][0]["tags"] == []
    r = client.post("/api/worktags/batch",
                    json={"paths": ["same.png"], "root": "gallery"})
    assert r.json()["results"][0]["tags"] == ["FaceCycle"]


def test_batch_bank_strict_with_root_gallery(client):
    tag(client, "a.png", ["FaceCycle"], root="gallery")
    # a.png exists only in primary; a strict banked read is unresolved,
    # never the primary file's tags.
    r = client.post("/api/worktags/batch", json={
        "paths": ["a.png"], "bank": "bankroot", "root": "gallery"})
    row = r.json()["results"][0]
    assert row["tags"] == [] and row["unresolved"] is True


# ── save-completion ──────────────────────────────────────────────────────

def complete(client, **kw):
    body = {"tag": "Fix Hands",
            "source": {"path": "a.png", "root": "gallery"},
            "destination": "clear"}
    body.update(kw)
    return client.post("/api/worktags/queue/complete", json=body)


def test_complete_clear_only(client):
    tag(client, "a.png", ["Fix Hands", "FaceCycle"])
    r = complete(client)
    assert r.status_code == 200, r.text
    assert r.json()["cleared"] == ["a.png"]
    got = client.get("/api/worktags",
                     params={"path": "a.png", "root": "gallery"}).json()
    assert got["tags"] == ["FaceCycle"]


def test_complete_promote_moves_saved_and_clears(client, sandbox):
    tag(client, "a.png", ["Fix Hands"])
    r = complete(client, destination="promote", promote_tag="Heroes")
    assert r.status_code == 200, r.text
    assert r.json()["library_path"] == "heroes/a.png"
    assert (sandbox / "library" / "heroes" / "a.png").exists()
    assert not (sandbox / "gallery" / "a.png").exists()
    assert client.get("/api/worktags/queue",
                      params={"tag": "Fix Hands"}).json()["count"] == 0


def test_complete_promote_library_saved_retags(client, sandbox):
    tag(client, "b.png", ["Fix Hands"], root="library")
    r = client.post("/api/worktags/queue/complete", json={
        "tag": "Fix Hands",
        "source": {"path": "b.png", "root": "library"},
        "destination": "promote", "promote_tag": "finals"})
    assert r.status_code == 200, r.text
    assert r.json()["library_path"] == "b.png"
    assert (sandbox / "library" / "b.png").exists()


def test_complete_set_promotes_then_adds_member(client, sandbox):
    tag(client, "a.png", ["Fix Hands"])
    r = complete(client, destination="set", promote_tag="heroes",
                 set_name="Training A")
    assert r.status_code == 200, r.text
    assert r.json()["set"]["name"] == "Training A"
    assert r.json()["set"]["member_count"] == 1
    sets = client.get("/api/library/sets").json()["sets"]
    assert sets[0]["members"][0]["path"] == "heroes/a.png"
    assert client.get("/api/worktags/queue",
                      params={"tag": "Fix Hands"}).json()["count"] == 0


def test_complete_set_existing_set_id(client):
    s = client.post("/api/library/sets",
                    json={"name": "Existing"}).json()
    tag(client, "b.png", ["Fix Hands"], root="library")
    r = client.post("/api/worktags/queue/complete", json={
        "tag": "Fix Hands",
        "source": {"path": "b.png", "root": "library"},
        "destination": "set", "set_id": s["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["set"]["member_count"] == 1


def test_complete_destination_failure_leaves_item_queued(client):
    tag(client, "a.png", ["Fix Hands"])
    r = complete(client, destination="set")   # no set_id/set_name
    assert r.status_code == 400
    assert client.get("/api/worktags/queue",
                      params={"tag": "Fix Hands"}).json()["count"] == 1


def test_complete_clears_saved_carry_and_also_clear(client, sandbox):
    # Source + family sibling + saved result carrying the tag via
    # lineage carry: all three clear, destination clear-only.
    tag(client, "a.png", ["Fix Hands"])
    tag(client, "sub/deep.png", ["Fix Hands"])
    (sandbox / "gallery" / "saved.png").write_bytes(png())
    tag(client, "saved.png", ["Fix Hands"], root="gallery")
    r = complete(
        client,
        also_clear=[{"path": "sub/deep.png", "root": "gallery"}],
        saved={"path": "saved.png", "root": "gallery"})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["cleared"]) == ["a.png", "saved.png",
                                           "sub/deep.png"]
    assert client.get("/api/worktags/queue",
                      params={"tag": "Fix Hands"}).json()["count"] == 0


def test_complete_rejects_unknown_destination_and_tag(client):
    tag(client, "a.png", ["Fix Hands"])
    assert complete(client, destination="explode").status_code == 400
    assert complete(client, tag="nope").status_code == 400
    assert client.get("/api/worktags/queue",
                      params={"tag": "Fix Hands"}).json()["count"] == 1
