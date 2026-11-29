"""FoxDen tests — workflow editing, status normalization, config, upload.
No live ComfyUI: backend.routers.foxden._comfy is monkeypatched."""

import copy
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import provenance as _prov
from backend.main import app
from backend.routers import foxden

# API/prompt-format klein skeleton with the VERIFIED ids (work order
# amendment 2026-10-13). If the real file is reachable, tests also run on it.
KLEIN = {
    "743": {"class_type": "LoaderGGUF", "inputs": {"gguf_name": "flux-2-klein-9b-Q8_0.gguf"}},
    "744": {"class_type": "ClipLoaderGGUF", "inputs": {"clip_name": "Qwen3-8B-Q8_0.gguf", "type": "flux2"}},
    "668": {"class_type": "YANC.MultilineString", "inputs": {"string": "old prompt"}},
    "669": {"class_type": "CLIPTextEncode", "inputs": {"text": ["668", 0], "clip": ["744", 0]}},
    "670": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["669", 0]}},
    "735": {"class_type": "CFGGuider", "inputs": {"model": ["743", 0], "positive": ["669", 0], "negative": ["670", 0], "cfg": 1.0}},
    "730": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}},
    "729": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "731": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": 1024, "height": 1024}},
    "732": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    "733": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["730", 0], "guider": ["735", 0], "sampler": ["732", 0], "sigmas": ["731", 0], "latent_image": ["729", 0]}},
    "734": {"class_type": "VAEDecode", "inputs": {"samples": ["733", 0], "vae": ["737", 0]}},
    "737": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
    "736": {"class_type": "SaveImage", "inputs": {"images": ["734", 0], "filename_prefix": "foxden"}},
}

REAL = Path("/mnt/e/comfyui/user/default/workflows/klein_gen_basic.json")


def graphs():
    # CFGGuider-family contract pins run on the skeleton only: the real
    # klein_gen_basic.json swapped to the KSampler/denoise-gated shape
    # (2026-11-17), whose contract is pinned by the klein4b tests below.
    return [pytest.param(KLEIN, id="fixture")]


def klein_swap_graphs():
    """Real denoise-gated klein graphs (4b + 9b) when reachable."""
    out = []
    for path, name in ((Path("/mnt/e/comfyui/user/default/workflows/klein_4b_gen_basic.json"), "real-klein-4b"),
                       (REAL, "real-klein-9b")):
        if path.is_file():
            out.append(pytest.param(json.loads(path.read_text()), id=name))
    return out


class L:
    def __init__(self, name, s=1.0):
        self.name, self.strength_model = name, s


@pytest.fixture
def env(tmp_path, monkeypatch):
    wf = tmp_path / "wf"
    wf.mkdir()
    (wf / "klein_gen_basic.json").write_text(json.dumps(KLEIN))
    lo = tmp_path / "loras"
    (lo / "_Flux").mkdir(parents=True)
    (lo / "a.safetensors").write_bytes(b"x")
    (lo / "_Flux" / "b.safetensors").write_bytes(b"x")
    (lo / "notes.txt").write_text("no")
    monkeypatch.setenv("ELLIEEDIT_COMFY_WORKFLOWS_DIR", str(wf))
    monkeypatch.setenv("ELLIEEDIT_COMFY_LORAS_DIR", str(lo))
    monkeypatch.setenv("ELLIEEDIT_FOXDEN_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ELLIEEDIT_COMFY_LOG", str(tmp_path / "comfy.log"))
    (tmp_path / "share").mkdir()                    # the parent share exists...
    monkeypatch.setenv("ELLIEEDIT_FOXDEN_DELIVERY_DIR",
                       str(tmp_path / "share" / "_FoxDen"))  # ...the leaf doesn't
    # provenance is repo-global by default; tests must never read/write the
    # real log (Chunk A: /inputs and /provenance now consult it)
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(tmp_path / "prov.jsonl"))
    foxden._pending_meta.clear()
    foxden._logged.clear()
    foxden._delivered.clear()
    monkeypatch.setattr(foxden, "_last_reconcile", 0.0)
    return tmp_path


@pytest.fixture
def client(env):
    return TestClient(app)


# ---------------------------------------------------- workflow editing

@pytest.mark.parametrize("g", graphs())
def test_slot_discovery_matches_verified_ids(g):
    s = foxden.find_slots(g)
    assert s["prompt"] == ("668", "string")
    assert s["seed"] == "730"
    assert s["guider"] == "735" and s["model_src"] == "743"
    assert sorted(s["size"]) == ["729", "731"] and s["steps"] == ["731"]


@pytest.mark.parametrize("g", graphs())
def test_prompt_seed_size_steps(g):
    before = json.dumps(g, sort_keys=True)
    wf = foxden.apply_edits(g, "a fox", 42, 1024, 576, [], 8)
    assert wf["668"]["inputs"]["string"] == "a fox"
    assert wf["730"]["inputs"]["noise_seed"] == 42
    for nid in ("729", "731"):                     # BOTH literal sites
        assert (wf[nid]["inputs"]["width"], wf[nid]["inputs"]["height"]) == (1024, 576)
    assert wf["731"]["inputs"]["steps"] == 8
    assert wf["743"]["inputs"].get("gguf_name") == g["743"]["inputs"].get("gguf_name")
    assert json.dumps(g, sort_keys=True) == before  # input untouched
    foxden.validate_graph(wf)
    json.dumps(wf)


def test_size_requires_both_and_snaps():
    with pytest.raises(Exception):
        foxden.apply_edits(KLEIN, "x", 1, width=512)
    wf = foxden.apply_edits(KLEIN, "x", 1, 1000, 570)
    assert wf["729"]["inputs"]["width"] == 1008
    assert wf["729"]["inputs"]["height"] == 576


@pytest.mark.parametrize("g", graphs())
def test_single_lora_splice(g):
    wf = foxden.apply_edits(g, "x", 1, loras=[L("a.safetensors", 0.7)])
    new = [k for k, v in wf.items() if k not in g
           and v["class_type"] == "LoraLoaderModelOnly"]
    assert len(new) == 1
    n = wf[new[0]]
    assert n["class_type"] == "LoraLoaderModelOnly"
    assert n["inputs"]["model"] == ["743", 0]
    assert n["inputs"]["strength_model"] == 0.7
    assert wf["735"]["inputs"]["model"] == [new[0], 0]
    foxden.validate_graph(wf)


@pytest.mark.parametrize("g", graphs())
def test_chained_multi_lora_edges(g):
    wf = foxden.apply_edits(g, "x", 1, loras=[L("a"), L("b"), L("c")])
    new = sorted((k for k, v in wf.items() if k not in g
                  and v["class_type"] == "LoraLoaderModelOnly"), key=int)
    assert len(new) == 3
    assert wf[new[0]]["inputs"]["model"] == ["743", 0]
    assert wf[new[1]]["inputs"]["model"] == [new[0], 0]
    assert wf[new[2]]["inputs"]["model"] == [new[1], 0]
    assert wf["735"]["inputs"]["model"] == [new[2], 0]
    assert [wf[k]["inputs"]["lora_name"] for k in new] == ["a", "b", "c"]
    foxden.validate_graph(wf)


def test_validate_graph_catches_dangling_edge():
    bad = json.loads(json.dumps(KLEIN))
    bad["735"]["inputs"]["model"] = ["999", 0]
    with pytest.raises(ValueError):
        foxden.validate_graph(bad)


