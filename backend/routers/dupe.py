"""Dupe view router — system-found near-duplicate families (plan §9.1).

Third curation action: dupelib (canonical copy: ~/workspace/dupe-review-v2)
pre-computes near-dupe families under <root>/.dupes/; this router surfaces
them per-family so a human can issue verdicts. PRINCIPLES:
  - verdicts-not-writes: nothing here touches image files except by posting
    rejected members onto the existing Pending Delete manifest (one
    destructive endpoint in the whole app: /api/pending/confirm).
  - path-jailed everything: DUPE_ROOT jail mirrors gallery.jailed, symlink
    and absolute-path escapes included.
  - verdicts live in an append-only JSONL ledger (latest entry per family
    wins); the ledger defaults to the ellieedit data dir, NOT next to the
    families, so the dupelib output tree stays pristine.

DUPE_ROOT is env-overridable (ELLIEEDIT_DUPE_ROOT). Canonical live tree:
  /mnt/shared/_Incoming/DupeReview  (627 families, index 2026-10-03).
"""

import copy
import hashlib
import json
import stat as _stat
import os
import re
import subprocess
import threading
import time
from urllib.parse import quote
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import gallery as _gallery_mod
from .gallery import get_thumbnail
from fastapi.responses import FileResponse

log = __import__("logging").getLogger("ellieedit.dupe")

DUPE_ROOT = Path(os.environ.get(
    "ELLIEEDIT_DUPE_ROOT", "/mnt/shared/_Incoming/DupeReview"))
# Member-root allowlist (2026-10-09h): straggler-scan families link members
# OUTSIDE the dupe root (e.g. /mnt/shared/_DupeGatherer/staging/...). The
# jail accepts absolute paths resolving under any of these realpaths only;
# env override ELLIEEDIT_DUPE_EXTRA_ROOTS (os.pathsep-separated) extends or
# replaces the two defaults. Strict allowlist — everything else is 400.
DUPE_MEMBER_ROOTS: list[Path] = [DUPE_ROOT] + [
    Path(p) for p in os.environ.get(
        "ELLIEEDIT_DUPE_EXTRA_ROOTS",
        os.pathsep.join(["/mnt/shared/_DupeGatherer",
                         "/mnt/shared/_Incoming"]),
    ).split(os.pathsep) if p.strip()]
DUPE_DATA = Path(os.environ.get(
    "ELLIEEDIT_DUPE_DATA", str(DUPE_ROOT / ".dupes")))
# Ledger lives in the ellieedit repo dir (append-only JSONL, latest wins).
LEDGER = Path(os.environ.get(
    "ELLIEEDIT_DUPE_LEDGER",
    str(Path(__file__).resolve().parents[2] / ".dupe-verdicts.jsonl")))
# Canonical dupelib copy used for background scans.
DUPELIB_PATH = os.environ.get(
    "ELLIEEDIT_DUPELIB_PATH", str(Path.home() / "workspace/dupe-review-v2"))

# Suggestion/conflict telemetry (2026-10-08d): append-only JSONL like the
# verdict ledger, gitignored. kind:override-style manual overrides included.
SIGNALS_LOG = Path(os.environ.get(
    "ELLIEEDIT_DUPE_SIGNALS_LOG",
    str(Path(__file__).resolve().parents[2] / ".dupe-signals.jsonl")))
SIGNAL_EVENTS = {"shown", "applied", "dismissed", "override"}

# odds (2026-12-10): "not a duplicate — excluded from this family". An
# odds member never reaches send-pending, never counts as a decision in
# the state math, and never holds the family in review — but it IS an
# explicit disagreement signal for the conflict flag.
VERDICTS = {"kept", "rejected", "melded", "deferred", "odds"}


def _splits_verdict(members: dict) -> bool:
    """True when the latest verdict SPLITS the family's members: the classic
    kept↔rejected split, or (2026-12-10) any odds exclusion beside a real
    decision — "this one shouldn't be here" is a disagreement with the
    hashes that grouped it."""
    vals = set((members or {}).values())
    if "kept" in vals and "rejected" in vals:
        return True
    return "odds" in vals and bool(vals & {"kept", "rejected"})
FAMILY_ID_RE = re.compile(r"^fam-[0-9a-f]{12}$")
PAGE_SIZE = 40
SCAN_LOG = Path("/tmp/ellieedit-dupescan.log")

# ------------------------------------------- death-row rehydration (2026-10-09b)
# The operator's pre-purge confidence sweep: RESOLVED families whose latest
# verdict is MAJORITY-REJECTED re-enter the normal unresolved queue as
# pre-marked UNCOMMITTED drafts (the client applies the historical verdict
# map as the current draft; only his own re-commits ever write the ledger).
# Read-only over the ledger: these endpoints consume history, never append.

DEATH_ROW_TTL = 300.0         # bytes summary cache (an ~11k-stat /mnt walk)
_death_row_cache: tuple[str, list[dict]] | None = None  # (idx:ledger key, rows)


def _death_row_rows(verdicts: dict | None = None,
                    idx: dict | None = None) -> list[dict]:
    """Majority-rejected resolved families, biggest-rejected-first.
    Majority = rejected >= kept and rejected > 0 over the LATEST ledger
    entry only (latest-verdict-wins). Pure ledger+index read — no file
    stats here; bytes are computed lazily by /death-row for the summary."""
    verdicts = verdicts if verdicts is not None else _verdicts()
    fams = (idx or _index())["families"]
    rows = []
    for f in fams:
        v = verdicts.get(f["id"])
        if not v or v.get("death_row_dismissed"):
            continue   # dismissed tombstone retires the row (Task 4)
        kept = rejected = 0
        for val in (v.get("members") or {}).values():
            if val == "kept":
                kept += 1
            elif val == "rejected":
                rejected += 1
        if rejected > 0 and rejected >= kept:
            rows.append({
                "id": f["id"], "size": f.get("size"),
                "tiers": f.get("tiers", []),
                "first_member": f.get("first_member", ""),
                "state": "unresolved", "rehydrated": True,
                "rejected": rejected, "kept": kept,
            })
    rows.sort(key=lambda r: (-r["rejected"], r["id"]))
    return rows


# ---- ghost states (2026-10-09f): members whose files left the dupe roots ----
# Kept files were promoted into the Library; rejected files were purged. A
# family whose members are ALL gone renders as blank thumbs. Resolution uses
# EXISTING signals only — the library index (promoted_from paths) plus
# os.path.exists-equivalent stats on the dupe roots — cached per server
# session; no hashing, no re-walks per render.

_GHOST_TTL = float(os.environ.get("ELLIEEDIT_GHOST_TTL", "60"))
                                   # seconds an exists lookup stays fresh
                                   # (probe env shortens it; /mnt stats are
                                   # the thing this router defends against)
_exists_cache: dict[str, tuple[float, bool]] = {}  # rel path -> (ts, on disk)
# Memory retention (2026-12-06): these three dicts had no eviction —
# one entry per distinct path/family ever seen, kept for the life of
# the process. They are pure accelerators (a miss just re-stats /
# re-checks / re-reads), so each is capped FIFO like the other caches
# (_DIMS, image_metadata._cache): one insert can exceed the cap by at
# most one entry, so a single oldest-first pop on insert is enough.
_EXISTS_CACHE_MAX = 4096
_JAIL_CACHE_MAX = 4096
_PREVIEW_CACHE_MAX = 512  # values hold up to 6 member dicts each
_library_cache: tuple[float, dict] | None = None   # (index mtime, promoted_from -> rec)
_ghost_cache: tuple[str, dict] | None = None       # (index:ledger key, per-family states)


def _il_key() -> str:
    """index:ledger mtime key — the cache key /status, /families and
    /death-row already agree on. Paths included so different roots (test
    tmp dirs) never share a cache entry on matching mtimes."""
    try:
        idx_mt = (DUPE_DATA / "index.json").stat().st_mtime
    except OSError:
        idx_mt = 0.0
    try:
        led_mt = float(LEDGER.stat().st_mtime)
    except OSError:
        led_mt = 0.0
    return f"{DUPE_DATA}:{LEDGER}:{idx_mt}:{led_mt}"


def _library_lookup() -> dict:
    """promoted_from path -> library record, cached on the index mtime.
    Unreadable/absent index -> empty map (everything resolves 'deleted')."""
    global _library_cache
    from .library import index_path, read_index
    ip = index_path()
    try:
        mt = ip.stat().st_mtime
    except OSError:
        mt = -1.0
    ck = f"{ip}:{mt}"          # path in the key: tmp roots must not collide
    if _library_cache and _library_cache[0] == ck:
        return _library_cache[1]
    out: dict[str, dict] = {}
    try:
        for rec in read_index():
            src = (rec.get("promoted_from") or "").replace("\\", "/")
            if src and not rec.get("deleted_soon"):
                out.setdefault(src, rec)
    except Exception as e:            # never let the listing die on the lookup
        log.warning("library index unreadable for ghost resolution: %s", e)
    _library_cache = (ck, out)
    return out


def _member_on_disk(rel: str) -> bool:
    """TTL-cached existence probe (one stat per path per _GHOST_TTL, not per
    render — /mnt stats are the thing this whole router defends against)."""
    now = time.monotonic()
    hit = _exists_cache.get(rel)
    if hit and now - hit[0] < _GHOST_TTL:
        return hit[1]
    try:
        ok = jailed(rel).is_file()
    except HTTPException:
        ok = False
    _exists_cache[rel] = (now, ok)
    if len(_exists_cache) > _EXISTS_CACHE_MAX:
        _exists_cache.pop(next(iter(_exists_cache)))
    return ok


def _member_state(rel: str, verdict: str | None) -> str:
    """'disk' | 'library' | 'deleted' for one member path. Library wins over
    deleted ONLY on an index hit — absence alone never claims a promotion."""
    if _member_on_disk(rel):
        return "disk"
    if rel in _library_lookup():
        return "library"
    return "deleted"


def _death_ghosts(verdicts: dict, idx: dict) -> dict:
    """fid -> {on_disk: n, states: {rel: state}} for every majority-rejected
    family, cached on the index:ledger key (one family-file read + one cached
    stat per member per key — the same cost class /death-row already pays)."""
    global _ghost_cache
    key = _il_key()
    if _ghost_cache and _ghost_cache[0] == key:
        return _ghost_cache[1]
    out: dict[str, dict] = {}
    for r in _death_row_rows(verdicts, idx):
        fid = r["id"]
        try:
            fam = json.loads(_family_path(fid).read_text())
        except (OSError, json.JSONDecodeError, HTTPException):
            continue
        vmap = (verdicts.get(fid, {}).get("members") or {})
        states: dict[str, str] = {}
        on_disk = 0
        for m in fam.get("members", []):
            rel = m["path"].replace("\\", "/")
            st = _member_state(rel, vmap.get(rel))
            states[rel] = st
            if st == "disk":
                on_disk += 1
        out[fid] = {"on_disk": on_disk, "states": states}
    _ghost_cache = (key, out)
    return out

# Slow-storage defenses: the canonical tree lives on /mnt (10-100x slower
# than local disk), so every hot endpoint serves from mtime-keyed caches and
# never walks or stats the tree per request.
_STATUS_TTL = 60.0            # seconds a cached /status payload stays fresh
_FRESHNESS_TTL = 600.0        # seconds between /mnt freshness walks
_status_cache: tuple[float, str, str, dict] | None = None  # (key, ts, freshness, payload)
_freshness_cache: tuple[float, float, str] | None = None    # (idx_mtime, ts, freshness)
_preview_cache: dict[str, tuple[float, list[dict]]] = {}    # fid -> (fam mtime, members)
_jail_cache: dict[str, bool] = {}                           # rel path -> jailed?

router = APIRouter(prefix="/api/dupe", tags=["dupe"])


def _member_roots() -> list[Path]:
    """Absolute-path allowlist for family members: the static
    DUPE_MEMBER_ROOTS plus every gallery bank root (v1.5 — folder scans
    link members from gallery banks, and the review UI must serve them).
    Computed per call so gallery bank config follows monkeypatching."""
    roots = list(DUPE_MEMBER_ROOTS)
    try:
        roots += [b["root"] for b in _gallery_mod.get_banks()]
    except Exception:
        pass
    return roots


def jailed(rel: str) -> Path:
    """Allowlist jail (2026-10-09h): relative paths resolve under DUPE_ROOT
    (as before — no absolute, ~, .., symlink escapes, directories). Absolute
    paths are accepted ONLY if they resolve under one of the member-root
    realpaths — straggler-scan families link members outside the dupe root,
    and v1.5 folder scans link gallery-bank members.
    Symlinks are resolved before the containment check, so a link escaping an
    allowlisted root is rejected. """
    rel = (rel or "").replace("\\", "/")  # family files store windows-ish paths
    if not rel or rel.startswith("~") or ".." in rel.split("/"):
        raise HTTPException(400, "path escapes dupe root")
    if not Path(rel).is_absolute():
        # relative: old behavior — must physically resolve under DUPE_ROOT
        candidate = (DUPE_ROOT / rel.lstrip("/")).resolve()
        roots = [DUPE_ROOT]
    else:
        candidate = Path(rel).resolve()
        roots = [r for r in _member_roots() if r != DUPE_ROOT] + [DUPE_ROOT]
    for r in roots:
        root_real = r.resolve()
        if candidate != root_real and root_real in candidate.parents:
            return candidate
    raise HTTPException(400, "path escapes dupe root")


def _bank_route(bank: dict, root: Path, rel: str, via: str) -> dict:
    return {"kind": "gallery", "bank": bank["id"], "path": rel,
            "dir": rel.rsplit("/", 1)[0] if "/" in rel else "",
            "via": via}


def _member_source(member: dict, p: Path) -> dict:
    """Where a member lives, for the zoom 'back to source folder'
    button (2026-12-11; resolution chain widened same day after the
    button never lit up on Alexander's queue).

    Stored member path forms by family source:
      - in-gallery folder scan: absolute resolved path under the
        scanned bank folder (cluster_engine stores abs for every
        non-"dupe" root), abs_path the same;
      - v2 straggler pass (also labelled "folder scan" on cards —
        source cluster-engine-v2 either way): "dupe" root members
        store dupe-root-RELATIVE paths, "gather"/custom roots store
        absolute paths under those trees;
      - v1 straggler scan: same rel-if-dupe / abs-otherwise rule;
      - dupelib legacy: dupe-root-relative (windows-ish separators).
    Only the first form is physically under a bank root, so plain
    containment left the button dark for most of the queue even when
    the image plainly came from Gallery. Resolution chain, first
    match wins:
      a. containment — the jailed resolved path, or the stored
         abs_path, under a configured bank root (longest root wins
         so a bank nested inside another tree resolves to the bank);
      b. twin reinterpretation — the member's path relative to
         DUPE_ROOT (or to the member root containing it, or the
         stored relative path itself) exists as a file under a bank
         root: route to that bank + relative path. Existence-checked,
         never guessed; the resolved twin must stay inside the bank
         (a symlink out of the bank would fail bank_jailed anyway).
         If the same relative path exists in two banks, longest root
         wins — existence alone cannot disambiguate different content;
      c. Library containment — reported as such (flat tag listing, no
         folder route; library paths aren't in the member allowlist,
         so such a member cannot even be served today);
      d. none, with a reason naming the stored path form — the
         disabled button's title says why, never a silent dead state.
    No content-hash fallback: that would add a full-file read to every
    detail load (the memory work flagged exactly that cost)."""
    try:
        banks = sorted(_gallery_mod.get_banks(),
                       key=lambda b: len(str(b["root"])), reverse=True)
    except Exception:
        banks = []
    bank_roots = [(b, b["root"].resolve()) for b in banks]
    # (a) containment: jailed path, then stored abs_path
    candidates = [p]
    abs_stored = str(member.get("abs_path") or "").replace("\\", "/")
    if abs_stored and Path(abs_stored).is_absolute():
        try:
            candidates.append(Path(abs_stored).resolve())
        except OSError:
            pass
    for cand in candidates:
        for b, root in bank_roots:
            if root in cand.parents:
                return _bank_route(b, root,
                                   cand.relative_to(root).as_posix(),
                                   "bank")
    # (b) twin reinterpretation, existence-checked under each bank
    rels: list[str] = []

    def _add_rel(rel: str):
        rel = rel.strip("/")
        if rel and ".." not in rel.split("/") and rel not in rels:
            rels.append(rel)

    dupe_root = DUPE_ROOT.resolve()
    if dupe_root in p.parents:
        _add_rel(p.relative_to(dupe_root).as_posix())
    for r in sorted(DUPE_MEMBER_ROOTS,
                    key=lambda r: len(str(r)), reverse=True):
        rr = r.resolve()
        if rr != dupe_root and rr in p.parents:
            _add_rel(p.relative_to(rr).as_posix())
    stored = str(member.get("path") or "").replace("\\", "/")
    if stored and not Path(stored).is_absolute():
        _add_rel(stored)
    for rel in rels:
        for b, root in bank_roots:
            twin = (root / rel).resolve()
            if root in twin.parents and twin.is_file():
                return _bank_route(b, root, rel, "twin")
    # (c) Library containment
    try:
        from .library import LIBRARY_ROOT
        lroot = LIBRARY_ROOT.resolve()
        if lroot in p.parents:
            return {"kind": "library",
                    "path": p.relative_to(lroot).as_posix(),
                    "reason": "in Library — flat tag listing, "
                              "no folder to open"}
    except Exception:
        pass
    # (d) no Gallery home — say why, naming the stored path form
    if dupe_root in p.parents:
        form = f"dupe-tree path '{rels[0] if rels else stored}'"
    elif stored and Path(stored).is_absolute():
        form = "path outside every Gallery bank root"
    else:
        form = f"stored path '{stored}'"
    return {"kind": "none",
            "reason": f"{form} — no twin under any Gallery bank root"}


# ---------------------------------------------------------------- index load
#
# Parse caches (2026-12-12, between-families hang): _index/_verdicts/
# _history used to re-read and re-parse their whole file on EVERY call.
# At Alexander's scale (3.2k families; ledger thousands of entries
# after per-mark writes + mass-resolve) one Commit & next paid the
# ledger parse ~4x (verdict response state, send-pending, advance
# listing, next detail) plus the index parse ~3x — each read a /mnt
# round-trip on the live tree. Keyed on (path, mtime_ns, size): an
# append always changes size, a rewrite changes mtime_ns, so a hit is
# never stale. _index returns the SHARED parsed object — READ-ONLY
# for callers; the one mutating consumer (reconciliation) deep-copies
# first. _verdicts/_history return shallow copies (entries shared,
# read-only) so top-level mutation by a caller can't poison the cache.

_index_cache: tuple[tuple, dict] | None = None
_verdicts_cache: tuple[tuple, dict] | None = None
_history_cache: tuple[tuple, dict] | None = None


def _file_key(p: Path) -> tuple:
    try:
        st = p.stat()
        return (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(p), None, None)


