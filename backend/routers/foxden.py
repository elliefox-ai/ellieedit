"""FoxDen router — simple ComfyUI generation shell (work order 2026-10-13).

No node graph in the UI: the server loads a workflow baseline (API/prompt
format: flat dict of node-id -> {class_type, inputs}) FRESH from disk on every
request, edits its `inputs` in place, submits it, and normalizes status.

Principles (from the work order):
  - no workflow caching (stale-JSON class of bugs);
  - silence is not success: a "done" job with zero output images is an ERROR
    with the ComfyUI log tail attached;
  - slots are DISCOVERED from the graph (guider -> positive -> prompt node,
    RandomNoise, latent/scheduler literals) and the tests assert discovery
    lands on the verified klein ids (668/730/729/731/735/743);
  - nothing here touches the ComfyUI install or the gallery/dupe state.
"""

import copy
import json
import logging
import os
import random
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from .. import comfy
from .. import lora_audit
from .. import provenance as _prov
from ..provenance_embed import record_embedded as _record_embedded
from . import gallery as _gallery_mod

log = logging.getLogger("ellieedit.foxden")

router = APIRouter(prefix="/api/foxden", tags=["foxden"])

WORKFLOW_FILES = {"klein": "klein_gen_basic.json",           # Klein 9B generate
                  "klein-4b": "klein_4b_gen_basic.json",     # Klein 4B: denoise-gated t2i/i2i
                  "krea2": "krea2_gen_basic.json",
                  "zengorestyle": "zengostyle_restyle_f2k4b_mkl.json",
                  "qwen21": "qwen21_gen_basic.json",
                  "qwen21-edit": "qwen21_edit_basic.json",   # qwen 2.1 edit (TextEncodeQwenImage21 + latent switch)
                  "moss": "moss_gen_basic.json",
                  "moss-edit": "moss_edit_basic.json",      # MOSS edit (patch adapter)
                  "klein-9b-mask": "klein_9b_mask.json",    # Klein 9B inpaint/outpaint (uncrop LoRA)
                  "klein_9b_v2": "klein_9b_v2.json",       # "Klein 9B v2": two references + Rescale/Resize
                  "krea2-ref": "krea2_style_ref.json"}      # Krea2 style reference (Kontext multi-ref + style LoRA)
# Per-workflow capabilities (2026-12-03). Explicit, small, opt-in: a workflow
# with NO entry keeps every pre-existing rule (single-image adoption, w/h
# skipped on latent sites under img2img, ReferenceLatent stripped unless
# `reference`). Served per workflow by GET /config as `caps`.
#   refs             reference slots the graph carries. >= 2: BOTH references
#                    are required, and the input images adopt the graph's
#                    LoadImage nodes BY ROLE (reference 1 = the LoadImage
#                    feeding the FIRST ReferenceLatent in the conditioning
#                    chain, reference 2 = the next) — never a spliced one.
#   scale_mode       the graph has a Rescale/Resize latent switch (the switch
#                    feeding the KSampler, when its on_true is the I2I
#                    switch), driven by GenerateBody.scale_mode.
#   always_reference ReferenceLatent nodes survive every mode, whatever
#                    GenerateBody.reference says.
WORKFLOW_CAPS = {
    "klein_9b_v2": {"refs": 2, "scale_mode": True, "always_reference": True},
    # krea2-ref (2026-12-13): nested Rescale/Resize switch wired klein-9b-v2
    # style — rescale (default) fits the output to the input image's dims,
    # resize takes literal width/height into the outer switch's empty latent.
    "krea2-ref": {"scale_mode": True},
}
# Model/edit variants per family (§10 review 12:44): the workflow list stays
# short — the UI offers a model toggle + edit toggle for families that have
# them, and composes the concrete workflow id from the selection.
WORKFLOW_FAMILIES = {
    "klein": {
        "models": {"9b": {"gen": "klein", "edit": "klein"},
                   "4b": {"gen": "klein-4b", "edit": "klein-4b"},   # edit = same graph, denoise-gated
                   # "Klein 9B v2" (2026-12-03): one two-reference graph under
                   # both roles — the edit role is what enables the Edit
                   # toggle; the references ride in every mode regardless
                   # (WORKFLOW_CAPS always_reference)
                   "9b-v2": {"gen": "klein_9b_v2", "edit": "klein_9b_v2"}},
    },
    "moss": {
        "models": {"turbo": {"gen": "moss", "edit": "moss-edit"}},
    },
    "qwen21": {
        # 2027-01-01: turbo model, two roles -- plain t2i/i2i (qwen21_gen_basic)
        # and the edit graph (TextEncodeQwenImage21 + Crystools new/encode
        # latent switch). Single reference for now: multi-source needs a
        # _ref_image_slots extension for graphs whose references are direct
        # TextEncodeQwenImage21 image inputs instead of ReferenceLatent chains.
        "models": {"turbo": {"gen": "qwen21", "edit": "qwen21-edit"}},
    },
    "krea2": {
        # 2026-12-13: turbo model, two roles — plain t2i (krea2_gen_basic)
        # and the style-reference graph (krea2_style_ref: TextEncodeQwenImageEditPlus
        # + Kontext reference-latent method + krea2_style_reference LoRA),
        # which consumes the working image at ANY denoise, hence the edit role.
        "models": {"turbo": {"gen": "krea2", "edit": "krea2-ref"}},
    },
}
# legacy ids that resolve into a family variant (kept for old clients/recent.jsonl)
WORKFLOW_FAMILY_ALIASES = {"klein-edit": "klein-4b",     # legacy ids (recent.jsonl)
                           "klein-4b-edit": "klein-4b"}
LORA_EXTS = {".safetensors", ".pt", ".ckpt", ".pth"}
UPLOAD_MAX = 25 * 1024 * 1024
RECENT_MAX = 200
_pending_meta: dict[str, dict] = {}     # prompt_id -> submission meta
_logged: set[str] = set()               # prompt_ids already in recent.jsonl
# Memory retention (2026-12-06): _logged had no bound — one ~100 B
# entry per render, kept for the life of the process. It is pruned to
# the submissions still in _pending_meta (cap 200): _log_recent
# returns early without meta, so a dropped id can never be logged
# again, and reconcile's known_pids is dominated by the recent.jsonl
# rows themselves — pruning changes no behavior, only the size.
_LOGGED_MAX = 10_000


def _prune_logged() -> None:
    """Drop logged ids whose submission meta is gone (see _LOGGED_MAX)."""
    if len(_logged) > _LOGGED_MAX:
        _logged.intersection_update(_pending_meta)
_delivered: set[str] = set()            # prompt_ids already copied to delivery
_reconcile_lock = threading.Lock()
_last_reconcile = 0.0                   # time of last successful reconcile
RECONCILE_MIN_AGE = 30                  # non-forced calls inside this are no-ops
DELIVER_BACKFILL = 50                   # known recent renders re-checked on reconcile


# ------------------------------------------------------------ env-resolved

def workflows_dir() -> Path:
    return Path(os.environ.get("ELLIEEDIT_COMFY_WORKFLOWS_DIR",
                               "/mnt/e/comfyui/user/default/workflows"))


def loras_dir() -> Path:
    return Path(os.environ.get(
        "ELLIEEDIT_COMFY_LORAS_DIR",
        "/mnt/e/Projects/git/ComfyUI-dev/models/loras"))


def comfy_log() -> Path:
    return Path(os.environ.get("ELLIEEDIT_COMFY_LOG",
                               "/mnt/e/comfyui/user/comfyui.log"))


def data_dir() -> Path:
    return Path(os.environ.get(
        "ELLIEEDIT_FOXDEN_DATA",
        str(Path(__file__).resolve().parents[2] / "data" / "foxden")))


def delivery_dir() -> Path:
    """Render staging (2026-11-28): outputs land here for the Studio
    session and are garbage-collected after 7 days (see _gc_delivery) —
    nothing auto-copies to the network share anymore. The share copy
    accumulated 5,533 files / 7 GB of unsorted renders before the rule
    died. ELLIEEDIT_FOXDEN_DELIVERY_DIR overrides (kept opt-in for the
    TV-side workflow)."""
    return Path(os.environ.get("ELLIEEDIT_FOXDEN_DELIVERY_DIR",
                               str(data_dir() / "temp")))


# ------------------------------------------------------------------- HTTP

class ComfyDown(Exception):
    pass