def test_workflow_loaded_fresh_each_request(env):
    p = env / "wf" / "klein_gen_basic.json"
    a = foxden.load_workflow("klein")
    changed = json.loads(json.dumps(KLEIN))
    changed["668"]["inputs"]["string"] = "edited on disk"
    p.write_text(json.dumps(changed))
    assert foxden.load_workflow("klein")["668"]["inputs"]["string"] == "edited on disk"
    assert a["668"]["inputs"]["string"] == "old prompt"


def test_ui_graph_format_rejected(env):
    (env / "wf" / "klein_gen_basic.json").write_text(json.dumps({"nodes": [], "links": []}))
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/foxden/generate", json={"prompt": "x"}).status_code == 500


# ------------------------------------------------------------ generate

def fake_comfy(monkeypatch, routes):
    calls = []

    def f(path, data=None, headers=None, method=None, timeout=30):
        calls.append((path, data, headers, method))
        for prefix, resp in routes.items():
            if path.startswith(prefix):
                if isinstance(resp, Exception):
                    raise resp
                st, body = resp
                return st, (body if isinstance(body, bytes) else json.dumps(body).encode()), {}
        raise AssertionError(f"unmocked {path}")
    monkeypatch.setattr(foxden, "_comfy", f)
    return calls


def test_generate_submits_edited_graph(client, monkeypatch):
    calls = fake_comfy(monkeypatch, {"/prompt": (200, {"prompt_id": "pid-1", "node_errors": {}})})
    r = client.post("/api/foxden/generate", json={
        "prompt": "a fox", "seed": 7, "width": 576, "height": 1024,
        "loras": [{"name": "a.safetensors", "strength_model": 0.5}], "steps": 6})
    assert r.status_code == 200 and r.json()["prompt_id"] == "pid-1"
    sent = json.loads(calls[0][1])["prompt"]
    assert sent["668"]["inputs"]["string"] == "a fox"
    assert sent["731"]["inputs"]["steps"] == 6
    assert any(n["class_type"] == "LoraLoaderModelOnly" for n in sent.values())


def test_generate_node_errors_400(client, monkeypatch):
    fake_comfy(monkeypatch, {"/prompt": (400, {"error": {"message": "Prompt outputs failed validation"},
        "node_errors": {"743": {"class_type": "LoaderGGUF", "errors": [{"message": "Value not in list", "details": "gguf_name"}]}}})})
    r = client.post("/api/foxden/generate", json={"prompt": "x"})
    assert r.status_code == 400 and "node 743" in r.json()["detail"]
    # 200 with node_errors is still loud
    fake_comfy(monkeypatch, {"/prompt": (200, {"prompt_id": "p", "node_errors": {"1": {"class_type": "X", "errors": []}}})})
    assert client.post("/api/foxden/generate", json={"prompt": "x"}).status_code == 400


def test_generate_validation(client, monkeypatch):
    fake_comfy(monkeypatch, {})
    assert client.post("/api/foxden/generate", json={"prompt": "  "}).status_code == 400
    assert client.post("/api/foxden/generate", json={"prompt": "x", "workflow": "zzz"}).status_code == 400
    assert client.post("/api/foxden/generate", json={"prompt": "x", "loras": [{"name": "../../evil.safetensors"}]}).status_code == 400
    assert client.post("/api/foxden/generate", json={"prompt": "x", "loras": [{"name": "a.safetensors", "strength_model": 99}]}).status_code == 400


def test_generate_comfy_down_502(client, monkeypatch):
    fake_comfy(monkeypatch, {"/prompt": foxden.ComfyDown("refused")})
    assert client.post("/api/foxden/generate", json={"prompt": "x"}).status_code == 502


# ------------------------------------------------------------- status

IM = {"filename": "foxden_00001_.png", "subfolder": "", "type": "output"}


def hist(status_str="success", completed=True, outputs=None, messages=None):
    return {"status": {"status_str": status_str, "completed": completed, "messages": messages or []},
            "outputs": outputs if outputs is not None else {}}


def test_normalize_done_with_outputs():
    s = foxden.normalize_status("p", hist(outputs={"736": {"images": [IM]}}), None)
    assert s["state"] == "done" and len(s["outputs"]) == 1
    assert s["outputs"][0].startswith("/api/foxden/view?filename=foxden_00001_.png")


def test_normalize_done_empty_is_error_with_log_tail(env):
    (env / "comfy.log").write_text("\n".join(f"line {i}" for i in range(100)))
    s = foxden.normalize_status("p", hist(outputs={}), None)
    assert s["state"] == "error" and "NO output" in s["error"]
    assert s["log_tail"][-1] == "line 99" and len(s["log_tail"]) == 30
    # temp-only previews are not outputs either
    s = foxden.normalize_status("p", hist(outputs={"9": {"images": [dict(IM, type="temp")]}}), None)
    assert s["state"] == "error"


def test_normalize_error_and_passthrough():
    msg = [["execution_error", {"exception_message": "CUDA out of memory"}]]
    s = foxden.normalize_status("p", hist("error", True, messages=msg), None)
    assert s["state"] == "error" and "CUDA" in s["error"]
    q = {"queue_running": [[0, "p", {}]], "queue_pending": [[1, "q", {}]]}
    assert foxden.normalize_status("p", None, q)["state"] == "running"
    assert foxden.normalize_status("q", None, q)["state"] == "queued"
    assert foxden.normalize_status("p", hist(completed=False, status_str="running"), None)["state"] == "running"


def test_status_endpoint_logs_recent_once(client, env, monkeypatch):
    fake_comfy(monkeypatch, {
        "/prompt": (200, {"prompt_id": "pid-9", "node_errors": {}}),
        "/history/pid-9": (200, {"pid-9": hist(outputs={"736": {"images": [IM]}})}),
        "/view?": (200, b"PNGBYTES"),
    })
    client.post("/api/foxden/generate", json={"prompt": "a fox", "seed": 5})
    for _ in range(2):
        r = client.get("/api/foxden/status/pid-9").json()
        assert r["state"] == "done"
    lines = (env / "data" / "recent.jsonl").read_text().splitlines()
    assert len(lines) == 1
    e = json.loads(lines[0])
    assert e["prompt"] == "a fox" and e["seed"] == 5 and e["outputs"][0]["filename"] == IM["filename"]
    items = client.get("/api/foxden/recent").json()["items"]
    assert len(items) == 1 and items[0]["urls"][0].startswith("/api/foxden/view")


def test_status_unknown_young_is_queued_old_is_error(client, monkeypatch):
    fake_comfy(monkeypatch, {"/history/": (200, {}), "/queue": (200, {"queue_running": [], "queue_pending": []})})
    r = client.get("/api/foxden/status/never-seen").json()
    assert r["state"] == "error"
    foxden._pending_meta["fresh"] = {"submitted": __import__("time").time()}
    assert client.get("/api/foxden/status/fresh").json()["state"] == "queued"


# -------------------------------------------------------------- config

