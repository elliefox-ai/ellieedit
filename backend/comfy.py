"""ComfyUI integration layer for EllieEdit.

Ported near-verbatim from /home/zengonzo/workspace/facecycle/face_merge.py
(FaceCycle 2.0 relay). These encode hard-won fixes — most importantly the
BasicScheduler-not-Flux2Scheduler denoise lesson — so behavior is kept
identical. Do not "clean up" without re-testing against the real stack.
"""

import base64
import copy
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from pathlib import Path

import numpy as np
from PIL import Image

COMFY_URL = os.environ.get('COMFY_URL', 'http://100.115.117.53:8188')


# Krea2 inpaint workflow — extracted verbatim from the operator's real ComfyUI
# history (sickOllieKrea2GGUF_v10 runs), converted to inpaint: LoadImage +
# LoadImageMask + VAEEncode + SetLatentNoiseMask replace EmptyFlux2LatentImage.
# LoRA stack preserved with the operator's tested strengths.
REPAINT_GRAPH = {
    "380": {"class_type": "UnetLoaderGGUF",
            "inputs": {"unet_name": "_Krea2\\sickOllieKrea2GGUF_v10.gguf"}},
    "381": {"class_type": "CLIPLoader",
            "inputs": {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"}},
    "382": {"class_type": "VAELoader",
            "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
    "397": {"class_type": "LoraLoader",
            "inputs": {"lora_name": "_Krea2\\Personal\\ZengoStyle\\zengosoft_faces-v1-r32-s500-step00000500.safetensors",
                       "strength_model": 1.0, "strength_clip": -0.1,
                       "model": ["380", 0], "clip": ["381", 0]}},
    "385": {"class_type": "LoraLoader",
            "inputs": {"lora_name": "_Krea2\\Personal\\ZengoStyle\\zengostyle-r32-s1500.safetensors",
                       "strength_model": 0.0, "strength_clip": -0.1,
                       "model": ["397", 0], "clip": ["397", 1]}},
    "386": {"class_type": "LoraLoader",
            "inputs": {"lora_name": "_Krea2\\Personal\\FlatDeep\\flatdeep-v4-r32.safetensors",
                       "strength_model": 0.8, "strength_clip": -0.1,
                       "model": ["385", 0], "clip": ["385", 1]}},
    "112": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["386", 1]}},
    "113": {"class_type": "CLIPTextEncode",
            "inputs": {"text": "muddy, incoherent, abstract, poor quality, bad quality, low quality, \n\nlens flare, light bleed, glare, halation", "clip": ["386", 1]}},
    "103": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "106": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
    # BasicScheduler (not Flux2Scheduler — it has NO denoise input and silently ran
    # every repaint at full strength, regenerating the masked region from scratch).
    # BasicScheduler honors denoise for the SetLatentNoiseMask inpaint path.
    "115": {"class_type": "BasicScheduler", "inputs": {"model": ["386", 0], "scheduler": "simple", "steps": 4, "denoise": 0.5}},
    "114": {"class_type": "CFGGuider", "inputs": {"cfg": 1.0, "model": ["386", 0], "positive": ["112", 0], "negative": ["113", 0]}},
    "200": {"class_type": "LoadImage", "inputs": {"image": "input.png", "upload": "image"}},
    "201": {"class_type": "LoadImageMask", "inputs": {"image": "mask.png", "channel": "red"}},
    "202": {"class_type": "VAEEncode", "inputs": {"pixels": ["200", 0], "vae": ["382", 0]}},
    "203": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["202", 0], "mask": ["201", 0]}},
    "104": {"class_type": "SamplerCustomAdvanced",
            "inputs": {"noise": ["106", 0], "guider": ["114", 0], "sampler": ["103", 0],
                       "sigmas": ["115", 0], "latent_image": ["203", 0]}},
    "105": {"class_type": "VAEDecode", "inputs": {"samples": ["104", 0], "vae": ["382", 0]}},
    # SaveImage writes into an output subfolder so intermediates never land
    # in the gallery root; cleaned up by gallery.cleanup_tmp_dir().
    "19":  {"class_type": "SaveImage", "inputs": {"images": ["105", 0],
            "filename_prefix": "ellieedit_tmp/facecycle_repaint"}},
}