def _comfy(path, data=None, headers=None, method=None, timeout=30):
    """-> (status, body bytes, headers). HTTP errors RETURN their status/body
    (ComfyUI puts node_errors in a 400 body); transport failures raise
    ComfyDown. Tests monkeypatch this one function — no live ComfyUI."""
    req = urllib.request.Request(comfy.COMFY_URL + path, data=data,
                                 headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        raise ComfyDown(str(e))


def _json(path, **kw):
    status, body, _h = _comfy(path, **kw)
    try:
        return status, json.loads(body or b"null")
    except json.JSONDecodeError:
        return status, None


def _http_down(e: Exception) -> HTTPException:
    return HTTPException(502, f"ComfyUI unreachable: {e}")


# -------------------------------------------------- workflow editing (pure)

def is_link(v) -> bool:
    return (isinstance(v, list) and len(v) == 2
            and isinstance(v[0], str) and isinstance(v[1], int))


def load_workflow(name: str) -> dict:
    """Fresh read every call — never cached."""
    fn = WORKFLOW_FILES.get(WORKFLOW_FAMILY_ALIASES.get(name, name))
    if not fn:
        raise HTTPException(400, f"unknown workflow {name!r}; "
                                 f"choices: {sorted(WORKFLOW_FILES)}")
    p = workflows_dir() / fn
    try:
        wf = json.loads(p.read_text())
    except FileNotFoundError:
        raise HTTPException(404, f"workflow file missing: {p}")
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(500, f"workflow unreadable: {e}")
    if (not isinstance(wf, dict) or "nodes" in wf
            or not all(isinstance(v, dict) and "class_type" in v
                       for v in wf.values())):
        raise HTTPException(500, f"{fn} is not API/prompt format")
    return wf


def validate_graph(wf: dict) -> None:
    """Every edge [node_id, slot] must reference an existing node."""
    for nid, node in wf.items():
        for k, v in node.get("inputs", {}).items():
            if is_link(v) and v[0] not in wf:
                raise ValueError(f"node {nid}.{k} links to missing node {v[0]}")


def _only(wf, class_type):
    hits = [k for k, n in wf.items() if n["class_type"] == class_type]
    if len(hits) != 1:
        raise HTTPException(
            400, f"workflow needs exactly one {class_type} (found {len(hits)})")
    return hits[0]


def find_slots(wf: dict) -> dict:
    """Discover edit slots. Two graph families:
    - klein (CFGGuider/RandomNoise/SamplerCustomAdvanced): prompt 668, seed 730,
      guider 735, model source 743, size literals 729+731, steps on 731.
    - ksampler (classic KSampler graphs, e.g. krea2_gen_basic): seed may be a
      link to a Seed (rgthree) node; prompt walked the same way; size may be
      link-driven (ResolutionSelector) and then is left alone."""
    guiders = [k for k, n in wf.items() if n["class_type"] == "CFGGuider"]
    if len(guiders) == 1:
        return _find_slots_cfg(wf, guiders[0])
    samplers = [k for k, n in wf.items() if n["class_type"] == "KSampler"]
    if len(samplers) == 1:
        return _find_slots_ksampler(wf, samplers[0])
    raise HTTPException(
        400, "workflow has neither exactly one CFGGuider nor exactly one KSampler")


def _find_prompt_upstream(wf: dict, positive_link: list) -> tuple:
    """Walk upstream from a positive conditioning link to the literal prompt
    node. Empty-string literals are skipped (StringConcatenate string_b='').
    krea2-ref VL chain (2026-12-13): StringConcatenate.string_a carries the
    TextGenerate description of the reference; the user prompt slot is the
    concat's string_b literal (empty default is still the slot, like text)."""
    prompt = None
    empty_text = None            # CLIPTextEncode.text may legitimately be ''
    seen, frontier = set(), [positive_link[0]]
    while frontier and prompt is None:
        nid = frontier.pop(0)
        if nid in seen or nid not in wf:
            continue
        seen.add(nid)
        # VL description chain (krea2-ref, 2026-12-13): a StringConcatenate
        # fed by an upstream link on string_a is the description+user-prompt
        # join — string_b IS the user slot. Claim it here; walking on would
        # find TextGenerate's non-empty description literal and the backend
        # would overwrite the VL's instruction with the user prompt
        # (Alexander's "delirious FlatDeep style" bug, 2026-12-13).
        ins = wf[nid]["inputs"]
        if (wf[nid]["class_type"] == "StringConcatenate"
                and is_link(ins.get("string_a"))
                and isinstance(ins.get("string_b"), str)):
            return (nid, "string_b")
        for key in ("string", "text", "prompt", "string_b"):
            v = wf[nid]["inputs"].get(key)
            if isinstance(v, str) and v.strip():
                prompt = (nid, key)
                break
            if key in ("text", "string_b", "prompt") and isinstance(v, str) and empty_text is None:
                empty_text = (nid, key)      # remember, keep walking
        else:
            frontier += [v[0] for v in wf[nid]["inputs"].values() if is_link(v)]
    if prompt is None:
        prompt = empty_text                  # empty prompt slot is still the slot
    if prompt is None:
        raise HTTPException(400, "no literal prompt node upstream of sampler")
    return prompt


def _find_slots_cfg(wf: dict, guider: str) -> dict:
    ins = wf[guider]["inputs"]
    if not is_link(ins.get("model")) or not is_link(ins.get("positive")):
        raise HTTPException(400, "CFGGuider model/positive are not links")
    prompt = _find_prompt_upstream(wf, ins["positive"])
    seed = _only(wf, "RandomNoise")
    size = [k for k, n in wf.items()
            if isinstance(n["inputs"].get("width"), int)
            and isinstance(n["inputs"].get("height"), int)
            and ("Latent" in n["class_type"] or "Scheduler" in n["class_type"])]
    steps = [k for k, n in wf.items()
             if "Scheduler" in n["class_type"]
             and isinstance(n["inputs"].get("steps"), int)]
    return {"guider": guider, "seed": seed, "prompt": prompt,
            "model_src": ins["model"][0], "model_slot": ins["model"][1],
            "size": size, "steps": steps}


def _find_slots_ksampler(wf: dict, sid: str) -> dict:
    ins = wf[sid]["inputs"]
    if not is_link(ins.get("model")) or not is_link(ins.get("positive")):
        raise HTTPException(400, "KSampler model/positive are not links")
    prompt = _find_prompt_upstream(wf, ins["positive"])
    # seed: literal on the KSampler, or a link to a node with a literal `seed`.
    if isinstance(ins.get("seed"), int):
        seed, seed_key = sid, "seed"
    elif is_link(ins.get("seed")) and isinstance(
            wf.get(ins["seed"][0], {}).get("inputs", {}).get("seed"), int):
        seed, seed_key = ins["seed"][0], "seed"
    else:
        raise HTTPException(400, "KSampler seed is neither literal nor linked "
                                 "to a node with a literal seed")
    size = [k for k, n in wf.items()
            if isinstance(n["inputs"].get("width"), int)
            and isinstance(n["inputs"].get("height"), int)
            and ("Latent" in n["class_type"] or "Scheduler" in n["class_type"])]
    steps = [sid] if isinstance(ins.get("steps"), int) else []
    return {"guider": sid, "seed": seed, "seed_key": seed_key,
            "prompt": prompt, "model_src": ins["model"][0],
            "model_slot": ins["model"][1], "size": size, "steps": steps}


def _next_id(wf: dict) -> int:
    return max([int(k) for k in wf if k.isdigit()] or [0]) + 1


def snap16(n: int) -> int:
    return max(64, min(4096, int(n / 16 + 0.5) * 16))


def wire_denoise(wf: dict, denoise: float) -> str | None:
    """Per-workflow denoise wiring (work order add.5 revision 2026-10-16).
    The interface always SENDS denoise; whether the graph consumes it:
      'native' -> the graph already carries a literal `denoise` input
                  (KSampler-style, or a workflow that ships SplitSigmasDenoise):
                  set every one of them to the value.
      'split'  -> klein-style advanced pipeline (SamplerCustomAdvanced fed by a
                  sigmas link, no denoise input anywhere): ALWAYS splice a
                  SplitSigmasDenoise between the scheduler and the sampler —
                  unconditional, txt2img and img2img alike. Output slot 1 is the
                  tail (low-sigma) schedule that is actually sampled; at
                  denoise 1.0 it is the full schedule, i.e. identical to the
                  un-spliced graph.
      None     -> can't consume it: nothing wired, graph untouched."""
    d = float(denoise)
    native = [k for k, n in wf.items()
              if isinstance(n["inputs"].get("denoise"), (int, float))
              and not isinstance(n["inputs"].get("denoise"), bool)]
    if native:
        for k in native:
            wf[k]["inputs"]["denoise"] = d
        return "native"
    samplers = [k for k, n in wf.items()
                if n["class_type"] == "SamplerCustomAdvanced"
                and is_link(n["inputs"].get("sigmas"))]
    if len(samplers) == 1:
        sid = samplers[0]
        nid = str(_next_id(wf))
        wf[nid] = {"class_type": "SplitSigmasDenoise",
                   "inputs": {"sigmas": list(wf[sid]["inputs"]["sigmas"]),
                              "denoise": d}}
        wf[sid]["inputs"]["sigmas"] = [nid, 1]
        return "split"
    return None


def workflow_caps(name: str | None) -> dict:
    """Capabilities for a workflow id (legacy aliases resolve). {} for an
    unknown or unregistered id: every default rule holds."""
    if not isinstance(name, str):
        return {}
    return WORKFLOW_CAPS.get(WORKFLOW_FAMILY_ALIASES.get(name, name), {})


def _ref_chain(wf: dict) -> list[str]:
    """ReferenceLatent nodes in chain order: the head is the one whose
    conditioning does not come from another ReferenceLatent; each next is
    the node the previous one feeds. [] unless there is exactly one head."""
    refs = {k for k, n in wf.items() if n["class_type"] == "ReferenceLatent"}
    fed_by = {}              # ReferenceLatent id -> the one feeding its conditioning
    for k in refs:
        c = wf[k]["inputs"].get("conditioning")
        if is_link(c) and c[0] in refs:
            fed_by[k] = c[0]
    heads = [k for k in refs if k not in fed_by]
    if len(heads) != 1:
        return []
    chain, cur = [], heads[0]
    while cur is not None and cur not in chain:
        chain.append(cur)
        cur = next((k for k, up in fed_by.items() if up == cur), None)
    return chain


def _upstream_class(wf: dict, start: str, class_type: str) -> str | None:
    """First node of `class_type` reached walking inputs upstream from
    `start` (breadth-first, insertion order). None when there is none."""
    seen, frontier = set(), [start]
    while frontier:
        nid = frontier.pop(0)
        if nid in seen or nid not in wf:
            continue
        seen.add(nid)
        if wf[nid]["class_type"] == class_type:
            return nid
        frontier += [v[0] for v in wf[nid]["inputs"].values() if is_link(v)]
    return None


def _ref_image_slots(wf: dict) -> list[str]:
    """LoadImage id feeding each ReferenceLatent in chain order, walked up
    the latent link (LoadImage -> [resize] -> VAEEncode -> ReferenceLatent).
    Slots whose latent link is missing or leads to no LoadImage are skipped."""
    out = []
    for rid in _ref_chain(wf):
        lat = wf[rid]["inputs"].get("latent")
        src = _upstream_class(wf, lat[0], "LoadImage") if is_link(lat) else None
        if src is not None:
            out.append(src)
    return out


_LATENT_SWITCH = "Switch latent [Crystools]"


def _is_latent_switch(wf: dict, nid) -> bool:
    """A Crystools latent switch carrying a literal `boolean` — the only
    kind apply_edits drives (a `boolean` written into a node without the
    widget would change the graph's shape, not flip it)."""
    n = wf.get(nid) if isinstance(nid, str) else None
    return bool(n and n.get("class_type") == _LATENT_SWITCH
                and isinstance((n.get("inputs") or {}).get("boolean"), bool))


def _latent_switches(wf: dict) -> tuple[str | None, str | None]:
    """(scale_switch, i2i_switch): the latent switches behind the KSampler's
    latent_image, found structurally — never by node id or title.

    The switch feeding the sampler is the denoise-gated I2I switch — UNLESS
    its on_true is another latent switch: then the OUTER one is the
    Rescale/Resize switch (on_true = the I2I path, on_false = an empty
    latent at a literal size) and the INNER one the I2I switch (Klein 9B v2,
    2026-12-03). A single-switch graph keeps its one switch as the I2I
    switch, exactly as before (klein-4b). Either id is None when absent."""
    li = None
    for k, n in wf.items():
        if (n.get("class_type") in ("KSampler", "SamplerCustomAdvanced")
                and is_link((n.get("inputs") or {}).get("latent_image"))):
            li = n["inputs"]["latent_image"][0]
    if not _is_latent_switch(wf, li):
        return None, None
    on_true = wf[li]["inputs"].get("on_true")
    if is_link(on_true) and _is_latent_switch(wf, on_true[0]):
        return li, on_true[0]
    return None, li


def inject_input_image(wf: dict, name: str, name2: str | None = None,
                       multi_ref: bool = False) -> None:
    """img2img input wiring, three graph shapes:
    - multi_ref (caps refs >= 2, 2026-12-03): adopt the graph's LoadImage
      nodes BY ROLE — reference 1 is the one feeding the first ReferenceLatent
      in the conditioning chain, reference 2 the next. Never splices for
      these workflows: a spliced VAEEncode would take over
      KSampler.latent_image and route around both the I2I and the
      Rescale/Resize switches.
    - t2i baseline (klein/krea2, no LoadImage): inject LoadImage ->
      VAEEncode -> sampler.latent_image, replacing the EmptyFlux2LatentImage
      link. The VAE is the one the graph already decodes with.
    - graph already carries exactly one LoadImage (restyle graphs: the input
      feeds VAEEncode AND downstream references like ColorMatch image_ref):
      adopt it — repoint its image at the upload so every consumer follows.
      Re-injecting here would desync the reference consumers."""
    loads = [k for k, n in wf.items() if n["class_type"] == "LoadImage"]
    if multi_ref:
        # Two-reference workflow: adopt by role or refuse. NEVER fall
        # through to the single-image rules below — a splice here would
        # bypass both latent switches.
        slots = _ref_image_slots(wf)
        if len(slots) < 2 or not name:
            raise HTTPException(400, "workflow needs two reference slots "
                                     "(a LoadImage -> ReferenceLatent chain)")
        wf[slots[0]]["inputs"]["image"] = name
        if name2:
            wf[slots[1]]["inputs"]["image"] = name2
        return
    if len(loads) == 1:
        wf[loads[0]]["inputs"]["image"] = name
        return
    adv = [k for k, n in wf.items() if n["class_type"] == "SamplerCustomAdvanced"]
    sid = _only(wf, "SamplerCustomAdvanced") if len(adv) == 1 else _only(wf, "KSampler")
    vae = wf[_only(wf, "VAEDecode")]["inputs"].get("vae")
    if not is_link(vae):
        raise HTTPException(400, "VAEDecode.vae is not a link; cannot encode input image")
    old = wf[sid]["inputs"].get("latent_image")
    lid = str(_next_id(wf))
    wf[lid] = {"class_type": "LoadImage", "inputs": {"image": name}}
    eid = str(_next_id(wf))
    wf[eid] = {"class_type": "VAEEncode",
               "inputs": {"pixels": [lid, 0], "vae": list(vae)}}
    wf[sid]["inputs"]["latent_image"] = [eid, 0]
    if is_link(old) and wf.get(old[0], {}).get("class_type", "").startswith("Empty"):
        still_used = any(v == old for n in wf.values()
                         for v in n["inputs"].values() if is_link(v))
        if not still_used:
            del wf[old[0]]


def apply_edits(wf: dict, prompt: str, seed: int, width=None, height=None,
                loras=(), steps=None, denoise: float = 1.0,
                input_image: str | None = None,
                use_reference: bool | None = None,
                input_image2: str | None = None,
                scale_mode: str = "rescale",
                workflow: str | None = None,
                vl_query: str | None = None) -> dict:
    """Return an edited DEEP COPY. LoRAs chain loader -> l1 -> l2 -> guider.
    `denoise` is always supplied (default 1.0); wire_denoise decides whether
    the graph consumes it. `input_image` switches to img2img.
    `workflow` names the registry entry whose caps (WORKFLOW_CAPS) relax the
    default rules — `input_image2` (reference 2) and `scale_mode`
    ("rescale" | "resize") act only on a workflow carrying the matching
    cap; None keeps every default."""
    wf = copy.deepcopy(wf)
    caps = workflow_caps(workflow)
    # A two-reference workflow still needs reference 1: left unset, its
    # LoadImage nodes fall back to the images baked into the graph — never
    # what a caller meant to render. Reference 2 is optional (Alexander,
    # 2026-12-04): sent alone, reference 1 drives a single-reference
    # render — the rewire below skips the second ReferenceLatent hop.
    if caps.get("refs", 0) >= 2 and not input_image:
        raise HTTPException(400, f"{workflow} needs reference 1 "
                                 f"(input_image); reference 2 is optional")
    s = find_slots(wf)
    pid, pkey = s["prompt"]
    wf[pid]["inputs"][pkey] = prompt
    wf[s["seed"]]["inputs"][s.get("seed_key", "noise_seed")] = int(seed)
    if (width is None) != (height is None):
        raise HTTPException(400, "give both width and height, or neither")
    if width is not None:
        for nid in s["size"]:                 # BOTH literal sites (729 + 731)
            # img2img: the image IS the latent source, so only the scheduler
            # (whose sigma shift depends on resolution) takes the size.
            if input_image and "Latent" in wf[nid]["class_type"]:
                continue
            wf[nid]["inputs"]["width"] = snap16(width)
            wf[nid]["inputs"]["height"] = snap16(height)
    if steps is not None:
        for nid in s["steps"]:
            wf[nid]["inputs"]["steps"] = int(steps)
    prev = [s["model_src"], s["model_slot"]]
    nxt = _next_id(wf)
    for lo in loras:
        nid = str(nxt)
        nxt += 1
        wf[nid] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": prev, "lora_name": lo.name,
                              "strength_model": float(lo.strength_model)}}
        prev = [nid, 0]
    wf[s["guider"]]["inputs"]["model"] = prev
    # VL query override (krea2-ref, 2026-12-13): structural targeting —
    # exactly one TextGenerate/V2 node carries the neutral describe
    # instruction; a non-empty vl_query replaces it for this run only.
    if vl_query and vl_query.strip():
        vl_nodes = [k for k, n in wf.items()
                    if n["class_type"] in ("TextGenerate", "TextGenerateV2")]
        if len(vl_nodes) == 1:
            wf[vl_nodes[0]]["inputs"]["prompt"] = vl_query.strip()
    if input_image:
        inject_input_image(wf, name=input_image, name2=input_image2,
                           multi_ref=caps.get("refs", 0) >= 2)
    # Reference-free runs (klein astronaut bug 2026-11-21 + Alexander's
    # rule: reference conditioning is EDIT machinery — Generate with an
    # input at denoise<1 is pure latent-start, never reference). klein
    # gen graphs carry LoadImage -> VAEEncode -> ReferenceLatent feeding
    # the POSITIVE conditioning alongside the Crystools latent switch.
    # Strip the latent link unless explicitly requested: ReferenceLatent
    # without a latent input passes conditioning through.
    want_ref = use_reference if use_reference is not None else bool(input_image)
    # always_reference graphs (caps, 2026-12-03 — klein_9b_v2) keep their
    # reference conditioning in EVERY mode: the references are the product,
    # not edit machinery.
    if not want_ref and not caps.get("always_reference"):
        for k, n in wf.items():
            if n["class_type"] == "ReferenceLatent" and is_link(
                    n["inputs"].get("latent")):
                del n["inputs"]["latent"]
    # Optional reference 2 (Alexander 2026-12-04): a two-reference graph
    # sent with reference 1 only falls back to single-reference — the
    # sampler's positive rewires past the second ReferenceLatent hop
    # (chain order walking back: RL2, RL1, encoder), keeping reference 1.
    if (caps.get("refs", 0) >= 2 and input_image and not input_image2
            and want_ref):
        rl_seen: list[str] = []
        cur = wf[s["guider"]]["inputs"].get("positive")
        while isinstance(cur, list):
            nid = str(cur[0])
            node = wf.get(nid)
            if node is None:
                break
            if node["class_type"] == "ReferenceLatent":
                rl_seen.append(nid)
            cur = node["inputs"].get("conditioning")
        if len(rl_seen) >= 2:
            wf[s["guider"]]["inputs"]["positive"] = [rl_seen[-1], 0]
    # Latent switches behind the KSampler (klein-4b 2026-11-17, Klein 9B v2
    # 2026-12-03): _latent_switches names the I2I switch and, when the
    # sampler's switch nests another one, the Rescale/Resize switch outside
    # it. A single-switch graph is driven exactly as before.
    # Operator rule for the I2I switch: denoise 1.0 -> t2i (false);
    # denoise < 1.0 -> I2I (true), which then REQUIRES an input image.
    scale_sw, i2i_sw = _latent_switches(wf)
    if i2i_sw is not None:
        want_i2i = denoise < 1.0
        if want_i2i and not input_image:
            raise HTTPException(400, "denoise < 1.0 needs an input image "
                                     "for this workflow")
        wf[i2i_sw]["inputs"]["boolean"] = want_i2i
    # Rescale / Resize (caps scale_mode). Effective scale is "resize" ONLY
    # when asked for AND denoise >= 1.0: under img2img the output latent is
    # the encoded input, so a resize request there is inert and rescale
    # holds. The scale switch is driven only where the cap says so; the
    # graph's baked value stands everywhere else.
    #   rescale -> true: the output takes reference 1's fitted dims; every
    #              size input is left alone.
    #   resize  -> false, and the body's width/height go to the empty latent
    #              on on_false — the ONE case an input-image run takes a
    #              literal size (the generic rule above skipped it).
    if scale_sw is not None and caps.get("scale_mode"):
        resize = scale_mode == "resize" and denoise >= 1.0
        wf[scale_sw]["inputs"]["boolean"] = not resize
        off = wf[scale_sw]["inputs"].get("on_false")
        if resize and width is not None and is_link(off):
            tgt = wf[off[0]]["inputs"]
            if isinstance(tgt.get("width"), int) and isinstance(tgt.get("height"), int):
                tgt["width"] = snap16(width)
                tgt["height"] = snap16(height)
    # Single-switch graphs (klein, 2026-12-15): at denoise >= 1.0 the graph's
    # ONE switch (the I2I switch) already sits on the empty-latent branch
    # (operator rule: denoise 1.0 -> t2i), but the graph's EmptyFlux2Latent
    # width/height are LINKED to the input's resize node — so even the empty
    # latent inherits the input's aspect, and a resize request is inert.
    # Honor it the way klein_9b_v2's nested switch does: write the literal
    # size over the links (breaking them for this run). Content still
    # reaches the sampler through ReferenceLatent conditioning. Only for
    # input-image runs — pure t2i already takes the literal size — and only
    # when an Empty* latent actually sits on on_false.
    if (scale_sw is None and i2i_sw is not None
            and scale_mode == "resize" and denoise >= 1.0
            and width is not None and input_image):
        off = wf[i2i_sw]["inputs"].get("on_false")
        if is_link(off) and wf.get(off[0], {}).get("class_type", "").startswith("Empty"):
            tgt = wf[off[0]]["inputs"]
            tgt["width"] = snap16(width)
            tgt["height"] = snap16(height)
    wire_denoise(wf, denoise)
    # Link-driven sizes: no literal width/height latent sites, but exactly one
    # INTConstant feeding the size chain (klein-4b): write it as a square size.
    if width is not None and not s["size"]:
        # exactly one INTConstant actually feeding a width/height link
        srcs = {v[0] for n in wf.values() for key in ("width", "height")
                for v in [n["inputs"].get(key)] if is_link(v)}
        ints = [k for k, n in wf.items()
                if n["class_type"] == "INTConstant" and k in srcs
                and isinstance(n["inputs"].get("value"), int)]
        if len(ints) == 1:
            # One constant feeds both sides of the size chain; the resize node
            # keeps the input's aspect ratio, so this is the long-side bound —
            # the ratio comes from the input image in both t2i and i2i
            # (operator rule 2026-11-17: never reject non-square).
            wf[ints[0]]["inputs"]["value"] = snap16(max(width, height))
    # Baselines exported from the UI carry PreviewImage (temp outputs), which
    # ComfyUI purges and our status filter rightly ignores. Inject a real
    # SaveImage so renders persist as type=output (2026-10-14 inaugural).
    if not any(n["class_type"] == "SaveImage" for n in wf.values()):
        vae = _only(wf, "VAEDecode")
        # Scratch prefix (2026-11-28): a bare "foxden" prefix wrote every
        # render into ComfyUI's own output root, where nothing GC'd it.
        # ellieedit_tmp/ is gallery-addressable and temp-managed like
        # every other builder's scratch space.
        wf[str(_next_id(wf))] = {"class_type": "SaveImage",
                        "inputs": {"images": [vae, 0],
                                   "filename_prefix": "ellieedit_tmp/foxden"}}
    # Rewrite workflow-owned SaveImages to the same scratch prefix
    # (2026-11-29): the Klein 4B edit graph carries its OWN SaveImage
    # (node 142, bare prefix "foxden" — verified from a real output's
    # embedded graph), so the injection above never fired for it and
    # every Klein edit dropped a file in the output root (= Gallery
    # root). The filename stem stays "foxden_…", so the reconcile
    # filter (startswith "foxden_") and type=output acceptance are
    # unaffected — only the subfolder moves, into the temp-managed tree.
    for n in wf.values():
        if n["class_type"] == "SaveImage":
            n.setdefault("inputs", {})["filename_prefix"] = "ellieedit_tmp/foxden"
    validate_graph(wf)
    return wf


