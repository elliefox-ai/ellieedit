"""Find-similar + manual linking (2026-12-12).

Search universe = family members + cache.db fingerprints (Odds-barred
included), best-channel normalized ranking; manual link materialises
a new content-derived family, prunes/dissolves sources, records
implied Odds releases, landing kept (default) or queue.
"""

import json
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient

from backend import cluster_engine as ce
from backend import dupe_scan as ds
from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import gallery as gallery_mod
from backend.routers import library as library_mod
from backend.routers import pending as pending_mod


def _img(path: Path, color, size=(32, 32)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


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
    # a/a2 near-identical reds; b blue; c green; odds.png orange pair
    _img(root / "a.png", (200, 30, 30))
    _img(root / "a2.png", (201, 30, 30))
    _img(root / "b.png", (30, 30, 200))
    _img(root / "c.png", (30, 200, 30))
    _img(root / "o1.png", (220, 140, 20))
    _img(root / "o2.png", (221, 140, 20))
    _img(root / "pool.png", (202, 31, 30))      # unclaimed, cache-only
    _img(root / "rej.png", (203, 30, 31))
    lib = tmp_path / "library"
    _img(lib / "lib.png", (200, 32, 30))
    fams = {
        "fam-aaaaaaaaaaaa": ["a.png", "b.png"],
        "fam-bbbbbbbbbbbb": ["o1.png", "o2.png"],
        "fam-cccccccccccc": ["c.png", "rej.png"],
    }
    rows = []
    for fid, names in fams.items():
        fam = {"format": "dupe-analyzer.family", "version": 1,
               "id": fid, "root": str(root), "source": "cluster-engine-v2",
               "tiers": ["regional"],
               "members": [_member(root, n) for n in names],
               "edges": [{"a": 0, "b": 1, "tier": "regional",
                          "mode": "dhash", "distance": 3}]}
        (root / ".dupes" / "families" / f"{fid}.json").write_text(
            json.dumps(fam))
        rows.append({"id": fid, "size": len(names), "tiers": ["regional"],
                     "first_member": names[0], "authored": False,
                     "source": "cluster-engine-v2", "library_matches": 0})
    (root / ".dupes" / "index.json").write_text(json.dumps(
        {"version": 1, "generated": "x", "families": rows, "stats": {}}))
    # fingerprint caches: pool + a2 + library via hashes_v2, one
    # unresolvable gallery-folder key
    store = ce.StoreV2(root / ".dupes" / "cache.db")
    for key, path in (("dupe:pool.png", root / "pool.png"),
                      ("dupe:a2.png", root / "a2.png"),
                      ("lib:lib.png", lib / "lib.png"),
                      ("gallery-primary-deadbeef:x.png", root / "a.png")):
        h = ce.hash_file_v2(path)
        st = path.stat()
        store.put(key, st.st_size, int(st.st_mtime), h)
    store.commit()
    store.close()
    ledger = tmp_path / "verdicts.jsonl"
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", root)
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", root / ".dupes")
    monkeypatch.setattr(dupe_mod, "LEDGER", ledger)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lib)
    monkeypatch.setattr(pending_mod, "MANIFEST",
                        tmp_path / "pending.json")
    dupe_mod._similar_cache = None
    return root, ledger, lib


@pytest.fixture
def client(env):
    return TestClient(app)


def _rule(client, fid, members):
    r = client.post(f"/api/dupe/families/{fid}/verdict",
                    json={"members": members})
    assert r.status_code == 200, r.text


def _seed(client):
    _rule(client, "fam-aaaaaaaaaaaa", {"a.png": "kept", "b.png": "kept"})
    _rule(client, "fam-bbbbbbbbbbbb", {"o1.png": "odds", "o2.png": "odds"})
    _rule(client, "fam-cccccccccccc",
          {"c.png": "kept", "rej.png": "rejected"})


# ---------------------------------------------------------------- search

