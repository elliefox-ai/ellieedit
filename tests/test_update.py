"""Update module tests — preset loading/injection, seeded preset integrity,
saved-prompts CRUD, save-family."""

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

import backend.routers.gallery as gallery_mod
import backend.routers.library as library_mod
import backend.routers.update as update_mod
from backend.main import app


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Preset loading
# ---------------------------------------------------------------------------

def test_presets_list_two_seeded():
    presets = {p["file"]: p for p in update_mod.load_presets()}
    assert "zengostyle-transform.json" in presets
    assert "plain-transform.json" in presets
    for p in presets.values():
        assert p["name"] and isinstance(p["description"], str)


def test_preset_endpoint(tmp_path, monkeypatch, client):
    monkeypatch.setattr(update_mod, "WORKFLOWS_DIR", tmp_path)
    r = client.get("/api/update/presets")
    assert r.status_code == 200
    assert r.json()["presets"] == []
    (tmp_path / "x.json").write_text('{"name":"X","graph":{},"params":{}}')
    assert client.get("/api/update/presets").json()["presets"][0]["file"] == "x.json"


def test_preset_jail(client):
    assert client.get("/api/update/presets").status_code == 200
    with pytest.raises(Exception):
        update_mod.load_preset("../backend/main.py")
    with pytest.raises(Exception):
        update_mod.load_preset("missing.json")


# ---------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------

def test_build_run_graph_injection():
    preset = update_mod.load_preset("plain-transform.json")
    wf = update_mod.build_run_graph(preset, "uploaded.png", "a cat", 12345)
    assert wf["466"]["inputs"]["image"] == "uploaded.png"
    assert wf["268"]["inputs"]["seed"] == 12345
    assert wf["113"]["inputs"]["text"] == "a cat"
    # originals untouched
    assert preset["graph"]["466"]["inputs"]["image"] == "__IMAGE__"
    assert preset["graph"]["268"]["inputs"]["seed"] == 0


def test_output_prefix_forced():
    for f in ("plain-transform.json", "zengostyle-transform.json"):
        preset = update_mod.load_preset(f)
        wf = update_mod.build_run_graph(preset, "i.png", "p", 1)
        for node in wf.values():
            if node.get("class_type") == "SaveImage":
                assert node["inputs"]["filename_prefix"] == "ellieedit_tmp/update"


def test_build_run_graph_bad_node(tmp_path):
    bad = {"name": "bad", "graph": {"1": {"class_type": "X", "inputs": {}}},
           "params": {"image": {"node": "9", "input": "image"},
                      "seed": {"node": "1", "input": "seed"},
                      "prompt": {"node": "1", "input": "text"}}}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    import backend.routers.update as u
    old = u.WORKFLOWS_DIR
    u.WORKFLOWS_DIR = tmp_path
    try:
        with pytest.raises(Exception):
            u.build_run_graph(u.load_preset("bad.json"), "i", "p", 1)
    finally:
        u.WORKFLOWS_DIR = old


# ---------------------------------------------------------------------------
# Seeded preset integrity
# ---------------------------------------------------------------------------

CHAIN = [("322", 0.1, -0.1), ("326", 0.8, -0.1), ("464", 0.3, -0.1), ("323", 0.6, -0.1)]


def test_zengo_lora_chain_intact():
    g = update_mod.load_preset("zengostyle-transform.json")["graph"]
    prev_model, prev_clip = "118", "117"
    for node, sm, sc in CHAIN:
        inp = g[node]
        assert inp["class_type"] == "LoraLoader"
        assert inp["inputs"]["strength_model"] == sm
        assert inp["inputs"]["strength_clip"] == sc
        assert inp["inputs"]["model"] == [prev_model, 0]
        # LoraLoader outputs clip on slot 1; UNET/CLIP loaders on slot 0
        assert inp["inputs"]["clip"] == [prev_clip, 1 if prev_clip != "117" else 0]
        prev_model, prev_clip = node, node


def test_plain_zero_lora_loaders():
    g = update_mod.load_preset("plain-transform.json")["graph"]
    loras = [k for k, v in g.items() if v["class_type"] == "LoraLoader"]
    assert loras == []
    # model/clip come straight from the UNET/CLIP loaders
    assert g["124"]["inputs"]["model"] == ["118", 0]
    assert g["113"]["inputs"]["clip"] == ["117", 0]
    # no prompt language nodes survive
    for gone in ("322", "326", "464", "323", "320", "480", "469"):
        assert gone not in g


def test_zengo_prompt_append_order():
    """Style block (480) is string_a, page prompt box (469) is string_b —
    style text first, user text appended after."""
    preset = update_mod.load_preset("zengostyle-transform.json")
    g = preset["graph"]
    concat = g["320"]["inputs"]
    assert concat["string_a"] == ["480", 0]
    assert concat["string_b"] == ["469", 0]
    # 480 carries the verbatim style block; 469 is the injected placeholder
    assert "__PROMPT__" not in g["480"]["inputs"]["string"]
    assert g["469"]["inputs"]["string"] == "__PROMPT__"
    assert preset["params"]["prompt"]["node"] == "469"
    # positive encode consumes the concat
    assert g["113"]["inputs"]["text"] == ["320", 0]


def test_both_presets_keep_getimagesize_chain():
    """Dimensions follow the source at runtime: GetImageSize (110) feeds the
    latent (112) and scheduler (125) — no hardcoded width/height."""
    for f in ("plain-transform.json", "zengostyle-transform.json"):
        g = update_mod.load_preset(f)["graph"]
        assert g["110"]["class_type"] == "GetImageSize"
        assert g["112"]["inputs"]["width"] == ["110", 0]
        assert g["112"]["inputs"]["height"] == ["110", 1]
        assert g["125"]["inputs"]["width"] == ["110", 0]


# ---------------------------------------------------------------------------
# Saved prompts CRUD
# ---------------------------------------------------------------------------

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(update_mod, "SAVED_PROMPTS_PATH", tmp_path / "saved-prompts.json")
    return update_mod


def test_saved_prompts_crud(store):
    assert update_mod.list_prompts() == []
    update_mod.add_prompt("B style", "line two\nline three")
    update_mod.add_prompt("alpha", "first")
    names = [e["name"] for e in update_mod.list_prompts()]
    assert names == ["alpha", "B style"]  # sorted, case-insensitive
    update_mod.add_prompt("alpha", "replaced")  # upsert by name
    entries = update_mod.list_prompts()
    assert len(entries) == 2
    assert entries[0]["text"] == "replaced"
    update_mod.delete_prompt("alpha")
    assert [e["name"] for e in update_mod.list_prompts()] == ["B style"]
    with pytest.raises(Exception):
        update_mod.add_prompt("  ", "x")