def apply_loras(wf, loras):
    """Chain user LoRAs into a mask graph's model path (2026-12-18).

    The shared Studio LoRA stack reaches Mask runs the same way
    Generate reaches its graphs: LoraLoaderModelOnly nodes chained
    loader -> l1 -> l2 -> every model consumer. The insertion point
    is discovered, not hardcoded: every node whose `model` input is
    a link must agree on ONE source (klein graphs: the UnetLoader;
    Krea repaint: the tail of its baked LoraLoader chain, so user
    LoRAs stack AFTER the tested house stack, never replacing it).
    Ambiguous graphs raise instead of guessing. Mutates and returns
    wf (callers pass their deep copy). Empty loras = untouched.
    """
    loras = list(loras or ())
    if not loras:
        return wf
    # Terminal consumers only: LoraLoader nodes are chain links
    # (Krea's baked house stack), not endpoints to rewire.
    consumers = [nid for nid, n in wf.items()
                 if isinstance(n.get("inputs", {}).get("model"), list)
                 and not n.get("class_type", "").startswith("LoraLoader")]
    sources = {tuple(wf[nid]["inputs"]["model"]) for nid in consumers}
    if len(sources) != 1:
        raise ValueError(
            f"mask graph model path ambiguous: {sorted(sources)}")
    prev = list(next(iter(sources)))
    nxt = max((int(k) for k in wf if str(k).isdigit()), default=0) + 1
    for lo in loras:
        name = lo["name"] if isinstance(lo, dict) else lo.name
        strength = (lo["strength_model"] if isinstance(lo, dict)
                    else lo.strength_model)
        nid = str(nxt); nxt += 1
        wf[nid] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": prev, "lora_name": name,
                              "strength_model": float(strength)}}
        prev = [nid, 0]
    for nid in consumers:
        wf[nid]["inputs"]["model"] = prev
    return wf


def build_repaint_workflow(image_b64, mask_b64, prompt, denoise=0.5, seed=0,
                           loras=()):
    """Deep-copy REPAINT_GRAPH and patch in one job's parameters.

    Split out from comfy_repaint so graph construction is unit-testable
    without any HTTP. Patch behavior is identical to the original.
    """
    img_png = base64.b64decode(image_b64)
    mask_png = base64.b64decode(mask_b64)
    img = Image.open(io.BytesIO(img_png))
    w, h = img.size

    img_name = _comfy_upload(img_png, f"fc_img_{seed}.png")
    mask_name = _comfy_upload(mask_png, f"fc_mask_{seed}.png")

    wf = copy.deepcopy(REPAINT_GRAPH)
    wf["112"]["inputs"]["text"] = prompt
    wf["106"]["inputs"]["noise_seed"] = int(seed)
    wf["115"]["inputs"]["denoise"] = float(denoise)
    wf["200"]["inputs"]["image"] = img_name
    wf["201"]["inputs"]["image"] = mask_name
    return apply_loras(wf, loras)