def _index() -> dict:
    """Parsed index.json, cached on (path, mtime_ns, size). The
    returned object is SHARED — callers must not mutate it."""
    global _index_cache
    idx = DUPE_DATA / "index.json"
    key = _file_key(idx)
    if _index_cache and _index_cache[0] == key:
        return _index_cache[1]
    if not idx.is_file():
        raise HTTPException(404, "no dupe index — run a dupescan first")
    try:
        data = json.loads(idx.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(500, f"dupe index unreadable: {e}")
    if not isinstance(data, dict) or not isinstance(data.get("families"), list):
        raise HTTPException(500, "dupe index malformed")
    _index_cache = (key, data)
    return data


def _family_path(fid: str) -> Path:
    if not FAMILY_ID_RE.match(fid):
        raise HTTPException(400, "bad family id")
    p = DUPE_DATA / "families" / f"{fid}.json"
    if not p.is_file():
        raise HTTPException(404, "no such family")
    return p


def _load_family(fid: str) -> dict:
    try:
        return json.loads(_family_path(fid).read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(500, f"family unreadable: {e}")


def _history() -> dict[str, list[dict]]:
    """family_id -> ALL ledger entries, oldest first (append-only history).
    Torn/invalid lines are skipped; last entry per family wins elsewhere.
    Cached on the ledger file key (see _index cache note)."""
    global _history_cache
    key = _file_key(LEDGER)
    if _history_cache and _history_cache[0] == key:
        return dict(_history_cache[1])
    out: dict[str, list[dict]] = {}
    try:
        with LEDGER.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(e, dict) and e.get("family"):
                    out.setdefault(e["family"], []).append(e)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("dupe ledger unreadable: %s", e)
    _history_cache = (key, out)
    return dict(out)


def _verdicts() -> dict:
    """family_id -> latest ledger entry. Ledger is append-only; last wins.
    Cached on the ledger file key (see _index cache note)."""
    global _verdicts_cache
    key = _file_key(LEDGER)
    if _verdicts_cache and _verdicts_cache[0] == key:
        return dict(_verdicts_cache[1])
    out = {}
    try:
        with LEDGER.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue  # torn last line: ignore, keep going
                if isinstance(e, dict) and e.get("family"):
                    _apply_verdict_entry(out, e)
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("dupe ledger unreadable: %s", e)
    _verdicts_cache = (key, out)
    return dict(out)


def _apply_verdict_entry(out: dict, e: dict) -> None:
    """Fold one ledger entry into a latest-wins verdicts map. Shared by
    the _verdicts parse and the append cache-priming below so the two
    can never disagree on tombstone semantics."""
    fam = e["family"]
    if e.get("signal") == "release" and fam in out:
        # Odds release (2026-12-12): the entry names ONLY the released
        # members ({path: "released"}); it must not replace the family's
        # verdict map wholesale or a mixed kept+odds family would lose
        # its kept ruling from every latest-wins reader (detail, death
        # row, proposal decisions). Fold: released members read
        # "released", every other verdict stands. dupe_calibrate
        # mirrors this fold.
        prev = out[fam]
        out[fam] = {**prev,
                    "members": {**(prev.get("members") or {}),
                                **(e.get("members") or {})},
                    "signal": "release"}
    elif (e.get("death_row_dismissed") and not e.get("members")
            and fam in out):
        # Dismissal tombstone (Task 4): carries NO verdict map, so it
        # must not replace the real latest verdict — it only flags it.
        # The next real entry (commit / re-open) replaces the whole
        # record and the flag with it. The tombstone's signal rides
        # along (#66: "ghost" vs operator "dismissed" — reconciliation
        # must tell them apart).
        out[fam] = {**out[fam], "death_row_dismissed": True,
                    "signal": e.get("signal")}
    else:
        out[fam] = e


def _append_ledger(entries: list[dict]) -> None:
    """Append entries to the ledger (append-only by design) and prime
    the parse caches with them, so the NEXT read in the same flow
    (send-pending after a commit, detail after advance) doesn't pay a
    full re-parse for an append this process just made. Priming only
    when the file grew by exactly the bytes written and the cache was
    current before the append — any other writer in between leaves a
    size mismatch and the caches simply re-parse on next read."""
    global _verdicts_cache, _history_cache
    if not entries:
        return
    text = "".join(json.dumps(e, ensure_ascii=False) + "\n"
                   for e in entries)
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    try:
        size_before = LEDGER.stat().st_size
    except OSError:
        size_before = 0
    with LEDGER.open("a") as fh:
        fh.write(text)
    try:
        st = LEDGER.stat()
    except OSError:
        return
    if st.st_size != size_before + len(text.encode("utf-8")):
        return                      # another writer raced us; re-parse
    key = (str(LEDGER), st.st_mtime_ns, st.st_size)
    if _verdicts_cache and _verdicts_cache[0][0] == str(LEDGER) \
            and _verdicts_cache[0][2] == size_before:
        out = dict(_verdicts_cache[1])
        for e in entries:
            if e.get("family"):
                _apply_verdict_entry(out, e)
        _verdicts_cache = (key, out)
    if _history_cache and _history_cache[0][0] == str(LEDGER) \
            and _history_cache[0][2] == size_before:
        out = {k: list(v) for k, v in _history_cache[1].items()}
        for e in entries:
            if e.get("family"):
                out.setdefault(e["family"], []).append(e)
        _history_cache = (key, out)


def _family_state(fid: str, verdicts: dict | None = None) -> str:
    """THE single source of truth for resolved-vs-unresolved (queue-hardening
    invariant, 2026-10-20): a family with a resolved record OR a dismiss
    tombstone is "resolved" and appears in NO actionable queue. Every listing,
    count and status number must go through here — never re-derive it."""
    v = (verdicts if verdicts is not None else _verdicts()).get(fid)
    if not v:
        return "unresolved"
    if v.get("death_row_dismissed"):
        return "resolved"      # tombstone = retired; only a real entry revives it
    members = v.get("members") or {}
    # odds members (2026-12-10) do not participate in the decision math:
    # they are neither decisions nor deferrals. An odds-only entry is fully
    # resolved (exclusions settle the family); deferred non-odds members
    # keep the family in review exactly as before.
    if not members:
        # deferral is a note, not a decision; an empty map is a re-open
        # draft entry (Task 4) — the family is back in the review queue
        return "unresolved"
    # "released" (2026-12-12 Odds un-bar) is like odds: not a decision.
    # A deferred+released family is still in review; an all-released
    # family (file retired by the release) reads resolved, never queued.
    decided = [x for x in members.values() if x not in ("odds", "released")]
    if not decided:
        return "resolved"
    if all(x == "deferred" for x in decided):
        return "unresolved"
    return "resolved"


def _member_view(m: dict) -> dict:
    """Family member -> client shape (jailed path, thumb URL, verdict slot)."""
    rel = m["path"].replace("\\", "/")
    return {
        "path": rel,
        "name": Path(rel).name,
        "size": m.get("size"),
        "mtime": m.get("mtime"),
        "dhash": m.get("dhash"),
        "phash": m.get("phash"),
        "thumb": f"/api/dupe/thumb?path={quote(rel, safe='')}",
    }


def _fingerprint(v: dict, p: Path) -> dict:
    """Append an mtime_ns-size fingerprint to a thumb URL (2026-10-08n;
    ns since 2026-12-22, PR #86 review — whole-second mtime could keep
    the same immutable URL across a same-second in-place replacement
    like reveal-commit) so the browser/SW can cache thumbs immutably —
    the URL itself proves content. The stat here piggybacks on the
    existence check the caller already paid for; no extra /mnt
    round-trip."""
    try:
        st = p.stat()
        v["thumb"] += f"&v={st.st_mtime_ns}-{st.st_size}"
    except OSError:
        v["thumb"] = None
        v["exists"] = False
    return v


def _preview_member(m: dict) -> dict:
    """ONE resolution pass per member (2026-10-08n): cheap jail string check,
    then a single jailed()+stat that doubles as the missing-file check AND
    the thumb fingerprint source. Replaces _missing_member's separate
    resolve for the listing path.
    2026-12-12: a _jailed_cheap "bad" no longer nulls the thumb on its own —
    the string allowlist knows DUPE_MEMBER_ROOTS only, so foxden members
    under the /mnt/e/comfyui/output bank (alive, detail-served fine) were
    blank-carded as jail escapees. A cheap-bad now confirms through the
    full resolve-based jailed() before the member is declared jailed."""
    v = _member_view(m)
    if _jailed_cheap(v["path"]):
        try:
            p = jailed(v["path"])
        except HTTPException:
            v["thumb"] = None
            v["jailed"] = True
            v["exists"] = False
            return v
        if not p.is_file():
            v["thumb"] = None
            v["exists"] = False
        else:
            _fingerprint(v, p)
        return v
    try:
        p = jailed(v["path"])
        if not p.is_file():
            v["thumb"] = None
            v["exists"] = False
        else:
            _fingerprint(v, p)
    except HTTPException:
        v["thumb"] = None
        v["jailed"] = True
        v["exists"] = False
    return v


def _missing_member(v: dict) -> dict:
    """Null the thumb of a member whose file vanished (confirmed deletes
    leave stale family entries; a dead thumb URL logs a 404 console error
    on every render). Marks exists=False so the client skips it."""
    try:
        if not jailed(v["path"]).is_file():
            v["thumb"] = None
            v["exists"] = False
    except HTTPException:
        pass
    return v


def _jailed_cheap(rel: str) -> bool:
    """String-level jail check for LISTING paths — no /mnt stat per member.
    Full resolve-based jail stays in jailed() for anything actually opened."""
    hit = _jail_cache.get(rel)
    if hit is not None:
        return hit
    if not rel or rel.startswith("~") or ".." in rel.split("/"):
        bad = True
    elif rel.startswith("/"):
        # absolute: allowlisted member roots only (string-prefix fast path;
        # the full resolve-based jail stays in jailed())
        bad = not any(
            rel == str(r) or rel.startswith(str(r).rstrip("/") + "/")
            for r in DUPE_MEMBER_ROOTS)
    else:
        bad = False
    _jail_cache[rel] = bad
    if len(_jail_cache) > _JAIL_CACHE_MAX:
        _jail_cache.pop(next(iter(_jail_cache)))
    return bad


# ----------------------------------------------------------------- endpoints

@router.get("/status")
def status():
    global _status_cache, _freshness_cache
    try:
        idx = _index()
    except HTTPException as e:
        return {"indexed": False, "root": str(DUPE_ROOT), "detail": e.detail}
    idx_path = DUPE_DATA / "index.json"
    idx_mtime = idx_path.stat().st_mtime
    try:
        ledger_mtime = LEDGER.stat().st_mtime
    except OSError:
        ledger_mtime = 0.0
    key = f"{idx_mtime}:{ledger_mtime}"
    now = time.monotonic()
    if _status_cache and _status_cache[0] == key and now - _status_cache[1] < _STATUS_TTL:
        return _status_cache[3]

    fams = idx["families"]
    verdicts = _verdicts()
    resolved = sum(1 for f in fams if _family_state(f["id"], verdicts) == "resolved")

    # Freshness: newest image mtime under the root — expensive on slow
    # storage, so it runs at most once per _FRESHNESS_TTL (or index change)
    # and the payload never waits on it after the first walk.
    # Freshness cache keyed on the INDEX mtime only: a ledger append (every
    # verdict) must not re-arm the /mnt walk — freshness is about the tree
    # vs the index, not about verdicts. (The status payload key above still
    # includes the ledger, since resolved counts depend on it.)
    if _freshness_cache and _freshness_cache[0] == idx_mtime:
        _, ts, freshness = _freshness_cache
    else:
        ts, freshness = 0.0, None
    if freshness is None or now - ts >= _FRESHNESS_TTL:
        freshness = _freshness_walk(idx_mtime)
        _freshness_cache = (idx_mtime, now, freshness)
    payload = {
        "indexed": True,
        "root": str(DUPE_ROOT),
        "families": len(fams),
        "members": sum(f.get("size", 0) for f in fams),
        "resolved": resolved,
        "unresolved": len(fams) - resolved,
        "index_generated": idx.get("generated"),
        "index_age_s": int(time.time() - idx_mtime),
        "key": key,
        "freshness": freshness,
        "ledger": str(LEDGER),
        "scan_hint": (
            f"cd {DUPELIB_PATH} && PYTHONPATH=. python3 -m dupelib.cli analyze "
            f"\"{DUPE_ROOT}\"  # full scans are fastest from the Windows side"),
    }
    _status_cache = (key, now, freshness, payload)
    return payload


def _freshness_walk(idx_mtime: float) -> str:
    """Walk the dupe root for the newest image mtime with a time budget, so a
    slow network mount can't wedge the endpoint. Budget blown => honest
    "unknown" rather than a stale claim. Called at most once per TTL."""
    newest = None
    complete = True
    budget = time.monotonic() + 4.0
    stack = [DUPE_ROOT]
    while stack:
        d = stack.pop()
        try:
            for e in os.scandir(d):
                if time.monotonic() > budget:
                    complete = False
                    stack = []
                    break
                if e.name.startswith(".") or e.is_symlink():
                    continue
                try:
                    if e.is_dir():
                        stack.append(e.path)
                    elif e.is_file():
                        m = e.stat().st_mtime
                        if newest is None or m > newest:
                            newest = m
                except OSError:
                    continue
        except OSError:
            continue
    if newest is None:
        return "no-images"
    if not complete:
        return "unknown (walk budget exceeded)"
    return ("fresh" if newest <= idx_mtime
            else f"stale — {int(newest - idx_mtime)}s of images newer than index")


def _family_preview(fid: str) -> list[dict]:
    """First members of a family in client shape, mtime-cached so repeat
    listings cost zero family-file reads and zero /mnt stats."""
    p = _family_path(fid)
    try:
        mt = p.stat().st_mtime
    except OSError:
        mt = -1.0
    hit = _preview_cache.get(fid)
    # TTL: a confirmed delete removes member files WITHOUT touching the
    # family file, so mtime alone would cache dead thumbs indefinitely.
    # 60s (2026-10-08n, was 10s): the per-refresh cost is one stat per
    # member on /mnt; the client-side list cache makes tab returns free
    # regardless, so this bounds stale-missing exposure without re-walking
    # 40 cards' members every few seconds.
    if hit and hit[0] == mt and time.time() - hit[1] < 60:
        return [dict(m) for m in hit[2]]
    try:
        fam = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(500, f"family unreadable: {e}")
    members = [_preview_member(m) for m in fam.get("members", [])[:6]]
    # Straggler families (2026-10-09g): members with a library match get the
    # ghost-chip shape (member_state='library' + the library rel path) so the
    # client renders the existing read-only '✓ in Library' reference. The
    # library file itself is never served or touched.
    if fam.get("source") == "straggler-scan":
        by_path = {m.get("path"): m for m in fam.get("members", [])}
        for v in members:
            ref = (by_path.get(v["path"]) or {}).get("library_match")
            if ref:
                v["member_state"] = "library"
                v["library_path"] = ref.get("library_path", "")
    _preview_cache[fid] = (mt, time.time(), members)
    if len(_preview_cache) > _PREVIEW_CACHE_MAX:
        _preview_cache.pop(next(iter(_preview_cache)))
    return [dict(m) for m in members]


# ------------------------------------------------ straggler scan (2026-10-09g)
# Import front door: near-dupe families from files the canonical scan never
# indexed. Engine lives in backend/dupe_scan.py; this router owns the HTTP
# surface: a POST that runs inline (probe/tests, small roots) or in a
# background thread (the real 6k+ /mnt pool), a status endpoint, and the
# 'source' filter on /families. The ledger stays read-only from the scan.

# Serialises the split commit critical section (staged temp renames →
# index → ledger) so concurrent splits never interleave write phases.
_split_commit_lock = threading.Lock()
_straggler_lock = threading.Lock()
_straggler_state: dict = {"running": False, "progress": None, "last": None}


class StragglerBody(BaseModel):
    background: bool = False
    roots: list[str] | None = None          # default: DupeReview + gather staging
    library_limit: int = 0                  # probe knob: cap library hashing
    # inc.3: "v1" (default, unchanged straggler scan) | "v2" (incremental
    # cluster engine only) | "both" (v1 then the v2 supplementary pass).
    engine: str = "v1"


def _proposal_decisions(verdicts: dict | None = None) -> dict[str, str]:
    """{proposal_family_id: merge|separate|rejected} for proposal families the
    operator has RULED on. Resolution goes through _family_state (the sole
    resolver); only the verb mapping lives here. melded = merge into the
    proposed family; kept = stays its own family (separate); rejected = the
    new file is a discard, not a merge."""
    verdicts = verdicts if verdicts is not None else _verdicts()
    out: dict[str, str] = {}
    try:
        rows = _index().get("families", [])
    except HTTPException:
        return out
    for f in rows:
        if not f.get("proposed_merge") or f.get("source") != "cluster-engine-v2":
            continue
        if _family_state(f["id"], verdicts) != "resolved":
            continue
        vals = set((verdicts.get(f["id"], {}).get("members") or {}).values())
        out[f["id"]] = ("merge" if "melded" in vals
                        else "separate" if "kept" in vals else "rejected")
    return out


# -------------------------------------- deletion reconciliation (#66 Phase A)
# Scan-time sweep (cluster_engine.reconcile_existing) + the ledger
# appends and relational bystanders that are this router's business:
#   ghost     -> {"ts","family","death_row_dismissed":true,
#                 "signal":"ghost"} — the death-row tombstone primitive;
#                 _family_state resolves it, only a real entry revives.
#   dissolved -> {"ts","family","dissolved":true,"signal":"dissolved"}
#                 with NO members map: empty-map = re-open semantics if
#                 the id ever re-forms, and survivors stay un-barred.
#   reformed  -> {"ts","family","members":{},"signal":"reformed"} —
#                 NOT a revival (Alexander: tombstoned families never
#                 revive, no placeholders). Family ids are deterministic
#                 over membership, so returned files re-forming the same
#                 family land on the tombstoned id; this entry clears
#                 the tombstone so the NEW family can be judged fresh.
# Append-only, one entry per family, fid order, single write. Shapes
# are byte-disciplined: calibration + v3 boundary training read this
# ledger (dupe_calibrate mirrors _verdicts incl. the signal carry).

def _kick_provenance_refresh():
    """Provenance locations are walk-assembled, so a dead location drops
    on the next refresh and history (the jsonl) is never touched. Kick
    the background rebuild after a prune so the dead location goes now
    instead of at TTL. Guarded: reconciliation must not fail a scan."""
    try:
        from backend import provenance_index as _pidx
        from . import library as _library_mod
        roots = [(b["id"], b["root"]) for b in _gallery_mod.get_banks()]
        roots.append(("library", _library_mod.LIBRARY_ROOT))
        _pidx.start_background_refresh(roots)
    except Exception as e:
        log.warning("provenance refresh kick failed: %s", e)


def _prune_fingerprint_caches(dead_members: list[dict]) -> int:
    """Invalidate cache.db fingerprint rows for dead members (#66 item
    4). Keys are ``<root-label>:<rel>``; derivable exactly when the
    stored path is relative (dupe-root members). Absolute members'
    scan-time rel is not recorded, so their rows stay — size+mtime
    validation makes a stale row inert unless the file returns with
    identical size+mtime. Returns rows removed across both tables."""
    keys = set()
    for m in dead_members:
        path = str(m.get("path", "")).replace("\\", "/")
        if path and not Path(path).is_absolute():
            keys.add(f"{m.get('root') or 'dupe'}:{path}")
    if not keys:
        return 0
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    removed = 0
    for store in (engine.HashStore(DUPE_DATA / "cache.db"),
                  ce.StoreV2(DUPE_DATA / "cache.db")):
        try:
            for k in sorted(keys):
                removed += store.delete(k)
            store.commit()
        finally:
            store.close()
    return removed


def _known_member_roots() -> list[Path]:
    """Roots a family member can live under, for the absence guard:
    dupe member roots + gallery banks + library. A member absent under
    a present root is deleted; under an absent root, unknowable."""
    roots = list(DUPE_MEMBER_ROOTS)
    try:
        roots += [b["root"] for b in _gallery_mod.get_banks()]
    except Exception:
        pass
    try:
        from . import library as _library_mod
        roots.append(_library_mod.LIBRARY_ROOT)
    except Exception:
        pass
    return roots


def _clear_reformed_tombstones() -> int:
    """Clear ghost tombstones whose family id has re-formed with live
    members (returned files, same membership, deterministic id). The
    old family never revives — its file/row were removed at tombstone
    time; this only makes the fresh formation judgeable instead of
    stillborn-resolved. Idempotent: after the entry, the latest record
    carries no tombstone flag. Returns entries appended."""
    try:
        idx = _index()
    except HTTPException:
        return 0
    verdicts = _verdicts()
    ghost = {fid for fid, v in verdicts.items()
             if v.get("death_row_dismissed") and v.get("signal") == "ghost"}
    if not ghost:
        return 0
    from backend import cluster_engine as ce
    lines = []
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for r in idx.get("families", []):
        fid = r.get("id")
        if fid not in ghost:
            continue
        try:
            fam = json.loads(
                (DUPE_DATA / "families" / f"{fid}.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        live = any(Path(ce._abs_of(m, DUPE_ROOT)).is_file()
                   for m in fam.get("members", []) if isinstance(m, dict)
                   and ce._abs_of(m, DUPE_ROOT))
        if live:
            lines.append({"ts": ts, "family": fid,
                          "members": {}, "signal": "reformed"})
    _append_ledger(lines)
    return len(lines)


def _reconcile_deletions() -> dict:
    """Run the deletion sweep (pre-scan, or immediately after an
    explicit in-app delete); append ledger entries for ghost/dissolved
    actions; prune bystanders; clear re-formed tombstones. No index
    yet -> nothing to reconcile (the scan creates it)."""
    from backend import cluster_engine as ce
    try:
        # reconcile_existing mutates idx and writes it back; _index()
        # is a shared cache object now, so hand over a copy.
        idx = copy.deepcopy(_index())
    except HTTPException:
        return {"ghost": 0, "dissolved": 0, "pruned": 0, "reformed": 0}
    verdicts = _verdicts()
    state_by_id = {r["id"]: _family_state(r["id"], verdicts)
                   for r in idx.get("families", []) if r.get("id")}
    out = ce.reconcile_existing(
        DUPE_ROOT, DUPE_DATA, idx, state_by_id=state_by_id,
        library_paths=set(_library_lookup()),
        known_roots=_known_member_roots())
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    lines = []
    for a in out["actions"]:
        if a["kind"] == "ghost":
            lines.append({"ts": ts, "family": a["family"],
                          "death_row_dismissed": True, "signal": "ghost"})
        elif a["kind"] == "dissolved":
            lines.append({"ts": ts, "family": a["family"],
                          "dissolved": True, "signal": "dissolved"})
    _append_ledger(lines)
    cache_pruned = _prune_fingerprint_caches(out["dead_members"])
    if out["dead_members"]:
        _kick_provenance_refresh()
    return {"ghost": out["ghost"], "dissolved": out["dissolved"],
            "pruned": out["pruned"],
            "reformed": _clear_reformed_tombstones(),
            "dead_members": len(out["dead_members"]),
            "dangling_stripped": out["dangling_stripped"],
            "skipped_root_absent": out["skipped_root_absent"],
            "cache_rows_pruned": cache_pruned}


def reconcile_after_explicit_delete() -> dict | None:
    """Explicit-delete hook (#66): pending-confirm endpoints call this
    after unlinking, so families referencing the deleted files
    reconcile immediately instead of at next scan. Guarded — a
    reconciliation failure must never fail the delete that already
    happened. Full sweep: existence-checked, so only families whose
    members actually vanished change."""
    try:
        return _reconcile_deletions()
    except Exception as e:
        log.warning("post-delete reconciliation failed: %s", e)
        return None


def _run_cluster_v2(roots: list[dict]) -> dict:
    """v2 incremental pass. Ledger knowledge is read HERE and handed to the
    engine as plain data; the engine itself never touches the ledger."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    merged = ce.apply_decisions(DUPE_ROOT, DUPE_DATA, _proposal_decisions())
    skip = engine.ledger_paths(LEDGER, DUPE_ROOT)
    out = ce.scan_incremental(
        roots, DUPE_ROOT, DUPE_DATA, skip_paths=skip,
        progress=lambda p: _straggler_state.update(progress=p))
    out["merged"] = merged["merged"]
    return out


@router.post("/scan-stragglers")
def scan_stragglers_ep(body: StragglerBody):
    from backend import dupe_scan as engine
    from .library import LIBRARY_ROOT
    if not _straggler_lock.acquire(blocking=False):
        raise HTTPException(409, "a straggler scan is already running")
    _straggler_lock.release()
    if _straggler_state["running"]:
        raise HTTPException(409, "a straggler scan is already running")
    roots = ([{"label": f"root{i}", "root": r} for i, r in enumerate(body.roots)]
             if body.roots else [
                 {"label": "dupe", "root": str(DUPE_ROOT),
                  "exclude_dirs": {".dupes"}},
                 {"label": "gather", "root": engine.DEFAULT_GATHER_ROOT}])

    def run():
        _straggler_state.update(running=True, progress=None, last=None)
        try:
            reconciled = _reconcile_deletions()
            summary = {}
            if body.engine in ("v1", "both"):
                summary = engine.scan_stragglers(
                    roots, DUPE_ROOT, DUPE_DATA, LEDGER, Path(LIBRARY_ROOT),
                    library_limit=body.library_limit,
                    progress=lambda p: _straggler_state.update(progress=p))
            if body.engine in ("v2", "both"):
                summary["v2"] = _run_cluster_v2(roots)
            # returned files may have re-formed a tombstoned id in this
            # very scan: clear it so the fresh family is judgeable
            reconciled["reformed"] += _clear_reformed_tombstones()
            summary["reconciled"] = reconciled
            _straggler_state["last"] = summary
        except Exception as e:
            log.exception("straggler scan failed")
            _straggler_state["last"] = {"error": str(e)}
        finally:
            _straggler_state["running"] = False
            _straggler_state["progress"] = None

    if body.background:
        threading.Thread(target=run, daemon=True, name="straggler-scan").start()
        return {"started": True, "background": True,
                "status": "/api/dupe/scan-stragglers/status"}
    run()
    last = _straggler_state["last"] or {}
    if "error" in last:
        raise HTTPException(500, f"straggler scan failed: {last['error']}")
    return {"started": False, "summary": last}


@router.get("/scan-stragglers/status")
def scan_stragglers_status():
    return dict(_straggler_state)


# ------------------------------------------------ folder scan (v1.5)
# In-gallery dupe review queue: a scan scoped to ONE gallery folder
# (bank + dir), INCREMENTAL against the existing family graph. It reuses
# cluster_engine.scan_incremental, which guarantees the workorder's
# invariants by construction:
#   - files already claimed by ANY existing family are excluded (never
#     re-scanned into a second family);
#   - existing family files and index rows are never modified — new rows
#     are appended under source cluster-engine-v2 only;
#   - a new file matching exactly one existing family becomes a
#     proposed_merge proposal LINKING into that family (ambiguity rule:
#     matches to >1 family propose nothing);
#   - the hash cache is trusted only on (root-label, rel, size, mtime) —
#     a changed file re-hashes; cache entries are never re-trusted blind.
# Ledger-referenced paths are skipped and previously-ruled proposals are
# applied first (same as the v2 straggler pass), so re-queueing a folder
# never resurrects decided work.
_folder_scan_lock = threading.Lock()
_folder_scan_state: dict = {"running": False, "progress": None,
                            "last": None, "folder": None}


class FolderScanBody(BaseModel):
    bank: str = "primary"
    dir: str = ""
    background: bool = True


@router.post("/scan-folder")
def scan_folder_ep(body: FolderScanBody):
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    bank_obj = _gallery_mod.bank_by_id(body.bank)
    if bank_obj is None:
        raise HTTPException(400, f"unknown gallery bank: {body.bank}")
    if body.dir:
        folder = _gallery_mod.bank_jailed(body.bank, body.dir)
    else:
        folder = bank_obj["root"]
    if not folder.is_dir():
        raise HTTPException(404, "not a directory")
    if not _folder_scan_lock.acquire(blocking=False):
        raise HTTPException(409, "a folder scan is already running")
    _folder_scan_lock.release()
    if _folder_scan_state["running"]:
        raise HTTPException(409, "a folder scan is already running")
    label = ("gallery-" + body.bank + "-" +
             hashlib.sha1(str(folder.resolve()).encode()).hexdigest()[:8])

    def run():
        _folder_scan_state.update(running=True, progress=None, last=None,
                                  folder=str(folder))
        try:
            reconciled = _reconcile_deletions()
            merged = ce.apply_decisions(DUPE_ROOT, DUPE_DATA,
                                        _proposal_decisions())
            skip = engine.ledger_paths(LEDGER, DUPE_ROOT)
            summary = ce.scan_incremental(
                [{"label": label, "root": str(folder)}],
                DUPE_ROOT, DUPE_DATA, skip_paths=skip,
                progress=lambda p: _folder_scan_state.update(progress=p))
            reconciled["reformed"] += _clear_reformed_tombstones()
            summary["reconciled"] = reconciled
            summary["merged"] = merged["merged"]
            summary["bank"] = body.bank
            summary["dir"] = body.dir
            _folder_scan_state["last"] = summary
        except Exception as e:
            log.exception("folder scan failed")
            _folder_scan_state["last"] = {"error": str(e)}
        finally:
            _folder_scan_state["running"] = False
            _folder_scan_state["progress"] = None

    if body.background:
        threading.Thread(target=run, daemon=True, name="folder-scan").start()
        return {"started": True, "background": True,
                "status": "/api/dupe/scan-folder/status",
                "bank": body.bank, "dir": body.dir}
    run()
    last = _folder_scan_state["last"] or {}
    if "error" in last:
        raise HTTPException(500, f"folder scan failed: {last['error']}")
    return {"started": False, "summary": last}


@router.get("/scan-folder/status")
def scan_folder_status():
    return dict(_folder_scan_state)


# Tier filter (2026-12-11): STRONGEST tier partitions the queue —
# exact > near-identical > regional > style — so each family sits in
# exactly one category and "style" means style is the best evidence
# the members belong together (the weak-evidence pile). Tiers are a
# per-family SET of edge tiers; pixel-identical is dupelib's name for
# exact and folds into it. related is a cross-family link, never
# grouping evidence. A family with no recognized tier (empty set, or
# related only) belongs to no category: visible under All tiers only.
TIER_RANK = {"exact": 0, "pixel-identical": 0, "near-identical": 1,
             "regional": 2, "style": 3}
TIER_CATEGORIES = ("exact", "near-identical", "regional", "style")


def _strongest_tier(tiers) -> str | None:
    best = None
    for t in tiers or []:
        rank = TIER_RANK.get(t)
        if rank is None:
            continue
        canon = "exact" if t == "pixel-identical" else t
        if best is None or rank < TIER_RANK[best]:
            best = canon
    return best


# Verdict filter (2026-12-12 family view): Committed-view chips
# Kept / Rejected / Odds / Melded. RULE (pinned): a family matches a
# verdict chip when ANY member of its latest ledger entry carries that
# verdict — a mixed kept+odds family appears under both Kept and Odds,
# and verdict_counts overlap the same way (calibration's family-level
# attribution). All-odds mass batches are the common case; any-member
# is what makes mixed families findable for a partial Odds release.
VERDICT_CATEGORIES = ("kept", "rejected", "odds", "melded")


def _verdict_set(verdicts: dict, fid: str) -> set[str]:
    return {v for v in (verdicts.get(fid, {}).get("members") or {}).values()
            if v in VERDICT_CATEGORIES}


@router.get("/families")
def families(state: str = "unresolved", cursor: str = "",
             offset: int = 0, limit: int = 0,
             include_archived: int = 0, source: str = "",
             proposals: int = 0, tier: str = "", judgeable: int = 0,
             verdict: str = ""):
    if state == "committed":
        state = "resolved"   # lifecycle-view name for the same ledger state
    if state not in ("unresolved", "resolved", "all"):
        raise HTTPException(
            400, "state must be unresolved|committed|resolved|all")
    if tier and tier not in TIER_CATEGORIES:
        raise HTTPException(
            400, "tier must be exact|near-identical|regional|style")
    if verdict and verdict not in VERDICT_CATEGORIES:
        raise HTTPException(
            400, "verdict must be kept|rejected|odds|melded")
    idx = _index()
    verdicts = _verdicts()
    rows = []
    for f in idx["families"]:
        st = _family_state(f["id"], verdicts)
        if state != "all" and st != state:
            continue
        rows.append({
            "id": f["id"],
            "size": f.get("size"),
            "tiers": f.get("tiers", []),
            # strongest-tier category (2026-12-11 tier filter partition)
            "tier": _strongest_tier(f.get("tiers", [])),
            "first_member": f.get("first_member", ""),
            "state": st,
            # straggler provenance (2026-10-09g): import-batch families
            # carry source + a library-match count for the '✓ in Library'
            # reference chip (reference only — never a member).
            "source": f.get("source", ""),
            "library_matches": f.get("library_matches", 0),
            # latest-entry verdict tallies (2026-12-12 family view):
            # card chips + bulk-release eligibility (odds count > 0)
            # without a family-file read per card
            "verdict_counts": {
                v: sum(1 for x in
                       (verdicts.get(f["id"], {}).get("members")
                        or {}).values() if x == v)
                for v in VERDICT_CATEGORIES},
            # inc.3: v2 membership proposal pointer (index row only, O(1))
            "proposed_merge": f.get("proposed_merge"),
            # Signal-conflict flag (2026-10-08d): the latest verdict SPLITS
            # members (kept AND rejected) while the index tier list claims a
            # strict near-identity tier exists in the family. O(1) per card
            # — verdicts dict + index rows only, no family-file reads, so the
            # listing stays as cheap as before. Precise per-pair conflicts
            # are computed lazily per-detail in /families/{id}/signals.
            # odds splits (2026-12-10): an odds member is an explicit
            # "these shouldn't group" verdict — it splits the family just
            # like a kept↔rejected split when a strict tier exists.
            "conflict": (
                bool((verdicts.get(f["id"], {}).get("members") or {}))
                and bool(STRICT_TIERS & set(f.get("tiers", [])))
                and _splits_verdict(verdicts[f["id"]].get("members") or {})),
        })
    # Death-row rehydration (2026-10-09b): majority-rejected resolved
    # families ride the normal unresolved queue, appended after the
    # genuinely unresolved ones, biggest-rejected-first. Each is a
    # pre-marked UNCOMMITTED draft client-side (rehydrated flag).
    rehydrated = 0
    archived_hidden = 0
    # Death-row rehydration RETIRED (2026-10-19): this was a one-time helper
    # for a specific review pattern (2026-10-09b) that kept re-lighting
    # committed families in the unresolved queue forever. Committed stays
    # committed; a family is only listed here if it is genuinely unresolved.
    if False and state == "unresolved":
        dh = _death_row_rows(verdicts, idx)
        have = {r["id"] for r in rows}
        dh = [r for r in dh if r["id"] not in have]
        # Ghost states (2026-10-09f): families with ZERO members still on
        # disk are hidden from the default list (include_archived=1 reveals
        # them). No ledger writes — resolution is read-only signals.
        ghosts = _death_ghosts(verdicts, idx)
        for r in dh:
            g = ghosts.get(r["id"], {})
            r["on_disk"] = g.get("on_disk", 0)
            r["archived"] = r["on_disk"] == 0
        archived_hidden = sum(1 for r in dh if r["archived"])
        if not include_archived:
            dh = [r for r in dh if not r["archived"]]
        rows = rows + dh
        rehydrated = len(dh)
    # QUEUE INVARIANT (2026-10-20): the unresolved queue holds ONLY families
    # whose state is "unresolved". This guard runs after every row source (the
    # retired rehydration block above included) so no future path can leave a
    # resolved/tombstoned family lingering here while counts say otherwise.
    if state == "unresolved":
        rows = [r for r in rows
                if _family_state(r["id"], verdicts) == "unresolved"]
    # Straggler import-batch filter (2026-10-09g): source=straggler narrows
    # to provenance-marked families before pagination/death-row handling.
    # 'straggler' is accepted as the client shorthand for the full marker.
    if source == "straggler":
        source = "straggler-scan"
    if source:
        rows = [r for r in rows if r.get("source") == source]
    # Proposals queue (2026-12-09): proposals=1 narrows to families carrying
    # a proposed_merge pointer — the ruled/unruled proposal queue view.
    if proposals:
        rows = [r for r in rows if r.get("proposed_merge")]
    # Tier filter (2026-12-11): strongest-tier category, before pagination
    # so pages stay dense. See TIER_RANK above for the partition rule.
    if tier:
        rows = [r for r in rows if r.get("tier") == tier]
    # Judgeable (2026-12-11 mass-resolve): only families the mass view
    # can rule — unresolved and not a merge proposal. Server-side so
    # pagination stays dense instead of dimmed cards blocking judgeable
    # ones (Alexander: filter them out entirely from the mass view).
    if judgeable:
        rows = [r for r in rows
                if r["state"] == "unresolved" and not r.get("proposed_merge")]
    # Verdict filter (2026-12-12): any-member rule (see
    # VERDICT_CATEGORIES), before pagination like tier.
    if verdict:
        rows = [r for r in rows if r["verdict_counts"].get(verdict)]
    matched = len(rows)
    start = 0
    if cursor:
        try:
            start = next(i + 1 for i, r in enumerate(rows) if r["id"] == cursor)
        except StopIteration:
            raise HTTPException(400, "bad cursor")
    # Cheap offset/limit params (2026-10-08m, twin loop step 4): lets a
    # client walk the listing without holding cursors. Non-negative ints;
    # limit=0 keeps the default page size.
    if offset < 0:
        raise HTTPException(400, "offset must be >= 0")
    start = max(start, offset)
    size = limit if limit > 0 else PAGE_SIZE
    page = rows[start:start + size]
    # NOTE: no _death_ghosts here — its only listing consumer was the
    # rehydrated-card ghost chips, and rehydration is retired above, so
    # computing it (family-file reads + member stats, cache invalidated
    # by every ledger append) was pure waste on every unresolved listing.
    # /death-row still computes ghosts via _death_row_stats.
    # Thumbnails for the first few members of each card (strip view), served
    # from the per-family preview cache — no family-file reads or /mnt stats
    # when nothing changed on disk.
    for r in page:
        r["members"] = _family_preview(r["id"])
    next_cursor = page[-1]["id"] if page and start + size < len(rows) else None
    # Scoped tallies (2026-12-11 tier/judgeable; verdict 2026-12-12):
    # total counts families matching the narrowings
    # (source/proposals/tier/judgeable/verdict) across states, as
    # before; counts are per-state scoped by source+tier+verdict so
    # pill badges describe the loaded scope; tier_counts partitions
    # the chip scope (state+source+proposals+judgeable+verdict) by
    # strongest tier for chip labels; verdict_counts tallies the
    # mirror scope (state+source+proposals+judgeable+tier) per
    # verdict, any-member so buckets overlap, plus "all" = the scope
    # size for the All chip. matched (above) is the exact denominator.
    total_all = 0
    counts = {"unresolved": 0, "resolved": 0}
    tier_counts = {c: 0 for c in TIER_CATEGORIES}
    tier_counts["other"] = 0
    verdict_counts = {c: 0 for c in VERDICT_CATEGORIES}
    verdict_counts["all"] = 0
    for f in idx["families"]:
        if source and f.get("source", "") != source:
            continue
        st = _family_state(f["id"], verdicts)
        strongest = _strongest_tier(f.get("tiers", []))
        vset = _verdict_set(verdicts, f["id"])
        tier_ok = not tier or strongest == tier
        verdict_ok = not verdict or verdict in vset
        if tier_ok and verdict_ok:
            counts[st] += 1
        if proposals and not f.get("proposed_merge"):
            continue
        if judgeable and (st != "unresolved" or f.get("proposed_merge")):
            continue
        if tier_ok and verdict_ok:
            total_all += 1
        if (state == "all" or st == state) and verdict_ok:
            tier_counts[strongest or "other"] += 1
        if (state == "all" or st == state) and tier_ok:
            verdict_counts["all"] += 1
            for v in vset:
                verdict_counts[v] += 1
    # Cache key (2026-10-08n): index+ledger mtimes. Clients hold the listing
    # in memory keyed by this and skip the refetch on tab return when both
    # are unchanged (same key /status exposes).
    try:
        idx_mt = (DUPE_DATA / "index.json").stat().st_mtime
    except OSError:
        idx_mt = 0.0
    try:
        key = f"{idx_mt}:{float(LEDGER.stat().st_mtime)}"
    except OSError:
        key = f"{idx_mt}:0.0"
    return {"items": page, "next_cursor": next_cursor,
            "counts": counts, "total": total_all, "matched": matched,
            "tier_counts": tier_counts, "verdict_counts": verdict_counts,
            "key": key,
            "rehydrated": rehydrated, "archived_hidden": archived_hidden}


def _death_row_stats(idx: dict) -> tuple[list[dict], dict, float, bool]:
    """(rows with rejected_files/bytes, ghosts, walk_ms, cached). The first
    call after an index/ledger change stats every rejected member on /mnt;
    walk_ms/stat count are logged and surfaced so that cost is visible."""
    global _death_row_cache
    try:
        idx_mt = (DUPE_DATA / "index.json").stat().st_mtime
    except OSError:
        idx_mt = 0.0
    try:
        key = f"{idx_mt}:{float(LEDGER.stat().st_mtime)}"
    except OSError:
        key = f"{idx_mt}:0.0"
    if _death_row_cache and _death_row_cache[0] == key:
        return (_death_row_cache[1], _death_ghosts(_verdicts(), idx),
                0.0, True)          # cache-hit read, no re-walk
    t0 = time.monotonic()
    stats = 0
    verdicts = _verdicts()
    rows = []
    for r in _death_row_rows(verdicts, idx):
        fam_verdict = (verdicts.get(r["id"], {}).get("members") or {})
        rejected = [p for p, v in fam_verdict.items() if v == "rejected"]
        files = 0
        nbytes = 0
        for rel in rejected:
            try:
                p = jailed(rel)
                stats += 1
                if not p.is_file():
                    continue
                files += 1
                nbytes += p.stat().st_size
            except HTTPException:
                continue
        rows.append({**r, "rejected_files": files, "rejected_bytes": nbytes})
    rows.sort(key=lambda r: (-r["rejected"], r["id"]))
    _death_row_cache = (key, rows)
    ghosts = _death_ghosts(verdicts, idx)
    walk_ms = (time.monotonic() - t0) * 1000.0
    log.info("death-row walk: %d rows, %d member stats, %.0f ms",
             len(rows), stats, walk_ms)
    return rows, ghosts, walk_ms, False


@router.get("/death-row")
def death_row(include_archived: int = 0):
    """Mass-commit summary: every majority-rejected resolved family with
    honest rejected-file counts AND bytes (stat of each rejected member
    still on disk — same size source the deletion view shows). Cached on
    the index:ledger key; the first walk after a change stats /mnt.
    Rows with ZERO rejected files left on disk are residue: hidden unless
    include_archived=1 (mirrors /families). Dismissed rows never list."""
    idx = _index()
    rows, ghosts, walk_ms, cached = _death_row_stats(idx)
    # Ghost annotation (2026-10-09f): honest on-disk counts per family (all
    # members, not just the still-rejected ones the byte walk stats).
    for r in rows:
        g = ghosts.get(r["id"], {})
        r["on_disk"] = g.get("on_disk", 0)
        r["archived"] = r["on_disk"] == 0
    shown = rows if include_archived else [
        r for r in rows if r["rejected_files"] > 0]
    return {
        "items": shown,
        "families": len(shown),
        "total_files": sum(r["rejected_files"] for r in shown),
        "total_bytes": sum(r["rejected_bytes"] for r in shown),
        "hidden_zero_file": len(rows) - len(shown),
        "walk_ms": round(walk_ms, 1),
        "cached": cached,
    }


class DismissBody(BaseModel):
    families: list[str] = []
    zero_file: bool = False     # also dismiss every row with no files left


@router.post("/death-row/dismiss")
def death_row_dismiss(body: DismissBody):
    """Retire death-row rows (bookkeeping only — nothing unlinks, no
    manifest writes). One append-only ledger tombstone per family; the
    latest-wins reader flags the real latest verdict (see _verdicts), so
    history survives and the next real verdict/re-open revives the family.
    Ids are validated against live death-row membership like commit."""
    live = {r["id"]: r for r in _death_row_stats(_index())[0]}
    targets = list(dict.fromkeys(body.families))
    if not targets and not body.zero_file:
        raise HTTPException(400, "no families")
    bad = [f for f in targets if not FAMILY_ID_RE.match(f) or f not in live]
    if bad:
        raise HTTPException(400, f"not death-row families: {bad[:3]}")
    if body.zero_file:
        targets += [fid for fid, r in live.items()
                    if r["rejected_files"] == 0 and fid not in targets]
    if not targets:
        return {"dismissed": 0}
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    _append_ledger([{"ts": ts, "family": fid,
                     "death_row_dismissed": True,
                     "signal": "dismissed"} for fid in targets])
    return {"dismissed": len(targets)}


class DeathRowBody(BaseModel):
    families: list[str]
    expected_files: int | None = None


@router.post("/death-row/commit")
def death_row_commit(body: DeathRowBody, request: Request = None):
    """Mass enqueue: every still-rejected member of the given (validated
    majority-rejected) families -> the EXISTING Pending Delete manifest.
    Nothing unlinks here — /api/pending/confirm stays the only destructive
    endpoint. Missing files (already promoted/pardoned/vanished) are skipped
    and counted, never invented. expected_files is an optimistic guard so a
    stale button label cannot enqueue a different set than confirmed."""
    from .pending import _audit, _load, _save, manifest_lock
    if not body.families:
        raise HTTPException(400, "no families")
    dr = {r["id"]: r for r in _death_row_rows()}
    bad = [f for f in body.families if not FAMILY_ID_RE.match(f) or f not in dr]
    if bad:
        raise HTTPException(400, f"not majority-rejected families: {bad[:3]}")
    verdicts = _verdicts()
    batch: dict[str, str] = {}          # rel path -> family id (dedupe)
    for fid in dict.fromkeys(body.families):
        for p, v in (verdicts.get(fid, {}).get("members") or {}).items():
            if v == "rejected":
                batch.setdefault(p.replace("\\", "/"), fid)
    existing: list[str] = []
    missing = 0
    for rel in batch:
        try:
            p = jailed(rel)
            if not p.is_file():
                missing += 1
                continue
        except HTTPException:
            missing += 1
            continue
        existing.append(rel)
    if body.expected_files is not None and len(existing) != body.expected_files:
        raise HTTPException(
            409, f"death row changed — {len(existing)} files on disk, "
                 f"button showed {body.expected_files}")
    with manifest_lock:
        m = _load()
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        added = already = 0
        added_keys: list[str] = []
        for rel in existing:
            try:
                key = jailed(rel).resolve().relative_to(
                    _gallery_mod.GALLERY_ROOT.resolve()).as_posix()
            except (HTTPException, OSError, ValueError):
                key = rel  # dupe-pool-only member: keep dupe-relative key
            if key not in m:
                m[key] = now
                added += 1
                added_keys.append(key)
            else:
                already += 1
        _save(m)
    _audit("death_row_commit", added_keys, request)
    return {"added": added, "already_pending": already, "missing": missing,
            "count": len(m), "families": len(set(body.families)),
            "bytes": sum(jailed(rel).stat().st_size for rel in existing
                         if jailed(rel).is_file())}


def _is_death_row(fid: str, fam_verdict: dict) -> bool:
    """True when fid is a majority-rejected resolved family in the
    index — the _death_row_rows membership predicate, O(1) verdict
    math plus the cached index id set."""
    if not fam_verdict or fam_verdict.get("death_row_dismissed"):
        return False
    kept = rejected = 0
    for val in (fam_verdict.get("members") or {}).values():
        if val == "kept":
            kept += 1
        elif val == "rejected":
            rejected += 1
    if not (rejected > 0 and rejected >= kept):
        return False
    return fid in {f["id"] for f in _index()["families"]}


@router.get("/families/{fid}")
def family_detail(fid: str):
    fam = _load_family(fid)
    verdicts = _verdicts()
    members = []
    # Single resolution pass (2026-10-08n): ONE jailed()+stat per member —
    # the old code resolved every member twice (explicit jail +
    # _missing_member's own resolve), doubling /mnt latency on this path.
    for m in fam.get("members", []):
        v = _member_view(m)
        try:
            p = jailed(v["path"])
        except HTTPException:
            v["thumb"] = None
            v["jailed"] = True
            v["exists"] = False
            v["source"] = {"kind": "none",
                           "reason": "member path escapes the dupe jail "
                                     "— cannot resolve a source folder"}
        else:
            v["source"] = _member_source(m, p)
            # ONE stat: existence + thumb fingerprint together (was
            # is_file() then _fingerprint's own stat — two /mnt
            # round-trips per member on the between-families path).
            try:
                st = p.stat()
                v["exists"] = _stat.S_ISREG(st.st_mode)
            except OSError:
                v["exists"] = False
            if v["exists"]:
                v["thumb"] += f"&v={st.st_mtime_ns}-{st.st_size}"
            else:
                v["thumb"] = None
        members.append(v)
    # Ghost states (2026-10-09f): detail members carry their resolved state
    # + historical verdict so chips render there too (read-only signals).
    # member_state reuses the existence just probed above instead of
    # _member_state's own jailed()+stat per member (2026-12-12).
    vmap = (verdicts.get(fid, {}).get("members") or {})
    for v in members:
        v["verdict"] = vmap.get(v["path"])
        v["member_state"] = ("disk" if v.get("exists")
                             else "library" if v["path"] in _library_lookup()
                             else "deleted")
    fam_verdict = verdicts.get(fid, {})
    note = fam_verdict.get("note", "")
    if not note:
        # Carry the last note any verdict left on this family. Via the
        # cached _history — the old reversed-read_text scan re-parsed
        # the WHOLE ledger on every detail whose latest entry had no
        # note (the common case), a second full parse per family open.
        for e in reversed(_history().get(fid, [])):
            if e.get("note"):
                note = e["note"]
                break
    return {
        "id": fam.get("id", fid),
        "created": fam.get("created"),
        "root": str(DUPE_ROOT),
        "state": _family_state(fid, verdicts),
        # Death-row rehydration (2026-10-09b): a majority-rejected resolved
        # family detail carries the flag so the client treats the historical
        # verdict map as the CURRENT UNCOMMITTED DRAFT (normal zoom/commit
        # flow) instead of the read-only committed view.
        # Majority-rejected predicate inline (2026-12-12): building
        # every death row — which also re-read the whole index — just
        # to test membership cost more than the rest of detail. Same
        # predicate as _death_row_rows, index membership included.
        "rehydrated": _is_death_row(fid, fam_verdict),
        # Lifecycle (Task 4): tombstone flag + re-open draft marker; a
        # re-opened family hands back the last DECIDED verdict map so the
        # client can seed the new draft (history itself is never edited).
        "dismissed": bool(fam_verdict.get("death_row_dismissed")),
        "reopened": bool(fam_verdict.get("reopened")),
        "prior_verdicts": _prior_decided(fid) if fam_verdict.get("reopened") else {},
        "members": [{k: v for k, v in m.items() if k != "_p"} for m in members],
        "edges": fam.get("edges", []),
        "proposed_merge": _proposal_detail(fam),
        "related": [
            {"family": r.get("related_family"), "tier": r.get("tier"),
             "distance": r.get("distance")}
            for r in fam.get("related", []) if r.get("related_family")
        ],
        "verdict": fam_verdict.get("members", {}),
        "note": note,
        "meld": _latest_meld(fid),
        "verdicts": {m["path"]: fam_verdict.get("members", {}).get(m["path"])
                     for m in members},
    }


def _proposal_detail(fam: dict) -> dict | None:
    """Proposal annotation + a client-shaped matched-member view so the UI can
    render the side-by-side without a second lookup. None for plain families."""
    pm = fam.get("proposed_merge")
    if not pm:
        return None
    out = dict(pm)
    mp = str(pm.get("matched_member", "")).replace("\\", "/")
    if mp:
        out["matched"] = _member_view({"path": mp})
        try:
            jailed(mp)
        except HTTPException:
            out["matched"]["thumb"] = None
    return out


def _prior_decided(fid: str) -> dict:
    """members map of the newest ledger entry that actually decided
    something (kept/rejected) — what a re-opened family was committed as."""
    for e in reversed(_history().get(fid, [])):
        m = e.get("members") or {}
        if any(v in ("kept", "rejected") for v in m.values()):
            return m
    return {}


@router.post("/families/{fid}/reopen")
def reopen_family(fid: str):
    """Re-open a committed family for review: appends ONE new draft entry
    (empty verdict map, reopened flag). Ledger stays append-only — the old
    verdict entries are untouched and still readable; latest-wins puts the
    family back in the unresolved queue."""
    _load_family(fid)  # 400/404
    if _family_state(fid) != "resolved":
        raise HTTPException(409, "family is not committed")
    entry = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "family": fid, "members": {}, "reopened": True,
    }
    _append_ledger([entry])
    return {"ok": True, "state": _family_state(fid, {fid: entry})}


STRICT_TIERS = {"exact", "pixel-identical", "near-identical"}


def _edge_members(ed: dict, members: list[str]) -> tuple[str, str] | None:
    """Edge -> (path_a, path_b) against a normalized member list. Real family
    files index members by position; the test fixtures (and possibly older
    trees) use paths. Accept both; anything unresolvable -> None."""
    out = []
    for k in ("a", "b"):
        v = ed.get(k)
        if isinstance(v, bool):
            return None
        if isinstance(v, int) and 0 <= v < len(members):
            out.append(members[v])
        elif isinstance(v, str):
            n = v.replace("\\", "/")
            if n not in members:
                return None
            out.append(n)
        else:
            return None
    return (out[0], out[1]) if len(out) == 2 and out[0] != out[1] else None


def _signals(fam: dict, history: list[dict]) -> dict:
    """Verdict-history signals for one family. READ-ONLY: nothing here
    touches files or the ledger. Duel history is NOT part of this — the
    duel-curator's .duel-curator/state.json does not exist on this host and
    its per-ROOT rel paths are not path-addressable to dupe members, so the
    second curation signal here is the operator's prior verdict history."""
    members = [m["path"].replace("\\", "/") for m in fam.get("members", [])]
    # Per-member aggregate over the whole append-only history.
    per = {p: {"kept": 0, "rejected": 0, "odds": 0, "last": None,
               "entries": 0}
           for p in members}
    for e in history:
        touched = set()
        for p, v in (e.get("members") or {}).items():
            p = p.replace("\\", "/")
            if p in per and v in ("kept", "rejected", "odds"):
                per[p][v] += 1
                per[p]["last"] = v
                touched.add(p)
        for p in touched:
            per[p]["entries"] += 1
    latest = history[-1] if history else None

    # Pair conflicts: a strict hash edge (pixel-identical/exact/near-identical)
    # whose endpoints carry DISAGREEING last verdicts — the human split what
    # the hashes call the same picture.
    conflicts = []
    conflict_members: set[str] = set()
    for ed in fam.get("edges", []):
        if ed.get("tier") not in STRICT_TIERS:
            continue
        pair = _edge_members(ed, members)
        if not pair:
            continue
        a, b = pair
        la, lb = per[a]["last"], per[b]["last"]
        if la and lb and la != lb:
            conflicts.append({
                "a": a, "b": b, "tier": ed.get("tier"),
                "detail": f"verdict history favors {a} ({la}) over {b} ({lb}) "
                          f"but hashes call them {ed.get('tier')}",
            })
            conflict_members.update(pair)

    # Suggestion — ONLY on strong agreement, never applied automatically:
    # the last DECIDED entry kept exactly one member and rejected the rest,
    # every kept↔rejected pair the family has an edge for is a strict tier,
    # AND the family is back in review (latest entry missing or all-deferred).
    # A decided latest entry means the family is resolved/committed, where
    # Apply has no draft to fill — the suggestion belongs to the re-review.
    suggestion = None
    latest_decided = None
    for e in reversed(history):
        if any(v in ("kept", "rejected")
               for v in (e.get("members") or {}).values()):
            latest_decided = e
            break
    # odds members (2026-12-10) don't hold the family in review: an entry
    # whose only non-odds verdicts are deferred still counts as all-deferred.
    latest_all_deferred = (
        latest is not None and bool(latest.get("members"))
        and all(v == "deferred" for v in (latest["members"] or {}).values()
                if v != "odds"))
    in_review = history and (latest is None or latest_all_deferred)
    if latest_decided and in_review and not conflicts:
        lm = {p.replace("\\", "/"): v
              for p, v in (latest_decided.get("members") or {}).items()
              if v in ("kept", "rejected")}
        keeps = [p for p in members if lm.get(p) == "kept"]
        rejects = [p for p in members if lm.get(p) == "rejected"]
        if len(keeps) == 1 and rejects:
            k = keeps[0]
            # Suppressed above when any strict kept↔rejected edge contradicts
            # the split — strong disagreement shows the disagreement instead
            # of a suggestion (design rule: never fuse, never auto-apply).
            # Apply only fills the DRAFT; nothing persists until Commit.
            suggestion = {
                "keep": k,
                "reject": rejects,
                "label": f"keep {Path(k).name}, reject rest",
                "history_entries": len(history),
            }

    return {
        "members": per,
        "conflicts": conflicts,
        "conflict": bool(conflicts),
        "conflict_members": sorted(conflict_members),
        "suggestion": suggestion,
        "history_entries": len(history),
        "duel_history": "unavailable — no path-addressable duel record exists",
    }


@router.get("/families/{fid}/signals")
def family_signals(fid: str):
    """Lazy per-detail signal computation — never on the listing path."""
    fam = _load_family(fid)
    return _signals(fam, _history().get(fid, []))


class SignalEventBody(BaseModel):
    family: str
    event: str
    detail: str = ""


@router.post("/signals/event")
def signal_event(body: SignalEventBody):
    """Suggestion/conflict telemetry: shown / applied / dismissed / override.
    Append-only JSONL, gitignored — manual overrides are calibration data
    (spec: 'every manual override of a signal's suggestion is data')."""
    if not FAMILY_ID_RE.match(body.family):
        raise HTTPException(400, "bad family id")
    if body.event not in SIGNAL_EVENTS:
        raise HTTPException(400, f"event must be one of {sorted(SIGNAL_EVENTS)}")
    entry = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "family": body.family,
        "event": body.event,
        "detail": body.detail[:500],
    }
    SIGNALS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with SIGNALS_LOG.open("a") as fh:      # append-only by design
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"ok": True}


class VerdictBody(BaseModel):
    members: dict[str, str]          # path -> kept|rejected|melded|deferred
    note: str = ""
    # ADDITIVE (2026-10-08c, Sift): optional path -> 1-based pick rank. The
    # members verdict stays a plain string; readers must tolerate ranks being
    # absent on any entry (older ledger lines never carry it).
    ranks: dict[str, int] = {}
    # ADDITIVE (2026-12-09, proposal flow): on a MELDED proposal ruling, move
    # the proposal's staging file(s) into the target family's canonical
    # directory. Default OFF — preserves the historical ledger-only behavior.
    move_into_family: bool = False


@router.post("/families/{fid}/verdict")
def post_verdict(fid: str, body: VerdictBody):
    fam = _load_family(fid)  # 404 on unknown family
    known = {m["path"].replace("\\", "/") for m in fam.get("members", [])}
    clean = {}
    for path, verdict in body.members.items():
        rel = path.replace("\\", "/")
        if rel not in known:
            raise HTTPException(400, f"path not a family member: {path}")
        if verdict not in VERDICTS:
            raise HTTPException(400, f"verdict must be one of {sorted(VERDICTS)}")
        clean[rel] = verdict
    if not clean:
        raise HTTPException(400, "empty verdict set")
    clean_ranks: dict[str, int] = {}
    for path, rank in (body.ranks or {}).items():
        rel = path.replace("\\", "/")
        if rel not in clean:
            raise HTTPException(400, f"rank path not in verdict members: {path}")
        if not isinstance(rank, int) or rank < 1:
            raise HTTPException(400, "ranks must be 1-based positive ints")
        clean_ranks[rel] = rank
    entry = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "family": fid,
        "members": clean,
        "note": body.note,
    }
    if clean_ranks:
        entry["ranks"] = clean_ranks   # additive; absent on non-sift verdicts
    _append_ledger([entry])
    proposal_out = None
    if fam.get("proposed_merge"):
        proposal_out = _apply_proposal(fid, fam, body.move_into_family)
    # State from the entry just appended (2026-12-12): it IS the
    # latest entry, so _family_state(fid) here only re-parsed the
    # whole ledger to rediscover it — on every mark, not just commit.
    return {"ok": True, "state": _family_state(fid, {fid: entry}),
            "entry": entry, "proposal": proposal_out}