def test_saved_prompts_endpoints(store, client):
    r = client.post("/api/update/prompts",
                    json={"name": "night", "text": "dark scene"})
    assert r.status_code == 200
    assert [p["name"] for p in r.json()["prompts"]] == ["night"]
    assert client.get("/api/update/prompts").json()["prompts"][0]["text"] == "dark scene"
    r = client.request("DELETE", "/api/update/prompts?name=night")
    assert r.json()["prompts"] == []


# ---------------------------------------------------------------------------
# Run endpoint through a fixture Comfy server (real submit path, no GPU)
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_comfy(tmp_path, monkeypatch, roots):
    """Fixture Comfy + temp gallery root; mimics the real shared output root
    (Comfy writes outputs into GALLERY_ROOT/ellieedit_tmp)."""
    from backend import comfy as comfy_mod
    from tests.fake_comfy import start_fake_comfy
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    fake = start_fake_comfy(output_dir=groot)
    # Both names must point at the fake: _execute_run uploads through
    # comfy._comfy_upload (reads backend.comfy.COMFY_URL) but submits /
    # polls / fetches through update.py's own helpers (read update.COMFY_URL,
    # a copy taken at import). Patching only update's copy sent the upload
    # to the real Comfy box (100.115.117.53:8188), which from a VM without
    # Tailscale closes the connection without a response — RemoteDisconnected
    # before the fake ever saw a request.
    monkeypatch.setattr(update_mod, "COMFY_URL", fake.url)
    monkeypatch.setattr(comfy_mod, "COMFY_URL", fake.url)
    yield fake
    fake.stop()


def _png_bytes():
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def test_run_plain_via_fixture_server(fake_comfy, client):
    r = client.post("/api/update/run", json={
        "preset": "plain-transform.json", "path": "src.png",
        "prompt": "a cat on a roof", "random": False, "seed": 999})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["seed"] == 999
    assert data["render_path"] == "ellieedit_tmp/update_00001_.png"
    assert data["image"].startswith("data:image/png;base64,")
    g = fake_comfy.graphs[-1]
    assert g["113"]["inputs"]["text"] == "a cat on a roof"
    assert g["268"]["inputs"]["seed"] == 999
    assert sum(1 for n in g.values() if n["class_type"] == "LoraLoader") == 0


def test_run_zengo_random_seed_via_fixture_server(fake_comfy, client):
    r = client.post("/api/update/run", json={
        "preset": "zengostyle-transform.json", "path": "src.png",
        "prompt": "user text", "random": True})
    assert r.status_code == 200
    data = r.json()
    assert isinstance(data["seed"], int) and data["seed"] > 0
    g = fake_comfy.graphs[-1]
    assert g["268"]["inputs"]["seed"] == data["seed"]
    assert g["469"]["inputs"]["string"] == "user text"  # appended after 480
    assert g["480"]["inputs"]["string"].startswith(
        "depict this in a strong flatdeep style")  # style block verbatim
    assert sum(1 for n in g.values() if n["class_type"] == "LoraLoader") == 4


def test_run_unknown_preset_404(fake_comfy, client):
    r = client.post("/api/update/run", json={
        "preset": "nope.json", "path": "src.png", "prompt": "x", "random": True})
    assert r.status_code == 404


def test_run_missing_source_404(fake_comfy, client):
    r = client.post("/api/update/run", json={
        "preset": "plain-transform.json", "path": "gone.png",
        "prompt": "x", "random": True})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# save-family
# ---------------------------------------------------------------------------

@pytest.fixture
def roots(tmp_path, monkeypatch):
    groot, droot, lroot = tmp_path / "gallery", tmp_path / "dupes", tmp_path / "library"
    groot.mkdir(); droot.mkdir(); lroot.mkdir()
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", groot)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lroot)
    monkeypatch.setattr(update_mod, "_library_mod", library_mod)
    return groot, lroot


def make_png(p: Path):
    from PIL import Image
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), (200, 10, 10)).save(p)


def test_save_family(roots, client):
    groot, lroot = roots
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    make_png(groot / "original.png")
    r = client.post("/api/update/save-family", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "original_path": "original.png",
        "tag": "zengosoft"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["tags"] == ["zengosoft"]
    assert (lroot / data["final"]).is_file()
    assert (lroot / data["original"]).is_file()
    # original sits next to the final, named for it
    assert Path(data["original"]).parent == Path(data["final"]).parent
    assert "-original" in Path(data["original"]).name
    recs = [json.loads(l) for l in
            (lroot / ".library-index.jsonl").read_text().splitlines() if l.strip()]
    fam = [r for r in recs if r.get("kind") == "version-family"]
    assert len(fam) == 1
    assert fam[0]["final"] == data["final"]
    assert fam[0]["original"] == data["original"]
    kinds = {r["path"]: r.get("kind") for r in recs}
    assert kinds[data["original"]] == "version-original"


def test_save_family_rejects_escape(roots, client):
    r = client.post("/api/update/save-family", json={
        "render_path": "../../../etc/passwd", "original_path": "x.png", "tag": "t"})
    assert r.status_code in (400, 404)


# -------------------------------------------------- Update masked inpaint
# (2026-10-24): async jobs + Klein inpaint recipe on Puppet's engine.

def _poll_job(client, jid, tries=100):
    import time as _t
    for _ in range(tries):
        r = client.get(f"/api/update/jobs/{jid}")
        assert r.status_code == 200, r.text
        job = r.json()
        if job["status"] in ("done", "error"):
            return job
        _t.sleep(0.05)
    raise AssertionError(f"job {jid} never finished")


def _mask_b64(white=True, size=16):
    import base64, io
    from PIL import Image
    im = Image.new("L", (size, size), 255 if white else 0)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_run_async_flow(roots, client, monkeypatch):
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    (groot / "out.png").write_bytes(_png_bytes())
    monkeypatch.setattr(update_mod._comfy, "_comfy_upload", lambda b, n: "src.png")
    monkeypatch.setattr(update_mod, "comfy_submit", lambda wf: "pid1")
    monkeypatch.setattr(update_mod, "comfy_poll",
                        lambda pid: {"filename": "out.png", "subfolder": "", "type": "output"})
    monkeypatch.setattr(update_mod, "comfy_fetch_image", lambda im: _png_bytes())
    r = client.post("/api/update/run-async", json={
        "preset": "plain-transform.json", "path": "src.png",
        "prompt": "a cat", "random": False, "seed": 7})
    assert r.status_code == 200, r.text
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "done", job
    res = job["result"]
    assert res["seed"] == 7 and res["render_path"] == "out.png"
    assert res["recipe"] == "plain-transform.json" and res["masked"] is False
    assert res["image"].startswith("data:image/png;base64,")
    assert client.get("/api/update/jobs/nope").status_code == 404


def test_inpaint_async_flow_bounded_write(roots, client, monkeypatch):
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    seen = []
    def fake_inpaint(image_b64, mask_b64, prompt, denoise=0.45, seed=0, timeout=600):
        seen.append((prompt, denoise, seed))
        return _png_bytes()
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein", fake_inpaint)
    upd_dir = groot / "ellieedit_tmp" / "update"
    before = len(list(upd_dir.iterdir())) if upd_dir.is_dir() else 0
    r = client.post("/api/update/inpaint-async", json={
        "path": "src.png", "prompt": "a red door", "mask_b64": _mask_b64(),
        "denoise": 0.5, "random": False, "seed": 42})
    assert r.status_code == 200, r.text
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "done", job
    res = job["result"]
    assert res["seed"] == 42 and res["denoise"] == 0.5
    assert res["recipe"] == "masked-inpaint" and res["masked"] is True
    assert seen[0][0] == "a red door"
    # Exactly ONE bounded result write — no per-poll/per-attempt temp files.
    assert len(list(upd_dir.iterdir())) - before == 1
    assert (groot / res["render_path"]).is_file()


def test_inpaint_workflow_routing(roots, client, monkeypatch):
    """body.workflow picks the mask engine: klein_9b_v2 -> the two-reference
    9B v2 graph, default/legacy -> comfy_inpaint_klein (backward compat)."""
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    seen = []
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein",
                        lambda *a, **k: (seen.append("klein-4b"), _png_bytes())[1])
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein_9b_v2",
                        lambda *a, **k: (seen.append("klein_9b_v2"), _png_bytes())[1])
    for wf, expect in (("klein_9b_v2", "klein_9b_v2"), (None, "klein-4b"),
                       ("klein", "klein-4b")):
        seen.clear()
        payload = {"path": "src.png", "prompt": "x", "mask_b64": _mask_b64(),
                   "random": False, "seed": 1}
        if wf is not None:
            payload["workflow"] = wf
        r = client.post("/api/update/inpaint-async", json=payload)
        assert r.status_code == 200, r.text
        job = _poll_job(client, r.json()["job_id"])
        assert job["status"] == "done", job
        assert seen == [expect]
        assert job["result"]["workflow"] == expect


