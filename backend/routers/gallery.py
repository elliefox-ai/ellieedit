"""Gallery module router — list + thumbnail + file streaming for the Gallery tab.

Root is one config constant, env-overridable (ELLIEEDIT_GALLERY_ROOT). Path
jail: every user-supplied path is resolved against the root and rejected if
the real path escapes it (symlinks included).
"""

import hashlib
import io
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Response as FResponse, UploadFile
from pydantic import BaseModel
from fastapi.responses import FileResponse, Response
from PIL import Image

from ..image_metadata import extract_metadata
from ..provenance_index import record_for_file

Image.MAX_IMAGE_PIXELS = None  # local tool; images may be large

log = __import__("logging").getLogger("ellieedit.gallery")

GALLERY_ROOT = Path(os.environ.get("ELLIEEDIT_GALLERY_ROOT", "/mnt/e/comfyui/output"))


# ---- gallery banks (v1.5) ---------------------------------------------------
# The gallery feeds from MORE than one root. The primary root (GALLERY_ROOT)
# stays the default and fully read-write; extra banks come from
# ELLIEEDIT_GALLERY_BANKS — either a JSON list
#   [{"label": "Home", "root": "/mnt/shared/_Home", "writable": false}]
# or a plain os.pathsep-separated list of roots (label = folder name,
# read-only). Unless a bank is explicitly marked writable it is READ-ONLY
# for delete/move operations (viewing, send-to, dupe review all work).
# Banks are computed per call (not import time) so tests can monkeypatch
# GALLERY_ROOT / the env and the operator can re-point without a restart.
def _parse_extra_banks() -> list[dict]:
    raw = (os.environ.get("ELLIEEDIT_GALLERY_BANKS") or "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            out = []
            for b in data:
                if isinstance(b, dict) and b.get("root"):
                    out.append({"label": str(b.get("label") or Path(b["root"]).name),
                                "root": str(b["root"]),
                                "writable": bool(b.get("writable", False))})
            return out
    except (json.JSONDecodeError, TypeError, ValueError):
        pass  # fall through to the plain-paths form
    return [{"label": Path(p).name or p, "root": p, "writable": False}
            for p in raw.split(os.pathsep) if p.strip()]


def get_banks() -> list[dict]:
    """[{id, label, root: Path, writable}] — primary first, then extras."""
    banks = [{"id": "primary", "label": "Comfy output",
              "root": GALLERY_ROOT, "writable": True}]
    for i, b in enumerate(_parse_extra_banks()):
        slug = re.sub(r"[^a-z0-9]+", "-", b["label"].lower()).strip("-") or f"bank{i + 1}"
        banks.append({"id": slug, "label": b["label"],
                      "root": Path(b["root"]), "writable": b["writable"]})
    # De-duplicate ids (two banks with the same label): keep first, suffix rest.
    seen: dict[str, int] = {}
    for b in banks:
        if b["id"] in seen:
            seen[b["id"]] += 1
            b["id"] = f"{b['id']}-{seen[b['id']]}"
        else:
            seen[b["id"]] = 0
    return banks


def bank_by_id(bank_id: str | None) -> dict | None:
    for b in get_banks():
        if b["id"] == (bank_id or "primary"):
            return b
    return None


def bank_jailed(bank_id: str | None, rel: str) -> Path:
    """Resolve rel under the named bank's root; reject escapes like jailed()."""
    bank = bank_by_id(bank_id)
    if bank is None:
        raise HTTPException(400, f"unknown gallery bank: {bank_id}")
    if not rel or Path(rel).is_absolute() or rel.startswith("~"):
        raise HTTPException(400, "path escapes gallery bank")
    root_real = bank["root"].resolve()
    candidate = (bank["root"] / rel.lstrip("/")).resolve()
    if candidate == root_real or root_real not in candidate.parents:
        raise HTTPException(400, "path escapes gallery bank")
    return candidate


def manifest_key(bank_id: str | None, rel: str) -> str:
    """Identity of a gallery file across banks. Primary keeps the plain
    rel path (back-compat with every existing manifest key); extra banks
    are qualified so the same rel in two banks never collides."""
    bank = bank_id or "primary"
    return rel if bank == "primary" else f"bank:{bank}:{rel}"


def parse_manifest_key(key: str) -> tuple[str, str]:
    """Inverse of manifest_key: ('primary', rel) or (bank_id, rel)."""
    if key.startswith("bank:"):
        rest = key[5:]
        bank_id, _, rel = rest.partition(":")
        if bank_id and rel:
            return bank_id, rel
    return "primary", key


def resolve_manifest_key(key: str) -> tuple[Path, dict]:
    """Resolve a manifest key to (abs path, bank dict). Raises 400 on jail
    escapes and unknown banks. Read-only banks resolve fine here — the
    writability gate lives at the mutation points (pending add, confirm,
    promote), not at resolution, so listings can still read them."""
    bank_id, rel = parse_manifest_key(key)
    bank = bank_by_id(bank_id)
    if bank is None:
        raise HTTPException(400, f"unknown gallery bank: {bank_id}")
    return bank_jailed(bank_id, rel), bank
# Repaint intermediates land here (ComfyUI writes ellieedit_tmp/ inside its
# output root, which is shared with the gallery root). Env-overridable for
# the case where ComfyUI's output root differs from GALLERY_ROOT.
TMP_DIR = Path(os.environ.get(
    "ELLIEEDIT_TMP_DIR", str(GALLERY_ROOT / "ellieedit_tmp")))
TEMP_DIRS = {"ellieedit_tmp"}  # never shown in the gallery
TMP_MAX_AGE_S = 24 * 3600
MIGRATE_GLOBS = ("facecycle_repaint_*.png",)
THUMB_CACHE_DIR = Path(os.environ.get(
    "ELLIEEDIT_THUMB_CACHE",
    str(Path(__file__).resolve().parents[2] / ".thumbcache")))
THUMB_SIZE = 256
PAGE_SIZE = 100
EXTS = {".jpg", ".jpeg", ".png", ".webp"}

router = APIRouter(prefix="/api/gallery", tags=["gallery"])

# ---- listing caches (2026-10-15) -------------------------------------------
# /mnt/e is slow per syscall, and every page request used to re-list the whole
# folder, stat every image, and open 100 files for dimensions. Two in-memory
# caches make paging cheap; both are pure accelerators (a miss just does the
# old work) and are safe to lose on restart.
#   _DIR_INDEX: folder -> {filename: mtime}. Each request does ONE readdir and
#     stats only names it hasn't seen; vanished names drop out, new files
#     appear. The newest RECENT_RESTAT files are re-stat'ed on a fresh listing
#     (no cursor) so an in-place overwrite of recent work re-sorts. Older
#     in-place rewrites are picked up by ?refresh=true (or a restart).
#   _DIR_FILES: folder -> [(mtime, name)] newest-first, cached beside
#     _DIR_INDEX (2026-12-07): the sorted list used to be rebuilt on
#     every page request (twice on a fresh listing — once for the
#     restat selection, once for the page order). It is now reused
#     when the folder's contents are unchanged, and rebuilt when
#     they change (the same cur-vs-prev comparison _scan_dir already
#     makes). Pure accelerator: a miss just sorts again.
#   _DIMS: (path, mtime) -> (w, h).
_DIR_INDEX: dict[str, dict[str, int]] = {}
_DIR_FILES: dict[str, list] = {}
DIR_INDEX_MAX = 64
RECENT_RESTAT = 200
_DIMS: dict[tuple[str, int], tuple[int, int]] = {}
DIMS_MAX = 100_000
_dims_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gal-dims")

# ---- thumbnail warming (2026-10-15) ----------------------------------------
# Thumbnails are generated lazily, and the browser only asks for the ones near
# the viewport — so scrolling into never-viewed territory paid a cold full-size
# decode per image. After serving a listing page we now generate that page's
# thumbnails plus the NEXT page's in a small background pool, so scrolling
# finds them ready. Pure accelerator: a miss just falls back to on-demand.
THUMB_WARM = os.environ.get("ELLIEEDIT_THUMB_WARM", "1") != "0"
# Decode concurrency (2026-12-07): /thumb runs in the ~40-thread
# FastAPI pool plus 2 warm threads, and each concurrent decode is
# its own pymalloc arena. The per-thumbnail lock in get_thumbnail
# dedupes the SAME thumbnail; this semaphore caps concurrent decodes
# across DISTINCT thumbnails at 3. Three, not one: a single permit
# would serialize the grid behind one slow PNG; three keeps the grid
# moving while bounding peak memory and arena count. Lock order is
# always per-thumb lock first, semaphore second — the semaphore is
# never held while acquiring a thumb lock, so no cycle is possible.
_THUMB_DECODE_SEMAPHORE = threading.Semaphore(3)
WARM_MAX_INFLIGHT = 400          # queued+running cap; the rest are skipped
_warm_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gal-thumb")
_warm_inflight: set[str] = set()
_thumb_locks: dict[str, threading.Lock] = {}
_state_guard = threading.Lock()


def jailed(rel: str) -> Path:
    """Resolve rel under GALLERY_ROOT; reject escapes (../, absolute, symlinks)."""
    if not rel or Path(rel).is_absolute() or rel.startswith("~"):
        raise HTTPException(400, "path escapes gallery root")
    root_real = GALLERY_ROOT.resolve()
    candidate = (GALLERY_ROOT / rel.lstrip("/")).resolve()
    if candidate == root_real or root_real not in candidate.parents:
        raise HTTPException(400, "path escapes gallery root")
    return candidate


def resolve_flex(rel: str) -> Path:
    """Resolve a manifest-style rel under GALLERY_ROOT; on miss, fall back to
    the dupe-pool jail (mirrors pending.confirm). The dupe view queues
    pool-relative paths that pass the gallery path-shape jail but only exist
    under DUPE_ROOT — without this fallback every pending listing, size-stat,
    and thumb resolves to nothing (blank grid, '0 B'). Raises 404 on a
    double miss. Jail escapes stay 400 (strict gallery jail); only a passing
    jail with a missing file falls through to the dupe pool."""
    p = jailed(rel)  # raises 400 on any gallery-jail violation
    if p.is_file():
        return p
    from .dupe import jailed as dupe_jailed
    p = dupe_jailed(rel)  # raises 400 on dupe-jail violations
    if not p.is_file():
        raise HTTPException(404, "not found under gallery or dupe root")
    return p


def _thumb_path_for(src: Path, mtime_ns: int, size: int) -> Path:
    key = hashlib.sha1(f"{src}|{mtime_ns}|{size}".encode()).hexdigest()
    return THUMB_CACHE_DIR / f"{key}.webp"


def _thumb_path(src: Path) -> Path:
    # Keyed on path + mtime_ns + size (size added 2026-12-22, PR #86
    # review): an in-place byte replacement (reveal-commit, save-back)
    # lands on a fresh key and regenerates. mtime_ns alone could
    # collide on a coarse-granularity filesystem tick; size narrows
    # that further, and reveal-commit also unlinks the pre-commit
    # thumb explicitly (invalidate_thumbnail) so the coarse-tick +
    # same-size corner cannot serve stale pixels either.
    st = src.stat()
    return _thumb_path_for(src, st.st_mtime_ns, st.st_size)


def invalidate_thumbnail(src: Path, mtime_ns: int, size: int) -> int:
    """Drop cached thumbs for src under BOTH its pre-replacement
    (mtime_ns, size) fingerprint and its current one. For in-place
    byte replacements: the pre-commit thumb is the stale one, and
    unlinking the current key too covers a thumb regenerated from
    the old bytes by a racing request. Best-effort; returns files
    removed. A missing thumb is the normal case (never viewed)."""
    removed = 0
    candidates = {_thumb_path_for(src, mtime_ns, size)}
    try:
        candidates.add(_thumb_path(src))
    except OSError:
        pass
    for tp in candidates:
        try:
            tp.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def get_thumbnail(src: Path) -> Path:
    """Cached thumbnail path, generating it if needed. One generation per
    thumbnail at a time (concurrent requests and the warm pool wait for it
    instead of racing on the same temp file), written atomically."""
    tp = _thumb_path(src)
    if tp.exists():
        return tp
    with _state_guard:
        lock = _thumb_locks.setdefault(tp.name, threading.Lock())
    try:
        with lock:
            if tp.exists():          # someone else finished while we waited
                return tp
            THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = tp.with_name(f"{tp.stem}.{os.getpid()}-{threading.get_ident()}.tmp")
            try:
                with _THUMB_DECODE_SEMAPHORE:
                    with Image.open(src) as im:
                        if im.format == "JPEG":
                            im.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))  # decode at reduced scale
                        im.thumbnail((THUMB_SIZE, THUMB_SIZE))
                        im.save(tmp, "WEBP", quality=80)
                tmp.replace(tp)
            finally:
                tmp.unlink(missing_ok=True)
    finally:
        with _state_guard:
            _thumb_locks.pop(tp.name, None)
    return tp