# Mass-resolve (2026-12-11): listing-level bulk triage. One submit rules
# many whole families Odd (every member odds — dissolve) or Approve
# (every member kept — affirm). Semantics mirror post_verdict exactly:
# one append-only ledger entry per family, same shape, state derived by
# _family_state; neither verdict deletes files, so no send-pending.
# Per-family failures are reported, never silently partial.
BULK_RESOLVE_MAX = 200


class BulkResolveBody(BaseModel):
    family_ids: list[str]
    verdict: str                     # "odds" | "approve"


@router.post("/bulk-resolve")
def bulk_resolve(body: BulkResolveBody):
    if body.verdict not in ("odds", "approve"):
        raise HTTPException(400, "verdict must be odds|approve")
    if not body.family_ids:
        raise HTTPException(400, "empty family list")
    if len(body.family_ids) > BULK_RESOLVE_MAX:
        raise HTTPException(
            400, f"too many families (max {BULK_RESOLVE_MAX} per submit)")
    member_verdict = "odds" if body.verdict == "odds" else "kept"
    idx_ids = {f["id"] for f in _index()["families"]}
    verdicts = _verdicts()
    # dedupe, preserving submit order — a repeated id resolves once
    seen: set[str] = set()
    ordered = [fid for fid in body.family_ids
               if not (fid in seen or seen.add(fid))]
    resolved: list[str] = []
    failed: list[dict] = []
    entries: list[dict] = []
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for fid in ordered:
        if not FAMILY_ID_RE.match(fid):
            failed.append({"id": fid, "reason": "bad family id"})
            continue
        if fid not in idx_ids:
            failed.append({"id": fid, "reason": "unknown family"})
            continue
        if _family_state(fid, verdicts) != "unresolved":
            failed.append({"id": fid, "reason": "already resolved"})
            continue
        try:
            fam = _load_family(fid)
        except HTTPException as e:
            failed.append({"id": fid, "reason": str(e.detail)})
            continue
        if fam.get("proposed_merge"):
            failed.append({"id": fid,
                           "reason": "proposal families are ruled individually"})
            continue
        members = {m["path"].replace("\\", "/"): member_verdict
                   for m in fam.get("members", []) if m.get("path")}
        if not members:
            failed.append({"id": fid, "reason": "family has no members"})
            continue
        entries.append({"ts": ts, "family": fid, "members": members,
                        "note": "mass-resolve"})
        resolved.append(fid)
    _append_ledger(entries)
    return {"ok": True, "verdict": body.verdict,
            "resolved": resolved, "failed": failed}


