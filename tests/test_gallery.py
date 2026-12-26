"""Gallery endpoint tests — listing, path jail, thumbnails, pagination."""

import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.routers import gallery as gallery_mod
from backend.routers import pending as pending_mod


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "gallery"
    (root / "sub").mkdir(parents=True)
    # Newest first: b newer than a.
    for name, mtime in [("a.png", 1000), ("b.jpg", 2000),
                        ("sub/c.png", 3000), ("notes.txt", 4000)]:
        img = Image.new("RGB", (640, 480), (1, 2, 3))
        buf = io.BytesIO()
        img.save(buf, "PNG" if name.endswith("png") else "JPEG")
        f = root / name
        f.write_bytes(buf.getvalue())
        import os
        os.utime(f, (mtime, mtime))
    # Symlink escaping the root.
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"not really an image")
    (root / "escape.png").symlink_to(outside)
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", root)
    monkeypatch.setattr(gallery_mod, "THUMB_CACHE_DIR", tmp_path / ".thumbs")
    return TestClient(app)


def test_list_newest_first(client):
    r = client.get("/api/gallery/list")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["name"] for i in items] == ["b.jpg", "a.png"]  # txt excluded, sub not listed as file
    assert items[0]["width"] == 640 and items[0]["height"] == 480
    assert "sub" in r.json()["subdirs"]


def test_list_subdir(client):
    r = client.get("/api/gallery/list", params={"dir": "sub"})
    assert r.status_code == 200
    assert [i["name"] for i in r.json()["items"]] == ["c.png"]


def test_list_dir_escape(client):
    r = client.get("/api/gallery/list", params={"dir": "../"})
    assert r.status_code == 400
    r = client.get("/api/gallery/list", params={"dir": "/etc"})
    assert r.status_code == 400


def test_file_jail_dotdot(client):
    r = client.get("/api/gallery/file", params={"path": "../secret.png"})
    assert r.status_code == 400


def test_file_jail_absolute(client):
    r = client.get("/api/gallery/file", params={"path": "/etc/passwd"})
    assert r.status_code == 400


def test_file_jail_symlink(client):
    r = client.get("/api/gallery/file", params={"path": "escape.png"})
    assert r.status_code == 400


