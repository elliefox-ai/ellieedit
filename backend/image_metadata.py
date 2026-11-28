# Image metadata extraction (2026-11-28) — the Prompt section in the
# Gallery viewer and Library lightbox.
#
# What it reads (verified against real files, 2026-11-28):
#   - ComfyUI PNGs carry a `prompt` tEXt chunk: the executed API-format
#     graph as JSON. The `workflow` chunk is the UI layout (up to 385KB)
#     and is NEVER parsed or shipped here — only the `prompt` chunk.
#   - The prompt text usually does NOT sit in the CLIPTextEncode node:
#     its `text` input is a link [node_id, slot] to a string node, which
#     may link on to a concat node (StringConcatenate string_a/string_b
#     + delimiter, or CR Text Concatenate text1/text2 + separator), or a
#     YANC.MultilineString whose `string` input is itself a link (any
#     slot number, including slot 1). Some nodes keep text in `text_0`,
#     `text_1`, ... fields. The resolver below is general: it follows
#     any [id, slot] link with a visited-set and a depth cap.
#   - A chain can pass through a PromptPeek node (image -> prompt): the
#     text lives in ANOTHER image file, not in this graph. That is
#     reported as prompt_source "image" + the filename; the other file
#     is never chased (v1).
#   - Non-ComfyUI: an A1111-format `parameters` tEXt chunk on PNGs;
#     EXIF UserComment / XMP dc:description / COM segment on JPEGs.
#   - A file with none of these has no prompt metadata — that is
#     reported honestly (has_metadata False). Nothing here ever guesses
#     a prompt from pixels.
#
# Read-only: this module never writes. Results are cached per
# path|mtime_ns, mirroring the thumbnail cache's keying.

import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image
from PIL.ExifTags import TAGS

MAX_PROMPT_BYTES = 1_000_000  # refuse a prompt chunk over ~1MB
_MAX_DEPTH = 15
_CACHE_MAX = 256

_cache: dict[str, dict] = {}

# String-ish input fields, in the order they are collected from a node.
_TEXT_FIELDS = ("string", "text")
_TEXT_N_FIELDS = tuple(f"text_{i}" for i in range(10))
_CONCAT_FIELDS = ("string_a", "string_b", "text1", "text2")


def _is_link(v) -> bool:
    return isinstance(v, list) and len(v) >= 1 and isinstance(v[0], (str, int))


def _resolve_text(graph: dict, node_id, seen=None, depth=0):
    """Resolve the text of a graph node.

    Returns (text, prompt_source_file): text is the resolved prompt
    text ("" when none); prompt_source_file is the filename when the
    chain passes through a PromptPeek node (its text lives in another
    image). A visited-set + depth cap guard against cycles.
    """
    if depth > _MAX_DEPTH:
        return "", None
    seen = set() if seen is None else seen
    key = str(node_id)
    if key in seen:
        return "", None
    seen.add(key)
    node = graph.get(key)
    if not isinstance(node, dict):
        return "", None
    if node.get("class_type") == "PromptPeek":
        img = (node.get("inputs") or {}).get("image")
        return "", img if isinstance(img, str) and img else None
    inputs = node.get("inputs") or {}
    # Delimiter/separator joins concat parts; text_N blocks are
    # paragraphs and join with a blank line.
    sep = inputs.get("delimiter", inputs.get("separator"))
    parts: list[str] = []
    peek_file = None

    def _collect(value):
        nonlocal peek_file
        if isinstance(value, str):
            if value.strip():
                parts.append(value)
        elif _is_link(value):
            t, pf = _resolve_text(graph, value[0], seen, depth + 1)
            if t:
                parts.append(t)
            if pf and peek_file is None:
                peek_file = pf

    for field in _TEXT_FIELDS + _TEXT_N_FIELDS + _CONCAT_FIELDS:
        if field in inputs:
            _collect(inputs[field])
    if not parts:
        return "", peek_file
    if sep is None:
        sep = "\n\n" if any(f in inputs for f in _TEXT_N_FIELDS) else ""
    return sep.join(parts), peek_file


def _is_main_positive(title: str) -> bool:
    """The main positive prompt, as opposed to a specialised one
    (e.g. a 'FACE Positive' that only carries face details)."""
    return bool(re.search(r"positive prompt|\(prompt\)|\(positive\)",
                          title, re.I))