# Odds release (2026-12-12 family view): the un-bar. Odds means
# "never pair again" — members are ledger-barred from every future
# scan (dupe_scan.ledger_barring) and claimed by their family file.
# Alexander marked families Odd reading it as "separate this pairing",
# so release must exist and be bulk-able. Semantics (pinned):
#   * ledger: one append-only entry per family,
#     {"ts","family","members":{path:"released"},"signal":"release"}.
#     The fold (ledger_barring + _apply_verdict_entry + calibrate)
#     cancels ONLY odds barring; kept/rejected/melded claims on the
#     same file stand, and a later decision re-bars.
#   * materialisation: released members leave the family file, so
#     family_member_paths no longer claims them and the next scan
#     re-pools them. An all-odds family retires whole (file + index
#     row removed — the dissolved family). A mixed family keeps its
#     remaining members in place under the same id (edges remapped,
#     index row updated; a single remaining member stays as a
#     singleton family rather than stranding a kept claim).
#   * eligibility: the family's latest entry must carry >=1 odds
#     member still in the family file. Anything else is reported
#     per-family, never silently skipped.
BULK_RELEASE_MAX = 200


def _release_one(fid: str, verdicts: dict, idx: dict, ts: str):
    """Release one family's odds members. Mutates idx (caller writes
    it back once) and the family file; returns (detail, ledger_entry)
    or (None, reason)."""
    from backend import cluster_engine as ce
    try:
        fam = _load_family(fid)
    except HTTPException as e:
        return None, str(e.detail)
    latest = (verdicts.get(fid, {}).get("members") or {})
    members = [m for m in fam.get("members", []) if isinstance(m, dict)]
    odds_idx = {i for i, m in enumerate(members)
                if latest.get(str(m.get("path", "")).replace("\\", "/"))
                == "odds"}
    if not odds_idx:
        return None, "no odds-ruled members to release"
    odds_paths = [str(members[i]["path"]).replace("\\", "/")
                  for i in sorted(odds_idx)]
    keep_idx = set(range(len(members))) - odds_idx
    remaining, edges = ce._prune_members(
        members, fam.get("edges") or [], keep_idx)
    retired = not remaining
    if retired:
        try:
            _family_path(fid).unlink()
        except OSError:
            pass
        ce._replace_index_row(idx, fid, [])
    else:
        tiers = sorted({e["tier"] for e in edges if e.get("tier")})
        fam = {**fam, "members": remaining, "edges": edges,
               "tiers": tiers,
               "library_matches": sum(
                   1 for m in remaining if m.get("library_match")),
               "released_members": list(
                   fam.get("released_members") or []) + odds_paths}
        (DUPE_DATA / "families" / f"{fid}.json").write_text(
            json.dumps(fam, indent=1))
        row = {"id": fid, "size": len(remaining), "tiers": tiers,
               "first_member": remaining[0].get("path", ""),
               "authored": fam.get("authored", False),
               "source": fam.get("source", ""),
               "library_matches": fam["library_matches"]}
        if fam.get("proposed_merge"):
            pm = fam["proposed_merge"]
            row["proposed_merge"] = {
                "family_id": pm.get("family_id"),
                "distance": pm.get("distance")}
        ce._replace_index_row(idx, fid, [row])
    entry = {"ts": ts, "family": fid,
             "members": {p: "released" for p in odds_paths},
             "signal": "release",
             "note": "odds released — members may re-pool"}
    detail = {"id": fid, "members": odds_paths, "retired": retired,
              "remaining": len(remaining)}
    return detail, entry