def test_config_scans_loras_and_reports_reachability(client, monkeypatch):
    fake_comfy(monkeypatch, {"/system_stats": (200, {"system": {}})})
    c = client.get("/api/foxden/config").json()
    assert c["loras"] == ["_Flux\\b.safetensors", "a.safetensors"]   # no notes.txt
    assert c["comfy_reachable"] is True
    assert {w["id"]: w["available"] for w in c["workflows"]} == {
        "klein": True, "krea2": False, "zengorestyle": False, "qwen21": False,
        "moss": False, "klein-4b": False,
        "moss-edit": False, "klein-9b-mask": False}  # restyle 2026-10-20, qwen21 2026-10-23, moss 2026-10-26, moss-edit 2026-11-14, klein-4b denoise-gated swap 2026-11-17, klein-9b-mask 2026-11-18 (jsons live in data workflows dir, not the test fixture)
    assert {w["id"]: w["edit"] for w in c["workflows"]} == {
        "klein": True, "krea2": False, "zengorestyle": False, "qwen21": False,
        "moss": False,
        "klein-4b": True, "moss-edit": True, "klein-9b-mask": True}  # klein gen/edit share one denoise-gated id (2026-11-17); 9b-mask is an always-feed edit (2026-11-18)


def test_config_comfy_unreachable_is_graceful(client, monkeypatch):
    fake_comfy(monkeypatch, {"/system_stats": foxden.ComfyDown("refused")})
    r = client.get("/api/foxden/config")
    assert r.status_code == 200 and r.json()["comfy_reachable"] is False


def test_config_missing_lora_dir(client, monkeypatch, env):
    monkeypatch.setenv("ELLIEEDIT_COMFY_LORAS_DIR", str(env / "nope"))
    fake_comfy(monkeypatch, {"/system_stats": (200, {})})
    assert client.get("/api/foxden/config").json()["loras"] == []


# ------------------------------------------------------ upload / view

