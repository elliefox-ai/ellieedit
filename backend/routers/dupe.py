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
    if (e.get("death_row_dismissed") and not e.get("members")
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
    decided = [x for x in members.values() if x != "odds"]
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
    """Append an mtime-size fingerprint to a thumb URL (2026-10-08n) so the
    browser/SW can cache thumbs immutably — the URL itself proves content.
    The stat here piggybacks on the existence check the caller already paid
    for; no extra /mnt round-trip."""
    try:
        st = p.stat()
        v["thumb"] += f"&v={int(st.st_mtime)}-{st.st_size}"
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


@router.get("/families")
def families(state: str = "unresolved", cursor: str = "",
             offset: int = 0, limit: int = 0,
             include_archived: int = 0, source: str = "",
             proposals: int = 0, tier: str = "", judgeable: int = 0):
    if state == "committed":
        state = "resolved"   # lifecycle-view name for the same ledger state
    if state not in ("unresolved", "resolved", "all"):
        raise HTTPException(
            400, "state must be unresolved|committed|resolved|all")
    if tier and tier not in TIER_CATEGORIES:
        raise HTTPException(
            400, "tier must be exact|near-identical|regional|style")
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
    # Scoped tallies (2026-12-11 tier/judgeable): total counts families
    # matching the narrowings (source/proposals/tier/judgeable) across
    # states, as before; counts are per-state scoped by source+tier so
    # pill badges describe the loaded scope; tier_counts partitions the
    # chip scope (state+source+proposals+judgeable) by strongest tier
    # for chip labels. matched (above) is the exact row denominator.
    total_all = 0
    counts = {"unresolved": 0, "resolved": 0}
    tier_counts = {c: 0 for c in TIER_CATEGORIES}
    tier_counts["other"] = 0
    for f in idx["families"]:
        if source and f.get("source", "") != source:
            continue
        st = _family_state(f["id"], verdicts)
        strongest = _strongest_tier(f.get("tiers", []))
        if not tier or strongest == tier:
            counts[st] += 1
        if proposals and not f.get("proposed_merge"):
            continue
        if judgeable and (st != "unresolved" or f.get("proposed_merge")):
            continue
        if not tier or strongest == tier:
            total_all += 1
        if state == "all" or st == state:
            tier_counts[strongest or "other"] += 1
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
            "tier_counts": tier_counts, "key": key,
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
                v["thumb"] += f"&v={int(st.st_mtime)}-{st.st_size}"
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