def test_file_serves(client):
    r = client.get("/api/gallery/file", params={"path": "a.png"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"


def test_thumb_generation_and_cache(client, tmp_path):
    r = client.get("/api/gallery/thumb", params={"path": "a.png"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    im = Image.open(io.BytesIO(r.content))
    assert max(im.size) <= gallery_mod.THUMB_SIZE
    thumbs = list((tmp_path / ".thumbs").glob("*.webp"))
    assert len(thumbs) == 1
    # Second call served from cache (same file count).
    client.get("/api/gallery/thumb", params={"path": "a.png"})
    assert len(list((tmp_path / ".thumbs").glob("*.webp"))) == 1


def test_thumb_jail(client):
    assert client.get("/api/gallery/thumb", params={"path": "../secret.png"}).status_code == 400
    assert client.get("/api/gallery/thumb", params={"path": "/etc/passwd"}).status_code == 400
    assert client.get("/api/gallery/thumb", params={"path": "escape.png"}).status_code == 400


def test_pagination(client):
    r1 = client.get("/api/gallery/list", params={"cursor": ""})
    d1 = r1.json()
    assert d1["next_cursor"] is None  # only 2 files, under PAGE_SIZE

    # Force tiny pages to exercise cursoring.
    import backend.routers.gallery as g
    old = g.PAGE_SIZE
    g.PAGE_SIZE = 1
    try:
        r1 = client.get("/api/gallery/list")
        d1 = r1.json()
        assert [i["name"] for i in d1["items"]] == ["b.jpg"]
        assert d1["next_cursor"]
        r2 = client.get("/api/gallery/list", params={"cursor": d1["next_cursor"]})
        d2 = r2.json()
        assert [i["name"] for i in d2["items"]] == ["a.png"]
        assert d2["next_cursor"] is None
    finally:
        g.PAGE_SIZE = old


def test_bad_cursor(client):
    assert client.get("/api/gallery/list", params={"cursor": "garbage"}).status_code == 400


# ---- pending filter (2026-10-07t) -----------------------------------------

@pytest.fixture
def pclient(client, tmp_path, monkeypatch):
    """Gallery client with a manifest containing b.jpg (newest file)."""
    monkeypatch.setattr(pending_mod, "MANIFEST", tmp_path / "pending.json")
    r = client.post("/api/pending", json={"paths": ["b.jpg"]})
    assert r.json() == {"added": 1, "count": 1}
    return client


def test_list_pending_tag(pclient):
    items = pclient.get("/api/gallery/list").json()["items"]
    assert {i["name"]: i["pending"] for i in items} == {"b.jpg": True, "a.png": False}


def test_list_active_excludes_manifest(pclient):
    names = [i["name"] for i in pclient.get(
        "/api/gallery/list", params={"pending": "active"}).json()["items"]]
    assert names == ["a.png"]


def test_list_pending_only_manifest(pclient):
    names = [i["name"] for i in pclient.get(
        "/api/gallery/list", params={"pending": "pending"}).json()["items"]]
    assert names == ["b.jpg"]


def test_list_pending_bad_value(client):
    assert client.get("/api/gallery/list", params={"pending": "bogus"}).status_code == 400


def test_list_pending_pagination_both_views(pclient):
    """PAGE_SIZE=1: each filtered view paginates over its own file set only."""
    import backend.routers.gallery as g
    old = g.PAGE_SIZE
    g.PAGE_SIZE = 1
    try:
        # Active view: a.png only (b.jpg is in the manifest).
        d1 = pclient.get("/api/gallery/list", params={"pending": "active"}).json()
        assert [i["name"] for i in d1["items"]] == ["a.png"]
        assert d1["next_cursor"] is None
        # Pending view: b.jpg only, same single page.
        d2 = pclient.get("/api/gallery/list", params={"pending": "pending"}).json()
        assert [i["name"] for i in d2["items"]] == ["b.jpg"]
        assert d2["next_cursor"] is None
        # All view still paginates over both, newest first.
        d3 = pclient.get("/api/gallery/list").json()
        assert [i["name"] for i in d3["items"]] == ["b.jpg"]
        d4 = pclient.get("/api/gallery/list", params={"cursor": d3["next_cursor"]}).json()
        assert [i["name"] for i in d4["items"]] == ["a.png"]
    finally:
        g.PAGE_SIZE = old


def test_list_pending_subdir_filter(pclient):
    """Manifest entries outside the listed dir simply never appear."""
    names = [i["name"] for i in pclient.get(
        "/api/gallery/list", params={"dir": "sub", "pending": "active"}).json()["items"]]
    assert names == ["c.png"]


def test_list_excludes_temp_dir(client):
    """ellieedit_tmp at the gallery root is never listed or offered."""
    (gallery_mod.GALLERY_ROOT / "ellieedit_tmp").mkdir(exist_ok=True)
    (gallery_mod.GALLERY_ROOT / "ellieedit_tmp" / "junk.png").write_bytes(b"x")
    r = client.get("/api/gallery/list")
    assert r.status_code == 200
    assert "ellieedit_tmp" not in r.json()["subdirs"]
    assert [i["name"] for i in r.json()["items"]] == ["b.jpg", "a.png"]
    # Deeper inside, a same-named dir is still a normal subdir (root-only filter).
    (gallery_mod.GALLERY_ROOT / "sub" / "ellieedit_tmp").mkdir(exist_ok=True)
    assert "ellieedit_tmp" in client.get(
        "/api/gallery/list", params={"dir": "sub"}).json()["subdirs"]


def test_cleanup_tmp_dir_missing_dir_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(gallery_mod, "TMP_DIR", tmp_path / "nope")
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", tmp_path)
    assert gallery_mod.cleanup_tmp_dir() == 0


def test_cleanup_tmp_dir_deletes_old_keeps_new(tmp_path, monkeypatch):
    import os
    root = tmp_path
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", root)
    tmpd = root / "ellieedit_tmp"
    tmpd.mkdir()
    old, new = tmpd / "old.png", tmpd / "new.png"
    old.write_bytes(b"x")
    new.write_bytes(b"y")
    ancient = time.time() - 25 * 3600
    os.utime(old, (ancient, ancient))
    # Legacy mess at output root: deleted unconditionally.
    legacy = root / "facecycle_repaint_00001_.png"
    legacy.write_bytes(b"z")
    monkeypatch.setattr(gallery_mod, "TMP_DIR", tmpd)
    removed = gallery_mod.cleanup_tmp_dir()
    assert removed == 2
    assert not old.exists() and not legacy.exists()
    assert new.exists()


# ---- pending view is a GLOBAL inbox (2026-10-07u) ---------------------------

@pytest.fixture
def gclient(client, tmp_path, monkeypatch):
    """Root with images in two folders; manifest holds only sub/b.jpg."""
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", tmp_path)
    monkeypatch.setattr(pending_mod, "MANIFEST", tmp_path / "pending.json")
    (tmp_path / "sub").mkdir()
    Image.new("RGB", (4, 4)).save(tmp_path / "sub" / "b.jpg")
    Image.new("RGB", (4, 4)).save(tmp_path / "sub" / "c.jpg")
    (tmp_path / "other").mkdir()
    Image.new("RGB", (4, 4)).save(tmp_path / "other" / "d.jpg")
    r = client.post("/api/pending", json={"paths": ["sub/b.jpg", "other/d.jpg"]})
    assert r.json() == {"added": 2, "count": 2}
    return client


def test_pending_view_ignores_folder(gclient):
    """Pending view is a GLOBAL inbox: the folder dropdown (dir) is ignored —
    manifest images from every folder are listed, always."""
    r = gclient.get("/api/gallery/list",
                    params={"dir": "sub", "pending": "pending"}).json()
    assert {i["path"] for i in r["items"]} == {"sub/b.jpg", "other/d.jpg"}
    r_all = gclient.get("/api/gallery/list", params={"pending": "pending"}).json()
    assert {i["path"] for i in r_all["items"]} == {"sub/b.jpg", "other/d.jpg"}
    # Folder-qualified labels so images spanning folders stay identifiable.
    assert all("/" in i["path"] for i in r["items"])


def test_pending_status_count_matches_grid(gclient):
    """Status-line data source (/api/pending count) == grid count
    (/api/gallery/list?pending=pending from root)."""
    manifest_count = gclient.get("/api/pending").json()["count"]
    grid = gclient.get("/api/gallery/list", params={"pending": "pending"}).json()
    assert len(grid["items"]) == manifest_count == 2
    assert all(i["pending"] for i in grid["items"])


def test_pending_view_survives_pagination(gclient):
    """Manifest paths in mixed folders paginate correctly per-view."""
    import backend.routers.gallery as g
    old = g.PAGE_SIZE
    g.PAGE_SIZE = 1
    try:
        paths, cursor = [], ""
        while True:
            params = {"pending": "pending"}
            if cursor:
                params["cursor"] = cursor
            d = gclient.get("/api/gallery/list", params=params).json()
            paths += [i["path"] for i in d["items"]]
            cursor = d["next_cursor"]
            if not cursor:
                break
        assert set(paths) == {"sub/b.jpg", "other/d.jpg"}
    finally:
        g.PAGE_SIZE = old


def test_list_nested_subdirs_at_depth(client, monkeypatch):
    """Subfolder navigation (2026-10-09e): each depth returns ITS OWN
    subdirs; the tmp dir stays hidden at every level."""
    root = gallery_mod.GALLERY_ROOT
    (root / "zengostyle" / "passes").mkdir(parents=True)
    img = Image.new("RGB", (32, 32))
    buf = io.BytesIO(); img.save(buf, "PNG")
    (root / "zengostyle" / "passes" / "deep.png").write_bytes(buf.getvalue())
    r = client.get("/api/gallery/list", params={"dir": "zengostyle"})
    assert r.status_code == 200
    assert r.json()["subdirs"] == ["passes"]
    r = client.get("/api/gallery/list", params={"dir": "zengostyle/passes"})
    assert r.status_code == 200
    assert [i["name"] for i in r.json()["items"]] == ["deep.png"]
    assert r.json()["subdirs"] == []


# ------------------------------------------------------------ banks (v1.5)

import json as _json


@pytest.fixture
def bank_client(tmp_path, monkeypatch):
    """Primary root + one read-only extra bank + one writable extra bank."""
    primary = tmp_path / "primary"
    home = tmp_path / "home"
    work = tmp_path / "work"
    for root in (primary, home, work):
        root.mkdir(parents=True)
    for root, name in ((primary, "p.png"), (home, "h.png"), (work, "w.png")):
        img = Image.new("RGB", (64, 48), (9, 9, 9))
        buf = io.BytesIO(); img.save(buf, "PNG")
        (root / name).write_bytes(buf.getvalue())
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", primary)
    monkeypatch.setattr(gallery_mod, "THUMB_CACHE_DIR", tmp_path / ".thumbs")
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", _json.dumps([
        {"label": "Home", "root": str(home)},
        {"label": "Work", "root": str(work), "writable": True},
    ]))
    return TestClient(app), primary, home, work


def test_banks_endpoint(bank_client):
    client, _p, _h, _w = bank_client
    r = client.get("/api/gallery/banks")
    assert r.status_code == 200
    banks = {b["id"]: b for b in r.json()["banks"]}
    assert banks["primary"]["writable"] is True
    assert banks["home"]["writable"] is False
    assert banks["work"]["writable"] is True


def test_list_bank_items_carry_bank_fields(bank_client):
    client, _p, _h, _w = bank_client
    r = client.get("/api/gallery/list", params={"bank": "home"})
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    it = items[0]
    assert it["bank"] == "home" and it["bank_label"] == "Home"
    assert it["writable"] is False
    assert it["manifest_key"] == "bank:home:h.png"
    assert r.json()["bank"] == "home"


def test_list_primary_shape_unchanged(bank_client):
    client, _p, _h, _w = bank_client
    r = client.get("/api/gallery/list")
    it = r.json()["items"][0]
    assert it["bank"] == "primary" and it["manifest_key"] == it["path"]


def test_list_bank_unknown_400(bank_client):
    client, _p, _h, _w = bank_client
    assert client.get("/api/gallery/list", params={"bank": "nope"}).status_code == 400


def test_file_bank_serves_and_jails(bank_client):
    client, _p, _h, _w = bank_client
    assert client.get("/api/gallery/file", params={"path": "h.png", "bank": "home"}).status_code == 200
    assert client.get("/api/gallery/file", params={"path": "../h.png", "bank": "home"}).status_code == 400
    assert client.get("/api/gallery/thumb", params={"path": "h.png", "bank": "home"}).status_code == 200


# ------------------------------------------------------- Chunk D (2026-11-11)

def test_gallery_sort_modes(client):
    """Chunk D: server-side sort = new (default) | old | name | name_desc.
    Default order is b.jpg (newer) then a.png; name sorts are case-insensitive."""
    def order(sort):
        params = {"sort": sort} if sort else {}
        d = client.get("/api/gallery/list", params=params).json()
        assert d["sort"] == (sort or "new")
        return [i["name"] for i in d["items"]]
    assert order("") == ["b.jpg", "a.png"]
    assert order("new") == ["b.jpg", "a.png"]
    assert order("old") == ["a.png", "b.jpg"]
    assert order("name") == ["a.png", "b.jpg"]
    assert order("name_desc") == ["b.jpg", "a.png"]


def test_gallery_sort_offset_cursor_paging(client, monkeypatch):
    """Non-default sorts use an integer offset cursor; full walk is exact."""
    import backend.routers.gallery as g
    monkeypatch.setattr(g, "PAGE_SIZE", 1)
    seen, cur = [], ""
    d = {}
    while True:
        params = {"sort": "name"}
        if cur:
            params["cursor"] = cur
        d = client.get("/api/gallery/list", params=params).json()
        seen += [i["name"] for i in d["items"]]
        if not d["next_cursor"]:
            break
        cur = d["next_cursor"]
        assert cur.isdigit()
    assert seen == ["a.png", "b.jpg"]


def test_gallery_sort_invalid_and_bad_cursor(client):
    assert client.get("/api/gallery/list", params={"sort": "bogus"}).status_code == 400
    r = client.get("/api/gallery/list", params={"sort": "name", "cursor": "1000:a.png"})
    assert r.status_code == 400


def test_gallery_sort_frontend_wiring():
    """Chunk D: the gallery sort select exists, drives reload, and the list
    fetch passes sort through on non-default modes only."""
    from pathlib import Path
    src = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    for needle in ('data-act="sort"', 'value="name_desc"',
                   "this.el.sortSel.addEventListener('change'",
                   "if (this.sort !== 'new') p.set('sort', this.sort);"):
        assert needle in src, needle


# ---- Replace in place (2026-11-28) ----------------------------------------
# POST /api/gallery/replace overwrites an EXISTING file with uploaded
# bytes — the explicit Replace flow. Never creates a file, never adds a
# -N suffix, and the uploaded extension must match the target's.

def _png_bytes(color=(9, 9, 9), size=(32, 24), fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, fmt)
    return buf.getvalue()


def _replace(client, path, data, filename="new.png", bank=None):
    fields = {"path": path}
    if bank:
        fields["bank"] = bank
    return client.post("/api/gallery/replace", files={"file": (filename, data, "image/png")}, data=fields)


def test_replace_happy_path_in_place(client, tmp_path):
    import os
    from backend.routers import gallery as gallery_mod
    root = gallery_mod.GALLERY_ROOT
    before = (root / "a.png").read_bytes()
    new = _png_bytes(color=(200, 10, 10))
    assert new != before
    mtime_before = (root / "a.png").stat().st_mtime_ns
    r = _replace(client, "a.png", new)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["ok"] is True and j["path"] == "a.png" and j["bytes"] == len(new)
    # Same path, new bytes, new mtime — and no new file appeared.
    assert (root / "a.png").read_bytes() == new
    assert (root / "a.png").stat().st_mtime_ns > mtime_before
    assert sorted(p.name for p in root.iterdir() if p.is_file()) == [
        "a.png", "b.jpg", "escape.png", "notes.txt"]
    assert not list(root.glob(".*.replace-*"))  # no temp left behind


def test_replace_missing_target_404(client):
    assert _replace(client, "nope.png", _png_bytes()).status_code == 404


def test_replace_traversal_rejected(client):
    assert _replace(client, "../secret.png", _png_bytes()).status_code == 400
    assert _replace(client, "/etc/passwd", _png_bytes()).status_code == 400


def test_replace_unsupported_ext(client):
    r = _replace(client, "a.png", b"GIF89a", filename="new.gif")
    assert r.status_code == 400


def test_replace_ext_mismatch(client):
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), (1, 1, 1)).save(buf, "JPEG")
    r = _replace(client, "a.png", buf.getvalue(), filename="new.jpg")
    assert r.status_code == 400