def test_inpaint_loras_pass_through_and_fence(roots, client, monkeypatch):
    """Shared LoRA stack reaches the mask engine; same fence as generate."""
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    seen = {}
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein",
                        lambda *a, **k: (seen.update(k), _png_bytes())[1])
    loras = [{"name": "_Flux2Klein/a.safetensors", "strength_model": 0.7}]
    r = client.post("/api/update/inpaint-async", json={
        "path": "src.png", "prompt": "x", "mask_b64": _mask_b64(),
        "random": False, "seed": 1, "loras": loras})
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "done", job
    assert seen["loras"] == loras
    # Strength fence: job errors, engine never called with it.
    seen.clear()
    r = client.post("/api/update/inpaint-async", json={
        "path": "src.png", "prompt": "x", "mask_b64": _mask_b64(),
        "loras": [{"name": "a.safetensors", "strength_model": 9}]})
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "error" and "strength" in job["error"]


def test_inpaint_empty_mask_rejected(roots, client, monkeypatch):
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein",
                        lambda *a, **k: _png_bytes())
    r = client.post("/api/update/inpaint-async", json={
        "path": "src.png", "prompt": "x", "mask_b64": _mask_b64(white=False),
        "random": True})
    assert r.status_code == 200
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "error"
    assert "empty" in job["error"]


def test_mask_normalize_and_decode():
    import base64, io
    from PIL import Image
    src = _png_bytes()  # 16x16
    # 8x8 white mask resizes to the 16x16 source.
    buf = io.BytesIO()
    Image.new("L", (8, 8), 255).save(buf, "PNG")
    out = update_mod._normalize_mask(buf.getvalue(), src)
    with Image.open(io.BytesIO(base64.b64decode(out))) as im:
        assert im.size == (16, 16) and im.mode == "L"
    with pytest.raises(Exception):
        update_mod._decode_mask("not-base64!!")
    black_raw = base64.b64decode(_mask_b64(white=False).split(",", 1)[1])
    with pytest.raises(Exception):
        update_mod._normalize_mask(black_raw, src)


def test_mask_normalize_feathers_edges():
    """Feather contract (2026-12-17): the painted mask is grown and
    blurred before it ships — soft boundary values exist so
    composite_back's Image.composite alpha-blends instead of cutting
    a crisp seam at the brush stroke."""
    import base64, io
    from PIL import Image
    src_buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 120, 200)).save(src_buf, "PNG")
    src = src_buf.getvalue()
    # Hard-edged white square, half the canvas: feathering must turn
    # the boundary into a gradient, never leave a pure 0/255 cut.
    buf = io.BytesIO()
    m = Image.new("L", (64, 64), 0)
    for x in range(64):
        for y in range(64):
            if 16 <= x < 48 and 16 <= y < 48:
                m.putpixel((x, y), 255)
    m.save(buf, "PNG")
    out = update_mod._normalize_mask(buf.getvalue(), src)
    with Image.open(io.BytesIO(base64.b64decode(out))) as im:
        vals = list(im.getdata())
    mids = [255 if v >= 128 else 0 for v in vals]
    soft = sum(1 for v in vals if 0 < v < 255)
    assert soft > 0, "feathered mask should contain intermediate values"
    # Interior stays fully regenerate; corners stay overwhelmingly
    # preserve (blur bleeds a little — that's the feather, and
    # composite_back alpha-blends it).
    assert vals[0] < 64 and mids[32 * 64 + 32] == 255


def test_comfy_upload_disk_hint(monkeypatch):
    import io as _io
    import urllib.error
    import backend.comfy as comfy_mod
    def boom(req, timeout=60):
        raise urllib.error.HTTPError(
            req.full_url, 500, "Internal Server Error", {},
            _io.BytesIO(b"Server got itself in trouble"))
    monkeypatch.setattr(comfy_mod.urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError) as ei:
        comfy_mod._comfy_upload(b"fake", "x.png")
    assert "full" in str(ei.value) and "drive" in str(ei.value)


def test_save_family_recipe_noted(roots, client):
    groot, lroot = roots
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    make_png(groot / "original.png")
    r = client.post("/api/update/save-family", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "original_path": "original.png", "tag": "zengosoft",
        "recipe": "masked-inpaint", "masked": True})
    assert r.status_code == 200, r.text
    recs = [json.loads(l) for l in
            (lroot / ".library-index.jsonl").read_text().splitlines() if l.strip()]
    fam = next(x for x in recs if x.get("kind") == "version-family")
    assert fam["recipe"] == "masked-inpaint" and fam["masked"] is True


def test_save_back_overwrites_source_in_place(roots, client):
    groot, lroot = roots
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    src = groot / "original.png"
    make_png(src)
    before = src.read_bytes()
    r = client.post("/api/update/save-back", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "original.png"})
    assert r.status_code == 200, r.text
    assert r.json()["overwritten"] == "original.png"
    # Same bytes in this fixture (both 16x16 red), but the file count
    # must not grow: save-back creates no new file.
    assert sorted(p.name for p in groot.iterdir() if p.is_file()) == ["original.png"]
    assert not list(lroot.iterdir())


