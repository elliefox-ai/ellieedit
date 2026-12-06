"""Library endpoint tests — promote validation, move-not-copy, index
discipline, tag normalization. All tests run against temp roots: no test
ever touches the real gallery, dupe, or library trees."""

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.routers import dupe as dupe_mod
from backend.routers import gallery as gallery_mod
from backend.routers import library as library_mod


def _png(color=(9, 8, 7)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Temp gallery root + dupe root + library root, all inside tmp_path."""
    groot = tmp_path / "gallery"
    droot = tmp_path / "dupes"
    lroot = tmp_path / "library"
    (groot / "ZengoSoft Face").mkdir(parents=True)
    (droot / "flatdeep_v5_kreagen").mkdir(parents=True)
    (groot / "ZengoSoft Face" / "a.png").write_bytes(_png())
    (groot / "loose.png").write_bytes(_png((1, 2, 3)))
    (droot / "flatdeep_v5_kreagen" / "b.png").write_bytes(_png((4, 5, 6)))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.png").write_bytes(_png((7, 7, 7)))
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", groot)
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", droot)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lroot)
    return {"gallery": groot, "dupe": droot, "library": lroot,
            "outside": outside, "tmp": tmp_path}


@pytest.fixture
def client(env):
    return TestClient(app)


def test_promote_move_not_copy(client, env):
    src = env["gallery"] / "ZengoSoft Face" / "a.png"
    digest_before = hashlib.sha256(src.read_bytes()).hexdigest()
    r = client.post("/api/library/promote",
                    json={"path": "ZengoSoft Face/a.png"})
    assert r.status_code == 200
    j = r.json()
    assert j["ok"] is True
    assert j["tags"] == ["zengosoft"]  # folder noise 'Face' stripped
    # Source GONE (move, not copy)
    assert not src.exists()
    # Dest exists; since 2026-12-05 (#55/#56) promote embeds the carried
    # recipe into the moved file, so its bytes differ from the source —
    # but the API's sha256 stays the promotion-time digest of the source.
    dest = env["library"] / "zengosoft" / "a.png"
    assert dest.is_file()
    dest_digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    assert dest_digest != digest_before
    # the API reports the post-embed digest (the file it actually kept)
    assert j["sha256"] == dest_digest
    # No stray copies anywhere in tmp outside the library
    strays = [p for p in env["tmp"].rglob("a.png")
              if env["library"] not in p.parents]
    assert strays == []


def test_promote_drvfs_copystat_fallback(client, env, monkeypatch):
    # DrvFS sources (/mnt/*): shutil.move's copy2 dies on copystat utime
    # AFTER the bytes landed. Promote must still complete as a move.
    import errno as _errno
    import backend.routers.library as lib
    def drvfs_move(src, dst):
        shutil.copyfile(src, dst)
        raise PermissionError(1, "Operation not permitted")  # utime stage
    def exdev_replace(a, b):
        raise OSError(_errno.EXDEV, "Invalid cross-device link")
    monkeypatch.setattr(lib.shutil, "move", drvfs_move)
    monkeypatch.setattr(lib.os, "replace", exdev_replace)
    src = env["gallery"] / "loose.png"
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "probe"})
    assert r.status_code == 200, r.text
    assert not src.exists(), "source survived the DrvFS fallback"
    dest = env["library"] / "probe" / "loose.png"
    assert dest.is_file()
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == digest


def test_promote_dupe_root_source(client, env):
    r = client.post("/api/library/promote",
                    json={"path": "flatdeep_v5_kreagen/b.png"})
    assert r.status_code == 200
    assert r.json()["tags"] == ["flatdeep"]
    assert not (env["dupe"] / "flatdeep_v5_kreagen" / "b.png").exists()
    assert (env["library"] / "flatdeep" / "b.png").is_file()


def test_promote_outside_root_rejected(client, env):
    r = client.post("/api/library/promote", json={"path": "../../outside/evil.png"})
    assert r.status_code == 400
    assert (env["outside"] / "evil.png").is_file()  # untouched
    # Absolute path also rejected
    r = client.post("/api/library/promote",
                    json={"path": str(env["outside"] / "evil.png")})
    assert r.status_code == 400


def test_promote_missing_source_is_404(client, env):
    r = client.post("/api/library/promote", json={"path": "no/such.png"})
    assert r.status_code == 404


def test_double_promote_noop(client, env):
    """First promote moves the file; a repeated click finds the source gone
    → 404 (frontend treats it as a no-op toast, not an error dialog)."""
    r1 = client.post("/api/library/promote", json={"path": "loose.png"})
    assert r1.status_code == 200
    r2 = client.post("/api/library/promote", json={"path": "loose.png"})
    assert r2.status_code == 404
    # Library holds exactly one copy
    assert len(list(env["library"].rglob("loose.png"))) == 1


def test_index_append_discipline(client, env):
    client.post("/api/library/promote", json={"path": "loose.png", "tag": "flatdeep"})
    client.post("/api/library/promote", json={"path": "ZengoSoft Face/a.png"})
    idx = env["library"] / ".library-index.jsonl"
    lines = [json.loads(l) for l in idx.read_text().splitlines() if l.strip()]
    assert len(lines) == 2  # appended, one record per promote
    assert [r["tags"][0] for r in lines] == ["flatdeep", "zengosoft"]
    for r in lines:
        # 'provenance' is best-effort: present only when the source
        # carried a record — loose.png (synthetic) has none, a.png does.
        allowed = {"path", "tags", "promoted_from", "ts", "sha256",
                   "provenance"}
        assert set(r) <= allowed
        assert len(r["sha256"]) == 64
    # Retag appends a third record; latest wins.
    r = client.post("/api/library/retag",
                    json={"path": "flatdeep/loose.png", "tags": ["Toon", "flatdeep"]})
    assert r.status_code == 200
    lines = [json.loads(l) for l in idx.read_text().splitlines() if l.strip()]
    assert len(lines) == 3  # append-only: nothing rewritten
    listing = client.get("/api/library/list").json()
    item = next(i for i in listing["items"] if i["name"] == "loose.png")
    assert item["tags"] == ["flatdeep", "toon"]


def test_list_tag_filter_and_paging(client, env, monkeypatch):
    monkeypatch.setattr(library_mod, "PAGE_SIZE", 1)
    client.post("/api/library/promote", json={"path": "loose.png", "tag": "toon"})
    client.post("/api/library/promote", json={"path": "ZengoSoft Face/a.png"})
    full = client.get("/api/library/list").json()
    assert full["total"] == 2
    filtered = client.get("/api/library/list", params={"tag": "toon"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["name"] == "loose.png"
    p1 = client.get("/api/library/list").json()
    assert p1["shown"] == 1 and p1["next_cursor"] == 1
    p2 = client.get("/api/library/list", params={"cursor": 1}).json()
    assert p2["shown"] == 1 and p2["next_cursor"] is None


def test_library_jail(client, env):
    r = client.get("/api/library/file", params={"path": "../../outside/evil.png"})
    assert r.status_code == 400


def test_migrate_dry_run(tmp_path, monkeypatch, capsys):
    """Bulk migration dry-run: counts kept verdicts, verifies existence,
    moves nothing, writes no index."""
    droot = tmp_path / "dupes"
    (droot / "flatdeep_v5_top").mkdir(parents=True)
    (droot / "flatdeep_v5_top" / "k1.png").write_bytes(_png())
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps({"ts": "t", "family": "fam-aaaaaaaaaaaa",
                    "members": {"flatdeep_v5_top/k1.png": "kept"}}) + "\n" +
        json.dumps({"ts": "t2", "family": "fam-aaaaaaaaaaaa",
                    "members": {"flatdeep_v5_top/k1.png": "rejected"}}) + "\n" +
        json.dumps({"ts": "t3", "family": "fam-bbbbbbbbbbbb",
                    "members": {"flatdeep_v5_top/k1.png": "kept"}}) + "\n")
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", droot)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", tmp_path / "library")
    from backend.library_migrate import kept_paths, main
    kp = kept_paths(ledger)
    assert kp == ["flatdeep_v5_top/k1.png"]  # latest verdict wins
    rc = main(["--dry-run", "--ledger", str(ledger)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "flatdeep" in out and "DRY RUN" in out and "APPROVAL GATE" in out
    assert not (tmp_path / "library").exists()  # nothing moved
    assert (droot / "flatdeep_v5_top" / "k1.png").is_file()


# ---- tag normalization ------------------------------------------------------

def test_normalize_tag():
    f = library_mod.normalize_tag
    assert f("ZengoSoft Face") == "zengosoft"
    assert f("flatdeep_v5_kreagen") == "flatdeep"
    assert f("flatdeep_v5_kreagen_sd15pass") == "flatdeep"
    assert f("flatdeep_v5_top") == "flatdeep"
    assert f("FlatDeep") == "flatdeep"
    assert f("f2k4b_zengodraw") == "zengosoft"  # numeric-mush prefix + alias
    assert f("Toon") == "toon"
    assert f("") == "misc"


def test_derive_tag_bare_file(env):
    assert library_mod.derive_tag(env["gallery"] / "loose.png") == "misc"


# ---- deletion queue: library pending-delete (2026-10-09e) ------------------

def test_pending_delete_moves_not_unlinks(client, env):
    """Library delete enqueues: the file SURVIVES on disk (moved into the
    pending area), the original path is gone from the listing, and the
    index carries deleted_soon."""
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    assert r.status_code == 200
    rel = r.json()["path"]
    src = env["library"] / rel
    assert src.is_file()

    r = client.post("/api/library/pending-delete", json={"path": rel})
    assert r.status_code == 200
    # Never unlinked: bytes live in the pending area.
    pdir = env["library"] / ".pending-delete"
    assert not src.exists()
    queued = list(pdir.iterdir())
    assert len(queued) == 1 and queued[0].is_file()

    # Listing skips it; index marks deleted_soon.
    items = client.get("/api/library/list").json()["items"]
    assert all(i["path"] != rel for i in items)
    recs = [json.loads(l) for l in (env["library"] / ".library-index.jsonl").read_text().splitlines() if l.strip()]
    assert recs[-1]["path"] == rel and recs[-1]["deleted_soon"] is True


def test_pending_delete_jail(client, env):
    r = client.post("/api/library/pending-delete", json={"path": "../../outside/evil.png"})
    assert r.status_code == 400
    r = client.post("/api/library/pending-delete", json={"path": "never-promoted.png"})
    assert r.status_code == 404


def test_pending_queue_list_and_confirm(client, env):
    """GET /pending reports the queue; /pending/confirm is the only purge."""
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    rel = r.json()["path"]
    client.post("/api/library/pending-delete", json={"path": rel})
    q = client.get("/api/library/pending").json()
    assert q["count"] == 1 and q["bytes"] > 0
    confirm = client.post("/api/library/pending/confirm").json()
    assert confirm["deleted"] == 1
    assert client.get("/api/library/pending").json()["count"] == 0
    assert not (env["library"] / ".pending-delete").exists() or \
        not list((env["library"] / ".pending-delete").iterdir())


def test_derive_tag_deepest_folder(env):
    """2026-10-09e: promote derives the tag from the DEEPEST folder."""
    deep = env["gallery"] / "zengostyle" / "passes"
    deep.mkdir(parents=True)
    (deep / "d.png").write_bytes(_png())
    assert library_mod.derive_tag(deep / "d.png") == "passes"
    assert library_mod.derive_tag(env["gallery"] / "ZengoSoft Face" / "a.png") == "zengosoft"


# ------------------------------------------------------------ banks (v1.5)

import json as _json


def test_promote_readonly_bank_blocked(client, env, monkeypatch):
    home = env["tmp"] / "home"
    home.mkdir()
    (home / "h.png").write_bytes(_png((9, 9, 9)))
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", _json.dumps([
        {"label": "Home", "root": str(home)}]))
    r = client.post("/api/library/promote",
                    json={"path": "h.png", "bank": "home", "tag": "home"})
    assert r.status_code == 400
    assert "read-only" in r.json()["detail"]
    assert (home / "h.png").exists()   # nothing moved


def test_promote_writable_bank_moves(client, env, monkeypatch):
    work = env["tmp"] / "work"
    work.mkdir()
    (work / "w.png").write_bytes(_png((8, 8, 8)))
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", _json.dumps([
        {"label": "Work", "root": str(work), "writable": True}]))
    r = client.post("/api/library/promote",
                    json={"path": "w.png", "bank": "work", "tag": "worktag"})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "worktag/w.png"
    assert not (work / "w.png").exists()
    assert (env["library"] / "worktag" / "w.png").exists()


# -------------------------------------------------- Phase 0 (library report)

def _seed_family(lroot, idx_path):
    """A final + original pair with version-family records, as
    update.save_family writes them (plus a later retag on the final that
    carries no family fields — the §2.7 reader case)."""
    import json as _j
    (lroot / "proj").mkdir(parents=True, exist_ok=True)
    (lroot / "proj" / "final.png").write_bytes(_png((1, 1, 1)))
    (lroot / "proj" / "final-original.png").write_bytes(_png((2, 2, 2)))
    recs = [
        {"path": "proj/final.png", "tags": ["proj"],
         "promoted_from": "render.png", "ts": "2026-10-24T00:00:00",
         "sha256": "a" * 64},
        {"path": "proj/final-original.png", "tags": ["proj"],
         "promoted_from": "orig.png", "ts": "2026-10-24T00:00:00",
         "sha256": "b" * 64, "kind": "version-original",
         "family_id": "fam123456789"},
        {"path": "proj/final.png", "tags": ["proj"],
         "promoted_from": "render.png", "ts": "2026-10-24T00:00:01",
         "sha256": "a" * 64, "kind": "version-family",
         "family_id": "fam123456789", "original": "proj/final-original.png",
         "final": "proj/final.png", "intermediates": []},
        # Later retag on the final: tags only — must NOT clobber family.
        {"path": "proj/final.png", "tags": ["proj", "hero"],
         "promoted_from": "", "ts": "2026-10-24T00:00:02", "sha256": ""},
    ]
    idx_path.write_text("\n".join(_j.dumps(r) for r in recs) + "\n")


def test_phase0_tag_bar_not_collapsing(client, env, monkeypatch):
    """The §2.1 bug: after filtering by a tag, the bar must still offer
    every tag and 'all' must show the unfiltered total."""
    monkeypatch.setattr(library_mod, "PAGE_SIZE", 40)
    client.post("/api/library/promote", json={"path": "loose.png", "tag": "toon"})
    client.post("/api/library/promote", json={"path": "ZengoSoft Face/a.png"})
    full = client.get("/api/library/list").json()
    assert sorted(full["tags"]) == ["toon", "zengosoft"]
    assert full["total_all"] == 2
    filt = client.get("/api/library/list", params={"tag": "toon"}).json()
    assert filt["total"] == 1                       # filtered count stays
    assert sorted(filt["tags"]) == ["toon", "zengosoft"]  # bar does NOT collapse
    assert filt["total_all"] == 2                    # 'all (N)' stays honest


def test_phase0_families_and_kind_filter(client, env, monkeypatch):
    lroot = env["library"]
    _seed_family(lroot, lroot / ".library-index.jsonl")
    d = client.get("/api/library/list").json()
    paths = [i["path"] for i in d["items"]]
    assert "proj/final.png" in paths
    assert "proj/final-original.png" not in paths   # default hides originals
    final = next(i for i in d["items"] if i["path"] == "proj/final.png")
    assert final["kind"] == "version-family"
    assert final["family_id"] == "fam123456789"
    assert final["original"] == "proj/final-original.png"
    assert sorted(final["tags"]) == ["hero", "proj"]  # retag won for tags…
    # …but did NOT clobber the family linkage (§2.7 reader fix).
    assert final["family_id"] == "fam123456789"
    assert d["kind"] == "finals"
    dall = client.get("/api/library/list", params={"kind": "all"}).json()
    assert "proj/final-original.png" in [i["path"] for i in dall["items"]]
    dorig = client.get("/api/library/list", params={"kind": "originals"}).json()
    assert [i["path"] for i in dorig["items"]] == ["proj/final-original.png"]
    assert client.get("/api/library/list", params={"kind": "bogus"}).status_code == 400


def test_phase0_server_timing_header(client, env):
    r = client.get("/api/library/list")
    assert r.status_code == 200
    assert "Server-Timing" in r.headers
    assert "walk" in r.headers["Server-Timing"]
    assert "index" in r.headers["Server-Timing"]


# ---- subject/shot metadata + sets (2026-10-29) ------------------------------

def test_meta_subject_shot_filters_and_bulk(client, env):
    """Human metadata: set subject/shot/detail on one image, filter the
    listing by them, and bulk-tag a selection with keep semantics."""
    client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    client.post("/api/library/promote", json={"path": "ZengoSoft Face/a.png"})
    loose = "misc/loose.png"
    a = "zengosoft/a.png"
    r = client.post("/api/library/meta", json={"path": loose, "subject": "vehicle",
                                               "shot": "wide", "detail": "car"})
    assert r.status_code == 200
    r = client.post("/api/library/meta", json={"path": a, "subject": "person",
                                               "shot": "medium", "detail": "woman"})
    assert r.status_code == 200
    # Filters: subject, shot, and detail search all narrow the listing.
    assert [i["path"] for i in client.get("/api/library/list", params={"subject": "vehicle"}).json()["items"]] == [loose]
    assert [i["path"] for i in client.get("/api/library/list", params={"shot": "medium"}).json()["items"]] == [a]
    assert [i["path"] for i in client.get("/api/library/list", params={"q": "woman"}).json()["items"]] == [a]
    # Unknown vocab is rejected, never written.
    assert client.post("/api/library/meta", json={"path": loose, "subject": "spaceship"}).status_code == 400
    # Bulk: set shot for both, keep subject/detail (None = keep).
    r = client.post("/api/library/meta/bulk", json={"paths": [loose, a], "shot": "close-up"})
    assert r.status_code == 200
    items = {i["path"]: i for i in client.get("/api/library/list").json()["items"]}
    assert items[loose]["meta"] == {"subject": "vehicle", "shot": "close-up", "figures": "", "detail": "car"}
    assert items[a]["meta"]["subject"] == "person"  # kept, not clobbered
    assert items[a]["meta"]["detail"] == "woman"
    # Retag must not clobber metadata (separate sidecar).
    client.post("/api/library/retag", json={"path": loose, "tags": ["misc", "hero"]})
    items = {i["path"]: i for i in client.get("/api/library/list").json()["items"]}
    assert items[loose]["meta"]["subject"] == "vehicle"


def test_sets_lock_and_export(client, env):
    """Sets: create, add members (dedupe, order kept), distribution,
    lock blocks member changes, export zip has images + captions +
    manifest with the balance distribution."""
    client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    client.post("/api/library/promote", json={"path": "ZengoSoft Face/a.png"})
    loose, a = "misc/loose.png", "zengosoft/a.png"
    client.post("/api/library/meta", json={"path": loose, "subject": "vehicle", "shot": "wide"})
    client.post("/api/library/meta", json={"path": a, "subject": "person", "shot": "medium"})
    r = client.post("/api/library/sets", json={"name": "probe-set",
                                               "caption_template": "color hold line art"})
    assert r.status_code == 200
    sid = r.json()["id"]
    r = client.post(f"/api/library/sets/{sid}/members", json={"paths": [loose, a, loose]})
    assert r.status_code == 200
    d = client.get(f"/api/library/sets/{sid}").json()
    assert [m["path"] for m in d["members"]] == [loose, a]  # deduped, order kept
    assert d["distribution"]["by_subject"] == {"vehicle": 1, "person": 1}
    assert d["distribution"]["by_combo"] == {"vehicle/wide": 1, "person/medium": 1}
    # Lock blocks member changes, unlock restores them.
    client.post(f"/api/library/sets/{sid}/lock")
    assert client.post(f"/api/library/sets/{sid}/members", json={"paths": [loose]}).status_code == 409
    client.post(f"/api/library/sets/{sid}/unlock")
    assert client.post(f"/api/library/sets/{sid}/members", json={"paths": [loose]}).status_code == 200
    # Export: images + .txt captions from the template + manifest.
    r = client.get(f"/api/library/sets/{sid}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = zf.namelist()
    assert "manifest.json" in names and "loose.txt" in names and "a.txt" in names
    assert zf.read("loose.txt").decode() == "color hold line art"
    manifest = json.loads(zf.read("manifest.json"))
    assert manifest["member_count"] == 2
    assert manifest["distribution"]["by_subject"] == {"vehicle": 1, "person": 1}


def test_sets_frontend_wiring():
    lib = (REPO := __import__("pathlib").Path(__file__).parent.parent /
           "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ("lib-set", "lib-subject", "lib-shot", "lib-dash",
                   "lib-meta", "meta/bulk", "sets/", "by_combo",
                   "Human-entered, never auto-generated"):
        assert needle in lib, needle


def test_select_no_grid_reload_regression():
    """2026-10-29 flicker bug: clicking Select, and every thumbnail
    selection, called reload(), which clears grid.innerHTML and
    rebuilds every cell — so all thumbnails flickered twice over.
    Selection must update existing cells in place only."""
    lib = (Path(__file__).parent.parent /
           "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ("toggleCellSelection", "syncSelectionUI"):
        assert needle in lib, needle
    sel = lib[lib.index("toggleSelectMode() {"):lib.index("toggleCellSelection")]
    assert "this.reload()" not in sel, "toggleSelectMode still reloads the grid"
    click = lib[lib.index("cell.addEventListener('click'"):lib.index("this.openViewer(idx)")]
    assert "this.reload()" not in click, "select-mode cell click still reloads the grid"


def test_gallery_style_streaming_regression():
    """2026-10-29 side note: Library should load like the Gallery —
    lazy thumbnails via IntersectionObserver, skeleton + fade reveal,
    infinite scroll with a top-up, and a loading guard, instead of
    40 thumbnails at once plus a Load more button."""
    lib = (Path(__file__).parent.parent /
           "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ("IntersectionObserver", "thumb-loading", "thumb-loaded",
                   "maybeTopUp", "dataset.src", "rootMargin"):
        assert needle in lib, needle
    assert "this.loading" in lib


def test_side_panel_chips_not_dropdowns():
    """2026-10-29 meta panel: filters and meta editing live in an
    always-there side panel as tap-to-add / tap-again-to-remove
    chips — not dropdown selects and not a dialog for the grid.
    Applying a side-panel chip updates items/cells in place, never
    a grid reload (flicker regression guard)."""
    lib = (Path(__file__).parent.parent /
           "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ("lib-side", "lib-sidechip", "renderFilterChips",
                   "renderSideMetaChips", "applySideMeta",
                   "updateItemsMetaInPlace", "lib-side-meta-subject"):
        assert needle in lib, needle
    assert '<select id="lib-subject"' not in lib
    assert '<select id="lib-shot"' not in lib
    seg = lib[lib.index("async applySideMeta"):lib.index("async applySideDetail")]
    assert "meta/bulk" in seg and "this.reload()" not in seg


def test_viewer_delete_targets_displayed_variant():
    """2026-10-29 data-loss bug: the ⧉ toggle switches the viewer between a
    final and its version original, but deleteFromViewer() sent item.path
    unconditionally — so cycling to the original and pressing Delete moved
    the FINAL to the pending area (and the original was never touched).
    Delete must target what the viewer is SHOWING, and the confirm label
    must name which one so the operator can see it."""
    lib = (Path(__file__).parent.parent /
           "frontend" / "js" / "modules" / "library.js").read_text()
    assert "deletingOriginal" in lib, "delete no longer distinguishes the displayed variant"
    assert "const targetPath = deletingOriginal ? item.original : item.path" in lib
    assert "Really delete ${which}?" in lib, "confirm label must name the target"
    fn = lib[lib.index("async deleteFromViewer() {"):lib.index("async retagFromViewer")]
    assert "body: JSON.stringify({ path: targetPath })" in fn, "delete still sends the final path"
    assert "path: item.path })" not in fn


# ---- pending deletions + restore (2026-10-29 workorder) --------------------

def test_pending_list_enriched_and_legacy(client, env):
    """GET /pending is enriched: original path, mtime, tags, restorable.
    Legacy pending files (~10 in production, no deleted_soon record)
    are LISTED, unrestorable — never hidden, never a crash."""
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    rel = r.json()["path"]
    client.post("/api/library/pending-delete", json={"path": rel})
    # Legacy file: placed in the pending area by hand, no index record.
    pdir = env["library"] / ".pending-delete"
    (pdir / "legacy.png").write_bytes(_png((5, 5, 5)))
    q = client.get("/api/library/pending").json()
    assert q["count"] == 2
    by_name = {i["name"]: i for i in q["items"]}
    queued = by_name["loose.png"]
    assert queued["path"] == rel
    assert queued["tags"] == ["misc"]
    assert queued["restorable"] is True
    assert queued["mtime"] > 0 and queued["size"] > 0
    legacy = by_name["legacy.png"]
    assert legacy["path"] is None
    assert legacy["tags"] == []
    assert legacy["restorable"] is False


def test_pending_restore_roundtrip_family_survives(client, env):
    """The incident round-trip: delete the final, restore it, and
    the family metadata survives — kind, family_id, original,
    intermediates, recipe — because the last non-deleted index
    record is re-appended verbatim, not a synthetic one."""
    lroot = env["library"]
    (lroot / "proj").mkdir(parents=True, exist_ok=True)
    (lroot / "proj" / "final.png").write_bytes(_png((1, 1, 1)))
    (lroot / "proj" / "final-original.png").write_bytes(_png((2, 2, 2)))
    (lroot / "proj" / "mid.png").write_bytes(_png((3, 3, 3)))
    recs = [
        {"path": "proj/final.png", "tags": ["proj"],
         "promoted_from": "render.png", "ts": "2026-10-24T00:00:00",
         "sha256": "a" * 64},
        {"path": "proj/final-original.png", "tags": ["proj"],
         "promoted_from": "orig.png", "ts": "2026-10-24T00:00:00",
         "sha256": "b" * 64, "kind": "version-original",
         "family_id": "fam123456789"},
        # Family record is LAST non-deleted, carrying intermediates + recipe.
        {"path": "proj/final.png", "tags": ["proj", "hero"],
         "promoted_from": "render.png", "ts": "2026-10-24T00:00:01",
         "sha256": "a" * 64, "kind": "version-family",
         "family_id": "fam123456789", "original": "proj/final-original.png",
         "final": "proj/final.png", "intermediates": ["proj/mid.png"],
         "recipe": "masked-inpaint"},
    ]
    (lroot / ".library-index.jsonl").write_text(
        "\n".join(json.dumps(r) for r in recs) + "\n")
    # Delete the final (the incident), then restore by original path.
    r = client.post("/api/library/pending-delete", json={"path": "proj/final.png"})
    assert r.status_code == 200
    assert not (lroot / "proj" / "final.png").exists()
    q = client.get("/api/library/pending").json()
    assert q["count"] == 1 and q["items"][0]["restorable"] is True
    r = client.post("/api/library/pending/restore", json={"path": "proj/final.png"})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == "proj/final.png"
    assert (lroot / "proj" / "final.png").is_file()
    assert client.get("/api/library/pending").json()["count"] == 0
    # Listing: family survives.
    final = next(i for i in client.get("/api/library/list").json()["items"]
                 if i["path"] == "proj/final.png")
    assert final["kind"] == "version-family"
    assert final["family_id"] == "fam123456789"
    assert final["original"] == "proj/final-original.png"
    assert sorted(final["tags"]) == ["hero", "proj"]
    # Index: the re-appended record IS the family record, verbatim.
    all_recs = [json.loads(l) for l in (lroot / ".library-index.jsonl").read_text().splitlines() if l.strip()]
    last = [x for x in all_recs if x["path"] == "proj/final.png"][-1]
    assert last["intermediates"] == ["proj/mid.png"]
    assert last["recipe"] == "masked-inpaint"
    assert last.get("deleted_soon") is not True


def test_pending_restore_errors(client, env):
    """404 on a missing pending file; 409 when unattributed
    (legacy) or when the destination is occupied — never overwrite."""
    # 404: nothing pending at all.
    r = client.post("/api/library/pending/restore", json={"name": "nope.png"})
    assert r.status_code == 404
    # 409 unattributed: legacy file with no deleted_soon record.
    pdir = env["library"] / ".pending-delete"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "legacy.png").write_bytes(_png((5, 5, 5)))
    r = client.post("/api/library/pending/restore", json={"name": "legacy.png"})
    assert r.status_code == 409
    assert (pdir / "legacy.png").is_file()  # untouched
    # 409 occupied: delete, then promote a NEW file to the same path.
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    rel = r.json()["path"]
    client.post("/api/library/pending-delete", json={"path": rel})
    (env["gallery"] / "loose.png").write_bytes(_png((9, 9, 9)))
    r = client.post("/api/library/promote", json={"path": "loose.png", "tag": "misc"})
    assert r.status_code == 200 and r.json()["path"] == rel
    r = client.post("/api/library/pending/restore", json={"name": "loose.png"})
    assert r.status_code == 409
    # The new occupant survives, the queued original stays queued.
    dest = env["library"] / rel
    assert dest.read_bytes() == _png((9, 9, 9))
    assert (pdir / "loose.png").is_file()
    # /pending/confirm is unchanged: it purges what is left.
    confirm = client.post("/api/library/pending/confirm").json()
    assert confirm["deleted"] == 2  # legacy + the queued original
    assert client.get("/api/library/pending").json()["count"] == 0


# ------------------------------------------------------- Chunk D (2026-11-11)

def _seed_library(client, env, names):
    """Promote gallery sources so the library holds files with distinct
    names; mtime spacing is applied afterwards on the library copies."""
    g = env["gallery"] / "ZengoSoft Face"
    for n in names:
        (g / n).write_bytes(_png())
        client.post("/api/library/promote", json={"path": f"ZengoSoft Face/{n}"})
    lib = env["library"] / "zengosoft"
    files = sorted(lib.glob("*.png"))
    for i, f in enumerate(files):
        import os
        os.utime(f, (1700000000 + i * 100, 1700000000 + i * 100))
    return [f.name for f in files]  # promotion order = alphabetical seeds


def test_library_sort_modes(client, env):
    names = _seed_library(client, env, ["mango.png", "apple.png", "Kiwi.png"])
    def order(sort):
        r = client.get("/api/library/list", params={"sort": sort} if sort else {})
        assert r.status_code == 200
        d = r.json()
        assert d["sort"] == (sort or "new")
        return [i["name"] for i in d["items"]]
    newest_first = ["mango.png", "apple.png", "Kiwi.png"]  # utime loop: alphabetical gets oldest
    assert order("") == newest_first      # default: newest first
    assert order("new") == newest_first
    assert order("old") == list(reversed(newest_first))
    assert order("name") == ["apple.png", "Kiwi.png", "mango.png"]   # case-insensitive
    assert order("name_desc") == ["mango.png", "Kiwi.png", "apple.png"]


def test_library_sort_tag_and_paging(client, env):
    import os
    _seed_library(client, env, ["b.png", "a.png"])
    client.post("/api/library/retag", json={"path": "zengosoft/a.png", "tags": ["alpha"]})
    os.utime(env["library"] / "zengosoft" / "a.png", (1700000500, 1700000500))
    d = client.get("/api/library/list", params={"sort": "tag"}).json()
    assert [i["name"] for i in d["items"]] == ["a.png", "b.png"]  # alpha cluster first
    # offset cursor paging stays correct under a non-default sort
    import backend.routers.library as lib_mod
    old_ps = lib_mod.PAGE_SIZE
    lib_mod.PAGE_SIZE = 1
    try:
        seen, cur = [], 0
        while cur is not None:
            r = client.get("/api/library/list", params={"sort": "name", "cursor": cur})
            j = r.json()
            seen += [i["name"] for i in j["items"]]
            cur = j["next_cursor"]
        assert seen == ["a.png", "b.png"]
    finally:
        lib_mod.PAGE_SIZE = old_ps


def test_library_sort_invalid_400(client, env):
    assert client.get("/api/library/list", params={"sort": "bogus"}).status_code == 400


def test_library_thumb_and_file_cache_headers(client, env):
    """Chunk D perf: the gallery endpoints have carried Cache-Control since
    launch; the library twins silently omitted it, so every Library visit
    re-downloaded every thumbnail. Both must now match the gallery."""
    _seed_library(client, env, ["cachecheck.png"])
    r = client.get("/api/library/thumb", params={"path": "zengosoft/cachecheck.png"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=86400"
    assert r.headers["content-type"].startswith("image/webp")
    r = client.get("/api/library/file", params={"path": "zengosoft/cachecheck.png"})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=3600"
    assert r.headers["content-type"] == "image/png"


def test_library_sort_frontend_wiring():
    """Chunk D: the sort select exists, drives reload, and every list fetch
    passes the current sort through the pure helper."""
    src = (__import__("pathlib").Path(__file__).parent.parent
           / "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ('id="lib-sort"', 'value="name_desc"', 'value="tag"',
                   "this.el.sort.addEventListener('change'",
                   "sort: this.sort"):
        assert needle in src, needle


# ---- Replace in place (2026-11-28) ----------------------------------------
# POST /api/library/replace overwrites an EXISTING final with uploaded
# bytes — the Library half of the explicit Replace flow. Same contract
# as /api/gallery/replace: target must exist (404), never creates a
# file, no -N suffix, uploaded extension must match the target's.

def _lib_replace(client, path, data, filename="new.png"):
    return client.post("/api/library/replace",
                       files={"file": (filename, data, "image/png")},
                       data={"path": path})


@pytest.fixture
def lib_final(env):
    """One promoted-style final under the temp library root."""
    final = env["library"] / "zengosoft" / "a.png"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_bytes(_png((9, 8, 7)))
    return final


def test_library_replace_happy_path(client, env, lib_final):
    new = _png((200, 10, 10))
    assert new != lib_final.read_bytes()
    mtime_before = lib_final.stat().st_mtime_ns
    r = _lib_replace(client, "zengosoft/a.png", new)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["path"] == "zengosoft/a.png" and j["bytes"] == len(new)
    assert lib_final.read_bytes() == new
    assert lib_final.stat().st_mtime_ns > mtime_before
    assert sorted(p.name for p in (env["library"] / "zengosoft").iterdir()) == ["a.png"]
    assert not list((env["library"] / "zengosoft").glob(".*.replace-*"))


def test_library_replace_missing_404(client, env):
    assert _lib_replace(client, "zengosoft/nope.png", _png()).status_code == 404


def test_library_replace_traversal_rejected(client, env):
    assert _lib_replace(client, "../outside/evil.png", _png()).status_code == 400
    assert _lib_replace(client, "/etc/passwd", _png()).status_code == 400


def test_library_replace_ext_mismatch(client, env, lib_final):
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (1, 1, 1)).save(buf, "JPEG")
    r = _lib_replace(client, "zengosoft/a.png", buf.getvalue(), filename="new.jpg")
    assert r.status_code == 400
    assert lib_final.read_bytes() == _png((9, 8, 7))  # untouched


def test_library_replace_unsupported_and_empty(client, env, lib_final):
    assert _lib_replace(client, "zengosoft/a.png", b"GIF89a", filename="new.gif").status_code == 400
    assert _lib_replace(client, "zengosoft/a.png", b"").status_code == 400
    assert lib_final.read_bytes() == _png((9, 8, 7))  # untouched


def test_list_walk_cache_skips_rewalk_and_invalidates(client, env):
    """Library walk cache (2026-12-05): a second identical listing
    re-walks nothing (the scan counter is flat), a new file appears and a
    deleted file disappears (directory-mtime fingerprint), and an
    index-only change (retag) updates tags with no rescan at all."""
    import os
    lroot = env["library"]
    (lroot / "toon").mkdir(parents=True)
    for name, mtime in [("one.png", 1000), ("two.png", 2000)]:
        (lroot / "toon" / name).write_bytes(_png())
        os.utime(lroot / "toon" / name, (mtime, mtime))
        library_mod.append_index({"path": f"toon/{name}", "tags": ["toon"],
                                  "promoted_from": "", "ts": "2026-12-05T00:00:00",
                                  "sha256": "x" * 64})
    scans_before = library_mod._LIB_STATS["scans"]
    r1 = client.get("/api/library/list")
    assert r1.status_code == 200
    assert r1.json()["total"] == 2
    assert [i["name"] for i in r1.json()["items"]] == ["two.png", "one.png"]
    scans_cold = library_mod._LIB_STATS["scans"]
    assert scans_cold > scans_before  # cold: the tree was walked
    # second identical call: no rescan
    r2 = client.get("/api/library/list")
    assert r2.json()["total"] == 2
    assert library_mod._LIB_STATS["scans"] == scans_cold
    # new file appears (its parent directory's mtime moved)
    (lroot / "toon" / "three.png").write_bytes(_png())
    os.utime(lroot / "toon" / "three.png", (3000, 3000))
    r3 = client.get("/api/library/list")
    assert r3.json()["total"] == 3
    assert [i["name"] for i in r3.json()["items"]] == ["three.png", "two.png", "one.png"]
    assert library_mod._LIB_STATS["scans"] > scans_cold
    # deleted file disappears
    (lroot / "toon" / "one.png").unlink()
    r4 = client.get("/api/library/list")
    assert r4.json()["total"] == 2
    assert [i["name"] for i in r4.json()["items"]] == ["three.png", "two.png"]
    # index-only change (retag): tags update with no rescan at all
    scans_now = library_mod._LIB_STATS["scans"]
    r = client.post("/api/library/retag",
                    json={"path": "toon/two.png", "tags": ["toon", "newtag"]})
    assert r.status_code == 200
    r5 = client.get("/api/library/list")
    item = next(i for i in r5.json()["items"] if i["name"] == "two.png")
    assert "newtag" in item["tags"]
    assert library_mod._LIB_STATS["scans"] == scans_now