# ---------------------------------------------------------------- config

_lora_scan_cache: dict[str, tuple[float, list[str]]] = {}
_LORA_SCAN_TTL = 120.0   # seconds before a background refresh kicks off
_lora_scan_lock = threading.Lock()
_lora_scan_refreshing: set[str] = set()


def _scan_loras_root(root) -> list[str]:
    """One walk, no stat calls: name-filtered, so directory entries are
    never statted — the per-entry stat was the DrvFs tax."""
    exts = tuple(LORA_EXTS)
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            if f.lower().endswith(exts):
                rel = os.path.relpath(os.path.join(dirpath, f), root)
                out.append("\\".join(rel.split(os.sep)))
    return sorted(out, key=str.lower)


def scan_loras() -> list[str]:
    """ComfyUI-style names: subfolders joined with a BACKSLASH (the Windows
    server validates lora_name against os.sep, same as comfy.py's graph).

    Stale-while-revalidate (2026-12-04): every call returns the cached
    list instantly; once it is older than _LORA_SCAN_TTL a background
    thread refreshes it, so no request ever blocks on the ~921-file
    DrvFs walk (measured 8.7 s/scan, and /config serves every Studio
    refresh). The very first call still scans inline."""
    root = loras_dir()
    if not root.is_dir():
        return []
    key = str(root)
    now = time.monotonic()
    hit = _lora_scan_cache.get(key)
    if hit is not None and now - hit[0] < _LORA_SCAN_TTL:
        return hit[1]
    if hit is not None:
        with _lora_scan_lock:
            if key not in _lora_scan_refreshing:
                _lora_scan_refreshing.add(key)

                def _refresh() -> None:
                    try:
                        out = _scan_loras_root(root)
                        _lora_scan_cache[key] = (time.monotonic(), out)
                    except OSError:
                        pass
                    finally:
                        with _lora_scan_lock:
                            _lora_scan_refreshing.discard(key)

                threading.Thread(target=_refresh, daemon=True,
                                 name="lora-scan").start()
        return hit[1]
    out = _scan_loras_root(root)
    _lora_scan_cache[key] = (time.monotonic(), out)
    return out