def test_save_back_rejects_escape_and_library_finals(roots, client):
    groot, lroot = roots
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    r = client.post("/api/update/save-back", json={
        "render_path": "../../../etc/passwd", "source_path": "original.png"})
    assert r.status_code in (400, 404)
    make_png(lroot / "final.png")
    r = client.post("/api/update/save-back", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "final.png"})
    # resolve_source finds the gallery file first only if it exists;
    # here the only final.png is under library, so the library guard fires.
    assert r.status_code in (404, 409), r.text


def test_save_new_creates_unique_version(roots, client):
    groot, lroot = roots
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    make_png(groot / "original.png")
    r = client.post("/api/update/save-new", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "original.png"})
    assert r.status_code == 200, r.text
    new_path = r.json()["new_path"]
    assert new_path != "original.png"
    assert (groot / new_path).is_file()


def test_save_new_uses_render_suffix_not_source_suffix(roots, client):
    """Pin (2026-11-28): the save-back borrows the RENDER's extension,
    never the source's — a PNG render saved next to 2736.jpg must land
    as 2736-update.png, not a PNG disguised as 2736-update.jpg."""
    groot, _ = roots
    make_png(groot / "ellieedit_tmp" / "update_00002_.png")
    (groot / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0 fake jpeg")
    r = client.post("/api/update/save-new", json={
        "render_path": "ellieedit_tmp/update_00002_.png",
        "source_path": "photo.jpg"})
    assert r.status_code == 200, r.text
    new_path = r.json()["new_path"]
    assert new_path.endswith("-update.png"), new_path
    assert not (groot / "photo-update.jpg").exists()
    # Issue #14 A2: the saved file carries the embedded provenance
    # record, so its bytes differ from the render — but it must still
    # be the same image (same pixels) with the recipe embedded.
    from PIL import Image
    saved = groot / "photo-update.png"
    render = groot / "ellieedit_tmp" / "update_00002_.png"
    assert Image.open(saved).convert("RGB").tobytes() == \
        Image.open(render).convert("RGB").tobytes()
    from backend.provenance_embed import read_embedded_record
    assert read_embedded_record(saved) is not None


def test_save_new_preserves_source_metadata(roots, client):
    """Pin (2026-12-10): Save New duplicates the source's generation
    metadata into the new sibling under `original_*` keywords — the
    source is NOT consumed here, so its bytes must be untouched and the
    original_* chunks land only on the new file. The provenance embed
    runs last (parent_image set); no original_ellieedit_provenance
    leaks from the source's own record."""
    import io
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    from backend.provenance_embed import read_embedded_record, _png_chunks

    def png_with_chunks(path, chunks, color):
        info = PngInfo()
        for k, v in chunks.items():
            info.add_text(k, v)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), color).save(path, "PNG", pnginfo=info)

    def read_texts(path):
        data = path.read_bytes()
        out = {}
        for ctype, _s, dstart, dend, _e in _png_chunks(data):
            if ctype == b"tEXt":
                raw = data[dstart:dend]
                nul = raw.find(b"\x00")
                out[raw[:nul].decode("latin-1")] = raw[nul + 1:]
        return out

    groot, _lroot = roots
    render = groot / "ellieedit_tmp" / "update_00001_.png"
    png_with_chunks(render, {"prompt": "render-prompt"}, (10, 10, 240))
    src = groot / "original.png"
    src_before = None
    png_with_chunks(src, {"prompt": "old-comfy-graph",
                          "parameters": "Steps: 20, Sampler: euler",
                          "ellieedit_provenance": '{"version":1}'},
                    (200, 10, 10))
    src_before = src.read_bytes()
    r = client.post("/api/update/save-new", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "original.png"})
    assert r.status_code == 200, r.text
    new_path = r.json()["new_path"]
    dest = groot / new_path
    assert dest.is_file()

    # source file untouched — Save New duplicates, it never consumes
    assert src.read_bytes() == src_before

    texts = read_texts(dest)
    # source metadata carried under original_* (no double-prefix on a
    # chained source already bearing original_* chunks)
    assert texts["original_prompt"] == b"old-comfy-graph"
    assert texts["original_parameters"] == b"Steps: 20, Sampler: euler"
    assert "original_original_prompt" not in texts
    assert "original_ellieedit_provenance" not in texts
    # render's own standard keywords intact
    assert texts["prompt"] == b"render-prompt"
    # provenance record present, last word on its own keyword only
    rec = read_embedded_record(dest)
    assert rec is not None and rec.get("source_module") == "update-save-new"
    assert rec.get("parent_image")


def test_save_new_chained_source_and_parent_is_source(roots, client):
    """Pin (2026-12-10): chained sources pass existing original_*
    through unchanged (oldest wins), and when the render's parent IS
    its source, harvest still yields the raw workflow under
    original_workflow alongside the summarized carry_fields — no
    keyword collision between original_* and ellieedit_provenance."""
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    from backend.provenance_embed import read_embedded_record, _png_chunks

    def png_with_chunks(path, chunks, color):
        info = PngInfo()
        for k, v in chunks.items():
            info.add_text(k, v)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), color).save(path, "PNG", pnginfo=info)

    def read_texts(path):
        data = path.read_bytes()
        out = {}
        for ctype, _s, dstart, dend, _e in _png_chunks(data):
            if ctype == b"tEXt":
                raw = data[dstart:dend]
                nul = raw.find(b"\x00")
                out[raw[:nul].decode("latin-1")] = raw[nul + 1:]
        return out

    groot, _lroot = roots
    # chained: source already carries original_* from an earlier save
    render = groot / "ellieedit_tmp" / "update_00001_.png"
    png_with_chunks(render, {"workflow": "render-workflow"}, (10, 10, 240))
    src = groot / "chain.png"
    png_with_chunks(src, {"workflow": "newer-workflow",
                          "original_workflow": b"oldest-workflow".decode(),
                          "original_prompt": "oldest-prompt"},
                    (200, 10, 10))
    r = client.post("/api/update/save-new", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "chain.png"})
    assert r.status_code == 200, r.text
    dest = groot / r.json()["new_path"]
    texts = read_texts(dest)
    # existing originals pass through unchanged; source's own workflow
    # is prefixed, never overwriting the carried oldest original
    assert texts["original_workflow"] == b"oldest-workflow"
    assert texts["original_prompt"] == b"oldest-prompt"
    # no double prefix anywhere
    assert not any(k.startswith("original_original_") for k in texts)
    rec = read_embedded_record(dest)
    assert rec is not None


