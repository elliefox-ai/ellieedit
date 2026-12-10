"""media_io.lineage — minimal provenance chain reader (skeleton).

of(path) returns what exists in the provenance ledger (source -> outputs);
nothing is invented. Sparse data comes back as a thin placeholder structure
— the API contract matters more than depth tonight.
"""

from pathlib import Path


def of(path: str) -> dict:
    """Read the provenance record chain for an image.

    Returns {"path", "found", "record", "inputs", "outputs"}:
      record  — the latest provenance record for the path, or None
      inputs  — [input_image, parent_image] from that record (truthy only)
      outputs — records whose input_image/parent_image reference this path
    """
    path = str(path)
    try:
        from backend import provenance as prov
    except Exception as e:  # pragma: no cover
        return {"path": path, "found": False, "record": None,
                "inputs": [], "outputs": [],
                "error": f"provenance module unavailable: {e}"}
    rec = prov.latest_for_path(path)
    inputs = []
    if rec:
        for k in ("input_image", "parent_image"):
            v = rec.get(k)
            if v:
                inputs.append(v)
    outputs = []
    try:
        norm = path.replace("\\", "/")
        for r in prov.read_records():
            for k in ("input_image", "parent_image"):
                ref = (r.get(k) or "").replace("\\", "/")
                if ref and (ref == norm or Path(ref) == Path(path)):
                    outputs.append(r.get("path"))
                    break
    except Exception:
        pass  # ledger unreadable — report what we have
    return {"path": path, "found": rec is not None, "record": rec,
            "inputs": inputs, "outputs": outputs}
