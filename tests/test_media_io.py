"""media_io module tests (2026-12-09 skeleton): collision policies, atomic
writes, sidecar re-pointing after move (each registered sidecar),
delete-to-staging reversibility, and the migrated proposals move
end-to-end (pinned by tests/test_dupe_proposal_flow.py too).
"""

import json
import os
from pathlib import Path

import pytest
from PIL import Image

from backend import media_io
from backend import provenance_hash_db as hash_db
from backend.media_io import tags as mio_tags


def _png(path: Path, color=(10, 20, 30), size=(16, 16)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


# ------------------------------------------------------------ save policies

def test_save_as_never_overwrites(tmp_path):
    dest = tmp_path / "img.png"
    _png(dest, color=(1, 1, 1))
    before = dest.read_bytes()
    r = media_io.save(b"newbytes", dest, policy="save_as")
    assert r["ok"] is True and r["collision"] is True
    assert dest.read_bytes() == before                    # untouched
    assert Path(r["path"]).name == "img-1.png"
    assert Path(r["path"]).read_bytes() == b"newbytes"


def test_save_as_fresh_destination(tmp_path):
    dest = tmp_path / "fresh.png"
    r = media_io.save(b"data", dest, policy="save_as")
    assert r["ok"] is True and r["collision"] is False
    assert r["path"] == str(dest) and dest.read_bytes() == b"data"


def test_save_over_requires_existing(tmp_path):
    r = media_io.save(b"x", tmp_path / "nope.png", policy="save_over")
    assert r["ok"] is False and "existing" in r["error"]
    assert not (tmp_path / "nope.png").exists()


def test_save_over_atomic_replace(tmp_path):
    dest = tmp_path / "img.png"
    _png(dest)
    r = media_io.save(b"over", dest, policy="save_over")
    assert r["ok"] is True
    assert dest.read_bytes() == b"over"
    assert not list(tmp_path.glob("*.tmp"))               # temp cleaned by rename


def test_save_rejects_unknown_policy_and_bad_source(tmp_path):
    assert media_io.save(b"x", tmp_path / "a.png", policy="yolo")["ok"] is False
    assert media_io.save(tmp_path / "missing.png", tmp_path / "b.png")["ok"] is False


def test_save_from_path_source(tmp_path):
    src = tmp_path / "src.png"
    _png(src)
    r = media_io.save(src, tmp_path / "out.png", policy="save_as")
    assert r["ok"] is True
    assert (tmp_path / "out.png").read_bytes() == src.read_bytes()


# ------------------------------------------------------------------- move

@pytest.fixture
def sidecar_env(tmp_path, monkeypatch):
    """Sandboxed dupe tree + ledger + work-tags ledger + hash cache db."""
    root = tmp_path / "dupe"
    root.mkdir()
    monkeypatch.setenv("ELLIEEDIT_WORK_TAGS", str(tmp_path / "work-tags.jsonl"))
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(tmp_path / "prov.jsonl"))
    monkeypatch.setenv("ELLIEEDIT_DUPE_DATA", str(root / ".dupes"))
    monkeypatch.setattr(hash_db, "_db_path_used", None)
    monkeypatch.setattr(hash_db, "_con", None)
    monkeypatch.setattr(hash_db, "_pending", [])
    monkeypatch.setattr(hash_db, "_seen_batch", [])
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_HASH_DB",
                       str(tmp_path / "hashcache.db"))
    return root, tmp_path


def test_move_updates_all_registered_sidecars(sidecar_env):
    root, tmp = sidecar_env
    src = root / "staging" / "a.png"
    _png(src)
    dest_dir = root / "family"
    dest_dir.mkdir()

    # 1. provenance hash cache: seed a row via the existing put/get API
    st = src.stat()
    hash_db.put(str(src), st.st_mtime_ns, st.st_size, "deadbeef", {"k": "v"})
    hash_db.note_seen(str(src))
    hash_db.end_refresh()

    # 2. work tags: seed a tag for the old path
    mio_tags.set(str(src), ["Needs Cleanup"])

    # 3. proposals store: a family JSON + index referencing the old rel path
    fams = root / ".dupes" / "families"
    fams.mkdir(parents=True)
    fam = {"id": "fam-1", "members": [{"path": "staging/a.png",
                                       "abs_path": "staging/a.png"}],
           "first_member": "staging/a.png"}
    (fams / "fam-1.json").write_text(json.dumps(fam))
    (root / ".dupes" / "index.json").write_text(json.dumps(
        {"families": [{"id": "fam-1", "first_member": "staging/a.png"}]}))

    # 4. verdicts ledger: media_io appends a note when given a context label
    ledger = tmp / "verdicts.jsonl"
    ledger.write_text('{"family": "fam-1", "members": {}, "note": "seed"}\n')

    from backend.routers import dupe as dupe_mod
    orig_ledger = dupe_mod.LEDGER
    dupe_mod.LEDGER = ledger
    orig_data = dupe_mod.DUPE_DATA
    dupe_mod.DUPE_DATA = root / ".dupes"
    try:
        res = media_io.move([str(src)], dest_dir, jail=root,
                            context={"note_label": "proposal file moved",
                                     "family": "fam-1"})
    finally:
        dupe_mod.LEDGER = orig_ledger
        dupe_mod.DUPE_DATA = orig_data

    assert res["errors"] == []
    mv = res["moved"][0]
    assert mv["from_rel"] == "staging/a.png" and mv["to_rel"] == "family/a.png"
    assert not src.exists() and (dest_dir / "a.png").is_file()

    # hash cache re-keyed to the new path (old key gone from new-path lookups)
    hash_db.end_refresh()
    new_st = (dest_dir / "a.png").stat()
    got = hash_db.get(str(dest_dir / "a.png"), new_st.st_mtime_ns,
                      new_st.st_size)
    assert got is not None and got[0] == "deadbeef" and got[1] == {"k": "v"}

    # work tags follow the repoint chain
    t = mio_tags.get(str(dest_dir / "a.png"))
    assert t["tags"] == ["Needs Cleanup"]

    # family JSON + index re-pointed
    fam2 = json.loads((fams / "fam-1.json").read_text())
    assert fam2["members"][0]["path"] == "family/a.png"
    assert fam2["first_member"] == "family/a.png"
    idx = json.loads((root / ".dupes" / "index.json").read_text())
    assert idx["families"][0]["first_member"] == "family/a.png"

    # verdict ledger: seed line intact + one appended note
    lines = ledger.read_text().strip().split("\n")
    assert len(lines) == 2 and "seed" in lines[0]
    assert "proposal file moved" in json.loads(lines[1])["note"]