def test_save_new_dupe_member_root_returns_resolvable_path(tmp_path, monkeypatch):
    """PR #12 review fix: a dupe save next to a source under an
    allowlisted member root outside DUPE_ROOT must not return a bare
    filename — that would resolve under DUPE_ROOT, to a different file
    or none. It returns the absolute path, which the dupe jail accepts
    for member-root files, so the returned value re-resolves to the
    file that was actually written."""
    import backend.routers.dupe as dupe_mod
    groot = tmp_path / "gallery"
    droot = tmp_path / "dupes"
    gather = tmp_path / "gather"
    for d in (groot, droot, gather):
        d.mkdir()
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", groot)
    monkeypatch.setattr(dupe_mod, "DUPE_ROOT", droot)
    monkeypatch.setattr(dupe_mod, "DUPE_MEMBER_ROOTS", [droot, gather])
    make_png(groot / "ellieedit_tmp" / "update_00001_.png")
    src = gather / "staging" / "original.png"
    make_png(src)
    data = update_mod.save_new(
        "ellieedit_tmp/update_00001_.png", str(src))
    assert data["root"] == "dupe"
    assert data["new_path"] != src.name
    assert Path(data["new_path"]).is_file()
    assert Path(data["new_path"]).parent == src.parent
    # The returned value re-resolves through the dupe jail itself.
    assert dupe_mod.jailed(data["new_path"]) == Path(data["new_path"]).resolve()


def test_update_save_base_mask_send_frontend_wiring():
    """Update save/base/mask/Send To (issues #7/#8/#9): three-way save
    dialog, Set viewed as base + permanent indicator, travelling mask
    with size check, and the existing shared Send To menu — and the
    old Swap button is gone."""
    upd = (REPO / "frontend" / "js" / "modules" / "update.js").read_text()
    for needle in ('upd-set-base', 'Set viewed as base', 'upd-base-ind',
                   'Viewing entry', 'upd-save-overwrite', 'upd-save-new',
                   'upd-save-promote', '/api/update/save-back',
                   '/api/update/save-new', 'upd-mask-reapply',
                   'Re-apply last mask', 'createSendMenu',
                   "target: 'facecycle'", "target: 'filters'",
                   'upd-forward', 'No base set yet'):
        assert needle in upd, needle
    # Stage 3: the FoxDen send target is retired (Studio-bound handoff died
    # with the merged tab); Puppet/FaceCycle/Filters entries remain.
    assert "target: 'foxden'" not in upd
    assert 'data-act="upd-swap"' not in upd
    assert 'no base yet' not in upd
    stack = (REPO / "frontend" / "js" / "modules" / "update-stack.js").read_text()
    assert 'setViewedAsBase' in stack and 'selectEntry' in stack


def test_update_inpaint_frontend_wiring():
    """Update masked inpaint (2026-10-24): mask editor, masked recipe,
    async submit/poll, denoise slider; FoxDen viewer exposes Update."""
    upd = (REPO / "frontend" / "js" / "modules" / "update.js").read_text()
    for needle in ('upd-mask-canvas', 'inpaint-async', 'run-async',
                   'pollJob', '__masked_inpaint', 'upd-denoise',
                   'masked-inpaint', 'paint a region to regenerate first'):
        assert needle in upd, needle
    fx = (REPO / "frontend" / "js" / "modules" / "foxden.js").read_text()
    # Stage 3: FoxDen's send-to-Update entry is retired (output-becomes-working);
    # the Puppet/FaceCycle send entries survive on the shared bus.
    assert "target: 'update'" not in fx
    assert "target: 'facecycle'" in fx and "target: 'puppet'" in fx


# ---------------------------------------------------------------------------
# Update tab redesign (2026-10-29): comparer opt-in, mask overlay fix,
# P0 bugs, EXIF orientation, stored-render warning.
# ---------------------------------------------------------------------------

def _rotated_jpeg_bytes():
    """20x10 JPEG with EXIF orientation 6 (rotate 90 CW): displayed 10x20."""
    import io
    from PIL import Image
    buf = io.BytesIO()
    im = Image.new("RGB", (20, 10), (10, 120, 200))
    exif = Image.Exif()
    exif[274] = 6
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_normalize_mask_exif_orientation():
    import base64, io
    from PIL import Image
    src = _rotated_jpeg_bytes()
    # Oriented source is 10x20; a mask painted on the displayed image is too.
    buf = io.BytesIO()
    Image.new("L", (10, 20), 255).save(buf, "PNG")
    out = update_mod._normalize_mask(buf.getvalue(), src)
    with Image.open(io.BytesIO(base64.b64decode(out))) as im:
        assert im.size == (10, 20), im.size
    # And the oriented source itself is 10x20, not the stored 20x10.
    with Image.open(io.BytesIO(update_mod._oriented_png(src))) as im:
        assert im.size == (10, 20), im.size


def test_inpaint_uses_oriented_source(roots, client, monkeypatch):
    import base64, io
    from PIL import Image
    groot, _lroot = roots
    (groot / "src.jpg").write_bytes(_rotated_jpeg_bytes())
    seen = []
    def fake_inpaint(image_b64, mask_b64, prompt, denoise=0.45, seed=0, timeout=600):
        seen.append(image_b64)
        return _png_bytes()
    monkeypatch.setattr(update_mod._comfy, "comfy_inpaint_klein", fake_inpaint)
    r = client.post("/api/update/inpaint-async", json={
        "path": "src.jpg", "prompt": "x", "mask_b64": _mask_b64(),
        "random": False, "seed": 1})
    assert r.status_code == 200, r.text
    job = _poll_job(client, r.json()["job_id"])
    assert job["status"] == "done", job
    with Image.open(io.BytesIO(base64.b64decode(seen[0]))) as im:
        assert im.size == (10, 20), im.size


def test_store_update_render_failure_returns_none(monkeypatch):
    # GALLERY_ROOT pointing at a file makes mkdir/write raise OSError.
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", Path("/tmp"))
    # Use a file path as the root via a tmp file instead: mkdir under a
    # file raises NotADirectoryError, a subclass of OSError.
    import tempfile, os
    fd, fpath = tempfile.mkstemp()
    os.close(fd)
    try:
        monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", Path(fpath))
        assert update_mod._store_update_render(b"png") is None
    finally:
        os.unlink(fpath)


def test_update_tab_redesign_frontend_wiring():
    """Comparer opt-in/closed, luminance mask overlay, P0 fixes, cancel."""
    upd = (REPO / "frontend" / "js" / "modules" / "update.js").read_text()
    for needle in ('upd-compare', 'upd-cancel', 'upd-mask-undo',
                   'upd-mask-opacity', 'upd-mask-show', 'compareOn',
                   'this.cmpPct = 100', 'dataset.text',
                   'luminance', 'maskHasWhite', 'jobCancelled',
                   'job timed out after 15 minutes',
                   'render could not be stored'):
        assert needle in upd, needle
    assert 'updateRunEnabled' not in upd, 'dead updateRunEnabled call remains'
    assert "globalCompositeOperation = 'destination-in'" not in upd, \
        'alpha-based mask overlay remains'