def test_upload_proxy_roundtrip(client, monkeypatch):
    calls = fake_comfy(monkeypatch, {"/upload/image": (200, {"name": "cat.png", "subfolder": "", "type": "input"})})
    r = client.post("/api/foxden/upload", files={"image": ("cat.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 200 and r.json()["name"] == "cat.png"
    path, data, headers, method = calls[0]
    assert method == "POST" and headers["Content-Type"].startswith("multipart/form-data")
    assert b'name="image"' in data and b"\x89PNG" in data


def test_upload_rejects_non_multipart_and_comfy_failure(client, monkeypatch):
    fake_comfy(monkeypatch, {"/upload/image": (500, {"error": "boom"})})
    assert client.post("/api/foxden/upload", content=b"x").status_code == 400
    r = client.post("/api/foxden/upload", files={"image": ("c.png", b"x", "image/png")})
    assert r.status_code == 400


def test_inputs_listing(client, monkeypatch):
    fake_comfy(monkeypatch, {"/object_info/LoadImage": (200, {"LoadImage": {"input": {"required": {"image": [["a.png", "b.png"], {}]}}}})})
    assert client.get("/api/foxden/inputs").json() == {"items": ["a.png", "b.png"], "recency": {}}


def test_view_proxy_and_jail(client, monkeypatch):
    fake_comfy(monkeypatch, {"/view?": (200, b"PNGDATA")})
    r = client.get("/api/foxden/view", params={"filename": "x.png"})
    assert r.status_code == 200 and r.content == b"PNGDATA"
    for bad in ({"filename": "../x.png"}, {"filename": "x.png", "subfolder": "../.."},
                {"filename": "x.png", "type": "weird"}, {"filename": "a/b.png"}):
        assert client.get("/api/foxden/view", params=bad).status_code == 400


def test_injects_saveimage_for_preview_only_graphs():
    """UI-exported baselines carry PreviewImage (temp outputs) — FoxDen must
    inject a real SaveImage so renders persist as type=output (2026-10-14)."""
    import copy
    g = copy.deepcopy(KLEIN)
    for k in [k for k, v in g.items() if v["class_type"] == "SaveImage"]:
        del g[k]
    g["738"] = {"class_type": "PreviewImage", "inputs": {"images": ["734", 0]}}
    wf = foxden.apply_edits(g, "x", 1)
    saves = [k for k, v in wf.items() if v["class_type"] == "SaveImage"]
    assert len(saves) == 1
    assert wf[saves[0]]["inputs"]["images"] == ["734", 0]
    assert wf[saves[0]]["inputs"]["filename_prefix"] == "ellieedit_tmp/foxden"
    foxden.validate_graph(wf)


def test_injected_saveimage_uses_scratch_prefix_not_output_root():
    """Pin (2026-11-28): the injected SaveImage must never use a bare
    prefix — that writes renders into ComfyUI's own output root, where
    nothing garbage-collects them. Scratch space is ellieedit_tmp/, the
    same temp-managed tree every other builder writes into."""
    import copy
    g = copy.deepcopy(KLEIN)
    for k in [k for k, v in g.items() if v["class_type"] == "SaveImage"]:
        del g[k]
    wf = foxden.apply_edits(g, "x", 1)
    for k, v in wf.items():
        if v["class_type"] == "SaveImage":
            assert v["inputs"]["filename_prefix"].startswith("ellieedit_tmp/"), \
                v["inputs"]["filename_prefix"]


def test_workflow_owned_saveimage_rewritten_to_scratch_prefix():
    """Pin (2026-11-29): a workflow that carries its OWN SaveImage must
    not write to the output root either. The Klein 4B edit graph ships
    SaveImage node 142 with a bare "foxden" prefix (verified from a real
    output's embedded graph) — apply_edits used to leave it alone, so
    every Klein edit dropped a file in the ComfyUI output root (=
    Gallery root). The rewrite keeps the "foxden_" filename stem, so the
    reconcile filter and type=output acceptance are unaffected."""
    g = _klein4b_graph()
    wf = foxden.apply_edits(g, "x", 1, denoise=1.0)
    saves = [v for v in wf.values() if v["class_type"] == "SaveImage"]
    assert len(saves) == 1  # rewritten in place, not duplicated by injection
    assert saves[0]["inputs"]["filename_prefix"] == "ellieedit_tmp/foxden"
    # the rest of the graph is untouched: same nodes, same sampler, same size
    assert wf["142"]["inputs"]["images"] == ["109", 0]
    assert wf["140"]["inputs"]["steps"] == 4
    assert wf["138"]["inputs"]["value"] == 1024
    foxden.validate_graph(wf)


# ------------------------------------------- Task 5: reconcile + delivery

def orphan_entry(pid, fname, prompt="a fox", seed=11, ts_ms=1_760_000_000_000,
                 loras=(), typ="output"):
    """A ComfyUI /history entry as a finished-but-unobserved render leaves it:
    the submitted graph rides along in entry['prompt'][2]."""
    graph = foxden.apply_edits(KLEIN, prompt, seed, 576, 1024, list(loras), 6)
    e = hist(outputs={"736": {"images": [{"filename": fname, "subfolder": "",
                                          "type": typ}]}},
             messages=[["execution_start", {"prompt_id": pid, "timestamp": ts_ms - 5000}],
                       ["execution_success", {"prompt_id": pid, "timestamp": ts_ms}]])
    e["prompt"] = [3, pid, graph, {}, ["736"]]
    return e


def seed_recent(env, *rows):
    d = env / "data"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "recent.jsonl").open("a") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def fake_history(monkeypatch, hist_body, view_bytes=b"PNG", record=None):
    """Mock _comfy for /history + /view, recording (path, timeout)."""
    seen = record if record is not None else []

    def f(path, data=None, headers=None, method=None, timeout=30):
        seen.append((path, timeout))
        if path.startswith("/history"):
            return 200, json.dumps(hist_body).encode(), {}
        if path.startswith("/view?"):
            return 200, view_bytes, {}
        raise AssertionError(f"unmocked {path}")
    monkeypatch.setattr(foxden, "_comfy", f)
    return seen


def test_reconcile_adopts_orphans_and_skips_known(client, env, monkeypatch):
    known = {"prompt_id": "pid-known", "ts": 1_759_000_000, "prompt": "old",
             "outputs": [{"filename": "foxden_00001_.png", "subfolder": "", "type": "output"}]}
    backfilled = {"prompt_id": "manual-backfill", "ts": 1_759_500_000, "prompt": "rescued",
                  "outputs": [{"filename": "foxden_00002_.png", "subfolder": "", "type": "output"}]}
    seed_recent(env, known, backfilled)
    h = {
        "pid-known": orphan_entry("pid-known", "foxden_00001_.png"),
        "pid-rescued": orphan_entry("pid-rescued", "foxden_00002_.png"),  # same file, new pid
        "pid-orphan": orphan_entry("pid-orphan", "foxden_00003_.png",
                                   prompt="a fox in snow", seed=99,
                                   loras=[L("a.safetensors", 0.6)]),
        "pid-gallery": orphan_entry("pid-gallery", "ComfyUI_00007_.png"),   # not ours
        "pid-temp": orphan_entry("pid-temp", "foxden_00004_.png", typ="temp"),
        "pid-junk": {"status": {}, "outputs": {}},
    }
    fake_history(monkeypatch, h)
    r = client.post("/api/foxden/recent/reconcile").json()
    assert r["added"] == 1 and r["scanned"] == len(h)
    rows = [json.loads(x) for x in (env / "data" / "recent.jsonl").read_text().splitlines()]
    assert len(rows) == 3
    new = rows[-1]
    assert new["prompt_id"] == "pid-orphan" and new["reconciled"] is True
    assert new["outputs"] == [{"filename": "foxden_00003_.png", "subfolder": "", "type": "output"}]
    # metadata recovered from the graph ComfyUI kept, so Reuse settings works
    assert new["prompt"] == "a fox in snow" and new["seed"] == 99
    assert (new["width"], new["height"], new["steps"]) == (576, 1024, 6)
    assert new["loras"] == [{"name": "a.safetensors", "strength_model": 0.6}]
    assert new["ts"] == 1_760_000_000          # from execution_success, not "now"
    # running it again adds nothing (known now), and /recent shows it newest-first
    assert client.post("/api/foxden/recent/reconcile?force=true").json()["added"] == 0
    items = client.get("/api/foxden/recent").json()
    assert items["total"] == 3 and items["items"][0]["prompt_id"] == "pid-orphan"


def test_reconcile_metadata_falls_back_when_graph_unrecognizable(client, env, monkeypatch):
    e = orphan_entry("pid-x", "foxden_00009_.png")
    e["prompt"] = [3, "pid-x", {"1": {"class_type": "Mystery", "inputs": {}}}, {}, []]
    e2 = orphan_entry("pid-y", "foxden_00010_.png")
    del e2["prompt"]
    fake_history(monkeypatch, {"pid-x": e, "pid-y": e2})
    assert client.post("/api/foxden/recent/reconcile").json()["added"] == 2
    rows = [json.loads(x) for x in (env / "data" / "recent.jsonl").read_text().splitlines()]
    for r in rows:
        assert r["prompt"] == "(reconciled)" and r["seed"] is None and r["loras"] == []
        assert r["workflow"] is None and r["outputs"]


def test_reconcile_orders_by_completion_time_not_append_order(client, env, monkeypatch):
    seed_recent(env, {"prompt_id": "mid", "ts": 1_760_000_500, "prompt": "mid",
                      "outputs": [{"filename": "foxden_00005_.png", "subfolder": "", "type": "output"}]})
    fake_history(monkeypatch, {
        "late": orphan_entry("late", "foxden_00007_.png", ts_ms=1_760_001_000_000),
        "early": orphan_entry("early", "foxden_00003_.png", ts_ms=1_760_000_000_000)})
    client.post("/api/foxden/recent/reconcile")
    order = [i["prompt_id"] for i in client.get("/api/foxden/recent").json()["items"]]
    assert order == ["late", "mid", "early"]


def test_reconcile_delivers_copies_and_never_overwrites(client, env, monkeypatch):
    dest = env / "share" / "_FoxDen"
    assert not dest.exists()
    seed_recent(env, {"prompt_id": "k", "ts": 5, "prompt": "k",
                      "outputs": [{"filename": "foxden_00001_.png", "subfolder": "", "type": "output"}]})
    dest.mkdir()
    (dest / "foxden_00003_.png").write_bytes(b"ALREADY-THERE")   # collision: leave it
    seen = fake_history(monkeypatch, {
        "pid-3": orphan_entry("pid-3", "foxden_00003_.png"),
        "pid-4": orphan_entry("pid-4", "foxden_00004_.png")}, view_bytes=b"NEWPNG")
    r = client.post("/api/foxden/recent/reconcile").json()
    assert r["added"] == 2
    assert (dest / "foxden_00004_.png").read_bytes() == b"NEWPNG"      # new orphan copied
    assert (dest / "foxden_00001_.png").read_bytes() == b"NEWPNG"      # known render backfilled
    assert (dest / "foxden_00003_.png").read_bytes() == b"ALREADY-THERE"
    assert r["delivered"] == 2
    assert not list(dest.glob("*.part"))                               # atomic writes
    fetched = [p for p, _t in seen if p.startswith("/view?")]
    assert not any("foxden_00003_" in p for p in fetched)              # no needless fetch
    assert all("type=output" in p for p in fetched)                    # copy from output only


def test_normal_done_delivers_once(client, env, monkeypatch):
    seen = []

    def f(path, data=None, headers=None, method=None, timeout=30):
        seen.append(path)
        if path.startswith("/prompt"):
            return 200, json.dumps({"prompt_id": "pid-d", "node_errors": {}}).encode(), {}
        if path.startswith("/history/pid-d"):
            return 200, json.dumps({"pid-d": hist(outputs={"736": {"images": [IM]}})}).encode(), {}
        if path.startswith("/view?"):
            return 200, b"RENDER", {}
        raise AssertionError(path)
    monkeypatch.setattr(foxden, "_comfy", f)
    client.post("/api/foxden/generate", json={"prompt": "a fox"})
    for _ in range(3):
        assert client.get("/api/foxden/status/pid-d").json()["state"] == "done"
    assert (env / "share" / "_FoxDen" / IM["filename"]).read_bytes() == b"RENDER"
    assert sum(p.startswith("/view?") for p in seen) == 1             # once, not per poll


def test_delivery_unavailable_never_breaks_anything(client, env, monkeypatch):
    monkeypatch.setenv("ELLIEEDIT_FOXDEN_DELIVERY_DIR", str(env / "no-such-share" / "_FoxDen"))
    fake_history(monkeypatch, {"p": orphan_entry("p", "foxden_00003_.png")})
    r = client.post("/api/foxden/recent/reconcile")
    assert r.status_code == 200 and r.json()["added"] == 1 and r.json()["delivered"] == 0
    assert not (env / "no-such-share").exists()    # parent share is never conjured up


def test_reconcile_throttled_unless_forced(client, env, monkeypatch):
    seen = fake_history(monkeypatch, {})
    assert "skipped" not in client.post("/api/foxden/recent/reconcile").json()
    again = client.post("/api/foxden/recent/reconcile").json()
    assert again["skipped"] == "recent" and again["added"] == 0
    assert len([p for p, _ in seen if p.startswith("/history")]) == 1
    assert "skipped" not in client.post("/api/foxden/recent/reconcile?force=true").json()
    assert len([p for p, _ in seen if p.startswith("/history")]) == 2


def test_reconcile_busy_is_a_noop(client, monkeypatch):
    fake_history(monkeypatch, {})
    assert foxden._reconcile_lock.acquire(blocking=False)
    try:
        r = client.post("/api/foxden/recent/reconcile?force=true").json()
    finally:
        foxden._reconcile_lock.release()
    assert r["skipped"] == "busy"


def test_reconcile_survives_huge_history(client, env, monkeypatch):
    """Real history is 50MB+: the fetch must be bounded (max_items) with a long
    timeout, and a multi-MB body must still parse and find the orphan."""
    pad = {"1": {"class_type": "Pad", "inputs": {"blob": "x" * 2000}}}
    big = {f"junk-{i}": {"status": {"status_str": "success", "completed": True, "messages": []},
                         "outputs": {"9": {"images": [{"filename": f"ComfyUI_{i:05d}_.png",
                                                       "subfolder": "", "type": "output"}]}},
                         "prompt": [i, f"junk-{i}", pad, {}, []]}
           for i in range(3000)}
    big["pid-needle"] = orphan_entry("pid-needle", "foxden_00042_.png")
    assert len(json.dumps(big)) > 6_000_000
    seen = fake_history(monkeypatch, big)
    r = client.post("/api/foxden/recent/reconcile").json()
    assert r["added"] == 1 and r["scanned"] == 3001
    hist_calls = [(p, t) for p, t in seen if p.startswith("/history")]
    assert len(hist_calls) == 1
    path, timeout = hist_calls[0]
    assert "max_items=500" in path and timeout >= 120


def test_reconcile_failure_modes_are_loud(client, monkeypatch):
    fake_comfy(monkeypatch, {"/history": foxden.ComfyDown("refused")})
    assert client.post("/api/foxden/recent/reconcile?force=true").status_code == 502
    fake_comfy(monkeypatch, {"/history": (500, {"error": "boom"})})
    assert client.post("/api/foxden/recent/reconcile?force=true").status_code == 502
    fake_comfy(monkeypatch, {"/history": (200, [1, 2])})            # wrong shape
    assert client.post("/api/foxden/recent/reconcile?force=true").status_code == 502


def test_suspended_loras_never_reach_graph_but_are_recorded(client, env, monkeypatch):
    """Task 5 add.6: parked pins stay out of the submitted graph yet ride into
    recent.jsonl so Reuse settings can restore the tray."""
    calls = fake_comfy(monkeypatch, {
        "/prompt": (200, {"prompt_id": "pid-s", "node_errors": {}}),
        "/history/pid-s": (200, {"pid-s": hist(outputs={"736": {"images": [IM]}})}),
        "/view?": (200, b"PNGBYTES"),
    })
    r = client.post("/api/foxden/generate", json={
        "prompt": "a fox", "seed": 3,
        "loras": [{"name": "a.safetensors", "strength_model": 0.5}],
        "suspended_loras": [{"name": "_Flux\\b.safetensors", "strength_model": 1.25}]})
    assert r.status_code == 200, r.text
    sent = json.loads(calls[0][1])["prompt"]
    lora_nodes = [n for n in sent.values() if n["class_type"] == "LoraLoaderModelOnly"]
    assert len(lora_nodes) == 1                              # active only
    assert "b.safetensors" not in json.dumps(sent)           # parked one absent
    assert client.get("/api/foxden/status/pid-s").json()["state"] == "done"
    e = json.loads((env / "data" / "recent.jsonl").read_text().splitlines()[0])
    assert e["loras"][0]["strength_model"] == 0.5
    assert e["suspended_loras"] == [{"name": "_Flux\\b.safetensors", "strength_model": 1.25}]
    # old clients (no suspended_loras) still work and record an empty tray
    client.post("/api/foxden/generate", json={"prompt": "x", "seed": 1})


# -------------------------------------------------------------- presets

STATE = {"workflow": "klein", "prompt": "a fox", "aspect": "portrait", "seed": 42,
         "loras": [{"name": "a.safetensors", "strength_model": 0.5}],
         "suspended_loras": [{"name": "b.safetensors", "strength_model": 1.25}],
         "steps": 6, "denoise": 0.6, "input_image": "in.png"}


def test_preset_crud_roundtrip_every_field(client, env):
    assert client.get("/api/foxden/presets").json() == {"presets": [], "last": None}
    r = client.post("/api/foxden/presets", json={"name": "  couch   fox ", "state": STATE})
    assert r.status_code == 200 and r.json() == {"saved": "couch fox", "overwrote": False, "count": 1}
    got = client.get("/api/foxden/presets").json()["presets"]
    assert got[0]["name"] == "couch fox" and got[0]["state"] == STATE   # incl. tray + input image
    # same name overwrites, never duplicates
    s2 = dict(STATE, prompt="a wolf")
    assert client.post("/api/foxden/presets", json={"name": "couch fox", "state": s2}).json()["overwrote"] is True
    got = client.get("/api/foxden/presets").json()["presets"]
    assert len(got) == 1 and got[0]["state"]["prompt"] == "a wolf"
    # lives in the same dir as recent.jsonl
    assert (env / "data" / "presets.json").is_file()
    # delete, then 404
    assert client.delete("/api/foxden/presets/couch fox").json()["count"] == 0
    assert client.delete("/api/foxden/presets/couch fox").status_code == 404


def test_preset_name_and_size_validation(client, env):
    for bad in ("", "   ", "_last", "x" * 61):
        assert client.post("/api/foxden/presets", json={"name": bad, "state": {}}).status_code == 400
    big = {"blob": "x" * (70 * 1024)}
    assert client.post("/api/foxden/presets", json={"name": "big", "state": big}).status_code == 413
    assert client.get("/api/foxden/presets").json()["presets"] == []


def test_auto_remember_survives_a_fresh_client(client, env):
    assert client.put("/api/foxden/last", json={"state": STATE}).json() == {"ok": True}
    fresh = TestClient(app)                                   # "reload / new device"
    assert fresh.get("/api/foxden/presets").json()["last"] == STATE
    # last never shows up in the named list and presets never clobber it
    client.post("/api/foxden/presets", json={"name": "p", "state": {"prompt": "z"}})
    d = client.get("/api/foxden/presets").json()
    assert d["last"] == STATE and [p["name"] for p in d["presets"]] == ["p"]


def test_corrupt_presets_file_is_set_aside_not_fatal(client, env):
    (env / "data").mkdir(exist_ok=True)
    (env / "data" / "presets.json").write_text("{not json")
    assert client.get("/api/foxden/presets").json() == {"presets": [], "last": None}
    assert client.post("/api/foxden/presets", json={"name": "ok", "state": {}}).status_code == 200
    assert (env / "data" / "presets.json.corrupt").is_file()


# ------------------------------------------- denoise + img2img (add.5, rev 10-16)

def _by_class(g, cls):
    return {k: n for k, n in g.items() if n["class_type"] == cls}


def split_sigmas(sigmas, denoise):
    """Replica of ComfyUI's SplitSigmasDenoise (for the parity maths test)."""
    total = round(max(len(sigmas) - 1, 0) * denoise)
    return sigmas[:-total] if total else sigmas[:0], sigmas[-(total + 1):]


def test_denoise_one_is_the_full_schedule_and_trim_math():
    sig = [1.0, 0.8, 0.6, 0.4, 0.2, 0.0]                   # 5 steps -> 6 sigmas
    assert split_sigmas(sig, 1.0)[1] == sig                  # identity: txt2img parity
    assert split_sigmas(sig, 0.6)[1] == sig[-4:]             # 3 of 5 steps sampled
    assert len(split_sigmas(sig, 0.2)[1]) == 2               # 1 step


@pytest.mark.parametrize("g", graphs())
def test_klein_always_injects_split_sigmas_with_sent_value(g):
    for d in (1.0, 0.55, 0.1):
        wf = foxden.apply_edits(g, "p", 1, denoise=d)
        splits = _by_class(wf, "SplitSigmasDenoise")
        assert len(splits) == 1, "unconditional: exactly one, txt2img too"
        (sid, sn), = splits.items()
        samp = _only_node(wf, "SamplerCustomAdvanced")
        sched = _only_node(wf, "Flux2Scheduler")
        assert sn["inputs"] == {"sigmas": [sched, 0], "denoise": d}
        assert wf[samp]["inputs"]["sigmas"] == [sid, 1]      # tail schedule is sampled
        foxden.validate_graph(wf)
    assert not _by_class(wf, "LoadImage")                    # txt2img: no image chain


def _only_node(g, cls):
    hits = _by_class(g, cls)
    assert len(hits) == 1
    return next(iter(hits))


@pytest.mark.parametrize("g", graphs())
def test_denoise_one_parity_everything_else_identical(g, monkeypatch):
    """Strip the splice -> exactly the pre-denoise graph (one parity test)."""
    new = foxden.apply_edits(g, "a fox", 7, 1024, 576, [L("x.safetensors", .5)], 6, denoise=1.0)
    monkeypatch.setattr(foxden, "wire_denoise", lambda wf, d: None)
    old = foxden.apply_edits(g, "a fox", 7, 1024, 576, [L("x.safetensors", .5)], 6, denoise=1.0)
    sid = _only_node(new, "SplitSigmasDenoise")
    samp = _only_node(new, "SamplerCustomAdvanced")
    new[samp]["inputs"]["sigmas"] = new[sid]["inputs"]["sigmas"]
    del new[sid]
    # Node IDs shift when the splice joins the graph (SaveImage lands one
    # higher). Parity is wiring, not ID values — re-key to compare.
    def _saveimg_key(graph):
        return next(k for k, v in graph.items() if v.get("class_type") == "SaveImage")
    new[_saveimg_key(old)] = new.pop(_saveimg_key(new))
    assert new == old


def test_graph_without_denoise_support_renders_unchanged(monkeypatch):
    g = copy.deepcopy(KLEIN)
    g["733"]["class_type"] = "SomeOtherSampler"               # can't consume denoise
    a = foxden.apply_edits(g, "p", 3, denoise=1.0)
    b = foxden.apply_edits(g, "p", 3, denoise=0.3)
    assert a == b and not _by_class(b, "SplitSigmasDenoise")
    assert foxden.wire_denoise(copy.deepcopy(g), 0.3) is None


def test_native_denoise_input_is_wired_not_duplicated():
    g = copy.deepcopy(KLEIN)
    g["733"]["class_type"] = "KSampler"
    g["733"]["inputs"]["denoise"] = 1.0                      # graph carries its own
    wf = foxden.apply_edits(g, "p", 3, denoise=0.4)
    assert wf["733"]["inputs"]["denoise"] == 0.4
    assert not _by_class(wf, "SplitSigmasDenoise")
    g2 = copy.deepcopy(KLEIN)                                # workflow shipping a split
    g2["740"] = {"class_type": "SplitSigmasDenoise", "inputs": {"sigmas": ["731", 0], "denoise": 1.0}}
    g2["733"]["inputs"]["sigmas"] = ["740", 1]
    wf2 = foxden.apply_edits(g2, "p", 3, denoise=0.25)
    assert len(_by_class(wf2, "SplitSigmasDenoise")) == 1
    assert wf2["740"]["inputs"]["denoise"] == 0.25


@pytest.mark.parametrize("g", graphs())
def test_img2img_graph_edits_compose_with_loras_and_denoise(g):
    wf = foxden.apply_edits(g, "p", 5, 1024, 576,
                            [L("a.safetensors", .7), L("b.safetensors", 1.2)],
                            denoise=0.6, input_image="fox in.png")
    li = _only_node(wf, "LoadImage"); enc = _only_node(wf, "VAEEncode")
    samp = _only_node(wf, "SamplerCustomAdvanced")
    assert wf[li]["inputs"] == {"image": "fox in.png"}
    vae_link = wf[_only_node(wf, "VAEDecode")]["inputs"]["vae"]
    assert wf[enc]["inputs"] == {"pixels": [li, 0], "vae": vae_link}
    assert wf[samp]["inputs"]["latent_image"] == [enc, 0]    # rewired off the empty latent
    assert not _by_class(wf, "EmptyFlux2LatentImage")        # orphan dropped
    sched = wf[_only_node(wf, "Flux2Scheduler")]["inputs"]
    assert (sched["width"], sched["height"]) == (1024, 576)  # scheduler keeps the size
    assert len(_by_class(wf, "LoraLoaderModelOnly")) == 2    # loras still chained
    guider = wf[_only_node(wf, "CFGGuider")]["inputs"]["model"]
    assert wf[guider[0]]["class_type"] == "LoraLoaderModelOnly"
    assert wf[_only_node(wf, "SplitSigmasDenoise")]["inputs"]["denoise"] == 0.6
    foxden.validate_graph(wf)
    ids = list(wf); assert len(ids) == len(set(ids))


def test_txt2img_unchanged_without_input_image():
    wf = foxden.apply_edits(KLEIN, "p", 1, 1024, 576)
    assert not _by_class(wf, "LoadImage") and not _by_class(wf, "VAEEncode")
    assert wf[_only_node(wf, "SamplerCustomAdvanced")]["inputs"]["latent_image"] == ["729", 0]
    assert wf["729"]["inputs"]["width"] == 1024


def test_generate_denoise_always_accepted_and_recorded(client, env, monkeypatch):
    calls = fake_comfy(monkeypatch, {
        "/prompt": (200, {"prompt_id": "pid-d", "node_errors": {}}),
        "/history/pid-d": (200, {"pid-d": hist(outputs={"736": {"images": [IM]}})}),
        "/view?": (200, b"PNGBYTES"),
    })
    # omitted -> default 1.0 still spliced; explicit values accepted incl. extremes
    assert client.post("/api/foxden/generate", json={"prompt": "a", "seed": 1}).status_code == 200
    for d in (0.0, 0.35, 1.0):
        assert client.post("/api/foxden/generate", json={"prompt": "a", "seed": 1, "denoise": d}).status_code == 200
    sent = [json.loads(c[1])["prompt"] for c in calls if c[0].endswith("/prompt")]
    assert [wf[_only_node(wf, "SplitSigmasDenoise")]["inputs"]["denoise"] for wf in sent] == [1.0, 0.0, 0.35, 1.0]
    for bad in (-0.1, 1.01):
        assert client.post("/api/foxden/generate", json={"prompt": "a", "denoise": bad}).status_code == 400


def test_generate_img2img_roundtrip_recorded_for_reuse(client, env, monkeypatch):
    calls = fake_comfy(monkeypatch, {
        "/prompt": (200, {"prompt_id": "pid-i", "node_errors": {}}),
        "/history/pid-i": (200, {"pid-i": hist(outputs={"736": {"images": [IM]}})}),
        "/view?": (200, b"PNGBYTES"),
    })
    r = client.post("/api/foxden/generate", json={
        "prompt": "a", "seed": 9, "denoise": 0.45, "input_image": "fox.png",
        "width": 1000, "height": 600})
    assert r.status_code == 200, r.text
    wf = json.loads(calls[0][1])["prompt"]
    assert wf[_only_node(wf, "LoadImage")]["inputs"]["image"] == "fox.png"
    assert wf[_only_node(wf, "Flux2Scheduler")]["inputs"]["width"] == 1008    # snap16
    assert client.get("/api/foxden/status/pid-i").json()["state"] == "done"
    e = json.loads((env / "data" / "recent.jsonl").read_text().splitlines()[0])
    assert e["denoise"] == 0.45 and e["input_image"] == "fox.png"
    for bad in ("../x.png", "/etc/passwd", "C:\\x.png", "  "):
        assert client.post("/api/foxden/generate",
                           json={"prompt": "a", "input_image": bad}).status_code == 400


def test_reconcile_recovers_denoise_and_input_image_from_graph():
    wf = foxden.apply_edits(KLEIN, "p", 2, 1024, 576, denoise=0.7, input_image="fox.png")
    m = foxden._meta_from_graph(wf)
    assert m["denoise"] == 0.7 and m["input_image"] == "fox.png"


# ---------------------------------------------------- Chunk A (2026-11-11)

def test_inputs_returns_recency_from_provenance(client, env, monkeypatch):
    """Chunk A UX: /inputs pairs the ComfyUI LoadImage names with a
    recency map harvested from the shared provenance log (input_image
    fields, newest ts wins) so the browser can default to recency order."""
    fake_comfy(monkeypatch, {
        "/object_info/LoadImage": (200, {"LoadImage": {"input": {"required": {
            "image": [["alpha.png", "beta.png", "gamma.png"]]}}}}),
    })
    prov = env / "prov.jsonl"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(prov))
    prov.write_text("\n".join([
        json.dumps({"path": "r1.png", "input_image": "alpha.png", "ts": "2026-11-10T10:00:00-08:00"}),
        json.dumps({"path": "r2.png", "input_image": "beta.png", "ts": "2026-11-11T09:00:00-08:00"}),
        json.dumps({"path": "r3.png", "input_image": "alpha.png", "ts": "2026-11-11T08:00:00-08:00"}),
        json.dumps({"path": "r4.png"}),
        "{corrupt",
    ]) + "\n")
    d = client.get("/api/foxden/inputs").json()
    assert d["items"] == ["alpha.png", "beta.png", "gamma.png"]
    # newest record per input wins (r3 is newer than r1 for alpha.png)
    assert d["recency"]["alpha.png"] == "2026-11-11T08:00:00-08:00"
    assert d["recency"]["beta.png"] == "2026-11-11T09:00:00-08:00"
    assert "gamma.png" not in d["recency"]
    # no log at all: empty recency, never fatal
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(env / "missing.jsonl"))
    assert client.get("/api/foxden/inputs").json()["recency"] == {}


