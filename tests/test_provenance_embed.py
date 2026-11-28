"""Issue #14 A2 — per-image provenance embedding (backend/provenance_embed.py).

Byte-level, no re-encode: PNG tEXt chunk ``ellieedit_provenance`` (compact
JSON) after IHDR, JPEG COM segment (``ellieedit_provenance\\x00`` + JSON)
after SOI. All fixtures are synthetic images built in the test; no real
library file is ever touched.
"""

import hashlib
import io
import json
import os
import sys
from pathlib import Path

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend import provenance as prov
from backend.provenance_embed import (
    CHUNK_KEY,
    MAX_EMBED_BYTES,
    embed_jpeg,
    embed_png,
    embed_record,
    read_embedded_record,
    read_jpeg_record,
    read_png_record,
    record_embedded,
)


def _png_bytes(color=(10, 120, 200), size=(16, 16), chunks=None):
    info = PngInfo()
    for k, v in (chunks or {}).items():
        info.add_text(k, v)
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG", pnginfo=info)
    return buf.getvalue()


def _jpeg_bytes(color=(200, 40, 90), size=(16, 16)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=95)
    return buf.getvalue()


def _rec(**kw):
    rec = {"version": 1, "path": "a/b.png", "source_module": "foxden",
           "prompt": "a wisp in a night market", "workflow": "base",
           "seed": 42, "steps": 20, "width": 16, "height": 16,
           "loras": [{"name": "wisp-lora", "strength": 0.8}],
           "denoise": None, "input_image": None, "parent_image": None,
           "sha256": None, "ts": "2026-11-28T00:00:00"}
    rec.update(kw)
    return rec


def _pixels(data):
    return Image.open(io.BytesIO(data)).convert("RGB").tobytes()


@pytest.fixture
def prov_path(tmp_path, monkeypatch):
    """Point the provenance log at a temp file for the whole test."""
    p = tmp_path / "data" / "provenance.jsonl"
    monkeypatch.setenv("ELLIEEDIT_PROVENANCE_PATH", str(p))
    monkeypatch.setattr(prov, "_records_cache", None)
    return p


def _read_log(p):
    if not p.is_file():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


# ------------------------------------------------------- PNG round-trips

def test_png_round_trip():
    rec = _rec()
    out = embed_png(_png_bytes(), json.dumps(rec, ensure_ascii=True).encode())
    assert out is not None
    assert read_png_record(out) == rec


def test_png_preserves_existing_chunks_and_pixels():
    graph = json.dumps({"1": {"class_type": "CLIPTextEncode"}})
    data = _png_bytes(chunks={"prompt": graph, "workflow": "{}"})
    rec = _rec()
    out = embed_png(data, json.dumps(rec, ensure_ascii=True).encode())
    assert out is not None
    # Pixels are byte-identical (no re-encode).
    assert _pixels(out) == _pixels(data)
    # Existing chunks survive the splice.
    img = Image.open(io.BytesIO(out))
    assert img.text["prompt"] == graph
    assert img.text["workflow"] == "{}"
    assert img.text[CHUNK_KEY] == json.dumps(rec, ensure_ascii=True)
    assert read_png_record(out) == rec


def test_png_embed_replaces_existing_chunk_never_duplicates():
    rec_a, rec_b = _rec(seed=1), _rec(seed=2)
    once = embed_png(_png_bytes(),
                     json.dumps(rec_a, ensure_ascii=True).encode())
    twice = embed_png(once, json.dumps(rec_b, ensure_ascii=True).encode())
    assert read_png_record(twice) == rec_b
    # Exactly one provenance chunk in the file.
    assert twice.count(CHUNK_KEY.encode()) == 1


def test_png_non_ascii_prompt_survives_latin1_text():
    rec = _rec(prompt="wisp — café ☕ night")
    out = embed_png(_png_bytes(), json.dumps(rec, ensure_ascii=True).encode())
    assert read_png_record(out) == rec


# ------------------------------------------------------- JPEG round-trips

