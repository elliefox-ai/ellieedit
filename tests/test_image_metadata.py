"""Image metadata extraction tests — backend/image_metadata.py plus the
gallery/library metadata endpoints. All fixtures are synthetic PNGs/JPEGs
built in the test with PIL; the real example files in the user's media
library are never copied into the repo."""

import io
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from PIL.PngImagePlugin import PngInfo

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

os.environ.setdefault("ELLIEEDIT_GALLERY_ROOT", "/tmp/nonexist-gallery")
os.environ.setdefault("ELLIEEDIT_DUPE_ROOT", "/tmp/nonexist-dupes")
os.environ.setdefault("ELLIEEDIT_LIBRARY_ROOT", "/tmp/nonexist-library")

from backend import image_metadata as meta_mod
from backend.main import app
from backend.routers import gallery as gallery_mod
from backend.routers import library as library_mod


def _png(chunks=None, size=(64, 48), fmt="PNG"):
    info = PngInfo()
    for k, v in (chunks or {}).items():
        info.add_text(k, v)
    buf = io.BytesIO()
    Image.new("RGB", size, (1, 2, 3)).save(buf, fmt, pnginfo=info)
    return buf.getvalue()


def _graph(nodes):
    return json.dumps(nodes)


def _clip(nid, text, title="CLIP Text Encode (Prompt)"):
    return {nid: {"inputs": {"text": text, "clip": ["1", 0]},
                  "class_type": "CLIPTextEncode",
                  "_meta": {"title": title}}}


def _string(nid, value):
    return {nid: {"inputs": {"string": value},
                  "class_type": "Multiline String",
                  "_meta": {"title": "Multiline String"}}}


# --- parser: ComfyUI prompt graphs ----------------------------------------

def test_direct_string_node_and_sampler(tmp_path):
    graph = {}
    graph.update({"1": {"inputs": {"unet_name": "moss/MOSS_Turbo_FP8.safetensors"},
                        "class_type": "UNETLoader",
                        "_meta": {"title": "Load Diffusion Model"}}})
    graph.update(_string("2", "Photographic, Realistic, live action\n\n"
                              "Bebop the warthog and Rocksteady the rhino."))
    graph.update(_clip("4", ["2", 0]))
    graph.update({"7": {"inputs": {"seed": 1686296413, "steps": 15,
                                   "cfg": 2.5, "sampler_name": "euler",
                                   "scheduler": "simple", "denoise": 1.0},
                        "class_type": "KSampler",
                        "_meta": {"title": "KSampler"}}})
    graph.update({"8": {"inputs": {"lora_name": "colorhold-v1.safetensors"},
                        "class_type": "LoraLoader"}})
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is True
    assert d["prompt"] == ("Photographic, Realistic, live action\n\n"
                           "Bebop the warthog and Rocksteady the rhino.")
    assert d["prompt_source"] == "text"
    assert d["seed"] == 1686296413
    assert d["steps"] == 15
    assert d["cfg"] == 2.5
    assert d["sampler"] == "euler"
    assert d["scheduler"] == "simple"
    assert d["model"] == "moss/MOSS_Turbo_FP8.safetensors"
    assert d["loras"] == ["colorhold-v1.safetensors"]
    assert (d["width"], d["height"]) == (64, 48)