def _warm_one(path: str) -> None:
    try:
        get_thumbnail(Path(path))
    except Exception:
        log.debug("thumb warm failed for %s", path, exc_info=True)
    finally:
        with _state_guard:
            _warm_inflight.discard(path)


def warm_thumbs(paths: list[str]) -> list:
    """Queue background thumbnail generation, in the given order (current page
    first, then the next). Never blocks, never raises; already-queued paths
    are skipped. Returns the futures (tests wait on them)."""
    if not THUMB_WARM:
        return []
    futs = []
    with _state_guard:
        for p in paths:
            if p in _warm_inflight:
                continue
            if len(_warm_inflight) >= WARM_MAX_INFLIGHT:
                break
            _warm_inflight.add(p)
            futs.append(_warm_pool.submit(_warm_one, p))
    return futs


def _entry_mtime(entry) -> int:
    return int(entry.stat().st_mtime)


def _path_mtime(path: str) -> int:
    return int(os.stat(path).st_mtime)


def _scan_dir(base: Path, root_real: Path, fresh: bool, refresh: bool):
    """One readdir + stats for unseen names only.
    -> (files [(mtime, name)] newest-first, subdirs [name], cold: bool)"""
    key = str(base)
    prev = {} if refresh else _DIR_INDEX.get(key, {})
    cur: dict[str, int] = {}
    subdirs: list[str] = []
    cold = False
    with os.scandir(base) as it:
        for entry in it:
            name = entry.name
            if name.startswith(".") or entry.is_symlink():
                continue
            if entry.is_dir():
                if name in TEMP_DIRS and base == root_real:
                    continue  # intermediates, not gallery content
                subdirs.append(name)
            elif os.path.splitext(name)[1].lower() in EXTS:
                m = prev.get(name)
                if m is None:
                    try:
                        m = _entry_mtime(entry)
                    except OSError:
                        continue
                    cold = True
                cur[name] = m
    if fresh and prev and not refresh:
        # Fresh listing: re-check the newest files so an in-place overwrite of
        # recent work re-sorts. Paging requests (cursor) skip this.
        # The newest files are the head of the cached sorted list — a
        # file first seen in this readdir was just stat'ed, so it never
        # needs the re-check; cold folders (no cached list) sort as before.
        cached_files = _DIR_FILES.get(key)
        if cached_files is not None:
            newest = [n for _m, n in cached_files[:RECENT_RESTAT]]
        else:
            newest = sorted(cur, key=lambda n: (cur[n], n),
                            reverse=True)[:RECENT_RESTAT]
        for n in newest:
            try:
                cur[n] = _path_mtime(os.path.join(key, n))
            except OSError:
                cur.pop(n, None)
    if len(_DIR_INDEX) >= DIR_INDEX_MAX and key not in _DIR_INDEX:
        oldest = next(iter(_DIR_INDEX))
        _DIR_INDEX.pop(oldest)
        _DIR_FILES.pop(oldest, None)
    _DIR_INDEX[key] = cur
    if cur == prev and key in _DIR_FILES:
        # Nothing changed: reuse the cached sorted list.
        files = _DIR_FILES[key]
    else:
        files = sorted(((m, n) for n, m in cur.items()), reverse=True)  # newest first
        _DIR_FILES[key] = files
    subdirs.sort()
    return files, subdirs, cold


