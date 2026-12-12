"""Family view completion + Odds release (2026-12-12).

Verdict filter chips (any-member rule), the Odds un-bar (ledger
release fold + materialisation), bulk release/re-open. Synthetic
.dupes tree, real PNGs, append-only ledger assertions.
"""

import json
from pathlib import Path

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend import dupe_calibrate as cal
from backend import dupe_scan as ds
from backend.main import app
from backend.routers import dupe as dupe_mod

# fam-a: a/b/c (mixed rulings), fam-b: d/e (all-odds batch),
# fam-c: f/g (kept), fam-d: h/i (unresolved)
FAMS = {
    "fam-aaaaaaaaaaaa": (["a.png", "b.png", "c.png"], ["exact"], ""),
    "fam-bbbbbbbbbbbb": (["d.png", "e.png"], ["regional"], ""),
    "fam-cccccccccccc": (["f.png", "g.png"], ["style"], "straggler-scan"),
    "fam-dddddddddddd": (["h.png", "i.png"], ["exact"], ""),
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "dupe"
    (root / ".dupes" / "families").mkdir(parents=True)
    rows = []
    for fid, (members, tiers, source) in FAMS.items():
        mem = []
        for name in members:
            Image.new("RGB", (16, 16), (200, 30, 30)).save(root / name)
            mem.append({"path": name, "size": 10, "mtime": 1,
                        "dhash": "0" * 16, "phash": "0" * 16})
        fam = {"format": "dupe-analyzer.family", "version": 1,
               "id": fid, "root": str(root), "members": mem,
               "tiers": tiers, "source": source,
               "edges": [{"a": 0, "b": 1, "tier": tiers[0],
                          "mode": "dhash", "distance": 1}]}
        (root / ".dupes" / "families" / f"{fid}.json").write_text(
            json.dumps(fam))
        rows.append({"id": fid, "size": len(members), "tiers": tiers,
                     "first_member": members[0], "authored": False,
                     "source": source, "library_matches": 0})
    (root / ".dupes" / "index.json").write_text(json.dumps(
        {"version": 1, "generated": "x", "families": rows, "stats": {}}))
    ledger = tmp_path / "verdicts.jsonl"
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", root / ".dupes")
    monkeypatch.setattr(dupe_mod, "LEDGER", ledger)
    return root, ledger


@pytest.fixture
def client(env):
    return TestClient(app)


def _rule(client, fid, members):
    r = client.post(f"/api/dupe/families/{fid}/verdict",
                    json={"members": members})
    assert r.status_code == 200, r.text


def _seed(client):
    _rule(client, "fam-aaaaaaaaaaaa",
          {"a.png": "kept", "b.png": "odds", "c.png": "rejected"})
    _rule(client, "fam-bbbbbbbbbbbb", {"d.png": "odds", "e.png": "odds"})
    _rule(client, "fam-cccccccccccc", {"f.png": "kept", "g.png": "melded"})


def _ids(payload):
    return [r["id"] for r in payload["items"]]


# ------------------------------------------------------- verdict filter

def test_verdict_filter_any_member_rule(env, client):
    _seed(client)
    base = "/api/dupe/families?state=committed"
    assert _ids(client.get(base).json()) == [
        "fam-aaaaaaaaaaaa", "fam-bbbbbbbbbbbb", "fam-cccccccccccc"]
    # mixed kept+odds+rejected family matches EACH of its verdicts
    assert _ids(client.get(base + "&verdict=kept").json()) == [
        "fam-aaaaaaaaaaaa", "fam-cccccccccccc"]
    assert _ids(client.get(base + "&verdict=odds").json()) == [
        "fam-aaaaaaaaaaaa", "fam-bbbbbbbbbbbb"]
    assert _ids(client.get(base + "&verdict=rejected").json()) == [
        "fam-aaaaaaaaaaaa"]
    assert _ids(client.get(base + "&verdict=melded").json()) == [
        "fam-cccccccccccc"]


def test_verdict_counts_overlap_and_scope(env, client):
    _seed(client)
    d = client.get("/api/dupe/families?state=committed").json()
    # any-member: buckets overlap (3+... kept2+odds2+rejected1+melded1
    # over 3 families), "all" is the scope size, never the bucket sum
    assert d["verdict_counts"] == {"kept": 2, "rejected": 1, "odds": 2,
                                   "melded": 1, "all": 3}
    # composing with tier: verdict_counts scope includes tier
    d = client.get(
        "/api/dupe/families?state=committed&tier=exact").json()
    assert d["verdict_counts"]["all"] == 1
    assert d["verdict_counts"]["odds"] == 1
    # composing with verdict: tier_counts scope includes verdict
    d = client.get(
        "/api/dupe/families?state=committed&verdict=odds").json()
    assert d["tier_counts"]["exact"] == 1
    assert d["tier_counts"]["regional"] == 1
    assert d["matched"] == 2 and d["counts"]["resolved"] == 2
    # composing with source
    d = client.get("/api/dupe/families?state=committed"
                   "&source=straggler&verdict=kept").json()
    assert _ids(d) == ["fam-cccccccccccc"]
    # row verdict tallies ride the listing (card chips / eligibility)
    row = client.get(base := "/api/dupe/families?state=committed"
                     "&verdict=odds").json()["items"][0]
    assert row["verdict_counts"] == {"kept": 1, "rejected": 1,
                                     "odds": 1, "melded": 0}


def test_verdict_filter_validation(env, client):
    assert client.get(
        "/api/dupe/families?verdict=deferred").status_code == 400
    assert client.get(
        "/api/dupe/families?verdict=nope").status_code == 400


# --------------------------------------------------------- ledger fold

def _ledger(tmp_path, entries):
    p = tmp_path / "ledger.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return p


def test_ledger_paths_release_cancels_only_odds(tmp_path):
    root = tmp_path
    led = _ledger(tmp_path, [
        {"family": "fam-aaaaaaaaaaaa",
         "members": {"a.png": "odds", "b.png": "kept", "c.png": "odds"}},
        # b was kept in one family, odds in another: release must not
        # un-claim the kept ruling
        {"family": "fam-bbbbbbbbbbbb", "members": {"b.png": "odds"}},
        {"family": "fam-aaaaaaaaaaaa", "signal": "release",
         "members": {"a.png": "released", "b.png": "released"}},
    ])
    barred = ds.ledger_barring(led, root)
    assert str((root / "a.png").resolve()) not in barred
    assert barred[str((root / "b.png").resolve())] == {"kept"}
    assert barred[str((root / "c.png").resolve())] == {"odds"}


def test_ledger_paths_release_then_rebar_and_noops(tmp_path):
    led = _ledger(tmp_path, [
        {"family": "f1", "members": {"a.png": "odds",
                                     "b.png": "deferred",
                                     "c.png": "rejected"}},
        {"family": "f1", "signal": "release",
         "members": {"a.png": "released", "c.png": "released"}},
        # a later decision re-bars
        {"family": "f2", "members": {"a.png": "odds"}},
    ])
    barred = ds.ledger_paths(led, tmp_path)
    assert str((tmp_path / "a.png").resolve()) in barred
    assert str((tmp_path / "b.png").resolve()) not in barred
    # rejected is not releasable
    assert str((tmp_path / "c.png").resolve()) in barred


def test_family_state_released_is_not_a_decision():
    v = {"fam-aaaaaaaaaaaa": {"members": {"a.png": "deferred",
                                          "b.png": "released"}}}
    assert dupe_mod._family_state("fam-aaaaaaaaaaaa", v) == "unresolved"
    v = {"fam-aaaaaaaaaaaa": {"members": {"a.png": "released"}}}
    assert dupe_mod._family_state("fam-aaaaaaaaaaaa", v) == "resolved"


# -------------------------------------------------------------- release

def test_bulk_release_all_odds_retires_family(env, client):
    root, ledger = env
    _seed(client)
    r = client.post("/api/dupe/bulk-release",
                    json={"family_ids": ["fam-bbbbbbbbbbbb"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["released"] == ["fam-bbbbbbbbbbbb"] and d["failed"] == []
    assert d["details"]["fam-bbbbbbbbbbbb"]["retired"] is True
    assert d["details"]["fam-bbbbbbbbbbbb"]["members"] == [
        "d.png", "e.png"]
    # file + index row gone; members neither claimed nor barred, so
    # the next scan re-pools them
    assert not (root / ".dupes" / "families"
                / "fam-bbbbbbbbbbbb.json").exists()
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    assert "fam-bbbbbbbbbbbb" not in {f["id"] for f in idx["families"]}
    claimed = ds.family_member_paths(root / ".dupes" / "families", root)
    barred = ds.ledger_paths(ledger, root)
    for name in ("d.png", "e.png"):
        ap = str((root / name).resolve())
        assert ap not in claimed and ap not in barred
    # ledger shape: append-only release entry, history intact
    lines = [json.loads(x) for x in ledger.read_text().splitlines()]
    assert lines[-1]["signal"] == "release"
    assert lines[-1]["members"] == {"d.png": "released",
                                    "e.png": "released"}
    assert any(e.get("members", {}).get("d.png") == "odds"
               for e in lines[:-1])
    # committed listing no longer shows it, odds chip count drops
    d = client.get("/api/dupe/families?state=committed"
                   "&verdict=odds").json()
    assert _ids(d) == ["fam-aaaaaaaaaaaa"]
    assert d["verdict_counts"]["odds"] == 1


def test_release_mixed_family_prunes_and_preserves_verdicts(env, client):
    root, ledger = env
    _seed(client)
    r = client.post("/api/dupe/families/fam-aaaaaaaaaaaa/release")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["retired"] is False and d["remaining"] == 2
    assert d["members"] == ["b.png"]
    fam = json.loads((root / ".dupes" / "families"
                      / "fam-aaaaaaaaaaaa.json").read_text())
    assert [m["path"] for m in fam["members"]] == ["a.png", "c.png"]
    assert fam["released_members"] == ["b.png"]
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    row = next(f for f in idx["families"]
               if f["id"] == "fam-aaaaaaaaaaaa")
    assert row["size"] == 2
    # latest-wins readers keep kept/rejected; b reads released
    detail = client.get("/api/dupe/families/fam-aaaaaaaaaaaa").json()
    assert detail["state"] == "resolved"
    assert detail["verdict"]["a.png"] == "kept"
    assert detail["verdict"]["c.png"] == "rejected"
    assert detail["verdict"]["b.png"] == "released"
    # b re-pools; a/c stay barred
    barred = ds.ledger_paths(ledger, root)
    assert str((root / "b.png").resolve()) not in barred
    assert str((root / "a.png").resolve()) in barred
    # calibrate fold: no longer an odds family, still affirmed-side
    verdicts = cal.load_ledger(ledger)
    outcome = cal.family_outcome(fam, verdicts["fam-aaaaaaaaaaaa"])
    assert not outcome["has_odds"]
    assert not outcome["deferred_unresolved"]


def test_bulk_release_ineligible_reported_not_skipped(env, client):
    _seed(client)
    r = client.post("/api/dupe/bulk-release", json={"family_ids": [
        "fam-cccccccccccc",        # kept/melded: nothing to release
        "fam-dddddddddddd",        # unresolved, no odds
        "fam-000000000000",        # unknown
        "nope",                    # bad id
        "fam-bbbbbbbbbbbb",        # eligible
        "fam-bbbbbbbbbbbb",        # dupe: resolves once
    ]})
    d = r.json()
    assert d["released"] == ["fam-bbbbbbbbbbbb"]
    reasons = {f["id"]: f["reason"] for f in d["failed"]}
    assert reasons["fam-cccccccccccc"] == \
        "no odds-ruled members to release"
    assert reasons["fam-dddddddddddd"] == \
        "no odds-ruled members to release"
    assert reasons["fam-000000000000"] == "unknown family"
    assert reasons["nope"] == "bad family id"
    assert client.post("/api/dupe/bulk-release",
                       json={"family_ids": []}).status_code == 400
    assert client.post(
        "/api/dupe/bulk-release",
        json={"family_ids": ["fam-aaaaaaaaaaaa"] * 201}
    ).status_code == 400


def test_single_release_conflicts(env, client):
    _seed(client)
    assert client.post(
        "/api/dupe/families/fam-cccccccccccc/release").status_code == 409
    assert client.post(
        "/api/dupe/families/fam-000000000000/release").status_code == 404


def test_bulk_reopen(env, client):
    _seed(client)
    r = client.post("/api/dupe/bulk-reopen", json={"family_ids": [
        "fam-aaaaaaaaaaaa", "fam-dddddddddddd", "fam-000000000000"]})
    d = r.json()
    assert d["reopened"] == ["fam-aaaaaaaaaaaa"]
    assert {f["id"]: f["reason"] for f in d["failed"]} == {
        "fam-dddddddddddd": "family is not committed",
        "fam-000000000000": "unknown family"}
    detail = client.get("/api/dupe/families/fam-aaaaaaaaaaaa").json()
    assert detail["state"] == "unresolved" and detail["reopened"]
    assert detail["prior_verdicts"]["b.png"] == "odds"
    assert client.post("/api/dupe/bulk-reopen",
                       json={"family_ids": []}).status_code == 400