def test_provenance_endpoint_returns_latest_recipe(client, env, monkeypatch):
    """Chunk A UX: GET /api/foxden/provenance?path= is the zoom viewer's
    settings-column data source (PR #18 latest_for_path); missing record
    is a 404 so the viewer falls back to the recent entry."""
    prov = env / "prov.jsonl"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(prov))
    rec = _prov.build_record("sub/out.png", "foxden", prompt="a fox",
                             workflow="klein-q8", seed=7, steps=4,
                             width=1024, height=576, denoise=0.6,
                             loras=[{"name": "detail", "strength_model": 0.8}])
    _prov.append_record(rec)
    r = client.get("/api/foxden/provenance", params={"path": "sub/out.png"})
    assert r.status_code == 200
    body = r.json()
    assert body["prompt"] == "a fox" and body["workflow"] == "klein-q8"
    assert body["seed"] == 7 and body["steps"] == 4 and body["denoise"] == 0.6
    assert body["loras"] == [{"name": "detail", "strength_model": 0.8}]
    # latest record wins
    _prov.append_record(_prov.build_record("sub/out.png", "foxden", prompt="newer"))
    assert client.get("/api/foxden/provenance",
                      params={"path": "sub/out.png"}).json()["prompt"] == "newer"
    # no record -> 404, not an error page
    assert client.get("/api/foxden/provenance",
                      params={"path": "nope.png"}).status_code == 404
    assert client.get("/api/foxden/provenance", params={"path": ""}).status_code in (404, 422)