# Klein (Flux 2 Klein 9B) repaint workflow — the Puppet Theater v1.2
# default final-pass engine ("Klein preserves existing context better";
# the placed pixels ARE the design). Adapted from the verified basic
# txt2img graph (klein_gen_basic.reference.json: LoaderGGUF flux-2-klein-9b,
# Qwen3-8B clip, flux2 VAE, CFGGuider cfg 1, euler, 6 steps) with the SAME
# conversion REPAINT_GRAPH uses: EmptyFlux2LatentImage -> LoadImage +
# LoadImageMask + VAEEncode + SetLatentNoiseMask, and — critically —
# Flux2Scheduler -> BasicScheduler, because Flux2Scheduler has NO denoise
# input (the lesson in REPAINT_GRAPH's comment: it silently ran every
# repaint at full strength). Klein's negative is ConditioningZeroOut of
# the positive, exactly as in the basic graph.
KLEIN_REPAINT_GRAPH = {
    "380": {"class_type": "UnetLoaderGGUF",
            "inputs": {"unet_name": "_Flux\\flux-2-klein-9b-Q8_0.gguf"}},
    "381": {"class_type": "CLIPLoaderGGUF",
            "inputs": {"clip_name": "Qwen3-8B-Q8_0.gguf", "type": "stable_diffusion", "device": "default"}},
    "382": {"class_type": "VAELoader",
            "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "112": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["381", 0]}},
    "113": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["112", 0]}},
    "103": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "106": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
    "115": {"class_type": "BasicScheduler", "inputs": {"model": ["380", 0], "scheduler": "simple", "steps": 6, "denoise": 0.45}},
    "117": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["112", 0], "latent": ["202", 0]}},
    "114": {"class_type": "CFGGuider", "inputs": {"cfg": 1.0, "model": ["380", 0], "positive": ["117", 0], "negative": ["113", 0]}},
    "200": {"class_type": "LoadImage", "inputs": {"image": "input.png", "upload": "image"}},
    "201": {"class_type": "LoadImageMask", "inputs": {"image": "mask.png", "channel": "red"}},
    "202": {"class_type": "VAEEncode", "inputs": {"pixels": ["200", 0], "vae": ["382", 0]}},
    "203": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["202", 0], "mask": ["201", 0]}},
    "104": {"class_type": "SamplerCustomAdvanced",
            "inputs": {"noise": ["106", 0], "guider": ["114", 0], "sampler": ["103", 0],
                       "sigmas": ["115", 0], "latent_image": ["203", 0]}},
    "105": {"class_type": "VAEDecode", "inputs": {"samples": ["104", 0], "vae": ["382", 0]}},
    "118": {"class_type": "ColorMatchV2", "inputs": {"method": "mkl", "strength": 1,
            "multithread": True, "image_target": ["105", 0], "image_ref": ["200", 0]}},
    "19":  {"class_type": "SaveImage", "inputs": {"images": ["118", 0],
            "filename_prefix": "ellieedit_tmp/puppet_klein"}},
}


def build_klein_repaint_workflow(image_b64, mask_b64, prompt, denoise=0.45, seed=0,
                                 loras=()):
    """Deep-copy KLEIN_REPAINT_GRAPH and patch in one job's parameters —
    the exact mirror of build_repaint_workflow for the Klein engine."""
    img_png = base64.b64decode(image_b64)
    mask_png = base64.b64decode(mask_b64)

    img_name = _comfy_upload(img_png, f"pk_img_{seed}.png")
    mask_name = _comfy_upload(mask_png, f"pk_mask_{seed}.png")

    wf = copy.deepcopy(KLEIN_REPAINT_GRAPH)
    wf["112"]["inputs"]["text"] = prompt
    wf["106"]["inputs"]["noise_seed"] = int(seed)
    wf["115"]["inputs"]["denoise"] = float(denoise)
    wf["200"]["inputs"]["image"] = img_name
    wf["201"]["inputs"]["image"] = mask_name
    return apply_loras(wf, loras)


