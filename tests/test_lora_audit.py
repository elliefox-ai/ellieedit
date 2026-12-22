"""LoRA architecture audit + Klein segregation (2026-12-22).

Synthetic safetensors headers only — minimal valid header (8-byte LE
length + JSON) with no tensor data, which is all the classifier may
read. Covers every class, ambiguous/unknown/unknown-format, partial
LoRAs, cache incrementality, report/plan, move execution with
collisions + jail + reference rewrite, and the HTTP surface.
"""

import io
import json
import os
import struct
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import lora_audit
from backend.main import app
from backend.routers import foxden


def write_safetensors(path: Path, tensors: dict, metadata=None):
    header = {name: {"dtype": "F16", "shape": shape,
                     "data_offsets": [0, 0]}
              for name, shape in tensors.items()}
    if metadata is not None:
        header["__metadata__"] = metadata
    blob = json.dumps(header).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<Q", len(blob)) + blob)
    return path


def flux_tensors(hidden, double, single, style="kohya", rank=16,
                 double_from=0, single_from=0):
    """LoRA tensors for `double` double-blocks and `single`
    single-blocks starting at the given indices."""
    t = {}
    for i in range(double_from, double_from + double):
        if style == "kohya":
            base = f"lora_unet_double_blocks_{i}_img_attn_qkv"
            t[f"{base}.lora_down.weight"] = [rank, hidden]
            t[f"{base}.lora_up.weight"] = [3 * hidden, rank]
            t[f"{base}.alpha"] = []
        elif style == "diffusers":
            base = f"transformer_blocks.{i}.attn.to_q"
            t[f"{base}.lora_A.default.weight"] = [rank, hidden]
            t[f"{base}.lora_B.default.weight"] = [hidden, rank]
        else:  # lycoris-ish dotted double/single
            base = f"diffusion_model.double_blocks.{i}.img_attn.proj"
            t[f"{base}.lora_down.weight"] = [rank, hidden]
            t[f"{base}.lora_up.weight"] = [hidden, rank]
    for i in range(single_from, single_from + single):
        if style == "kohya":
            base = f"lora_unet_single_blocks_{i}_linear1"
            t[f"{base}.lora_down.weight"] = [rank, hidden]
            t[f"{base}.lora_up.weight"] = [7 * hidden, rank]
        elif style == "diffusers":
            base = f"single_transformer_blocks.{i}.attn.to_q"
            t[f"{base}.lora_A.default.weight"] = [rank, hidden]
            t[f"{base}.lora_B.default.weight"] = [hidden, rank]
        else:
            base = f"diffusion_model.single_blocks.{i}.linear2"
            t[f"{base}.lora_down.weight"] = [rank, hidden]
            t[f"{base}.lora_up.weight"] = [hidden, rank]
    return t


def sd_tensors(context, input_blocks=9):
    t = {}
    for i in range(input_blocks):
        base = (f"lora_unet_input_blocks_{i}_1_transformer_blocks_0"
                f"_attn2_to_k")
        t[f"{base}.lora_down.weight"] = [8, context]
        t[f"{base}.lora_up.weight"] = [640, 8]
    return t


# ------------------------------------------------------------ classifier

@pytest.mark.parametrize("hidden,double,single,cls", [
    (3072, 5, 20, "klein-4b"),
    (4096, 8, 24, "klein-9b"),
    (3072, 19, 38, "flux1"),
    (6144, 8, 48, "flux2-dev"),
])
@pytest.mark.parametrize("style", ["kohya", "diffusers", "lycoris"])
def test_flux_family_full_coverage(hidden, double, single, cls, style):
    v = lora_audit.classify_tensors(flux_tensors(hidden, double, single,
                                                 style))
    assert v["class"] == cls, v
    assert v["confidence"] == "high"


def test_sdxl_and_sd15_by_context_dim():
    assert lora_audit.classify_tensors(sd_tensors(2048))["class"] == "sdxl"
    assert lora_audit.classify_tensors(
        sd_tensors(768, input_blocks=12))["class"] == "sd15"


def test_sd_without_context_ambiguous_or_sd15_by_depth():
    t = {k: v for k, v in sd_tensors(2048).items()
         if "to_k" not in k}
    t["lora_unet_input_blocks_3_0_op.lora_down.weight"] = [8, 320]
    v = lora_audit.classify_tensors(t)
    assert v["class"] == "ambiguous"
    assert v["candidates"] == ["sd15", "sdxl"]
    t["lora_unet_input_blocks_11_0_op.lora_down.weight"] = [8, 320]
    assert lora_audit.classify_tensors(t)["class"] == "sd15"