def test_replace_empty_and_oversized(client):
    assert _replace(client, "a.png", b"").status_code == 400
    big = b"\x89PNG" + b"\x00" * (25 * 1024 * 1024)
    assert _replace(client, "a.png", big).status_code == 400


@pytest.fixture
def replace_bank_client(tmp_path, monkeypatch):
    import json
    home = tmp_path / "home-bank"
    arch = tmp_path / "arch-bank"
    home.mkdir()
    arch.mkdir()
    (home / "h.png").write_bytes(_png_bytes(color=(1, 2, 3)))
    (arch / "a.png").write_bytes(_png_bytes(color=(4, 5, 6)))
    monkeypatch.setenv("ELLIEEDIT_GALLERY_BANKS", json.dumps([
        {"label": "Home", "root": str(home), "writable": True},
        {"label": "Archive", "root": str(arch), "writable": False},
    ]))
    return TestClient(app), home, arch


def test_replace_writable_bank(replace_bank_client):
    client, home, arch = replace_bank_client
    new = _png_bytes(color=(200, 200, 200))
    r = _replace(client, "h.png", new, bank="home")
    assert r.status_code == 200, r.text
    assert (home / "h.png").read_bytes() == new


def test_replace_read_only_bank_rejected(replace_bank_client):
    client, home, arch = replace_bank_client
    r = _replace(client, "a.png", _png_bytes(), bank="archive")
    assert r.status_code == 400
    assert (arch / "a.png").read_bytes() == _png_bytes(color=(4, 5, 6))