# ComfyUI reachability, TTL-cached (Q3, backend efficiency audit 2026-12-17):
# /config is fetched on every Studio refresh, and a cold reachable() call
# held the request up to 3s whenever ComfyUI was slow/down. 30s TTL keeps
# the flag honest enough for an availability chip without hanging the
# config fetch; callers needing a fresh answer can pass force=True.
_REACHABLE_TTL = 30.0
_reachable_cache = {"ts": 0.0, "v": False}


def reachable(force: bool = False) -> bool:
    now = time.monotonic()
    if not force and now - _reachable_cache["ts"] < _REACHABLE_TTL:
        return _reachable_cache["v"]
    try:
        v = _comfy("/system_stats", timeout=3)[0] == 200
    except ComfyDown:
        v = False
    _reachable_cache["ts"] = now
    _reachable_cache["v"] = v
    return v


EDIT_WORKFLOWS = {"moss-edit", "klein-9b-mask",   # always-feed graphs; klein-4b gates by denoise now
                  "krea2-ref"}                    # style reference consumed at ANY denoise

def _workflow_is_edit(k: str) -> bool:
    from ..workflow_schema import workflow_is_edit
    return workflow_is_edit(k)


@router.get("/config")
def config():
    loras = scan_loras()
    return {
        "workflows": [{"id": k, "file": v,
                       "available": (workflows_dir() / v).is_file(),
                       # lazy: workflow_schema imports this module's registry maps (circular
        # at module level) — same pattern as /workflows/schema below.
        "edit": _workflow_is_edit(k),
                       "family": next((f for f, fd in WORKFLOW_FAMILIES.items()
                                       if any((WORKFLOW_FAMILY_ALIASES.get(k, k)) in mv.values()
                                              for mv in fd["models"].values())),
                                      k),
                       # per-workflow capabilities (WORKFLOW_CAPS, 2026-12-01):
                       # {} = every default rule applies
                       "caps": WORKFLOW_CAPS.get(k, {})}
                      for k, v in WORKFLOW_FILES.items()],
        "families": WORKFLOW_FAMILIES,
        "default_workflow": "klein",
        "loras": loras,
        # Cached audit classes for tray badges (2026-12-22): read from
        # the audit cache file ONLY — /config never walks or opens a
        # LoRA file to classify it. Empty until an audit has run.
        "lora_classes": lora_audit.cached_class_map(
            _lora_audit_cache_path(), loras_dir(), loras),
        "loras_dir": str(loras_dir()),
        "comfy_url": comfy.COMFY_URL,
        "comfy_reachable": reachable(),
    }

# ------------------------------------------------------- LoRA audit
# Architecture audit + Klein 4B/9B segregation (2026-12-22), driven
# from the Settings gear. Explicit action only: nothing here runs on
# config/Studio load. The audit is a background job with progress
# polling (puppet rmbg discipline); it is report-only. Moves execute
# a server-recomputed plan subset, never overwrite, stay jailed in
# loras_dir, and rewrite server-side pin references (presets + last
# + session snapshot; recent/provenance history is never rewritten).
# Client-side pins get the old->new map back to apply in the UI.

def _lora_audit_cache_path() -> Path:
    return data_dir() / lora_audit.CACHE_FILE


_lora_audit_jobs: dict[str, dict] = {}
_lora_audit_jobs_lock = threading.Lock()
_LORA_AUDIT_JOBS_MAX = 4


def _run_lora_audit(job_id: str) -> None:
    def progress(done, total):
        with _lora_audit_jobs_lock:
            job = _lora_audit_jobs.get(job_id)
            if job is not None:
                job.update(done=done, total=total)
    try:
        report = lora_audit.run_audit(loras_dir(),
                                      _lora_audit_cache_path(),
                                      progress=progress)
        with _lora_audit_jobs_lock:
            if job_id in _lora_audit_jobs:
                _lora_audit_jobs[job_id].update(state="done",
                                                report=report)
    except Exception as e:
        log.warning("lora audit job %s failed: %s", job_id, e)
        with _lora_audit_jobs_lock:
            if job_id in _lora_audit_jobs:
                _lora_audit_jobs[job_id].update(state="error",
                                                error=str(e))