def test_partial_unique_width_classifies():
    # Only 2 double + 3 single blocks, but 4096 fits Klein 9B alone.
    v = lora_audit.classify_tensors(flux_tensors(4096, 2, 3))
    assert v["class"] == "klein-9b"
    assert v["confidence"] == "medium"
    # 6144 partial likewise.
    assert lora_audit.classify_tensors(
        flux_tensors(6144, 1, 1))["class"] == "flux2-dev"


def test_partial_shared_width_is_ambiguous():
    # 3072 with shallow depth: Klein 4B or a partial Flux.1 — the
    # classifier must not guess.
    v = lora_audit.classify_tensors(flux_tensors(3072, 2, 3))
    assert v["class"] == "ambiguous"
    assert v["candidates"] == ["flux1", "klein-4b"]
    # Exact Klein double depth but partial single: still ambiguous.
    v = lora_audit.classify_tensors(flux_tensors(3072, 5, 10))
    assert v["class"] == "ambiguous"


def test_partial_exceeding_smaller_family_classifies():
    # 10 double blocks at 3072 cannot be Klein 4B (5 total).
    v = lora_audit.classify_tensors(flux_tensors(3072, 10, 20))
    assert v["class"] == "flux1"
    # Offset partial: blocks 12..18 + singles 30..37.
    v = lora_audit.classify_tensors(flux_tensors(
        3072, 7, 8, double_from=12, single_from=30))
    assert v["class"] == "flux1"


def test_depth_beyond_every_family_is_unknown():
    v = lora_audit.classify_tensors(flux_tensors(3072, 25, 40))
    assert v["class"] == "unknown"
    # 60 transformer blocks (Qwen-image-shaped): no repo-known
    # signature, so unknown rather than a guessed family.
    t = {}
    for i in range(60):
        t[f"transformer_blocks.{i}.attn.to_q.lora_A.weight"] = [16, 3072]
        t[f"transformer_blocks.{i}.attn.to_q.lora_B.weight"] = [3072, 16]
    assert lora_audit.classify_tensors(t)["class"] == "unknown"


def test_text_encoder_width_never_masquerades():
    # Flux.1 LoRA with T5 text-encoder parts at width 4096 must not
    # flip to Klein 9B; txt_in context width likewise.
    t = flux_tensors(3072, 19, 38)
    for i in range(24):
        t[f"lora_te2_text_model_encoder_block_{i}_layer_0_SelfAttention_q"
          f".lora_down.weight"] = [16, 4096]
        t[f"lora_te2_text_model_encoder_block_{i}_layer_0_SelfAttention_q"
          f".lora_up.weight"] = [4096, 16]
    t["diffusion_model.txt_in.lora_down.weight"] = [16, 4096]
    assert lora_audit.classify_tensors(t)["class"] == "flux1"


def test_metadata_is_advisory_only():
    # Metadata claims Klein 9B; tensors say Flux.1. Tensors win.
    v = lora_audit.classify_tensors(
        flux_tensors(3072, 19, 38),
        metadata={"ss_base_model_version": "flux2_klein_9b"})
    assert v["class"] == "flux1"
    assert v["evidence"]["metadata_hint"] == "klein"
    # Metadata alone classifies nothing.
    v = lora_audit.classify_tensors(
        {"some.weight": [10, 10]},
        metadata={"ss_base_model_version": "flux2_klein_9b"})
    assert v["class"] == "unknown"


def test_unknown_architecture():
    v = lora_audit.classify_tensors(
        {"blocks.0.attn.qkv.lora_down.weight": [16, 1536],
         "blocks.0.attn.qkv.lora_up.weight": [4608, 16]})
    assert v["class"] == "unknown"


def test_unknown_format_files(tmp_path):
    bad = tmp_path / "bad.safetensors"
    bad.write_bytes(b"not a safetensors file at all")
    assert lora_audit.classify_file(bad)["class"] == "unknown-format"
    trunc = tmp_path / "trunc.safetensors"
    trunc.write_bytes(struct.pack("<Q", 9999) + b"{}")
    assert lora_audit.classify_file(trunc)["class"] == "unknown-format"
    junk = tmp_path / "junk.pt"
    junk.write_bytes(b"\x00\x01\x02" * 100)
    assert lora_audit.classify_file(junk)["class"] == "unknown-format"


