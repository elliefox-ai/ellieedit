"""Cluster engine v2 (inc.3, 2026-10-22) — Meld's supplementary signal.

DESIGN-inc3-cluster-engine.md rev.2 is the authority. In short:

  * ``dupe_scan.py`` stays the PRIMARY engine (T1/T2 over the 64-bit dhash +
    64-bit-incl-DC phash). This module ADDS signal on top of it: a DC-dropped
    63-bit phash variant, a 16x16 coarse style signature (Pearson r), chunked
    Hamming, dual edge sets, greedy 1:1 pairing and union-find clustering.
  * Trap (a), d==0: ``pair_edges`` exclude d==0 per channel (merging identical
    images is a no-op) but ``cluster_edges`` INCLUDE it, so identical twins
    always share a family. Two sets, one distance computation.
  * Trap (b), queue invariant: this module only WRITES family JSONs + its own
    ``index.json`` rows. It never reads or writes the verdict ledger and never
    computes resolved/unresolved — ``routers.dupe._family_state`` stays the
    sole resolver. Everything that needs ledger knowledge (paths to skip,
    which proposals were ruled on, which families are protected during a
    rebuild) is handed IN by the caller as plain data.
  * Incremental (RULED): only files not already claimed by some family are
    scanned; existing families are never rewritten. A new file near-duplicating
    a member of EXACTLY ONE existing family becomes a *proposal* family
    (``proposed_merge`` annotation) — the committed family is untouched.
  * PIL/numpy only (G3: no OpenCV).

Hash dialects: the existing 64-bit phash (incl DC) and the 63-bit DC-dropped
phash are DIFFERENT hashes. The 63-bit one is a distinct type (``Phash63``)
and every comparison across dialects raises ``TypeError``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from . import dupe_scan as ds

log = logging.getLogger("ellieedit.cluster_engine")

SOURCE_V2 = "cluster-engine-v2"
SCHEMA_VERSION = 2            # bump to retire every cached v2 row wholesale

# Meld defaults (SALVAGE §5 via design §2).
DHASH_TOL = 6                 # /64
PHASH63_TOL = 10              # /63
STYLE_MIN = 0.7               # ships conservative (Meld: 0.55) — RULED
STYLE_MAX = 0.999             # r above this = identical structure, hash job
CH = 512                      # chunk rows for the pairwise passes
COARSE = 16
COARSE_DIM = COARSE * COARSE

# tier vocabulary (existing: exact > near-identical > regional; "style" new)
TIER_EXACT, TIER_NEAR, TIER_REGIONAL, TIER_STYLE = (
    "exact", "near-identical", "regional", "style")
_TIER_BY_CODE = {0: TIER_EXACT, 1: TIER_NEAR, 2: TIER_REGIONAL, 3: TIER_STYLE}

# Tiers that may contribute to family GROUPING (Change 1, 2026-11-24).
# Anything NOT in this allowlist — notably dupelib's "related" — is
# excluded from grouping: A-related-to-B-related-to-C chains re-create
# mega-families from raw edge quantity. "pixel-identical" is dupelib's
# vocabulary (this engine's "exact"); both are allowed. Related edges
# stay stored as cross-family links (see reform_families), never as
# grouping evidence.
GROUPING_TIERS = frozenset({
    TIER_EXACT, TIER_NEAR, TIER_REGIONAL, TIER_STYLE, "pixel-identical",
    # manual (2026-12-12 find-similar linking): a human-asserted family
    # edge is grouping evidence by definition — reform must never split
    # a manually linked family for lacking hash tiers.
    "manual"})

# Attachment pass (2026-12-11): greedy 1:1 pairing can leave a chain
# loser unmatched even when it plainly belongs to the resulting pair.
# An unmatched pool image may therefore attach as a LEAF to an existing
# greedy/exact component, but only on evidence stricter than ordinary
# family formation: exact/near-identical tier, dhash distance <= 4, or
# style r >= 0.85. These are deliberately named constants so verdict
# calibration can tune the rescue bound without touching formation.
ATTACH_TIERS = frozenset({TIER_EXACT, TIER_NEAR})
ATTACH_DHASH_MAX = 4
ATTACH_STYLE_MIN = 0.85
# Cap the component attachment may produce. Six keeps every member in
# the listing card's six-member preview; review/commit themselves are
# member-generic. Pre-existing exact chains may already exceed this —
# attachment simply adds nothing to them.
ATTACH_MAX_COMPONENT_SIZE = 6

# Orientation bands for the aspect gate (Change 2, 2026-11-24). Aspect =
# width/height POST-EXIF-transpose, i.e. the orientation the reviewer
# sees: portrait < 0.9, square 0.9–1.1, landscape > 1.1. Two images are
# aspect-compatible when they share a band AND their aspect ratios
# diverge by no more than 2x within it. The gate exists because
# dhash/phash of a portrait and a landscape crop of the same subject can
# score close while being different review decisions.
ASPECT_PORTRAIT_MAX = 0.9
ASPECT_LANDSCAPE_MIN = 1.1
ASPECT_MAX_DIVERGENCE = 2.0


def _orientation_band(aspect: float) -> int:
    if aspect < ASPECT_PORTRAIT_MAX:
        return 0                                            # portrait
    if aspect > ASPECT_LANDSCAPE_MIN:
        return 2                                            # landscape
    return 1                                                # square


def aspect_compatible(d1, d2) -> bool:
    """Same orientation band AND aspect ratios within 2x. A missing
    dimension (None) fails OPEN — an unmeasurable image never silently
    drops an edge."""
    if not d1 or not d2:
        return True
    w1, h1 = d1
    w2, h2 = d2
    if not w1 or not h1 or not w2 or not h2:
        return True
    a1, a2 = w1 / h1, w2 / h2
    if _orientation_band(a1) != _orientation_band(a2):
        return False
    return max(a1, a2) / max(min(a1, a2), 1e-9) <= ASPECT_MAX_DIVERGENCE


def image_dimensions(path: Path) -> tuple[int, int] | None:
    """Post-EXIF-transpose (w, h) from a HEADER-ONLY read: Image.open +
    .size never decodes pixels; the EXIF orientation tag (274) is read
    from the header and swaps the axes exactly when the transpose would
    (orientations 5–8 involve a 90-degree rotation). None when the file
    cannot be read at all."""
    try:
        with Image.open(path) as im:
            w, h = im.size
            try:
                ori = im.getexif().get(274)
            except Exception:
                ori = None
            if ori in (5, 6, 7, 8):
                w, h = h, w
            return w, h
    except Exception:
        return None


# ---------------------------------------------------------------- dialects

class Phash63(int):
    """63-bit DC-dropped phash. Never comparable with the 64-bit phash."""


def hamming63(a: Phash63, b: Phash63) -> int:
    if not (isinstance(a, Phash63) and isinstance(b, Phash63)):
        raise TypeError("hamming63 compares Phash63 values only — the 63-bit "
                        "DC-dropped hash and the 64-bit phash are different "
                        "dialects and are never compared")
    return bin(int(a) ^ int(b)).count("1")


def hamming64(a: int, b: int) -> int:
    if isinstance(a, Phash63) or isinstance(b, Phash63):
        raise TypeError("hamming64 refuses Phash63 — mixed-dialect distance")
    return bin(int(a) ^ int(b)).count("1")


# ----------------------------------------------------------------- hashing

def phash63(img) -> Phash63:
    """Meld's phash: 32x32 DCT, 8x8 low block, DROP the DC term, threshold
    the remaining 63 coefficients at their median."""
    low = ds.dct_low(img).flatten()[1:]
    bits = (low > np.median(low)).astype(np.uint8)
    padded = np.concatenate([np.zeros(1, np.uint8), bits])      # 64 -> top bit 0
    return Phash63(int(np.packbits(padded).tobytes().hex(), 16))


def coarse_sig(img) -> np.ndarray:
    """16x16 blurred grayscale, mean-centred, L2-normalised float32 (256,).
    dot(a, b) == Pearson r. A flat image has no variance: zero vector, so it
    correlates with nothing (r=0) instead of producing NaN."""
    g = img.convert("L").resize((32, 32), Image.BOX)
    g = g.filter(ImageFilter.GaussianBlur(1.0)).resize((COARSE, COARSE), Image.BOX)
    a = np.asarray(g, dtype=np.float32).reshape(-1)
    a = a - a.mean()
    n = float(np.linalg.norm(a))
    return (a / n).astype(np.float32) if n > 1e-6 else np.zeros(COARSE_DIM, np.float32)


def hash_file_v2(path: Path) -> dict:
    """All four signals from ONE open/decode. dhash+phash are the primary
    engine's own functions, so parity with dupe_scan.hash_file is exact."""
    with Image.open(path) as _h:
        img = _h
        try:
            img.draft("L", (64, 64))
        except Exception:
            pass
        img = ImageOps.exif_transpose(img)
        w, h = img.size          # post-transpose: the orientation seen
        return {"dhash": ds.dhash(img), "phash": ds.phash(img),
                "phash63": phash63(img), "coarse": coarse_sig(img),
                "width": w, "height": h}


def coarse_b64(c: np.ndarray) -> str:
    return base64.b64encode(np.asarray(c, np.float32).tobytes()).decode()


def coarse_from_b64(s: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(s), dtype=np.float32).copy()


# ------------------------------------------------------------- cache store