def test_replace_unknown_bank(replace_bank_client):
    client, home, arch = replace_bank_client
    r = _replace(client, "h.png", _png_bytes(), bank="nope")
    assert r.status_code == 400


def test_list_dirs_only_returns_structure_without_dims(client, tmp_path):
    """dirs_only fast path (2026-12-05): subdirs + the page's file names,
    no dims, no items — the frontend renders folders + placeholders from
    this, then the normal listing fills dims in. No thumbnails are warmed."""
    r = client.get("/api/gallery/list", params={"dirs_only": "1"})
    assert r.status_code == 200
    j = r.json()
    assert j["subdirs"] == ["sub"]
    assert j["items"] == []
    assert [n["name"] for n in j["names"]] == ["b.jpg", "a.png"]
    assert all("width" not in n and "height" not in n for n in j["names"])
    assert j["names"][0] == {"name": "b.jpg", "path": "b.jpg", "mtime": 2000,
                             "manifest_key": "b.jpg"}
    assert j["next_cursor"] is None
    assert list((tmp_path / ".thumbs").glob("*.webp")) == []
    # the normal path is unchanged by the flag's presence
    r2 = client.get("/api/gallery/list")
    assert [i["name"] for i in r2.json()["items"]] == ["b.jpg", "a.png"]
    assert r2.json()["items"][0]["width"] == 640


