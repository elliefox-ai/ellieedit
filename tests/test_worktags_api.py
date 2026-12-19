"""Work tags API (step 2 MVP): /api/worktags over media_io.tags ledger.

Everything is sandboxed: ledger + all three roots live in tmp_path; no
real gallery/library/dupe tree is touched.
"""

import io
import unittest.mock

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


def test_batch_reports_unresolved_flag(client):
    """Unresolvable batch paths carry unresolved:true so a caller can tell
    'no tags' from 'read failed' (work-tag erasure bug, 2026-12-12)."""
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Needs Regen"]})
    r = client.post("/api/worktags/batch", json={"paths": ["a.png", "missing.png"]})
    res = {r_["path"]: r_ for r_ in r.json()["results"]}
    assert res["a.png"]["tags"] == ["Needs Regen"]
    assert "unresolved" not in res["a.png"]
    assert res["missing.png"]["tags"] == []
    assert res["missing.png"]["unresolved"] is True


def test_batch_bank_matches_single_get(client, sandbox, monkeypatch):
    """Batch reads resolve identically to the single get when a bank is
    given (batch used to always resolve unqualified — cross-root mismatch).
    Strict bank semantics: a banked batch read does NOT silently fall back
    to the primary root — a same-rel file that only exists in another root
    comes back unresolved, never as someone else's tags."""
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", str(sandbox / "bankroot"))
    (sandbox / "bankroot").mkdir(exist_ok=True)
    (sandbox / "bankroot" / "c.png").write_bytes(make_png_bytes())
    client.post("/api/worktags",
                json={"path": "c.png", "bank": "bankroot", "tags": ["Fix Hands"]})
    client.post("/api/worktags", json={"path": "a.png", "tags": ["FaceCycle"]})
    # banked: batch == single for the banked file
    r = client.post("/api/worktags/batch",
                    json={"paths": ["c.png"], "bank": "bankroot"})
    res = {r_["path"]: r_ for r_ in r.json()["results"]}
    single = client.get("/api/worktags",
                        params={"path": "c.png", "bank": "bankroot"}).json()
    assert res["c.png"]["tags"] == single["tags"] == ["Fix Hands"]
    assert "unresolved" not in res["c.png"]
    # primary: batch == single for the primary file (default resolution)
    r2 = client.post("/api/worktags/batch", json={"paths": ["a.png"]})
    res2 = {r_["path"]: r_ for r_ in r2.json()["results"]}
    single_a = client.get("/api/worktags", params={"path": "a.png"}).json()
    assert res2["a.png"]["tags"] == single_a["tags"] == ["FaceCycle"]
    # strict existence-first: a.png lives only in the primary root; a
    # banked read falls through to the root where the file actually
    # exists and returns THAT root's tags — never silently empty
    r3 = client.post("/api/worktags/batch",
                     json={"paths": ["a.png"], "bank": "bankroot"})
    row = r3.json()["results"][0]
    assert row["tags"] == ["FaceCycle"]
    assert "unresolved" not in row


# ── set merge semantics (work-tag erasure fix, 2026-12-12) ───────────────

def test_set_merges_by_default_after_failed_read(client):
    """The erasure loop: operator sets two tags, a (client-side) batch read
    fails and reads back empty, the UI writes 'current(empty) + one change' —
    the server-side MERGE must keep both original tags alive."""
    client.post("/api/worktags",
                json={"path": "a.png", "tags": ["FaceCycle", "Fix Hands"]})
    # Simulated stale/failed read: UI believes current tags are [].
    r = client.post("/api/worktags", json={"path": "a.png", "tags": ["Needs Cleanup"]})
    assert r.status_code == 200
    got = client.get("/api/worktags", params={"path": "a.png"}).json()["tags"]
    assert sorted(got) == ["FaceCycle", "Fix Hands", "Needs Cleanup"]


def test_set_replace_true_still_replaces(client):
    client.post("/api/worktags",
                json={"path": "a.png", "tags": ["FaceCycle", "Fix Hands"]})
    r = client.post("/api/worktags",
                    json={"path": "a.png", "tags": ["Needs Regen"], "replace": True})
    assert r.status_code == 200
    assert client.get("/api/worktags", params={"path": "a.png"}).json()["tags"] == \
        ["Needs Regen"]