def test_torch_zip_keys_depth_only(tmp_path):
    # data.pkl strings carry block indices but no shapes: depth
    # 5+20 fits several families without width -> ambiguous.
    names = []
    for i in range(5):
        names.append(f"lora_unet_double_blocks_{i}_img_attn_qkv"
                     f".lora_down.weight")
    for i in range(20):
        names.append(f"lora_unet_single_blocks_{i}_linear1"
                     f".lora_down.weight")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("archive/data.pkl",
                    b"\x80\x04" + b"\x00".join(
                        n.encode() for n in names))
        zf.writestr("archive/data/0", b"\x00" * 64)
    p = tmp_path / "legacy.pt"
    p.write_bytes(buf.getvalue())
    v = lora_audit.classify_file(p)
    assert v["class"] == "ambiguous"
    assert "klein-4b" in v["candidates"]


def test_header_only_read(tmp_path):
    # A valid header with NO tensor data behind it classifies fine:
    # proof the classifier never touches tensor bytes.
    p = write_safetensors(tmp_path / "k9.safetensors",
                          flux_tensors(4096, 8, 24))
    assert lora_audit.classify_file(p)["class"] == "klein-9b"


# ------------------------------------------------------- audit + cache

@pytest.fixture
def tree(tmp_path):
    lo = tmp_path / "loras"
    write_safetensors(lo / "_Flux2Klein" / "style9.safetensors",
                      flux_tensors(4096, 8, 24))          # unsegregated
    write_safetensors(lo / "_Flux2Klein" / "4B" / "ok4.safetensors",
                      flux_tensors(3072, 5, 20))          # correct
    write_safetensors(lo / "_Flux2Klein" / "4B" / "wrong9.safetensors",
                      flux_tensors(4096, 8, 24))          # wrong sub
    write_safetensors(lo / "_Krea2" / "klein-in-krea.safetensors",
                      flux_tensors(3072, 5, 20))          # mismatch
    write_safetensors(lo / "_Krea2" / "mystery.safetensors",
                      {"blocks.0.w": [10, 10]})           # unknown
    write_safetensors(lo / "loose-flux.safetensors",
                      flux_tensors(3072, 19, 38))         # flux1 root
    write_safetensors(lo / "_SDXL" / "keep.safetensors",
                      sd_tensors(2048))                   # sdxl home
    write_safetensors(lo / "_Flux2Klein" / "Style" / "deep9.safetensors",
                      flux_tensors(4096, 8, 24))          # nested
    return lo


def test_audit_report_and_plan(tree, tmp_path):
    cache = tmp_path / "data" / "cache.json"
    report = lora_audit.run_audit(tree, cache)
    assert report["total"] == 8
    assert report["scanned"] == 8 and report["reused"] == 0
    assert report["by_class"]["klein-9b"] == 3
    assert report["by_class"]["klein-4b"] == 2
    assert report["by_folder"]["_Krea2"] == {"klein-4b": 1, "unknown": 1}
    mismatch_paths = {m["path"] for m in report["mismatches"]}
    assert mismatch_paths == {"_Krea2/klein-in-krea.safetensors",
                              "loose-flux.safetensors"}
    unseg = {m["path"] for m in report["unsegregated"]}
    assert unseg == {"_Flux2Klein/style9.safetensors",
                     "_Flux2Klein/4B/wrong9.safetensors",
                     "_Flux2Klein/Style/deep9.safetensors"}
    assert [u["path"] for u in report["unknowns"]] == [
        "_Krea2/mystery.safetensors"]
    plan = {m["from"]: m for m in report["plan"]}
    # Already-correct and at-home files are not proposed.
    assert "_Flux2Klein/4B/ok4.safetensors" not in plan
    assert "_SDXL/keep.safetensors" not in plan
    assert "_Krea2/mystery.safetensors" not in plan
    assert plan["_Flux2Klein/style9.safetensors"]["to"] == \
        "_Flux2Klein/9B/style9.safetensors"
    # Wrong 4B segment stripped, size corrected.
    assert plan["_Flux2Klein/4B/wrong9.safetensors"]["to"] == \
        "_Flux2Klein/9B/wrong9.safetensors"
    # Deeper subpath preserved under the size folder.
    assert plan["_Flux2Klein/Style/deep9.safetensors"]["to"] == \
        "_Flux2Klein/9B/Style/deep9.safetensors"
    # Known model root stripped for cross-model move.
    assert plan["_Krea2/klein-in-krea.safetensors"]["to"] == \
        "_Flux2Klein/4B/klein-in-krea.safetensors"
    # Flux.1 has no existing root folder: reported, no move.
    assert plan["loose-flux.safetensors"]["status"] == \
        "no-destination-root"
    assert all(m["status"] == "ready" for k, m in plan.items()
               if k != "loose-flux.safetensors")
    # Audit moved nothing.
    assert (tree / "_Flux2Klein" / "style9.safetensors").exists()