def test_list_dirs_only_subdir(client):
    r = client.get("/api/gallery/list", params={"dirs_only": "1", "dir": "sub"})
    assert r.status_code == 200
    j = r.json()
    assert j["subdirs"] == []
    assert [n["name"] for n in j["names"]] == ["c.png"]
    assert j["items"] == []


# ---- G9 multi-select move (2026-12-09) --------------------------------------

def _move_png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "PNG")
    return buf.getvalue()


def test_move_happy_path_and_verify(client):
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub", "items": [{"path": "a.png"}]})
    assert r.status_code == 200
    j = r.json()
    assert j["moved"] == 1
    assert j["results"][0]["ok"] is True
    assert j["results"][0]["dest"] == "sub/a.png"
    root = gallery_mod.GALLERY_ROOT
    assert (root / "sub" / "a.png").is_file()          # verified destination
    assert not (root / "a.png").exists()               # move, not copy


def test_move_prunes_dupe_fingerprint_rows(client, tmp_path, monkeypatch):
    """A verified move prunes the dupe fingerprint cache rows at the OLD
    <bank>:<rel> key (stale after the move) and at the DEST key (a previous
    occupant's row with identical size+mtime would be silently resumed);
    unrelated rows survive. Follows test_dupe_reconcile.py's
    test_fingerprint_cache_rows_pruned seeding pattern."""
    import numpy as np
    from backend import cluster_engine as ce
    from backend import dupe_scan as ds
    from backend.routers import dupe as dupe_mod
    data = tmp_path / ".dupes"
    data.mkdir()
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", data)
    store = ds.HashStore(data / "cache.db")
    store.put("primary:a.png", 10, 1, 123, 456)      # source — must die
    store.put("primary:sub/a.png", 10, 1, 123, 456)  # stale dest key — must die
    store.put("primary:b.jpg", 10, 1, 123, 456)      # bystander — must survive
    store.commit(); store.close()
    store2 = ce.StoreV2(data / "cache.db")
    for key in ("primary:a.png", "primary:sub/a.png", "primary:b.jpg"):
        store2.put(key, 10, 1,
                   {"dhash": 1, "phash": 2, "phash63": ce.Phash63(3),
                    "coarse": np.zeros(ce.COARSE_DIM, np.float32)})
    store2.commit(); store2.close()

    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub", "items": [{"path": "a.png"}]})
    assert r.status_code == 200
    j = r.json()
    assert j["moved"] == 1 and j["results"][0]["dest"] == "sub/a.png"
    assert (gallery_mod.GALLERY_ROOT / "sub" / "a.png").is_file()
    for store in (ds.HashStore(data / "cache.db"),
                  ce.StoreV2(data / "cache.db")):
        try:
            assert store.get("primary:a.png", 10, 1) is None
            assert store.get("primary:sub/a.png", 10, 1) is None
            assert store.get("primary:b.jpg", 10, 1) is not None
        finally:
            store.close()