class StoreV2:
    """v2 signal cache. A SIBLING table in the same cache.db (``hashes_v2``),
    not new columns on dupelib's shared ``hashes`` table — dupelib's INSERT
    OR REPLACE would silently null added columns and the canonical db's
    contract stays untouched (deviation D2).

    A row is valid only if size+mtime match AND schema == SCHEMA_VERSION AND
    every v2 field is present and well-formed (SALVAGE §5.9 presence guard):
    anything else means *recompute*, never an error."""

    def __init__(self, db_path: Path):
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(db_path))
        self.con.execute("CREATE TABLE IF NOT EXISTS store_meta "
                         "(k TEXT PRIMARY KEY, v INTEGER NOT NULL)")
        self.con.execute(
            "CREATE TABLE IF NOT EXISTS hashes_v2 ("
            " path TEXT PRIMARY KEY, size INTEGER NOT NULL,"
            " mtime INTEGER NOT NULL, schema INTEGER,"
            " dhash INTEGER, phash INTEGER, phash63 INTEGER, coarse BLOB)")
        row = self.con.execute(
            "SELECT v FROM store_meta WHERE k='schema'").fetchone()
        if row is None or row[0] != SCHEMA_VERSION:
            # header mismatch retires old rows wholesale (no per-field probing)
            self.con.execute("DELETE FROM hashes_v2")
            self.con.execute("INSERT OR REPLACE INTO store_meta(k,v) "
                             "VALUES('schema',?)", (SCHEMA_VERSION,))
        self.con.commit()

    def get(self, key: str, size: int, mtime: int) -> dict | None:
        r = self.con.execute(
            "SELECT size, mtime, schema, dhash, phash, phash63, coarse "
            "FROM hashes_v2 WHERE path=?", (key,)).fetchone()
        if not r or r[0] != size or r[1] != mtime or r[2] != SCHEMA_VERSION:
            return None
        if any(v is None for v in r[3:]) or len(r[6]) != COARSE_DIM * 4:
            return None                                  # missing field -> recompute
        return {"dhash": ds._from_s64(r[3]), "phash": ds._from_s64(r[4]),
                "phash63": Phash63(r[5]),
                "coarse": np.frombuffer(r[6], dtype=np.float32).copy()}

    def put(self, key: str, size: int, mtime: int, h: dict):
        self.con.execute(
            "INSERT OR REPLACE INTO hashes_v2"
            "(path,size,mtime,schema,dhash,phash,phash63,coarse) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (key, size, mtime, SCHEMA_VERSION, ds._to_s64(h["dhash"]),
             ds._to_s64(h["phash"]), int(h["phash63"]),
             np.asarray(h["coarse"], np.float32).tobytes()))

    def delete(self, key: str) -> int:
        """Drop one fingerprint row (deletion reconciliation, #66).
        Returns rows removed; a missing row only forces a re-hash."""
        cur = self.con.execute(
            "DELETE FROM hashes_v2 WHERE path=?", (key,))
        return cur.rowcount

    def commit(self):
        self.con.commit()

    def close(self):
        self.con.close()


# ------------------------------------------------------- distances & edges

_POP8 = np.array([bin(i).count("1") for i in range(256)], dtype=np.int32)


def _popcount(x: np.ndarray) -> np.ndarray:
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x).astype(np.int32)
    b = np.ascontiguousarray(x).view(np.uint8).reshape(x.shape + (8,))
    return _POP8[b].sum(axis=-1).astype(np.int32)


def _compute_edges_all(dh, ph, p63, coarse, *, chunk: int = CH, dims=None):
    """One chunked distance pass -> (cluster_edges, pair_candidates,
    attach_candidates).

    cluster_edges: [(i, j, tier_code)] i<j — union-find input. INCLUDES d==0.
    pair_candidates: [(key, i, j, mode, distance, tier)] i<j — greedy-pair
    input. Per-channel ``d >= 1`` (trap a): identical images yield NONE.
    attach_candidates: same tuple shape, but only pairs passing the
    stricter attachment bound (ATTACH_* constants). They are computed in
    this same pass because the pair candidates alone cannot express the
    bound: exact pairs yield no pair candidate, a near-identical pair
    with dhash distance 7-8 may yield none either, and a strong style
    match is suppressed whenever a weaker hash pair exists.

    Channels (any one makes a cluster edge):
      primary  T1/T2/exact over 64-bit dhash + 64-bit phash (dupe_scan tiers)
      dhash    64-bit dhash distance <= 6
      phash63  63-bit DC-dropped phash distance <= 10
      style    0.7 <= Pearson r <= 0.999 on the 16x16 coarse signature

    dims (Change 2, 2026-11-24): optional per-item (width, height); when
    given, the aspect gate applies across ALL channels — an edge forms
    only between aspect-compatible images. Exact duplicates are
    dimension-identical, so the gate is a no-op there. dims=None (the
    old callers, incl. the unit tests) means ungated.
    """
    dh = np.asarray(dh, dtype=np.uint64)
    ph = np.asarray(ph, dtype=np.uint64)
    p63 = np.asarray(p63, dtype=np.uint64)
    coarse = np.asarray(coarse, dtype=np.float32).reshape(len(dh), COARSE_DIM)
    n = len(dh)
    cluster, cands, attach = [], [], []
    cols = np.arange(n)[None, :]
    if dims is not None:
        _w = np.array([d[0] if d and d[0] else 0 for d in dims], dtype=np.float64)
        _h = np.array([d[1] if d and d[1] else 0 for d in dims], dtype=np.float64)
        _aspect = np.where(_h > 0, _w / np.maximum(_h, 1), 1.0)
        _band = np.where(_aspect < ASPECT_PORTRAIT_MAX, 0,
                         np.where(_aspect > ASPECT_LANDSCAPE_MIN, 2, 1))
        _known = (_w > 0) & (_h > 0)
    for i0 in range(0, n, chunk):
        i1 = min(n, i0 + chunk)
        dd = _popcount(dh[i0:i1, None] ^ dh[None, :])
        pd = _popcount(ph[i0:i1, None] ^ ph[None, :])
        p3 = _popcount(p63[i0:i1, None] ^ p63[None, :])
        r = coarse[i0:i1] @ coarse.T
        upper = cols > np.arange(i0, i1)[:, None]
        exact = (dd == 0) & (pd == 0)
        t1 = (dd <= ds.T1_DHASH) & (pd <= ds.T1_PHASH_MAX) & ~exact
        t2 = (pd <= ds.T2_MIN) & (dd <= ds.T2_DHASH_MAX) & ~t1 & ~exact
        dh_ok = dd <= DHASH_TOL
        p3_ok = p3 <= PHASH63_TOL
        st_ok = (r >= STYLE_MIN) & (r <= STYLE_MAX)
        if dims is not None:
            _compat = (_band[i0:i1, None] == _band[None, :]) & (
                np.maximum(_aspect[i0:i1, None], _aspect[None, :]) /
                np.maximum(np.minimum(_aspect[i0:i1, None], _aspect[None, :]),
                           1e-9) <= ASPECT_MAX_DIVERGENCE)
            # unmeasurable on either side fails open — never drop an edge
            # for a dimension we could not read
            _compat = _compat | ~_known[i0:i1, None] | ~_known[None, :]
        else:
            _compat = True
        any_edge = upper & _compat & (exact | t1 | t2 | dh_ok | p3_ok | st_ok)
        # tier code: exact 0 > near 1 > regional 2 (T2 or supplementary hash)
        # > style 3
        code = np.full(dd.shape, 3, dtype=np.int8)
        code[dh_ok | p3_ok | t2] = 2
        code[t1] = 1
        code[exact] = 0
        # pair candidates: d>=1 per channel
        dh_pair = (dd >= 1) & dh_ok
        p3_pair = (p3 >= 1) & p3_ok
        hash_pair = dh_pair | p3_pair
        st_pair = st_ok & ~hash_pair
        for a, b in zip(*np.nonzero(any_edge)):
            gi = int(a) + i0
            cluster.append((gi, int(b), int(code[a, b])))
        for a, b in zip(*np.nonzero(upper & _compat & (hash_pair | st_pair))):
            gi, gj = int(a) + i0, int(b)
            if hash_pair[a, b]:
                kd = dd[a, b] / 64.0 if dh_pair[a, b] else np.inf
                kp = p3[a, b] / 63.0 if p3_pair[a, b] else np.inf
                if kd <= kp:
                    mode, dist, key = "dhash", int(dd[a, b]), float(kd)
                else:
                    mode, dist, key = "phash", int(p3[a, b]), float(kp)
                tier = _TIER_BY_CODE[int(code[a, b])]
            else:
                mode, dist = "style", round(float(r[a, b]), 4)
                key, tier = 1.0 + (1.0 - float(r[a, b])), TIER_STYLE
            cands.append((key, gi, gj, mode, dist, tier))
        # Attachment candidates (2026-12-11): exact/near tier, dhash
        # <= ATTACH_DHASH_MAX, or style r >= ATTACH_STYLE_MIN. Hash
        # evidence outranks style in the key, exactly as pair candidates
        # order it (hash keys < 1 <= style keys), so "best component"
        # uses the ordering the rest of the engine already trusts. No
        # STYLE_MAX cap here: r above it is stronger style evidence,
        # and the hash channels have already had their chance to claim
        # the pair through the exact/near/dhash arms above.
        attach_hash = exact | t1 | (dd <= ATTACH_DHASH_MAX)
        attach_style = r >= ATTACH_STYLE_MIN
        for a, b in zip(*np.nonzero(upper & _compat &
                                    (attach_hash | attach_style))):
            gi, gj = int(a) + i0, int(b)
            tier = _TIER_BY_CODE[int(code[a, b])]
            if exact[a, b]:
                attach.append((0.0, gi, gj, "exact", 0, TIER_EXACT))
            elif attach_hash[a, b]:
                attach.append((int(dd[a, b]) / 64.0, gi, gj, "dhash",
                               int(dd[a, b]), tier))
            else:
                attach.append((1.0 + (1.0 - float(r[a, b])), gi, gj,
                               "style", round(float(r[a, b]), 4), tier))
    return cluster, cands, attach