class BulkReleaseBody(BaseModel):
    family_ids: list[str]


@router.post("/bulk-release")
def bulk_release(body: BulkReleaseBody):
    """Bulk Odds release over selected committed families. Mirrors
    bulk-resolve: dedupe preserving order, per-family
    released/failed reporting, one ledger append, one index write."""
    if not body.family_ids:
        raise HTTPException(400, "empty family list")
    if len(body.family_ids) > BULK_RELEASE_MAX:
        raise HTTPException(
            400, f"too many families (max {BULK_RELEASE_MAX} per submit)")
    from backend import cluster_engine as ce
    idx = copy.deepcopy(_index())
    idx_ids = {f["id"] for f in idx["families"]}
    verdicts = _verdicts()
    seen: set[str] = set()
    ordered = [fid for fid in body.family_ids
               if not (fid in seen or seen.add(fid))]
    released: list[str] = []
    details: dict[str, dict] = {}
    failed: list[dict] = []
    entries: list[dict] = []
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for fid in ordered:
        if not FAMILY_ID_RE.match(fid):
            failed.append({"id": fid, "reason": "bad family id"})
            continue
        if fid not in idx_ids:
            failed.append({"id": fid, "reason": "unknown family"})
            continue
        detail, entry = _release_one(fid, verdicts, idx, ts)
        if detail is None:
            failed.append({"id": fid, "reason": entry})
            continue
        released.append(fid)
        details[fid] = detail
        entries.append(entry)
    if released:
        ce._write_index(DUPE_DATA, idx)
    _append_ledger(entries)
    return {"ok": True, "released": released, "details": details,
            "failed": failed}


@router.post("/families/{fid}/release")
def release_family(fid: str):
    """Single-family Odds release from the committed detail — same
    core as bulk-release, 409 when nothing is releasable."""
    from backend import cluster_engine as ce
    idx = copy.deepcopy(_index())
    if fid not in {f["id"] for f in idx["families"]}:
        _load_family(fid)          # 400 bad id / 404 no file
        raise HTTPException(404, "unknown family")
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    detail, entry = _release_one(fid, _verdicts(), idx, ts)
    if detail is None:
        raise HTTPException(409, entry)
    ce._write_index(DUPE_DATA, idx)
    _append_ledger([entry])
    return {"ok": True, **detail}


class BulkReopenBody(BaseModel):
    family_ids: list[str]


@router.post("/bulk-reopen")
def bulk_reopen(body: BulkReopenBody):
    """Bulk re-open of committed families (family-view select bar):
    one empty-map draft entry per family, exactly the single
    /reopen shape, per-family reopened/failed reporting."""
    if not body.family_ids:
        raise HTTPException(400, "empty family list")
    if len(body.family_ids) > BULK_RELEASE_MAX:
        raise HTTPException(
            400, f"too many families (max {BULK_RELEASE_MAX} per submit)")
    idx_ids = {f["id"] for f in _index()["families"]}
    verdicts = _verdicts()
    seen: set[str] = set()
    ordered = [fid for fid in body.family_ids
               if not (fid in seen or seen.add(fid))]
    reopened: list[str] = []
    failed: list[dict] = []
    entries: list[dict] = []
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    for fid in ordered:
        if not FAMILY_ID_RE.match(fid):
            failed.append({"id": fid, "reason": "bad family id"})
            continue
        if fid not in idx_ids:
            failed.append({"id": fid, "reason": "unknown family"})
            continue
        if _family_state(fid, verdicts) != "resolved":
            failed.append({"id": fid, "reason": "family is not committed"})
            continue
        entries.append({"ts": ts, "family": fid, "members": {},
                        "reopened": True})
        reopened.append(fid)
    _append_ledger(entries)
    return {"ok": True, "reopened": reopened, "failed": failed}


# ------------------------------------------------- find similar + linking
# (2026-12-12) Nearest-neighbor search from one image across ALL
# fingerprinted images — unclaimed pool, family members, and
# Odds-barred included (his eye is the final resolution and corrects
# Odds mistakes) — plus manual linking of the selection into a true
# family. Universe = family members (hashes in the family JSONs)
# merged with cache.db fingerprint rows (hashes + hashes_v2) by
# resolved absolute path. Cache keys are "<label>:<rel>"; only labels
# whose root is known here (dupe / gather / lib, or an absolute rel)
# resolve to a path — gallery-folder and CLI rootN relative keys are
# counted as unresolvable coverage, never guessed. Coverage limit is
# stated in the response and the UI: only fingerprinted images are
# searchable.
#
# Ranking (pinned): best-channel normalized proximity —
#   score = min(dhash_hamming/64, phash63_hamming/63, (1-style_r)/2)
# over the channels both sides carry; lower is nearer. The winning
# channel + its raw distance ride each result, with all measured
# channel distances alongside. Numpy-vectorized over the cached
# universe arrays; badges are computed per request from the ledger.

_similar_cache: tuple[tuple, dict] | None = None


_resolved_root_cache: dict[str, str] = {}


def _resolved_root(root: Path) -> str:
    hit = _resolved_root_cache.get(str(root))
    if hit is None:
        hit = str(root.resolve())
        _resolved_root_cache[str(root)] = hit
    return hit


def _lexical_abs(root: Path, rel: str) -> str:
    """Root + rel without a filesystem resolve per row (100k-row
    universe builds measured ~20s with Path.resolve() each; lexical
    join is the same string for the symlink-free rels scans write).
    Rels containing .. fall back to a real resolve."""
    rel = rel.lstrip("/")
    if ".." in rel.split("/"):
        return str((root / rel).resolve())
    return f"{_resolved_root(root)}/{rel}"


def _cache_key_abs(key: str) -> str | None:
    """cache.db key -> absolute path, or None when the label's root is
    not knowable here (gallery-<bank>-<hash> folder scans, CLI rootN
    relative keys). Absolute rels and label-less canonical rows
    resolve as themselves / under the dupe root."""
    from backend import dupe_scan as engine
    key = str(key).replace("\\", "/")
    if ":" in key:
        label, rel = key.split(":", 1)
        if Path(rel).is_absolute():
            return rel
        if label == "dupe":
            return _lexical_abs(DUPE_ROOT, rel)
        if label == "gather":
            return _lexical_abs(Path(engine.DEFAULT_GATHER_ROOT), rel)
        if label == "lib":
            from .library import LIBRARY_ROOT
            return _lexical_abs(LIBRARY_ROOT, rel)
        return None
    if Path(key).is_absolute():
        return key
    return _lexical_abs(DUPE_ROOT, key)


def _stored_form(abs_path: str) -> str:
    """Member-path form for an absolute path: dupe-relative inside the
    dupe root, absolute elsewhere (the family-file convention).
    Lexical prefix check — called per universe entry."""
    root = _resolved_root(DUPE_ROOT)
    if abs_path.startswith(root + "/"):
        return abs_path[len(root) + 1:]
    return abs_path