def test_update_sidebar_layout_stage_painting():
    """Sidebar layout (2026-10-29): controls in a 300px sidebar, stage
    fills the rest, mask painted on a stage overlay canvas — no separate
    thumbnail canvas, no stacked full-width bars."""
    upd = (REPO / "frontend" / "js" / "modules" / "update.js").read_text()
    for needle in ('upd-layout', 'upd-side', 'upd-main', 'upd-stage-mask',
                   'paint on the stage image', 'updateStageMaskVisibility',
                   '@media (max-width: 900px)'):
        assert needle in upd, needle
    for banned in ('upd-bar', 'upd-prompt-wrap', 'upd-actions', 'max-height: 240px'):
        assert banned not in upd, banned
    # The stage mask canvas sits inside the stage, after the comparer.
    stage = upd[upd.index('upd-stage'):]
    assert 'upd-mask-canvas' in stage


# ---------------------------------------------------------------------------
# Job retention (2026-12-05): finished jobs are pruned, and the base64
# payload is dropped after its first delivery — the backend held every
# finished render as base64 forever (3.6 GB RSS in 21 h).


def _seed_jobs(prefix, n_done=0, n_error=0, age_s=0.0):
    """Fake finished jobs straight into _jobs (no Comfy): finished_at
    is now - age_s. Returns the job ids, oldest first."""
    import time as _t
    now = _t.time() - age_s
    ids = []
    for i in range(n_done + n_error):
        jid = f"{prefix}{i:03d}"
        if i < n_done:
            update_mod._jobs[jid] = {
                "status": "done",
                "result": {"ok": True, "render_path": f"r{i}.png",
                           "image": "data:image/png;base64,AAAA"},
                "finished_at": now}
        else:
            update_mod._jobs[jid] = {"status": "error", "error": "boom",
                                     "finished_at": now}
        ids.append(jid)
    return ids


def test_jobs_prune_finished_count_cap():
    """Finished jobs past the ~50 cap are dropped oldest-first, and a
    running job is never pruned."""
    update_mod._jobs.clear()
    try:
        update_mod._jobs["running1"] = {"status": "running"}
        _seed_jobs("seed", n_done=54, n_error=1)
        update_mod._job_new()  # a submit runs a prune pass
        assert "running1" in update_mod._jobs
        finished = [j for j, v in update_mod._jobs.items()
                    if v.get("status") in ("done", "error")]
        assert len(finished) == update_mod._JOBS_MAX_FINISHED
        assert "seed000" not in update_mod._jobs  # oldest done, gone
        assert "seed054" in update_mod._jobs      # newest (error), kept
    finally:
        update_mod._jobs.clear()


def test_jobs_prune_finished_ttl():
    """A finished job older than ~30 minutes is dropped; a fresh one
    survives. A job nobody ever collects is pruned by the same rule."""
    update_mod._jobs.clear()
    try:
        _seed_jobs("old", n_done=1, age_s=31 * 60)
        _seed_jobs("new", n_done=1, age_s=60)
        update_mod._job_new()
        assert "old000" not in update_mod._jobs
        assert "new000" in update_mod._jobs
    finally:
        update_mod._jobs.clear()


def test_jobs_base64_dropped_after_first_delivery(roots, client, monkeypatch):
    """The first done poll hands the poller the full result (both live
    consumers use data.image as the canvas/candidate URL on that poll);
    the stored job then drops the base64 payload, and a later poll sees
    done + render_path but no image."""
    groot, _lroot = roots
    (groot / "src.png").write_bytes(_png_bytes())
    (groot / "out.png").write_bytes(_png_bytes())
    monkeypatch.setattr(update_mod._comfy, "_comfy_upload", lambda b, n: "src.png")
    monkeypatch.setattr(update_mod, "comfy_submit", lambda wf: "pid1")
    monkeypatch.setattr(update_mod, "comfy_poll",
                        lambda pid: {"filename": "out.png", "subfolder": "", "type": "output"})
    monkeypatch.setattr(update_mod, "comfy_fetch_image", lambda im: _png_bytes())
    update_mod._jobs.clear()
    try:
        r = client.post("/api/update/run-async", json={
            "preset": "plain-transform.json", "path": "src.png",
            "prompt": "a cat", "random": False, "seed": 7})
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        first = _poll_job(client, jid)
        assert first["status"] == "done"
        assert first["result"]["image"].startswith("data:image/png;base64,")
        second = client.get(f"/api/update/jobs/{jid}").json()
        assert second["status"] == "done"
        assert "image" not in second["result"]
        assert second["result"]["render_path"] == "out.png"
        assert second["result"]["seed"] == 7
        # Still there on a third poll — dropped by count/TTL only, not
        # by delivery.
        third = client.get(f"/api/update/jobs/{jid}").json()
        assert third["status"] == "done" and "image" not in third["result"]
    finally:
        update_mod._jobs.clear()


def test_save_back_preserves_original_metadata_then_provenance_wins(roots, client):
    """Pin (2026-12-10): save-back carries the source's own generation
    metadata into the overwritten file under `original_*` keywords,
    harvested BEFORE the copy destroys the source bytes. The provenance
    embed runs last and is the last word on `ellieedit_provenance`
    only — the `original_*` chunks and the render's own standard
    keywords all survive alongside it."""
    import io
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    from backend.provenance_embed import read_embedded_record, read_png_record
    from backend.provenance_embed import _png_chunks

    def png_with_chunks(path, chunks, color):
        info = PngInfo()
        for k, v in chunks.items():
            info.add_text(k, v)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), color).save(path, "PNG", pnginfo=info)

    groot, _lroot = roots
    render = groot / "ellieedit_tmp" / "update_00001_.png"
    png_with_chunks(render, {"prompt": "render-prompt"}, (10, 10, 240))
    src = groot / "original.png"
    png_with_chunks(src, {"prompt": "old-comfy-graph",
                          "parameters": "Steps: 20, Sampler: euler",
                          "ellieedit_provenance": '{"version":1}'},
                    (200, 10, 10))
    r = client.post("/api/update/save-back", json={
        "render_path": "ellieedit_tmp/update_00001_.png",
        "source_path": "original.png"})
    assert r.status_code == 200, r.text

    texts = {}
    for ctype, _s, dstart, dend, _e in _png_chunks(src.read_bytes()):
        if ctype == b"tEXt":
            raw = src.read_bytes()[dstart:dend]
            nul = raw.find(b"\x00")
            texts[raw[:nul].decode("latin-1")] = raw[nul + 1:]
    # source metadata preserved under original_*
    assert texts["original_prompt"] == b"old-comfy-graph"
    assert texts["original_parameters"] == b"Steps: 20, Sampler: euler"
    # render's own standard keywords intact
    assert texts["prompt"] == b"render-prompt"
    # provenance embed ran LAST and won on its own keyword: the stale
    # source ellieedit_provenance was replaced by a fresh record
    rec = read_embedded_record(src)
    assert rec is not None and rec.get("source_module") == "update-save-back"
    # and the harvested stale provenance did NOT leak in as original_*
    assert "original_ellieedit_provenance" not in texts