def test_jpeg_round_trip_and_pixels():
    rec = _rec()
    out = embed_jpeg(_jpeg_bytes(),
                     json.dumps(rec, ensure_ascii=True).encode())
    assert out is not None
    assert read_jpeg_record(out) == rec
    # JPEG is lossy, so pixels are compared loosely — but the image
    # must still decode, and the scan data must be untouched: the
    # only bytes added are the COM segment itself.
    assert _pixels(out) == _pixels(_jpeg_bytes())
    assert out.startswith(b"\xff\xd8\xff\xfe")


def test_jpeg_embed_replaces_existing_segment():
    rec_a, rec_b = _rec(seed=1), _rec(seed=2)
    once = embed_jpeg(_jpeg_bytes(),
                      json.dumps(rec_a, ensure_ascii=True).encode())
    twice = embed_jpeg(once, json.dumps(rec_b, ensure_ascii=True).encode())
    assert read_jpeg_record(twice) == rec_b
    assert twice.count(b"ellieedit_provenance\x00") == 1


# ------------------------------------------------------- file-level embed

def test_embed_record_png_file_round_trip_and_idempotent(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png_bytes())
    rec = _rec()
    assert embed_record(p, rec) is True
    assert read_embedded_record(p) == rec
    before = p.read_bytes()
    # Re-embedding the identical record is a success, not a rewrite.
    assert embed_record(p, rec) is True
    assert p.read_bytes() == before


def test_embed_record_overwrites(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png_bytes())
    assert embed_record(p, _rec(seed=1)) is True
    assert embed_record(p, _rec(seed=2)) is True
    assert read_embedded_record(p)["seed"] == 2


def test_embed_record_jpeg_file_round_trip(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(_jpeg_bytes())
    rec = _rec()
    assert embed_record(p, rec) is True
    assert read_embedded_record(p) == rec


def test_embed_record_non_image_and_missing_are_false(tmp_path):
    txt = tmp_path / "note.txt"
    txt.write_text("not an image")
    assert embed_record(txt, _rec()) is False
    assert txt.read_text() == "not an image"  # untouched
    assert embed_record(tmp_path / "ghost.png", _rec()) is False


def test_embed_record_refuses_oversized_and_non_record(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png_bytes())
    big = _rec(prompt="x" * (MAX_EMBED_BYTES + 1))
    assert embed_record(p, big) is False
    assert read_embedded_record(p) is None
    assert embed_record(p, "not a dict") is False


def test_read_embedded_record_none_cases(tmp_path):
    p = tmp_path / "plain.png"
    p.write_bytes(_png_bytes())
    assert read_embedded_record(p) is None
    assert read_embedded_record(tmp_path / "ghost.png") is None
    garbage = tmp_path / "garbage.png"
    garbage.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    assert read_embedded_record(garbage) is None


# ------------------------------------------------------- record_embedded

def test_record_embedded_logs_post_embed_sha(tmp_path, prov_path):
    p = tmp_path / "gen.png"
    p.write_bytes(_png_bytes())
    rec = record_embedded(p, "gen.png", "foxden", prompt="wisp",
                          seed=7, workflow="base")
    # The log record carries the hash of the final bytes.
    assert rec["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
    assert rec["prompt"] == "wisp" and rec["seed"] == 7
    # The embedded copy carries sha256 None — the hash was not known
    # when the record was embedded.
    assert read_embedded_record(p)["sha256"] is None
    rows = _read_log(prov_path)
    assert len(rows) == 1
    assert rows[0]["sha256"] == rec["sha256"]
    assert rows[0]["path"] == "gen.png"


def test_record_embedded_missing_file_still_logs(tmp_path, prov_path):
    ghost = tmp_path / "ghost.png"
    rec = record_embedded(ghost, "ghost.png", "foxden", prompt="wisp")
    assert rec["sha256"] is None  # best-effort: no file, no hash
    rows = _read_log(prov_path)
    assert len(rows) == 1 and rows[0]["path"] == "ghost.png"


def test_record_embedded_ignores_caller_sha256(tmp_path, prov_path):
    """A caller-supplied sha256 is ignored: only the post-embed hash
    of the bytes as they now stand is true."""
    p = tmp_path / "gen.png"
    p.write_bytes(_png_bytes())
    rec = record_embedded(p, "gen.png", "foxden",
                          sha256="deadbeef" * 8)
    assert rec["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
    assert rec["sha256"] != "deadbeef" * 8