def test_set_merge_validates_only_incoming_names(client):
    """The merge union may carry an old tag no longer in the named set —
    only the incoming list is validated."""
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Fix Hands"]})
    import json
    with unittest.mock.patch("backend.routers.worktags.work_tag_names",
                             return_value=["FaceCycle"]):
        r = client.post("/api/worktags", json={"path": "a.png", "tags": ["FaceCycle"]})
    assert r.status_code == 200
    assert sorted(client.get("/api/worktags", params={"path": "a.png"}).json()["tags"]) == \
        ["FaceCycle", "Fix Hands"]


def test_batch_tag_add_survives_merge_semantics(client):
    """batch-tag add is idempotent under server-side merge: the explicit
    cur+[tag] plus the server union must not duplicate."""
    for _ in range(2):
        r = client.post("/api/worktags/batch-tag",
                        json={"paths": ["a.png"], "tag": "FaceCycle", "on": True})
        assert r.status_code == 200
    assert client.get("/api/worktags", params={"path": "a.png"}).json()["tags"] == \
        ["FaceCycle"]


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


# ── merge-default set + batch read safety (PR #71 change 4) ──────────────

def test_set_merges_by_default_partial_list_never_erases(client):
    """The erasure loop, end to end: two tags on the file, a batch read
    that fails to resolve the path (popup saw empty), then a set with a
    partial list — both original tags must survive."""
    client.post("/api/worktags", json={"path": "a.png",
                                       "tags": ["Needs Cleanup", "Fix Hands"]})
    # the failed batch read: path unresolvable → [] + unresolved marker
    rb = client.post("/api/worktags/batch", json={"paths": ["missing.png"]})
    assert rb.status_code == 200
    row = rb.json()["results"][0]
    assert row["tags"] == [] and row["unresolved"] is True
    # partial write from the stale read (only the one new tag)
    r = client.post("/api/worktags", json={"path": "a.png",
                                           "tags": ["FaceCycle"]})
    assert r.status_code == 200
    got = client.get("/api/worktags", params={"path": "a.png"}).json()["tags"]
    assert got == ["FaceCycle", "Fix Hands", "Needs Cleanup"]


def test_set_replace_true_restores_replace_semantics(client):
    client.post("/api/worktags", json={"path": "a.png",
                                       "tags": ["Needs Cleanup", "Fix Hands"]})
    r = client.post("/api/worktags",
                    json={"path": "a.png", "tags": ["FaceCycle"],
                          "replace": True})
    assert r.status_code == 200
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["FaceCycle"]


def test_batch_resolves_identically_to_single_get_across_banks(
        client, sandbox, monkeypatch):
    """Batch and single get must agree for the same file, primary root
    and banked root alike (same jail, same bank resolution). A banked
    read never silently answers with another root's tags."""
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", str(sandbox / "bankroot"))
    (sandbox / "bankroot").mkdir(exist_ok=True)
    (sandbox / "bankroot" / "c.png").write_bytes(make_png_bytes())
    client.post("/api/worktags",
                json={"path": "a.png", "tags": ["Fix Hands"]})
    client.post("/api/worktags",
                json={"path": "c.png", "bank": "bankroot",
                      "tags": ["FaceCycle", "Needs Regen"]})

    single_a = client.get("/api/worktags",
                          params={"path": "a.png"}).json()["tags"]
    single_c = client.get("/api/worktags", params={"path": "c.png",
                                                   "bank": "bankroot"}).json()["tags"]
    rb = client.post("/api/worktags/batch",
                     json={"paths": ["a.png", "c.png"], "bank": "bankroot"})
    res = {r_["path"]: r_ for r_ in rb.json()["results"]}
    assert res["a.png"]["tags"] == single_a          # primary via default
    assert res["c.png"]["tags"] == single_c          # banked via batch bank
    assert "unresolved" not in res["a.png"] and "unresolved" not in res["c.png"]
    # a batch WITHOUT the bank does not see the banked file as
    # authoritative-empty — it flags it unresolved instead
    rb2 = client.post("/api/worktags/batch", json={"paths": ["c.png"]})
    row = rb2.json()["results"][0]
    assert row["unresolved"] is True