def _clip_texts(graph: dict):
    """First MAIN positive and first negative prompt, in graph order.

    A CLIPTextEncode* node is negative when its _meta.title contains
    "neg"; otherwise it is positive. A specialised positive (e.g.
    "FACE Positive") is only a fallback — the main prompt is the node
    titled like "CLIP Text Encode (Positive Prompt)". Each side
    resolves its `text` input through the general resolver.
    """
    positives = []  # (is_main, text, peek_file)
    negative = None
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        ct = node.get("class_type", "")
        if "CLIPTextEncode" not in ct:
            continue
        title = ((node.get("_meta") or {}).get("title") or "")
        text_input = (node.get("inputs") or {}).get("text")
        if _is_link(text_input):
            text, pf = _resolve_text(graph, text_input[0])
        elif isinstance(text_input, str):
            text, pf = text_input, None
        else:
            text, pf = "", None
        if "neg" in title.lower():
            if negative is None:
                negative = text or None
        else:
            positives.append((_is_main_positive(title), text or None, pf))
    positive = pos_file = None
    for is_main, text, pf in positives:
        if is_main:
            positive, pos_file = text, pf
            break
    if positive is None and pos_file is None and positives:
        positive, pos_file = positives[0][1], positives[0][2]
    return positive, negative, pos_file


def _scalar_inputs(node: dict):
    inputs = node.get("inputs") or {}
    return {k: v for k, v in inputs.items()
            if isinstance(v, (str, int, float, bool))}


def _parse_comfy_prompt(raw: str) -> dict:
    """Parse a ComfyUI `prompt` chunk. Never raises on bad input."""
    out = {"has_metadata": False, "prompt": None, "negative": None,
           "prompt_source": None, "prompt_source_file": None,
           "model": None, "loras": [], "seed": None, "steps": None,
           "cfg": None, "sampler": None, "scheduler": None}
    try:
        graph = json.loads(raw)
    except (ValueError, TypeError):
        return out
    if not isinstance(graph, dict) or not graph:
        return out
    positive, negative, pos_file = _clip_texts(graph)
    sampler = {}
    model = None
    loras = []
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        ct = node.get("class_type", "")
        if ct in ("KSampler", "KSamplerAdvanced") and not sampler:
            sampler = _scalar_inputs(node)
        elif ct == "UNETLoader" and model is None:
            model = _scalar_inputs(node).get("unet_name")
        elif ct == "CheckpointLoaderSimple" and model is None:
            model = _scalar_inputs(node).get("ckpt_name")
        elif ct == "LoraLoader":
            name = _scalar_inputs(node).get("lora_name")
            if isinstance(name, str) and name:
                loras.append(name)
    out["prompt"] = positive
    out["negative"] = negative
    out["model"] = model
    out["loras"] = loras
    # The chain can pass through a PromptPeek even when some text
    # resolved (a concat of literal text + a peeked image): the file is
    # always reported so the viewer can say the prompt is partial.
    if pos_file:
        out["prompt_source_file"] = pos_file
    if pos_file and not positive:
        out["prompt_source"] = "image"
    elif positive:
        out["prompt_source"] = "text"
    for key in ("seed", "steps", "cfg", "sampler_name", "scheduler"):
        if key in sampler:
            out["sampler" if key == "sampler_name" else key] = sampler[key]
    # cfg/steps/seed must be numbers when present; ignore junk.
    for key in ("seed", "steps", "cfg"):
        if out.get(key) is not None and not isinstance(out[key], (int, float)):
            out[key] = None
    found = bool(positive or negative or out["prompt_source_file"]
                 or model or loras or sampler)
    out["has_metadata"] = found
    return out


def _parse_a1111_parameters(raw: str) -> dict:
    """Parse an A1111-format `parameters` chunk (prompt, Negative
    prompt:, then a `Steps: N, Sampler: X, ...` line)."""
    out = {"has_metadata": False, "prompt": None, "negative": None,
           "prompt_source": None, "prompt_source_file": None,
           "model": None, "loras": [], "seed": None, "steps": None,
           "cfg": None, "sampler": None, "scheduler": None}
    text = raw.strip("\x00").strip()
    if not text:
        return out
    negative = None
    settings = ""
    m = re.search(r"\nNegative prompt:\s*", text)
    if m:
        prompt, rest = text[:m.start()], text[m.end():]
        m2 = re.search(r"\nSteps:\s*", rest)
        if m2:
            negative, settings = rest[:m2.start()], rest[m2.start() + 1:]
        else:
            negative, settings = rest, ""
    else:
        m2 = re.search(r"\nSteps:\s*", text)
        if m2:
            prompt, settings = text[:m2.start()], text[m2.start() + 1:]
        else:
            prompt, settings = text, ""
    prompt = prompt.strip() or None
    negative = (negative or "").strip() or None
    fields = {}
    if settings:
        for part in settings.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                fields[k.strip()] = v.strip()
    def _num(key):
        try:
            return int(fields[key])
        except (KeyError, ValueError):
            try:
                return float(fields[key])
            except (KeyError, ValueError):
                return None
    out["prompt"] = prompt
    out["negative"] = negative
    if prompt:
        out["prompt_source"] = "text"
    out["model"] = fields.get("Model") or None
    out["steps"] = _num("Steps")
    out["cfg"] = _num("CFG scale")
    out["seed"] = _num("Seed")
    out["sampler"] = fields.get("Sampler") or None
    out["scheduler"] = fields.get("Scheduler") or None
    out["has_metadata"] = bool(prompt or negative or out["model"]
                               or fields)
    return out