def _cursor_start(keys: list, cursor: str) -> int:
    """Index of the first key strictly AFTER the cursor in a newest-first list
    of (mtime, name, ...). Tolerant: the cursor item itself may be gone (it was
    marked pending, deleted, or returned since the last page) — we still resume
    at the right spot instead of failing with 400."""
    try:
        cm, cn = cursor.split(":", 1)
        target = (int(cm), cn)
    except ValueError:
        raise HTTPException(400, "bad cursor")
    lo, hi = 0, len(keys)
    while lo < hi:                       # newest-first: predicate is monotone
        mid = (lo + hi) // 2
        if tuple(keys[mid][:2]) < target:
            hi = mid
        else:
            lo = mid + 1
    return lo


def sort_files(files: list[tuple[int, str]], sort: str) -> list[tuple[int, str]]:
    """Pure: order (mtime, name) rows for a non-default sort mode.
    'new' never reaches here (default order is the scan's newest-first)."""
    if sort == "old":
        return sorted(files)
    if sort == "name":
        return sorted(files, key=lambda f: f[1].lower())
    if sort == "name_desc":
        return sorted(files, key=lambda f: f[1].lower(), reverse=True)
    return list(files)


GALLERY_SORTS = ("new", "old", "name", "name_desc")


def _read_dims(path: str):
    try:
        with Image.open(path) as im:
            return im.size  # cheap header read
    except Exception:
        return None


