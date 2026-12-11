"""Deletion reconciliation tests (issue #66 Phase A, 2026-12-11).

Seed families on tmp trees, delete files out from under them:
all-dead -> ghost tombstone; partial-dead -> members dropped, live
family intact; 2->1 -> dissolved, survivor re-pools; rejected/odds/
kept members deleted then re-created do NOT re-pool (absolute paths
included — the old ledger_paths hole); returned files re-pool fresh
and a re-formed tombstoned id is cleared, never revived; a missing
member root skips reconciliation whole (drive offline must never
mass-tombstone); explicit pending-confirm delete reconciles
immediately. No placeholders, no revival (Alexander's direction).
"""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend import cluster_engine as ce
from backend import dupe_calibrate as cal
from backend import dupe_scan as ds
from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import pending as pending_mod


def _img(seed: int, size: int = 96) -> Image.Image:
    a = np.random.default_rng(seed).random((8, 8)) * 255
    return Image.fromarray(a.astype(np.uint8)).resize(
        (size, size), Image.BICUBIC).convert("RGB")


def _save(img, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "dupe"
    gather = tmp_path / "gather"
    data = root / ".dupes"
    (data / "families").mkdir(parents=True)
    gather.mkdir(parents=True)
    (data / "index.json").write_text(json.dumps(
        {"version": 1, "generated": "old", "families": [], "stats": {}}))
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text("")
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", data)
    monkeypatch.setattr(dupe_mod, "LEDGER", ledger)
    monkeypatch.setattr(dupe_mod, "DUPE_MEMBER_ROOTS", [root, gather])
    monkeypatch.setattr(dupe_mod, "_kick_provenance_refresh", lambda: None)
    monkeypatch.setattr(dupe_mod, "_library_lookup", lambda: {})
    return {"root": root, "gather": gather, "data": data,
            "ledger": ledger, "tmp": tmp_path}


def _member(path, **kw):
    return {"path": path, "size": 10, "mtime": 1,
            "dhash": "0" * 16, "phash": "0" * 16, **kw}


def _write_family(env, fid, members, edges=None, tiers=None, **extra):
    fam = {"format": "dupe-analyzer.family", "version": 1, "id": fid,
           "created": "2026-12-11T00:00:00-08:00", "root": str(env["root"]),
           "authored": False, "source": "cluster-engine-v2",
           "library_matches": sum(1 for m in members
                                  if m.get("library_match")),
           "tiers": tiers if tiers is not None else ["exact"],
           "members": members, "edges": edges or [], **extra}
    (env["data"] / "families" / f"{fid}.json").write_text(json.dumps(fam))
    idx = json.loads((env["data"] / "index.json").read_text())
    row = {"id": fid, "size": len(members), "tiers": fam["tiers"],
           "first_member": members[0]["path"] if members else "",
           "authored": False, "source": "cluster-engine-v2",
           "library_matches": fam["library_matches"]}
    if extra.get("proposed_merge"):
        row["proposed_merge"] = {
            "family_id": extra["proposed_merge"]["family_id"],
            "distance": extra["proposed_merge"].get("distance", 0)}
    idx["families"] = [r for r in idx["families"] if r["id"] != fid] + [row]
    (env["data"] / "index.json").write_text(json.dumps(idx))
    return fam


def _ledger(env):
    return [json.loads(l) for l in env["ledger"].read_text().splitlines()
            if l.strip()]


def _index_ids(env):
    idx = json.loads((env["data"] / "index.json").read_text())
    return [r["id"] for r in idx["families"]]


def _family(env, fid):
    p = env["data"] / "families" / f"{fid}.json"
    return json.loads(p.read_text()) if p.exists() else None


# --------------------------------------------------------------- ghost

def test_all_dead_ghost_tombstone_and_idempotent(env):
    _write_family(env, "fam-ghost0000001",
                  [_member("gone-a.png"), _member("gone-b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 1 and out["dead_members"] == 2
    assert _family(env, "fam-ghost0000001") is None
    assert "fam-ghost0000001" not in _index_ids(env)
    entries = _ledger(env)
    assert len(entries) == 1
    e = entries[0]
    assert e["family"] == "fam-ghost0000001"
    assert e["death_row_dismissed"] is True and e["signal"] == "ghost"
    assert "members" not in e
    assert dupe_mod._family_state("fam-ghost0000001") == "resolved"
    # idempotent: unchanged disk writes no new entries
    out2 = dupe_mod._reconcile_deletions()
    assert out2["ghost"] == 0 and len(_ledger(env)) == 1


def test_partial_dead_prunes_members_family_intact(env):
    for name in ("a.png", "b.png"):
        _save(_img(1), env["root"] / name)
    _write_family(env, "fam-prune000001",
                  [_member("a.png", library_match={"path": "lib/a.png"}),
                   _member("gone.png",
                           library_match={"path": "lib/gone.png"}),
                   _member("b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0},
                         {"a": 0, "b": 2, "tier": "near-identical",
                          "distance": 2}])
    out = dupe_mod._reconcile_deletions()
    assert out["pruned"] == 1 and out["ghost"] == 0
    fam = _family(env, "fam-prune000001")
    assert [m["path"] for m in fam["members"]] == ["a.png", "b.png"]
    assert fam["edges"] == [{"a": 0, "b": 1, "tier": "near-identical",
                             "distance": 2}]
    assert fam["tiers"] == ["near-identical"]
    assert fam["library_matches"] == 1          # chip count recomputed
    assert fam["pruned_members"] == ["gone.png"]
    idx = json.loads((env["data"] / "index.json").read_text())
    row = idx["families"][0]
    assert row["size"] == 2 and row["tiers"] == ["near-identical"]
    assert _ledger(env) == []                   # prune is not a verdict
    assert dupe_mod._family_state("fam-prune000001") == "unresolved"


def test_two_to_one_dissolves_survivor_repools(env):
    _save(_img(7), env["root"] / "survivor.png")
    _save(_img(7), env["root"] / "twin.png")    # identical: will pair
    _write_family(env, "fam-dissolve001",
                  [_member("survivor.png"), _member("gone.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    out = dupe_mod._reconcile_deletions()
    assert out["dissolved"] == 1
    assert _family(env, "fam-dissolve001") is None
    entries = _ledger(env)
    assert len(entries) == 1
    assert entries[0]["dissolved"] is True
    assert entries[0]["signal"] == "dissolved"
    assert "members" not in entries[0]          # survivor stays un-barred
    # survivor re-pools in the following scan and pairs with its twin
    skip = ds.ledger_paths(env["ledger"], env["root"])
    assert str((env["root"] / "survivor.png").resolve()) not in skip
    ce.scan_incremental(
        [{"label": "dupe", "root": str(env["root"]),
          "exclude_dirs": {".dupes"}}],
        env["root"], env["data"], skip_paths=skip)
    fams = [json.loads(p.read_text())
            for p in (env["data"] / "families").glob("fam-*.json")]
    assert len(fams) == 1
    assert sorted(m["path"] for m in fams[0]["members"]) == \
        ["survivor.png", "twin.png"]


# ------------------------------------------------- root-absence guard

def test_missing_root_skips_then_present_root_reconciles(env):
    # members under the gather root; root removed (drive offline)
    gone = env["gather"] / "x.png"
    _write_family(env, "fam-gather00001",
                  [_member(str(gone)), _member(str(env["gather"] / "y.png"))],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    env["gather"].rmdir()
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 0 and out["skipped_root_absent"] == 1
    assert _family(env, "fam-gather00001") is not None
    assert _ledger(env) == []
    # root present again, files still gone: now absence is deletion
    env["gather"].mkdir()
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 1
    assert _family(env, "fam-gather00001") is None


# ------------------------------------------------------- re-pool barring

def test_ledger_paths_bars_decisions_not_deferred(env):
    abs_member = str(env["gather"] / "ruled.png")
    env["ledger"].write_text("\n".join(json.dumps(e) for e in [
        {"ts": "t", "family": "fam-1",
         "members": {abs_member: "rejected", "rel-kept.png": "kept",
                     "rel-odds.png": "odds", "rel-def.png": "deferred"}},
    ]) + "\n")
    skip = ds.ledger_paths(env["ledger"], env["root"])
    assert str(Path(abs_member).resolve()) in skip     # absolute hole fixed
    assert str((env["root"] / "rel-kept.png").resolve()) in skip
    assert str((env["root"] / "rel-odds.png").resolve()) in skip
    assert str((env["root"] / "rel-def.png").resolve()) not in skip


@pytest.mark.parametrize("verdict", ["rejected", "odds", "kept"])
def test_ruled_member_deleted_recreated_never_repools(env, verdict):
    # gather member ruled, deleted, re-created identical + a twin:
    # barring is about the ruling and survives deletion/re-creation
    ruled = env["gather"] / "ruled.png"
    _save(_img(11), ruled)
    _save(_img(11), env["gather"] / "twin.png")
    env["ledger"].write_text(json.dumps(
        {"ts": "t", "family": "fam-old",
         "members": {str(ruled): verdict}}) + "\n")
    ruled.unlink()
    _save(_img(11), ruled)                       # re-created
    skip = ds.ledger_paths(env["ledger"], env["root"])
    ce.scan_incremental(
        [{"label": "gather", "root": str(env["gather"])}],
        env["root"], env["data"], skip_paths=skip)
    fams = [json.loads(p.read_text())
            for p in (env["data"] / "families").glob("fam-*.json")]
    pooled = [m["path"] for f in fams for m in f["members"]]
    assert str(ruled) not in pooled


def test_returned_files_repool_fresh_reformed_cleared(env):
    # ghost family, files return, same membership re-forms on the
    # tombstoned deterministic id -> cleared as reformed, judgeable
    _save(_img(13), env["root"] / "a.png")
    _save(_img(13), env["root"] / "b.png")
    fid = ce._family_id([str((env["root"] / "a.png").resolve()),
                         str((env["root"] / "b.png").resolve())])
    (env["root"] / "a.png").unlink()
    (env["root"] / "b.png").unlink()
    _write_family(env, fid, [_member("a.png"), _member("b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    assert dupe_mod._reconcile_deletions()["ghost"] == 1
    # files moved back; scan re-forms the same family id
    _save(_img(13), env["root"] / "a.png")
    _save(_img(13), env["root"] / "b.png")
    skip = ds.ledger_paths(env["ledger"], env["root"])
    ce.scan_incremental(
        [{"label": "dupe", "root": str(env["root"]),
          "exclude_dirs": {".dupes"}}],
        env["root"], env["data"], skip_paths=skip)
    assert _family(env, fid) is not None
    # stillborn until cleared: tombstone resolves it
    assert dupe_mod._family_state(fid) == "resolved"
    assert dupe_mod._clear_reformed_tombstones() == 1
    assert dupe_mod._family_state(fid) == "unresolved"
    signals = [e.get("signal") for e in _ledger(env)]
    assert signals == ["ghost", "reformed"]
    # clearing is idempotent
    assert dupe_mod._clear_reformed_tombstones() == 0


# ------------------------------------------- protected shapes / library

def test_resolved_family_files_vanish_untouched(env):
    _write_family(env, "fam-resolved001",
                  [_member("gone-a.png"), _member("gone-b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    env["ledger"].write_text(json.dumps(
        {"ts": "t", "family": "fam-resolved001",
         "members": {"gone-a.png": "kept", "gone-b.png": "rejected"}})
        + "\n")
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 0 and out["dissolved"] == 0
    assert _family(env, "fam-resolved001") is not None   # history stands
    assert len(_ledger(env)) == 1                        # no new entry


def test_born_singletons_and_proposals(env):
    _save(_img(3), env["root"] / "solo.png")
    _save(_img(4), env["root"] / "prop.png")
    _write_family(env, "fam-solo0000001", [_member("solo.png")],
                  tiers=["regional"])
    _write_family(env, "fam-target00001",
                  [_member("gone-a.png"), _member("gone-b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    _write_family(env, "fam-prop0000001", [_member("prop.png")],
                  tiers=["regional"],
                  proposed_merge={"family_id": "fam-target00001",
                                  "distance": 1, "matched_member": "gone-a.png",
                                  "new_member": "prop.png"})
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 1                       # the target
    assert out["dissolved"] == 0                   # singletons survive
    assert _family(env, "fam-solo0000001") is not None
    prop = _family(env, "fam-prop0000001")
    assert prop is not None
    assert "proposed_merge" not in prop            # dangling link stripped
    assert out["dangling_stripped"] == 1
    idx = json.loads((env["data"] / "index.json").read_text())
    row = next(r for r in idx["families"] if r["id"] == "fam-prop0000001")
    assert "proposed_merge" not in row


def test_library_members_dissolve_not_ghost(env, monkeypatch):
    monkeypatch.setattr(dupe_mod, "_library_lookup",
                        lambda: {"promoted.png": {"path": "lib/promoted.png"}})
    _save(_img(5), env["root"] / "live.png")
    _write_family(env, "fam-lib00000001",
                  [_member("promoted.png"), _member("live.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    _write_family(env, "fam-lib00000002",
                  [_member("promoted.png"), _member("also-gone.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    # also-gone is deleted, promoted is in library: not all-deleted,
    # zero live -> dissolved (promoted), never ghost
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 0 and out["dissolved"] == 2
    assert _family(env, "fam-lib00000001") is None
    assert _family(env, "fam-lib00000002") is None


# ------------------------------------------------------- bystanders

def test_fingerprint_cache_rows_pruned(env):
    store = ds.HashStore(env["data"] / "cache.db")
    store.put("dupe:gone.png", 10, 1, 123, 456)
    store.put("dupe:kept.png", 10, 1, 123, 456)
    store.commit(); store.close()
    store2 = ce.StoreV2(env["data"] / "cache.db")
    store2.put("dupe:gone.png", 10, 1,
               {"dhash": 1, "phash": 2, "phash63": ce.Phash63(3),
                "coarse": np.zeros(ce.COARSE_DIM, np.float32)})
    store2.commit(); store2.close()
    _write_family(env, "fam-cache000001",
                  [_member("gone.png", root="dupe"),
                   _member("gone2.png", root="dupe")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    out = dupe_mod._reconcile_deletions()
    assert out["ghost"] == 1 and out["cache_rows_pruned"] == 2
    store = ds.HashStore(env["data"] / "cache.db")
    assert store.get("dupe:gone.png", 10, 1) is None
    assert store.get("dupe:kept.png", 10, 1) is not None
    store.close()


def test_calibrate_ghost_tombstone_retired_not_deferred(env):
    _write_family(env, "fam-cal00000001",
                  [_member("gone-a.png"), _member("gone-b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    dupe_mod._reconcile_deletions()
    verdicts = cal.load_ledger(env["ledger"])
    fam = {"id": "fam-cal00000001",
           "members": [{"path": "gone-a.png"}, {"path": "gone-b.png"}]}
    outcome = cal.family_outcome(fam, verdicts.get("fam-cal00000001"))
    assert outcome["deferred_unresolved"] is False
    assert outcome["has_entry"] is True


# ------------------------------------------------ explicit delete path

def test_pending_confirm_reconciles_immediately(env, monkeypatch):
    _save(_img(17), env["root"] / "a.png")
    _save(_img(17), env["root"] / "b.png")
    _write_family(env, "fam-explicit001",
                  [_member("a.png"), _member("b.png")],
                  edges=[{"a": 0, "b": 1, "tier": "exact", "distance": 0}])
    manifest = env["tmp"] / "pending.json"
    monkeypatch.setattr(pending_mod, "MANIFEST", manifest)
    monkeypatch.setattr(pending_mod, "AUDIT", env["tmp"] / "audit.jsonl")
    client = TestClient(app)
    # mark both members through the dupe send-pending-shaped manifest:
    # entries are dupe-relative, confirm resolves via the dupe jail
    manifest.write_text(json.dumps({"a.png": "t", "b.png": "t"}))
    r = client.post("/api/pending/confirm", json={}).json()
    assert r["deleted"] == 2
    assert r["reconciled"]["ghost"] == 1
    assert _family(env, "fam-explicit001") is None
    assert _ledger(env)[0]["signal"] == "ghost"