def test_concat_chain_string_a_b(tmp_path):
    graph = {}
    graph.update(_string("11", "first part"))
    graph.update(_string("12", "second part"))
    graph.update({"10": {"inputs": {"string_a": ["11", 0],
                                    "string_b": ["12", 0], "delimiter": " "},
                        "class_type": "StringConcatenate",
                        "_meta": {"title": "Concatenate Text"}}})
    graph.update(_clip("13", ["10", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] == "first part second part"


def test_cr_concat_text1_text2(tmp_path):
    graph = {}
    graph.update(_string("21", "composition text"))
    graph.update(_string("22", "character text"))
    graph.update({"20": {"inputs": {"separator": "\n", "text1": ["21", 0],
                                    "text2": ["22", 0]},
                        "class_type": "CR Text Concatenate",
                        "_meta": {"title": "CR Text Concatenate"}}})
    graph.update(_clip("23", ["20", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    assert meta_mod.extract_metadata(p)["prompt"] == \
        "composition text\ncharacter text"


def test_text_0_field(tmp_path):
    graph = {}
    graph.update({"30": {"inputs": {"text_0": "Person A: a young woman."},
                        "class_type": "SomeNode",
                        "_meta": {"title": "Multiline String (Prompt)"}}})
    graph.update(_clip("31", ["30", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    assert meta_mod.extract_metadata(p)["prompt"] == \
        "Person A: a young woman."


def test_yanc_link_slot_1(tmp_path):
    # YANC.MultilineString whose `string` input is a link on slot 1.
    graph = {}
    graph.update(_string("42", "linked on slot one"))
    graph.update({"41": {"inputs": {"string": ["42", 1]},
                        "class_type": "YANC.MultilineString",
                        "_meta": {"title": "Multiline String"}}})
    graph.update(_clip("43", ["41", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    assert meta_mod.extract_metadata(p)["prompt"] == "linked on slot one"


def test_prompt_peek_chain(tmp_path):
    graph = {}
    graph.update({"43": {"inputs": {"image": "foxden_01582_.png"},
                        "class_type": "PromptPeek",
                        "_meta": {"title": "PromptPeek (image -> prompt)"}}})
    graph.update({"42": {"inputs": {"string": ["43", 1]},
                        "class_type": "YANC.MultilineString",
                        "_meta": {"title": "Multiline String"}}})
    graph.update({"41": {"inputs": {"string": ""},
                        "class_type": "YANC.MultilineString",
                        "_meta": {"title": "Base Prompt"}}})
    graph.update({"40": {"inputs": {"string_a": ["41", 0],
                                    "string_b": ["42", 0], "delimiter": ""},
                        "class_type": "StringConcatenate",
                        "_meta": {"title": "Concatenate Text"}}})
    graph.update(_clip("44", ["40", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] is None
    assert d["prompt_source"] == "image"
    assert d["prompt_source_file"] == "foxden_01582_.png"
    assert d["has_metadata"] is True


def test_main_positive_preferred_over_face(tmp_path):
    # A specialised FACE positive resolves to text, but the MAIN
    # positive (listed after it) goes through PromptPeek: the main
    # prompt wins, so the file reports the image source, not the
    # face fragment. Mirrors the real sky-ship file.
    graph = {}
    graph.update(_string("2", "face details only"))
    graph.update(_clip("3", ["2", 0], title="FACE Positive (specific features!)"))
    graph.update({"43": {"inputs": {"image": "foxden_01582_.png"},
                        "class_type": "PromptPeek",
                        "_meta": {"title": "PromptPeek (image -> prompt)"}}})
    graph.update({"42": {"inputs": {"string": ["43", 1]},
                        "class_type": "YANC.MultilineString",
                        "_meta": {"title": "Multiline String"}}})
    graph.update(_clip("44", ["42", 0],
                       title="CLIP Text Encode (Positive Prompt)"))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] is None
    assert d["prompt_source"] == "image"
    assert d["prompt_source_file"] == "foxden_01582_.png"


def test_partial_prompt_peek_file_reported(tmp_path):
    # Main positive = literal text + a PromptPeek branch: the text
    # resolves, but the peeked filename is still reported so the
    # viewer can say the prompt is partial.
    graph = {}
    graph.update({"43": {"inputs": {"image": "peeked.png"},
                        "class_type": "PromptPeek",
                        "_meta": {"title": "PromptPeek (image -> prompt)"}}})
    graph.update(_string("41", "literal face text"))
    graph.update({"40": {"inputs": {"string_a": ["41", 0],
                                    "string_b": ["43", 0], "delimiter": ""},
                        "class_type": "StringConcatenate",
                        "_meta": {"title": "Concatenate Text"}}})
    graph.update(_clip("44", ["40", 0],
                       title="CLIP Text Encode (Positive Prompt)"))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] == "literal face text"
    assert d["prompt_source"] == "text"
    assert d["prompt_source_file"] == "peeked.png"


def test_negative_prompt(tmp_path):
    graph = {}
    graph.update(_string("2", "a sunny beach"))
    graph.update(_clip("4", ["2", 0]))
    graph.update(_clip("5", "muddy, incoherent, abstract",
                       title="CLIP Text Encode ( Negative Prompt)"))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] == "a sunny beach"
    assert d["negative"] == "muddy, incoherent, abstract"


def test_cycle_guard_terminates(tmp_path):
    graph = {}
    graph.update({"50": {"inputs": {"string": ["51", 0]},
                        "class_type": "Multiline String"}})
    graph.update({"51": {"inputs": {"string": ["50", 0]},
                        "class_type": "Multiline String"}})
    graph.update(_clip("52", ["50", 0]))
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": _graph(graph)}))
    d = meta_mod.extract_metadata(p)
    assert d["prompt"] is None
    assert d["has_metadata"] is False


def test_bad_json_prompt_chunk(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": "not json at all"}))
    assert meta_mod.extract_metadata(p)["has_metadata"] is False


def test_oversized_prompt_chunk_refused(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png({"prompt": "x" * (meta_mod.MAX_PROMPT_BYTES + 1)}))
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is False
    assert (d["width"], d["height"]) == (64, 48)


def test_no_metadata_png(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(_png())
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is False
    assert d["prompt"] is None
    assert (d["width"], d["height"]) == (64, 48)


def test_cache_refreshes_on_mtime(tmp_path):
    p = tmp_path / "a.png"
    graph = {}
    graph.update(_string("2", "first version"))
    graph.update(_clip("4", ["2", 0]))
    p.write_bytes(_png({"prompt": _graph(graph)}))
    assert meta_mod.extract_metadata(p)["prompt"] == "first version"
    graph2 = {}
    graph2.update(_string("2", "second version"))
    graph2.update(_clip("4", ["2", 0]))
    p.write_bytes(_png({"prompt": _graph(graph2)}))
    os.utime(p, (2000000000, 2000000000))
    assert meta_mod.extract_metadata(p)["prompt"] == "second version"


# --- parser: A1111 parameters chunk ---------------------------------------

def test_a1111_parameters_chunk(tmp_path):
    params = ("a sunny beach\n"
              "Negative prompt: blurry, low quality\n"
              "Steps: 20, Sampler: Euler a, CFG scale: 7, Seed: 123, "
              "Size: 512x512, Model: modelX")
    p = tmp_path / "a.png"
    p.write_bytes(_png({"parameters": params}))
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is True
    assert d["prompt"] == "a sunny beach"
    assert d["negative"] == "blurry, low quality"
    assert d["steps"] == 20
    assert d["sampler"] == "Euler a"
    assert d["cfg"] == 7
    assert d["seed"] == 123
    assert d["model"] == "modelX"


# --- parser: JPEG ----------------------------------------------------------

def test_jpeg_no_metadata(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (1, 2, 3)).save(buf, "JPEG")
    p = tmp_path / "a.jpg"
    p.write_bytes(buf.getvalue())
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is False
    assert (d["width"], d["height"]) == (64, 48)


def test_jpeg_exif_user_comment(tmp_path):
    exif = Image.Exif()
    exif[37510] = "a prompt from exif"
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (1, 2, 3)).save(buf, "JPEG", exif=exif)
    p = tmp_path / "a.jpg"
    p.write_bytes(buf.getvalue())
    d = meta_mod.extract_metadata(p)
    assert d["has_metadata"] is True
    assert d["prompt"] == "a prompt from exif"


def test_jpeg_com_segment():
    # SOI + COM ("a prompt from com") + EOI; the segment scanner reads it.
    payload = b"a prompt from com"
    data = (b"\xff\xd8" + b"\xff\xfe" +
            (len(payload) + 2).to_bytes(2, "big") + payload + b"\xff\xd9")
    d = meta_mod._parse_jpeg(data, {}, None)
    assert d["has_metadata"] is True
    assert d["prompt"] == "a prompt from com"


def test_xmp_description_parsing():
    packet = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
              b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
              b'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
              b'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">'
              b'a prompt from xmp</rdf:li></rdf:Alt></dc:description>'
              b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    assert meta_mod._xmp_description(packet) == "a prompt from xmp"


# --- endpoints --------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    groot = tmp_path / "gallery"
    lroot = tmp_path / "library"
    groot.mkdir(parents=True)
    lroot.mkdir(parents=True)
    graph = {}
    graph.update(_string("2", "gallery prompt here"))
    graph.update(_clip("4", ["2", 0]))
    (groot / "a.png").write_bytes(_png({"prompt": _graph(graph)}))
    (lroot / "b.png").write_bytes(_png({"prompt": _graph(graph)}))
    (groot / "plain.png").write_bytes(_png())
    monkeypatch.setattr(gallery_mod, "GALLERY_ROOT", groot)
    monkeypatch.setattr(library_mod, "LIBRARY_ROOT", lroot)
    return TestClient(app)


def test_gallery_metadata_happy_path(client):
    r = client.get("/api/gallery/metadata", params={"path": "a.png"})
    assert r.status_code == 200
    d = r.json()
    assert d["has_metadata"] is True
    assert d["prompt"] == "gallery prompt here"
    assert (d["width"], d["height"]) == (64, 48)


def test_gallery_metadata_no_metadata_file(client):
    r = client.get("/api/gallery/metadata", params={"path": "plain.png"})
    assert r.status_code == 200
    assert r.json()["has_metadata"] is False


def test_gallery_metadata_missing_404(client):
    r = client.get("/api/gallery/metadata", params={"path": "nope.png"})
    assert r.status_code == 404


def test_gallery_metadata_traversal_400(client):
    r = client.get("/api/gallery/metadata", params={"path": "../secret.png"})
    assert r.status_code == 400


def test_gallery_metadata_unknown_bank_400(client):
    r = client.get("/api/gallery/metadata",
                   params={"path": "a.png", "bank": "nope"})
    assert r.status_code == 400


def test_library_metadata_happy_path(client):
    r = client.get("/api/library/metadata", params={"path": "b.png"})
    assert r.status_code == 200
    assert r.json()["prompt"] == "gallery prompt here"


def test_library_metadata_missing_404(client):
    r = client.get("/api/library/metadata", params={"path": "nope.png"})
    assert r.status_code == 404


def test_library_metadata_traversal_400(client):
    r = client.get("/api/library/metadata", params={"path": "../secret.png"})
    assert r.status_code == 400