def test_move_collision_suffix_and_missing_file(sidecar_env):
    root, tmp = sidecar_env
    src = root / "a.png"
    _png(src)
    dest = root / "family"
    dest.mkdir()
    _png(dest / "a.png", color=(99, 99, 99))
    res = media_io.move([str(src), str(root / "ghost.png")], dest, jail=root)
    assert res["moved"][0]["to_rel"] == "family/a-1.png"
    assert (dest / "a.png").read_bytes() != (dest / "a-1.png").read_bytes()
    assert res["errors"] == ["missing on disk, not moved: "
                             f"{root / 'ghost.png'}"]


def test_move_jail_rejects_outside_paths(sidecar_env):
    root, tmp = sidecar_env
    outside = tmp / "elsewhere.png"
    _png(outside)
    dest = root / "family"
    dest.mkdir()
    res = media_io.move([str(outside)], dest, jail=root)
    assert res["moved"] == []
    assert res["errors"][0].startswith("outside dupe root, not moved")


# ------------------------------------------------------------------- copy

def test_copy_keeps_original_and_collision_suffix(tmp_path):
    src = tmp_path / "a.png"
    _png(src)
    dest = tmp_path / "dest"
    dest.mkdir()
    _png(dest / "a.png")
    res = media_io.copy([str(src)], dest)
    assert src.exists()                                  # original untouched
    assert res["copied"][0]["to_abs"].endswith("a-1.png")


# ------------------------------------------------------------------ delete

def test_delete_stages_never_hard_deletes(tmp_path, monkeypatch):
    src = tmp_path / "gone.png"
    _png(src)
    trash = tmp_path / "trash"
    monkeypatch.setenv("ELLIEEDIT_MEDIA_TRASH", str(trash))
    res = media_io.delete([str(src)], policy="trash")
    assert res["deleted"][0]["restorable"] is True
    assert not src.exists()
    staged = Path(res["deleted"][0]["staged_to"])
    assert staged.is_file() and staged.parent == trash
    # reversibility: moving it back restores the file
    staged.rename(src)
    assert src.is_file()


def test_delete_rejects_other_policies(tmp_path, monkeypatch):
    src = tmp_path / "keep.png"
    _png(src)
    monkeypatch.setenv("ELLIEEDIT_MEDIA_TRASH", str(tmp_path / "trash"))
    res = media_io.delete([str(src)], policy="hard")
    assert res["deleted"] == [] and src.is_file()
    assert "unsupported delete policy" in res["errors"][0]


# ------------------------------------------------------------------ tags

def test_tags_set_get_remove_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_WORK_TAGS",
                       str(tmp_path / "work-tags.jsonl"))
    p = str(tmp_path / "img.png")
    assert mio_tags.get(p)["tags"] == []
    r = mio_tags.set(p, ["Fix Hands", "Needs Regen", "Fix Hands"])
    assert r["tags"] == ["Fix Hands", "Needs Regen"]      # deduped, sorted
    r2 = mio_tags.remove(p, "Fix Hands")
    assert r2["tags"] == ["Needs Regen"]
    # append-only: every state still in the ledger file
    lines = (tmp_path / "work-tags.jsonl").read_text().strip().split("\n")
    assert len(lines) == 2


# ---------------------------------------------------------------- lineage

def test_lineage_of_returns_thin_structure(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH",
                       str(tmp_path / "prov.jsonl"))
    from backend import provenance as prov
    img = tmp_path / "out.png"
    _png(img)
    parent = tmp_path / "in.png"
    _png(parent)
    prov.append_record(prov.record_for_image(
        str(img), "test", input_image=str(parent)))
    res = media_io.lineage.of(str(img))
    assert res["found"] is True
    assert res["inputs"] == [str(parent)]
    assert res["outputs"] == []
    # reverse direction: the parent sees out.png as an output
    res_parent = media_io.lineage.of(str(parent))
    assert str(img) in res_parent["outputs"]


def test_lineage_of_unknown_path(tmp_path, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH",
                       str(tmp_path / "prov.jsonl"))
    res = media_io.lineage.of(str(tmp_path / "nothing.png"))
    assert res["found"] is False and res["record"] is None