@router.post("/lora-audit/start")
def lora_audit_start():
    with _lora_audit_jobs_lock:
        for jid, job in _lora_audit_jobs.items():
            if job.get("state") == "running":
                return {"job_id": jid, "state": "running",
                        "already_running": True}
        finished = [j for j, job in _lora_audit_jobs.items()
                    if job.get("state") in ("done", "error")]
        while len(finished) >= _LORA_AUDIT_JOBS_MAX:
            _lora_audit_jobs.pop(finished.pop(0), None)
        job_id = uuid.uuid4().hex[:16]
        _lora_audit_jobs[job_id] = {"state": "running", "done": 0,
                                    "total": 0}
    threading.Thread(target=_run_lora_audit, args=(job_id,),
                     daemon=True, name=f"lora-audit-{job_id}").start()
    return {"job_id": job_id, "state": "running"}


@router.get("/lora-audit/report")
def lora_audit_report():
    """Last completed audit from the cache file — no walk, no reads
    of LoRA files. Settings shows this on open; Run re-audits."""
    cache = lora_audit.load_cache(_lora_audit_cache_path(), loras_dir())
    return {"report": cache.get("last_report"),
            "updated": cache.get("updated")}


@router.get("/lora-audit/{job_id}")
def lora_audit_poll(job_id: str):
    with _lora_audit_jobs_lock:
        job = _lora_audit_jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such lora-audit job")
        return dict(job)


class LoraMoveBody(BaseModel):
    # Relative paths (either separator) from the plan the operator
    # approved; null = every ready move in the current plan. The
    # server re-derives the plan and refuses anything not in it.
    froms: list[str] | None = None


@router.post("/lora-audit/move")
def lora_audit_move(body: LoraMoveBody):
    def load_presets():
        with _presets_lock:
            return _load_presets()

    def save_presets(d):
        with _presets_lock:
            _save_presets(d)

    def load_session():
        try:
            raw = json.loads(_session_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def save_session(d):
        with _session_lock:
            p = _session_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, p)

    out = lora_audit.execute_moves(
        loras_dir(), _lora_audit_cache_path(), body.froms,
        rewrite_files=[("presets", load_presets, save_presets),
                       ("session", load_session, save_session)])
    if out["moved"]:
        # Names changed: drop the stale-while-revalidate scan cache so
        # the next /config lists the segregated tree, not ghosts.
        with _lora_scan_lock:
            _lora_scan_cache.pop(str(loras_dir()), None)
    return out


@router.get("/workflows/schema")
def workflows_schema():
    """Editor-facing manifest: how to DRIVE every workflow, no graph internals.

    Regenerate the committed workflows/manifest.json after changing the
    registry maps: scripts/gen_workflow_manifest.py.
    """
    # lazy: workflow_schema imports this module's registry maps
    from ..workflow_schema import build_manifest
    return build_manifest()


# -------------------------------------------------------------- generate

class LoraSpec(BaseModel):
    name: str
    strength_model: float = 1.0


class GenerateBody(BaseModel):
    workflow: str = "klein"
    prompt: str = ""
    seed: int | None = None
    # VL description override (krea2-ref, 2026-12-13): when set, replaces
    # the graph's neutral describe-instruction baked into the TextGenerateV2
    # node. Empty/None keeps the graph default (closed-by-default panel
    # box, Alexander: never nudge a still life toward invented people).
    vl_query: str | None = None
    width: int | None = None
    height: int | None = None
    loras: list[LoraSpec] = []
    # Parked (suspended) pins: never reach the graph — recorded only so
    # "Reuse settings" can restore the tray faithfully.
    suspended_loras: list[LoraSpec] = []
    steps: int | None = None
    # First-class and ALWAYS sent (interface law, work order add.5 revision
    # 2026-10-16): whether the graph consumes it is wire_denoise's business.
    # Stored in recent/presets/Reuse either way.
    denoise: float = 1.0
    input_image: str | None = None          # name from /inputs or /upload (img2img)
    # Second reference (2026-12-03): reference 2 of a caps refs >= 2 workflow,
    # adopted by the LoadImage feeding its second ReferenceLatent. REQUIRED
    # there (a missing one is a 400); unread by every other workflow. Same
    # name rules as input_image, and it needs input_image — the order is
    # fixed: input_image is reference 1.
    input_image2: str | None = None
    # Latent sizing for caps scale_mode workflows (2026-12-03):
    # "rescale" (default — the output takes reference 1's fitted dims) |
    # "resize" (width/height size the Resize latent, at denoise 1.0 only —
    # img2img always rescales). Inert for every other workflow.
    scale_mode: str = "rescale"
    # Recipe parent (issue #14 A1): the gallery path of the image sent to
    # FoxDen as its input, so the new render's provenance record can link
    # back to the source image's record. Set by the frontend on receive.
    parent_image: str | None = None
    # Studio mode (2026-11-21): reference conditioning is EDIT machinery.
    # False = Generate: an input image may seed the latent (i2i) but never
    # feeds ReferenceLatent. True = Edit: reference rides in conditioning.
    # None = legacy callers: keep reference whenever an input exists.
    reference: bool | None = None


def _node_errors_text(resp: dict) -> str:
    bits = []
    err = resp.get("error")
    if isinstance(err, dict):
        bits.append(err.get("message") or str(err))
    for nid, ne in (resp.get("node_errors") or {}).items():
        for e in ne.get("errors", []):
            bits.append(f"node {nid} ({ne.get('class_type')}): "
                        f"{e.get('message')} {e.get('details', '')}".strip())
    return "; ".join(bits) or "rejected"


class SaveOutputsBody(BaseModel):
    paths: list[str]


@router.post("/save-outputs")
def save_outputs(body: SaveOutputsBody):
    """Studio save-all (consolidation decision #2): copy generation outputs
    into the gallery bank. Nothing auto-saves — the frontend calls this only
    when the operator's "save all outputs to gallery" checkbox is on. Each
    path is the provenance-style output path (`subfolder/name`, same shape
    /provenance is keyed by); the delivered copy under the delivery dir is
    preferred, with a ComfyUI /view fetch as fallback. Records carry the
    generation recipe via provenance carry with source_module "studio"."""
    from .gallery import jailed
    saved: list[str] = []
    for p in body.paths[:50]:
        parts = str(p).replace("\\", "/").split("/")
        name = parts[-1] if parts else ""
        if (not name or name.startswith(".") or len(name) > 255):
            continue
        sub = "/".join(parts[:-1])
        data = None
        src = delivery_dir() / name
        if src.is_file():
            try:
                data = src.read_bytes()
            except OSError:
                data = None
        if not data:
            q = urllib.parse.urlencode({"filename": name,
                                        "subfolder": sub, "type": "output"})
            try:
                st, b, _h = _comfy(f"/view?{q}", timeout=60)
                if st == 200 and b:
                    data = b
            except Exception:      # convenience path: never break the batch
                log.warning("foxden save-outputs fetch failed for %s", p,
                            exc_info=True)
        if not data:
            continue
        # Destination rule (2026-11-28, Alexander's same-directory rule):
        # an edit's output lands in the SOURCE's own directory, filename-
        # adjacent (`src_stem_edit1.png` — sorted by filename, it sits
        # right beside the source). The parent comes from the output's
        # provenance record; an unresolvable or missing parent means a
        # fresh generation, which lands in the common `studio/`
        # subfolder. Fresh-generation files used to pile up flat in the
        # gallery root.
        dest_dir = _gallery_mod.GALLERY_ROOT / "studio"
        src_stem = None
        src_suffix = Path(name).suffix
        try:
            rec = _prov.latest_for_path(str(p))
            par = (rec or {}).get("parent_image")
            if par:
                par_f = jailed(str(par))
                if par_f.is_file():
                    dest_dir = par_f.parent
                    src_stem = par_f.stem
                    src_suffix = par_f.suffix or src_suffix
        except HTTPException:
            pass                      # parent escaped the root: fresh gen
        except OSError:
            pass
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise HTTPException(500, "gallery destination unavailable")
        if src_stem:
            dest = dest_dir / f"{src_stem}_edit{src_suffix}"
            i = 1
            while dest.exists():   # never overwrite anything
                i += 1
                dest = dest_dir / f"{src_stem}_edit{i}{src_suffix}"
                if i > 1000:
                    raise HTTPException(409, "could not find unique destination")
        else:
            dest = dest_dir / name
            i = 1
            while dest.exists():       # never overwrite a gallery image
                dest = dest_dir / f"{Path(name).stem}-{i}{Path(name).suffix}"
                i += 1
                if i > 1000:
                    raise HTTPException(409, "could not find unique destination")
        try:
            dest.write_bytes(data)
        except OSError:
            raise HTTPException(500, f"could not write {dest.name}")
        rel = dest.relative_to(_gallery_mod.GALLERY_ROOT).as_posix()
        # Issue #14 A2: embed the carried recipe in the saved file
        # first, then hash the final bytes for the log record.
        _record_embedded(dest, rel, "studio",
                         **_prov.carry_fields([str(p)]))
        saved.append(rel)
    if not saved and body.paths:
        raise HTTPException(404, "no output could be saved")
    return {"ok": True, "saved": saved}


