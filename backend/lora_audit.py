"""LoRA architecture audit + Klein 4B/9B segregation (2026-12-22).

Alexander has thousands of LoRAs, mixed Klein 4B/9B, some misplaced
across model folders. This module classifies each file from its
HEADER ONLY (safetensors: 8-byte little-endian header length + JSON
header of tensor names/shapes; tensor data is never read), caches the
verdict keyed by path+size+mtime, reports counts/mismatches/unknowns,
and proposes a move plan. The audit itself NEVER moves anything and
NEVER runs on config/Studio load — it is an explicit Settings action
run as a background job (foxden router). Moves execute only from a
server-recomputed plan, never overwrite, and stay jailed inside the
loras dir.

Classifier honesty rules:
  - __metadata__ is advisory evidence only, never the sole basis.
  - Width (hidden size) + block-depth evidence decide. A partial LoRA
    (only some blocks targeted) classifies when its width fits one
    family, or its depth exceeds every smaller family, or its depth
    exactly matches one family's totals. When width fits several
    families and depth cannot separate them, the answer is
    "ambiguous" with the candidate list — never a guess.
  - Families without a genuinely known signature in this repo
    (Qwen image, Krea2, Moss, Wan, ...) are "unknown", not guessed.
    Their folders still appear in the expectation map, so a KNOWN
    class found in them is flagged as a mismatch; an unknown file
    there is just unknown.
  - Unparseable containers are "unknown-format", distinct from a
    parseable header whose architecture is unrecognized ("unknown").
"""

import json
import os
import re
import struct
import time
import zipfile
from collections import Counter
from pathlib import Path

LORA_EXTS = {".safetensors", ".pt", ".ckpt", ".pth"}
CACHE_FILE = "lora-audit-cache.json"
CACHE_VERSION = 1
_HEADER_MAX = 100 * 1024 * 1024     # sanity bound on a safetensors header
_PICKLE_SCAN_MAX = 16 * 1024 * 1024  # bounded string scan for .pt/.ckpt

# Flux-family signatures: hidden width, double-block total,
# single-block total. Klein is the Flux.2 architecture at two sizes;
# Flux.1 shares Klein 4B's width and is separated by depth alone.
FLUX_FAMILIES = {
    "klein-4b": {"hidden": 3072, "double": 5, "single": 20},
    "klein-9b": {"hidden": 4096, "double": 8, "single": 24},
    "flux1": {"hidden": 3072, "double": 19, "single": 38},
    "flux2-dev": {"hidden": 6144, "double": 8, "single": 48},
}
_KNOWN_HIDDENS = {f["hidden"] for f in FLUX_FAMILIES.values()}

# Folder (top-level, lowercased) -> classes that belong there. The
# Klein folder accepts both sizes; segregation into 4B/9B subfolders
# is tracked separately as "unsegregated", not a mismatch.
FOLDER_EXPECTED = {
    "_flux2klein": {"klein-4b", "klein-9b"},
    "_krea2": {"krea2"},
    "_qwen21": {"qwen-image", "qwen21"},
    "moss": {"moss"},
    "_flux1": {"flux1"},
    "_flux": {"flux1"},
    "_flux2dev": {"flux2-dev"},
    "_flux2": {"flux2-dev"},
    "_sdxl": {"sdxl"},
    "_sd15": {"sd15"},
    "_sd1.5": {"sd15"},
}
KLEIN_ROOT = "_Flux2Klein"
KLEIN_SUB = {"klein-4b": "4B", "klein-9b": "9B"}
# Non-Klein classes move only into a model root that ALREADY exists in
# the tree (first alias present wins). Inventing a folder Alexander
# does not use would scatter files; no root = mismatch reported, no
# move proposed.
CLASS_ROOT_ALIASES = {
    "flux1": ["_Flux1", "_Flux", "Flux1", "Flux"],
    "flux2-dev": ["_Flux2Dev", "_Flux2", "Flux2Dev"],
    "sdxl": ["_SDXL", "SDXL"],
    "sd15": ["_SD15", "_SD1.5", "SD15"],
}
KNOWN_CLASSES = set(FLUX_FAMILIES) | {"sdxl", "sd15"}


def _result(cls, confidence, evidence, candidates=None):
    return {"class": cls, "candidates": candidates or [],
            "confidence": confidence, "evidence": evidence}


