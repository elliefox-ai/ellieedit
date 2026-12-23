# Per-image provenance embedding (issue #14, A2).
#
# A1 stores the recipe in the append-only ``data/provenance.jsonl`` log,
# keyed by file path — so a copy, rename, or promote loses the link
# between a file and its record. A2 embeds the full A1 record IN the
# image file at generation/save time, so the recipe travels with the
# bytes. The jsonl log stays the append-only backup of record; this
# module never replaces it, and it never rewrites existing files —
# embedding happens only at a write path that is already creating the
# file (FoxDen generation, Update saves, Library promote, FaceCycle,
# Puppet render). No backfill, no background pass over the library.
#
# Format (chosen 2026-11-28, Alexander: embed per-image first, index
# on top, keyed by sha256):
#   - PNG: a tEXt chunk with keyword ``ellieedit_provenance`` whose
#     value is the record as compact JSON (ensure_ascii, so it is
#     Latin-1 safe). Inserted right after IHDR; an existing chunk is
#     replaced, never duplicated.
#   - JPEG: a COM segment (marker 0xFE) whose payload is
#     ``b"ellieedit_provenance\\x00"`` + the same compact JSON.
#     Inserted right after SOI; an existing segment is replaced.
#
# Byte-level, no re-encode: PNG chunks are spliced in and JPEG
# segments are inserted, so pixels, existing chunks (ComfyUI
# ``prompt``/``workflow``, A1111 ``parameters``), and EXIF data are
# untouched. Writes are atomic (temp file in the same directory +
# os.replace) so a failed embed never leaves a torn file. Every
# function here is best-effort and never raises: a failed embed logs
# and returns False/None, and the caller carries on — the jsonl
# record is still the fallback.

import hashlib
import json
import logging
import os
import struct
import zlib
from pathlib import Path

from . import provenance as _prov

log = logging.getLogger("ellieedit.provenance_embed")

CHUNK_KEY = "ellieedit_provenance"
JPEG_MAGIC = b"ellieedit_provenance\x00"
MAX_EMBED_BYTES = 1_000_000  # refuse a record payload over ~1MB
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SOI = b"\xff\xd8"