def _dims_many(files: list[tuple[str, int]]) -> list:
    """[(abs_path, mtime)] -> [(w,h) | None], cached; misses read in parallel
    (the header reads are IO-bound on /mnt)."""
    out = [None] * len(files)
    todo = []
    for i, key in enumerate(files):
        hit = _DIMS.get(key)
        if hit:
            out[i] = hit
        else:
            todo.append(i)
    if todo:
        res = list(_dims_pool.map(_read_dims, [files[i][0] for i in todo]))
        for i, r in zip(todo, res):
            out[i] = r
            if r:
                if len(_DIMS) >= DIMS_MAX:
                    _DIMS.clear()
                _DIMS[files[i]] = r
    return out


@router.get("/banks")
def list_banks():
    """Gallery banks (v1.5): primary first, then configured extra banks."""
    return {"banks": [{"id": b["id"], "label": b["label"],
                       "root": str(b["root"]), "writable": b["writable"]}
                      for b in get_banks()]}


@router.get("/list")
def list_images(response: FResponse, dir: str = "", cursor: str = "",
                pending: str = "all", refresh: bool = False,
                bank: str = "primary", sort: str = "new",
                dirs_only: bool = False):
    """Chunk D sort: `sort` = new (default, mtime:name cursor, unchanged) |
    old | name | name_desc. Non-default sorts reorder AFTER the pending
    filter and use a plain integer offset cursor (next_cursor = str(off));
    the tolerant default cursor is untouched, so existing pagination
    behavior is byte-for-byte the same when sort is omitted.
    Sort does not apply to the global pending view (always newest first)."""
    """pending filter (default 'all' = everything, backward compatible):
      active  — exclude every path in the pending-delete manifest
      pending — only manifest paths
    Every item is tagged `pending: bool` so an 'All' client view can badge
    manifest images without a second fetch. Filtering happens BEFORE cursor
    resolution, so pagination is correct within each filtered view.
    `refresh=true` drops this folder's cached index (re-stats everything).
    `dirs_only=true` is the structure-first fast path (2026-12-05): the
    subdirs plus the page's file names (name/path/mtime, no dims) — no
    header reads, no thumb warming. The frontend renders folder cards +
    placeholder cells from it, then the normal listing fills the dims in.
    The pending inbox returns early above, so dirs_only never applies
    there. Server-Timing reports where the time went (walk / dims / total)."""
    t0 = time.perf_counter()
    if pending not in ("all", "active", "pending"):
        raise HTTPException(400, "pending must be all|active|pending")
    if sort not in GALLERY_SORTS:
        raise HTTPException(400, "sort must be new|old|name|name_desc")
    from .pending import load_manifest  # lazy: pending.py imports this module
    pending_set = set(load_manifest().keys())

    bank_obj = bank_by_id(bank)
    if bank_obj is None:
        raise HTTPException(400, f"unknown gallery bank: {bank}")
    root_real = bank_obj["root"].resolve()
    if dir and (Path(dir).is_absolute() or dir.startswith("~")):
        raise HTTPException(400, "dir escapes gallery root")
    base = (bank_obj["root"] / dir.lstrip("/")).resolve() if dir else root_real
    if base != root_real and root_real not in base.parents:
        raise HTTPException(400, "dir escapes gallery root")
    if not base.is_dir():
        raise HTTPException(404, "not a directory")

    if pending == "pending":
        # Pending is a GLOBAL inbox: it must not depend on the folder walk at
        # all (the walk is per-folder and non-recursive, so manifest images in
        # other folders would be invisible). List manifest paths directly.
        out = _pending_listing(pending_set, cursor, root_real)
        response.headers["Server-Timing"] = \
            f"total;dur={(time.perf_counter() - t0) * 1000:.1f}"
        return out

    files, subdirs, cold = _scan_dir(base, root_real, fresh=not cursor,
                                     refresh=refresh)
    t_walk = time.perf_counter()

    def rel_of(name: str) -> str:
        return (base / name).relative_to(root_real).as_posix()

    # Pending filter applies before cursoring so cursors stay per-view correct.
    # Manifest keys are bank-qualified outside the primary bank.
    if pending != "all":
        files = [(m, n) for (m, n) in files
                 if (manifest_key(bank_obj["id"], rel_of(n)) in pending_set)
                 == (pending == "pending")]

    if sort == "new":
        start = _cursor_start(files, cursor) if cursor else 0
    else:
        files = sort_files(files, sort)
        try:
            start = int(cursor) if cursor else 0
        except ValueError:
            raise HTTPException(400, "bad cursor")
    page = files[start:start + PAGE_SIZE]
    if sort == "new":
        next_cursor = f"{page[-1][0]}:{page[-1][1]}" if page and start + PAGE_SIZE < len(files) else None
    else:
        next_cursor = str(start + PAGE_SIZE) if page and start + PAGE_SIZE < len(files) else None
    if dirs_only:
        # Structure first, pixels after: subdirs + the page's file names,
        # no dims (the expensive per-file header reads), no thumb warming.
        # Warm folders cost one readdir + stats for unseen names only
        # (_scan_dir's cache); cold folders stat the unseen names once,
        # then the cache holds them — the dims are what the normal listing
        # adds back. Same envelope as the normal path, items empty.
        response.headers["Server-Timing"] = (
            f'walk;dur={(t_walk - t0) * 1000:.1f};desc="{"cold" if cold else "warm"}", '
            f"total;dur={(time.perf_counter() - t0) * 1000:.1f}")
        return {"items": [], "names": [{"name": n, "path": rel_of(n), "mtime": int(m),
                                       "manifest_key": manifest_key(bank_obj["id"], rel_of(n))}
                                       for m, n in page],
                "subdirs": subdirs, "next_cursor": next_cursor,
                "sort": sort, "root": str(root_real),
                "bank": bank_obj["id"], "bank_label": bank_obj["label"],
                "writable": bank_obj["writable"]}
    dims = _dims_many([(str(base / n), m) for m, n in page])
    t_dims = time.perf_counter()
    items = []
    for (mtime, name), wh in zip(page, dims):
        if not wh:
            continue
        w, h = wh
        rel = rel_of(name)
        items.append({
            "name": name,
            "path": rel,
            "mtime": int(mtime),
            "width": w, "height": h,
            "thumb": True,  # generated lazily by /thumb
            # v1.5 bank identity: manifest keys are bank-qualified outside
            # the primary bank, so the same rel in two banks never collides.
            "bank": bank_obj["id"],
            "bank_label": bank_obj["label"],
            "writable": bank_obj["writable"],
            "manifest_key": manifest_key(bank_obj["id"], rel),
            "pending": manifest_key(bank_obj["id"], rel) in pending_set,
        })
    ahead = files[start + PAGE_SIZE:start + 2 * PAGE_SIZE]
    warm_thumbs([str(base / n) for _m, n in page] + [str(base / n) for _m, n in ahead])
    response.headers["Server-Timing"] = (
        f'walk;dur={(t_walk - t0) * 1000:.1f};desc="{"cold" if cold else "warm"}", '
        f"dims;dur={(t_dims - t_walk) * 1000:.1f}, "
        f"total;dur={(time.perf_counter() - t0) * 1000:.1f}")
    return {"items": items, "subdirs": subdirs, "next_cursor": next_cursor,
            "sort": sort,
            "root": str(root_real),
            "bank": bank_obj["id"], "bank_label": bank_obj["label"],
            "writable": bank_obj["writable"]}