# ------------------------------------------------------------- header io

def read_safetensors_header(path: Path):
    """-> (tensors {name: shape}, metadata dict) or raise ValueError.
    Reads 8 + header-length bytes and nothing else."""
    with open(path, "rb") as fh:
        raw = fh.read(8)
        if len(raw) < 8:
            raise ValueError("file shorter than safetensors preamble")
        (n,) = struct.unpack("<Q", raw)
        if n <= 0 or n > _HEADER_MAX:
            raise ValueError(f"implausible header length {n}")
        blob = fh.read(n)
        if len(blob) < n:
            raise ValueError("truncated safetensors header")
    try:
        header = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ValueError(f"header is not JSON: {e}")
    if not isinstance(header, dict):
        raise ValueError("header is not an object")
    tensors = {}
    for name, spec in header.items():
        if name == "__metadata__":
            continue
        if isinstance(spec, dict) and isinstance(spec.get("shape"), list):
            tensors[name] = [int(d) for d in spec["shape"]
                             if isinstance(d, int)]
    meta = header.get("__metadata__")
    return tensors, meta if isinstance(meta, dict) else {}


_KEYISH = re.compile(rb"[A-Za-z0-9_][A-Za-z0-9_.\-]{7,200}")


def _pickle_key_names(blob: bytes):
    """Best-effort tensor names from pickle bytes WITHOUT unpickling:
    printable key-shaped strings that look like LoRA tensor names.
    Shapes are not recoverable this way, so width stays unknown and
    the verdict is depth-only (usually ambiguous — honestly)."""
    names = {}
    for m in _KEYISH.finditer(blob):
        s = m.group(0).decode("ascii", "ignore")
        low = s.lower()
        if any(tok in low for tok in ("blocks", "lora", "attn", "unet")):
            names[s] = None          # shape unknown
    return names


def read_torch_container_names(path: Path):
    """-> {name: None} for .pt/.ckpt/.pth, or raise ValueError.
    Zip containers: central directory + the data.pkl entry's strings
    (bounded). Legacy pickle: bounded prefix string scan. Weights are
    never loaded or unpickled."""
    if zipfile.is_zipfile(path):
        names = {}
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.filename.endswith("data.pkl"):
                    with zf.open(info) as fh:
                        names.update(_pickle_key_names(
                            fh.read(_PICKLE_SCAN_MAX)))
        if not names:
            raise ValueError("torch zip without readable tensor names")
        return names
    with open(path, "rb") as fh:
        blob = fh.read(_PICKLE_SCAN_MAX)
    names = _pickle_key_names(blob)
    if not names:
        raise ValueError("no tensor names found in pickle prefix")
    return names


# ------------------------------------------------------------ classifier

_TE_TOKENS = ("lora_te", "text_encoder", "text_encoders", "clip",
              "conditioner", "embedders", "_t5", "t5xxl")
# Input/output projections whose in-dim is a context width, not the
# hidden size (txt_in eats T5/Qwen context — 4096 there must never
# masquerade as Klein 9B).
_PROJ_TOKENS = ("img_in", "txt_in", "time_in", "vector_in",
                "guidance_in", "final_layer", "embed", "vae")
_DOUBLE_RE = re.compile(r"double_(?:transformer_)?blocks?[._](\d+)")
_SINGLE_RE = re.compile(r"single_(?:transformer_)?blocks?[._](\d+)")
_TRANSFORMER_RE = re.compile(r"(?<!single_)transformer_blocks?[._](\d+)")
_SD_BLOCK_RE = re.compile(
    r"(?:down_blocks|up_blocks|mid_block|input_blocks|output_blocks"
    r"|middle_block)[._](\d+)?")
_INPUT_BLOCK_RE = re.compile(r"input_blocks[._](\d+)")


def _is_te(key: str) -> bool:
    return any(t in key for t in _TE_TOKENS)