def compute_edges(dh, ph, p63, coarse, *, chunk: int = CH, dims=None):
    """(cluster_edges, pair_candidates) — see _compute_edges_all. Kept
    as the two-value shape existing callers/tests unpack; the scan uses
    _compute_edges_all directly to also get attachment candidates."""
    cluster, cands, _attach = _compute_edges_all(
        dh, ph, p63, coarse, chunk=chunk, dims=dims)
    return cluster, cands


def greedy_pairs(cands) -> list[dict]:
    """Greedy 1:1: ascending key, take a pair only if BOTH endpoints are
    still free. Deterministic (ties by index)."""
    used: set[int] = set()
    out = []
    for key, i, j, mode, dist, tier in sorted(cands, key=lambda c: (c[0], c[1], c[2])):
        if i in used or j in used:
            continue
        used.update((i, j))
        out.append({"a": i, "b": j, "tier": tier, "mode": mode,
                    "distance": dist})
    return out


def union_find_groups(n: int, cluster_edges) -> list[list[int]]:
    """Connected components over cluster_edges; groups of >=2 only, each
    sorted, ordered by first member (deterministic)."""
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j, _ in cluster_edges:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return sorted((sorted(g) for g in groups.values() if len(g) > 1),
                  key=lambda g: g[0])


def stored_family_units(cluster_edges, cands, n: int, attach_cands=()):
    """Stored edges + their connected components (Bugs 1+2, 2026-11-24;
    attachment pass 2026-12-11).

    Returns (stored_edges, components). Base stored edges are the greedy
    pairs plus one edge per exact-duplicate pair (greedy pairing excludes
    d==0, so exact twins otherwise get no stored edge at all); an exact
    pair already covered by a greedy pair is not duplicated. Base
    components are the connected components over those edges — since
    greedy pairs are 1:1, they are the pairs themselves except where
    exact edges chain (a 3-way exact set chains into one 3-member
    family).

    Attachment pass: an image in NO base component (a chain loser — its
    partners were claimed by slightly better pairs) may attach as a leaf
    to a base component through its strongest qualifying attach
    candidate (exact/near tier, dhash <= ATTACH_DHASH_MAX, or style
    r >= ATTACH_STYLE_MIN; see _compute_edges_all). Rules that keep
    this from re-creating mega-families:
      * ONE pass, candidates considered strongest-first (the candidate
        key ordering: hash before style, ascending normalized distance);
      * the target endpoint must be in a BASE component — an attached
        leaf never enables further chaining in the same pass;
      * a component stops accepting leaves at
        ATTACH_MAX_COMPONENT_SIZE members;
      * an image that already has a pair/exact edge is never stolen,
        and two unmatched images never pair up here (that would be new
        family formation, not attachment).
    Attached edges are stored like any other (tier/mode/distance) plus
    ``attached: True`` provenance, so the UI and verdict calibration
    can tell a rescued leaf from a greedy pair. A member still in no
    stored edge after the pass is in no component: it forms no family.
    """
    pairs = greedy_pairs(cands)
    _paired = {(min(e["a"], e["b"]), max(e["a"], e["b"])) for e in pairs}
    exact_edges = [{"a": i, "b": j, "tier": TIER_EXACT, "mode": "exact",
                    "distance": 0}
                   for i, j, c in cluster_edges if c == 0
                   and (i, j) not in _paired]
    stored = pairs + exact_edges
    base_components = union_find_groups(
        n, [(e["a"], e["b"], 0) for e in stored])
    if attach_cands:
        comp_of: dict[int, int] = {}
        sizes: list[int] = []
        for ci, comp in enumerate(base_components):
            sizes.append(len(comp))
            for i in comp:
                comp_of[i] = ci
        attached: set[int] = set()
        for _key, i, j, mode, dist, tier in sorted(
                attach_cands, key=lambda c: (c[0], c[1], c[2])):
            # Exactly one endpoint unmatched (the leaf), the other in a
            # base component (the anchor). Both-matched would steal or
            # duplicate; both-unmatched would form a new pair.
            if i in comp_of and j not in comp_of:
                anchor, leaf = i, j
            elif j in comp_of and i not in comp_of:
                anchor, leaf = j, i
            else:
                continue
            if leaf in attached:
                continue
            ci = comp_of[anchor]
            if sizes[ci] >= ATTACH_MAX_COMPONENT_SIZE:
                continue
            attached.add(leaf)
            sizes[ci] += 1
            stored.append({"a": min(i, j), "b": max(i, j), "tier": tier,
                           "mode": mode, "distance": dist,
                           "attached": True})
    components = union_find_groups(n, [(e["a"], e["b"], 0) for e in stored])
    return stored, components


def _drop_dead_members(members: list[dict], edges: list[dict],
                       dupe_root: Path) -> tuple[list[dict], list[dict], int]:
    """Change 4 (2026-11-24): drop members whose file no longer exists
    BEFORE a family file is written, remapping positional edges and
    dropping edges that touched a dropped member. Returns
    (members, edges, n_dropped). A member with no resolvable path counts
    as dead — a family file must never serve a 404 tile. One shared
    helper for every family-file write in scan_incremental, the
    apply_decisions merges, and reform_families."""
    pos: dict[int, int] = {}
    kept: list[dict] = []
    for k, m in enumerate(members):
        abs_path = _abs_of(m, dupe_root)
        if abs_path and Path(abs_path).is_file():
            pos[k] = len(kept)
            kept.append(m)
    new_edges = []
    for e in edges:
        a, b = e.get("a"), e.get("b")
        if isinstance(a, int) and isinstance(b, int) and a in pos and b in pos:
            new_edges.append({**e, "a": pos[a], "b": pos[b]})
    return kept, new_edges, len(members) - len(kept)


def _replace_index_row(idx: dict, old_id: str, new_rows: list[dict]):
    """Swap one index row for several, in place (keeps queue order);
    appends when the old row is missing."""
    out, replaced = [], False
    for r in idx.get("families", []):
        if r.get("id") == old_id:
            if not replaced:
                out.extend(new_rows)
                replaced = True
            continue                                      # drop dup old rows
        out.append(r)
    if not replaced:
        out.extend(new_rows)
    idx["families"] = out


