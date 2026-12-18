"""Tests for backend/comfy.py — graph builders with mocked ComfyUI HTTP."""

import base64
import io
import json

import pytest
from PIL import Image

from backend import comfy


def make_png_b64(size=(64, 48), color=(200, 100, 50)):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def no_http(monkeypatch):
    """Mock _comfy_upload and the /prompt + /history HTTP calls."""
    calls = {"uploads": [], "prompt": None}

    def fake_upload(png_bytes, name, image_type="input", overwrite=True):
        calls["uploads"].append(name)
        return name

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        class R:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass
            def read(self):
                if "/prompt" in url:
                    return json.dumps({"prompt_id": "test-pid-1"}).encode()
                if "/history/" in url:
                    return json.dumps({
                        "test-pid-1": {
                            "status": {"status_str": "success"},
                            "outputs": {"19": {"images": [
                                {"filename": "out.png", "subfolder": "", "type": "output"}]}},
                        },
                    }).encode()
                if "/view" in url:
                    return b"PNGDATA"
                raise AssertionError(f"unexpected url {url}")
        return R()

    monkeypatch.setattr(comfy, "_comfy_upload", fake_upload)
    monkeypatch.setattr(comfy.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_graph_shape_matches_original():
    g = comfy.REPAINT_GRAPH
    assert g["115"]["class_type"] == "BasicScheduler"  # the denoise lesson
    assert g["115"]["inputs"]["denoise"] == 0.5
    assert g["115"]["inputs"]["scheduler"] == "simple"
    assert g["115"]["inputs"]["steps"] == 4
    assert g["200"]["class_type"] == "LoadImage"
    assert g["201"]["class_type"] == "LoadImageMask"
    assert g["201"]["inputs"]["channel"] == "red"
    assert g["203"]["class_type"] == "SetLatentNoiseMask"
    assert g["104"]["class_type"] == "SamplerCustomAdvanced"
    assert g["19"]["inputs"]["filename_prefix"] == "ellieedit_tmp/facecycle_repaint"
    # LoRA stack chain 380 -> 397 -> 385 -> 386
    assert g["397"]["inputs"]["model"] == ["380", 0]
    assert g["385"]["inputs"]["model"] == ["397", 0]
    assert g["386"]["inputs"]["model"] == ["385", 0]


def test_build_repaint_workflow_patches(no_http):
    img = make_png_b64()
    mask = make_png_b64(color=(0, 0, 0))
    wf = comfy.build_repaint_workflow(img, mask, "a red hat", denoise=0.65, seed=42)

    assert no_http["uploads"] == ["fc_img_42.png", "fc_mask_42.png"]
    assert wf["112"]["inputs"]["text"] == "a red hat"
    assert wf["106"]["inputs"]["noise_seed"] == 42
    assert wf["115"]["inputs"]["denoise"] == 0.65
    assert wf["200"]["inputs"]["image"] == "fc_img_42.png"
    assert wf["201"]["inputs"]["image"] == "fc_mask_42.png"
    # Rest of graph untouched (deep copy, not mutation of the template)
    assert comfy.REPAINT_GRAPH["115"]["inputs"]["denoise"] == 0.5
    assert comfy.REPAINT_GRAPH["112"]["inputs"]["text"] == ""


def test_build_repaint_workflow_empty_prompt_is_valid():
    """Promptless generate: CLIPTextEncode (node 112) accepts an empty string —
    conditioning comes from the surrounding context only. No neutral-prompt
    hack needed."""
    img = make_png_b64()
    mask = make_png_b64(color=(0, 0, 0))
    wf = comfy.build_repaint_workflow(img, mask, "", denoise=0.5, seed=1)
    assert wf["112"]["inputs"]["text"] == ""
    assert wf["112"]["class_type"] == "CLIPTextEncode"
    # Workflow still structurally intact for the backend sampler
    assert wf["114"]["inputs"]["positive"] == ["112", 0]


def test_comfy_repaint_roundtrip(no_http):
    img = make_png_b64()
    mask = make_png_b64(color=(0, 0, 0))
    data = comfy.comfy_repaint(img, mask, "prompt", denoise=0.5, seed=7)
    assert data == b"PNGDATA"


def test_comfy_repaint_rejects_bad_workflow(no_http, monkeypatch):
    import urllib.error

    def fake_urlopen_err(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad", {}, io.BytesIO(b"invalid graph"))

    monkeypatch.setattr(comfy.urllib.request, "urlopen", fake_urlopen_err)
    img = make_png_b64()
    mask = make_png_b64(color=(0, 0, 0))
    with pytest.raises(RuntimeError, match="rejected workflow"):
        comfy.comfy_repaint(img, mask, "p")


def test_repaint_deletes_intermediate(no_http, tmp_path, monkeypatch):
    """After reading the /view bytes, the saved intermediate is unlinked."""
    from backend.routers import gallery as gallery_mod
    tmpd = tmp_path / "ellieedit_tmp"
    tmpd.mkdir()
    saved = tmpd / "facecycle_repaint_00001_.png"
    saved.write_bytes(b"ondisk")
    monkeypatch.setattr(gallery_mod, "TMP_DIR", tmpd)

    # Fake history must report the real saved filename so unlink targets match.
    orig_urlopen = comfy.urllib.request.urlopen
    def patched(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        if "/history/" in url:
            import backend.routers.gallery as g2
            class R2:
                def __enter__(self): return self
                def __exit__(self, *a): pass
                def read(self):
                    return json.dumps({"test-pid-1": {
                        "status": {"status_str": "success"},
                        "outputs": {"19": {"images": [
                            {"filename": saved.name, "subfolder": "ellieedit_tmp", "type": "output"}]}}},
                    }).encode()
            return R2()
        return orig_urlopen(req, timeout=timeout)
    monkeypatch.setattr(comfy.urllib.request, "urlopen", patched)
    img = make_png_b64()
    mask = make_png_b64(color=(0, 0, 0))
    data = comfy.comfy_repaint(img, mask, "p", seed=3)
    assert data == b"PNGDATA"
    assert not saved.exists()


# ------------------------------------------------ Klein repaint (v1.2)

def test_klein_graph_shape():
    g = comfy.KLEIN_REPAINT_GRAPH
    # adapted from the verified basic gen graph
    assert "klein" in g["380"]["inputs"]["unet_name"].lower()
    assert g["381"]["class_type"] == "CLIPLoaderGGUF"
    assert g["382"]["inputs"]["vae_name"] == "flux2-vae.safetensors"
    # the denoise lesson applies here too: BasicScheduler, NOT Flux2Scheduler
    assert g["115"]["class_type"] == "BasicScheduler"
    assert "denoise" in g["115"]["inputs"]
    assert g["115"]["inputs"]["steps"] == 6            # basic gen runs 6
    assert g["114"]["inputs"]["cfg"] == 1.0
    # Klein's negative is a zeroed positive, as in the basic graph
    assert g["113"]["class_type"] == "ConditioningZeroOut"
    assert g["114"]["inputs"]["negative"] == ["113", 0]
    # 2026-10-22: context preservation via ReferenceLatent + ColorMatchV2,
    # modeled on the zengostyle restyle workflow (context holds at d1.0).
    assert g["117"]["class_type"] == "ReferenceLatent"
    assert g["117"]["inputs"]["latent"] == ["202", 0]
    assert g["114"]["inputs"]["positive"] == ["117", 0]
    assert g["118"]["class_type"] == "ColorMatchV2"
    assert g["118"]["inputs"]["image_ref"] == ["200", 0]
    assert g["19"]["inputs"]["images"] == ["118", 0]
    # the masked-repaint conversion, same as REPAINT_GRAPH
    assert g["203"]["class_type"] == "SetLatentNoiseMask"
    assert g["203"]["inputs"]["samples"] == ["202", 0]
    assert g["201"]["class_type"] == "LoadImageMask"
    assert g["201"]["inputs"]["channel"] == "red"


def test_build_klein_repaint_workflow_patches(no_http):
    wf = comfy.build_klein_repaint_workflow(
        make_png_b64(), make_png_b64(), "soft light", denoise=0.3, seed=42)
    assert wf["112"]["inputs"]["text"] == "soft light"
    assert wf["106"]["inputs"]["noise_seed"] == 42
    assert wf["115"]["inputs"]["denoise"] == 0.3
    assert wf["200"]["inputs"]["image"] == "pk_img_42.png"
    assert wf["201"]["inputs"]["image"] == "pk_mask_42.png"
    assert no_http["uploads"] == ["pk_img_42.png", "pk_mask_42.png"]
    # the module-level template is never mutated by a build
    assert comfy.KLEIN_REPAINT_GRAPH["112"]["inputs"]["text"] == ""


def test_comfy_repaint_klein_roundtrip(no_http):
    out = comfy.comfy_repaint_klein(make_png_b64(), make_png_b64(), "x",
                                    denoise=0.45, seed=1)
    assert out == b"PNGDATA"
    assert no_http["uploads"] == ["pk_img_1.png", "pk_mask_1.png"]


# ------------------------------------------------ Klein inpaint (v1.3)

def test_klein_inpaint_graph_shape():
    g = comfy.KLEIN_INPAINT_GRAPH
    classes = {n["class_type"] for n in g.values()}
    # the whole point: NO ReferenceLatent (it eats the prompt at cfg 1)
    # and no ColorMatchV2 — the prompt drives the positive directly
    assert "ReferenceLatent" not in classes
    assert "ColorMatchV2" not in classes
    assert g["114"]["inputs"]["positive"] == ["112", 0]
    # mask fence present: BasicScheduler denoise + latent noise mask
    assert g["115"]["class_type"] == "BasicScheduler"
    assert "denoise" in g["115"]["inputs"]
    assert g["203"]["class_type"] == "SetLatentNoiseMask"
    assert g["19"]["inputs"]["images"] == ["105", 0]


def test_build_klein_inpaint_workflow_patches(no_http):
    wf = comfy.build_klein_inpaint_workflow(
        make_png_b64(), make_png_b64(), "a red door", denoise=0.6, seed=7)
    assert wf["112"]["inputs"]["text"] == "a red door"
    assert wf["115"]["inputs"]["denoise"] == 0.6
    assert wf["200"]["inputs"]["image"] == "kf_img_7.png"
    assert wf["201"]["inputs"]["image"] == "kf_mask_7.png"
    assert comfy.KLEIN_INPAINT_GRAPH["112"]["inputs"]["text"] == ""


def test_composite_back_leaves_unmasked_pixels_exact():
    orig = png = io.BytesIO()
    im = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
    im.save(png, "PNG")
    orig_b = png.getvalue()
    buf = io.BytesIO(); Image.new("RGBA", (10, 10), (0, 0, 255, 255)).save(buf, "PNG")
    gen_b = buf.getvalue()
    mask = Image.new("L", (10, 10), 0)
    for x in range(5):
        for y in range(10):
            mask.putpixel((x, y), 255)
    buf = io.BytesIO(); mask.save(buf, "PNG")
    out = comfy.composite_back(orig_b, gen_b, buf.getvalue())
    with Image.open(io.BytesIO(out)) as res:
        assert res.getpixel((2, 5)) == (0, 0, 255, 255)   # inside: generated
        assert res.getpixel((7, 5)) == (255, 0, 0, 255)   # outside: ORIGINAL


def test_comfy_inpaint_klein_roundtrip(monkeypatch):
    seen = {}

    def fake_run(wf, seed, denoise, timeout=600, tag="inpaint:klein"):
        seen["wf"] = wf
        buf = io.BytesIO()
        Image.new("RGBA", (64, 48), (0, 0, 255, 255)).save(buf, "PNG")
        return buf.getvalue()

    monkeypatch.setattr(comfy, "_run_workflow", fake_run)
    monkeypatch.setattr(comfy, "_comfy_upload", lambda b, n, **kw: n)
    mask = Image.new("L", (64, 48), 0)
    for x in range(32):
        for y in range(48):
            mask.putpixel((x, y), 255)
    buf = io.BytesIO(); mask.save(buf, "PNG")
    out = comfy.comfy_inpaint_klein(make_png_b64(), base64.b64encode(buf.getvalue()).decode(),
                                    "blue door", denoise=0.5, seed=3)
    with Image.open(io.BytesIO(out)) as res:
        assert res.getpixel((5, 5)) == (0, 0, 255, 255)        # filled side
        assert res.getpixel((50, 5)) == (200, 100, 50, 255)    # exact original
    assert seen["wf"]["112"]["inputs"]["text"] == "blue door"


def test_apply_loras_chains_into_mask_graphs(no_http):
    """Shared LoRA stack (2026-12-18): user LoRAs chain after the
    graph's model source into every model consumer."""
    img, mask = make_png_b64(), make_png_b64(color=(0, 0, 0))
    loras = [{"name": "_Flux2Klein/a.safetensors", "strength_model": 0.7},
             {"name": "_Flux2Klein/b.safetensors", "strength_model": -0.2}]
    wf = comfy.build_klein_inpaint_workflow(img, mask, "x", loras=loras)
    added = [n for n in wf.values()
             if n["class_type"] == "LoraLoaderModelOnly"]
    assert [n["inputs"]["lora_name"] for n in added] == [
        "_Flux2Klein/a.safetensors", "_Flux2Klein/b.safetensors"]
    assert added[0]["inputs"]["model"] == ["380", 0]
    tail = [k for k, n in wf.items()
            if n["class_type"] == "LoraLoaderModelOnly"][-1]
    assert wf["114"]["inputs"]["model"] == [tail, 0]   # guider
    assert wf["115"]["inputs"]["model"] == [tail, 0]   # scheduler
    # Krea repaint: user LoRAs stack AFTER the baked house chain (386).
    wf2 = comfy.build_repaint_workflow(
        img, mask, "x",
        loras=[{"name": "_Krea2/c.safetensors", "strength_model": 1.0}])
    added2 = [n for n in wf2.values()
              if n["class_type"] == "LoraLoaderModelOnly"]
    assert added2[0]["inputs"]["model"] == ["386", 0]
    assert wf2["397"]["inputs"]["model"] == ["380", 0]  # house chain intact
    # Empty stack = graph untouched.
    wf3 = comfy.build_klein_inpaint_workflow(img, mask, "x")
    assert not [n for n in wf3.values()
                if n["class_type"] == "LoraLoaderModelOnly"]
    assert wf3["114"]["inputs"]["model"] == ["380", 0]