def _pending_listing(pending_set: set, cursor: str, root_real: Path) -> dict:
    """Global pending view: every manifest path, any folder, newest first.
    Same item shape, tagging, and cursoring as the folder walk — one data
    source so the status count and grid count cannot diverge."""
    files = []
    for key in pending_set:
        try:
            # v1.5: bank-qualified manifest keys resolve under their bank;
            # plain keys keep the gallery/dupe flexible jail.
            if key.startswith("bank:"):
                f, bank_obj = resolve_manifest_key(key)
                _bid, rel = parse_manifest_key(key)
            else:
                f = resolve_flex(key)
                rel, bank_obj = key, {"id": "primary", "label": "Comfy output",
                                      "writable": True}
            st = f.stat()
            if f.suffix.lower() not in EXTS:
                continue
            files.append((int(st.st_mtime), f.name, rel, f, key, bank_obj))
        except (HTTPException, OSError):
            continue  # vanished or jailed under every root: skip in the grid
    files.sort(reverse=True)
    start = _cursor_start(files, cursor) if cursor else 0
    page = files[start:start + PAGE_SIZE]
    dims = _dims_many([(str(f), m) for m, _n, _r, f, _k, _b in page])
    items = []
    for (mtime, name, rel, _f, key, bank_obj), wh in zip(page, dims):
        if not wh:
            continue
        w, h = wh
        # path is the bank-relative rel; manifest_key is the cross-bank
        # identity the frontend keys selection/pending state on.
        items.append({"name": name, "path": rel, "mtime": int(mtime),
                      "width": w, "height": h, "thumb": True, "pending": True,
                      "bank": bank_obj["id"], "bank_label": bank_obj["label"],
                      "writable": bank_obj["writable"], "manifest_key": key})
    next_cursor = f"{page[-1][0]}:{page[-1][1]}" if page and start + PAGE_SIZE < len(files) else None
    warm_thumbs([str(f) for _m, _n, _r, f, _k, _b in page]
                + [str(f) for _m, _n, _r, f, _k, _b in files[start + PAGE_SIZE:start + 2 * PAGE_SIZE]])
    return {"items": items, "subdirs": [], "next_cursor": next_cursor,
            "root": str(root_real)}


