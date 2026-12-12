"""Proposal-flow tests (2026-12-09): verdict response shape, separate
materialization, move-into-family option, proposals listing filter, and the
path-normalization script's pure helpers.

Synthetic .dupes tree built by hand, mirroring tests/test_dupe.py's env
fixture shape.
"""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import gallery as gallery_mod

PROPOSAL_ID = "fam-1234567890ab"
TARGET_ID = "fam-aaaaaaaaaaaa"


def _png(path: Path, color=(200, 30, 30), size=(32, 32)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def _member(path: str, dhash: str, phash: str) -> dict:
    return {"path": path, "size": 10, "mtime": 1,
            "dhash": dhash, "phash": phash}


def _fam(fid: str, members: list, **extra) -> dict:
    fam = {"format": "dupe-analyzer.family", "version": 1, "id": fid,
           "created": "2026-12-09T09:00:00-08:00", "root": "/replaced",
           "authored": False, "source": "cluster-engine-v2",
           "engine_schema": 3, "library_matches": 0, "tiers": ["exact"],
           "members": members, "edges": []}
    fam.update(extra)
    return fam


def _write_tree(root: Path, target: dict, proposal: dict, index_rows: list):
    dupes = root / ".dupes" / "families"
    dupes.mkdir(parents=True, exist_ok=True)
    target = dict(target, root=str(root))
    proposal = dict(proposal, root=str(root))
    (dupes / f"{target['id']}.json").write_text(json.dumps(target))
    (dupes / f"{proposal['id']}.json").write_text(json.dumps(proposal))
    (root / ".dupes" / "index.json").write_text(json.dumps({
        "version": 1, "generated": "2026-12-09T09:00:00-08:00",
        "families": index_rows, "stats": {}}))


@pytest.fixture
def prop_env(tmp_path, monkeypatch):
    """Dupe root with an established 1-member target family and a pending
    proposal family whose member lives in the gather staging dir."""
    root = tmp_path / "dupe"
    root.mkdir()
    _png(root / "t1.png")
    _png(root / "t2.png")
    _png(root / "staging" / "new.png")
    target = _fam(TARGET_ID,
                  [_member("t1.png", "0" * 16, "0" * 16),
                   _member("t2.png", "1" * 16, "1" * 16)],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    proposal = _fam(
        PROPOSAL_ID,
        [_member("staging/new.png", "0" * 16, "0" * 16)],
        proposed_merge={"family_id": TARGET_ID, "distance": 2,
                        "matched_member": "t1.png"})
    _write_tree(root, target, proposal, [
        {"id": TARGET_ID, "size": 2, "tiers": ["exact"],
         "first_member": "t1.png", "authored": False},
        {"id": PROPOSAL_ID, "size": 1, "tiers": ["exact"],
         "first_member": "staging/new.png", "authored": False,
         "source": "cluster-engine-v2",
         "proposed_merge": {"family_id": TARGET_ID, "distance": 2}},
    ])
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", root / ".dupes")
    monkeypatch.setattr(dupe_mod, "LEDGER", tmp_path / "verdicts.jsonl")
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", tmp_path / "gallery")
    return root, tmp_path


@pytest.fixture
def client(prop_env):
    return TestClient(app)


# ------------------------------------------------- fix 1: response shape

def test_meld_verdict_returns_proposal_block(prop_env, client):
    root, tmp = prop_env
    r = client.post(f"/api/dupe/families/{PROPOSAL_ID}/verdict", json={
        "members": {"staging/new.png": "melded"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    p = body["proposal"]
    assert p["success"] is True
    assert p["action"] == "merge"
    assert p["materialized"] is True
    assert p["merged_family"].startswith("fam-")
    assert p["merged_family"] != TARGET_ID and p["merged_family"] != PROPOSAL_ID
    assert p["member_count"] == 3          # target (2) + proposal member
    assert p["staging_left"] is True       # default: no move
    assert p["moved"] == []
    merged = json.loads((root / ".dupes" / "families"
                         / f"{p['merged_family']}.json").read_text())
    assert len(merged["members"]) == 3
    assert any(e.get("mode") == "proposal" for e in merged["edges"])


def test_meld_move_option_moves_staging_file(prop_env, client):
    root, tmp = prop_env
    before = hashlib.sha256((root / "staging" / "new.png").read_bytes()).hexdigest()
    r = client.post(f"/api/dupe/families/{PROPOSAL_ID}/verdict", json={
        "members": {"staging/new.png": "melded"}, "move_into_family": True})
    assert r.status_code == 200, r.text
    p = r.json()["proposal"]
    assert p["success"] is True
    assert len(p["moved"]) == 1
    mv = p["moved"][0]
    assert mv["from"] == "staging/new.png"
    assert mv["to"] == "new.png"           # target canonical dir = target member's dir
    assert not (root / "staging" / "new.png").exists()
    after = hashlib.sha256((root / "new.png").read_bytes()).hexdigest()
    assert after == before                 # hash verified unchanged
    # merged family + index point at the new root-relative path
    merged = json.loads((root / ".dupes" / "families"
                         / f"{p['merged_family']}.json").read_text())
    assert any(m["path"] == "new.png" for m in merged["members"])
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    row = next(r for r in idx["families"] if r["id"] == p["merged_family"])
    assert row["first_member"] in ("new.png", "t1.png", "t2.png")
    # ledger carries an appended move note; the original verdict line is intact
    lines = (tmp / "verdicts.jsonl").read_text().strip().split("\n")
    assert len(lines) == 2
    assert "proposal file moved" in json.loads(lines[1])["note"]


def test_move_collision_gets_suffix_and_failure_shape(prop_env, client):
    root, tmp = prop_env
    _png(root / "new.png")                 # pre-existing name in target dir
    r = client.post(f"/api/dupe/families/{PROPOSAL_ID}/verdict", json={
        "members": {"staging/new.png": "melded"}, "move_into_family": True})
    p = r.json()["proposal"]
    assert p["moved"][0]["to"] == "new-1.png"


def test_materialization_failure_reported(prop_env, client):
    # fix 5: the target family file is gone -> merge is skipped, and the
    # response says success:false with a detail, not a swallowed error.
    root, tmp = prop_env
    (root / ".dupes" / "families" / f"{TARGET_ID}.json").unlink()
    r = client.post(f"/api/dupe/families/{PROPOSAL_ID}/verdict", json={
        "members": {"staging/new.png": "melded"}})
    assert r.status_code == 200
    p = r.json()["proposal"]
    assert p["success"] is False
    assert "not materialized" in p["error"]


# ------------------------------------------- fix 3: separate materializes

def test_separate_writes_own_family(prop_env, client):
    root, tmp = prop_env
    r = client.post(f"/api/dupe/families/{PROPOSAL_ID}/verdict", json={
        "members": {"staging/new.png": "kept"}})
    assert r.status_code == 200, r.text
    p = r.json()["proposal"]
    assert p["success"] is True
    assert p["action"] == "separate"
    assert p["materialized"] is True
    assert p["member_count"] == 1
    # In-place materialisation (2026-12-12): same id, annotation gone.
    # The old new-family mint collided with the deterministic proposal
    # id on real proposals and never fired; fixture ids masked it.
    assert p["family"] == PROPOSAL_ID
    fam = json.loads((root / ".dupes" / "families"
                      / f"{p['family']}.json").read_text())
    assert fam["id"] == PROPOSAL_ID
    assert [m["path"] for m in fam["members"]] == ["staging/new.png"]
    assert "proposed_merge" not in fam     # its own family now
    assert fam["separated_from"] == TARGET_ID
    assert fam["source"] == "cluster-engine-v2"
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    rows = [row for row in idx["families"] if row["id"] == PROPOSAL_ID]
    assert len(rows) == 1 and "proposed_merge" not in rows[0]


# --------------------------------------------- fix 2: proposals queue view

def test_families_proposals_filter(prop_env, client):
    r = client.get("/api/dupe/families?state=all&proposals=1")
    assert r.status_code == 200
    data = r.json()
    ids = [f["id"] for f in data["items"]]
    assert ids == [PROPOSAL_ID]
    assert data["total"] == 1
    r2 = client.get("/api/dupe/families?state=all")
    assert [f["id"] for f in r2.json()["items"]] == [TARGET_ID, PROPOSAL_ID]
    assert r2.json()["total"] == 2


# -------------------------------------- fix 4: normalization pure helpers

def test_normalize_to_rel_skips_outside_root(tmp_path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import normalize_dupe_paths as ndp
    inside = tmp_path / "dupe" / "a.png"
    outside = tmp_path / "elsewhere" / "b.png"
    root = tmp_path / "dupe"
    assert ndp.to_rel(str(inside), root) == "a.png"
    assert ndp.to_rel(str(outside), root) is None      # outside the jail
    assert ndp.to_rel("rel/a.png", root) is None       # already relative