# Klein INPAINT workflow — Puppet Theater v1.3, for Fill Area (mode
# 'fill'). Deliberately a DIFFERENT graph from KLEIN_REPAINT_GRAPH:
# the reference graph's ReferenceLatent dominates the prompt at cfg 1.0
# (by design — harmonization should ignore steering), so "paint X here"
# reads weak through it. This graph is the plain mask-fenced inpaint:
# BasicScheduler denoise + SetLatentNoiseMask, positive conditioning
# straight from the prompt (NO ReferenceLatent, NO ColorMatchV2), so the
# prompt obeys inside the mask. Outside the mask, exactness is not left
# to the model at all: comfy_inpaint_klein composites the generated
# result back over the original host-side (see composite_back), so
# unmasked pixels are pixel-exact by construction.
KLEIN_INPAINT_GRAPH = {
    "380": {"class_type": "UnetLoaderGGUF",
            "inputs": {"unet_name": "_Flux\\flux-2-klein-9b-Q8_0.gguf"}},
    "381": {"class_type": "CLIPLoaderGGUF",
            "inputs": {"clip_name": "Qwen3-8B-Q8_0.gguf", "type": "stable_diffusion", "device": "default"}},
    "382": {"class_type": "VAELoader",
            "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "112": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["381", 0]}},
    "113": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["112", 0]}},
    "103": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "106": {"class_type": "RandomNoise", "inputs": {"noise_seed": 0}},
    "115": {"class_type": "BasicScheduler", "inputs": {"model": ["380", 0], "scheduler": "simple", "steps": 6, "denoise": 0.45}},
    "114": {"class_type": "CFGGuider", "inputs": {"cfg": 1.0, "model": ["380", 0], "positive": ["112", 0], "negative": ["113", 0]}},
    "200": {"class_type": "LoadImage", "inputs": {"image": "input.png", "upload": "image"}},
    "201": {"class_type": "LoadImageMask", "inputs": {"image": "mask.png", "channel": "red"}},
    "202": {"class_type": "VAEEncode", "inputs": {"pixels": ["200", 0], "vae": ["382", 0]}},
    "203": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["202", 0], "mask": ["201", 0]}},
    "104": {"class_type": "SamplerCustomAdvanced",
            "inputs": {"noise": ["106", 0], "guider": ["114", 0], "sampler": ["103", 0],
                       "sigmas": ["115", 0], "latent_image": ["203", 0]}},
    "105": {"class_type": "VAEDecode", "inputs": {"samples": ["104", 0], "vae": ["382", 0]}},
    "19":  {"class_type": "SaveImage", "inputs": {"images": ["105", 0],
            "filename_prefix": "ellieedit_tmp/puppet_fill"}},
}


def build_klein_inpaint_workflow(image_b64, mask_b64, prompt, denoise=0.45, seed=0,
                                 loras=()):
    """Deep-copy KLEIN_INPAINT_GRAPH and patch in one job's parameters."""
    img_png = base64.b64decode(image_b64)
    mask_png = base64.b64decode(mask_b64)

    img_name = _comfy_upload(img_png, f"kf_img_{seed}.png")
    mask_name = _comfy_upload(mask_png, f"kf_mask_{seed}.png")

    wf = copy.deepcopy(KLEIN_INPAINT_GRAPH)
    wf["112"]["inputs"]["text"] = prompt
    wf["106"]["inputs"]["noise_seed"] = int(seed)
    wf["115"]["inputs"]["denoise"] = float(denoise)
    wf["200"]["inputs"]["image"] = img_name
    wf["201"]["inputs"]["image"] = mask_name
    return apply_loras(wf, loras)


