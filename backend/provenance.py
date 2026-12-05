"""Unified provenance record (issue #14, A1).

A provenance record is the recipe that travelled with an image: prompt,
workflow, seed, steps, size, LoRAs, source module, timestamp, and the
parent image it was made from. One record is written once per
generated/saved image — never invented: a field the write path does not
know is recorded as ``None`` (absent), never guessed.

Storage (follows the repo's existing patterns — Library's append-only
``.library-index.jsonl`` and FoxDen's ``data/foxden/recent.jsonl``):
a central append-only JSONL log, ``data/provenance.jsonl`` (env
``ELLIEEDIT_PROVENANCE_PATH``), one line per written image, keyed by
the image's path as the writing module addresses it. A2 (a single
index + global search over these records) is deliberately NOT built
here; it reads this log.

Why a central log instead of a sidecar JSON next to each image:
  - the write paths that create images (FoxDen's ComfyUI outputs,
    Update's gallery-tmp renders, FaceCycle's next-to-base saves) live
    in roots this server does not own exclusively, and a sidecar would
    not survive the moves/copies those paths already do (Library
    promote is a MOVE; Update save-back/save-new are copies) unless
    every one of them was taught to move the sidecar too;
  - the log survives all of those: each write appends a record for the
    NEW path with ``parent_image`` pointing at the old one, so the
    recipe follows the image through copies and promotes instead of
    being tied to one filename;
  - it matches how the repo already keeps per-image facts (Library
    index, FoxDen recents, saved prompts): append-only JSONL, latest
    record per path wins.

Writes are best-effort by design: a failed provenance append is logged
and swallowed, never allowed to break a generation or a save. The
record itself is still returned so a caller that embeds it elsewhere
(e.g. the Library index record) can use it even if the log write
failed.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("ellieedit.provenance")

REPO = Path(__file__).resolve().parents[1]
PROVENANCE_VERSION = 1

# Canonical field order, so records read the same everywhere.
_FIELDS = ("prompt", "workflow", "seed", "steps", "width", "height",
           "loras", "denoise", "input_image", "parent_image", "sha256")


def provenance_path() -> Path:
    return Path(os.environ.get(
        "ELLIEEDIT_PROVENANCE_PATH",
        str(REPO / "data" / "provenance.jsonl")))


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _clean_text(v):
    if isinstance(v, str) and v.strip():
        return v
    return None


def _clean_int(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _clean_float(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _clean_loras(v):
    """-> [{name, strength_model}]; anything unparseable is dropped, never invented."""
    out = []
    if not isinstance(v, (list, tuple)):
        return out
    for lo in v:
        if isinstance(lo, dict):
            name = lo.get("name")
            if isinstance(name, str) and name:
                out.append({"name": name,
                            "strength_model": _clean_float(lo.get("strength_model"))
                                            if lo.get("strength_model") is not None else 1.0})
        else:
            name = getattr(lo, "name", None)
            if isinstance(name, str) and name:
                out.append({"name": name,
                            "strength_model": _clean_float(getattr(lo, "strength_model", 1.0)) or 1.0})
    return out


def build_record(path: str, source_module: str, prompt=None, workflow=None,
                 seed=None, steps=None, width=None, height=None, loras=None,
                 denoise=None, input_image=None, parent_image=None,
                 sha256=None, ts: str | None = None, extra: dict | None = None) -> dict:
    """Build one canonical record. Unknown fields stay ``None`` — absent, never invented."""
    rec = {"version": PROVENANCE_VERSION,
           "path": str(path) if path is not None else None,
           "source_module": str(source_module),
           "prompt": _clean_text(prompt),
           "workflow": _clean_text(workflow),
           "seed": _clean_int(seed),
           "steps": _clean_int(steps),
           "width": _clean_int(width),
           "height": _clean_int(height),
           "loras": _clean_loras(loras),
           "denoise": _clean_float(denoise),
           "input_image": _clean_text(input_image),
           "parent_image": _clean_text(parent_image),
           "sha256": _clean_text(sha256),
           "ts": ts or _now_iso()}
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in rec:
                try:
                    json.dumps(v)
                except (TypeError, ValueError):
                    continue
                rec[k] = v
    return rec


def append_record(record: dict) -> bool:
    """Append one record to the log. Best-effort: never raises."""
    try:
        p = provenance_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False,
                                separators=(",", ":")) + "\n")
        return True
    except OSError:
        log.warning("provenance append failed for %s",
                    (record or {}).get("path"), exc_info=True)
        return False


# Incremental tail cache (2026-12-05): the log is append-only and
# 12.9 MB, and the old mtime-keyed cache re-parsed the WHOLE log after
# every render — each render appends, which bumps the mtime and so
# defeated the cache on the very next read. The cache now keeps the
# parsed records plus the byte offset they were read to: when the file
# has only grown (same path, same inode), only the appended tail is
# parsed and the cached list is extended in place. A truncated,
# replaced, or rewritten log (smaller size, new inode, or a different
# path) falls back to a full re-parse, so lookups stay correct across
# rotation. Only newline-terminated lines advance the offset, so a
# torn write caught mid-line is re-read on the next call instead of
# lost. The cached list is still returned by identity when nothing
# changed — callers must treat it as read-only (they only iterate).
_records_cache: dict | None = None
# {"path", "ino", "mtime_ns", "size", "offset", "records"}


def _parse_records(text: str) -> list[dict]:
    """Parse log text -> valid records, oldest first; corrupt lines skipped."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict) and rec.get("path"):
            out.append(rec)
    return out