def test_audit_cache_incremental(tree, tmp_path):
    cache = tmp_path / "cache.json"
    calls = []

    def counting(path):
        calls.append(path)
        return lora_audit.classify_file(path)

    lora_audit.run_audit(tree, cache, classify=counting)
    assert len(calls) == 8
    calls.clear()
    report = lora_audit.run_audit(tree, cache, classify=counting)
    assert calls == []                       # all cache hits
    assert report["reused"] == 8 and report["scanned"] == 0
    # Change one file (size + mtime): only it is re-read.
    target = tree / "_Flux2Klein" / "style9.safetensors"
    write_safetensors(target, flux_tensors(3072, 5, 20))
    os.utime(target, (time.time() + 5, time.time() + 5))
    report = lora_audit.run_audit(tree, cache, classify=counting)
    assert len(calls) == 1
    assert report["by_class"]["klein-4b"] == 3
    # Vanished file prunes out of the cache.
    (tree / "loose-flux.safetensors").unlink()
    report = lora_audit.run_audit(tree, cache, classify=counting)
    assert report["total"] == 7
    saved = json.loads(cache.read_text())
    assert "loose-flux.safetensors" not in saved["entries"]


def test_plan_collision(tree, tmp_path):
    # Destination already occupied by an unknown file: collision,
    # never an overwrite proposal.
    write_safetensors(tree / "_Flux2Klein" / "9B" / "style9.safetensors",
                      {"blocks.0.w": [10, 10]})
    report = lora_audit.run_audit(tree, tmp_path / "c.json")
    move = next(m for m in report["plan"]
                if m["from"] == "_Flux2Klein/style9.safetensors")
    assert move["status"] == "collision"


# ------------------------------------------------------------------ move

def test_execute_moves_and_reference_rewrite(tree, tmp_path):
    cache = tmp_path / "cache.json"
    lora_audit.run_audit(tree, cache)
    presets = {"presets": {"fav": {"state": {"loras": [
        {"name": "_Flux2Klein\\style9.safetensors",
         "strength_model": 0.8}]}}},
        "mask_presets": {}, "last": {"loras": [
            {"name": "_Krea2/klein-in-krea.safetensors",
             "strength_model": 1.0}]}}
    session = {"settings": {"suspended_loras": [
        {"name": "_Flux2Klein/Style/deep9.safetensors",
         "strength_model": 0.5}]}}
    saved = {}

    def saver(label):
        return lambda d: saved.__setitem__(label, d)

    out = lora_audit.execute_moves(
        tree, cache, None,
        rewrite_files=[("presets", lambda: presets, saver("presets")),
                       ("session", lambda: session, saver("session"))])
    assert out["moved"] == 4
    assert (tree / "_Flux2Klein" / "9B" / "style9.safetensors").exists()
    assert not (tree / "_Flux2Klein" / "style9.safetensors").exists()
    assert (tree / "_Flux2Klein" / "9B" / "Style"
            / "deep9.safetensors").exists()
    assert (tree / "_Flux2Klein" / "4B"
            / "klein-in-krea.safetensors").exists()
    # References rewritten in both separator spellings.
    assert presets["presets"]["fav"]["state"]["loras"][0]["name"] == \
        "_Flux2Klein\\9B\\style9.safetensors"
    assert presets["last"]["loras"][0]["name"] == \
        "_Flux2Klein/4B/klein-in-krea.safetensors"
    assert session["settings"]["suspended_loras"][0]["name"] == \
        "_Flux2Klein/9B/Style/deep9.safetensors"
    assert out["rewrites"] == {"presets": 2, "session": 1}
    assert out["renamed"]["_Flux2Klein\\style9.safetensors"] == \
        "_Flux2Klein\\9B\\style9.safetensors"
    # Cache entries followed the files; a re-audit reuses them.
    report = lora_audit.run_audit(tree, cache)
    assert report["scanned"] == 0
    assert report["unsegregated"] == []
    assert report["plan"] == [
        m for m in report["plan"]
        if m["status"] == "no-destination-root"]