# --------------------------------------------------- Stage 2: save-outputs

def test_save_outputs_prefers_delivery_and_carries_provenance(client, env, monkeypatch):
    """Stage 2 (decision #2): explicit save-all copies generation outputs into
    the gallery bank, never overwrites, and records provenance carry with
    source_module "studio". Since 2026-11-28 a fresh generation (no
    resolvable source parent) lands in the common `studio/` subfolder."""
    from backend.routers import gallery as gallery_router
    gal = env / "gallerybank"
    gal.mkdir()
    monkeypatch.setattr(gallery_router, "GALLERY_ROOT", gal)
    (env / "share" / "_FoxDen").mkdir(parents=True, exist_ok=True)
    (env / "share" / "_FoxDen" / "foxden_00001_.png").write_bytes(b"PNG1")
    calls = fake_comfy(monkeypatch, {"/view?": (200, b"PNG2")})
    r = client.post("/api/foxden/save-outputs", json={
        "paths": ["foxden_00001_.png", "run_02/foxden_00002_.png"]})
    assert r.status_code == 200
    saved = r.json()["saved"]
    assert saved == ["studio/foxden_00001_.png", "studio/foxden_00002_.png"]
    assert (gal / "studio" / "foxden_00001_.png").read_bytes() == b"PNG1"   # delivery copy preferred
    assert (gal / "studio" / "foxden_00002_.png").read_bytes() == b"PNG2"   # /view fallback
    assert sum(p.startswith("/view?") for p, *_ in calls) == 1
    # provenance: new records for both, carry parentage on the subfolder one
    recs = {r_["path"]: r_ for r_ in _prov.read_records()}
    assert recs["studio/foxden_00001_.png"]["source_module"] == "studio"
    assert recs["studio/foxden_00002_.png"]["parent_image"] == "run_02/foxden_00002_.png"


