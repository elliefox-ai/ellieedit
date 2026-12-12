"""Separate-ruling materialisation (2026-12-12).

Alexander's case: two staging thumbnails match EACH OTHER, the
proposed target is unrelated — Keep should break the staging pair
off into their own family. Investigation found the 2026-12-09
separate materialisation minted a new family id from the staging
members' paths — exactly how the proposal id was minted at
formation — so fid == pid and every real separate ruling skipped
itself. Only hand-made fixture ids ever materialised. Now separate
materialises IN PLACE: same id, annotation stripped (file + index
row), internal edges kept/verified, declined pairing recorded as
separated_from. No credible internal match -> blocked with reason,
never a faked family.
"""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import cluster_engine as ce
from backend import dupe_scan as ds
from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import gallery as gallery_mod

TARGET_ID = "fam-aaaaaaaaaaaa"


def _png(path: Path):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), (30, 120, 60)).save(path)


def _member(root, rel, dhash, phash63="0" * 16):
    return {"path": rel, "abs_path": str((root / rel).resolve()),
            "size": 10, "mtime": 1, "dhash": dhash, "phash": dhash,
            "phash63": phash63, "root": "gather"}


def _tree(tmp_path, monkeypatch, staging, edges):
    """Target family + proposal family with a DETERMINISTIC id, the
    way scan formation mints it (hash of staging abs paths)."""
    root = tmp_path / "dupe"
    root.mkdir()
    for rel in ["t1.png", "t2.png"] + [m["path"] for m in staging]:
        _png(root / rel)
    staging = [_member(root, m["path"], m["dhash"],
                       m.get("phash63", "0" * 16)) for m in staging]
    pid = ce._family_id([m["abs_path"] for m in staging])
    data = root / ".dupes"
    (data / "families").mkdir(parents=True)
    target = {"id": TARGET_ID, "source": "cluster-engine-v2",
              "tiers": ["exact"], "edges": [{"a": 0, "b": 1,
              "tier": "exact", "distance": 0}],
              "members": [_member(root, "t1.png", "f" * 16),
                          _member(root, "t2.png", "f" * 16)]}
    prop = {"id": pid, "source": "cluster-engine-v2",
            "tiers": sorted({e["tier"] for e in edges}) or ["regional"],
            "edges": edges, "members": staging,
            "proposed_merge": {"family_id": TARGET_ID, "distance": 5,
                               "matched_member": "t1.png"}}
    (data / "families" / f"{TARGET_ID}.json").write_text(json.dumps(target))
    (data / "families" / f"{pid}.json").write_text(json.dumps(prop))
    (data / "index.json").write_text(json.dumps({"families": [
        {"id": TARGET_ID, "size": 2, "tiers": ["exact"],
         "first_member": "t1.png", "source": "cluster-engine-v2"},
        {"id": pid, "size": len(staging), "tiers": prop["tiers"],
         "first_member": staging[0]["path"],
         "source": "cluster-engine-v2",
         "proposed_merge": {"family_id": TARGET_ID, "distance": 5}},
    ]}))
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", data)
    monkeypatch.setattr(dupe_mod, "LEDGER", tmp_path / "verdicts.jsonl")
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", tmp_path / "gallery")
    return root, pid


def _rule_kept(client, pid, paths):
    r = client.post(f"/api/dupe/families/{pid}/verdict",
                    json={"members": {p: "kept" for p in paths}})
    assert r.status_code == 200, r.text
    return r.json()["proposal"]