def cleanup_tmp_dir():
    """Startup hygiene for repaint intermediates.

    1. Migrate legacy mess: any facecycle_repaint_*.png the old prefix wrote
       straight into the output root is deleted (pure intermediates).
    2. Delete files in TMP_DIR older than TMP_MAX_AGE_S (belt-and-braces for
       files whose post-repaint unlink was missed).
    Safe to call repeatedly; tolerates a missing TMP_DIR.
    """
    removed = 0
    root_real = GALLERY_ROOT.resolve()
    try:
        for pattern in MIGRATE_GLOBS:
            for old in root_real.glob(pattern):
                if old.is_file():
                    old.unlink()
                    removed += 1
        if removed:
            log.info("tmp sweep: removed %d legacy repaint file(s) from output root", removed)
    except OSError as e:
        log.warning("tmp sweep: legacy migration skipped: %s", e)
    try:
        now = time.time()
        for f in TMP_DIR.iterdir():
            try:
                if f.is_file() and now - f.stat().st_mtime > TMP_MAX_AGE_S:
                    f.unlink()
                    removed += 1
            except OSError as e:
                log.warning("tmp sweep: could not remove %s: %s", f, e)
    except FileNotFoundError:
        pass  # nothing painted yet
    except OSError as e:
        log.warning("tmp sweep: TMP_DIR scan skipped: %s", e)
    return removed


class MoveItem(BaseModel):
    path: str
    bank: str = "primary"


class MoveBody(BaseModel):
    items: list[MoveItem]
    dest_dir: str = ""


class MkdirBody(BaseModel):
    dir: str = ""
    name: str = ""
    bank: str = "primary"


@router.post("/mkdir")
def make_folder(body: MkdirBody):
    """Create ONE folder inside an existing gallery folder (2026-12-17).

    Jail-safe: the parent resolves under the named bank's root (symlink
    escapes rejected like every other path here), the bank must be
    writable, and ``name`` is a single segment — no separators, no
    traversal, no leading dot (dot-dirs never list, so one would be
    invisible), no reserved ellieedit_tmp. Existing dir/file is a 409,
    never a silent success or a -N rename: the operator typed a name.
    """
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "folder name is empty")
    if len(name) > 255:
        raise HTTPException(400, "folder name is too long (255 max)")
    if "/" in name or "\\" in name:
        raise HTTPException(400, "folder name cannot contain / or \\")
    if name in (".", ".."):
        raise HTTPException(400, "folder name cannot be . or ..")
    if name.startswith("."):
        raise HTTPException(400, "folder names cannot start with a dot "
                                 "(hidden from listings)")
    if name == "ellieedit_tmp":
        raise HTTPException(400, "ellieedit_tmp is reserved")
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise HTTPException(400, "folder name contains control characters")
    bank = bank_by_id(body.bank)
    if bank is None:
        raise HTTPException(400, f"unknown gallery bank: {body.bank}")
    if not bank["writable"]:
        raise HTTPException(400, f"bank '{bank['label']}' is read-only — "
                                 "cannot create folders")
    drel = (body.dir or "").strip().strip("/")
    if drel:
        parent = bank_jailed(body.bank, drel) if body.bank != "primary" \
            else jailed(drel)
    else:
        parent = bank["root"].resolve()
    if not parent.is_dir():
        raise HTTPException(404, "parent folder not found")
    target = parent / name
    # Parent is jailed and name is one segment, so target cannot escape;
    # resolve anyway so a symlinked parent segment is judged, not trusted.
    root_real = bank["root"].resolve()
    resolved = target.resolve()
    if root_real not in resolved.parents:
        raise HTTPException(400, "folder escapes the bank root")
    if target.exists() or target.is_symlink():
        kind = "folder" if target.is_dir() else "file"
        raise HTTPException(409, f"a {kind} named {name!r} already exists here")
    try:
        target.mkdir()
    except FileExistsError:
        raise HTTPException(409, f"a folder named {name!r} already exists here")
    except OSError as e:
        raise HTTPException(500, f"could not create folder: {e}")
    rel = target.relative_to(root_real).as_posix() \
        if target.is_relative_to(root_real) else \
        (f"{drel}/{name}" if drel else name)
    log.info("gallery mkdir %s (bank %s)", rel, body.bank)
    return {"ok": True, "dir": rel, "name": name, "bank": body.bank}