@router.post("/generate")
def generate(body: GenerateBody):
    log.info("generate: workflow=%s denoise=%s input_image=%s "
             "input_image2=%s scale_mode=%s parent_image=%s",
             body.workflow, body.denoise,
             "<set>" if body.input_image else None,
             "<set>" if body.input_image2 else None, body.scale_mode,
             "<set>" if body.parent_image else None)
    if not body.prompt.strip():
        raise HTTPException(400, "prompt is empty")
    if body.steps is not None and not (1 <= body.steps <= 150):
        raise HTTPException(400, "steps must be 1..150")
    if not 0.0 <= body.denoise <= 1.0:
        raise HTTPException(400, "denoise must be 0.0..1.0")
    if body.input_image is not None:
        n = body.input_image.replace("\\", "/")
        if (not n.strip() or len(n) > 255 or n.startswith("/") or ".." in n.split("/")
                or ":" in n):
            raise HTTPException(400, "invalid input_image name")
    if body.input_image2 is not None:
        n = body.input_image2.replace("\\", "/")
        if (not n.strip() or len(n) > 255 or n.startswith("/") or ".." in n.split("/")
                or ":" in n):
            raise HTTPException(400, "invalid input_image2 name")
    if body.input_image2 and not body.input_image:
        raise HTTPException(400, "input_image2 needs input_image "
                                 "(reference 1 comes first)")
    if body.scale_mode not in ("rescale", "resize"):
        raise HTTPException(400, "scale_mode must be rescale or resize")
    if body.parent_image is not None:
        n = body.parent_image.replace("\\", "/")
        if (not n.strip() or len(n) > 255 or n.startswith("/") or ".." in n.split("/")
                or ":" in n):
            raise HTTPException(400, "invalid parent_image path")
    if len(body.loras) > 8:
        raise HTTPException(400, "at most 8 LoRAs")
    avail = set(scan_loras())
    for lo in body.loras:
        if not -5.0 <= lo.strength_model <= 5.0:
            raise HTTPException(400, f"strength out of range: {lo.name}")
        if avail and lo.name not in avail:     # only enforceable if dir readable
            raise HTTPException(400, f"unknown LoRA: {lo.name}")
    seed = body.seed if body.seed is not None else random.randrange(2 ** 31)
    wf = apply_edits(load_workflow(body.workflow), body.prompt, seed,
                     body.width, body.height, body.loras, body.steps,
                     body.denoise, body.input_image, body.reference,
                     input_image2=body.input_image2, scale_mode=body.scale_mode,
                     workflow=body.workflow, vl_query=body.vl_query)
    try:
        status, resp = _json(
            "/prompt", data=json.dumps({"prompt": wf}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
            timeout=60)
    except ComfyDown as e:
        raise _http_down(e)
    if (status != 200 or not isinstance(resp, dict)
            or resp.get("node_errors") or "prompt_id" not in resp):
        raise HTTPException(
            400, "ComfyUI rejected the workflow: "
                 + (_node_errors_text(resp) if isinstance(resp, dict)
                    else f"HTTP {status}"))
    pid = resp["prompt_id"]
    if len(_pending_meta) > RECENT_MAX:
        _pending_meta.pop(next(iter(_pending_meta)))
    _pending_meta[pid] = {
        "prompt": body.prompt, "workflow": body.workflow, "seed": seed,
        "width": body.width, "height": body.height, "steps": body.steps,
        "loras": [lo.model_dump() for lo in body.loras],
        "suspended_loras": [lo.model_dump() for lo in body.suspended_loras],
        "denoise": body.denoise, "input_image": body.input_image,
        "input_image2": body.input_image2, "scale_mode": body.scale_mode,
        "parent_image": body.parent_image,
        "submitted": time.time(),
    }
    return {"prompt_id": pid, "seed": seed, "workflow": body.workflow}


# ---------------------------------------------------------------- status

def view_url(im: dict) -> str:
    q = urllib.parse.urlencode({"filename": im["filename"],
                                "subfolder": im.get("subfolder", ""),
                                "type": im.get("type", "output")})
    # Cache-buster (2026-11-21): Comfy reuses output filenames (its counter
    # resets), and browsers that cached /view responses under the old
    # max-age=3600 keep serving stale copies until expiry — no-store only
    # affects future responses. A per-render unique URL makes reuse unable
    # to collide with an old cache entry. The view route ignores the param.
    return f"/api/foxden/view?{q}&v={time.time_ns()}"


def log_tail(n: int = 30) -> list[str]:
    try:
        with comfy_log().open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 24_000))
            return fh.read().decode(errors="replace").splitlines()[-n:]
    except OSError:
        return []


def normalize_status(pid: str, hist: dict | None, queue: dict | None) -> dict:
    """Pure: ComfyUI history entry (or None) + /queue payload -> our shape."""
    if hist:
        st = hist.get("status") or {}
        if st.get("status_str") == "error":
            msgs = [m for m in st.get("messages", [])
                    if isinstance(m, list) and m and m[0] == "execution_error"]
            why = (msgs[-1][1].get("exception_message") if msgs
                   and isinstance(msgs[-1][1], dict) else None)
            return {"state": "error", "outputs": [],
                    "error": why or "ComfyUI reported an execution error",
                    "log_tail": log_tail()}
        images = [im for node in (hist.get("outputs") or {}).values()
                  for im in node.get("images", [])
                  if im.get("type") == "output"]
        if images:
            return {"state": "done", "outputs": [view_url(i) for i in images],
                    "_images": images}
        if st.get("completed") or st.get("status_str") == "success":
            # silence is not success
            return {"state": "error", "outputs": [],
                    "error": "ComfyUI finished with NO output images",
                    "log_tail": log_tail()}
        return {"state": "running", "outputs": []}
    for row in (queue or {}).get("queue_running", []):
        if len(row) > 1 and row[1] == pid:
            return {"state": "running", "outputs": []}
    for row in (queue or {}).get("queue_pending", []):
        if len(row) > 1 and row[1] == pid:
            return {"state": "queued", "outputs": []}
    return {"state": "unknown", "outputs": []}


@router.get("/status/{prompt_id}")
def status(prompt_id: str, background: BackgroundTasks):
    if not prompt_id.replace("-", "").isalnum():
        raise HTTPException(400, "bad prompt id")
    try:
        _s, hist = _json(f"/history/{urllib.parse.quote(prompt_id)}")
        entry = (hist or {}).get(prompt_id) if isinstance(hist, dict) else None
        queue = None if entry else _json("/queue")[1]
    except ComfyDown as e:
        raise _http_down(e)
    out = normalize_status(prompt_id, entry, queue)
    if out["state"] == "unknown":
        young = time.time() - _pending_meta.get(prompt_id, {}).get(
            "submitted", 0) < 15
        if young:
            out["state"] = "queued"     # submit/queue race window
        else:
            # Comfy removes a finished prompt from /queue and writes its
            # history entry in two steps; a poll landing in that gap sees it
            # in neither (2026-10-17: "unknown prompt id" shown for a render
            # that was completing successfully). Re-check once before
            # declaring death — the second look finds the history entry.
            time.sleep(1.5)
            try:
                _s2, hist2 = _json(f"/history/{urllib.parse.quote(prompt_id)}")
                entry2 = (hist2 or {}).get(prompt_id) if isinstance(hist2, dict) else None
                queue2 = None if entry2 else _json("/queue")[1]
                out = normalize_status(prompt_id, entry2, queue2)
            except ComfyDown:
                pass
            if out["state"] == "unknown":
                out.update(state="error", error="unknown prompt id",
                           log_tail=log_tail())
    images = out.pop("_images", None)
    if out["state"] == "done" and images:
        _log_recent(prompt_id, images)
        if prompt_id not in _delivered:       # once per render, off the poll path
            if len(_delivered) > 1000:
                _delivered.clear()
            _delivered.add(prompt_id)
            background.add_task(deliver_images, images)
    return out


# ---------------------------------------------------------------- recent

def _log_recent(pid: str, images: list[dict]) -> None:
    meta = _pending_meta.get(pid)
    if pid in _logged or not meta:
        return
    _logged.add(pid)
    _prune_logged()
    entry = {k: meta[k] for k in ("prompt", "workflow", "seed", "width",
                                  "height", "steps", "loras")}
    entry["suspended_loras"] = meta.get("suspended_loras", [])
    entry["denoise"] = meta.get("denoise", 1.0)
    entry["input_image"] = meta.get("input_image")
    # Two-reference / scale-mode fields (2026-12-01) are recorded only where
    # they mean something: a second reference when one was sent, the scale
    # mode only for a workflow whose caps carry scale_mode.
    if meta.get("input_image2"):
        entry["input_image2"] = meta["input_image2"]
    if workflow_caps(meta.get("workflow")).get("scale_mode"):
        entry["scale_mode"] = meta.get("scale_mode") or "rescale"
    entry.update(prompt_id=pid, ts=int(time.time()),
                 outputs=[{"filename": i["filename"],
                           "subfolder": i.get("subfolder", ""),
                           "type": i.get("type", "output")} for i in images])
    try:
        d = data_dir()
        d.mkdir(parents=True, exist_ok=True)
        with (d / "recent.jsonl").open("a") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        log.warning("foxden recent log write failed", exc_info=True)
    # Issue #14 A1: the same recipe, once per output file, in the shared
    # provenance log. The delivery copy (same filename, another folder)
    # gets no separate record — latest_for_path(filename) already finds
    # this one, and a copy is not a new generation.
    for o in entry.get("outputs", []):
        sub = (o.get("subfolder") or "").strip("/ ")
        name = o.get("filename") or ""
        if not name:
            continue
        # Issue #14 A2: embed the recipe in the output file first
        # (best-effort — the file may live outside the gallery root),
        # then log it with the final bytes' sha256.
        _record_embedded(
            _gallery_mod.GALLERY_ROOT / sub / name,
            f"{sub}/{name}" if sub else name, "foxden",
            prompt=meta.get("prompt"), workflow=meta.get("workflow"),
            seed=meta.get("seed"), steps=meta.get("steps"),
            width=meta.get("width"), height=meta.get("height"),
            loras=meta.get("loras"), denoise=meta.get("denoise"),
            input_image=meta.get("input_image"),
            parent_image=meta.get("parent_image"),
            extra={k: entry[k] for k in ("input_image2", "scale_mode")
                   if k in entry})


