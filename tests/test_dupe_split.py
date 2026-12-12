"""Dupe split mode (2026-12-12) — break a large chained family into
true families in one pass.

Suggest = connected components over stored edges passing the
attachment bound (exact/near-identical tier, dhash Δ<=4, style
r>=0.85, manual edges); weak formation edges never suggest. Commit
materialises each group >=2 as its own family, remainder stays
(shrunk in place) or releases to the pool, ledger signal "split" on
every side, calibrate-safe.
"""

import json
from pathlib import Path

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend import cluster_engine as ce
from backend import dupe_calibrate as cal
from backend import dupe_scan as ds
from backend.main import app
from backend.routers import dupe as dupe_mod

FID = "fam-aaaaaaaaaaaa"
NAMES = ["a1.png", "a2.png", "b1.png", "b2.png",
         "c1.png", "c2.png", "x.png", "y.png"]
# subgroups: a (near-identical), b (style r=0.9), c (dhash Δ3);
# x/y chained in by weak style edges only — never suggested.
EDGES = [
    {"a": 0, "b": 1, "tier": "near-identical", "mode": "dhash",
     "distance": 2},
    {"a": 2, "b": 3, "tier": "style", "mode": "style", "distance": 0.9},
    {"a": 4, "b": 5, "tier": "regional", "mode": "dhash", "distance": 3},
    {"a": 1, "b": 6, "tier": "style", "mode": "style", "distance": 0.75},
    {"a": 3, "b": 7, "tier": "style", "mode": "style", "distance": 0.72},
    {"a": 6, "b": 7, "tier": "regional", "mode": "phash", "distance": 8},
]


def _img(path: Path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), color).save(path)