@router.post("/move")
def move_images(body: MoveBody):
    """Move images into ``dest_dir`` (bank-relative) — G9 multi-select move,
    the folder-to-folder sibling of the single-image Promote move.

    Each item moves WITHIN its own bank root (a mixed-bank selection moves
    every file to the same relative folder in its own bank); the primary
    bank uses the strict gallery jail (no dupe-pool fallback on a move).
    Read-only banks are a per-file failure, never a whole-request 400 —
    the response reports each file so the UI can say exactly what moved.
    Journal-safe: every item is verified at its destination before it is
    counted as moved; a failure leaves the source untouched."""
    results = []
    for it in body.items:
        entry = {"path": it.path, "bank": it.bank or "primary"}
        try:
            if entry["bank"] != "primary":
                b = bank_by_id(entry["bank"])
                if b is None:
                    raise HTTPException(400, f"unknown gallery bank: {entry['bank']}")
                if not b["writable"]:
                    raise HTTPException(400, f"bank '{b['label']}' is read-only — cannot move")
                root = b["root"]
                src = bank_jailed(entry["bank"], it.path)
            else:
                root = GALLERY_ROOT
                src = jailed(it.path)
            if not src.is_file():
                raise HTTPException(404, "source not found")
            drel = (body.dest_dir or "").strip().strip("/").replace("\\", "/")
            # '' is the bank root — a legitimate destination (the picker
            # offers it; rejecting it made root moves always fail,
            # 2026-12-17). Traversal/absolute forms still escape-reject.
            if (drel.startswith("~") or Path(body.dest_dir or "").is_absolute()
                    or any(seg == ".." for seg in drel.split("/"))):
                raise HTTPException(400, "destination escapes the bank root")
            dest_dir = (root / drel).resolve()
            root_real = root.resolve()
            if dest_dir != root_real and root_real not in dest_dir.parents:
                raise HTTPException(400, "destination escapes the bank root")
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / src.name
            i = 1
            while dest.exists():
                dest = dest_dir / f"{src.stem}-{i}{src.suffix}"
                i += 1
            try:
                os.replace(src, dest)
            except OSError as e:
                if getattr(e, "errno", None) != 18:  # EXDEV
                    raise
                import shutil
                shutil.move(str(src), str(dest))
            # Journal-safe: only report moved when the bytes are really there.
            if not dest.is_file():
                raise HTTPException(500, "move did not land at the destination")
            entry["ok"] = True
            entry["dest"] = dest.relative_to(root_real).as_posix()
        except HTTPException as e:
            entry["ok"] = False
            entry["error"] = e.detail
        except OSError as e:
            entry["ok"] = False
            entry["error"] = str(e)
        results.append(entry)
    moved = [r for r in results if r["ok"]]
    log.info("gallery move: %d moved, %d failed -> %s", len(moved),
             len(results) - len(moved), body.dest_dir)
    return {"moved": len(moved), "results": results}


@router.get("/thumb")
def thumbnail(path: str = Query(...), bank: str = "primary"):
    # v1.5: bank param selects the bank jail; primary keeps the legacy
    # gallery/dupe flexible jail (dupe-pool thumbs still resolve).
    src = bank_jailed(bank, path) if bank != "primary" else resolve_flex(path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    try:
        tp = get_thumbnail(src)
    except Exception as e:
        raise HTTPException(500, f"thumbnail failed: {e}")
    return FileResponse(tp, media_type="image/webp",
                        headers={"Cache-Control": "public, max-age=86400"})



@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    """Save an uploaded image into the gallery root (Studio source slot).
    Jail-safe: name is flattened to its basename, ext checked, size capped,
    collisions get -N suffixes. Returns the gallery-relative path."""
    import shutil as _shutil
    if not file.filename:
        raise HTTPException(400, "empty filename")
    name = os.path.basename(file.filename.replace("\\", "/")).strip()
    ext = os.path.splitext(name)[1].lower()
    if ext not in EXTS:
        raise HTTPException(400, f"unsupported file type {ext!r}")
    data = await file.read()
    if not data or len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "empty or oversized upload (25MB max)")
    GALLERY_ROOT.mkdir(parents=True, exist_ok=True)
    dest = GALLERY_ROOT / name
    i = 1
    while dest.exists():
        dest = GALLERY_ROOT / f"{os.path.splitext(name)[0]}-{i}{ext}"
        i += 1
    dest.write_bytes(data)
    rel = dest.relative_to(GALLERY_ROOT).as_posix()
    log.info("gallery upload %s (%d bytes)", rel, len(data))
    return {"ok": True, "path": rel}