def test_save_outputs_edit_lands_next_to_source(client, env, monkeypatch):
    """Same-directory rule (2026-11-28): an edit whose provenance parent
    resolves to an existing gallery file saves INTO that file's directory,
    filename-adjacent (`src_edit.png`, `_edit2` on collision) — sorted by
    filename, the update sits right beside its source."""
    from backend.routers import gallery as gallery_router
    gal = env / "gallerybank"
    gal.mkdir()
    monkeypatch.setattr(gallery_router, "GALLERY_ROOT", gal)
    src = gal / "sub"
    src.mkdir(parents=True)
    (src / "foxden_01418.png").write_bytes(b"SOURCE")
    _prov.record_for_image("run_05/foxden_00009_.png", "foxden",
                           parent_image="sub/foxden_01418.png")
    (env / "share" / "_FoxDen").mkdir(parents=True, exist_ok=True)
    (env / "share" / "_FoxDen" / "foxden_00009_.png").write_bytes(b"EDIT")
    fake_comfy(monkeypatch, {})
    r = client.post("/api/foxden/save-outputs", json={
        "paths": ["run_05/foxden_00009_.png"]})
    assert r.status_code == 200
    assert r.json()["saved"] == ["sub/foxden_01418_edit.png"]
    assert (src / "foxden_01418_edit.png").read_bytes() == b"EDIT"
    assert not (gal / "studio").exists()          # no studio/ fallback created
    # second edit of the same source: adjacent and non-colliding
    r = client.post("/api/foxden/save-outputs", json={
        "paths": ["run_05/foxden_00009_.png"]})
    assert r.json()["saved"] == ["sub/foxden_01418_edit2.png"]