def _member(root, name):
    h = ce.hash_file_v2(root / name)
    return {"path": name, "abs_path": str((root / name).resolve()),
            "size": (root / name).stat().st_size, "mtime": 1,
            "dhash": ds.hex64(h["dhash"]), "phash": ds.hex64(h["phash"]),
            "phash63": ds.hex64(int(h["phash63"])), "root": "dupe"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "dupe"
    (root / ".dupes" / "families").mkdir(parents=True)
    for i, n in enumerate(NAMES):
        _img(root / n, (30 + i * 25, 60, 200 - i * 20))
    fam = {"format": "dupe-analyzer.family", "version": 1, "id": FID,
           "root": str(root), "source": "cluster-engine-v2",
           "tiers": ["near-identical", "regional", "style"],
           "members": [_member(root, n) for n in NAMES],
           "edges": EDGES}
    (root / ".dupes" / "families" / f"{FID}.json").write_text(
        json.dumps(fam))
    rows = [{"id": FID, "size": len(NAMES),
             "tiers": fam["tiers"], "first_member": NAMES[0],
             "authored": False, "source": "cluster-engine-v2",
             "library_matches": 0}]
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


def _ledger(ledger):
    if not ledger.exists():
        return []
    return [json.loads(l) for l in ledger.read_text().splitlines() if l]


def _index(root):
    return json.loads((root / ".dupes" / "index.json").read_text())


def _fam(root, fid):
    return json.loads(
        (root / ".dupes" / "families" / f"{fid}.json").read_text())


# ---------------------------------------------------------------- suggest

def test_suggest_components_at_attach_bound(env, client):
    d = client.get(f"/api/dupe/families/{FID}/split-suggest").json()
    assert d["groups"] == [["a1.png", "a2.png"], ["b1.png", "b2.png"],
                           ["c1.png", "c2.png"]]
    assert d["unassigned"] == ["x.png", "y.png"]   # weak edges never suggest
    assert d["rule"]["dhash_max"] == ce.ATTACH_DHASH_MAX
    assert d["rule"]["style_min"] == ce.ATTACH_STYLE_MIN


def test_suggest_edge_rule_pins():
    q = dupe_mod._split_edge_qualifies
    assert q({"tier": "exact", "mode": "exact", "distance": 0})
    assert q({"tier": "pixel-identical"})
    assert q({"tier": "near-identical", "mode": "phash", "distance": 9})
    assert q({"tier": "regional", "mode": "dhash", "distance": 4})
    assert not q({"tier": "regional", "mode": "dhash", "distance": 5})
    assert q({"tier": "style", "mode": "style", "distance": 0.85})
    assert not q({"tier": "style", "mode": "style", "distance": 0.84})
    # phash63 arm does not exist in the attachment bound
    assert not q({"tier": "regional", "mode": "phash", "distance": 3})
    assert q({"tier": "manual", "mode": "manual", "distance": None})
    assert not q({"tier": "related", "mode": "dhash", "distance": 1})
    assert not q({"tier": "regional"})            # legacy, unverifiable
    assert not q({"tier": "style", "mode": "style"})  # no distance


# ---------------------------------------------------------------- commit

def test_split_stay_materialises_groups_and_shrinks_original(env, client):
    root, ledger = env
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a2.png", "a1.png"], ["b1.png", "b2.png"],
                   ["c1.png", "c2.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["new_families"]) == 3
    assert d["remainder"] == {"mode": "stay",
                              "members": ["x.png", "y.png"],
                              "remaining": 2, "dissolved": False,
                              "retired": False}
    # original shrunk in place, same id, weak edge carried
    orig = _fam(root, FID)
    assert [m["path"] for m in orig["members"]] == ["x.png", "y.png"]
    assert orig["split_members"] == sorted(NAMES[:6])
    # new families: members in family order, internal edges, source
    for nf in d["new_families"]:
        fam = _fam(root, nf["id"])
        assert fam["source"] == "split"
        assert fam["split"]["from_family"] == FID
        assert [m["path"] for m in fam["members"]] == nf["members"]
        assert fam["edges"], "stored-edges invariant"
    assert d["new_families"][0]["members"] == ["a1.png", "a2.png"]
    # index: original + 3 new rows
    assert {row["id"] for row in _index(root)["families"]} == \
        {FID} | {nf["id"] for nf in d["new_families"]}
    # ledger: split signal every side; groups kept, remainder unresolved
    entries = _ledger(ledger)
    assert all(e["signal"] == "split" for e in entries)
    by_fam = {e["family"]: e for e in entries}
    assert by_fam[FID]["members"] == {}
    assert by_fam[FID]["split"]["remainder"] == "stay"
    for nf in d["new_families"]:
        assert set(by_fam[nf["id"]]["members"].values()) == {"kept"}
        assert dupe_mod._family_state(nf["id"]) == "resolved"
    assert dupe_mod._family_state(FID) == "unresolved"


def test_split_release_remainder_and_queue_landing(env, client):
    root, ledger = env
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"]],
        "remainder": "release", "landing": "queue"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["remainder"]["retired"] is True
    assert d["remainder"]["members"] == NAMES[2:]
    assert not (root / ".dupes" / "families" / f"{FID}.json").exists()
    assert [row["id"] for row in _index(root)["families"]] == \
        [d["new_families"][0]["id"]]
    # queue landing: empty map, back in the unresolved queue
    assert dupe_mod._family_state(d["new_families"][0]["id"]) == \
        "unresolved"
    orig_entry = [e for e in _ledger(ledger) if e["family"] == FID][-1]
    assert orig_entry["split"]["released"] == NAMES[2:]


def test_split_one_member_remainder_dissolves(env, client):
    root, ledger = env
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"], ["b1.png", "b2.png"],
                   ["c1.png", "c2.png", "x.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["remainder"]["dissolved"] is True
    assert d["remainder"]["members"] == ["y.png"]
    assert not (root / ".dupes" / "families" / f"{FID}.json").exists()
    orig_entry = [e for e in _ledger(ledger) if e["family"] == FID][-1]
    assert orig_entry["dissolved"] is True
    assert orig_entry["members"] == {}     # y.png not barred, re-pools


def test_split_all_grouped_retires_original(env, client):
    root, _ = env
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"], ["b1.png", "b2.png"],
                   ["c1.png", "c2.png"], ["x.png", "y.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["remainder"]["retired"] is True
    assert d["remainder"]["dissolved"] is False
    assert not (root / ".dupes" / "families" / f"{FID}.json").exists()


def test_split_singleton_group_treated_unassigned(env, client):
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"], ["x.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["singletons_unassigned"] == ["x.png"]
    assert "x.png" in d["remainder"]["members"]


def test_split_disconnected_group_gets_synthesised_edge(env, client):
    root, _ = env
    # a1 + b1 share no stored edge — connectivity edge synthesised
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "b1.png", "c1.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    fam = _fam(root, r.json()["new_families"][0]["id"])
    synth = [e for e in fam["edges"] if e.get("signal") == "split"]
    assert synth and all(e["mode"] == "manual" for e in synth)
    # every member has an edge; calibrate excludes synthesised edges
    covered = {e["a"] for e in fam["edges"]} | {e["b"] for e in fam["edges"]}
    assert covered == {0, 1, 2}
    assert all(cal.edge_channel_bucket(e) is None for e in synth)


def test_split_committed_preserves_remainder_verdict_and_releases_odds(
        env, client):
    root, ledger = env
    verdict = {n: "kept" for n in NAMES}
    verdict["a2.png"] = "odds"
    r = client.post(f"/api/dupe/families/{FID}/verdict",
                    json={"members": verdict})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["released_odds"] == ["a2.png"]
    entries = _ledger(ledger)
    # release recorded before the split landing (barring fold order)
    rel_idx = next(i for i, e in enumerate(entries)
                   if e.get("signal") == "release")
    land_idx = next(i for i, e in enumerate(entries)
                    if e["family"] == d["new_families"][0]["id"])
    assert rel_idx < land_idx
    # remainder keeps its kept ruling, still resolved
    assert dupe_mod._family_state(FID) == "resolved"
    latest = dupe_mod._verdicts()[FID]["members"]
    assert set(latest) == set(NAMES[2:])
    assert set(latest.values()) == {"kept"}


# ---------------------------------------------------------------- atomicity

def test_split_validation_is_atomic(env, client):
    root, ledger = env
    before = (root / ".dupes" / "families" / f"{FID}.json").read_text()
    for body in (
        {"groups": [["a1.png", "a2.png"], ["a2.png", "b1.png"]]},
        {"groups": [["a1.png", "nope.png"]]},
        {"groups": [["a1.png"]]},
        {"groups": []},
        {"groups": [NAMES]},                       # not a split
        {"groups": [["a1.png", "a2.png"]], "remainder": "bogus"},
        {"groups": [["a1.png", "a2.png"]], "landing": "bogus"},
    ):
        r = client.post(f"/api/dupe/families/{FID}/split", json=body)
        assert r.status_code == 400, (body, r.text)
    assert _ledger(ledger) == []
    assert (root / ".dupes" / "families" / f"{FID}.json").read_text() == \
        before
    assert len(_index(root)["families"]) == 1


def test_split_proposal_and_unknown_excluded(env, client):
    root, _ = env
    fam = _fam(root, FID)
    fam["proposed_merge"] = {"family_id": "fam-bbbbbbbbbbbb",
                             "distance": 3}
    (root / ".dupes" / "families" / f"{FID}.json").write_text(
        json.dumps(fam))
    r = client.post(f"/api/dupe/families/{FID}/split",
                    json={"groups": [["a1.png", "a2.png"]]})
    assert r.status_code == 409
    r = client.get(f"/api/dupe/families/{FID}/split-suggest")
    assert r.status_code == 409
    r = client.post("/api/dupe/families/fam-ffffffffffff/split",
                    json={"groups": [["a1.png", "a2.png"]]})
    assert r.status_code == 404


def test_split_exact_family_collision_409(env, client):
    root, _ = env
    # pre-existing family over exactly the a-pair's member set
    abs_paths = [str((root / n).resolve()) for n in ("a1.png", "a2.png")]
    clash = ce._family_id(abs_paths)
    fam = {"format": "dupe-analyzer.family", "version": 1, "id": clash,
           "root": str(root), "source": "split", "tiers": ["manual"],
           "members": [_member(root, n) for n in ("a1.png", "a2.png")],
           "edges": []}
    (root / ".dupes" / "families" / f"{clash}.json").write_text(
        json.dumps(fam))
    r = client.post(f"/api/dupe/families/{FID}/split",
                    json={"groups": [["a1.png", "a2.png"]]})
    assert r.status_code == 409


# ---------------------------------------------------------------- calibrate

def test_calibrate_folds_split_entries(env, client):
    root, ledger = env
    r = client.post(f"/api/dupe/families/{FID}/split", json={
        "groups": [["a1.png", "a2.png"], ["b1.png", "b2.png"]],
        "remainder": "stay", "landing": "kept"})
    assert r.status_code == 200, r.text
    # every signal shape in one ledger (invariant 7)
    with ledger.open("a") as fh:
        for e in (
            {"ts": "t", "family": "fam-111111111111", "members": {},
             "death_row_dismissed": True, "signal": "ghost"},
            {"ts": "t", "family": "fam-222222222222", "members": {},
             "dissolved": True, "signal": "dissolved"},
            {"ts": "t", "family": "fam-333333333333", "members": {},
             "signal": "reformed"},
            {"ts": "t", "family": "fam-444444444444",
             "members": {"z.png": "odds"}},
            {"ts": "t", "family": "fam-444444444444",
             "members": {"z.png": "released"}, "signal": "release"},
            {"ts": "t", "family": "fam-555555555555",
             "members": {"q.png": "kept"}, "signal": "manual-link"},
        ):
            fh.write(json.dumps(e) + "\n")
    verdicts = cal.load_ledger(ledger)
    fams, unreadable = cal.load_families(root / ".dupes" / "families")
    assert unreadable == 0
    report = cal.build_report(fams, verdicts)
    assert report["families"] == 3        # remainder + 2 split groups
    # split groups landed kept -> affirmed outcomes, no Odds
    for nf in r.json()["new_families"]:
        outcome = cal.family_outcome(
            next(f for f in fams if f["id"] == nf["id"]),
            verdicts[nf["id"]])
        assert outcome["fully_affirmed"] is True
        assert outcome["has_odds"] is False
    # router fold agrees with calibrate fold on the split families
    router_verdicts = dupe_mod._verdicts()
    for nf in r.json()["new_families"]:
        assert router_verdicts[nf["id"]]["members"] == \
            verdicts[nf["id"]]["members"]


# ------------------------------------------------- atomic write-phase

def test_split_failure_rolls_back_no_partial_state(env, client, monkeypatch):
    """PR #71 review: a failure after the family-file stage but before
    index/ledger leaves NO partial state — no new family files visible,
    original untouched, index and ledger unchanged, no temp litter."""
    root, ledger = env
    ledger_before = ledger.read_bytes() if ledger.exists() else None
    index_before = _index(root)
    fam_before = (root / ".dupes" / "families" / f"{FID}.json").read_bytes()

    def _boom(*a, **k):
        raise RuntimeError("simulated index-write failure")
    monkeypatch.setattr(ce, "_write_index", _boom)

    with pytest.raises(RuntimeError):
        client.post(f"/api/dupe/families/{FID}/split", json={
            "groups": [["a1.png", "a2.png"], ["b1.png", "b2.png"]],
            "remainder": "stay", "landing": "kept"})

    famdir = root / ".dupes" / "families"
    # no new family files, no temp litter
    assert sorted(p.name for p in famdir.iterdir()) == [f"{FID}.json"]
    assert not list(famdir.glob("*.tmp*"))
    # original family + index byte-identical
    assert (root / ".dupes" / "families" / f"{FID}.json").read_bytes() \
        == fam_before
    assert _index(root) == index_before
    # ledger untouched
    if ledger_before is None:
        assert not ledger.exists()
    else:
        assert ledger.read_bytes() == ledger_before


def test_split_failure_release_mode_rolls_back_original(env, client,
                                                        monkeypatch):
    """Retire path: a mid-commit failure restores the retired original
    family file byte-for-byte."""
    root, ledger = env
    fam_before = (root / ".dupes" / "families" / f"{FID}.json").read_bytes()
    monkeypatch.setattr(ce, "_write_index",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        client.post(f"/api/dupe/families/{FID}/split", json={
            "groups": [["a1.png", "a2.png"]],
            "remainder": "release", "landing": "queue"})
    assert (root / ".dupes" / "families" / f"{FID}.json").read_bytes() \
        == fam_before
    famdir = root / ".dupes" / "families"
    assert sorted(p.name for p in famdir.iterdir()) == [f"{FID}.json"]