def _width_votes(key: str, shape):
    """Hidden-size votes from one tensor's shape. LoRA down/A is
    [rank, in], up/B is [out, rank]; alpha is scalar; diff/weight is
    the full [out, in]. Name-based divisors recover the hidden size
    from fused projections (qkv = 3x, mlp fc1 = 4x, single-block
    linear1 = 7x on Flux.1)."""
    if not shape or _is_te(key):
        return []
    if any(t in key for t in _PROJ_TOKENS):
        return []
    dims = []
    if "alpha" in key:
        return []
    if re.search(r"lora[._](?:down|a)(?:[._]|$)", key) and len(shape) >= 2:
        dims = [shape[1]]                       # in-dim
    elif re.search(r"lora[._](?:up|b)(?:[._]|$)", key) and len(shape) >= 2:
        dims = [shape[0]]                       # out-dim
    elif len(shape) >= 2:
        dims = [shape[0], shape[1]]             # diff / full weight
    elif len(shape) == 1:
        dims = [shape[0]]                       # norm / bias width
    votes = []
    for d in dims:
        if d in _KNOWN_HIDDENS:
            votes.append(d)
        elif "qkv" in key and d % 3 == 0 and d // 3 in _KNOWN_HIDDENS:
            votes.append(d // 3)
        elif ("mlp" in key or "fc1" in key) and d % 4 == 0 \
                and d // 4 in _KNOWN_HIDDENS:
            votes.append(d // 4)
        elif "linear1" in key and d % 7 == 0 and d // 7 in _KNOWN_HIDDENS:
            votes.append(d // 7)
    return votes


def _metadata_hint(meta: dict):
    text = " ".join(str(v) for v in (meta or {}).values()).lower()
    for token, cls in (("klein", "klein"), ("flux", "flux"),
                       ("sdxl", "sdxl"), ("qwen", "qwen"),
                       ("krea", "krea2"), ("moss", "moss")):
        if token in text:
            return cls
    return None


def classify_tensors(tensors: dict, metadata: dict | None = None,
                     fmt: str = "safetensors") -> dict:
    """tensors: {name: shape|None}. Pure — synthetic fixtures test it
    directly. Returns {class, candidates, confidence, evidence}."""
    evidence = {"format": fmt, "tensors": len(tensors)}
    hint = _metadata_hint(metadata or {})
    if hint:
        evidence["metadata_hint"] = hint     # advisory only, see header
    if not tensors:
        return _result("unknown", "low", evidence)

    double_idx, single_idx, transformer_idx = set(), set(), set()
    sd_blocks, input_idx = set(), set()
    context_dims = Counter()
    votes = Counter()
    for name, shape in tensors.items():
        key = name.lower()
        if _is_te(key):
            continue
        double_idx.update(int(i) for i in _DOUBLE_RE.findall(key))
        single_idx.update(int(i) for i in _SINGLE_RE.findall(key))
        transformer_idx.update(int(i) for i in _TRANSFORMER_RE.findall(key))
        sd_blocks.update(_SD_BLOCK_RE.findall(key))
        input_idx.update(int(i) for i in _INPUT_BLOCK_RE.findall(key))
        # SD cross-attention context width: attn2 to_k/to_v in-dim.
        if "attn2" in key and ("to_k" in key or "to_v" in key) \
                and shape and len(shape) >= 2 \
                and re.search(r"lora[._](?:down|a)(?:[._]|$)", key):
            context_dims[shape[1]] += 1
        votes.update(_width_votes(key, shape))

    # Diffusers Flux naming: transformer_blocks are the double blocks
    # when single_transformer_blocks sit beside them.
    if single_idx and transformer_idx and not double_idx:
        double_idx, transformer_idx = transformer_idx, set()

    if double_idx:
        evidence["double_blocks"] = {"count": len(double_idx),
                                     "max": max(double_idx)}
    if single_idx:
        evidence["single_blocks"] = {"count": len(single_idx),
                                     "max": max(single_idx)}
    if transformer_idx:
        evidence["transformer_blocks"] = {"count": len(transformer_idx),
                                          "max": max(transformer_idx)}
    if context_dims:
        evidence["context_dim"] = context_dims.most_common(1)[0][0]
    if votes:
        evidence["hidden_votes"] = {str(k): v for k, v in
                                    sorted(votes.items())}

    # --- SD UNet family (down/up/input/output blocks, no Flux blocks)
    if sd_blocks and not double_idx and not single_idx:
        ctx = evidence.get("context_dim")
        if ctx == 2048:
            return _result("sdxl", "high", evidence)
        if ctx == 768:
            return _result("sd15", "high", evidence)
        if ctx is not None:
            evidence["note"] = f"SD-style UNet, context dim {ctx}"
            return _result("unknown", "low", evidence)
        if input_idx and max(input_idx) >= 10:
            # SDXL has 9 input blocks; index 10+ only exists on SD1.5.
            return _result("sd15", "medium", evidence)
        return _result("ambiguous", "low", evidence,
                       candidates=["sd15", "sdxl"])

    # --- Flux family (double and/or single blocks)
    if double_idx or single_idx:
        hidden = None
        if votes:
            ranked = votes.most_common()
            top, top_n = ranked[0]
            # A second width with real support = mixed/foreign tensors;
            # do not let the plurality silently win.
            if len(ranked) > 1 and ranked[1][1] >= max(3, top_n // 2):
                cands = [c for c, f in FLUX_FAMILIES.items()
                         if f["hidden"] in (top, ranked[1][0])
                         and _depth_fits(f, double_idx, single_idx)]
                return _result("ambiguous", "low", evidence,
                               candidates=sorted(cands))
            hidden = top
            evidence["hidden"] = hidden
        cands = [c for c, f in FLUX_FAMILIES.items()
                 if (hidden is None or f["hidden"] == hidden)
                 and _depth_fits(f, double_idx, single_idx)]
        if not cands:
            evidence["note"] = "block depth exceeds every known family"
            return _result("unknown", "low", evidence)
        if len(cands) == 1:
            exact = _depth_exact(FLUX_FAMILIES[cands[0]],
                                 double_idx, single_idx)
            return _result(cands[0], "high" if exact and hidden
                           else "medium", evidence)
        exact = [c for c in cands
                 if _depth_exact(FLUX_FAMILIES[c], double_idx, single_idx)]
        if len(exact) == 1 and hidden is not None:
            # Depth exactly matches one family's totals (the normal
            # full-coverage LoRA); the larger family would have to be
            # a partial targeting precisely the smaller one's depth.
            return _result(exact[0], "high", evidence)
        return _result("ambiguous", "low", evidence,
                       candidates=sorted(cands))

    # Transformer blocks only, no double/single split: could be a
    # double-only Flux LoRA, Qwen image, or something else entirely.
    # No repo-known signature separates them — honest ambiguous/unknown.
    if transformer_idx:
        if max(transformer_idx) >= 19:
            evidence["note"] = ("transformer depth beyond Flux double "
                                "blocks; no known signature")
            return _result("unknown", "low", evidence)
        return _result("ambiguous", "low", evidence,
                       candidates=["flux1", "klein-4b"])
    return _result("unknown", "low", evidence)


def _depth_fits(fam, double_idx, single_idx) -> bool:
    """Observed indices must exist in the family. Partial coverage is
    fine; an index past the family's total excludes it."""
    if double_idx and max(double_idx) >= fam["double"]:
        return False
    if single_idx and max(single_idx) >= fam["single"]:
        return False
    return True


def _depth_exact(fam, double_idx, single_idx) -> bool:
    """Every block of the family targeted, for each block type the
    LoRA touches at all."""
    if double_idx and len(double_idx) != fam["double"]:
        return False
    if single_idx and len(single_idx) != fam["single"]:
        return False
    return bool(double_idx or single_idx)


def classify_file(path: Path) -> dict:
    """Header-only classification of one file on disk."""
    ext = path.suffix.lower()
    try:
        if ext == ".safetensors":
            tensors, meta = read_safetensors_header(path)
            return classify_tensors(tensors, meta, "safetensors")
        tensors = read_torch_container_names(path)
        return classify_tensors(tensors, {}, ext.lstrip("."))
    except (ValueError, OSError, zipfile.BadZipFile) as e:
        return _result("unknown-format", "low",
                       {"format": ext.lstrip("."), "error": str(e)})


# ----------------------------------------------------------------- cache
# Persisted verdicts keyed by relative path, validated by size +
# mtime_ns: an incremental audit re-reads only new/changed files.
# The cache file shape is a contract (config reads it for badges):
# {version, loras_dir, updated, entries: {rel: {size, mtime_ns,
# class, candidates, confidence, evidence}}, last_report}

def load_cache(cache_path: Path, loras_dir: Path) -> dict:
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    if (not isinstance(raw, dict) or raw.get("version") != CACHE_VERSION
            or raw.get("loras_dir") != str(loras_dir)
            or not isinstance(raw.get("entries"), dict)):
        return {"version": CACHE_VERSION, "loras_dir": str(loras_dir),
                "updated": None, "entries": {}, "last_report": None}
    return raw


def save_cache(cache_path: Path, cache: dict) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cache_path)          # atomic: never half-written


_class_map_memo = {"key": None, "entries": {}}


def cached_class_map(cache_path: Path, loras_dir: Path,
                     names) -> dict:
    """{backslash name: class} for /config badges. Reads ONLY the
    cache file — no loras-dir walk, no per-file stat — and memoizes
    the parsed entries against the cache file's own size+mtime, so a
    warm /config does not re-parse megabytes of JSON per refresh.
    Unknowns are omitted (no badge); stale entries for vanished
    files are dropped by intersecting with the live name list."""
    try:
        st = cache_path.stat()
        key = (str(cache_path), str(loras_dir), st.st_size,
               st.st_mtime_ns)
    except OSError:
        return {}
    if _class_map_memo["key"] == key:
        entries = _class_map_memo["entries"]
    else:
        entries = load_cache(cache_path, loras_dir)["entries"]
        _class_map_memo.update(key=key, entries=entries)
    cache = {"entries": entries}
    live = set(names)
    out = {}
    for rel, entry in cache["entries"].items():
        name = rel.replace("/", "\\")
        cls = entry.get("class")
        if name in live and cls and cls not in ("unknown",
                                                "unknown-format"):
            out[name] = cls
    return out


# ---------------------------------------------------------------- report

def _parts(rel: str):
    return [p for p in rel.replace("\\", "/").split("/") if p]


def folder_of(rel: str) -> str:
    p = _parts(rel)
    return p[0] if len(p) > 1 else "(root)"


def segregation_state(rel: str, cls: str):
    """For a Klein file: 'correct' (in _Flux2Klein/<its size>/...),
    'unsegregated' (in the Klein folder but not its size subfolder),
    or None (not Klein / not in the Klein folder)."""
    if cls not in KLEIN_SUB:
        return None
    p = _parts(rel)
    if len(p) < 2 or p[0].lower() != KLEIN_ROOT.lower():
        return None
    if len(p) > 2 and p[1].lower() == KLEIN_SUB[cls].lower():
        return "correct"
    return "unsegregated"


def build_report(entries: dict, scanned: int, reused: int) -> dict:
    by_class = Counter()
    by_folder = {}
    mismatches, unsegregated, unknowns = [], [], []
    for rel in sorted(entries, key=str.lower):
        entry = entries[rel]
        cls = entry["class"]
        folder = folder_of(rel)
        by_class[cls] += 1
        by_folder.setdefault(folder, Counter())[cls] += 1
        if cls in ("unknown", "unknown-format", "ambiguous"):
            unknowns.append({"path": rel, "class": cls,
                             "candidates": entry.get("candidates", [])})
            continue
        seg = segregation_state(rel, cls)
        if seg == "unsegregated":
            unsegregated.append({"path": rel, "class": cls})
            continue
        expected = FOLDER_EXPECTED.get(folder.lower())
        if expected is not None and cls not in expected:
            mismatches.append({"path": rel, "class": cls,
                               "folder": folder,
                               "expected": sorted(expected)})
        elif expected is None and (cls in KLEIN_SUB
                                   or folder == "(root)"):
            # A Klein LoRA outside the Klein folder is misplaced even
            # when its folder has no known expectation; likewise any
            # known class sitting unfiled at the tree root.
            mismatches.append({"path": rel, "class": cls,
                               "folder": folder,
                               "expected": sorted(
                                   FOLDER_EXPECTED[KLEIN_ROOT.lower()])
                               if cls in KLEIN_SUB else [cls]})
    return {
        "total": len(entries),
        "scanned": scanned,          # files whose header was read
        "reused": reused,            # cache hits, header not read
        "by_class": dict(sorted(by_class.items())),
        "by_folder": {f: dict(sorted(c.items()))
                      for f, c in sorted(by_folder.items(),
                                         key=lambda kv: kv[0].lower())},
        "mismatches": mismatches,
        "unsegregated": unsegregated,
        "unknowns": unknowns,
        "ts": int(time.time()),
    }


# ------------------------------------------------------------------ plan

def _preserved_subpath(rel: str, cls: str):
    """The part of the path kept under the destination root: strip a
    known model root (and an existing 4B/9B segment inside the Klein
    root); an unknown root folder is preserved as organization."""
    p = _parts(rel)
    if len(p) > 1 and p[0].lower() in FOLDER_EXPECTED:
        rest = p[1:]
        if p[0].lower() == KLEIN_ROOT.lower() and len(rest) > 1 \
                and rest[0].lower() in ("4b", "9b"):
            rest = rest[1:]
        return rest
    return p


def destination_for(rel: str, cls: str, top_folders):
    """Proposed destination rel path, or (None, reason)."""
    if cls in KLEIN_SUB:
        if segregation_state(rel, cls) == "correct":
            return None, "already-segregated"
        dest = [KLEIN_ROOT, KLEIN_SUB[cls]] + _preserved_subpath(rel, cls)
        return "/".join(dest), None
    if cls in CLASS_ROOT_ALIASES:
        folder = folder_of(rel)
        aliases = CLASS_ROOT_ALIASES[cls]
        if folder.lower() in {a.lower() for a in aliases}:
            return None, "already-in-model-root"
        present = {f.lower(): f for f in top_folders}
        root = next((present[a.lower()] for a in aliases
                     if a.lower() in present), None)
        if root is None:
            return None, "no-destination-root"
        return "/".join([root] + _preserved_subpath(rel, cls)), None
    return None, "not-movable-class"


def build_plan(entries: dict, loras_dir: Path) -> list:
    """Move proposals from cached verdicts. Collision = destination
    already on disk or claimed twice in the plan; such moves are
    listed but never executable (skip + report, never overwrite)."""
    top_folders = {folder_of(rel) for rel in entries
                   if folder_of(rel) != "(root)"}
    plan, claimed = [], {}
    for rel in sorted(entries, key=str.lower):
        cls = entries[rel]["class"]
        if cls not in KNOWN_CLASSES:
            continue
        dest, reason = destination_for(rel, cls, top_folders)
        if dest is None:
            if reason == "no-destination-root":
                plan.append({"from": rel, "to": None, "class": cls,
                             "status": "no-destination-root"})
            continue
        if dest.lower() == rel.lower():
            continue
        status = "ready"
        if dest.lower() in claimed:
            status = "collision"
        elif (loras_dir / dest).exists():
            status = "collision"
        claimed[dest.lower()] = rel
        plan.append({"from": rel, "to": dest, "class": cls,
                     "status": status})
    return plan


# ----------------------------------------------------------------- audit

def run_audit(loras_dir: Path, cache_path: Path, progress=None,
              classify=None) -> dict:
    """Walk the tree once, classify new/changed files header-only,
    reuse cache for the rest, persist atomically, return the report
    (with the move plan attached). Report-only: moves nothing."""
    classify = classify or classify_file
    if not loras_dir.is_dir():
        raise FileNotFoundError(f"loras dir missing: {loras_dir}")
    cache = load_cache(cache_path, loras_dir)
    old = cache["entries"]
    found = []
    for dirpath, _dirs, files in os.walk(loras_dir):
        for f in files:
            if Path(f).suffix.lower() in LORA_EXTS:
                full = Path(dirpath) / f
                found.append((full.relative_to(loras_dir).as_posix(),
                              full))
    found.sort(key=lambda t: t[0].lower())
    entries, scanned, reused = {}, 0, 0
    for i, (rel, full) in enumerate(found):
        try:
            st = full.stat()
        except OSError:
            continue                     # vanished mid-walk: not counted
        hit = old.get(rel)
        if hit and hit.get("size") == st.st_size \
                and hit.get("mtime_ns") == st.st_mtime_ns:
            entries[rel] = hit
            reused += 1
        else:
            verdict = classify(full)
            entries[rel] = {"size": st.st_size,
                            "mtime_ns": st.st_mtime_ns, **verdict}
            scanned += 1
            if scanned % 500 == 0:       # checkpoint long audits
                cache["entries"] = {**old, **entries}
                save_cache(cache_path, cache)
        if progress:
            progress(i + 1, len(found))
    report = build_report(entries, scanned, reused)
    report["plan"] = build_plan(entries, loras_dir)
    cache["entries"] = entries       # vanished files prune out
    cache["updated"] = report["ts"]
    cache["last_report"] = report
    save_cache(cache_path, cache)
    return report


# ------------------------------------------------------------------ move

def jailed_rel(loras_dir: Path, rel: str):
    """Resolve a client-supplied relative path inside loras_dir, or
    None if it escapes / is malformed. String checks first (both
    separators), then a realpath containment check."""
    parts = _parts(str(rel))
    if not parts or any(p in (".", "..") for p in parts) \
            or ":" in parts[0]:
        return None
    root = loras_dir.resolve()
    dest = (root / Path(*parts)).resolve()
    if dest != root and root not in dest.parents:
        return None
    return dest


def rewrite_references(obj, rename_map: dict) -> int:
    """In-place exact-string rewrite of LoRA names anywhere in a JSON
    structure (presets/last/session shapes are frontend-owned; a pin
    is a string equal to the old name, either separator). Returns the
    replacement count. History files (recent/provenance) are NOT
    rewritten — they record what was used at the time."""
    count = 0
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if isinstance(v, str) and v in rename_map:
                obj[k] = rename_map[v]
                count += 1
            else:
                count += rewrite_references(v, rename_map)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, str) and v in rename_map:
                obj[i] = rename_map[v]
                count += 1
            else:
                count += rewrite_references(v, rename_map)
    return count


def execute_moves(loras_dir: Path, cache_path: Path, wanted_froms,
                  rewrite_files=()) -> dict:
    """Execute the subset of the CURRENT server-side plan named by
    wanted_froms (relative paths, either separator; None = all ready
    moves). Anything not in the plan is refused per-file — this is
    not a general rename API. Never overwrites: a destination that
    appeared since the plan is skipped and reported. Cache entries
    follow their files; rewrite_files is a list of (label, loader,
    saver) for server-side reference stores (presets/session)."""
    cache = load_cache(cache_path, loras_dir)
    entries = cache["entries"]
    plan = build_plan(entries, loras_dir)
    by_from = {m["from"].lower(): m for m in plan}
    if wanted_froms is None:
        wanted = [m["from"] for m in plan if m["status"] == "ready"]
    else:
        wanted = [str(w).replace("\\", "/") for w in wanted_froms]

    results, renamed = [], {}
    for rel in wanted:
        move = by_from.get(rel.lower())
        if move is None:
            results.append({"from": rel, "to": None, "status": "refused",
                            "error": "not in current move plan"})
            continue
        if move["status"] != "ready":
            results.append({**move, "status": "skipped",
                            "error": move["status"]})
            continue
        src = jailed_rel(loras_dir, move["from"])
        dst = jailed_rel(loras_dir, move["to"])
        if src is None or dst is None:
            results.append({**move, "status": "refused",
                            "error": "path escapes loras dir"})
            continue
        if src.is_symlink():
            results.append({**move, "status": "skipped",
                            "error": "source is a symlink"})
            continue
        if not src.is_file():
            results.append({**move, "status": "skipped",
                            "error": "source missing"})
            continue
        if dst.exists():
            results.append({**move, "status": "skipped",
                            "error": "destination exists"})
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
        except OSError as e:
            results.append({**move, "status": "error", "error": str(e)})
            continue
        entry = entries.pop(move["from"], None)
        if entry is not None:
            try:
                st = dst.stat()
                entry = {**entry, "size": st.st_size,
                         "mtime_ns": st.st_mtime_ns}
            except OSError:
                pass
            entries[move["to"]] = entry
        renamed[move["from"]] = move["to"]
        results.append({**move, "status": "moved"})

    # Reference rewrite: both separator spellings of each old name.
    rename_map = {}
    for old, new in renamed.items():
        rename_map[old] = new
        rename_map[old.replace("/", "\\")] = new.replace("/", "\\")
    rewrites = {}
    if rename_map:
        for label, loader, saver in rewrite_files:
            try:
                data = loader()
                n = rewrite_references(data, rename_map)
                if n:
                    saver(data)
                rewrites[label] = n
            except Exception as e:       # a store failure must not
                rewrites[label] = f"error: {e}"   # un-move the files
        report = build_report(entries, 0, len(entries))
        report["plan"] = build_plan(entries, loras_dir)
        cache["last_report"] = report
        cache["updated"] = report["ts"]
    save_cache(cache_path, cache)
    return {"results": results,
            "moved": sum(1 for r in results if r["status"] == "moved"),
            "renamed": {o.replace("/", "\\"): n.replace("/", "\\")
                        for o, n in renamed.items()},
            "rewrites": rewrites}