def test_similar_includes_odds_pool_library_and_badges(env, client):
    _seed(client)
    d = client.get("/api/dupe/similar?path=a.png&limit=60").json()
    by_name = {r["name"]: r for r in d["results"]}
    assert "a.png" not in by_name                 # query excluded
    # unclaimed pool + cache-only a2 + library all searchable
    assert by_name["pool.png"]["state"] == "unclaimed"
    assert by_name["pool.png"]["linkable"] is True
    assert by_name["a2.png"]["state"] == "unclaimed"
    assert by_name["lib.png"]["state"] == "library"
    assert by_name["lib.png"]["linkable"] is False
    assert "Library" in by_name["lib.png"]["link_block_reason"]
    # odds-barred included, badge + linkable (eye corrects mistakes)
    assert by_name["o1.png"]["state"] == "odds-barred"
    assert by_name["o1.png"]["barred_by"] == ["odds"]
    assert by_name["o1.png"]["linkable"] is True
    # in-family + rejected guardrail
    assert by_name["b.png"]["state"] == "in-family"
    assert by_name["b.png"]["family_id"] == "fam-aaaaaaaaaaaa"
    assert by_name["b.png"]["family_state"] == "resolved"
    assert by_name["rej.png"]["state"] == "rejected"
    assert by_name["rej.png"]["linkable"] is False
    # ranked nearest-first, channel + distances recorded
    scores = [r["score"] for r in d["results"]]
    assert scores == sorted(scores)
    assert d["results"][0]["name"] in ("a2.png", "pool.png", "lib.png")
    for r in d["results"]:
        assert r["channel"] in ("dhash", "phash63", "style")
        assert r["distances"]["dhash"] is not None
    # coverage stated honestly
    assert d["coverage"]["unresolvable_cache_rows"] == 1
    assert "only fingerprinted" in d["coverage"]["note"]
    assert d["coverage"]["indexed"] >= 9


def test_similar_limit_and_query_errors(env, client):
    d = client.get("/api/dupe/similar?path=a.png&limit=2").json()
    assert len(d["results"]) == 2
    assert client.get("/api/dupe/similar?path=a.png&limit=0"
                      ).status_code == 400
    assert client.get("/api/dupe/similar?path=nope.png"
                      ).status_code == 404
    assert client.get("/api/dupe/similar?path=../secret.png"
                      ).status_code == 400


def test_similar_query_hashed_on_demand(env, client):
    root, _, _ = env
    _img(root / "fresh.png", (200, 30, 33))
    d = client.get("/api/dupe/similar?path=fresh.png&limit=3").json()
    assert d["query"]["fingerprinted_via"] == "hashed on demand"
    assert d["results"]


def test_rank_neighbors_best_channel_and_exclusion():
    # query dh=0 p63=0 coarse=e0; rows: dhash-near, phash63-near,
    # style-near, far — best-channel normalized order pinned
    dh = np.array([0b111, (1 << 40) - 1, (1 << 50), (1 << 64) - 1],
                  dtype=np.uint64)
    p63 = np.array([(1 << 60) - 1, 0b11, (1 << 55) - 1, (1 << 63) - 1],
                   dtype=np.uint64)
    coarse = np.zeros((4, ce.COARSE_DIM), dtype=np.float32)
    coarse[2, 0] = 1.0
    coarse[3, 1] = 1.0
    q = {"dhash": 0, "phash63": 0,
         "coarse": np.eye(1, ce.COARSE_DIM, 0, dtype=np.float32)[0]}
    idxs, scores, dds, pds, rs, chans = dupe_mod._rank_neighbors(
        dh, p63, np.array([True] * 4), coarse,
        np.array([False, False, True, False]), q, 4)
    assert idxs == [2, 1, 0, 3]          # style r=1, p63 d=2, dh d=3
    assert chans == ["style", "phash63", "dhash", "dhash"]
    assert scores[0] == 0.0
    idxs2, *_ = dupe_mod._rank_neighbors(
        dh, p63, np.array([True] * 4), coarse,
        np.array([False, False, True, False]), q, 4, exclude_idx=2)
    assert 2 not in idxs2


def test_rank_neighbors_100k_timing():
    rng = np.random.default_rng(7)
    n = 100_000
    dh = rng.integers(0, 2**64, n, dtype=np.uint64)
    p63 = rng.integers(0, 2**63, n, dtype=np.uint64)
    coarse = rng.standard_normal((n, ce.COARSE_DIM)).astype(np.float32)
    coarse /= np.linalg.norm(coarse, axis=1, keepdims=True)
    q = {"dhash": int(dh[0]), "phash63": int(p63[0]),
         "coarse": coarse[0]}
    t0 = time.perf_counter()
    idxs, scores, *_ = dupe_mod._rank_neighbors(
        dh, p63, np.ones(n, bool), coarse, np.ones(n, bool), q, 180,
        exclude_idx=0)
    dt = time.perf_counter() - t0
    assert len(idxs) == 180 and scores == sorted(scores)
    # generous bound; the measured number is reported in the handoff
    assert dt < 5.0, f"100k rank took {dt:.2f}s"
    print(f"\n100k rank: {dt*1000:.0f} ms")


# ------------------------------------------------------------------ link