def test_move_failure_leaves_fingerprint_rows(client, tmp_path, monkeypatch):
    """A failed item never prunes: invalidation only follows a verified move."""
    from backend import dupe_scan as ds
    from backend.routers import dupe as dupe_mod
    data = tmp_path / ".dupes"
    data.mkdir()
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", data)
    store = ds.HashStore(data / "cache.db")
    store.put("primary:gone.png", 10, 1, 123, 456)
    store.commit(); store.close()
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub", "items": [{"path": "gone.png"}]})
    assert r.json()["results"][0]["ok"] is False
    store = ds.HashStore(data / "cache.db")
    try:
        assert store.get("primary:gone.png", 10, 1) is not None
    finally:
        store.close()


def test_move_collision_gets_suffix(client):
    (gallery_mod.GALLERY_ROOT / "sub").mkdir(exist_ok=True)
    (gallery_mod.GALLERY_ROOT / "sub" / "a.png").write_bytes(_move_png_bytes())
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub", "items": [{"path": "a.png"}]})
    assert r.json()["results"][0]["dest"] == "sub/a-1.png"
    assert (gallery_mod.GALLERY_ROOT / "sub" / "a-1.png").is_file()


def test_move_missing_source_reports_per_file(client):
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub", "items": [{"path": "a.png"}, {"path": "gone.png"}]})
    j = r.json()
    assert j["moved"] == 1
    assert j["results"][1]["ok"] is False
    assert "not found" in j["results"][1]["error"]