# Klein 9B v2 masked inpaint — the two-reference graph (workflows/
# klein_9b_v2.json, WORKFLOW_CAPS refs=2/always_reference) extended with the
# same mask fence as KLEIN_INPAINT_GRAPH: LoadImageMask + SetLatentNoiseMask
# between VAEEncode and the sampler, so the prompt obeys INSIDE the mask
# while both references stay available for subject/style through the
# ReferenceLatent chain (145←131←111) in every mode. The mask rides node
# 122's ImageResizeKJv2 `mask` input so it is resampled with EXACTLY the
# transform the working image gets (its `mask` output, index 3 on this
# install — verified against /object_info) — mask and
# latent can never disagree on geometry. Switches 139/149/150 are dropped:
# inpaint always runs the input-image latent (139 on_true), never the empty
# or resize latent. Outside-mask exactness stays composite_back's job
# (host-side), same as the 4B path.
KLEIN_9B_V2_INPAINT_GRAPH = {
    "380": {"class_type": "UnetLoaderGGUF",
            "inputs": {"unet_name": "_Flux\\flux-2-klein-9b-Q8_0.gguf"}},
    "381": {"class_type": "CLIPLoaderGGUF",
            "inputs": {"clip_name": "Qwen3-8B-Q8_0.gguf", "type": "flux2", "device": "default"}},
    "382": {"class_type": "VAELoader",
            "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "112": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["381", 0]}},
    "111": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["112", 0]}},
    "138": {"class_type": "INTConstant", "inputs": {"value": 1024}},
    "103": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler_ancestral"}},
    "34":  {"class_type": "LoadImage", "inputs": {"image": "ref1.png", "upload": "image"}},
    "143": {"class_type": "LoadImage", "inputs": {"image": "ref2.png", "upload": "image"}},
    "201": {"class_type": "LoadImageMask", "inputs": {"image": "mask.png", "channel": "red"}},
    "122": {"class_type": "ImageResizeKJv2",
            "inputs": {"width": ["138", 0], "height": ["138", 0], "upscale_method": "bicubic",
                       "keep_proportion": "resize", "pad_color": "0, 0, 0",
                       "crop_position": "center", "divisible_by": 2, "device": "cpu",
                       "image": ["34", 0], "mask": ["201", 0]}},
    "144": {"class_type": "ImageResizeKJv2",
            "inputs": {"width": ["138", 0], "height": ["138", 0], "upscale_method": "bicubic",
                       "keep_proportion": "resize", "pad_color": "0, 0, 0",
                       "crop_position": "center", "divisible_by": 2, "device": "cpu",
                       "image": ["143", 0]}},
    "130": {"class_type": "VAEEncode", "inputs": {"pixels": ["122", 0], "vae": ["382", 0]}},
    "203": {"class_type": "SetLatentNoiseMask",
            "inputs": {"samples": ["130", 0], "mask": ["122", 3]}},
    "146": {"class_type": "VAEEncode", "inputs": {"pixels": ["144", 0], "vae": ["382", 0]}},
    "131": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["111", 0], "latent": ["130", 0]}},
    "145": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["131", 0], "latent": ["146", 0]}},
    "140": {"class_type": "KSampler",
            "inputs": {"seed": 0, "steps": 6, "cfg": 1, "sampler_name": "euler_ancestral",
                       "scheduler": "simple", "denoise": 0.45, "model": ["380", 0],
                       "positive": ["145", 0], "negative": ["111", 0],
                       "latent_image": ["203", 0]}},
    "109": {"class_type": "VAEDecode", "inputs": {"samples": ["140", 0], "vae": ["382", 0]}},
    "142": {"class_type": "SaveImage", "inputs": {"images": ["109", 0],
            "filename_prefix": "ellieedit_tmp/klein9bv2_mask"}},
}


def build_klein_9b_v2_inpaint_workflow(image_b64, mask_b64, prompt, denoise=0.45, seed=0,
                                       ref1_b64=None, ref2_b64=None, loras=()):
    """Deep-copy KLEIN_9B_V2_INPAINT_GRAPH and patch in one job's parameters.
    References default to the working image (subject/style available even
    when the caller ships no explicit refs); explicit ref1/ref2 override."""
    img_png = base64.b64decode(image_b64)
    mask_png = base64.b64decode(mask_b64)
    ref1_png = base64.b64decode(ref1_b64) if ref1_b64 else img_png
    ref2_png = base64.b64decode(ref2_b64) if ref2_b64 else img_png

    img_name = _comfy_upload(img_png, f"k9m_img_{seed}.png")
    mask_name = _comfy_upload(mask_png, f"k9m_mask_{seed}.png")
    ref1_name = _comfy_upload(ref1_png, f"k9m_ref1_{seed}.png")
    ref2_name = _comfy_upload(ref2_png, f"k9m_ref2_{seed}.png")

    wf = copy.deepcopy(KLEIN_9B_V2_INPAINT_GRAPH)
    wf["112"]["inputs"]["text"] = prompt
    wf["140"]["inputs"]["seed"] = int(seed)
    wf["140"]["inputs"]["denoise"] = float(denoise)
    wf["34"]["inputs"]["image"] = ref1_name    # ref1 rides the resized working image
    wf["143"]["inputs"]["image"] = ref2_name
    wf["201"]["inputs"]["image"] = mask_name
    return apply_loras(wf, loras)