def _read_rows() -> list[dict]:
    """All recent.jsonl rows, oldest first; corrupt lines skipped.

    Incremental tail cache (2026-12-05): /recent used to re-read and
    re-parse the whole 12.9 MB log on every call. The log is
    append-only, so the parsed rows are kept with the byte offset they
    were read to, and only appended bytes are parsed on growth — the
    same discipline as provenance.read_records, whose
    _parse_tail_bytes this reuses (require_path=False: a recent row is
    any parsed JSON value). A smaller file or a new inode (rotation /
    rewrite) falls back to a full re-parse. A COPY is returned: /recent
    sorts the rows and stamps a "urls" key onto them, and that must
    never reorder or annotate the cached list itself."""
    global _recent_cache
    p = data_dir() / "recent.jsonl"
    try:
        st = p.stat()
    except OSError:
        st = None
    if st is None:
        _recent_cache = {"path": str(p), "ino": None, "size": -1,
                         "offset": 0, "rows": []}
        return []
    cached = _recent_cache
    if (cached is not None and cached["path"] == str(p)
            and cached["ino"] == st.st_ino):
        if st.st_size == cached["size"]:
            return list(cached["rows"])
        if st.st_size > cached["offset"] and st.st_size >= cached["size"]:
            try:
                with p.open("rb") as fh:
                    fh.seek(cached["offset"])
                    tail = fh.read()
            except OSError:
                tail = b""
            new_rows, consumed = _prov._parse_tail_bytes(
                tail, require_path=False)
            cached["rows"].extend(new_rows)
            cached["offset"] += consumed
            cached["size"] = st.st_size
            return list(cached["rows"])
        # else: shrank — fall through to a full re-parse
    rows = []
    try:
        raw = p.read_bytes()
    except OSError:
        raw = b""
    for line in raw.decode("utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    _recent_cache = {"path": str(p), "ino": st.st_ino,
                     "size": st.st_size, "offset": len(raw),
                     "rows": rows}
    return list(rows)


_recent_cache: dict | None = None  # {"path", "ino", "size", "offset", "rows"}


@router.get("/provenance")
def provenance(path: str):
    """Latest provenance record for one image path (Chunk A UX, 2026-11-11).

    The zoom viewer's settings column shows what Reuse settings would
    apply; this is its data source (PR #18's latest_for_path). No record
    is a normal outcome (pre-provenance images) -> 404, the viewer falls
    back to the recent entry it already has.
    """
    rec = _prov.latest_for_path(path)
    if rec is None:
        raise HTTPException(404, "no provenance record for this path")
    return rec


@router.get("/recent")
def recent(limit: int = 12):
    limit = max(1, min(limit, 100))
    rows = _read_rows()
    # newest first by completion time (reconciled rows are appended late but
    # carry their real ts); stable for rows without one
    rows.sort(key=lambda r: r.get("ts") or 0)
    items = list(reversed(rows))[:limit]
    for it in items:
        it["urls"] = [view_url(o) for o in it.get("outputs", [])]
    return {"items": items, "total": len(rows)}


# ------------------------------------------------------------- delivery

_DELIVERY_GC_DAYS = 7


def _gc_delivery(d: Path) -> None:
    """Delete staged renders older than _DELIVERY_GC_DAYS (2026-11-28):
    the temp dir is a session cache, not an archive — saved outputs live
    in the gallery/library, everything else ages out. Best-effort, never
    raises."""
    cutoff = time.time() - _DELIVERY_GC_DAYS * 86400
    try:
        for f in d.iterdir():
            try:
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                continue
    except OSError:
        pass


def deliver_images(images: list[dict]) -> int:
    """COPY output images (fetched via ComfyUI /view) into the staging
    dir (EllieEdit temp since 2026-11-28 — was the network share).
    Copy, never move — ComfyUI's output dir stays authoritative.
    Idempotent: an existing file of the same name is left alone. Staged
    files are garbage-collected after _DELIVERY_GC_DAYS. Never raises:
    delivery is a convenience and must not break generation. Returns
    files written."""
    d = delivery_dir()
    try:
        d.mkdir(exist_ok=True)
    except FileNotFoundError:
        if os.environ.get("ELLIEEDIT_FOXDEN_DELIVERY_DIR"):
            # env-overridden target: never conjure its parent dirs (the
            # old share-leaf contract — a missing mount must not silently
            # fill the local disk, and a missing share must not appear)
            log.warning("foxden delivery dir unavailable: %s", d, exc_info=True)
            return 0
        d.mkdir(parents=True, exist_ok=True)   # default temp: ours to create
    except OSError:
        log.warning("foxden delivery dir unavailable: %s", d, exc_info=True)
        return 0
    _gc_delivery(d)
    n = 0
    for im in images:
        fn = im.get("filename") or ""
        if (not fn or "/" in fn or "\\" in fn or fn.startswith(".")
                or im.get("type", "output") != "output"):
            continue
        dest = d / fn
        if dest.exists():
            continue
        q = urllib.parse.urlencode({"filename": fn,
                                    "subfolder": im.get("subfolder", ""),
                                    "type": "output"})
        try:
            st, body, _h = _comfy(f"/view?{q}", timeout=60)
            if st != 200 or not body:
                continue
            tmp = d / (fn + ".part")
            tmp.write_bytes(body)
            tmp.replace(dest)
            n += 1
        except Exception:               # convenience path: never break callers
            log.warning("foxden delivery failed for %s", fn, exc_info=True)
    return n


# ------------------------------------------------------------- reconcile

def _foxden_images(entry: dict) -> list[dict]:
    return [{"filename": im["filename"], "subfolder": im.get("subfolder", ""),
             "type": "output"}
            for node in (entry.get("outputs") or {}).values()
            for im in node.get("images", [])
            if im.get("type") == "output"
            and str(im.get("filename", "")).startswith("foxden_")]


def _meta_from_graph(graph) -> dict:
    """Best-effort recovery of what was rendered from the graph ComfyUI kept
    in history, so reconciled renders still support Reuse settings. Anything
    unrecoverable stays None / '(reconciled)'."""
    meta = {"prompt": "(reconciled)", "workflow": None, "seed": None,
            "width": None, "height": None, "steps": None, "loras": []}
    if not isinstance(graph, dict):
        return meta
    try:
        sl = find_slots(graph)
        pid, pkey = sl["prompt"]
        text = graph[pid]["inputs"].get(pkey)
        if isinstance(text, str) and text.strip():
            meta["prompt"] = text
        seed = graph[sl["seed"]]["inputs"].get("noise_seed")
        if isinstance(seed, int):
            meta["seed"] = seed
        if sl["size"]:
            ins = graph[sl["size"][0]]["inputs"]
            meta["width"], meta["height"] = ins.get("width"), ins.get("height")
        if sl["steps"]:
            meta["steps"] = graph[sl["steps"][0]]["inputs"].get("steps")
        for n in graph.values():
            dn = n.get("inputs", {}).get("denoise")
            if isinstance(dn, (int, float)) and not isinstance(dn, bool):
                meta["denoise"] = float(dn)
            if n.get("class_type") == "LoadImage" and isinstance(n["inputs"].get("image"), str):
                meta["input_image"] = n["inputs"]["image"]
        # Two-reference graphs (2026-12-03): recover BY ROLE, so a reconciled
        # render's Reuse settings name both references (the loop above left
        # the last LoadImage in input_image) and the scale mode the switch
        # was left on.
        slots = _ref_image_slots(graph)
        if len(slots) >= 2:
            meta["input_image"] = graph[slots[0]]["inputs"].get("image")
            meta["input_image2"] = graph[slots[1]]["inputs"].get("image")
            scale_sw, _i2i_sw = _latent_switches(graph)
            if scale_sw is not None:
                meta["scale_mode"] = ("rescale"
                                      if graph[scale_sw]["inputs"]["boolean"]
                                      else "resize")
        for nid in sorted((k for k, n in graph.items() if k.isdigit()
                           and n.get("class_type") == "LoraLoaderModelOnly"),
                          key=int):
            ins = graph[nid]["inputs"]
            if isinstance(ins.get("lora_name"), str):
                meta["loras"].append({"name": ins["lora_name"],
                                      "strength_model": ins.get("strength_model", 1.0)})
    except Exception:                       # unusual graph: keep what we have
        log.debug("foxden meta recovery partial", exc_info=True)
    return meta


def _entry_ts(entry: dict) -> int:
    best = None
    for m in (entry.get("status") or {}).get("messages", []):
        if (isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict)
                and m[0] in ("execution_start", "execution_success")
                and isinstance(m[1].get("timestamp"), (int, float))):
            best = int(m[1]["timestamp"] / 1000)
            if m[0] == "execution_success":
                break
    return best or int(time.time())


@router.post("/recent/reconcile")
def reconcile(force: bool = False):
    """Adopt renders ComfyUI finished that no client observed (tab left, device
    asleep). Scans ComfyUI /history for foxden_* outputs not yet in
    recent.jsonl, appends them, and copies them (plus the latest known renders)
    to the delivery folder. History can be 50MB+, so this is NOT run per
    /recent call: the frontend calls it on tab activation (throttled unless
    force) and from the refresh button (force)."""
    global _last_reconcile
    if not _reconcile_lock.acquire(blocking=False):
        return {"skipped": "busy", "added": 0, "delivered": 0}
    try:
        if not force and time.time() - _last_reconcile < RECONCILE_MIN_AGE:
            return {"skipped": "recent", "added": 0, "delivered": 0}
        cap = int(os.environ.get("ELLIEEDIT_FOXDEN_HISTORY_MAX", "500"))
        try:
            st, hist = _json(f"/history?max_items={cap}", timeout=180)
        except ComfyDown as e:
            raise _http_down(e)
        if st != 200 or not isinstance(hist, dict):
            raise HTTPException(502, f"ComfyUI history unavailable (HTTP {st})")
        rows = _read_rows()
        known_pids = {r.get("prompt_id") for r in rows} | _logged
        known_files = {o.get("filename") for r in rows
                       for o in r.get("outputs", [])}
        fresh = []
        for pid, entry in hist.items():
            if not isinstance(entry, dict) or pid in known_pids:
                continue
            imgs = _foxden_images(entry)
            if not imgs or any(i["filename"] in known_files for i in imgs):
                continue
            graph = (entry.get("prompt") or [None, None, None])[2:3]
            row = _meta_from_graph(graph[0] if graph else None)
            row.update(prompt_id=pid, ts=_entry_ts(entry), outputs=imgs,
                       reconciled=True)
            fresh.append(row)
        fresh.sort(key=lambda r: r["ts"])
        if fresh:
            try:
                d = data_dir()
                d.mkdir(parents=True, exist_ok=True)
                with (d / "recent.jsonl").open("a") as fh:
                    for r in fresh:
                        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            except OSError as e:
                raise HTTPException(500, f"could not write recent log: {e}")
            _logged.update(r["prompt_id"] for r in fresh)
            # Issue #14 A1: reconciled renders get provenance records too,
            # with whatever the graph recovery managed (unrecoverable fields
            # stay None — the helper never invents them).
            for r in fresh:
                for o in r.get("outputs", []):
                    sub = (o.get("subfolder") or "").strip("/ ")
                    name = o.get("filename") or ""
                    if not name:
                        continue
                    # Issue #14 A2: embed first (best-effort), log with
                    # the final bytes' sha256 — as in the generate path.
                    _record_embedded(
                        _gallery_mod.GALLERY_ROOT / sub / name,
                        f"{sub}/{name}" if sub else name, "foxden",
                        # "(reconciled)" is a recovery placeholder, not a
                        # prompt — record it as absent, never invented.
                        prompt=(None if r.get("prompt") == "(reconciled)"
                                else r.get("prompt")),
                        workflow=r.get("workflow"),
                        seed=r.get("seed"), steps=r.get("steps"),
                        width=r.get("width"), height=r.get("height"),
                        loras=r.get("loras"), denoise=r.get("denoise"),
                        input_image=r.get("input_image"),
                        extra={"reconciled": True,
                               **{k: r[k] for k in ("input_image2", "scale_mode")
                                  if r.get(k)}})
        deliver = [o for r in fresh for o in r["outputs"]]
        deliver += [o for r in rows[-DELIVER_BACKFILL:]
                    for o in r.get("outputs", [])]
        delivered = deliver_images(deliver)
        _last_reconcile = time.time()
        return {"scanned": len(hist), "added": len(fresh),
                "delivered": delivered, "delivery_dir": str(delivery_dir())}
    finally:
        _reconcile_lock.release()