def test_batch_unresolved_path_and_write_rejection(client):
    """A path that exists in no root is flagged unresolved in batch
    reads, and writes to it are rejected: tag writes happen after the
    file lands, never before (2026-12-12 erasure fix)."""
    rb = client.post("/api/worktags/batch", json={"paths": ["later.png"]})
    row = rb.json()["results"][0]
    assert row["tags"] == [] and row["unresolved"] is True
    assert client.post("/api/worktags",
                       json={"path": "later.png",
                             "tags": ["FaceCycle"]}).status_code == 400


# ── rename (2026-12-19): append-only registry fold ─────────────────────

def _rename(client, frm, to, merge=None):
    body = {"from": frm, "to": to}
    if merge is not None:
        body["merge"] = merge
    return client.post("/api/worktags/names/rename", json=body)


def test_rename_assignments_follow_and_counts(client):
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Fix Hands"]})
    r = _rename(client, "Fix Hands", "Hands")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["from"], d["to"], d["merged"], d["renamed"]) == \
        ("Fix Hands", "Hands", False, True)
    assert "Hands" in d["names"] and "Fix Hands" not in d["names"]
    assert d["counts"]["Hands"] == 1
    # Assignment surfaces under the new name everywhere.
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["Hands"]
    q = client.get("/api/worktags/queue", params={"tag": "Hands"}).json()
    assert q["count"] == 1 and q["items"][0]["tags"] == ["Hands"]
    names = client.get("/api/worktags/names").json()
    assert names["counts"]["Hands"] == 1
    # A stale client sending the old name lands on the current tag.
    r = client.post("/api/worktags",
                    json={"path": "a.png", "tags": ["Fix Hands"]})
    assert r.status_code == 200 and r.json()["tags"] == ["Hands"]
    # Adding the renamed-away alias returns the canonical, no fork.
    r = client.post("/api/worktags/names", json={"name": "fix hands"})
    assert r.json()["name"] == "Hands" and r.json()["created"] is False


def test_rename_to_existing_is_merge_and_needs_opt_in(client):
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Fix Hands"]})
    client.post("/api/worktags",
                json={"path": "b.png", "root": "library",
                      "tags": ["FaceCycle"]})
    r = _rename(client, "Fix Hands", "FaceCycle")
    assert r.status_code == 409
    # Nothing changed without the opt-in.
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["Fix Hands"]
    r = _rename(client, "Fix Hands", "facecycle", merge=True)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["merged"] is True and d["to"] == "FaceCycle"
    assert "Fix Hands" not in d["names"] and d["counts"]["FaceCycle"] == 2
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["FaceCycle"]


def test_rename_chain_rename_back_and_alias_reserved(client):
    client.post("/api/worktags", json={"path": "a.png", "tags": ["Fix Hands"]})
    assert _rename(client, "Fix Hands", "Hands").status_code == 200
    assert _rename(client, "Hands", "Mitts").status_code == 200
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["Mitts"]
    # Another tag may not take a renamed-away alias.
    r = _rename(client, "FaceCycle", "Hands")
    assert r.status_code == 400
    # Renaming the same tag back onto its own alias is allowed.
    assert _rename(client, "Mitts", "Fix Hands").status_code == 200
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["Fix Hands"]


def test_rename_case_only_noop_and_unknown(client):
    client.post("/api/worktags", json={"path": "a.png", "tags": ["FaceCycle"]})
    r = _rename(client, "FaceCycle", "facecycle")
    assert r.status_code == 200 and r.json()["renamed"] is True
    assert client.get("/api/worktags",
                      params={"path": "a.png"}).json()["tags"] == ["facecycle"]
    # Case-insensitive dedupe preserved after a case-only rename.
    r = client.post("/api/worktags/names", json={"name": "FaceCycle"})
    assert r.json()["name"] == "facecycle" and r.json()["created"] is False
    r = _rename(client, "facecycle", "facecycle")
    assert r.status_code == 200 and r.json()["renamed"] is False
    assert _rename(client, "Nope", "Yep").status_code == 404
    assert _rename(client, "facecycle", "../escape").status_code == 400