def comfy_inpaint_klein_9b_v2(image_b64, mask_b64, prompt, denoise=0.45, seed=0,
                              timeout=600, ref1_b64=None, ref2_b64=None,
                              loras=()):
    """Run one Klein 9B v2 masked inpaint: prompt in charge inside the mask,
    both references carried through the ReferenceLatent chain, composite_back
    restoring original pixels outside the mask exactly. Returns full-image
    PNG bytes."""
    wf = build_klein_9b_v2_inpaint_workflow(image_b64, mask_b64, prompt, denoise, seed,
                                            ref1_b64, ref2_b64, loras=loras)
    gen = _run_workflow(wf, seed, denoise, timeout, tag="inpaint:klein9bv2")
    return composite_back(base64.b64decode(image_b64), gen,
                          base64.b64decode(mask_b64))


def composite_back(orig_png: bytes, gen_png: bytes, mask_png: bytes) -> bytes:
    """The composite-back step: generated pixels inside the mask (white),
    ORIGINAL pixels everywhere else — pixel-exact, not model-approximate.
    Host-side PIL rather than an in-graph ImageComposite node: identical
    semantics, zero extra node risk on the stack, and unit-testable."""
    with Image.open(io.BytesIO(orig_png)) as im:
        orig = im.convert("RGBA")
    with Image.open(io.BytesIO(gen_png)) as im:
        gen = im.convert("RGBA")
    with Image.open(io.BytesIO(mask_png)) as im:
        mask = im.convert("L")
    if gen.size != orig.size:
        gen = gen.resize(orig.size, Image.LANCZOS)
    if mask.size != orig.size:
        mask = mask.resize(orig.size, Image.BILINEAR)
    out = Image.composite(gen, orig, mask)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def comfy_inpaint_klein(image_b64, mask_b64, prompt, denoise=0.45, seed=0, timeout=600,
                        loras=()):
    """Run one Klein masked inpaint (Fill Area). The graph regenerates the
    masked region with the prompt in charge; composite_back then restores
    the original pixels outside the mask exactly. Returns full-image PNG
    bytes."""
    wf = build_klein_inpaint_workflow(image_b64, mask_b64, prompt, denoise, seed,
                                      loras=loras)
    gen = _run_workflow(wf, seed, denoise, timeout, tag="inpaint:klein")
    return composite_back(base64.b64decode(image_b64), gen,
                          base64.b64decode(mask_b64))


def _comfy_upload(png_bytes, name, image_type="input", overwrite=True):
    """Upload a PNG to ComfyUI's /upload/image endpoint. Returns server filename."""
    boundary = uuid.uuid4().hex
    parts = []
    for field, val in (("image", (name, png_bytes, "image/png")),):
        filename, data, ctype = val
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    for field, val in (("type", image_type), ("overwrite", "true" if overwrite else "false")):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"\r\n\r\n{val}\r\n".encode())
    parts.append(f"--{boundary}--\r\n".encode())
    body = b"".join(parts)
    req = urllib.request.Request(
        COMFY_URL + "/upload/image", data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())["name"]
    except urllib.error.HTTPError as e:
        # Disk-failure surfacing (2026-10-24): a Comfy drive at 98% made
        # /upload/image 500 with a bare "Server got itself in trouble"
        # body — downstream that reads exactly like a workflow bug unless
        # it is named HERE, at the upload boundary. Name the failure
        # class and the check; never let it masquerade as a graph error.
        body_txt = e.read().decode(errors="replace")[:500]
        hint = (" A full Comfy drive 500s uploads exactly like this — "
                "check free space on the Comfy drive before treating "
                "this as a workflow bug." if e.code == 500 else "")
        raise RuntimeError(
            f"ComfyUI upload failed (HTTP {e.code}).{hint} Body: {body_txt}")


