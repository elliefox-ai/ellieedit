"""Between-families hang fixes (2026-12-12).

_index/_verdicts/_history used to re-read + re-parse their whole file
on every call; at 3.2k families / thousands of ledger entries one
Commit & next paid the ledger parse ~4x and the index parse ~3x.
Now mtime+size-keyed caches, append cache-priming, and a detail path
that no longer re-parses the ledger for the note, rebuilds every
death row for one membership test, or stats each member twice.
These tests pin cache CORRECTNESS (invalidation, priming, shared-
object safety), not timing.
"""

import json
from pathlib import Path

import pytest

from backend.routers import dupe as dupe_mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "dupe"
    data = root / ".dupes"
    (data / "families").mkdir(parents=True)
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text("")
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", data)
    monkeypatch.setattr(dupe_mod, "LEDGER", ledger)
    monkeypatch.setattr(dupe_mod, "DUPE_MEMBER_ROOTS", [root])
    monkeypatch.setattr(dupe_mod, "_library_lookup", lambda: {})
    # caches are module-global; each test starts cold
    monkeypatch.setattr(dupe_mod, "_index_cache", None)
    monkeypatch.setattr(dupe_mod, "_verdicts_cache", None)
    monkeypatch.setattr(dupe_mod, "_history_cache", None)
    return {"root": root, "data": data, "ledger": ledger}


def _family(env, fid, members=("a.png", "b.png")):
    for m in members:
        p = env["root"] / m
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG" + b"x" * 64)
    fam = {"id": fid, "members": [{"path": m} for m in members],
           "edges": []}
    (env["data"] / "families" / f"{fid}.json").write_text(json.dumps(fam))
    return fam


def _index(env, fids):
    (env["data"] / "index.json").write_text(json.dumps(
        {"version": 1, "generated": "t", "stats": {},
         "families": [{"id": f, "size": 2, "tiers": ["style"],
                       "first_member": "a.png"} for f in fids]}))


def _ledger(env, entries):
    with env["ledger"].open("a") as fh:
        for e in entries:
            fh.write(json.dumps(e) + "\n")


FID = "fam-aaaaaaaaaaaa"
FID2 = "fam-bbbbbbbbbbbb"


def test_verdicts_cache_invalidates_on_external_append(env):
    _ledger(env, [{"family": FID, "members": {"a.png": "kept"}}])
    assert dupe_mod._verdicts()[FID]["members"] == {"a.png": "kept"}
    _ledger(env, [{"family": FID, "members": {"a.png": "rejected"}}])
    assert dupe_mod._verdicts()[FID]["members"] == {"a.png": "rejected"}


def test_history_cache_invalidates_on_external_append(env):
    _ledger(env, [{"family": FID, "members": {}}])
    assert len(dupe_mod._history()[FID]) == 1
    _ledger(env, [{"family": FID, "members": {}}])
    assert len(dupe_mod._history()[FID]) == 2


def test_index_cache_invalidates_on_rewrite(env):
    _index(env, [FID])
    assert [f["id"] for f in dupe_mod._index()["families"]] == [FID]
    _index(env, [FID, FID2])
    assert [f["id"] for f in dupe_mod._index()["families"]] == [FID, FID2]


def test_append_ledger_primes_caches(env):
    _ledger(env, [{"family": FID, "members": {"a.png": "kept"}}])
    dupe_mod._verdicts(); dupe_mod._history()      # warm both caches
    dupe_mod._append_ledger(
        [{"family": FID, "members": {"a.png": "rejected"}, "note": "n"}])
    # primed: correct without re-parse (cache key matches the file)
    assert dupe_mod._verdicts()[FID]["members"] == {"a.png": "rejected"}
    assert len(dupe_mod._history()[FID]) == 2
    assert dupe_mod._verdicts_cache[0] == dupe_mod._file_key(env["ledger"])
    assert dupe_mod._history_cache[0] == dupe_mod._file_key(env["ledger"])


def test_append_ledger_tombstone_merge_matches_parse(env):
    _ledger(env, [{"family": FID, "members": {"a.png": "rejected"}}])
    dupe_mod._verdicts()
    dupe_mod._append_ledger([{"family": FID, "death_row_dismissed": True,
                              "signal": "ghost"}])
    v = dupe_mod._verdicts()[FID]
    assert v["members"] == {"a.png": "rejected"}   # verdict survives
    assert v["death_row_dismissed"] is True
    assert v["signal"] == "ghost"
    # and a cold parse agrees byte for byte on the semantics
    dupe_mod._verdicts_cache = None
    assert dupe_mod._verdicts()[FID] == v


def test_verdicts_return_is_a_copy(env):
    _ledger(env, [{"family": FID, "members": {}}])
    out = dupe_mod._verdicts()
    out["fam-cccccccccccc"] = {"members": {}}
    assert "fam-cccccccccccc" not in dupe_mod._verdicts()


def test_detail_note_carry_and_member_state(env):
    _family(env, FID)
    _index(env, [FID])
    _ledger(env, [
        {"family": FID, "members": {"a.png": "kept"}, "note": "first"},
        {"family": FID, "members": {"a.png": "kept", "b.png": "deferred"}},
    ])
    d = dupe_mod.family_detail(FID)
    assert d["note"] == "first"          # carried from history
    assert d["state"] == "resolved"
    assert [m["member_state"] for m in d["members"]] == ["disk", "disk"]
    assert all(m["exists"] and m["thumb"] and "&v=" in m["thumb"]
               for m in d["members"])


def test_detail_missing_member_state_deleted(env):
    _family(env, FID, members=("a.png",))
    _index(env, [FID])
    (env["root"] / "a.png").unlink()
    d = dupe_mod.family_detail(FID)
    assert d["members"][0]["exists"] is False
    assert d["members"][0]["thumb"] is None
    assert d["members"][0]["member_state"] == "deleted"


def test_detail_rehydrated_predicate(env):
    _family(env, FID)
    _family(env, FID2, members=("c.png", "d.png"))
    _index(env, [FID, FID2])
    _ledger(env, [
        {"family": FID, "members": {"a.png": "kept", "b.png": "rejected"}},
        {"family": FID2, "members": {"c.png": "kept", "d.png": "kept"}},
    ])
    assert dupe_mod.family_detail(FID)["rehydrated"] is True
    assert dupe_mod.family_detail(FID2)["rehydrated"] is False


def test_post_verdict_state_and_cache_warm(env):
    _family(env, FID)
    _index(env, [FID])
    dupe_mod._verdicts()                  # warm
    body = dupe_mod.VerdictBody(
        members={"a.png": "kept", "b.png": "rejected"})
    out = dupe_mod.post_verdict(FID, body)
    assert out["state"] == "resolved"
    # send-pending's read is served primed, not re-parsed
    assert dupe_mod._verdicts_cache[0] == dupe_mod._file_key(env["ledger"])
    assert dupe_mod._verdicts()[FID]["members"]["b.png"] == "rejected"
    body2 = dupe_mod.VerdictBody(
        members={"a.png": "deferred", "b.png": "deferred"})
    assert dupe_mod.post_verdict(FID, body2)["state"] == "unresolved"