# ------------------------------------------------------- view / upload

@router.get("/view")
def view(filename: str, subfolder: str = "", type: str = "output"):
    """Proxy a ComfyUI image (the browser may not reach :8188 directly)."""
    if (type not in ("output", "input", "temp") or not filename
            or "/" in filename or "\\" in filename or ".." in subfolder
            or subfolder.startswith(("/", "\\"))):
        raise HTTPException(400, "bad view parameters")
    q = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder,
                                "type": type})
    try:
        status_, body, hdr = _comfy(f"/view?{q}", timeout=60)
    except ComfyDown as e:
        raise _http_down(e)
    if status_ != 200:
        raise HTTPException(404, "image not found in ComfyUI")
    ctype = next((v for k, v in hdr.items() if k.lower() == "content-type"),
                 "image/png")
    # no-store (2026-11-21): Comfy reuses output filenames (its counter
    # resets), so a max-age cached copy of Klein_00001_.png can be an older
    # render entirely — the "canvas shows the wrong image" bug. Filenames
    # are not content-addressed; never cache them.
    return Response(body, media_type=ctype,
                    headers={"Cache-Control": "no-store"})


@router.post("/upload")
async def upload(request: Request):
    """Raw multipart passthrough to ComfyUI /upload/image (field `image`).
    Nothing is stored here; no multipart parser dependency needed."""
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("multipart/form-data"):
        raise HTTPException(400, "multipart/form-data with an `image` field")
    body = await request.body()
    if not body or len(body) > UPLOAD_MAX:
        raise HTTPException(400, "empty or oversized upload (25MB max)")
    try:
        status_, resp = await run_in_threadpool(
            lambda: _json("/upload/image", data=body,
                          headers={"Content-Type": ctype}, method="POST",
                          timeout=60))
    except ComfyDown as e:
        raise _http_down(e)
    if status_ != 200 or not isinstance(resp, dict) or "name" not in resp:
        raise HTTPException(400, f"ComfyUI upload failed (HTTP {status_})")
    return {"name": resp["name"], "subfolder": resp.get("subfolder", ""),
            "type": resp.get("type", "input")}


@router.get("/inputs")
def inputs():
    """Images ComfyUI currently lists as LoadImage choices (upload listing)."""
    try:
        _s, info = _json("/object_info/LoadImage")
    except ComfyDown as e:
        raise _http_down(e)
    try:
        names = info["LoadImage"]["input"]["required"]["image"][0]
    except (TypeError, KeyError, IndexError):
        names = []
    names = [n for n in names if isinstance(n, str)]
    # Chunk A UX (2026-11-11): the raw ComfyUI list is alphabetical and can
    # be hundreds long — unusable as a chip strip. Alongside the names this
    # returns a ``recency`` map (input name -> last-used ISO ts) harvested
    # from the shared provenance log (input_image fields, newest record
    # wins), so the browser can default to recency order. Sorting/filtering
    # itself lives in the pure frontend helpers (foxden-inputs.js).
    recency: dict = {}
    try:
        for rec in _prov.read_records():
            ii = rec.get("input_image")
            if isinstance(ii, str) and ii:
                ts = rec.get("ts") or ""
                if ts > recency.get(ii, ""):
                    recency[ii] = ts
    except Exception:                      # provenance is a convenience here
        log.debug("inputs recency harvest failed", exc_info=True)
    return {"items": names, "recency": recency}


# ---------------------------------------------------------------- presets
# Task 5 addendum 2 (2026-10-14): named workspace presets + auto-remembered
# last state, server-backed at data/foxden/presets.json (same dir as
# recent.jsonl) so they follow the operator across devices. The form state is
# an opaque-but-bounded dict (the frontend owns its shape: prompt, workflow,
# aspect/input image, seed, steps, denoise, LoRA pins + suspended tray).

PRESETS_FILE = "presets.json"
PRESET_MAX = 200
PRESET_NAME_MAX = 60
PRESET_STATE_MAX_BYTES = 64 * 1024
_presets_lock = threading.Lock()


def _presets_path() -> Path:
    return data_dir() / PRESETS_FILE


# Preset namespaces (2026-12-18): Generate presets and Mask presets
# share this file/endpoint family but never mix — Mask gets its own
# namespace key. Old files without mask_presets read as empty there;
# the default namespace keeps the exact old shape and behavior.
PRESET_NAMESPACES = {"generate": "presets", "mask": "mask_presets"}


def _preset_key(namespace: str) -> str:
    key = PRESET_NAMESPACES.get(namespace or "generate")
    if key is None:
        raise HTTPException(400, f"unknown preset namespace: {namespace}")
    return key


def _load_presets() -> dict:
    p = _presets_path()
    empty = {"presets": {}, "mask_presets": {}, "last": None}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return empty
    except (OSError, ValueError):
        try:                                   # keep the damaged file for rescue
            p.replace(p.with_suffix(".json.corrupt"))
        except OSError:
            pass
        return empty
    if not isinstance(raw, dict) or not isinstance(raw.get("presets"), dict):
        return empty
    return {"presets": raw["presets"],
            "mask_presets": raw.get("mask_presets")
                if isinstance(raw.get("mask_presets"), dict) else {},
            "last": raw.get("last") if isinstance(raw.get("last"), dict) else None}


def _save_presets(d: dict) -> None:
    p = _presets_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)                         # atomic: never a half-written file


def _check_state(state: dict) -> None:
    if len(json.dumps(state, ensure_ascii=False).encode("utf-8")) > PRESET_STATE_MAX_BYTES:
        raise HTTPException(413, "preset state too large")


class PresetBody(BaseModel):
    name: str
    state: dict
    namespace: str = "generate"


class LastBody(BaseModel):
    state: dict


@router.get("/presets")
def presets_list(namespace: str = "generate"):
    key = _preset_key(namespace)
    d = _load_presets()
    return {"presets": [{"name": n, "ts": v.get("ts"), "state": v.get("state", {})}
                        for n, v in sorted(d[key].items(), key=lambda kv: kv[0].lower())],
            "last": d["last"] if key == "presets" else None}


@router.post("/presets")
def presets_save(body: PresetBody):
    name = " ".join(body.name.split())
    if not name or len(name) > PRESET_NAME_MAX or name.startswith("_"):
        raise HTTPException(400, f"name must be 1-{PRESET_NAME_MAX} chars and not start with '_'")
    _check_state(body.state)
    key = _preset_key(body.namespace)
    with _presets_lock:
        d = _load_presets()
        if name not in d[key] and len(d[key]) >= PRESET_MAX:
            raise HTTPException(400, "too many presets")
        existed = name in d[key]
        d[key][name] = {"ts": int(time.time()), "state": body.state}
        _save_presets(d)
    return {"saved": name, "overwrote": existed, "count": len(d[key])}


@router.delete("/presets/{name}")
def presets_delete(name: str, namespace: str = "generate"):
    key = _preset_key(namespace)
    with _presets_lock:
        d = _load_presets()
        if name not in d[key]:
            raise HTTPException(404, "no such preset")
        del d[key][name]
        _save_presets(d)
    return {"deleted": name, "count": len(d[key])}


@router.put("/last")
def last_save(body: LastBody):
    """Auto-remember: the in-progress composition (reload/sleep/crash safe)."""
    _check_state(body.state)
    with _presets_lock:
        d = _load_presets()
        d["last"] = body.state
        _save_presets(d)
    return {"ok": True}


# ------------------------------------------------------------ session resume
# Last-session snapshot (2026-12-17): ONE slot, replace semantics — the
# operator asked for the last snapshot, not every snapshot. Server-side
# at data/foxden/session.json beside presets.json so it survives browser
# refresh/inactivity and follows across devices. The frontend owns the
# shape (studio-session.js); the server only bounds and stores it.
# History entries reference temp files: existence is the frontend's
# check on resume (vanished refs degrade marked-missing, never fatal).

SESSION_FILE = "session.json"
SESSION_MAX_BYTES = 256 * 1024
_session_lock = threading.Lock()


def _session_path() -> Path:
    return data_dir() / SESSION_FILE


@router.get("/session")
def session_get():
    try:
        raw = json.loads(_session_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"snapshot": None}
    except (OSError, ValueError):
        return {"snapshot": None}   # damaged slot = no snapshot, never fatal
    return {"snapshot": raw if isinstance(raw, dict) else None}


@router.put("/session")
def session_put(body: LastBody):
    if len(json.dumps(body.state, ensure_ascii=False).encode("utf-8")) > SESSION_MAX_BYTES:
        raise HTTPException(413, "session snapshot too large")
    with _session_lock:
        p = _session_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(body.state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)          # atomic replace: last snapshot wins whole
    return {"ok": True}


@router.delete("/session")
def session_delete():
    with _session_lock:
        try:
            _session_path().unlink()
        except FileNotFoundError:
            pass
    return {"ok": True}