def _delete_saved_file(im):
    """Unlink the repaint intermediate once its bytes are in hand.

    ComfyUI writes to the shared output root mounted at GALLERY_ROOT, so the
    saved file is addressable locally. Best-effort: never fail the repaint.
    """
    try:
        from .routers.gallery import TMP_DIR
        p = TMP_DIR / Path(im["filename"]).name
        if p.is_file():
            p.unlink()
            print(f"[repaint] cleaned intermediate {p.name}", flush=True)
    except Exception as e:
        print(f"[repaint] intermediate cleanup skipped: {e}", flush=True)


def comfy_repaint_klein(image_b64, mask_b64, prompt, denoise=0.45, seed=0, timeout=600,
                        loras=()):
    """Run one Klein masked repaint. Returns PNG bytes of the full image."""
    wf = build_klein_repaint_workflow(image_b64, mask_b64, prompt, denoise, seed,
                                      loras=loras)
    return _run_workflow(wf, seed, denoise, timeout, tag="repaint:klein")


def comfy_repaint(image_b64, mask_b64, prompt, denoise=0.5, seed=0, timeout=600,
                  loras=()):
    """Run one Krea2 inpaint. Returns PNG bytes of the repainted full image."""
    wf = build_repaint_workflow(image_b64, mask_b64, prompt, denoise, seed,
                                loras=loras)
    return _run_workflow(wf, seed, denoise, timeout, tag="repaint")


def _run_workflow(wf, seed, denoise, timeout=600, tag="repaint"):
    """Submit a built workflow to ComfyUI and poll for its output image.
    Shared by both repaint engines; behavior (and log lines) identical to
    the original comfy_repaint body."""
    req = urllib.request.Request(
        COMFY_URL + "/prompt", data=json.dumps({"prompt": wf}).encode(),
        method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            resp = json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")
        raise RuntimeError(f"ComfyUI rejected workflow: {detail[:2000]}")
    if "prompt_id" not in resp:
        raise RuntimeError(f"ComfyUI did not queue: {json.dumps(resp)[:2000]}")
    pid = resp["prompt_id"]
    print(f"[{tag}] queued {pid} seed={seed} denoise={denoise}", flush=True)

    # Poll history — a success with empty outputs is a silent prune; read log.
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        with urllib.request.urlopen(COMFY_URL + f"/history/{pid}", timeout=30) as r:
            hist = json.loads(r.read())
        if pid not in hist:
            continue
        entry = hist[pid]
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            raise RuntimeError(f"ComfyUI run errored: {json.dumps(status)[:2000]}")
        outputs = entry.get("outputs", {})
        if outputs:
            for node_out in outputs.values():
                for im in node_out.get("images", []):
                    if im.get("type") == "output":
                        url = (f"{COMFY_URL}/view?filename={urllib.parse.quote(im['filename'])}"
                               f"&subfolder={urllib.parse.quote(im.get('subfolder',''))}&type=output")
                        with urllib.request.urlopen(url, timeout=120) as r2:
                            data = r2.read()
                        print(f"[{tag}] done {pid} in {time.time()-t0:.0f}s", flush=True)
                        _delete_saved_file(im)
                        return data
            raise RuntimeError(f"Output had no output-type image: {json.dumps(outputs)[:1000]}")
    raise RuntimeError(f"Repaint timed out after {timeout}s (pid {pid})")