def test_separate_pair_breaks_off_as_own_family(tmp_path, monkeypatch):
    # staging pair matches each other (stored edge, distance 5);
    # target is unrelated. Deterministic proposal id — the case the
    # old mint-a-new-family code silently skipped.
    root, pid = _tree(tmp_path, monkeypatch,
                      [{"path": "staging/s1.png", "dhash": "0" * 16},
                       {"path": "staging/s2.png", "dhash": "0" * 15 + "1"}],
                      edges=[{"a": 0, "b": 1, "tier": "regional",
                              "mode": "dhash", "distance": 5}])
    client = TestClient(app)
    p = _rule_kept(client, pid, ["staging/s1.png", "staging/s2.png"])
    assert p["success"] is True and p["action"] == "separate"
    assert p["family"] == pid and p["member_count"] == 2
    fam = json.loads((root / ".dupes" / "families" / f"{pid}.json").read_text())
    assert "proposed_merge" not in fam
    assert fam["separated_from"] == TARGET_ID
    assert fam["edges"] == [{"a": 0, "b": 1, "tier": "regional",
                             "mode": "dhash", "distance": 5}]
    assert fam["tiers"] == ["regional"]
    # target untouched
    target = json.loads(
        (root / ".dupes" / "families" / f"{TARGET_ID}.json").read_text())
    assert len(target["members"]) == 2 and "separated_from" not in target
    # no lingering proposal anywhere: annotation gone from the row,
    # proposals view empty, family resolved, judgeable excludes it
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    assert all("proposed_merge" not in r for r in idx["families"])
    assert len(idx["families"]) == 2          # no duplicate row minted
    props = client.get("/api/dupe/families?state=all&proposals=1").json()
    assert props["items"] == [] and props["total"] == 0
    det = client.get(f"/api/dupe/families/{pid}").json()
    assert det["state"] == "resolved" and det["proposed_merge"] is None
    judge = client.get(
        "/api/dupe/families?state=unresolved&judgeable=1").json()
    assert pid not in [i["id"] for i in judge["items"]]


def test_separate_hash_verified_when_edges_missing(tmp_path, monkeypatch):
    # No stored edges (legacy lump), but hashes verify the pair:
    # dhash distance 3 <= DHASH_TOL synthesises a separate-verify edge.
    root, pid = _tree(tmp_path, monkeypatch,
                      [{"path": "staging/s1.png", "dhash": "0" * 16},
                       {"path": "staging/s2.png", "dhash": "0" * 15 + "7"}],
                      edges=[])
    p = _rule_kept(TestClient(app), pid,
                   ["staging/s1.png", "staging/s2.png"])
    assert p["success"] is True
    fam = json.loads((root / ".dupes" / "families" / f"{pid}.json").read_text())
    assert fam["edges"][0]["mode"] == "separate-verify"
    assert fam["edges"][0]["distance"] == 3


def test_separate_blocked_without_internal_match(tmp_path, monkeypatch):
    # Staging members unrelated to each other AND to the target:
    # no credible internal match -> not faked into a family, reason
    # surfaced, annotation stays for individual rulings.
    root, pid = _tree(tmp_path, monkeypatch,
                      [{"path": "staging/s1.png", "dhash": "0" * 16,
                        "phash63": "0" * 16},
                       {"path": "staging/s2.png", "dhash": "f" * 16,
                        "phash63": "f" * 16}],
                      edges=[])
    p = _rule_kept(TestClient(app), pid,
                   ["staging/s1.png", "staging/s2.png"])
    assert p["success"] is False
    assert "no verified internal match" in p["error"]
    fam = json.loads((root / ".dupes" / "families" / f"{pid}.json").read_text())
    assert fam["proposed_merge"]["family_id"] == TARGET_ID


def test_declined_pairing_cannot_repropose(tmp_path, monkeypatch):
    # No new declined-pairing mechanism needed: kept members are
    # ledger-barred from re-pooling (absolute keys included, #67)
    # and claimed by the separated family file, so the staging set
    # never re-enters a scan pool to be re-proposed into the target.
    root, pid = _tree(tmp_path, monkeypatch,
                      [{"path": "staging/s1.png", "dhash": "0" * 16},
                       {"path": "staging/s2.png", "dhash": "0" * 15 + "1"}],
                      edges=[{"a": 0, "b": 1, "tier": "regional",
                              "mode": "dhash", "distance": 5}])
    _rule_kept(TestClient(app), pid, ["staging/s1.png", "staging/s2.png"])
    barred = ds.ledger_paths(tmp_path / "verdicts.jsonl", root)
    assert str((root / "staging/s1.png").resolve()) in barred
    assert str((root / "staging/s2.png").resolve()) in barred
    claimed = ds.family_member_paths(root / ".dupes" / "families", root)
    assert str((root / "staging/s1.png").resolve()) in claimed


def test_separate_idempotent(tmp_path, monkeypatch):
    root, pid = _tree(tmp_path, monkeypatch,
                      [{"path": "staging/s1.png", "dhash": "0" * 16}],
                      edges=[])
    res1 = ce.apply_decisions(root, root / ".dupes", {pid: "separate"})
    res2 = ce.apply_decisions(root, root / ".dupes", {pid: "separate"})
    assert res1["separated_map"] == {pid: pid}
    assert res2["separated_map"] == {pid: pid}
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    assert len([r for r in idx["families"] if r["id"] == pid]) == 1