def reform_families(families_dir: Path, dupe_root: Path, idx: dict, *,
                    protected_ids=frozenset(), progress=None) -> dict:
    """Change 1 (2026-11-24): re-form existing families whose edges
    contain a disallowed tier (notably dupelib's "related") using only
    allowed-tier edges. Rebuild branch only, BEFORE pool collection, so
    split families claim their members before the pool is computed.

    Per family (any source — the "related" tier arrives in
    dupelib-written JSONs with dense pairwise edges, which this engine
    never writes and the old rebuild never touched):
      * dead members are dropped first (Change 4);
      * components are the connected components over allowed-tier edges
        that also pass the aspect gate (dupelib members carry no stored
        dimensions, so those are read from disk, header-only);
      * each component of >= 2 members with >= 1 allowed edge becomes a
        NEW family under its content-derived id, with the original
        `source` PRESERVED (not cluster-engine-v2) so repeated rebuilds
        are stable — the step is idempotent on already-decomposed
        families, which have only allowed-tier edges;
      * members with no allowed-tier edge form no family: they become
        unclaimed and are re-pooled by the scan that follows;
      * new families start unresolved (membership change = re-review,
        the same accepted cost as the merge path); the ledger is never
        touched — old ids' verdicts stay as history;
      * disallowed edges are REMOVED from `edges` (no re-formed family
        file contains one); for each disallowed edge whose endpoints land
        in DIFFERENT new families, a `related` entry is recorded on each
        family pointing at the other (tier + distance when present);
        within-component disallowed edges are dropped as redundant;
        pre-existing `related` entries on the original family are
        preserved onto each new family (dedupe by related_family) —
        the relation was to the family, and no member-level attribution
        exists to split it by component;
      * the old family file is deleted and its index row replaced by
        rows for the new families.

    Families with no `edges` field at all (straggler-style) are left
    alone — nothing to re-form by. Resolved families (protected_ids)
    are never re-formed: past reviews are not rewritten. Large
    near-identical/exact-only components stay whole.
    """
    reformed = created = unclaimed = dead = 0
    skipped_protected = 0
    for p in sorted(families_dir.glob("fam-*.json")):
        try:
            fam = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        fid = fam.get("id", p.stem)
        edges = fam.get("edges") or []
        if not edges:
            continue                                  # nothing to re-form by
        if all(e.get("tier") in GROUPING_TIERS for e in edges):
            continue                                  # already decomposed
        if fid in protected_ids:
            skipped_protected += 1
            continue
        members = fam.get("members", [])
        members, edges, n_dead = _drop_dead_members(members, edges, dupe_root)
        dead += n_dead
        if len(members) < 2 or not edges:
            # dissolved entirely: drop file + row; survivors unclaimed
            unclaimed += len(members)
            try:
                p.unlink()
            except OSError:
                pass
            _replace_index_row(idx, fid, [])
            reformed += 1
            continue
        # dimensions for the aspect gate: stored when present, else a
        # header-only read from disk (dupelib members carry none)
        dims: list[tuple[int, int] | None] = []
        for m in members:
            w, h = m.get("width"), m.get("height")
            if w and h:
                dims.append((w, h))
            else:
                ap = _abs_of(m, dupe_root)
                dims.append(image_dimensions(Path(ap)) if ap else None)
        allowed = [e for e in edges
                   if e.get("tier") in GROUPING_TIERS
                   and isinstance(e.get("a"), int) and isinstance(e.get("b"), int)
                   and aspect_compatible(dims[e["a"]], dims[e["b"]])]
        disallowed = [e for e in edges
                      if e.get("tier") not in GROUPING_TIERS
                      and isinstance(e.get("a"), int) and isinstance(e.get("b"), int)]
        comps = union_find_groups(len(members),
                                  [(e["a"], e["b"], 0) for e in allowed])
        # build the new families (members + edges) before assigning ids,
        # so cross-component related links can point at real new ids
        built: list[dict] = []
        comp_of: dict[int, int] = {}
        for comp in comps:
            pos = {old: new for new, old in enumerate(comp)}
            comp_edges = [{**e, "a": pos[e["a"]], "b": pos[e["b"]]}
                          for e in allowed if e["a"] in pos and e["b"] in pos]
            if not comp_edges:
                continue
            comp_members = [members[i] for i in comp]
            for k, i in enumerate(comp):
                if not comp_members[k].get("width") and dims[i]:
                    comp_members[k] = {**comp_members[k],
                                       "width": dims[i][0],
                                       "height": dims[i][1]}
            for i in comp:
                comp_of[i] = len(built)
            built.append({"members": comp_members, "edges": comp_edges,
                          "id": _family_id(_abs_of(m, dupe_root)
                                           for m in comp_members)})
        if not built:
            # allowed edges existed but no component survived them (cannot
            # normally happen — components come from those edges); all
            # members unclaimed
            unclaimed += len(members)
            try:
                p.unlink()
            except OSError:
                pass
            _replace_index_row(idx, fid, [])
            reformed += 1
            continue
        # cross-component related links, from the disallowed edges
        links: dict[int, list[dict]] = {k: [] for k in range(len(built))}
        seen_link: set[tuple[int, str]] = set()
        for e in disallowed:
            ca, cb = comp_of.get(e["a"]), comp_of.get(e["b"])
            if ca is None or cb is None or ca == cb:
                continue              # unclaimed endpoint, or same component
            for src, dst in ((ca, cb), (cb, ca)):
                key = (src, built[dst]["id"])
                if key in seen_link:
                    continue
                seen_link.add(key)
                links[src].append({"related_family": built[dst]["id"],
                                   "tier": e.get("tier"),
                                   "distance": e.get("distance")})
        # pre-existing related entries are preserved onto every new
        # family (no member-level attribution exists); dedupe by family
        pre = [r for r in (fam.get("related") or [])
               if isinstance(r, dict) and r.get("related_family")
               and r.get("related_family") != fid]
        source = fam.get("source")
        rows = []
        for k, b in enumerate(built):
            rel = list(links[k])
            have = {r["related_family"] for r in rel}
            for r in pre:
                if r["related_family"] not in have:
                    rel.append({"related_family": r["related_family"],
                                "tier": r.get("tier"),
                                "distance": r.get("distance")})
                    have.add(r["related_family"])
            tiers = sorted({e["tier"] for e in b["edges"]})
            nfam = {"format": "dupe-analyzer.family", "version": 1,
                    "id": b["id"], "created": _now(),
                    "root": fam.get("root", str(dupe_root)), "authored": False,
                    "source": source,
                    "library_matches": sum(1 for m in b["members"]
                                           if m.get("library_match")),
                    "tiers": tiers, "members": b["members"],
                    "edges": b["edges"],
                    "reformed_from": {"family": fid}}
            if rel:
                nfam["related"] = rel
            (families_dir / f"{b['id']}.json").write_text(
                json.dumps(nfam, indent=1))
            rows.append({"id": b["id"], "size": len(b["members"]),
                         "tiers": tiers,
                         "first_member": b["members"][0].get("path", ""),
                         "authored": False, "source": source,
                         "library_matches": nfam["library_matches"]})
        # the old file goes — unless a new family reuses its id (same
        # membership, only the disallowed edges dropped), in which case
        # the file on disk already IS the new family
        if fid not in {b["id"] for b in built}:
            try:
                p.unlink()
            except OSError:
                pass
        _replace_index_row(idx, fid, rows)
        reformed += 1
        created += len(built)
        unclaimed += len(members) - sum(len(b["members"]) for b in built)
    return {"reformed": reformed, "reformed_created": created,
            "reformed_unclaimed": unclaimed, "reformed_dead": dead,
            "reformed_skipped_protected": skipped_protected}


# ------------------------------------------------- existing-family matching

def _abs_of(m: dict, dupe_root: Path) -> str:
    rel = str(m.get("abs_path") or m.get("path", "")).replace("\\", "/")
    if not rel:
        return ""
    p = Path(rel)
    return str(p.resolve()) if p.is_absolute() else str((dupe_root / rel.lstrip("/")).resolve())


def _hex_int(v) -> int | None:
    try:
        return int(str(v), 16)
    except (TypeError, ValueError):
        return None


def load_existing_members(families_dir: Path, dupe_root: Path) -> list[dict]:
    """Hashes of every existing family member, for new-file matching. Proposal
    families (``proposed_merge``) are excluded: a pending proposal is not an
    established family to propose merging into. Members without parseable
    64-bit hashes are skipped (cannot be compared)."""
    out = []
    if not families_dir.is_dir():
        return out
    for p in sorted(families_dir.glob("fam-*.json")):
        try:
            fam = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if fam.get("proposed_merge"):
            continue
        for m in fam.get("members", []):
            dh, ph = _hex_int(m.get("dhash")), _hex_int(m.get("phash"))
            if dh is None or ph is None:
                continue
            out.append({"fid": fam.get("id", p.stem), "dhash": dh, "phash": ph,
                        "path": m.get("path", ""), "abs": _abs_of(m, dupe_root)})
    return out


def match_existing(pool: list[dict], existing: list[dict],
                   *, chunk: int = CH) -> list[dict[str, dict]]:
    """Per pool item: {family_id: {distance, member}} of its best match in
    each existing family under the primary T1/T2/exact predicate or dhash<=6
    (the supplementary channels that exist for existing members — style
    needs a coarse signature the family JSONs don't carry; deviation D4)."""
    res: list[dict[str, dict]] = [dict() for _ in pool]
    if not pool or not existing:
        return res
    ed = np.array([e["dhash"] for e in existing], dtype=np.uint64)
    ep = np.array([e["phash"] for e in existing], dtype=np.uint64)
    pdh = np.array([it["dhash"] for it in pool], dtype=np.uint64)
    pph = np.array([it["phash"] for it in pool], dtype=np.uint64)
    for i0 in range(0, len(pool), chunk):
        i1 = min(len(pool), i0 + chunk)
        dd = _popcount(pdh[i0:i1, None] ^ ed[None, :])
        pd = _popcount(pph[i0:i1, None] ^ ep[None, :])
        exact = (dd == 0) & (pd == 0)
        t1 = (dd <= ds.T1_DHASH) & (pd <= ds.T1_PHASH_MAX)
        t2 = (pd <= ds.T2_MIN) & (dd <= ds.T2_DHASH_MAX)
        hit = exact | t1 | t2 | (dd <= DHASH_TOL)
        for a, b in zip(*np.nonzero(hit)):
            e = existing[int(b)]
            d = int(dd[a, b])
            cur = res[i0 + int(a)].get(e["fid"])
            if cur is None or d < cur["distance"]:
                res[i0 + int(a)][e["fid"]] = {
                    "distance": d, "member": e["path"], "abs": e["abs"]}
    return res


# ------------------------------------------------------------- index I/O

def _read_index(dupe_data: Path) -> dict:
    try:
        return json.loads((dupe_data / "index.json").read_text())
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "generated": "", "families": [], "stats": {}}