def test_manual_link_new_family_odds_override_kept(env, client):
    root, ledger, _ = env
    _seed(client)
    r = client.post("/api/dupe/manual-link", json={
        "paths": ["a.png", "o1.png", "pool.png"],
        "anchor_path": "a.png"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["landing"] == "kept" and d["size"] == 3
    assert d["released_odds"] == ["o1.png"]
    # source fam-b dissolved under 2 (o2 stranded, still odds-barred)
    assert d["source_families"] == [
        {"id": "fam-aaaaaaaaaaaa", "remaining": 1, "dissolved": True,
         "pulled": ["a.png"]},
        {"id": "fam-bbbbbbbbbbbb", "remaining": 1, "dissolved": True,
         "pulled": ["o1.png"]}]
    fam = json.loads((root / ".dupes" / "families"
                      / f"{d['family_id']}.json").read_text())
    assert [m["path"] for m in fam["members"]] == [
        "a.png", "o1.png", "pool.png"]
    assert fam["source"] == "manual-link"
    manual = [e for e in fam["edges"] if e.get("mode") == "manual"]
    assert len(manual) == 2
    assert all(e["signal"] == "manual" and e["channel"] in
               ("dhash", "phash63", "style") for e in manual)
    # landing kept: resolved, all kept; odds bar replaced by kept claim
    detail = client.get(f"/api/dupe/families/{d['family_id']}").json()
    assert detail["state"] == "resolved"
    assert set(detail["verdict"].values()) == {"kept"}
    barred = ds.ledger_barring(ledger, root)
    assert barred[str((root / "o1.png").resolve())] == {"kept"}
    assert barred[str((root / "o2.png").resolve())] == {"odds"}
    # ledger: release recorded before the manual-link landing entry
    lines = [json.loads(x) for x in ledger.read_text().splitlines()]
    rel = next(i for i, e in enumerate(lines)
               if e.get("signal") == "release")
    land = next(i for i, e in enumerate(lines)
                if e.get("signal") == "manual-link"
                and e["family"] == d["family_id"])
    assert rel < land
    # dissolved sources retired from the index
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    ids = {f["id"] for f in idx["families"]}
    assert "fam-aaaaaaaaaaaa" not in ids
    assert "fam-bbbbbbbbbbbb" not in ids
    assert d["family_id"] in ids


def test_manual_link_add_to_family_queue_landing(env, client):
    root, ledger, _ = env
    _seed(client)
    r = client.post("/api/dupe/manual-link", json={
        "paths": ["pool.png", "a.png"],      # a already in target
        "family_id": "fam-aaaaaaaaaaaa", "anchor_path": "a.png",
        "landing": "queue"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["skipped_already"] == ["a.png"]
    assert d["added"] == ["pool.png"] and d["size"] == 3
    detail = client.get(f"/api/dupe/families/{d['family_id']}").json()
    assert detail["state"] == "unresolved"     # sent to queue
    assert [m["path"] for m in detail["members"]] == [
        "a.png", "b.png", "pool.png"]
    # target superseded: old id retired, new row in its place
    assert client.get(
        "/api/dupe/families/fam-aaaaaaaaaaaa").status_code == 404
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    assert idx["families"][0]["id"] == d["family_id"]


def test_manual_link_source_pruned_survives(env, client):
    root, ledger, _ = env
    # 3-member source so pruning one leaves a surviving pair
    _img(root / "c2.png", (31, 200, 30))
    fam = json.loads((root / ".dupes" / "families"
                      / "fam-cccccccccccc.json").read_text())
    fam["members"].append(_member(root, "c2.png"))
    fam["edges"].append({"a": 0, "b": 2, "tier": "regional",
                         "mode": "dhash", "distance": 2})
    (root / ".dupes" / "families" / "fam-cccccccccccc.json").write_text(
        json.dumps(fam))
    _rule(client, "fam-cccccccccccc",
          {"c.png": "kept", "rej.png": "rejected", "c2.png": "kept"})
    r = client.post("/api/dupe/manual-link", json={
        "paths": ["a.png", "c.png"], "anchor_path": "a.png"})
    assert r.status_code == 200, r.text
    src = next(s for s in r.json()["source_families"]
               if s["id"] == "fam-cccccccccccc")
    assert src["remaining"] == 2 and src["dissolved"] is False
    detail = client.get("/api/dupe/families/fam-cccccccccccc").json()
    assert [m["path"] for m in detail["members"]] == ["rej.png", "c2.png"]
    # surviving source verdicts preserved minus the pulled member
    assert detail["verdict"] == {"rej.png": "rejected",
                                 "c2.png": "kept"}
    assert detail["state"] == "resolved"


def test_manual_link_guardrails(env, client):
    root, ledger, lib = env
    _seed(client)
    # rejected blocked with reason, nothing written
    r = client.post("/api/dupe/manual-link",
                    json={"paths": ["a.png", "rej.png"]})
    assert r.status_code == 400 and "pending delete" in r.json()["detail"]
    # library blocked
    r = client.post("/api/dupe/manual-link",
                    json={"paths": ["a.png", str(lib / "lib.png")]})
    assert r.status_code == 400
    # dedupe same file via different paths -> under 2 distinct
    r = client.post("/api/dupe/manual-link", json={
        "paths": ["pool.png", str((root / "pool.png").resolve())]})
    assert r.status_code == 400 and "at least 2" in r.json()["detail"]
    # landing validation + empty
    assert client.post("/api/dupe/manual-link", json={
        "paths": ["a.png", "pool.png"],
        "landing": "nope"}).status_code == 400
    assert client.post("/api/dupe/manual-link",
                       json={"paths": []}).status_code == 400
    # exact family already exists (content-derived id collision):
    # the first link mints it, the identical second link conflicts
    r = client.post("/api/dupe/manual-link",
                    json={"paths": ["a.png", "b.png"]})
    assert r.status_code == 200, r.text
    r = client.post("/api/dupe/manual-link",
                    json={"paths": ["b.png", "a.png"]})
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    # add-to with everything already present
    minted = client.get(
        "/api/dupe/families?state=all&verdict=kept").json()["items"]
    target = next(f["id"] for f in minted if f["size"] == 2
                  and f["id"] != "fam-cccccccccccc")
    r = client.post("/api/dupe/manual-link", json={
        "paths": ["a.png"], "family_id": target})
    assert r.status_code == 409


def test_manual_link_pending_manifest_blocks(env, client, tmp_path):
    _seed(client)
    (tmp_path / "pending.json").write_text(
        json.dumps({"pool.png": "2026-12-12T00:00:00"}))
    r = client.post("/api/dupe/manual-link",
                    json={"paths": ["a.png", "pool.png"]})
    assert r.status_code == 400 and "pending" in r.json()["detail"]


def test_manual_tier_survives_reform_grouping():
    assert "manual" in ce.GROUPING_TIERS
    from backend import dupe_calibrate as cal
    assert cal.edge_channel_bucket(
        {"tier": "manual", "mode": "manual", "channel": "dhash",
         "distance": 30}) is None


def test_similar_gallery_bank_query(env, client, tmp_path, monkeypatch):
    """Gallery viewer entry (2026-12-12): bank-relative path + bank=
    resolves under the bank root, hashes on demand when the image was
    never fingerprinted, and returns the stored member-path form
    (absolute outside the dupe root) for include-query/manual-link."""
    gal = tmp_path / "gallery"
    _img(gal / "sub" / "fresh.png", (200, 30, 33))   # near a.png reds
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", gal)
    monkeypatch.setattr(gallery_mod, "_parse_extra_banks", lambda: [])
    d = client.get("/api/dupe/similar",
                   params={"path": "sub/fresh.png", "bank": "primary",
                           "limit": 5}).json()
    assert d["query"]["fingerprinted_via"] == "hashed on demand"
    assert d["query"]["stored_path"] == str(
        (gal / "sub" / "fresh.png").resolve())
    names = [r["name"] for r in d["results"]]
    assert "fresh.png" not in names                  # query excluded
    assert "a2.png" in names or "pool.png" in names  # neighbors found
    # unknown bank + escape attempts are refused, never guessed
    assert client.get("/api/dupe/similar",
                      params={"path": "sub/fresh.png",
                              "bank": "nope"}).status_code == 404
    assert client.get("/api/dupe/similar",
                      params={"path": "../secret.png",
                              "bank": "primary"}).status_code == 400
    assert client.get("/api/dupe/similar",
                      params={"path": "/etc/passwd",
                              "bank": "primary"}).status_code == 400


def test_similar_library_query_and_stored_forms(env, client):
    """Library final as query (lib:<rel> cache key): searchable from,
    excluded from its own results. Stored form: dupe-relative inside
    the dupe root, absolute elsewhere."""
    root, _, lib = env
    d = client.get("/api/dupe/similar",
                   params={"path": "lib:lib.png", "limit": 5}).json()
    assert d["query"]["stored_path"] == str((lib / "lib.png").resolve())
    assert "lib.png" not in [r["name"] for r in d["results"]]
    assert d["results"]
    d2 = client.get("/api/dupe/similar?path=a.png&limit=2").json()
    assert d2["query"]["stored_path"] == "a.png"