@router.post("/replace")
async def replace(file: UploadFile = File(...), path: str = Form(...),
                  bank: str = Form("primary")):
    """Replace an EXISTING gallery image in place with uploaded bytes
    (the explicit Replace flow, 2026-11-28 — the 'put the edited version
    back' path; Studio paste is an import and deliberately never does
    this). Unlike /upload: the target must already exist (404 otherwise),
    no file is ever created, and no -N collision suffix is added — the
    bytes land at the exact path. The uploaded extension must match the
    target's extension, so a .png never ends up holding JPEG bytes.
    Primary uses the strict gallery jail (NOT resolve_flex: its dupe-pool
    fallback would let a write land outside the gallery root). Extra
    banks must be writable; read-only banks are a 400. Writes go through
    a temp file in the same directory + os.replace, so a failed upload
    never leaves a half-written original behind."""
    if bank and bank != "primary":
        bank_obj = bank_by_id(bank)
        if bank_obj is None:
            raise HTTPException(400, f"unknown gallery bank: {bank}")
        if not bank_obj["writable"]:
            raise HTTPException(
                400, f"gallery bank '{bank_obj['label']}' is read-only — "
                     "cannot replace")
        target = bank_jailed(bank, path)
    else:
        target = jailed(path)
    if not target.is_file():
        raise HTTPException(404, "not found under gallery root")
    if target.suffix.lower() not in EXTS:
        raise HTTPException(400, f"unsupported file type {target.suffix!r}")
    if not file.filename:
        raise HTTPException(400, "empty filename")
    ext = os.path.splitext(os.path.basename(file.filename.replace("\\", "/")))[1].lower()
    if ext not in EXTS:
        raise HTTPException(400, f"unsupported file type {ext!r}")
    if ext != target.suffix.lower():
        raise HTTPException(
            400, f"replacement is {ext} but the target is "
                 f"{target.suffix.lower()} — extensions must match")
    data = await file.read()
    if not data or len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "empty or oversized upload (25MB max)")
    tmp = target.with_name(f".{target.name}.replace-{os.getpid()}-{time.time_ns()}")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, target)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise
    rel = path if (bank and bank != "primary") else target.relative_to(
        GALLERY_ROOT.resolve()).as_posix()
    log.info("gallery replace %s (%d bytes)", rel, len(data))
    return {"ok": True, "path": rel, "bytes": len(data), "bank": bank or "primary"}
@router.get("/metadata")
def metadata(path: str = Query(...), bank: str = "primary"):
    """Embedded prompt metadata for one image (the viewer Prompt
    section, 2026-11-28). Read-only: parses the file's PNG `prompt` /
    `parameters` chunks or JPEG EXIF/XMP/COM via
    backend.image_metadata — the small extracted summary, never the
    raw graph, never a write. Missing file 404s; a file with no prompt
    metadata returns has_metadata False."""
    src = bank_jailed(bank, path) if bank != "primary" else resolve_flex(path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    return extract_metadata(src)


@router.get("/provenance")
def provenance(path: str = Query(...), bank: str = "primary"):
    """Provenance record for one image (the viewer Provenance section,
    #14 A2). Read-only: the record embedded in the file itself first,
    then the jsonl log (by path spellings, then by the file's sha256).
    A file with no record returns has_record False — never an error,
    never invented. Missing file 404s."""
    src = bank_jailed(bank, path) if bank != "primary" else resolve_flex(path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    cands = [path, src.name]
    try:
        cands.insert(1, src.relative_to(GALLERY_ROOT.resolve()).as_posix())
    except ValueError:
        pass
    return record_for_file(src, cands)


@router.get("/file")
def file(path: str = Query(...), bank: str = "primary"):
    try:
        src = bank_jailed(bank, path) if bank != "primary" else resolve_flex(path)
    except HTTPException as e:
        # foxden outputs live outside the gallery/dupe roots; candidate
        # promote and prepareInput fetch them through here, so resolve
        # their delivered copy (mirrors update.resolve_source, §7.1)
        if not (bank == "primary" and e.status_code == 404):
            raise
        from .foxden import delivery_dir
        src = delivery_dir() / Path(path).name
        if not src.is_file():
            raise
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise HTTPException(404, "not an image")
    media = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
             "png": "image/png", "webp": "image/webp"}[src.suffix.lower()[1:]]
    return FileResponse(src, media_type=media,
                        headers={"Cache-Control": "public, max-age=3600"})