# -------------------------------------------------- Reveal-original commit
# (2026-12-22): flatten the painted mix INTO the current result in
# place — same path/identity, no new file, NO extra provenance record.

def _reveal_png(color=(10, 200, 10), size=(16, 16), chunks=None):
    import io
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    buf = io.BytesIO()
    info = None
    if chunks:
        info = PngInfo()
        for k, v in chunks.items():
            info.add_text(k, v)
    Image.new("RGB", size, color).save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def _b64(raw):
    import base64
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def test_reveal_commit_flattens_in_place_no_provenance(roots, client, monkeypatch):
    groot, _lroot = roots
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-abc.png"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(_reveal_png((200, 10, 10), chunks={
        "workflow": '{"nodes":[]}', "prompt": "b-graph",
        "original_prompt": "a-graph",
        "ellieedit_provenance": '{"version":1,"source_module":"update",'
                               '"workflow":"masked-inpaint"}'}))
    # Any provenance write on this path is a contract break: fail loud.
    def _boom(*a, **k):
        raise AssertionError("reveal commit wrote a provenance record")
    monkeypatch.setattr(update_mod, "_record_embedded", _boom)
    import backend.provenance as prov_mod
    monkeypatch.setattr(prov_mod, "append_record", _boom)
    before = sorted(p.name for p in dest.parent.iterdir())
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-abc.png",
        "image_b64": _b64(_reveal_png((10, 200, 10)))})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["path"] == "ellieedit_tmp/update/inpaint-abc.png"
    assert (data["width"], data["height"]) == (16, 16)
    assert sorted(p.name for p in dest.parent.iterdir()) == before  # no new file
    import io
    from PIL import Image
    with Image.open(io.BytesIO(dest.read_bytes())) as im:
        assert im.getpixel((0, 0)) == (10, 200, 10)   # mix pixels landed
    # B's own chunks carried verbatim — still B, under B's keywords.
    from backend.provenance_embed import _png_chunks, read_embedded_record
    raw = dest.read_bytes()
    texts = {}
    for ctype, _s, dstart, dend, _e in _png_chunks(raw):
        if ctype == b"tEXt":
            chunk = raw[dstart:dend]
            nul = chunk.find(b"\x00")
            texts[chunk[:nul].decode("latin-1")] = chunk[nul + 1:]
    assert texts["workflow"] == b'{"nodes":[]}'
    assert texts["prompt"] == b"b-graph"
    assert texts["original_prompt"] == b"a-graph"
    rec = read_embedded_record(dest)
    assert rec["workflow"] == "masked-inpaint"   # unchanged, not rewritten


def test_reveal_commit_refusals_write_nothing(roots, client):
    groot, lroot = roots
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-def.png"
    dest.parent.mkdir(parents=True)
    original = _reveal_png((200, 10, 10))
    dest.write_bytes(original)
    # Dimension mismatch: commit never resizes the result.
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-def.png",
        "image_b64": _b64(_reveal_png(size=(8, 8)))})
    assert r.status_code == 400 and "never resizes" in r.json()["detail"]
    assert dest.read_bytes() == original
    # Not PNG / not base64.
    import base64
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-def.png",
        "image_b64": _b64(b"not a png at all")})
    assert r.status_code == 400
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-def.png",
        "image_b64": "!!!not-base64!!!"})
    assert r.status_code == 400
    assert dest.read_bytes() == original
    # Escape / missing.
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "../outside.png", "image_b64": _b64(_reveal_png())})
    assert r.status_code in (400, 404)
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/gone.png",
        "image_b64": _b64(_reveal_png())})
    assert r.status_code == 404
    # Library final: refused, bytes untouched.
    lib = lroot / "tag" / "final.png"
    lib.parent.mkdir(parents=True)
    lib.write_bytes(original)
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "tag/final.png", "image_b64": _b64(_reveal_png())})
    assert r.status_code == 409
    assert lib.read_bytes() == original


def test_reveal_commit_invalidates_dupe_fingerprints(roots, client,
                                                      monkeypatch, tmp_path):
    # PR #86 review: commit replaces bytes in place, possibly under
    # the dupe root. Scan stores validate fingerprint rows on
    # (size, whole-second mtime) and similar-search trusts cache.db
    # rows with no validation at all — stale rows naming the file
    # must be dropped by the commit, in both tables, whatever label
    # the scan used. Unrelated rows survive.
    import sqlite3
    groot, _lroot = roots
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-cache.png"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(_reveal_png((200, 10, 10)))
    dupe_data = tmp_path / "dupes" / ".dupes"
    dupe_data.mkdir(parents=True)
    con = sqlite3.connect(str(dupe_data / "cache.db"))
    con.execute("CREATE TABLE hashes (path TEXT PRIMARY KEY, size INTEGER,"
                " mtime INTEGER, dhash INTEGER, phash INTEGER, state INTEGER)")
    con.execute("CREATE TABLE hashes_v2 (path TEXT PRIMARY KEY, size INTEGER,"
                " mtime INTEGER, schema INTEGER, dhash INTEGER, phash INTEGER,"
                " phash63 INTEGER, coarse BLOB)")
    con.executemany("INSERT INTO hashes VALUES(?,?,?,?,?,0)", [
        ("dupe:ellieedit_tmp/update/inpaint-cache.png", 1, 1, 1, 1),
        # folder-scan label: root not derivable, suffix match must catch it
        ("gallery-primary-abcd1234:update/inpaint-cache.png", 1, 1, 1, 1),
        ("dupe:other.png", 1, 1, 1, 1),
    ])
    con.executemany("INSERT INTO hashes_v2 VALUES(?,?,?,?,?,?,?,?)", [
        ("gather:ellieedit_tmp/update/inpaint-cache.png", 1, 1, 2, 1, 1, 1, b"x"),
        ("dupe:other.png", 1, 1, 2, 1, 1, 1, b"x"),
    ])
    con.commit(); con.close()
    import backend.routers.dupe as dupe_mod
    monkeypatch.setattr(dupe_mod, "DUPE_DATA", dupe_data)
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-cache.png",
        "image_b64": _b64(_reveal_png((10, 200, 10)))})
    assert r.status_code == 200, r.text
    assert r.json()["dupe_fingerprints_invalidated"] == 3
    con = sqlite3.connect(str(dupe_data / "cache.db"))
    assert [row[0] for row in con.execute("SELECT path FROM hashes")] == \
        ["dupe:other.png"]
    assert [row[0] for row in con.execute("SELECT path FROM hashes_v2")] == \
        ["dupe:other.png"]
    con.close()