def _payload(record: dict) -> bytes | None:
    """The canonical record as compact JSON bytes, or None if it cannot
    be represented (unserializable, or over the size cap)."""
    if not isinstance(record, dict):
        return None
    try:
        raw = json.dumps(record, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        return None
    if not raw or len(raw) > MAX_EMBED_BYTES:
        return None
    # Latin-1-safe on the wire: non-ASCII is escaped so the PNG tEXt
    # value (Latin-1) and the JPEG COM payload stay byte-exact.
    try:
        return json.dumps(record, ensure_ascii=True,
                          separators=(",", ":")).encode("ascii")
    except (TypeError, ValueError):
        return None


def _parse_record(raw: bytes) -> dict | None:
    """Parse embedded JSON -> a record dict, or None. A record is a
    dict with version 1; anything else is not ours."""
    try:
        rec = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(rec, dict) or rec.get("version") != 1:
        return None
    return rec


def _atomic_write(path: Path, data: bytes) -> bool:
    """Write data to path atomically (temp file + os.replace)."""
    tmp = path.with_name(f".{path.name}.ee-prov-{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        return True
    except OSError:
        log.warning("provenance embed write failed for %s", path,
                    exc_info=True)
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


# --- PNG ------------------------------------------------------------------

def _png_chunks(data: bytes):
    """Yield (type, start, data_start, data_end, end) per chunk.
    Raises ValueError on a malformed header."""
    if len(data) < 8 or data[:8] != _PNG_SIG:
        raise ValueError("not a PNG")
    pos = 8
    first = True
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        dstart = pos + 8
        dend = dstart + length
        end = dend + 4
        if end > len(data):
            raise ValueError("truncated PNG chunk")
        if first and ctype != b"IHDR":
            raise ValueError("first PNG chunk is not IHDR")
        first = False
        yield ctype, pos, dstart, dend, end
        pos = end
        if ctype == b"IEND":
            break


def read_png_record(data: bytes) -> dict | None:
    """The embedded record in PNG bytes, or None. Scans chunk headers
    only — image data is never decompressed."""
    try:
        chunks = list(_png_chunks(data))
    except ValueError:
        return None
    for ctype, _s, dstart, dend, _e in chunks:
        if ctype != b"tEXt":
            continue
        raw = data[dstart:dend]
        nul = raw.find(b"\x00")
        if nul <= 0:
            continue
        try:
            keyword = raw[:nul].decode("latin-1")
            text = raw[nul + 1:].decode("latin-1")
        except UnicodeDecodeError:
            continue
        if keyword == CHUNK_KEY:
            return _parse_record(text.encode("latin-1"))
    return None


def embed_png(data: bytes, payload: bytes) -> bytes | None:
    """PNG bytes with the provenance tEXt chunk inserted after IHDR
    (replacing an existing one). Returns None on malformed input."""
    try:
        chunks = list(_png_chunks(data))
    except ValueError:
        return None
    text = CHUNK_KEY.encode("latin-1") + b"\x00" + payload
    crc = zlib.crc32(b"tEXt" + text) & 0xFFFFFFFF
    new_chunk = (struct.pack(">I", len(text)) + b"tEXt" + text
                 + struct.pack(">I", crc))
    out = bytearray()
    out += data[:8]  # signature
    inserted = False
    last_end = 8
    for ctype, start, _ds, _de, end in chunks:
        last_end = end
        if ctype == b"tEXt":
            # Drop an existing provenance chunk (any position).
            raw = data[_ds:_de]
            nul = raw.find(b"\x00")
            if nul > 0 and raw[:nul].decode("latin-1", "replace") == CHUNK_KEY:
                continue
        if ctype == b"IHDR":
            out += data[start:end]
            out += new_chunk
            inserted = True
        else:
            out += data[start:end]
    if not inserted:
        return None
    out += data[last_end:]  # preserve any trailing bytes after IEND
    return bytes(out)


# --- JPEG -----------------------------------------------------------------

def _jpeg_segments(data: bytes):
    """Yield (marker, payload_start, payload_end, seg_end) for JPEG
    segments up to the scan data. Mirrors image_metadata._jpeg_segments
    but also reports segment boundaries for splicing."""
    if len(data) < 2 or data[:2] != _JPEG_SOI:
        raise ValueError("not a JPEG")
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        ln = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if ln < 2 or pos + 2 + ln > len(data):
            break
        yield marker, pos + 4, pos + 2 + ln, pos + 2 + ln
        pos += 2 + ln
        if marker == 0xDA:
            break


def read_jpeg_record(data: bytes) -> dict | None:
    """The embedded record in JPEG bytes, or None. Looks for a COM
    segment carrying the magic prefix; other COM segments are ignored."""
    try:
        segments = list(_jpeg_segments(data))
    except ValueError:
        return None
    for marker, pstart, pend, _end in segments:
        if marker != 0xFE:
            continue
        payload = data[pstart:pend]
        if payload.startswith(JPEG_MAGIC):
            return _parse_record(payload[len(JPEG_MAGIC):])
    return None


def embed_jpeg(data: bytes, payload: bytes) -> bytes | None:
    """JPEG bytes with the provenance COM segment inserted right after
    SOI (replacing an existing one). Scan data is untouched — no
    re-encode. Returns None on malformed input or an oversized
    payload (COM length field is 16-bit)."""
    full = JPEG_MAGIC + payload
    if len(full) + 2 > 0xFFFF:
        return None
    try:
        segments = list(_jpeg_segments(data))
    except ValueError:
        return None
    com = b"\xff\xfe" + struct.pack(">H", len(full) + 2) + full
    # The COM goes right after SOI (before every other segment — a
    # segment after SOS would be scan data, not a segment). Drop any
    # existing provenance COM, keep everything else byte-for-byte.
    out = bytearray(data[:2])  # SOI
    out += com
    for marker, pstart, pend, send in segments:
        seg_start = pstart - 4
        if marker == 0xFE and data[pstart:pend].startswith(JPEG_MAGIC):
            continue
        out += data[seg_start:send]
    # Everything after the last parsed segment (scan data + EOI) follows.
    tail_from = segments[-1][3] if segments else 2
    out += data[tail_from:]
    return bytes(out)


# --- public API -------------------------------------------------------------

def embed_record(path, record: dict) -> bool:
    """Embed a provenance record into the image file at ``path``
    (PNG tEXt / JPEG COM, byte-level, no re-encode). Best-effort:
    returns False — never raises — when the file is not a PNG/JPEG,
    is malformed, or the write fails. The caller keeps its jsonl
    record regardless; the embedded copy is additive."""
    payload = _payload(record)
    if payload is None:
        return False
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError:
        log.warning("provenance embed read failed for %s", p, exc_info=True)
        return False
    # Idempotent: the identical record already embedded is a success,
    # not a rewrite.
    try:
        if data[:8] == _PNG_SIG:
            if read_png_record(data) == record:
                return True
            new = embed_png(data, payload)
        elif data[:2] == _JPEG_SOI:
            if read_jpeg_record(data) == record:
                return True
            new = embed_jpeg(data, payload)
        else:
            return False
    except Exception:
        log.warning("provenance embed failed for %s", p, exc_info=True)
        return False
    if new is None:
        return False
    return _atomic_write(p, new)


def _sha256_file(path: Path) -> str | None:
    """Streaming sha256 of a file, or None when it cannot be read."""
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def record_embedded(abspath, log_path: str, source_module: str,
                    **fields) -> dict:
    """A2 write-path helper: build the A1 record, embed it into the
    file at ``abspath``, then append the log record with the file's
    TRUE post-embed sha256. Returns the log record.

    Why this order: a sha256 is a property of the final bytes, and the
    record is part of those bytes — so the embedded copy carries
    sha256 None (hash not yet known) and the log copy carries the hash
    of the bytes as they now stand. A caller passing sha256 in fields
    has it ignored: the post-embed hash is the only true one.

    Best-effort throughout, like the rest of provenance: the embed
    never raises, a missing/unwritable file still gets its log record
    (with sha256 None), and the caller never has to handle failure."""
    fields = {k: v for k, v in fields.items()
              if k not in ("sha256", "path")}
    rec = _prov.build_record(log_path, source_module, sha256=None,
                             **fields)
    try:
        embed_record(abspath, rec)
    except Exception:
        log.warning("provenance embed failed for %s", abspath,
                    exc_info=True)
    rec["sha256"] = _sha256_file(Path(abspath))
    _prov.append_record(rec)
    return rec


def read_embedded_record(path) -> dict | None:
    """The embedded provenance record in the image file at ``path``,
    or None when there is none / the file is unreadable / malformed.
    Never raises."""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError:
        return None
    try:
        if data[:8] == _PNG_SIG:
            return read_png_record(data)
        if data[:2] == _JPEG_SOI:
            return read_jpeg_record(data)
    except Exception:
        log.warning("provenance embed read failed for %s", p, exc_info=True)
    return None


# --- original-metadata preservation (save-over paths) -----------------------
#
# When Update "Save Over" replaces a source file with a render, the
# source's OWN generation metadata (ComfyUI `prompt`/`workflow` tEXt,
# A1111 `parameters`, ...) would be destroyed. These helpers carry it
# into the new file under non-colliding keywords so all three stories
# coexist in one file:
#   - the render's metadata under the standard keywords,
#   - the source's metadata under `original_<keyword>` keywords,
#   - `ellieedit_provenance` (ours) as-is.
#
# Byte-level, no re-encode, atomic temp+replace, best-effort: a failure
# logs and returns False, never raises — the save itself still happened
# and the jsonl log still records it.
#
# Formats:
#   - PNG: each preserved keyword becomes its own tEXt chunk inserted
#     after IHDR (same convention as embed_png). Existing `original_*`
#     chunks for the same keyword are replaced by the freshly spliced
#     copy. Source parsing covers tEXt and iTXt (uncompressed and
#     zlib-compressed, decompressed with the stdlib); compressed values
#     are written back as plain tEXt.
#   - JPEG: ONE COM segment right after SOI with the magic prefix
#     ``ellieedit_original\x00`` followed by entries
#     ``keyword\x00value_utf8\x00`` sorted by keyword. Existing
#     original COM segments (same magic) are replaced. Deterministic:
#     same inputs -> byte-identical segment.

ORIGINAL_PREFIX = "original_"
JPEG_ORIGINAL_MAGIC = b"ellieedit_original\x00"
# Per-keyword cap, matching the provenance embed's ~1MB ceiling
# (the ComfyUI `workflow` chunk at ~385KB fits comfortably).
MAX_ORIGINAL_CHUNK_BYTES = 1_000_000


def _iter_source_texts(data: bytes):
    """Yield (keyword, value_bytes) text metadata from image bytes.

    PNG: tEXt (latin-1) and iTXt (utf-8, compression flag honoured,
    zlib decompressed). JPEG: the original-COM entry format defined
    above. Never raises; malformed input yields nothing."""
    try:
        if data[:8] == _PNG_SIG:
            for ctype, _s, dstart, dend, _e in _png_chunks(data):
                if ctype not in (b"tEXt", b"iTXt"):
                    continue
                raw = data[dstart:dend]
                try:
                    if ctype == b"tEXt":
                        nul = raw.find(b"\x00")
                        if nul <= 0:
                            continue
                        kw = raw[:nul].decode("latin-1")
                        val = raw[nul + 1:]
                    else:
                        nul = raw.find(b"\x00")
                        if nul <= 0:
                            continue
                        kw = raw[:nul].decode("latin-1")
                        rest = raw[nul + 1:]
                        nul2 = rest.find(b"\x00")
                        if nul2 < 0:
                            continue
                        comp_flag, comp_method = rest[0], rest[1]
                        body = rest[2 + nul2 + 1 + 4:]
                        if comp_flag == 1:
                            if comp_method != 0:
                                continue
                            body = zlib.decompress(body)
                        val = body.decode("utf-8").encode("utf-8")
                except (ValueError, zlib.error,
                        UnicodeDecodeError, IndexError):
                    continue
                yield kw, val
        elif data[:2] == _JPEG_SOI:
            for marker, pstart, pend, _end in _jpeg_segments(data):
                if marker != 0xFE:
                    continue
                payload = data[pstart:pend]
                if not payload.startswith(JPEG_ORIGINAL_MAGIC):
                    continue
                body = payload[len(JPEG_ORIGINAL_MAGIC):]
                while body:
                    nul = body.find(b"\x00")
                    if nul <= 0:
                        break
                    kw = body[:nul].decode("latin-1")
                    rest = body[nul + 1:]
                    nul2 = rest.find(b"\x00")
                    if nul2 < 0:
                        break
                    yield kw, rest[:nul2]
                    body = rest[nul2 + 1:]
    except ValueError:
        return


def harvest_original_chunks(path) -> list[tuple[str, bytes]] | None:
    """The source file's text metadata worth carrying forward.

    Skips our own `ellieedit_provenance` chunk and any keyword already
    `original_`-prefixed (those are carried as themselves, preserving
    the OLDEST original across nested save-over chains). Returns None
    when nothing relevant exists or the file cannot be read."""
    p = Path(path)
    try:
        data = p.read_bytes()
    except OSError:
        log.warning("original-chunk harvest read failed for %s", p)
        return None
    out: dict[str, bytes] = {}
    carried: dict[str, bytes] = {}
    for kw, val in _iter_source_texts(data):
        if kw == CHUNK_KEY or kw.startswith(ORIGINAL_PREFIX):
            if kw.startswith(ORIGINAL_PREFIX) and not kw.startswith(CHUNK_KEY):
                # carried forward unchanged, oldest wins (first seen)
                carried.setdefault(kw, val)
            continue
        if len(val) > MAX_ORIGINAL_CHUNK_BYTES:
            continue
        out.setdefault(kw, val)
    # Carried originals go FIRST so apply's first-occurrence dedupe
    # keeps the oldest chain original over a freshly prefixed keyword.
    return list(carried.items()) + list(out.items()) or None


def _png_apply_originals(data: bytes, chunks: list[tuple[str, bytes]]):
    """PNG bytes with one tEXt chunk per (keyword, value) inserted after
    IHDR, replacing any existing tEXt with the same keyword. None on
    malformed input or a non-latin-1 keyword."""
    # Dedupe by destination keyword keeping the FIRST occurrence, so a
    # carried `original_workflow` (oldest chain original) is never
    # overwritten by a freshly prefixed `workflow` from the same file.
    seen: dict[str, bytes] = {}
    for kw, val in chunks:
        dest_kw = kw if kw.startswith(ORIGINAL_PREFIX) \
            else ORIGINAL_PREFIX + kw
        seen.setdefault(dest_kw, val)
    new_chunks = []
    for dest_kw, val in seen.items():
        try:
            kw_b = dest_kw.encode("latin-1")
        except UnicodeEncodeError:
            return None
        text = kw_b + b"\x00" + val
        crc = zlib.crc32(b"tEXt" + text) & 0xFFFFFFFF
        new_chunks.append(struct.pack(">I", len(text)) + b"tEXt" + text
                          + struct.pack(">I", crc))
    try:
        spans = list(_png_chunks(data))
    except ValueError:
        return None
    drop = {kw.encode("latin-1") for kw in seen}
    out = bytearray(data[:8])
    last_end = 8
    inserted = False
    for ctype, start, dstart, dend, end in spans:
        last_end = end
        if ctype == b"tEXt":
            nul = data[dstart:dend].find(b"\x00")
            if nul > 0 and bytes(data[dstart:dstart + nul]) in drop:
                continue
        out += data[start:end]
        if ctype == b"IHDR":
            for c in new_chunks:
                out += c
            inserted = True
    if not inserted:
        return None
    out += data[last_end:]
    return bytes(out)


def _jpeg_apply_originals(data: bytes, chunks: list[tuple[str, bytes]]):
    """JPEG bytes with one `ellieedit_original` COM segment after SOI
    (replacing an existing one). Entries sorted by keyword so the
    segment is deterministic. None on malformed input or oversized
    payload (16-bit COM length)."""
    seen: dict[str, bytes] = {}
    for kw, val in chunks:
        dest_kw = kw if kw.startswith(ORIGINAL_PREFIX) \
            else ORIGINAL_PREFIX + kw
        seen.setdefault(dest_kw, val)
    entries = b"".join(
        dest_kw.encode("latin-1") + b"\x00" + val + b"\x00"
        for dest_kw, val in sorted(seen.items()))
    full = JPEG_ORIGINAL_MAGIC + entries
    if len(full) + 2 > 0xFFFF:
        return None
    try:
        segments = list(_jpeg_segments(data))
    except ValueError:
        return None
    com = b"\xff\xfe" + struct.pack(">H", len(full) + 2) + full
    out = bytearray(data[:2])
    out += com
    for marker, pstart, pend, send in segments:
        if marker == 0xFE and data[pstart:pend].startswith(JPEG_ORIGINAL_MAGIC):
            continue
        out += data[pstart - 4:send]
    tail_from = segments[-1][3] if segments else 2
    out += data[tail_from:]
    return bytes(out)


def apply_original_chunks(dest_path, harvested) -> bool:
    """Write harvested source metadata into the dest file under
    `original_<keyword>` keywords. Best-effort, atomic, never raises."""
    if not harvested:
        return False
    p = Path(dest_path)
    try:
        data = p.read_bytes()
        if data[:8] == _PNG_SIG:
            new = _png_apply_originals(data, harvested)
        elif data[:2] == _JPEG_SOI:
            new = _jpeg_apply_originals(data, harvested)
        else:
            return False
    except Exception:
        log.warning("original-chunk apply failed for %s", p, exc_info=True)
        return False
    if new is None:
        return False
    return _atomic_write(p, new)


def preserve_original_chunks(dest_path, source_path) -> bool:
    """Convenience wrapper: harvest the source's text metadata and write
    it into the dest under `original_*` keywords. False (nothing
    written) when the source has no relevant chunks or either step
    fails. NOTE for save-over call sites where dest IS the source: the
    copy overwrites the source bytes, so harvest BEFORE the copy and
    apply after — this wrapper is for cases where the two paths are
    distinct files."""
    harvested = harvest_original_chunks(source_path)
    if not harvested:
        return False
    return apply_original_chunks(dest_path, harvested)


def carry_text_chunks(source_bytes: bytes, dest_png_bytes: bytes) -> bytes:
    """Dest PNG bytes carrying the source file's text metadata VERBATIM
    (same keywords — ComfyUI `prompt`/`workflow`, A1111 `parameters`,
    carried `original_*`, and our own `ellieedit_provenance`).

    Reveal-original commit (2026-12-22): the painted mix replaces the
    result's pixels in place, but the result is still B — the render
    generated off A — so B's own metadata stays B's, under its own
    keywords (unlike save-over's harvest, which prefixes a consumed
    source's chunks with `original_`). No new provenance record is
    written anywhere by this helper; it only splices existing chunks
    into the new pixel bytes. Best-effort: malformed input returns the
    dest bytes unchanged."""
    try:
        if dest_png_bytes[:8] != _PNG_SIG:
            return dest_png_bytes
        seen: dict[str, bytes] = {}
        for kw, val in _iter_source_texts(source_bytes):
            if len(val) > MAX_ORIGINAL_CHUNK_BYTES:
                continue
            seen.setdefault(kw, val)   # first occurrence wins
        if not seen:
            return dest_png_bytes
        new_chunks = []
        for kw, val in seen.items():
            try:
                kw_b = kw.encode("latin-1")
            except UnicodeEncodeError:
                continue
            text = kw_b + b"\x00" + val
            crc = zlib.crc32(b"tEXt" + text) & 0xFFFFFFFF
            new_chunks.append(struct.pack(">I", len(text)) + b"tEXt" + text
                              + struct.pack(">I", crc))
        if not new_chunks:
            return dest_png_bytes
        spans = list(_png_chunks(dest_png_bytes))
        drop = {kw.encode("latin-1") for kw in seen}
        out = bytearray(dest_png_bytes[:8])
        last_end = 8
        inserted = False
        for ctype, start, dstart, dend, end in spans:
            last_end = end
            if ctype == b"tEXt":
                nul = dest_png_bytes[dstart:dend].find(b"\x00")
                if nul > 0 and bytes(dest_png_bytes[dstart:dstart + nul]) in drop:
                    continue
            out += dest_png_bytes[start:end]
            if ctype == b"IHDR":
                for c in new_chunks:
                    out += c
                inserted = True
        if not inserted:
            return dest_png_bytes
        out += dest_png_bytes[last_end:]
        return bytes(out)
    except Exception:
        log.warning("carry_text_chunks failed", exc_info=True)
        return dest_png_bytes