def test_move_dest_escape_rejected(client):
    r = client.post("/api/gallery/move", json={
        "dest_dir": "../outside", "items": [{"path": "a.png"}]})
    assert r.status_code == 200
    res = r.json()["results"][0]
    assert res["ok"] is False
    assert "escapes" in res["error"]
    assert (gallery_mod.GALLERY_ROOT / "a.png").is_file()   # untouched


def test_move_empty_selection_noop(client):
    r = client.post("/api/gallery/move", json={"dest_dir": "sub", "items": []})
    assert r.status_code == 200
    assert r.json()["moved"] == 0


# ---- New folder + move-to-root/nested (2026-12-17) -------------------------

def test_mkdir_creates_in_current_and_nested(client):
    r = client.post("/api/gallery/mkdir", json={"dir": "", "name": "fresh"})
    assert r.status_code == 200 and r.json()["dir"] == "fresh"
    assert (gallery_mod.GALLERY_ROOT / "fresh").is_dir()
    r = client.post("/api/gallery/mkdir", json={"dir": "sub", "name": "deep"})
    assert r.status_code == 200 and r.json()["dir"] == "sub/deep"
    assert (gallery_mod.GALLERY_ROOT / "sub" / "deep").is_dir()
    # Listing sees it as a subdir.
    assert "fresh" in client.get("/api/gallery/list").json()["subdirs"]


def test_mkdir_validation(client):
    for bad in ["", "  ", "a/b", "a\\b", "..", ".", ".hidden",
                "ellieedit_tmp", "x" * 256]:
        r = client.post("/api/gallery/mkdir", json={"dir": "", "name": bad})
        assert r.status_code == 400, (bad, r.status_code, r.text)
    # Parent traversal / missing parent / unknown bank.
    assert client.post("/api/gallery/mkdir",
                       json={"dir": "../", "name": "x"}).status_code == 400
    assert client.post("/api/gallery/mkdir",
                       json={"dir": "nope", "name": "x"}).status_code == 404
    assert client.post("/api/gallery/mkdir",
                       json={"dir": "", "name": "x", "bank": "nope"}
                       ).status_code == 400


def test_mkdir_exists_is_409(client):
    assert client.post("/api/gallery/mkdir",
                       json={"dir": "", "name": "sub"}).status_code == 409
    assert client.post("/api/gallery/mkdir",
                       json={"dir": "", "name": "a.png"}).status_code == 409


def test_mkdir_readonly_bank_rejected(client, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv(
        "ELLIEEDIT_GALLERY_BANKS",
        '[{"label": "Home", "root": "%s", "writable": false}]' % home)
    r = client.post("/api/gallery/mkdir",
                    json={"dir": "", "name": "x", "bank": "home"})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]
    assert not (home / "x").exists()


def test_move_to_bank_root_and_nested(client):
    # Root dest ('' ) was rejected before 2026-12-17 — the picker's
    # "Bank root" choice could never succeed.
    r = client.post("/api/gallery/move", json={
        "dest_dir": "", "items": [{"path": "sub/c.png"}]})
    assert r.json()["results"][0]["ok"] is True
    assert r.json()["results"][0]["dest"] == "c.png"
    assert (gallery_mod.GALLERY_ROOT / "c.png").is_file()
    # Nested dest two levels down.
    (gallery_mod.GALLERY_ROOT / "sub" / "deep").mkdir()
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub/deep", "items": [{"path": "a.png"}]})
    assert r.json()["results"][0]["dest"] == "sub/deep/a.png"
    assert (gallery_mod.GALLERY_ROOT / "sub" / "deep" / "a.png").is_file()
    # Traversal in the middle still escapes-rejects per file.
    r = client.post("/api/gallery/move", json={
        "dest_dir": "sub/../../outside", "items": [{"path": "b.jpg"}]})
    assert r.json()["results"][0]["ok"] is False
    assert (gallery_mod.GALLERY_ROOT / "b.jpg").is_file()