def _jpeg_segments(data: bytes):
    """Yield (marker, payload) for JPEG segments up to the scan data."""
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
        yield marker, data[pos + 4:pos + 2 + ln]
        pos += 2 + ln
        if marker == 0xDA:
            break


def _xmp_description(packet: bytes):
    """dc:description from an XMP packet, first Alt item."""
    try:
        root = ET.fromstring(packet)
    except ET.ParseError:
        return None
    ns = {"dc": "http://purl.org/dc/elements/1.1/",
          "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#"}
    for li in root.iter("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}li"):
        if (li.text or "").strip():
            return li.text.strip()
    desc = root.find(".//dc:description", ns)
    if desc is not None and (desc.text or "").strip():
        return desc.text.strip()
    return None


def _parse_jpeg(data: bytes, info: dict, exif) -> dict:
    out = {"has_metadata": False, "prompt": None, "negative": None,
           "prompt_source": None, "prompt_source_file": None,
           "model": None, "loras": [], "seed": None, "steps": None,
           "cfg": None, "sampler": None, "scheduler": None}
    text = None
    # EXIF UserComment first (tag 37510), then XMP, then COM.
    if exif:
        comment = exif.get(37510)
        if isinstance(comment, bytes):
            try:
                comment = comment.decode("utf-8", "replace")
            except Exception:
                comment = None
        if isinstance(comment, str):
            comment = comment.strip("\x00 \n")
            if comment.startswith("ASCII\x00"):
                comment = comment[6:].lstrip("\x00").strip()
            if comment.strip():
                text = comment.strip()
    if not text:
        for marker, payload in _jpeg_segments(data):
            if marker == 0xE1 and payload.startswith(
                    b"http://ns.adobe.com/xap/1.0/\x00"):
                found = _xmp_description(payload[29:])
                if found:
                    text = found
                    break
            if marker == 0xFE:
                try:
                    comment = payload.decode("utf-8", "replace").strip()
                except Exception:
                    comment = ""
                if comment:
                    text = comment
                    break
    if not text:
        return out
    # A comment carrying A1111 parameters parses as such; otherwise it
    # is plain prompt text.
    if "Steps:" in text or "Negative prompt:" in text:
        parsed = _parse_a1111_parameters(text)
    else:
        parsed = dict(out)
        parsed["prompt"] = text
        parsed["prompt_source"] = "text"
        parsed["has_metadata"] = True
    return parsed


def extract_metadata(path) -> dict:
    """Extract prompt metadata from an image file.

    Returns the small response dict (never the raw graph). Width and
    height are the IMAGE's own dimensions. Any parse failure yields
    has_metadata False — never an exception.
    """
    src = Path(path)
    result = {"has_metadata": False, "prompt": None, "negative": None,
              "prompt_source": None, "prompt_source_file": None,
              "model": None, "loras": [], "seed": None, "steps": None,
              "cfg": None, "sampler": None, "scheduler": None,
              "width": None, "height": None}
    try:
        st = src.stat()
    except OSError:
        return result
    key = f"{src.resolve()}|{st.st_mtime_ns}"
    cached = _cache.get(key)
    if cached is not None:
        return dict(cached)
    try:
        im = Image.open(src)
        result["width"], result["height"] = im.size
        info = im.info or {}
        ext = src.suffix.lower()
        parsed = None
        if ext == ".png":
            prompt_raw = info.get("prompt")
            if isinstance(prompt_raw, str) and prompt_raw:
                if len(prompt_raw) > MAX_PROMPT_BYTES:
                    parsed = None  # refuse an oversized chunk
                else:
                    parsed = _parse_comfy_prompt(prompt_raw)
            if (parsed is None or not parsed["has_metadata"]) \
                    and isinstance(info.get("parameters"), str):
                parsed = _parse_a1111_parameters(info["parameters"])
        elif ext in (".jpg", ".jpeg"):
            try:
                data = src.read_bytes()
            except OSError:
                data = b""
            parsed = _parse_jpeg(data, info, im.getexif())
        if parsed:
            result.update(parsed)
    except Exception:
        # A corrupt or unreadable file has no metadata to show.
        pass
    if len(_cache) >= _CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[key] = dict(result)
    return dict(result)


def clear_cache():
    _cache.clear()