def test_reveal_commit_invalidates_cached_thumbnail(roots, client,
                                                     monkeypatch, tmp_path):
    # Server thumb cache is path+mtime_ns+size keyed; the commit also
    # unlinks the pre-commit thumb so a coarse filesystem tick +
    # same-size replacement cannot serve stale pixels.
    groot, _lroot = roots
    monkeypatch.setattr(gallery_mod, "THUMB_CACHE_DIR", tmp_path / ".thumbs")
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-thumb.png"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(_reveal_png((200, 10, 10), size=(64, 64)))
    old_thumb = gallery_mod.get_thumbnail(dest)
    assert old_thumb.exists()
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-thumb.png",
        "image_b64": _b64(_reveal_png((10, 200, 10), size=(64, 64)))})
    assert r.status_code == 200, r.text
    assert not old_thumb.exists()          # pre-commit thumb dropped
    new_thumb = gallery_mod.get_thumbnail(dest)
    assert new_thumb.exists()              # regenerates from new bytes


def test_reveal_orphan_sweep_age_guarded_and_scoped(tmp_path):
    # PR #86 review: a crash mid-commit orphans .<name>.ee-reveal-
    # <pid>.tmp. The sweep removes aged orphans only — a young temp
    # may be a concurrent commit's live write, and non-matching
    # files are never touched.
    import time as _time
    now = _time.time()
    old = tmp_path / ".result.png.ee-reveal-1234.tmp"
    old.write_bytes(b"orphan")
    os.utime(old, (now - 3600, now - 3600))
    young = tmp_path / ".result.png.ee-reveal-9999.tmp"
    young.write_bytes(b"live")
    keep = [tmp_path / "result.png", tmp_path / ".result.png.ee-prov-1.tmp",
            tmp_path / ".ee-reveal-1234.tmp.bak"]
    for p in keep:
        p.write_bytes(b"x")
        os.utime(p, (now - 3600, now - 3600))
    sub = tmp_path / "update"
    sub.mkdir()
    nested = sub / ".nested.png.ee-reveal-42.tmp"
    nested.write_bytes(b"orphan")
    os.utime(nested, (now - 3600, now - 3600))
    # Flat sweep: nested orphan survives; recursive sweep takes it.
    assert update_mod.sweep_reveal_orphans([tmp_path], now=now) == 1
    assert not old.exists() and young.exists() and nested.exists()
    assert update_mod.sweep_reveal_orphans(
        [tmp_path], recursive=True, now=now) == 1
    assert not nested.exists() and young.exists()
    assert all(p.exists() for p in keep)
    assert update_mod.sweep_reveal_orphans([tmp_path / "missing"]) == 0


def test_reveal_commit_sweeps_aged_orphan_in_dest_dir(roots, client):
    # Commit-time sweep covers dests under any root (startup sweep
    # is bounded to the staging dirs).
    import time as _time
    groot, _lroot = roots
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-orphan.png"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(_reveal_png((200, 10, 10)))
    orphan = dest.parent / ".inpaint-orphan.png.ee-reveal-4242.tmp"
    orphan.write_bytes(b"orphan")
    old = _time.time() - 3600
    os.utime(orphan, (old, old))
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-orphan.png",
        "image_b64": _b64(_reveal_png((10, 200, 10)))})
    assert r.status_code == 200, r.text
    assert not orphan.exists()


def test_reveal_orphan_never_surfaces_or_saves(roots, client):
    # The glob-skip half of the orphan contract: even before any
    # sweep, an orphan is invisible to gallery listing, excluded
    # from dupe collection, and refused by foxden save-outputs.
    groot, _lroot = roots
    (groot / "real.png").write_bytes(_reveal_png())
    (groot / ".real.png.ee-reveal-1234.tmp").write_bytes(_reveal_png())
    items = client.get("/api/gallery/list").json()["items"]
    assert [i["name"] for i in items] == ["real.png"]
    from backend.dupe_scan import collect_images
    assert [p.name for p in collect_images(groot)] == ["real.png"]
    import backend.routers.foxden as foxden_mod
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        foxden_mod.save_outputs(foxden_mod.SaveOutputsBody(
            paths=[".real.png.ee-reveal-1234.tmp"]))
    assert ei.value.status_code == 404   # nothing saved, orphan refused


def test_reveal_commit_exif_dimension_check_symmetric(roots, client):
    # PR #86 review: old_size was EXIF-transposed, new_size was not.
    # Both sides now compare by displayed size: an orientation-6
    # image stored 20x10 displays 10x20, whichever side carries it.
    import io
    from PIL import Image

    def oriented_png(size, orientation):
        im = Image.new("RGB", size, (10, 200, 10))
        ex = Image.Exif()
        ex[274] = orientation
        buf = io.BytesIO()
        im.save(buf, "PNG", exif=ex)
        return buf.getvalue()

    groot, _lroot = roots
    # Orientation on the NEW mix: stored 20x10, displayed 10x20,
    # result is plain 10x20 — must commit (refused before the fix).
    dest = groot / "ellieedit_tmp" / "update" / "inpaint-exif.png"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(_reveal_png((200, 10, 10), size=(10, 20)))
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-exif.png",
        "image_b64": _b64(oriented_png((20, 10), 6))})
    assert r.status_code == 200, r.text
    assert (r.json()["width"], r.json()["height"]) == (10, 20)
    # Orientation on the EXISTING result: stored 20x10, displayed
    # 10x20; a plain 10x20 mix commits, a plain 20x10 mix refuses.
    dest2 = groot / "ellieedit_tmp" / "update" / "inpaint-exif2.png"
    dest2.write_bytes(oriented_png((20, 10), 6))
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-exif2.png",
        "image_b64": _b64(_reveal_png(size=(20, 10)))})
    assert r.status_code == 400 and "never resizes" in r.json()["detail"]
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "ellieedit_tmp/update/inpaint-exif2.png",
        "image_b64": _b64(_reveal_png(size=(10, 20)))})
    assert r.status_code == 200, r.text


def test_reveal_commit_foxden_delivery_fallback(roots, client, monkeypatch, tmp_path):
    # Generate results resolve through the foxden delivery copy; that
    # is the file commit replaces, under the same candidate path.
    delivery = tmp_path / "delivery"
    delivery.mkdir()
    (delivery / "foxden_1.png").write_bytes(_reveal_png((200, 10, 10)))
    import backend.routers.foxden as foxden_mod
    monkeypatch.setattr(foxden_mod, "delivery_dir", lambda: delivery)
    r = client.post("/api/update/reveal-commit", json={
        "render_path": "studio/foxden_1.png",
        "image_b64": _b64(_reveal_png((10, 200, 10)))})
    assert r.status_code == 200, r.text
    assert r.json()["root"] == "foxden-delivery"
    import io
    from PIL import Image
    with Image.open(io.BytesIO((delivery / "foxden_1.png").read_bytes())) as im:
        assert im.getpixel((0, 0)) == (10, 200, 10)