def test_delivery_defaults_to_ellieedit_temp_and_gcs(client, env, monkeypatch):
    """2026-11-28: the share copy is dead. With no env override, delivery
    lands in the EllieEdit temp dir (data/foxden/temp) and staged files
    older than 7 days are garbage-collected on the next delivery."""
    import os, time
    monkeypatch.delenv("ELLIEEDIT_FOXDEN_DELIVERY_DIR", raising=False)
    from backend.routers import foxden as fx
    d = fx.delivery_dir()
    assert d == fx.data_dir() / "temp"
    assert "_FoxDen" not in str(d)
    d.mkdir(parents=True, exist_ok=True)
    old = d / "old_render.png"
    old.write_bytes(b"OLD")
    os.utime(old, (time.time() - 8 * 86400,) * 2)
    calls = fake_comfy(monkeypatch, {"/view?": (200, b"RENDER")})
    n = fx.deliver_images([{"filename": "fresh.png", "type": "output"}])
    assert n == 1
    assert (d / "fresh.png").read_bytes() == b"RENDER"
    assert not old.exists()                       # GC took the 8-day-old file


def test_save_outputs_never_overwrites_gallery_image(client, env, monkeypatch):
    from backend.routers import gallery as gallery_router
    gal = env / "gallerybank"
    gal.mkdir()
    monkeypatch.setattr(gallery_router, "GALLERY_ROOT", gal)
    (env / "share" / "_FoxDen").mkdir(parents=True, exist_ok=True)
    (env / "share" / "_FoxDen" / "foxden_00001_.png").write_bytes(b"NEW")
    (gal / "foxden_00001_.png").write_bytes(b"ORIGINAL")
    (gal / "studio").mkdir()                          # fallback dir pre-seeded
    (gal / "studio" / "foxden_00001_.png").write_bytes(b"OLDSTUDIO")
    fake_comfy(monkeypatch, {})
    r = client.post("/api/foxden/save-outputs", json={"paths": ["foxden_00001_.png"]})
    assert r.status_code == 200
    assert (gal / "foxden_00001_.png").read_bytes() == b"ORIGINAL"  # untouched
    assert (gal / "studio" / "foxden_00001_.png").read_bytes() == b"OLDSTUDIO"  # untouched
    assert (gal / "studio" / "foxden_00001_-1.png").read_bytes() == b"NEW"


def test_save_outputs_nothing_findable_is_404(client, env, monkeypatch):
    fake_comfy(monkeypatch, {"/view?": (404, b"nope")})
    r = client.post("/api/foxden/save-outputs", json={"paths": ["ghost.png"]})
    assert r.status_code == 404


# ------------------------------------------------- klein-4b denoise-gated swap

def _klein4b_graph():
    """Skeleton of the 2026-11-17 klein-4b swap: KSampler family, empty-text
    prompt slot, Crystools I2I switch, INTConstant square size."""
    return {
        "34": {"class_type": "LoadImage", "inputs": {"image": "in.png"}},
        "109": {"class_type": "VAEDecode", "inputs": {"samples": ["140", 0], "vae": ["116", 0]}},
        "111": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["113", 0]}},
        "112": {"class_type": "EmptyFlux2LatentImage",
                "inputs": {"width": ["122", 1], "height": ["122", 2], "batch_size": 1}},
        "113": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["117", 0]}},
        "116": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
        "117": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "flux2"}},
        "118": {"class_type": "UNETLoader", "inputs": {"unet_name": "_Flux2Klein\\flux-2-klein-4b.safetensors"}},
        "122": {"class_type": "ImageResizeKJv2",
                "inputs": {"width": ["138", 0], "height": ["138", 0], "image": ["34", 0],
                           "divisible_by": 2, "device": "cpu"}},
        "130": {"class_type": "VAEEncode", "inputs": {"pixels": ["122", 0], "vae": ["116", 0]}},
        "131": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["113", 0], "latent": ["130", 0]}},
        "138": {"class_type": "INTConstant", "inputs": {"value": 1024}},
        "139": {"class_type": "Switch latent [Crystools]",
                "inputs": {"boolean": True, "on_true": ["130", 0], "on_false": ["112", 0]}},
        "140": {"class_type": "KSampler",
                "inputs": {"seed": 42, "steps": 4, "cfg": 1, "denoise": 1,
                           "model": ["118", 0], "positive": ["131", 0],
                           "negative": ["111", 0], "latent_image": ["139", 0]}},
        "142": {"class_type": "SaveImage", "inputs": {"images": ["109", 0], "filename_prefix": "foxden"}},
    }


@pytest.mark.parametrize("g", klein_swap_graphs())
def test_klein4b_denoise_1_runs_t2i_switch_false(env, g):
    out = foxden.apply_edits(g, "a fox", 7,
                             width=512, height=512, denoise=1.0)
    assert out[foxden._only(out, "Switch latent [Crystools]")]["inputs"]["boolean"] is False          # empty latent
    assert out[foxden._only(out, "KSampler")]["inputs"]["denoise"] == 1.0            # native path
    assert out[foxden._only(out, "CLIPTextEncode")]["inputs"]["text"] == "a fox"           # empty-text slot found
    assert out[foxden._only(out, "INTConstant")]["inputs"]["value"] == 512              # square size write
    li = foxden._only(out, "LoadImage")
    assert out[li]["inputs"]["image"] == g[foxden._only(g, "LoadImage")]["inputs"]["image"]  # untouched


@pytest.mark.parametrize("g", klein_swap_graphs())
def test_klein4b_denoise_below_1_requires_input_image(env, g):
    with pytest.raises(Exception) as e:
        foxden.apply_edits(g, "a fox", 7, denoise=0.6)
    assert "input image" in str(e.value)


@pytest.mark.parametrize("g", klein_swap_graphs())
def test_klein4b_denoise_below_1_switches_to_i2i(env, g):
    out = foxden.apply_edits(g, "a fox", 7, denoise=0.6,
                             input_image="in.png")
    assert out[foxden._only(out, "Switch latent [Crystools]")]["inputs"]["boolean"] is True           # I2I path
    assert out[foxden._only(out, "LoadImage")]["inputs"]["image"] == "in.png"          # adopt repoints
    assert out[foxden._only(out, "KSampler")]["inputs"]["denoise"] == 0.6


@pytest.mark.parametrize("g", klein_swap_graphs())
def test_klein4b_nonsquare_size_writes_long_side(env, g):
    # resize keeps the input's aspect ratio; the constant is the long-side bound
    out = foxden.apply_edits(_klein4b_graph(), "a fox", 7,
                             width=512, height=768, denoise=1.0)
    assert out[foxden._only(out, "INTConstant")]["inputs"]["value"] == 768


def test_klein4b_registry_swap(env):
    assert "klein-4b-edit" not in foxden.WORKFLOW_FILES
    assert "klein-edit" not in foxden.WORKFLOW_FILES
    assert foxden.WORKFLOW_FAMILY_ALIASES["klein-edit"] == "klein-4b"
    assert foxden.WORKFLOW_FAMILY_ALIASES["klein-4b-edit"] == "klein-4b"
    assert "klein-4b" not in foxden.EDIT_WORKFLOWS