def _parse_tail_bytes(tail: bytes, require_path: bool = True):
    """Parse the appended tail of a JSONL log -> (records, consumed).

    Only newline-terminated lines are consumed, so a final
    unterminated line (a torn append) is left for the next read.
    require_path keeps provenance's "a record names a path" rule;
    FoxDen's recent log reuses this with require_path=False, where any
    parsed JSON value is a row."""
    records = []
    consumed = 0
    start = 0
    while True:
        nl = tail.find(b"\n", start)
        if nl == -1:
            break
        line = tail[start:nl].strip()
        consumed = nl + 1
        start = nl + 1
        if not line:
            continue
        try:
            rec = json.loads(line.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if require_path and not (isinstance(rec, dict) and rec.get("path")):
            continue
        records.append(rec)
    return records, consumed


def read_records() -> list[dict]:
    """All records, oldest first; corrupt lines are skipped, never fatal.
    Incremental: only bytes appended since the last read are parsed.
    append_record's write grows the file, so the cache extends itself;
    a smaller file or a new inode (rotation/rewrite) re-parses fully."""
    global _records_cache
    p = provenance_path()
    try:
        st = p.stat()
    except OSError:
        st = None                    # absent file caches as empty, like dupe.py
    if st is None:
        _records_cache = {"path": str(p), "ino": None, "mtime_ns": -1,
                          "size": -1, "offset": 0, "records": []}
        return _records_cache["records"]
    key = (str(p), st.st_ino, st.st_mtime_ns, st.st_size)
    cached = _records_cache
    if (cached is not None and cached["path"] == key[0]
            and cached["ino"] == key[1]):
        if st.st_size == cached["size"]:
            # No new bytes: nothing to parse, whatever the mtime says.
            # (An append-only log cannot gain records without growing.)
            cached["mtime_ns"] = key[2]
            return cached["records"]
        if st.st_size > cached["offset"] and st.st_size >= cached["size"]:
            # Only grown since the last read: parse the appended tail.
            # A shrink (rotation/truncation) falls through to a full
            # re-parse below, even if the new size is still past the
            # old offset — those bytes are no longer the old tail.
            try:
                with p.open("rb") as fh:
                    fh.seek(cached["offset"])
                    tail = fh.read()
            except OSError:
                tail = b""
            new_recs, consumed = _parse_tail_bytes(tail)
            cached["records"].extend(new_recs)
            cached["offset"] += consumed
            cached["mtime_ns"] = key[2]
            cached["size"] = st.st_size
            return cached["records"]
        # else: shrank (truncation/rotation) — fall through to full parse
    text = ""
    if p.is_file():
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            text = ""
    out = _parse_records(text)
    _records_cache = {"path": key[0], "ino": key[1], "mtime_ns": key[2],
                      "size": key[3], "offset": len(text.encode("utf-8")),
                      "records": out}
    return out


def latest_for_path(path: str) -> dict | None:
    """Latest record for an exact path string, or None."""
    if not path:
        return None
    for rec in reversed(read_records()):
        if rec.get("path") == str(path):
            return rec
    return None


def lookup_parent(paths) -> dict | None:
    """First latest record found under any of the candidate path strings."""
    if isinstance(paths, str):
        paths = [paths]
    for p in paths or []:
        rec = latest_for_path(p)
        if rec is not None:
            return rec
    return None


def recipe_fields(record: dict | None) -> dict:
    """The A1 recipe fields of a record, without path/ts/source — the
    part that travels when an image is copied, promoted, or saved on.
    Empty when there is no record (nothing to carry, nothing invented)."""
    if not isinstance(record, dict):
        return {}
    fields = {k: record.get(k) for k in
              ("prompt", "workflow", "seed", "steps", "width", "height",
               "denoise", "input_image")}
    fields["loras"] = _clean_loras(record.get("loras"))
    return fields


def record_for_image(path: str, source_module: str, **fields) -> dict:
    """Build + append a record for one written image; returns the record
    (even if the append failed — callers embedding it elsewhere still
    get the recipe)."""
    rec = build_record(path, source_module, **fields)
    append_record(rec)
    return rec


def carry_fields(parent_paths, **overrides) -> dict:
    """Merged recipe fields for a copy/move/promote, including
    ``parent_image`` — the pure merge behind :func:`carry`, with no log
    write. A2 uses it to build the record that gets embedded before
    the log append (the log record's sha256 is the post-embed hash,
    computed after the embed, so it is never part of these fields)."""
    parent = lookup_parent(parent_paths)
    fields: dict = {}
    if parent is not None:
        for k in ("prompt", "workflow", "seed", "steps", "width",
                  "height", "loras", "denoise"):
            fields[k] = parent.get(k)
    for k, v in overrides.items():
        if v is not None:
            fields[k] = v
    if isinstance(parent_paths, str):
        fields["parent_image"] = parent_paths
    elif parent_paths:
        fields["parent_image"] = str(parent_paths[0])
    return fields


def carry(parent_paths, new_path: str, source_module: str,
          **overrides) -> dict:
    """Record for a copy/move/promote of an existing image: the parent's
    recipe fields travel, ``parent_image`` points at the parent, and
    ``overrides`` (non-None values only) win. No parent record found
    means a record with the parent link and everything else absent —
    never invented. ``input_image`` does not travel: it described the
    parent's generation, not this file's."""
    fields = carry_fields(parent_paths, **overrides)
    return record_for_image(new_path, source_module, **fields)