def test_execute_moves_refuses_off_plan_and_jail(tree, tmp_path):
    cache = tmp_path / "cache.json"
    lora_audit.run_audit(tree, cache)
    out = lora_audit.execute_moves(tree, cache, [
        "_Flux2Klein/4B/ok4.safetensors",        # already correct
        "../outside.safetensors",                # escape attempt
        "_Krea2/mystery.safetensors",            # unknown class
    ])
    assert out["moved"] == 0
    assert all(r["status"] == "refused" for r in out["results"])
    assert (tree / "_Flux2Klein" / "4B" / "ok4.safetensors").exists()
    assert lora_audit.jailed_rel(tree, "../x.safetensors") is None
    assert lora_audit.jailed_rel(tree, "_Flux2Klein\\9B\\a.safetensors")


def test_execute_moves_collision_skips_never_overwrites(tree, tmp_path):
    cache = tmp_path / "cache.json"
    lora_audit.run_audit(tree, cache)
    # Destination appears between plan and execution.
    dest = tree / "_Flux2Klein" / "9B" / "style9.safetensors"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"occupant")
    out = lora_audit.execute_moves(
        tree, cache, ["_Flux2Klein/style9.safetensors"])
    assert out["moved"] == 0
    assert out["results"][0]["status"] == "skipped"
    assert dest.read_bytes() == b"occupant"
    assert (tree / "_Flux2Klein" / "style9.safetensors").exists()


# ------------------------------------------------------------------- API

@pytest.fixture
def api(tmp_path, monkeypatch, tree):
    monkeypatch.setenv("ELLIEEDIT_COMFY_LORAS_DIR", str(tree))
    monkeypatch.setenv("ELLIEEDIT_FOXDEN_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("ELLIEEDIT_COMFY_WORKFLOWS_DIR",
                       str(tmp_path / "wf"))
    (tmp_path / "wf").mkdir(exist_ok=True)
    monkeypatch.setattr(foxden, "reachable", lambda force=False: False)
    monkeypatch.setattr(foxden, "_reachable_cache",
                        {"ts": 0.0, "v": False})
    foxden._lora_scan_cache.clear()
    foxden._lora_audit_jobs.clear()
    return TestClient(app)


def test_api_audit_poll_move_and_config_badges(api, tree, tmp_path):
    # Config before any audit: no classes, and no cache file created
    # (config must never trigger classification).
    c = api.get("/api/foxden/config").json()
    assert c["lora_classes"] == {}
    assert not (tmp_path / "data" / "lora-audit-cache.json").exists()
    assert api.get("/api/foxden/lora-audit/report").json()["report"] \
        is None

    # Seed a preset pinning a to-be-moved LoRA.
    r = api.post("/api/foxden/presets", json={
        "name": "fav", "state": {"loras": [
            {"name": "_Flux2Klein\\style9.safetensors",
             "strength_model": 0.8}]}})
    assert r.status_code == 200

    r = api.post("/api/foxden/lora-audit/start")
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    for _ in range(200):
        job = api.get(f"/api/foxden/lora-audit/{job_id}").json()
        if job["state"] != "running":
            break
        time.sleep(0.02)
    assert job["state"] == "done", job
    assert job["report"]["total"] == 8

    # Badges now served from cache.
    c = api.get("/api/foxden/config").json()
    assert c["lora_classes"]["_Flux2Klein\\style9.safetensors"] == \
        "klein-9b"
    assert "_Krea2\\mystery.safetensors" not in c["lora_classes"]

    out = api.post("/api/foxden/lora-audit/move",
                   json={"froms": ["_Flux2Klein/style9.safetensors"]})
    assert out.status_code == 200
    body = out.json()
    assert body["moved"] == 1
    assert body["renamed"] == {
        "_Flux2Klein\\style9.safetensors":
        "_Flux2Klein\\9B\\style9.safetensors"}
    assert (tree / "_Flux2Klein" / "9B" / "style9.safetensors").exists()
    presets = api.get("/api/foxden/presets").json()["presets"]
    assert presets[0]["state"]["loras"][0]["name"] == \
        "_Flux2Klein\\9B\\style9.safetensors"
    # Scan cache dropped: config lists the new name, not the ghost.
    c = api.get("/api/foxden/config").json()
    assert "_Flux2Klein\\9B\\style9.safetensors" in c["loras"]
    assert "_Flux2Klein\\style9.safetensors" not in c["loras"]