def _similar_universe() -> dict:
    """Fingerprinted-image universe, cached on (index, cache.db) file
    keys. Entries merge by resolved absolute path; hashes_v2 rows add
    phash63 + the coarse style signature family JSONs don't carry."""
    global _similar_cache
    import numpy as np
    from backend import cluster_engine as ce
    from .library import LIBRARY_ROOT as _lib_root
    key = (str(DUPE_ROOT), str(DUPE_DATA), str(_lib_root),
           _file_key(DUPE_DATA / "index.json"),
           _file_key(DUPE_DATA / "cache.db"))
    if _similar_cache and _similar_cache[0] == key:
        return _similar_cache[1]
    entries: dict[str, dict] = {}
    member_of: dict[str, list[str]] = {}
    fam_members: dict[str, list[dict]] = {}
    proposal_fids: set[str] = set()

    def entry(ap: str) -> dict:
        return entries.setdefault(ap, {
            "abs": ap, "stored": _stored_form(ap), "dhash": None,
            "phash": None, "phash63": None, "coarse": None,
            "root": None, "sources": set()})

    try:
        rows = _index()["families"]
    except HTTPException:
        rows = []
    for row in rows:
        fid = row.get("id")
        try:
            fam = json.loads(
                (DUPE_DATA / "families" / f"{fid}.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        members = [m for m in fam.get("members", [])
                   if isinstance(m, dict) and m.get("path")]
        fam_members[fid] = members
        if fam.get("proposed_merge") or row.get("proposed_merge"):
            proposal_fids.add(fid)
        for m in members:
            ap = ce._abs_of(m, DUPE_ROOT)
            if not ap:
                continue
            member_of.setdefault(ap, [])
            if fid not in member_of[ap]:
                member_of[ap].append(fid)
            e = entry(ap)
            e["stored"] = str(m["path"]).replace("\\", "/")
            e["sources"].add("family")
            if m.get("root"):
                e["root"] = m["root"]
            for field in ("dhash", "phash", "phash63"):
                v = ce._hex_int(m.get(field))
                if v is not None and e[field] is None:
                    e[field] = v
    cache_rows = 0
    unresolvable = 0
    db = DUPE_DATA / "cache.db"
    if db.is_file():
        import sqlite3
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                tables = {r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                from backend import dupe_scan as engine
                if "hashes" in tables:
                    for k, dh, ph in con.execute(
                            "SELECT path, dhash, phash FROM hashes"):
                        cache_rows += 1
                        ap = _cache_key_abs(k)
                        if ap is None:
                            unresolvable += 1
                            continue
                        e = entry(ap)
                        e["sources"].add("cache")
                        if dh is not None and e["dhash"] is None:
                            e["dhash"] = engine._from_s64(dh)
                        if ph is not None and e["phash"] is None:
                            e["phash"] = engine._from_s64(ph)
                if "hashes_v2" in tables:
                    for k, dh, ph, p63, coarse, schema in con.execute(
                            "SELECT path, dhash, phash, phash63, coarse,"
                            " schema FROM hashes_v2"):
                        if schema != ce.SCHEMA_VERSION:
                            continue      # retired rows prove nothing
                        cache_rows += 1
                        ap = _cache_key_abs(k)
                        if ap is None:
                            unresolvable += 1
                            continue
                        e = entry(ap)
                        e["sources"].add("cache_v2")
                        if dh is not None and e["dhash"] is None:
                            e["dhash"] = engine._from_s64(dh)
                        if ph is not None and e["phash"] is None:
                            e["phash"] = engine._from_s64(ph)
                        if p63 is not None and e["phash63"] is None:
                            e["phash63"] = int(p63)
                        if coarse and len(coarse) == ce.COARSE_DIM * 4 \
                                and e["coarse"] is None:
                            e["coarse"] = np.frombuffer(
                                coarse, dtype=np.float32).copy()
            finally:
                con.close()
        except Exception as e:            # a sick cache never kills search
            log.warning("similar: cache.db unreadable: %s", e)
    # only entries with a dhash can be ranked on the universal channel
    usable = [e for e in entries.values() if e["dhash"] is not None]
    usable.sort(key=lambda e: e["abs"])
    n = len(usable)
    universe = {
        "entries": usable,
        "by_abs": {e["abs"]: i for i, e in enumerate(usable)},
        "member_of": member_of,
        "fam_members": fam_members,
        "proposal_fids": proposal_fids,
        "dh": np.array([e["dhash"] for e in usable], dtype=np.uint64),
        "p63": np.array([e["phash63"] or 0 for e in usable],
                        dtype=np.uint64),
        "has_p63": np.array([e["phash63"] is not None for e in usable]),
        "coarse": (np.array([e["coarse"] if e["coarse"] is not None
                             else np.zeros(ce.COARSE_DIM, np.float32)
                             for e in usable], dtype=np.float32)
                   if n else np.zeros((0, ce.COARSE_DIM), np.float32)),
        "has_coarse": np.array([e["coarse"] is not None
                                for e in usable]),
        "coverage": {
            "indexed": n,
            "family_members": sum(len(v) for v in member_of.values()),
            "cache_rows": cache_rows,
            "unresolvable_cache_rows": unresolvable,
            "note": "only fingerprinted images are searchable "
                    "(family members + scan fingerprint caches)",
        },
    }
    _similar_cache = (key, universe)
    return universe


def _rank_neighbors(dh, p63, has_p63, coarse, has_coarse, q: dict,
                    limit: int, exclude_idx: int = -1):
    """Best-channel normalized proximity (see block comment), numpy
    over the whole universe. Returns (indices, scores, dhash_dists,
    phash63_dists, style_rs, channels) for the nearest `limit`."""
    import numpy as np
    from backend import cluster_engine as ce
    n = len(dh)
    if n == 0 or limit <= 0:
        return [], [], [], [], [], []
    dd = ce._popcount(np.asarray(dh, dtype=np.uint64)
                      ^ np.uint64(q["dhash"]))
    scores = dd.astype(np.float64) / 64.0
    channels = np.zeros(n, dtype=np.int8)          # 0 dhash
    pd = np.full(n, -1, dtype=np.int32)
    if q.get("phash63") is not None:
        pd = ce._popcount(np.asarray(p63, dtype=np.uint64)
                          ^ np.uint64(q["phash63"]))
        cand = np.where(has_p63, pd.astype(np.float64) / 63.0, np.inf)
        better = cand < scores
        scores = np.where(better, cand, scores)
        channels = np.where(better, 1, channels)
        pd = np.where(has_p63, pd, -1)
    r = np.full(n, np.nan, dtype=np.float64)
    if q.get("coarse") is not None:
        r = (np.asarray(coarse, dtype=np.float32)
             @ np.asarray(q["coarse"], dtype=np.float32)).astype(np.float64)
        cand = np.where(has_coarse, (1.0 - np.clip(r, -1.0, 1.0)) / 2.0,
                        np.inf)
        better = cand < scores
        scores = np.where(better, cand, scores)
        channels = np.where(better, 2, channels)
        r = np.where(has_coarse, r, np.nan)
    if 0 <= exclude_idx < n:
        scores = scores.copy()
        scores[exclude_idx] = np.inf
    k = min(limit, n)
    order = np.argpartition(scores, k - 1)[:k] if k < n \
        else np.arange(n)
    order = order[np.argsort(scores[order], kind="stable")]
    order = [int(i) for i in order if np.isfinite(scores[i])]
    names = ("dhash", "phash63", "style")
    return (order, [float(scores[i]) for i in order],
            [int(dd[i]) for i in order], [int(pd[i]) for i in order],
            [None if np.isnan(r[i]) else float(r[i]) for i in order],
            [names[int(channels[i])] for i in order])


def _pending_abs() -> set[str]:
    """Pending-delete manifest keys as absolute paths (both the
    gallery-relative and dupe-relative forms resolve)."""
    out: set[str] = set()
    try:
        from .pending import _load
        keys = list(_load().keys())
    except Exception:
        return out
    for k in keys:
        k = str(k).replace("\\", "/")
        if Path(k).is_absolute():
            out.add(str(Path(k).resolve()))
            continue
        out.add(str((DUPE_ROOT / k.lstrip("/")).resolve()))
        try:
            out.add(str((_gallery_mod.GALLERY_ROOT
                         / k.lstrip("/")).resolve()))
        except Exception:
            pass
    return out


def _similar_badge(ap: str, stored: str, exists: bool, universe: dict,
                   verdicts: dict, barring: dict, pending: set,
                   library_lookup: dict) -> dict:
    """Current-state badge + linkability for one search result.
    Priority: rejected (pending-delete risk) > odds-barred > library
    > in-family > claimed (kept/melded in a retired family) >
    unclaimed. Guardrails: rejected and library images are shown for
    the eye but never linkable — a rejected file may be deleted by
    pending-confirm, and Library files are references, never members
    (the library_match principle); proposal-family members are ruled
    individually."""
    from .library import LIBRARY_ROOT
    fids = universe["member_of"].get(ap, [])
    barred = barring.get(ap, set())
    is_pending = ap in pending
    try:
        in_library = Path(ap).resolve().is_relative_to(
            LIBRARY_ROOT.resolve())
    except (OSError, ValueError):
        in_library = False
    if not in_library and not exists and stored in library_lookup:
        in_library = True          # promoted; the dupe copy is gone
    primary = fids[0] if fids else None
    verdict = None
    if primary:
        verdict = (verdicts.get(primary, {}).get("members") or {}).get(
            stored)
    if "rejected" in barred or is_pending:
        state = "rejected"
    elif "odds" in barred:
        state = "odds-barred"
    elif in_library:
        state = "library"
    elif fids:
        state = "in-family"
    elif barred & {"kept", "melded"}:
        state = "claimed"
    else:
        state = "unclaimed"
    block = None
    if not exists:
        block = "file is missing on disk"
    elif state == "rejected":
        block = ("rejected / pending delete — the file may be deleted; "
                 "un-reject it before linking")
    elif in_library:
        block = "in the Library — references only, never a member"
    elif any(f in universe["proposal_fids"] for f in fids):
        block = "member of a merge-proposal family — rule it there first"
    return {
        "state": state,
        "family_id": primary,
        "family_ids": fids,
        "family_state": (_family_state(primary, verdicts)
                         if primary else None),
        "verdict": verdict,
        "barred_by": sorted(barred),
        "pending": is_pending,
        "library": in_library,
        "linkable": block is None,
        "link_block_reason": block,
    }


@router.get("/similar")
def similar(path: str, limit: int = 60, bank: str = ""):
    """Nearest neighbors of one image across the fingerprinted
    universe, Odds-barred included. The query image itself is
    excluded; same-file entries dedupe by resolved path in the
    universe merge. Dead files are dropped after an overfetch and
    counted in coverage.dropped_missing.

    Query forms: a stored member path (dupe-relative or absolute
    under a member root), a cache key (lib:<rel> for a Library
    final — searchable as query, never linkable as member), or a
    gallery bank-relative path with bank=<id> (Gallery viewer entry
    point, 2026-12-12). The response carries query.stored_path —
    the member-path form include-query/manual-link must use."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    if limit < 1:
        raise HTTPException(400, "limit must be >= 1")
    limit = min(limit, 200)
    universe = _similar_universe()
    if bank:
        # Gallery viewer: path is bank-relative; resolve it under the
        # named bank root, then let the normal jail discipline judge
        # the absolute form (bank roots are member roots).
        b = _gallery_mod.bank_by_id(bank)
        if b is None:
            raise HTTPException(404, f"unknown gallery bank: {bank}")
        rel = str(path).replace("\\", "/")
        if Path(rel).is_absolute() or ".." in rel.split("/"):
            raise HTTPException(400, "path escapes the gallery bank")
        path = str((Path(b["root"]) / rel.lstrip("/")).resolve())
    # query fingerprint: universe first, else hash the file itself.
    # Cache-key forms (lib:/dupe:/gather:<rel>) resolve through the
    # key map FIRST — jailed() would otherwise read "lib:lib.png" as
    # a dupe-relative filename and miss the universe entirely.
    q_abs = None
    if ":" in str(path) and not Path(path).is_absolute():
        q_abs = _cache_key_abs(path)
    if q_abs is None:
        try:
            q_abs = str(jailed(path).resolve())
        except HTTPException:
            q_abs = _cache_key_abs(path) or str(Path(path).resolve()) \
                if Path(path).is_absolute() else None
    q = None
    q_idx = -1
    via = None
    if q_abs and q_abs in universe["by_abs"]:
        q_idx = universe["by_abs"][q_abs]
        e = universe["entries"][q_idx]
        q = {"dhash": e["dhash"], "phash": e["phash"],
             "phash63": e["phash63"], "coarse": e["coarse"]}
        via = "fingerprint cache"
    else:
        try:
            p = jailed(path)
        except HTTPException:
            raise HTTPException(
                400, "query image is not fingerprinted and not "
                     f"reachable in the dupe jail: {path}")
        if not p.is_file():
            raise HTTPException(
                404, "query image is not fingerprinted and not on disk")
        h = ce.hash_file_v2(p)
        q = {"dhash": h["dhash"], "phash": h["phash"],
             "phash63": int(h["phash63"]), "coarse": h["coarse"]}
        q_abs = str(p.resolve())
        via = "hashed on demand"
    over = max(limit * 3, limit + 20)
    idxs, scores, dds, pds, rs, channels = _rank_neighbors(
        universe["dh"], universe["p63"], universe["has_p63"],
        universe["coarse"], universe["has_coarse"], q, over,
        exclude_idx=q_idx)
    verdicts = _verdicts()
    barring = engine.ledger_barring(LEDGER, DUPE_ROOT)
    pending = _pending_abs()
    library_lookup = _library_lookup()
    results = []
    dropped_missing = 0
    for i, score, dd, pd, r, channel in zip(
            idxs, scores, dds, pds, rs, channels):
        if len(results) >= limit:
            break
        e = universe["entries"][i]
        if e["abs"] == q_abs:
            continue
        exists = Path(e["abs"]).is_file()
        if not exists:
            dropped_missing += 1
            continue
        badge = _similar_badge(e["abs"], e["stored"], exists, universe,
                               verdicts, barring, pending, library_lookup)
        thumb = None
        try:
            p = jailed(e["stored"])
            if p.is_file():
                thumb = (f"/api/dupe/thumb?path="
                         f"{quote(e['stored'], safe='')}")
                st = p.stat()
                thumb += f"&v={st.st_mtime_ns}-{st.st_size}"
        except HTTPException:
            thumb = None           # library/outside-jail: badge explains
        distance = (dd if channel == "dhash"
                    else pd if channel == "phash63"
                    else round(r, 4))
        results.append({
            "path": e["stored"], "abs_path": e["abs"],
            "name": Path(e["abs"]).name, "thumb": thumb,
            "channel": channel, "distance": distance,
            "score": round(score, 6),
            "distances": {"dhash": dd,
                          "phash63": pd if pd >= 0 else None,
                          "style_r": round(r, 4) if r is not None else None},
            "exists": exists, **badge,
        })
    return {
        "query": {"path": path, "abs_path": q_abs,
                  "stored_path": _stored_form(q_abs) if q_abs else path,
                  "fingerprinted_via": via},
        "results": results,
        "coverage": {**universe["coverage"],
                     "dropped_missing": dropped_missing},
    }


class ManualLinkBody(BaseModel):
    paths: list[str]
    family_id: str = ""          # add to this family; "" = new family
    anchor_path: str = ""        # edge anchor (usually the query image)
    landing: str = "kept"        # kept (his eye judged) | queue


def _manual_tier(dd, pd64, p63d, r) -> str:
    """Tier for a manual edge from its measured distances; "manual"
    when no hash tier credibly applies (the eye asserted it anyway)."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    if dd == 0 and pd64 == 0:
        return "exact"
    if dd is not None and pd64 is not None and dd <= engine.T1_DHASH \
            and pd64 <= engine.T1_PHASH_MAX:
        return "near-identical"
    if (dd is not None and dd <= ce.DHASH_TOL) or \
            (p63d is not None and p63d <= ce.PHASH63_TOL) or \
            (dd is not None and pd64 is not None
             and pd64 <= engine.T2_MIN and dd <= engine.T2_DHASH_MAX):
        return "regional"
    if r is not None and r >= ce.STYLE_MIN:
        return "style"
    return "manual"


@router.post("/manual-link")
def manual_link(body: ManualLinkBody):
    """Manually link selected images into a true family (add to
    family_id, or form a new family from the selection). Materialises
    a NEW content-derived family id over the final member set (members
    verbatim where they already were family members; manual edges
    synthesised from measured distances, mode/signal "manual").
    Source families lose pulled members (pruned in place; dissolving
    under 2 per #66), the target family is superseded by the new id,
    and ledger entries land on every side: implied Odds releases,
    source manual-link entries, target superseded entry, and the new
    family's landing entry (kept by default — his eye judged — or an
    empty map sending it to the unresolved queue). Atomic validation:
    any ineligible path blocks the whole link with reasons."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    if body.landing not in ("kept", "queue"):
        raise HTTPException(400, "landing must be kept|queue")
    if not body.paths:
        raise HTTPException(400, "empty selection")
    universe = _similar_universe()
    verdicts = _verdicts()
    barring = engine.ledger_barring(LEDGER, DUPE_ROOT)
    pending = _pending_abs()
    library_lookup = _library_lookup()
    idx = copy.deepcopy(_index())
    idx_ids = {f["id"] for f in idx["families"]}

    target = None
    target_members: list[dict] = []
    if body.family_id:
        if body.family_id not in idx_ids:
            _load_family(body.family_id)      # 400/404 discipline
            raise HTTPException(404, "unknown family")
        target = _load_family(body.family_id)
        if target.get("proposed_merge"):
            raise HTTPException(
                409, "proposal families are ruled individually")
        target_members = [m for m in target.get("members", [])
                          if isinstance(m, dict) and m.get("path")]
    target_abs = {ce._abs_of(m, DUPE_ROOT) for m in target_members}

    # resolve + dedupe the selection by resolved path
    selected: list[dict] = []       # {abs, stored}
    seen_abs: set[str] = set()
    blocked: list[str] = []
    skipped_already: list[str] = []
    for raw in body.paths:
        stored = str(raw).replace("\\", "/")
        try:
            ap = str(jailed(stored).resolve())
        except HTTPException:
            blocked.append(f"{stored} (escapes the dupe jail)")
            continue
        if ap in seen_abs:
            continue               # same file via another path: dedupe
        seen_abs.add(ap)
        if ap in target_abs:
            skipped_already.append(stored)
            continue
        exists = Path(ap).is_file()
        badge = _similar_badge(ap, stored, exists, universe, verdicts,
                               barring, pending, library_lookup)
        if not badge["linkable"]:
            blocked.append(f"{stored} ({badge['link_block_reason']})")
            continue
        selected.append({"abs": ap, "stored": stored})
    if blocked:
        raise HTTPException(
            400, "manual link blocked: " + "; ".join(blocked))
    if body.family_id and not selected:
        raise HTTPException(
            409, "every selected image is already in that family")
    if not body.family_id and len(selected) < 2:
        raise HTTPException(
            400, "a new family needs at least 2 distinct images")

    # member dicts: verbatim from a source family where possible
    def member_dict(ap: str, stored: str) -> dict:
        for fid in universe["member_of"].get(ap, []):
            for m in universe["fam_members"].get(fid, []):
                if ce._abs_of(m, DUPE_ROOT) == ap:
                    return dict(m)
        e = None
        if ap in universe["by_abs"]:
            e = universe["entries"][universe["by_abs"][ap]]
        h = None
        if e is None or e["dhash"] is None or e["phash"] is None:
            h = ce.hash_file_v2(Path(ap))
        st = Path(ap).stat()
        dh = e["dhash"] if e and e["dhash"] is not None else h["dhash"]
        ph = e["phash"] if e and e["phash"] is not None else h["phash"]
        p63 = e["phash63"] if e else None
        if p63 is None and h is not None:
            p63 = int(h["phash63"])
        out = {"path": stored, "abs_path": ap, "size": st.st_size,
               "mtime": int(st.st_mtime), "dhash": engine.hex64(dh),
               "phash": engine.hex64(ph),
               "root": (e or {}).get("root") or "manual"}
        if p63 is not None:
            out["phash63"] = engine.hex64(p63)
        return out

    def fingerprint(ap: str) -> dict:
        if ap in universe["by_abs"]:
            e = universe["entries"][universe["by_abs"][ap]]
            if e["dhash"] is not None:
                return {"dhash": e["dhash"], "phash": e["phash"],
                        "phash63": e["phash63"], "coarse": e["coarse"]}
        h = ce.hash_file_v2(Path(ap))
        return {"dhash": h["dhash"], "phash": h["phash"],
                "phash63": int(h["phash63"]), "coarse": h["coarse"]}

    final_members = [dict(m) for m in target_members] + \
        [member_dict(s["abs"], s["stored"]) for s in selected]
    final_abs = [ce._abs_of(m, DUPE_ROOT) for m in final_members]
    new_fid = ce._family_id(final_abs)
    if new_fid in idx_ids or \
            (DUPE_DATA / "families" / f"{new_fid}.json").exists():
        raise HTTPException(
            409, f"that exact family already exists: {new_fid}")

    # edges: target's own (positionalised) + manual edges to the anchor
    edges: list[dict] = []
    if target:
        pos = {str(m["path"]).replace("\\", "/"): i
               for i, m in enumerate(target_members)}
        for e in target.get("edges") or []:
            a, b = e.get("a"), e.get("b")
            if isinstance(a, int) and isinstance(b, int) \
                    and 0 <= a < len(target_members) \
                    and 0 <= b < len(target_members):
                edges.append(dict(e))
            elif isinstance(a, str) and isinstance(b, str) \
                    and a.replace("\\", "/") in pos \
                    and b.replace("\\", "/") in pos:
                edges.append({**e, "a": pos[a.replace("\\", "/")],
                              "b": pos[b.replace("\\", "/")]})
    anchor_idx = 0
    if body.anchor_path:
        try:
            anchor_abs = str(jailed(
                body.anchor_path.replace("\\", "/")).resolve())
        except HTTPException:
            anchor_abs = None
        if anchor_abs in final_abs:
            anchor_idx = final_abs.index(anchor_abs)
    anchor_fp = fingerprint(final_abs[anchor_idx])
    manual_edges = []
    first_new = len(target_members)
    for i in range(first_new if target else 0, len(final_members)):
        if i == anchor_idx:
            continue
        fp = fingerprint(final_abs[i])
        dd = engine.hamming(fp["dhash"], anchor_fp["dhash"])
        pd64 = (engine.hamming(fp["phash"], anchor_fp["phash"])
                if fp["phash"] is not None
                and anchor_fp["phash"] is not None else None)
        p63d = (bin(fp["phash63"] ^ anchor_fp["phash63"]).count("1")
                if fp["phash63"] is not None
                and anchor_fp["phash63"] is not None else None)
        r = None
        if fp["coarse"] is not None and anchor_fp["coarse"] is not None:
            import numpy as np
            r = float(np.asarray(fp["coarse"], dtype=np.float32)
                      @ np.asarray(anchor_fp["coarse"], dtype=np.float32))
        # winning channel by the search ranking rule
        cands = [(dd / 64.0, "dhash", dd)]
        if p63d is not None:
            cands.append((p63d / 63.0, "phash63", p63d))
        if r is not None:
            cands.append(((1.0 - max(-1.0, min(1.0, r))) / 2.0,
                          "style", round(r, 4)))
        _score, channel, distance = min(cands)
        edge = {"a": anchor_idx, "b": i,
                "tier": _manual_tier(dd, pd64, p63d, r),
                "mode": "manual", "channel": channel,
                "distance": distance, "signal": "manual"}
        manual_edges.append(edge)
        edges.append(edge)
    tiers = sorted({e["tier"] for e in edges if e.get("tier")})
    if not tiers:
        tiers = ["manual"]
    ts = datetime.now(timezone.utc).astimezone().isoformat(
        timespec="seconds")
    fam = {"format": "dupe-analyzer.family", "version": 1,
           "id": new_fid, "created": ts, "root": str(DUPE_ROOT),
           "authored": True, "source": "manual-link",
           "library_matches": sum(1 for m in final_members
                                  if m.get("library_match")),
           "tiers": tiers, "members": final_members, "edges": edges,
           "manual_link": {"from_families": sorted({
               f for s in selected
               for f in universe["member_of"].get(s["abs"], [])}
               | ({body.family_id} if body.family_id else set())),
               "anchor": final_members[anchor_idx].get("path"),
               "landing": body.landing}}
    (DUPE_DATA / "families").mkdir(parents=True, exist_ok=True)
    (DUPE_DATA / "families" / f"{new_fid}.json").write_text(
        json.dumps(fam, indent=1))
    new_row = {"id": new_fid, "size": len(final_members),
               "tiers": tiers,
               "first_member": final_members[0].get("path", ""),
               "authored": True, "source": "manual-link",
               "library_matches": fam["library_matches"]}
    if body.family_id:
        ce._replace_index_row(idx, body.family_id, [new_row])
    else:
        idx["families"].append(new_row)

    entries: list[dict] = []
    # implied Odds releases, recorded before the landing entry so the
    # barring fold sees release-then-decision in that order
    released_odds: list[str] = []
    for m, ap in zip(final_members, final_abs):
        if "odds" not in barring.get(ap, set()):
            continue
        stored = str(m["path"]).replace("\\", "/")
        src_fid = next(
            (f for f in universe["member_of"].get(ap, [])
             if (verdicts.get(f, {}).get("members") or {}).get(stored)
             == "odds"),
            body.family_id or new_fid)
        entries.append({"ts": ts, "family": src_fid,
                        "members": {stored: "released"},
                        "signal": "release",
                        "note": "odds released by manual link"})
        released_odds.append(stored)
    # source families lose pulled members
    pulled_by_source: dict[str, list[str]] = {}
    for s in selected:
        for fid in universe["member_of"].get(s["abs"], []):
            if fid != body.family_id:
                pulled_by_source.setdefault(fid, []).append(s["abs"])
    source_report = []
    for fid in sorted(pulled_by_source):
        pulled = set(pulled_by_source[fid])
        members = universe["fam_members"].get(fid, [])
        keep_idx = {i for i, m in enumerate(members)
                    if ce._abs_of(m, DUPE_ROOT) not in pulled}
        remaining, kept_edges = ce._prune_members(
            members, (_load_family(fid).get("edges") or []), keep_idx)
        pulled_paths = [str(m["path"]).replace("\\", "/")
                        for m in members
                        if ce._abs_of(m, DUPE_ROOT) in pulled]
        dissolved = len(remaining) < 2
        if dissolved:
            try:
                _family_path(fid).unlink()
            except OSError:
                pass
            ce._replace_index_row(idx, fid, [])
            entries.append({
                "ts": ts, "family": fid, "members": {},
                "dissolved": True, "signal": "manual-link",
                "manual_link": {"moved_to": new_fid,
                                "members": pulled_paths},
                "note": "members manually linked elsewhere; "
                        "family dissolved under 2"})
        else:
            src_fam = _load_family(fid)
            src_tiers = sorted({e["tier"] for e in kept_edges
                                if e.get("tier")})
            src_fam = {**src_fam, "members": remaining,
                       "edges": kept_edges, "tiers": src_tiers,
                       "library_matches": sum(
                           1 for m in remaining
                           if m.get("library_match"))}
            (DUPE_DATA / "families" / f"{fid}.json").write_text(
                json.dumps(src_fam, indent=1))
            row = {"id": fid, "size": len(remaining),
                   "tiers": src_tiers,
                   "first_member": remaining[0].get("path", ""),
                   "authored": src_fam.get("authored", False),
                   "source": src_fam.get("source", ""),
                   "library_matches": src_fam["library_matches"]}
            if src_fam.get("proposed_merge"):
                pm = src_fam["proposed_merge"]
                row["proposed_merge"] = {
                    "family_id": pm.get("family_id"),
                    "distance": pm.get("distance")}
            ce._replace_index_row(idx, fid, [row])
            latest = dict(verdicts.get(fid, {}).get("members") or {})
            for p in pulled_paths:
                latest.pop(p, None)
            entries.append({
                "ts": ts, "family": fid, "members": latest,
                "signal": "manual-link",
                "manual_link": {"moved_to": new_fid,
                                "members": pulled_paths},
                "note": "members manually linked elsewhere"})
        source_report.append({"id": fid, "remaining": len(remaining),
                              "dissolved": dissolved,
                              "pulled": pulled_paths})
    # target superseded by the new content-derived id
    if body.family_id:
        try:
            _family_path(body.family_id).unlink()
        except OSError:
            pass
        entries.append({
            "ts": ts, "family": body.family_id, "members": {},
            "signal": "manual-link",
            "manual_link": {"superseded_by": new_fid},
            "note": "superseded by manual link"})
    # landing entry on the new family
    entries.append({
        "ts": ts, "family": new_fid,
        "members": ({str(m["path"]).replace("\\", "/"): "kept"
                     for m in final_members}
                    if body.landing == "kept" else {}),
        "signal": "manual-link",
        "manual_link": {"landing": body.landing,
                        "anchor": final_members[anchor_idx].get("path")},
        "note": "manually linked by eye"})
    ce._write_index(DUPE_DATA, idx)
    _append_ledger(entries)
    return {"ok": True, "family_id": new_fid,
            "size": len(final_members), "landing": body.landing,
            "added": [s["stored"] for s in selected],
            "skipped_already": skipped_already,
            "released_odds": released_odds,
            "source_families": source_report,
            "manual_edges": manual_edges}


# ------------------------------------------------- split mode (2026-12-12)
# A large family can be several true families chained together by the
# style channel (Alexander's 46-member colorhold family: subgroups
# adjacent in grid order, merged by weak style edges). Split mode
# breaks it into true families in one pass: the reviewer assigns
# members to groups in the Grid, each group >= 2 materialises as its
# own family, and the unassigned remainder stays in the original
# family (shrunk in place, same id) or is released to the pool.
#
# Suggest rule (pinned): connected components over the family's
# STORED edges that pass the attachment bound (cluster_engine
# ATTACH_*: exact/near-identical tier, dhash distance <= 4, or style
# r >= 0.85) — the same stricter-than-formation evidence the
# attachment pass trusts. Manual edges (human-asserted) also qualify.
# Everything else — regional/style formation edges, related links,
# proposal links, legacy edges whose distance cannot be checked
# against the bound — does NOT suggest a grouping: those weak edges
# are exactly what chained the subgroups together. Members with no
# qualifying edge stay unassigned. Suggestion only fills the
# assignment; the reviewer adjusts by tapping before committing.
#
# Ledger: signal "split" on every side, plain latest-wins (mirrors
# manual-link; dupe_calibrate parses it as such). New group families
# land kept (his eye judged) or as an empty map (send to queue). The
# original family's entry preserves its latest verdict map restricted
# to a staying remainder, or an empty map when it retires/dissolves.
# Implied Odds releases (grouped or pool-released members) are
# recorded first, exactly as manual-link does; kept/rejected/melded
# claims are never released by a split (invariant 10).

SPLIT_MAX_GROUPS = 26          # A..Z in the Grid group selector


def _split_edge_qualifies(ed: dict) -> bool:
    """Stored edge -> does it pass the split-suggest bound? See the
    pinned rule above. Distance is checked only in the channel the
    edge itself claims (mode); a phash63-mode edge qualifies only via
    its tier, because the attachment bound has no phash63 arm."""
    from backend import cluster_engine as ce
    tier = ed.get("tier")
    mode = ed.get("mode")
    dist = ed.get("distance")
    if tier == "related" or mode == "proposal":
        return False                   # cross-family links, not evidence
    if mode == "manual" or tier == "manual":
        return True                    # human-asserted grouping
    if tier in ce.ATTACH_TIERS or tier == "pixel-identical":
        return True
    if mode == "exact":
        return True
    if mode == "dhash" and isinstance(dist, (int, float)) \
            and not isinstance(dist, bool):
        return dist <= ce.ATTACH_DHASH_MAX
    if mode == "style" and isinstance(dist, (int, float)) \
            and not isinstance(dist, bool):
        return dist >= ce.ATTACH_STYLE_MIN
    return False


def _split_suggest_groups(fam: dict) -> tuple[list[list[str]], list[str]]:
    """(suggested groups as member-path lists, unassigned paths).
    Components over qualifying stored edges; groups of >= 2 only,
    members in family order, groups ordered by first member
    (deterministic — invariant 6)."""
    members = [str(m.get("path", "")).replace("\\", "/")
               for m in fam.get("members", []) if isinstance(m, dict)]
    parent = list(range(len(members)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for ed in fam.get("edges") or []:
        if not isinstance(ed, dict) or not _split_edge_qualifies(ed):
            continue
        pair = _edge_members(ed, members)
        if not pair:
            continue
        ra, rb = find(members.index(pair[0])), find(members.index(pair[1]))
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    comps: dict[int, list[int]] = {}
    for i in range(len(members)):
        comps.setdefault(find(i), []).append(i)
    groups = [[members[i] for i in idxs]
              for idxs in sorted(comps.values(), key=lambda g: g[0])
              if len(idxs) >= 2]
    grouped = {p for g in groups for p in g}
    unassigned = [p for p in members if p not in grouped]
    return groups, unassigned


@router.get("/families/{fid}/split-suggest")
def split_suggest(fid: str):
    """Suggested split groups for one family (read-only): components
    over stored edges passing the attachment bound. Proposal
    families are ruled individually, never split."""
    from backend import cluster_engine as ce
    fam = _load_family(fid)
    if fam.get("proposed_merge"):
        raise HTTPException(409, "proposal families are ruled individually")
    groups, unassigned = _split_suggest_groups(fam)
    return {"family_id": fid, "groups": groups,
            "unassigned": unassigned,
            "rule": {"tiers": sorted(ce.ATTACH_TIERS) + ["pixel-identical",
                                                         "manual"],
                     "dhash_max": ce.ATTACH_DHASH_MAX,
                     "style_min": ce.ATTACH_STYLE_MIN}}


class SplitBody(BaseModel):
    groups: list[list[str]]      # member paths per new family
    remainder: str = "stay"      # stay (shrink in place) | release (pool)
    landing: str = "kept"        # kept (his eye judged) | queue


def _split_member_edges(members: list[dict], edges: list[dict],
                        keep_idx: set[int]) -> list[dict]:
    """Edges for a split-off (or staying-remainder) member subset:
    the original stored edges internal to the subset, remapped, plus
    synthesised manual edges wherever the subset would otherwise be
    disconnected or a member edgeless — the stored-edges invariant
    (every member has an edge) and reform-proofing (grouping tiers
    only) both hold by construction. Synthesised edges carry
    mode "manual" (calibrate-excluded) + signal "split", with the
    measured hash distances recorded for provenance."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    kept, kept_edges = ce._prune_members(members, edges, keep_idx)
    paths = [str(m.get("path", "")).replace("\\", "/") for m in kept]
    parent = list(range(len(kept)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for ed in kept_edges:
        if ed.get("tier") not in ce.GROUPING_TIERS \
                and ed.get("mode") != "manual":
            continue                   # related etc: not grouping evidence
        pair = _edge_members(ed, paths)
        if not pair:
            continue
        ra, rb = find(paths.index(pair[0])), find(paths.index(pair[1]))
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    comps: dict[int, list[int]] = {}
    for i in range(len(kept)):
        comps.setdefault(find(i), []).append(i)
    if len(comps) <= 1:
        return kept_edges

    def hashes(m: dict):
        out = []
        for k in ("dhash", "phash", "phash63"):
            try:
                out.append(int(str(m.get(k)), 16))
            except (TypeError, ValueError):
                out.append(None)
        return out

    anchor = 0
    ah = hashes(kept[anchor])
    for root in sorted(comps, key=lambda r: comps[r][0]):
        if anchor in comps[root]:
            continue
        i = comps[root][0]
        mh = hashes(kept[i])
        dd = (engine.hamming(mh[0], ah[0])
              if mh[0] is not None and ah[0] is not None else None)
        pd64 = (engine.hamming(mh[1], ah[1])
                if mh[1] is not None and ah[1] is not None else None)
        p63d = (bin(mh[2] ^ ah[2]).count("1")
                if mh[2] is not None and ah[2] is not None else None)
        kept_edges.append({
            "a": anchor, "b": i,
            "tier": _manual_tier(dd, pd64, p63d, None),
            "mode": "manual", "channel": "dhash" if dd is not None
            else "manual",
            "distance": dd, "signal": "split"})
    return kept_edges


@router.post("/families/{fid}/split")
def split_family(fid: str, body: SplitBody):
    """Split one family into reviewer-assigned groups. Each group of
    >= 2 becomes its own content-derived family (members verbatim,
    internal stored edges carried, synthesised manual edges only
    where connectivity needs them); singleton groups are treated as
    unassigned and reported. Unassigned remainder: "stay" shrinks the
    original in place (same id; a 1-member remainder dissolves per
    #66, a 0-member remainder retires it), "release" retires the
    original and returns the remainder to the pool (Odds barring
    released; kept/rejected/melded claims stand). Works on unresolved
    and committed families; proposals excluded. Atomic validation:
    every group is checked before anything is written."""
    from backend import cluster_engine as ce
    from backend import dupe_scan as engine
    if body.landing not in ("kept", "queue"):
        raise HTTPException(400, "landing must be kept|queue")
    if body.remainder not in ("stay", "release"):
        raise HTTPException(400, "remainder must be stay|release")
    if not body.groups:
        raise HTTPException(400, "no groups to split into")
    if len(body.groups) > SPLIT_MAX_GROUPS:
        raise HTTPException(
            400, f"too many groups (max {SPLIT_MAX_GROUPS} per split)")
    idx = copy.deepcopy(_index())
    idx_ids = {f["id"] for f in idx["families"]}
    if fid not in idx_ids:
        _load_family(fid)              # 400 bad id / 404 no file
        raise HTTPException(404, "unknown family")
    fam = _load_family(fid)
    if fam.get("proposed_merge"):
        raise HTTPException(409, "proposal families are ruled individually")
    members = [m for m in fam.get("members", [])
               if isinstance(m, dict) and m.get("path")]
    paths = [str(m["path"]).replace("\\", "/") for m in members]
    pos = {p: i for i, p in enumerate(paths)}
    if len(members) < 3:
        raise HTTPException(400, "a family of under 3 cannot split")

    # ---- atomic validation: nothing below writes until all pass
    blocked: list[str] = []
    seen: set[str] = set()
    groups: list[list[str]] = []
    singletons: list[str] = []
    for gi, raw_group in enumerate(body.groups):
        group: list[str] = []
        for raw in raw_group:
            p = str(raw).replace("\\", "/")
            if p not in pos:
                blocked.append(f"{p} (not a member of this family)")
            elif p in seen:
                blocked.append(f"{p} (assigned to more than one group)")
            else:
                seen.add(p)
                group.append(p)
        if len(group) == 1:
            singletons.append(group[0])     # treated as unassigned
        elif group:
            # family order, whatever order the taps arrived in
            groups.append(sorted(group, key=lambda p: pos[p]))
    if blocked:
        raise HTTPException(400, "split blocked: " + "; ".join(blocked))
    if not groups:
        raise HTTPException(
            400, "no group of 2 or more — nothing to split off")
    grouped = {p for g in groups for p in g}
    remainder_paths = [p for p in paths if p not in grouped]
    if len(groups) == 1 and not remainder_paths:
        raise HTTPException(
            400, "one group covering every member is not a split")
    new_fids: list[str] = []
    for group in groups:
        abs_paths = [ce._abs_of(members[pos[p]], DUPE_ROOT) for p in group]
        new_fid = ce._family_id(abs_paths)
        if new_fid == fid or new_fid in idx_ids or new_fid in new_fids or \
                (DUPE_DATA / "families" / f"{new_fid}.json").exists():
            raise HTTPException(
                409, f"that exact family already exists: {new_fid}")
        new_fids.append(new_fid)

    verdicts = _verdicts()
    latest = dict(verdicts.get(fid, {}).get("members") or {})
    barring = engine.ledger_barring(LEDGER, DUPE_ROOT)
    ts = datetime.now(timezone.utc).astimezone().isoformat(
        timespec="seconds")
    edges = fam.get("edges") or []

    # ---- atomic split write-phase (PR #71 review): every disk write —
    # new family files, the shrunk/retired original, the index, the
    # ledger — is staged to unique temp names first, then committed in
    # one critical section under _split_commit_lock. Any failure rolls
    # back: temp files removed, new family files unlinked, touched
    # pre-existing files restored byte-for-byte — a crash mid-split
    # leaves no partial new families.
    staged: list[tuple[Path, Path, str]] = []   # (tmp, final, content)
    preserved: list[tuple[Path, bytes | None]] = []  # (path, prior bytes)
    retire_original = False

    def _stage_write(final: Path, content: str) -> None:
        final.parent.mkdir(parents=True, exist_ok=True)
        prior = final.read_bytes() if final.exists() else None
        preserved.append((final, prior))
        tmp = final.with_name(
            f"{final.name}.tmp-{os.getpid()}-{time.time_ns()}")
        tmp.write_text(content)
        staged.append((tmp, final, content))

    def materialise(new_fid: str, group: list[str]) -> dict:
        keep_idx = {pos[p] for p in group}
        group_members = [dict(members[pos[p]]) for p in group]
        group_edges = _split_member_edges(members, edges, keep_idx)
        tiers = sorted({e["tier"] for e in group_edges if e.get("tier")})
        if not tiers:
            tiers = ["manual"]
        new_fam = {"format": "dupe-analyzer.family", "version": 1,
                   "id": new_fid, "created": ts, "root": str(DUPE_ROOT),
                   "authored": True, "source": "split",
                   "library_matches": sum(
                       1 for m in group_members if m.get("library_match")),
                   "tiers": tiers, "members": group_members,
                   "edges": group_edges,
                   "split": {"from_family": fid, "landing": body.landing}}
        _stage_write(DUPE_DATA / "families" / f"{new_fid}.json",
                     json.dumps(new_fam, indent=1))
        return {"id": new_fid, "size": len(group_members),
                "tiers": tiers,
                "first_member": group_members[0].get("path", ""),
                "authored": True, "source": "split",
                "library_matches": new_fam["library_matches"]}

    entries: list[dict] = []
    # implied Odds releases first (grouped members + pool-released
    # remainder), so the barring fold sees release-then-decision —
    # the manual-link ordering. Kept/rejected/melded never release.
    released_odds: list[str] = []
    release_candidates = sorted(grouped) + (
        remainder_paths if body.remainder == "release" else [])
    for p in release_candidates:
        ap = ce._abs_of(members[pos[p]], DUPE_ROOT)
        if "odds" not in barring.get(ap, set()):
            continue
        entries.append({"ts": ts, "family": fid,
                        "members": {p: "released"},
                        "signal": "release",
                        "note": "odds released by split"})
        released_odds.append(p)

    new_rows = [materialise(new_fid, group)
                for new_fid, group in zip(new_fids, groups)]

    # ---- the original family / remainder
    remainder_report: dict = {"mode": body.remainder,
                              "members": remainder_paths,
                              "remaining": 0, "dissolved": False,
                              "retired": False}
    original_row = None
    if body.remainder == "stay" and len(remainder_paths) >= 2:
        keep_idx = {pos[p] for p in remainder_paths}
        remaining, _ = ce._prune_members(members, edges, keep_idx)
        rem_edges = _split_member_edges(members, edges, keep_idx)
        tiers = sorted({e["tier"] for e in rem_edges if e.get("tier")})
        shrunk = {**fam, "members": remaining, "edges": rem_edges,
                  "tiers": tiers,
                  "library_matches": sum(
                      1 for m in remaining if m.get("library_match")),
                  "split_members": list(fam.get("split_members") or [])
                  + sorted(grouped)}
        _stage_write(DUPE_DATA / "families" / f"{fid}.json",
                     json.dumps(shrunk, indent=1))
        original_row = {"id": fid, "size": len(remaining),
                        "tiers": tiers,
                        "first_member": remaining[0].get("path", ""),
                        "authored": shrunk.get("authored", False),
                        "source": shrunk.get("source", ""),
                        "library_matches": shrunk["library_matches"]}
        remainder_report["remaining"] = len(remaining)
        entries.append({
            "ts": ts, "family": fid,
            # preserve the standing ruling on the remainder; moved
            # members' verdicts now live on their new families
            "members": {p: latest[p] for p in remainder_paths
                        if p in latest},
            "signal": "split",
            "split": {"moved_to": new_fids,
                      "members": sorted(grouped),
                      "remainder": "stay"},
            "note": "family split by eye — remainder stays"})
    else:
        retire_original = True
        # retire the original: remainder released to the pool, or a
        # staying remainder under 2 (1 dissolves per #66 — pruned
        # below 2, not a born singleton; 0 is fully assigned out)
        dissolved = body.remainder == "stay" and len(remainder_paths) == 1
        remainder_report["dissolved"] = dissolved
        remainder_report["retired"] = True
        entry = {"ts": ts, "family": fid, "members": {},
                 "signal": "split",
                 "split": {"moved_to": new_fids,
                           "members": sorted(grouped),
                           "remainder": body.remainder,
                           "released": remainder_paths
                           if body.remainder == "release" else []},
                 "note": "family split by eye — original retired"}
        if dissolved:
            entry["dissolved"] = True
            entry["note"] = ("family split by eye — 1-member remainder "
                             "dissolved, member re-pools")
        entries.append(entry)

    # ---- landing entries on the new families
    for new_fid, group in zip(new_fids, groups):
        entries.append({
            "ts": ts, "family": new_fid,
            "members": ({p: "kept" for p in group}
                        if body.landing == "kept" else {}),
            "signal": "split",
            "split": {"from_family": fid, "landing": body.landing},
            "note": "split from a larger family by eye"})

    ce._replace_index_row(
        idx, fid,
        ([original_row] if original_row else []) + new_rows)
    with _split_commit_lock:
        try:
            for tmp, final, _content in staged:
                tmp.replace(final)
            if retire_original:
                orig = _family_path(fid)
                prior = orig.read_bytes() if orig.exists() else None
                preserved.append((orig, prior))
                try:
                    orig.unlink()
                except OSError:
                    pass
            ce._write_index(DUPE_DATA, idx)
            _append_ledger(entries)
        except BaseException:
            for path, prior in preserved:
                if prior is None:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                else:
                    path.write_bytes(prior)
            for tmp, _, _ in staged:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            raise
    return {"ok": True, "family_id": fid, "landing": body.landing,
            "new_families": [{"id": new_fid, "size": len(group),
                              "members": group}
                             for new_fid, group in zip(new_fids, groups)],
            "remainder": remainder_report,
            "singletons_unassigned": singletons,
            "released_odds": released_odds}


def _apply_proposal(fid: str, fam: dict, move_into_family: bool) -> dict:
    """Materialise THIS ruled proposal immediately and report what happened.
    Never raises for expected outcomes — failures come back as
    {"success": false, "error": ...} so the UI can show them distinctly
    (fix 5, 2026-12-09); the verdict itself is already durably in the ledger."""
    # Capture the ruling BEFORE materialising: separate now strips
    # the proposed_merge annotation in place, so re-deriving after
    # the apply finds no proposal and would report failure for a
    # ruling that just succeeded (2026-12-12).
    decisions = _proposal_decisions()
    acted = decisions.get(fid)
    try:
        from backend import cluster_engine as _ce
        res = _ce.apply_decisions(DUPE_ROOT, DUPE_DATA, decisions)
    except Exception as e:                     # materialization failed
        log.exception("proposal apply failed (verdict is recorded)")
        return {"success": False, "error": f"materialization failed: {e}"}
    if acted == "merge":
        merged_id = (res.get("merged_map") or {}).get(fid)
        if not merged_id:
            return {"success": False, "action": "merge",
                    "error": "merge not materialized — family already exists "
                             "or the merged cluster dissolved (skipped)"}
        merged = json.loads((DUPE_DATA / "families" / f"{merged_id}.json").read_text())
        out = {"success": True, "action": "merge", "merged_family": merged_id,
               "member_count": len(merged.get("members", [])),
               "materialized": True, "moved": [], "staging_left": False}
        if move_into_family:
            out.update(_move_proposal_files(fid, fam, merged))
            out["staging_left"] = not out["moved"]
        else:
            out["staging_left"] = True
        return out
    if acted == "separate":
        sep_id = (res.get("separated_map") or {}).get(fid)
        if not sep_id:
            blocked = (res.get("separate_blocked") or {}).get(fid)
            return {"success": False, "action": "separate",
                    "error": blocked or
                             "separate not materialized — no live "
                             "members (skipped)"}
        sep = json.loads((DUPE_DATA / "families" / f"{sep_id}.json").read_text())
        return {"success": True, "action": "separate", "family": sep_id,
                "member_count": len(sep.get("members", [])),
                "materialized": True}
    return {"success": False, "error": "family is not a ruled proposal"}


def _move_proposal_files(fid: str, prop: dict, merged: dict) -> dict:
    """Move the proposal's staging file(s) into the target family's
    canonical directory (the directory of the merged family's first
    member). Safe by construction: target-name collision -> -N suffix,
    sha256 verified identical after the move, jail-checked into DUPE_ROOT,
    merged-family paths + index first_member updated to the new
    root-relative location, and the move recorded as an appended ledger
    note (append-only — existing records are never rewritten).

    Migrated to route through the unified media_io module (2026-12-09):
    media_io.move provides the -N collision suffix, sha256 verification,
    jail-check, family/index re-pointing (sidecar adapter), and the
    appended ledger note — the response shape is unchanged."""
    members = merged.get("members", [])
    if not members:
        return {"success": False, "error": "merged family has no members"}
    target_dir = Path(_ce_abs(members[0])).parent
    from backend.media_io import move as mio_move
    res = mio_move([(m.get("path", ""), _ce_abs(m))
                    for m in prop.get("members", [])],
                   target_dir, jail=DUPE_ROOT,
                   context={"note_label": "proposal file moved",
                            "family": fid})
    moved = [{"from": mv["from_rel"], "to": mv["to_rel"]}
             for mv in res["moved"]]
    out = {"moved": moved}
    if res["errors"]:
        out["move_errors"] = res["errors"]
        out["success"] = bool(moved)
    return out


def _ce_abs(m: dict) -> str:
    """Absolute path of a family member dict (abs_path or root-relative path)."""
    from backend.cluster_engine import _abs_of
    return _abs_of(m, DUPE_ROOT)


class SendBody(BaseModel):
    id: str


@router.post("/families/{fid}/send-pending")
def send_pending(fid: str, request: Request = None):
    """Convenience: every 'rejected' member of the family's latest verdict ->
    the Pending Delete manifest. Dedupes against already-pending; silently
    skips missing/vanished files. Nothing is deleted here — the pending
    confirm endpoint remains the only destructive action."""
    from .pending import _audit, _load, _save, manifest_lock
    from .gallery import GALLERY_ROOT
    fam_verdict = _verdicts().get(fid)
    if not fam_verdict:
        raise HTTPException(409, "family has no verdict yet")
    rejected = [p for p, v in (fam_verdict.get("members") or {}).items()
                if v == "rejected"]
    if not rejected:
        raise HTTPException(409, "no rejected members in the latest verdict")
    with manifest_lock:
        m = _load()
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        added = skipped = missing = 0
        added_keys: list[str] = []
        for rel in rejected:
            try:
                src = jailed(rel)
                if not src.is_file():
                    missing += 1
                    continue
            except HTTPException:
                missing += 1
                continue
            # The manifest is gallery-root-relative by contract. When the member
            # also lives under GALLERY_ROOT (dupe pool inside the gallery tree),
            # store that form so Gallery badges/confirm work unchanged; members
            # only reachable via the dupe pool keep dupe-relative paths, which
            # pending.confirm resolves through the dupe jail as a fallback.
            key = rel
            try:
                key = src.resolve().relative_to(
                    GALLERY_ROOT.resolve()).as_posix()
            except (OSError, ValueError):
                pass  # dupe pool outside the gallery tree: keep dupe-relative
            if key not in m:
                m[key] = now
                added += 1
                added_keys.append(key)
            else:
                skipped += 1
        _save(m)
    _audit("family_commit_write", added_keys, request)
    return {"added": added, "already_pending": skipped, "missing": missing,
            "count": len(m)}


@router.get("/file")
def file(path: str):
    """FULL-SIZE image, same jail rules as thumb. Stack-spread thumbnails and
    the focus deck must serve real pixels, never the thumbnail file
    (thumb-click-to-thumbnail bug dies here)."""
    EXTS = {".jpg", ".jpeg", ".png", ".webp"}
    src = jailed(path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    media = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
             "png": "image/png", "webp": "image/webp"}[src.suffix.lower()[1:]]
    return FileResponse(src, media_type=media,
                        headers={"Cache-Control": "public, max-age=3600"})


@router.get("/thumb")
def thumb(path: str, v: str = ""):
    EXTS = {".jpg", ".jpeg", ".png", ".webp"}
    src = jailed(path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    try:
        tp = get_thumbnail(src)
    except Exception as e:
        raise HTTPException(500, f"thumbnail failed: {e}")
    # Fingerprinted URLs are content-addressed: immutable caching (2026-10-08n).
    # Unfingerprinted callers keep the old 24h policy.
    cc = ("public, max-age=31536000, immutable" if v
          else "public, max-age=86400")
    return FileResponse(tp, media_type="image/webp",
                        headers={"Cache-Control": cc})


# ------------------------------------------------- background scan (optional)

_scan_proc: subprocess.Popen | None = None


class MeldSaveBody(BaseModel):
    image_b64: str                      # PNG blend, base64 (no data: prefix)
    members: list[str]                  # melded component paths


MELD_MAX = 8


def _latest_meld(fid: str) -> dict | None:
    """Latest ledger meld for this family: {result, members} — or None."""
    for e in reversed(_history().get(fid, [])):
        if e.get("meld_result"):
            return {"result": e["meld_result"],
                    "members": sorted((e.get("members") or {}).keys())}
    return None


@router.post("/families/{fid}/meld-save")
def meld_save(fid: str, body: MeldSaveBody, request: Request = None):
    """FaceCycle 'Save back': write the blend as a NEW auto-named file in the
    gallery root (never overwrites — provenance), record the family ACCEPTED
    (every melded component 'kept') in the ledger, and queue ALL components
    onto the pending-delete manifest immediately (on-the-spot collapse).
    The result file does not re-enter hash scanning. Cancel never calls this,
    so 'nothing persists without Save back' holds by construction."""
    fam = _load_family(fid)  # 404 on unknown family
    known = {m["path"].replace("\\", "/") for m in fam.get("members", [])}
    comps = [p.replace("\\", "/") for p in body.members]
    if not comps:
        raise HTTPException(400, "no meld members")
    if len(comps) > MELD_MAX:
        raise HTTPException(400, f"meld accepts at most {MELD_MAX} members")
    bad = [p for p in comps if p not in known]
    if bad:
        raise HTTPException(400, f"path not a family member: {bad[0]}")
    import base64 as _b64
    # Mask contract C5 (Meld salvage §2): no painted mask crosses this boundary
    # — only the finished blend PNG. Decode is deliberately STRICTER than Meld's
    # tolerant decode_mask: validate=True base64 + PNG IHDR magic, 400 on any
    # mismatch (a corrupt save must fail loudly, not half-write).
    try:
        data = _b64.b64decode(body.image_b64, validate=True)
    except Exception:
        raise HTTPException(400, "image_b64 is not valid base64")
    # hash sanity: must actually be a PNG with a plausible IHDR header
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 33:
        raise HTTPException(400, "meld result must be a PNG")
    groot = _gallery_mod.GALLERY_ROOT  # module attr: test monkeypatch-safe
    groot.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    name = f"meld-{fid}-{ts}.png"
    dest = groot / name
    n = 0
    while dest.exists():  # auto-name, NEVER overwrite
        n += 1
        name = f"meld-{fid}-{ts}-{n}.png"
        dest = groot / name
    dest.write_bytes(data)

    # Ledger: ACCEPTED by default — 'why work on it only to throw it away'.
    entry = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "family": fid,
        "members": {p: "kept" for p in comps},
        "note": f"meld saved → {name}",
        "meld_result": name,
    }
    _append_ledger([entry])

    # On-the-spot collapse: every component goes to the deletion queue NOW.
    from .pending import _audit, _load, _save, manifest_lock
    with manifest_lock:
        m = _load()
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        added = 0
        added_keys: list[str] = []
        for p in comps:
            key = p
            try:
                key = jailed(p).resolve().relative_to(
                    _gallery_mod.GALLERY_ROOT.resolve()).as_posix()
            except (HTTPException, OSError, ValueError):
                pass  # dupe-pool-only member: keep dupe-relative manifest key
            if key not in m:
                m[key] = now
                added += 1
                added_keys.append(key)
        _save(m)
    _audit("family_commit_write", added_keys, request)
    return {"saved_as": name, "pending_added": added, "pending_count": len(m),
            "members": comps}


@router.post("/scan")
def start_scan():
    """Background dupelib analyze via subprocess; log to /tmp. A long scan is
    a legitimate background job — poll GET /api/dupe/scan/status."""
    global _scan_proc
    if _scan_proc is not None and _scan_proc.poll() is None:
        raise HTTPException(409, "scan already running")
    lib = Path(DUPELIB_PATH)
    if not (lib / "dupelib").is_dir():
        raise HTTPException(500, f"dupelib not found at {lib}")
    with SCAN_LOG.open("w") as lf:
        _scan_proc = subprocess.Popen(
            ["python3", "-m", "dupelib.cli", "analyze", str(DUPE_ROOT)],
            cwd=str(lib), stdout=lf, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONPATH": str(lib)})
    return {"started": True, "pid": _scan_proc.pid, "log": str(SCAN_LOG)}


@router.get("/scan/status")
def scan_status():
    if _scan_proc is None:
        return {"running": False, "ever_started": False}
    return {"running": _scan_proc.poll() is None,
            "returncode": _scan_proc.poll(), "log": str(SCAN_LOG)}