def _write_index(dupe_data: Path, idx: dict):
    idx["generated"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    p = dupe_data / "index.json"
    # unique tmp name (#70): a fixed ".json.tmp" collides across
    # concurrent writers and can rename a half-written index
    tmp = p.with_name(
        f"{p.name}.tmp-{os.getpid()}-{time.time_ns()}")
    tmp.write_text(json.dumps(idx, indent=1))
    tmp.replace(p)                                    # atomic


def _family_id(abs_paths) -> str:
    return "fam-" + hashlib.sha256("|".join(sorted(abs_paths)).encode()).hexdigest()[:12]


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# ------------------------------------------- deletion reconciliation (#66)
# Phase A (2026-12-11): deletion is an event — every relation that
# referenced the file reconciles. The incremental scan never rewrites
# existing families, so a family whose files were deleted after indexing
# sat unresolved forever (thumb-less Exact-tier cards). This sweep runs
# before a scan and immediately after an explicit in-app delete
# (router-wired both times) over the index rows:
#
#   * ghost      — unresolved family, every member deleted (not on disk,
#                  not in the Library): family file + index row removed;
#                  the caller appends a ledger tombstone. Members are
#                  unclaimed, so a re-created file re-pools as fresh.
#   * dissolved  — pruning left <2 live members (or no surviving edges),
#                  or every member was promoted into the Library: file +
#                  row removed, caller logs a dissolve entry with NO
#                  members map, so survivors are not ledger-barred and
#                  re-pool in the scan that follows.
#   * pruned     — some members dead, >=2 live with evidence intact:
#                  dead members dropped in place (same family id, so
#                  verdicts/deferrals/proposal links survive), edges
#                  remapped, tiers + library_matches recomputed.
#
# Absence semantics (Alexander, 2026-12-11): NO placeholders and NO
# revival — a tombstoned/dissolved family never comes back; a returned
# file re-pools as fresh (unless a prior odds/rejected verdict bars
# that member — barring is about the ruling and survives). But
# scan-discovered absence only reconciles when the member's containing
# root is itself present and readable: an unmounted drive/share must
# never mass-tombstone. A family with any member under an absent root
# is skipped whole. Accepted residual risk: a scan catching a folder
# mid-move (root present, files momentarily absent) will tombstone;
# returned files re-pool fresh and get re-judged.
#
# Invariants: resolved families are never touched (a verdict stands as
# history even if its files later vanish; death-row dismissal stays an
# operator action). Born-singleton families (proposal / ambiguity) are
# not dissolved by the under-2 rule — only families PRUNED below 2.
# Library members count as non-live but non-deleted (mirrors the
# router's ghost states): all-library dissolves, never ghosts.
# Deterministic: same disk state -> same action set (sorted iteration,
# existence-checked per member, stats deduped across families). This
# module still never reads the ledger: state_by_id / library_paths /
# known_roots arrive as plain data; ledger appends are the caller's.

def _prune_members(members: list[dict], edges: list[dict],
                   keep: set[int]) -> tuple[list[dict], list[dict]]:
    """Drop members not in ``keep`` (indexes), remapping edges. Handles
    both edge dialects: positional int a/b (this engine) and path-keyed
    a/b (older dupelib trees)."""
    pos = {old: new for new, old in enumerate(sorted(keep))}
    kept = [members[i] for i in sorted(keep)]
    kept_paths = {str(m.get("path", "")).replace("\\", "/") for m in kept}
    new_edges = []
    for e in edges or []:
        a, b = e.get("a"), e.get("b")
        if isinstance(a, int) and isinstance(b, int):
            if a in pos and b in pos:
                new_edges.append({**e, "a": pos[a], "b": pos[b]})
        elif isinstance(a, str) and isinstance(b, str):
            if (a.replace("\\", "/") in kept_paths
                    and b.replace("\\", "/") in kept_paths):
                new_edges.append(e)
    return kept, new_edges


def reconcile_existing(dupe_root: Path, dupe_data: Path, idx: dict, *,
                       state_by_id: dict[str, str],
                       library_paths=frozenset(),
                       known_roots=()) -> dict:
    """Deletion sweep over existing families (see block above).

    ``known_roots``: member-root / bank-root paths; a member's absence
    is trustworthy only under a present+readable containing root
    (members under no known root fall back to parent-dir presence).
    Mutates family files + ``idx`` (written back when changed).
    Returns {actions, dead_members, counts...}; actions carry
    kind/family for the caller's ledger appends, dead_members carries
    {root, path} for fingerprint-cache pruning."""
    families_dir = dupe_data / "families"
    rows = idx.get("families", [])
    row_by_id = {r["id"]: r for r in rows if r.get("id")}
    roots = [Path(r).resolve() for r in known_roots] or [dupe_root.resolve()]
    present = {str(r) for r in roots
               if r.is_dir() and os.access(r, os.R_OK)}
    exists: dict[str, bool] = {}

    def on_disk(m: dict) -> bool:
        ap = _abs_of(m, dupe_root)
        if not ap:
            return False
        if ap not in exists:
            exists[ap] = Path(ap).is_file()
        return exists[ap]

    def absence_trustworthy(m: dict) -> bool:
        """False when the member's containing root is absent/unreadable
        (drive offline) — absence then proves nothing."""
        ap = _abs_of(m, dupe_root)
        if not ap:
            return True               # no path at all: dead by construction
        p = Path(ap)
        containing = [r for r in roots if r == p or r in p.parents]
        if containing:
            longest = max(containing, key=lambda r: len(str(r)))
            return str(longest) in present
        return p.parent.is_dir()

    actions: list[dict] = []
    dead_members: list[dict] = []
    removed: set[str] = set()
    row_updates: dict[str, dict] = {}
    skipped_root_absent = 0
    # unresolved survivors carrying references that may dangle
    referencing: dict[str, dict] = {}

    def note_dead(members):
        for m in members:
            dead_members.append({"root": m.get("root"),
                                 "path": str(m.get("path", ""))})

    def remove_family(fid: str):
        removed.add(fid)
        try:
            (families_dir / f"{fid}.json").unlink()
        except OSError:
            pass

    for fid in sorted(row_by_id):
        if state_by_id.get(fid, "unresolved") == "resolved":
            continue                      # verdict stands; history
        try:
            fam = json.loads((families_dir / f"{fid}.json").read_text())
            if not isinstance(fam, dict):
                raise ValueError("family not an object")
        except (OSError, json.JSONDecodeError, ValueError):
            removed.add(fid)              # row without a family file
            actions.append({"family": fid, "kind": "ghost", "members": []})
            continue
        members = [m for m in fam.get("members", []) if isinstance(m, dict)]
        disk_idx, lib_idx, dead_idx = set(), set(), set()
        for i, m in enumerate(members):
            stored = str(m.get("path", "")).replace("\\", "/")
            if on_disk(m):
                disk_idx.add(i)
            elif stored in library_paths:
                lib_idx.add(i)
            else:
                dead_idx.add(i)
        non_disk = lib_idx | dead_idx
        if non_disk and any(not absence_trustworthy(members[i])
                            for i in non_disk):
            skipped_root_absent += 1      # drive offline: prove nothing
            continue
        if not disk_idx and not lib_idx:
            note_dead(members)
            remove_family(fid)
            actions.append({"family": fid, "kind": "ghost",
                            "members": [str(m.get("path", ""))
                                        for m in members]})
            continue
        if not disk_idx:
            note_dead([members[i] for i in sorted(non_disk)])
            remove_family(fid)
            actions.append({"family": fid, "kind": "dissolved",
                            "reason": "promoted-to-library",
                            "survivors": []})
            continue
        if not non_disk:
            if fam.get("proposed_merge") or fam.get("related"):
                referencing[fid] = fam
            continue                      # untouched: files still exist
        # some members gone, at least one live
        edges = fam.get("edges") or []
        kept, kept_edges = _prune_members(members, edges, disk_idx)
        dissolve = None
        if len(disk_idx) < 2 and len(members) >= 2:
            dissolve = "under-2-live"
        elif len(disk_idx) >= 2 and edges and not kept_edges \
                and not fam.get("proposed_merge"):
            dissolve = "no-surviving-edges"
        if dissolve:
            note_dead([members[i] for i in sorted(non_disk)])
            remove_family(fid)
            actions.append({
                "family": fid, "kind": "dissolved", "reason": dissolve,
                "survivors": [str(m.get("path", "")) for m in kept]})
            continue
        # prune in place: same id, evidence intact
        note_dead([members[i] for i in sorted(non_disk)])
        tiers = (sorted({e["tier"] for e in kept_edges if e.get("tier")})
                 if edges else fam.get("tiers", []))
        fam["members"] = kept
        fam["edges"] = kept_edges
        fam["tiers"] = tiers
        fam["library_matches"] = sum(
            1 for m in kept if m.get("library_match"))
        fam["pruned_members"] = list(fam.get("pruned_members") or []) + [
            str(members[i].get("path", "")) for i in sorted(non_disk)]
        (families_dir / f"{fid}.json").write_text(json.dumps(fam, indent=1))
        row_updates[fid] = {
            "size": len(kept), "tiers": tiers,
            "first_member": kept[0].get("path", "") if kept else "",
            "library_matches": fam["library_matches"]}
        actions.append({"family": fid, "kind": "pruned",
                        "dropped": len(non_disk)})
        if fam.get("proposed_merge") or fam.get("related"):
            referencing[fid] = fam

    # relational sweep: references into removed families dangle no more
    dangling = 0
    for fid in sorted(referencing):
        if fid in removed:
            continue
        fam = referencing[fid]
        changed = False
        pm = fam.get("proposed_merge")
        if isinstance(pm, dict) and pm.get("family_id") in removed:
            del fam["proposed_merge"]
            row_updates.setdefault(fid, {})["proposed_merge"] = None
            changed = True
        rel = fam.get("related")
        if isinstance(rel, list):
            kept_rel = [r for r in rel if not (
                isinstance(r, dict) and r.get("related_family") in removed)]
            if len(kept_rel) != len(rel):
                if kept_rel:
                    fam["related"] = kept_rel
                else:
                    fam.pop("related", None)
                changed = True
        if changed:
            dangling += 1
            (families_dir / f"{fid}.json").write_text(
                json.dumps(fam, indent=1))

    if removed or row_updates:
        new_rows = []
        for r in rows:
            if r.get("id") in removed:
                continue
            if r.get("id") in row_updates:
                r = {**r, **row_updates[r["id"]]}
                if r.get("proposed_merge") is None:
                    r.pop("proposed_merge", None)
            new_rows.append(r)
        idx["families"] = new_rows
        _write_index(dupe_data, idx)

    counts = {k: sum(1 for a in actions if a["kind"] == k)
              for k in ("ghost", "dissolved", "pruned")}
    return {"actions": actions, "dead_members": dead_members,
            "dangling_stripped": dangling,
            "skipped_root_absent": skipped_root_absent, **counts}


# ------------------------------------------------------------- the scan

def scan_incremental(roots: list[dict], dupe_root: Path, dupe_data: Path,
                     skip_paths=frozenset(), *,
                     exclude_dirs: set[str] = frozenset({".dupes"}),
                     protected_ids=frozenset(), rebuild: bool = False,
                     progress=None) -> dict:
    """Incremental v2 pass. roots: [{label, root, exclude_dirs?}].

    Only files NOT claimed by any existing family (any source) and not in
    ``skip_paths`` (caller-supplied, e.g. ledger-referenced paths) are
    scanned. Existing family files and index rows are never modified; new
    rows are appended under source ``cluster-engine-v2``. Idempotent.

    rebuild=True (CLI only) first discards this engine's OWN families except
    ``protected_ids`` (the caller's resolved/committed ids), then scans.
    """
    t0 = time.time()
    families_dir = dupe_data / "families"
    families_dir.mkdir(parents=True, exist_ok=True)
    idx = _read_index(dupe_data)
    dropped = 0
    reform = {"reformed": 0, "reformed_created": 0, "reformed_unclaimed": 0,
              "reformed_dead": 0, "reformed_skipped_protected": 0}
    if rebuild:
        keep, drop_ids = [], set()
        for f in idx.get("families", []):
            if f.get("source") == SOURCE_V2 and f["id"] not in protected_ids:
                drop_ids.add(f["id"])
            else:
                keep.append(f)
        for fid in drop_ids:
            try:
                (families_dir / f"{fid}.json").unlink()
            except OSError:
                pass
        idx["families"] = keep
        dropped = len(drop_ids)
        # Change 1: re-form any-source families whose edges contain a
        # disallowed tier, BEFORE pool collection — split families claim
        # their members before the pool is computed. Resolved families
        # are protected (past reviews are never rewritten).
        reform = reform_families(families_dir, dupe_root, idx,
                                 protected_ids=protected_ids)

    def step(phase, done, total, label=""):
        if progress:
            progress({"phase": phase, "done": done, "total": total, "label": label})

    claimed = ds.family_member_paths(families_dir, dupe_root) | set(skip_paths)
    store = StoreV2(dupe_data / "cache.db")
    pool: list[dict] = []
    per_root: dict[str, dict] = {}
    try:
        for spec in roots:
            label, root = spec["label"], Path(spec["root"])
            excl = set(spec.get("exclude_dirs", set())) | set(exclude_dirs)
            files = ds.collect_images(root, excl) if root.is_dir() else []
            hashed = resumed = excluded = 0
            for i, f in enumerate(files):
                step(f"hash:{label}", i, len(files), label)
                absr = str(f.resolve())
                if absr in claimed:
                    excluded += 1
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                rel = f.relative_to(root).as_posix() if f.is_relative_to(root) else str(f)
                key = f"{label}:{rel}"
                h = store.get(key, st.st_size, int(st.st_mtime))
                if h:
                    resumed += 1
                else:
                    try:
                        h = hash_file_v2(f)
                    except Exception as e:
                        log.warning("unhashable %s: %s", f, e)
                        continue
                    store.put(key, st.st_size, int(st.st_mtime), h)
                    hashed += 1
                # dimensions for the aspect gate (Change 2): fresh hashes
                # carry them; a cache hit needs a header-only read — no
                # cache invalidation, no SCHEMA_VERSION bump
                if h.get("width") and h.get("height"):
                    w, hgt = h["width"], h["height"]
                else:
                    _dims = image_dimensions(f)
                    w, hgt = _dims if _dims else (None, None)
                pool.append({**h, "width": w, "height": hgt,
                             "size": st.st_size, "mtime": int(st.st_mtime),
                             "abs": absr, "rel": rel, "root_label": label,
                             "jailed": label == "dupe"})
            per_root[label] = {"files": len(files), "hashed": hashed,
                               "resumed": resumed, "excluded": excluded}
            store.commit()
    finally:
        store.close()

    pool.sort(key=lambda it: it["abs"])               # deterministic order
    n = len(pool)
    cluster_edges, cands, attach_cands = _compute_edges_all(
        [it["dhash"] for it in pool], [it["phash"] for it in pool],
        [int(it["phash63"]) for it in pool],
        np.array([it["coarse"] for it in pool], dtype=np.float32)
        if n else np.zeros((0, COARSE_DIM), np.float32),
        dims=[(it.get("width"), it.get("height")) for it in pool])
    pairs = greedy_pairs(cands)
    # Stored edges define family membership (Bugs 1+2, 2026-11-24). The old
    # code formed membership from union-find over ALL cluster_edges while
    # the family JSON's edges were only the greedy pairs — the two disagreed:
    # a member admitted by union-find but not by greedy pairing had zero
    # stored edges (379 of them in fam-ef12d5c7fca1), and one union-find
    # component could swallow hundreds of disjoint pairs into a mega-family.
    # Families are now the connected components of the STORED edges (see
    # stored_family_units). A pool member in no stored edge forms no family:
    # it stays unclaimed and is re-pooled on the next scan — EXCEPT
    # singletons that match an existing family, which still become proposal
    # / ambiguity families exactly as before. No silent carry-along rule:
    # membership requires a stored edge. Since 2026-12-11 that stored edge
    # may also be an attachment leaf edge: a chain loser rescued onto the
    # pair it plainly belongs to, under the stricter ATTACH_* bound, one
    # pass, no chaining through leaves, component size capped.
    stored_edges, components = stored_family_units(
        cluster_edges, cands, n, attach_cands)
    edged = {i for e in stored_edges for i in (e["a"], e["b"])}
    matches = match_existing(pool, load_existing_members(families_dir, dupe_root))

    # proposals for singletons that match exactly one existing family
    units = [list(g) for g in components] + \
        [[i] for i in range(n) if i not in edged]
    existing_ids = {f["id"] for f in idx.get("families", [])}
    new_rows, n_fam, n_prop, dead_members = [], 0, 0, 0
    for g in units:
        fams: dict[str, dict] = {}
        for i in g:
            for fid, m in matches[i].items():
                if fid not in fams or m["distance"] < fams[fid]["distance"]:
                    fams[fid] = {**m, "new": pool[i]}
        proposal = None
        if len(fams) == 1:                            # ambiguity rule: >1 => none
            fid, m = next(iter(fams.items()))
            proposal = {"family_id": fid, "matched_member": m["member"],
                        "distance": m["distance"],
                        "new_member": (m["new"]["rel"] if m["new"]["jailed"]
                                       else m["new"]["abs"])}
        if len(g) == 1 and not fams:
            continue                                   # lone, unmatched: no family
        # lone file matching >1 existing family (ambiguity rule, §3c.5) falls
        # through as a plain single-member family: no proposal, reviewer sees
        # it in the queue next to all its neighbours.
        members_it = [pool[i] for i in g]
        pos = {i: k for k, i in enumerate(g)}
        edges = [{**e, "a": pos[e["a"]], "b": pos[e["b"]]}
                 for e in stored_edges if e["a"] in pos and e["b"] in pos]
        members = [{
            "path": m["rel"] if m["jailed"] else m["abs"], "abs_path": m["abs"],
            "size": m["size"], "mtime": m["mtime"],
            "dhash": ds.hex64(m["dhash"]), "phash": ds.hex64(m["phash"]),
            "phash63": ds.hex64(int(m["phash63"])), "root": m["root_label"],
            "width": m.get("width"), "height": m.get("height"),
        } for m in members_it]
        # Change 4: dead paths never reach a family file. Pool members
        # exist by construction, so this bites on proposal/merge paths
        # that pull members from existing families — but it runs here
        # for every write, so no write path can skip it.
        members, edges, n_dead = _drop_dead_members(members, edges, dupe_root)
        dead_members += n_dead
        if len(g) >= 2 and (len(members) < 2 or not edges):
            continue           # pruning dissolved the family; survivors re-pool
        if len(g) == 1 and not members:
            continue           # its only member is gone
        # tiers derive from the STORED edges only (Bugs 1+2): a cluster edge
        # that lost the greedy race is not family evidence.
        tiers = sorted({e["tier"] for e in edges})
        if not tiers:                                  # single-member families
            tiers = [TIER_REGIONAL]
        fid_new = _family_id(m["abs_path"] for m in members)
        if fid_new in existing_ids or (families_dir / f"{fid_new}.json").exists():
            continue                                   # never rewrite
        fam = {"format": "dupe-analyzer.family", "version": 1, "id": fid_new,
               "created": _now(), "root": str(dupe_root), "authored": False,
               "source": SOURCE_V2, "engine_schema": SCHEMA_VERSION,
               "library_matches": 0, "tiers": tiers, "members": members,
               "edges": edges}
        row = {"id": fid_new, "size": len(members), "tiers": tiers,
               "first_member": members[0]["path"], "authored": False,
               "source": SOURCE_V2, "library_matches": 0}
        if proposal:
            fam["proposed_merge"] = proposal
            row["proposed_merge"] = {"family_id": proposal["family_id"],
                                     "distance": proposal["distance"]}
            n_prop += 1
        (families_dir / f"{fid_new}.json").write_text(json.dumps(fam, indent=1))
        new_rows.append(row)
        existing_ids.add(fid_new)
        n_fam += 1
    step("write", n_fam, n_fam)
    if new_rows or dropped or reform["reformed"]:
        idx["families"] = idx.get("families", []) + new_rows
        _write_index(dupe_data, idx)
    return {"per_root": per_root, "pool": n, "families": n_fam,
            "proposals": n_prop, "pairs": len(pairs),
            "exact_edges": sum(1 for e in stored_edges
                               if e["mode"] == "exact"),
            "attachments": sum(1 for e in stored_edges
                               if e.get("attached")),
            "rebuild_dropped": dropped,
            "reformed": reform["reformed"],
            "reformed_created": reform["reformed_created"],
            "reformed_unclaimed": reform["reformed_unclaimed"],
            "reformed_dead": reform["reformed_dead"],
            "reformed_skipped_protected": reform["reformed_skipped_protected"],
            "dead_members": dead_members + reform["reformed_dead"],
            "seconds": round(time.time() - t0, 1)}


# ------------------------------------------------ proposal merge (§3c.3)

def _separate_internal_edges(members: list[dict],
                             edges: list[dict]) -> list[dict] | None:
    """Internal evidence for a separate ruling's staging members.

    Proposal formation lumps a whole stored-edge component into the
    staging family, so 2+ staging members normally arrive WITH their
    internal edges — but the old separate materialisation dropped
    them (edges=[], synthetic regional tier), losing the verified
    match Alexander was looking at. Keep surviving stored edges; if
    they don't connect every member, verify the missing links from
    the stored hashes (dhash <= DHASH_TOL or phash63 <= PHASH63_TOL,
    the engine's own hash channels) and synthesise those edges.
    Returns the edge list, or None when 2+ members have no credible
    internal match — the caller must not fake a family out of them.
    A single member needs no edge (the established singleton shape).
    """
    if len(members) < 2:
        return []
    edges = [dict(e) for e in edges
             if isinstance(e.get("a"), int) and isinstance(e.get("b"), int)
             and 0 <= e["a"] < len(members) and 0 <= e["b"] < len(members)
             and e["a"] != e["b"]]
    have = {(min(e["a"], e["b"]), max(e["a"], e["b"])) for e in edges}
    for i in range(len(members)):
        for j in range(i + 1, len(members)):
            if (i, j) in have:
                continue
            di, dj = _hex_int(members[i].get("dhash")), _hex_int(members[j].get("dhash"))
            pi, pj = _hex_int(members[i].get("phash63")), _hex_int(members[j].get("phash63"))
            dd = (di ^ dj).bit_count() if di is not None and dj is not None else None
            pd = (pi ^ pj).bit_count() if pi is not None and pj is not None else None
            if (dd is not None and dd <= DHASH_TOL) or \
                    (pd is not None and pd <= PHASH63_TOL):
                edges.append({"a": i, "b": j, "tier": TIER_REGIONAL,
                              "mode": "separate-verify",
                              "distance": dd if dd is not None else pd})
    # connectivity: every member must reach every other via evidence
    parent = list(range(len(members)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in edges:
        ra, rb = find(e["a"]), find(e["b"])
        if ra != rb:
            parent[ra] = rb
    if len({find(i) for i in range(len(members))}) != 1:
        return None
    return edges


# ------------------------------------------- merge materialisation (#70)
# The merged family's id is a hash of its member set, so existence of
# that id is NOT a stable idempotency check: reconcile prunes a dead
# member from the merged family in place (same id), the target or
# proposal drifts, and the union recomputed on the next scan hashes
# to a fresh id — minting a duplicate merged family every scan (the
# re-mint ladder). Provenance is the stable key instead: the merged
# family file records merged_from {proposal, family}, and its index
# row now carries the same. apply_decisions looks the materialised
# family up by provenance (index row, then exact id, then one lazy
# scan of the family files for legacy rows) before it mints.
# Duplicate ladder copies already on disk are never deleted here —
# that stays an operator cleanup.

def _index_row_from_family(fid: str, fam: dict,
                           merged_from: dict | None = None) -> dict:
    members = fam.get("members", [])
    if not isinstance(members, list):
        members = []
    tiers = fam.get("tiers", [])
    first = members[0] if members and isinstance(members[0], dict) else {}
    row = {"id": fid, "size": len(members),
           "tiers": list(tiers) if isinstance(tiers, list) else [],
           "first_member": first.get("path", ""),
           "authored": bool(fam.get("authored", False)),
           "source": fam.get("source", SOURCE_V2),
           "library_matches": fam.get(
               "library_matches",
               sum(1 for m in members
                   if isinstance(m, dict) and m.get("library_match")))}
    mf = merged_from if merged_from is not None else fam.get("merged_from")
    if mf:
        row["merged_from"] = mf
    return row


def _ensure_merged_index_row(idx: dict, fid: str, fam: dict,
                             merged_from: dict) -> bool:
    """Repair/backfill fid's index row so it carries merged_from:
    append a row built from the family when absent, set merged_from
    in place when missing/stale. Returns True when idx changed."""
    for row in idx.get("families", []):
        if row.get("id") == fid:
            if row.get("merged_from") != merged_from:
                row["merged_from"] = merged_from
                return True
            return False
    idx.setdefault("families", []).append(
        _index_row_from_family(fid, fam, merged_from))
    return True


def _scan_cache_add(cache: dict, fid: str, fam: dict, dupe_root: Path):
    """Insert/refresh one family in the merged-candidate scan cache."""
    members = fam.get("members", [])
    if not isinstance(members, list):
        members = []
    abs_set = frozenset(
        a for a in (_abs_of(m, dupe_root) for m in members
                    if isinstance(m, dict)) if a)
    cache["info"][fid] = {"id": fid, "size": len(members), "fam": fam}
    if abs_set and fid not in cache["by_members"].setdefault(abs_set, []):
        cache["by_members"][abs_set].append(fid)
    mf = fam.get("merged_from")
    if isinstance(mf, dict) and mf.get("proposal"):
        ids = cache["by_proposal"].setdefault(mf["proposal"], [])
        if fid not in ids:
            ids.append(fid)


def _scan_merged_candidates(families_dir: Path, dupe_root: Path) -> dict:
    """One full scan of the family files, for legacy merged families
    minted before index rows carried merged_from: candidates keyed by
    merged_from.proposal and by exact absolute member set. Sorted
    glob (determinism), unreadable files skipped, pending proposals
    are not materialised families and never candidates."""
    cache: dict = {"by_proposal": {}, "by_members": {}, "info": {}}
    if not families_dir.is_dir():
        return cache
    for p in sorted(families_dir.glob("fam-*.json")):
        try:
            fam = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(fam, dict) or fam.get("proposed_merge"):
            continue
        _scan_cache_add(cache, p.stem, fam, dupe_root)
    return cache


def apply_decisions(dupe_root: Path, dupe_data: Path, decisions: dict[str, str]) -> dict:
    """Materialise ruled proposals. decisions: {proposal_family_id: action}
    supplied by the caller from the ledger (this module never reads it).
    Only action "merge" materialises the merged family (see above).
    Action "separate" materialises the SEPARATE outcome IN PLACE
    (2026-12-12; the 2026-12-09 new-family mint collided with the
    deterministic proposal id and never fired on real proposals):
    the staging family keeps its id, loses the proposed_merge
    annotation (file + index row), and keeps/verifies its internal
    edges — an ordinary, resolved family of its own. Staging members
    with no credible internal match are NOT faked into a family:
    they land in ``separate_blocked`` with the reason. Idempotent:
    an already-materialised family reports itself separated. Merge is
    idempotent by provenance, not by membership hash (#70, see the
    merge-materialisation note above): an already-materialised merged
    family reports itself in ``merged_map`` and is never re-minted,
    however far membership has drifted since it landed. ``merged``
    lists only families minted by this call.

    Returns, additively: ``merged_map`` {proposal_id: merged_family_id} and
    ``separated_map`` {proposal_id: new_family_id} so callers can report
    exactly what a specific ruling produced.
    """
    families_dir = dupe_data / "families"
    done, skipped = [], []
    merged_map: dict[str, str] = {}
    separated_map: dict[str, str] = {}
    separate_blocked: dict[str, str] = {}
    dead_dropped = 0
    idx = None
    idx_dirty = False
    scan_cache = None                  # lazy, one per call (#70)
    for pid, action in decisions.items():
        if action == "separate":
            # Materialise IN PLACE (2026-12-12): the staging family
            # becomes an ordinary family under its OWN id — annotation
            # stripped from file + index row, internal edges kept.
            # The old code minted a new family id from the staging
            # members' paths, which is exactly how the proposal id
            # was minted at formation, so fid == pid and every real
            # separate ruling skipped itself ("already exists") —
            # only hand-made fixture ids ever materialised. The
            # ledger kept verdict already sits on this id, so the
            # family is resolved the moment the annotation goes.
            try:
                prop = json.loads((families_dir / f"{pid}.json").read_text())
                pmem = prop["members"]
                if not pmem:
                    raise KeyError("members")
            except (OSError, json.JSONDecodeError, KeyError):
                skipped.append(pid)
                continue
            if not prop.get("proposed_merge"):
                # already materialised (idempotent re-apply)
                separated_map[pid] = pid
                continue
            target_id = (prop.get("proposed_merge") or {}).get("family_id")
            members = [dict(m) for m in pmem]
            members, edges, n_dead = _drop_dead_members(
                members, list(prop.get("edges", [])), dupe_root)
            dead_dropped += n_dead
            if not members:
                skipped.append(pid)
                continue
            edges = _separate_internal_edges(members, edges)
            if edges is None:
                # No credible internal match: do not fake a family.
                # The annotation stays, the verdict stays in the
                # ledger, and the caller reports the reason — the
                # staging members need individual rulings (Odds /
                # Reject), not a keep-together family.
                separate_blocked[pid] = (
                    "staging members have no verified internal match "
                    "— not materialized as a family; rule them "
                    "individually (Odds/Reject)")
                skipped.append(pid)
                continue
            tiers = sorted({e["tier"] for e in edges if e.get("tier")})
            if not tiers:                  # single-member family
                tiers = [TIER_REGIONAL]
            fam = {**prop, "id": pid, "source": SOURCE_V2,
                   "tiers": tiers, "members": members, "edges": edges,
                   "library_matches": sum(
                       1 for m in members if m.get("library_match")),
                   # declined pairing, recorded on the family: this
                   # staging set was proposed into target_id and
                   # Alexander ruled keep-together instead. Re-proposal
                   # needs no new mechanism — kept members are
                   # ledger-barred from re-pooling and claimed by
                   # this family file (pinned by tests).
                   "separated_from": target_id}
            fam.pop("proposed_merge", None)
            (families_dir / f"{pid}.json").write_text(
                json.dumps(fam, indent=1))
            if idx is None:
                idx = _read_index(dupe_data)
            row = {"id": pid, "size": len(members), "tiers": tiers,
                   "first_member": members[0].get("path", ""),
                   "authored": False, "source": SOURCE_V2,
                   "library_matches": fam["library_matches"]}
            _replace_index_row(idx, pid, [row])
            idx_dirty = True
            separated_map[pid] = pid
            continue
        if action != "merge":
            continue
        try:
            prop = json.loads((families_dir / f"{pid}.json").read_text())
            pm = prop["proposed_merge"]
            target = json.loads((families_dir / f"{pm['family_id']}.json").read_text())
        except (OSError, json.JSONDecodeError, KeyError):
            skipped.append(pid)
            continue
        tm, pmem = target.get("members", []), prop.get("members", [])
        merged = tm + pmem
        edges = list(target.get("edges", []))
        off = len(tm)
        edges += [{**e, "a": e["a"] + off, "b": e["b"] + off}
                  for e in prop.get("edges", [])
                  if isinstance(e.get("a"), int) and isinstance(e.get("b"), int)]
        # Change 4: a dead member in either side never reaches the merged
        # family file; edges remap and the proposal edge (below) is found
        # by path in the SURVIVING members, so a dead matched member
        # simply means no proposal edge.
        merged, edges, n_dead = _drop_dead_members(merged, edges, dupe_root)
        dead_dropped += n_dead
        mi = next((k for k, m in enumerate(merged)
                   if m.get("path") == pm.get("matched_member")), None)
        pj = next((k for k, m in enumerate(merged)
                   if pmem and m.get("path") == pmem[0].get("path")), None)
        if mi is not None and pj is not None and pj != mi:
            edges.append({"a": mi, "b": pj, "tier": TIER_REGIONAL,
                          "mode": "proposal", "distance": pm.get("distance")})
        abs_paths = [_abs_of(m, dupe_root) for m in merged]
        fid = _family_id(abs_paths)
        target_id = pm["family_id"]
        merged_from = {"proposal": pid, "family": target_id}
        tiers = sorted(set(target.get("tiers", [])) | set(prop.get("tiers", [])))

        def _mint_family(new_id: str) -> dict:
            fam = {"format": "dupe-analyzer.family", "version": 1,
                   "id": new_id, "created": _now(), "root": str(dupe_root),
                   "authored": False, "source": SOURCE_V2,
                   "engine_schema": SCHEMA_VERSION,
                   "library_matches": sum(
                       1 for m in merged if m.get("library_match")),
                   "tiers": tiers, "members": merged, "edges": edges,
                   "merged_from": merged_from}
            (families_dir / f"{new_id}.json").write_text(
                json.dumps(fam, indent=1))
            return fam

        # Already-materialised check by provenance (#70), before any
        # mint — and before the <2/no-edges skip, so a merged family
        # that already landed reports success in merged_map even if
        # the union recomputed today has degraded past minting.
        # Membership-only evidence (b, exact-set in c) still requires
        # a >=2 union: a lone surviving member matching some family
        # is not a merged family. Proposal/target retirement is
        # untouched either way; idempotency makes the re-fire harmless.
        if idx is None:
            idx = _read_index(dupe_data)
        # (a) an index row already carries this proposal's merged_from
        rows = [r for r in idx.get("families", [])
                if isinstance(r.get("merged_from"), dict)
                and r["merged_from"].get("proposal") == pid
                and r.get("id") and r["id"] not in (pid, target_id)]
        if rows:
            def _row_rank(r):
                size = r.get("size")
                return (0 if (families_dir / f"{r['id']}.json").exists()
                        else 1,
                        -(size if isinstance(size, int) else 0), r["id"])
            row = min(rows, key=_row_rank)
            row_id = row["id"]
            if (families_dir / f"{row_id}.json").exists():
                if row.get("merged_from") != merged_from:
                    row["merged_from"] = merged_from
                    idx_dirty = True
                if scan_cache is not None:
                    try:
                        fam = json.loads(
                            (families_dir / f"{row_id}.json").read_text())
                        if isinstance(fam, dict):
                            _scan_cache_add(
                                scan_cache, row_id,
                                {**fam, "merged_from": merged_from},
                                dupe_root)
                    except (OSError, json.JSONDecodeError):
                        pass
                merged_map[pid] = row_id
                continue
            # Row survived, family file did not (crash mid-write):
            # re-mint under the row's id, updating the row in place.
            if len(merged) < 2 or not edges:
                skipped.append(pid)
                continue
            fam = _mint_family(row_id)
            row.update(_index_row_from_family(row_id, fam, merged_from))
            idx_dirty = True
            merged_map[pid] = row_id
            done.append(row_id)
            if scan_cache is not None:
                _scan_cache_add(scan_cache, row_id, fam, dupe_root)
            continue
        # (b) the recomputed membership id's file exists (no drift):
        # that file IS the materialised merged family; backfill its row.
        if (len(merged) >= 2 and fid not in (pid, target_id)
                and (families_dir / f"{fid}.json").exists()):
            try:
                fam = json.loads((families_dir / f"{fid}.json").read_text())
                if not isinstance(fam, dict):
                    raise ValueError("family")
            except (OSError, json.JSONDecodeError, ValueError):
                fam = {"members": merged, "tiers": tiers,
                       "source": SOURCE_V2}
            if _ensure_merged_index_row(idx, fid, fam, merged_from):
                idx_dirty = True
            if scan_cache is not None:
                _scan_cache_add(scan_cache, fid,
                                {**fam, "merged_from": merged_from},
                                dupe_root)
            merged_map[pid] = fid
            continue
        # (c) legacy: one lazy scan of the family files for a merged
        # family whose index row predates merged_from (or never
        # landed), matched by its own merged_from.proposal, or a
        # family holding exactly this union's members. Deterministic
        # best candidate: largest member count, tie-break sorted id.
        # Ladder duplicates already on disk are left for the operator.
        if scan_cache is None:
            scan_cache = _scan_merged_candidates(families_dir, dupe_root)
        cand_ids = set(scan_cache["by_proposal"].get(pid, []))
        if len(merged) >= 2:
            cand_ids |= set(scan_cache["by_members"].get(
                frozenset(abs_paths), []))
        cand_ids -= {pid, target_id}
        if cand_ids:
            best = min(cand_ids,
                       key=lambda i: (-scan_cache["info"][i]["size"], i))
            fam = scan_cache["info"][best]["fam"]
            if _ensure_merged_index_row(idx, best, fam, merged_from):
                idx_dirty = True
            _scan_cache_add(scan_cache, best,
                            {**fam, "merged_from": merged_from}, dupe_root)
            merged_map[pid] = best
            continue
        # (d) genuinely new: mint as before, row carrying merged_from.
        if len(merged) < 2 or not edges:
            skipped.append(pid)
            continue
        fam = _mint_family(fid)
        idx.setdefault("families", []).append(
            _index_row_from_family(fid, fam, merged_from))
        idx_dirty = True
        merged_map[pid] = fid
        done.append(fid)
        _scan_cache_add(scan_cache, fid, fam, dupe_root)
    if idx is not None and idx_dirty:
        _write_index(dupe_data, idx)
    return {"merged": done, "skipped": skipped, "dead_dropped": dead_dropped,
            "merged_map": merged_map, "separated_map": separated_map,
            "separated": list(separated_map.values()),
            "separate_blocked": separate_blocked}
