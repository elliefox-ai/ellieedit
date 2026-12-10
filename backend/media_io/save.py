"""media_io.save — policy-driven image writes.

Policies:
  save_as   — write to dest; on collision a -N suffix is chosen. NEVER
              silently overwrites. Generic Save As elsewhere = new work
              item, no tag carry.
  save_over — dest must already exist (explicit existing path required);
              overwrites it atomically.
  promote   — save_as semantics + a provenance record appended via the
              existing backend.provenance accessors (this is the only
              policy that moves work into Library per the design note).

`lineage` (optional dict): {"input_image": ..., "parent_image": ...,
"source_module": ..., "prompt"/"workflow"/... passthrough} — routed through
backend.provenance.build_record, never invented here.

Returns a structured result: {"ok": True, "path", "policy", "collision": bool,
"warnings": [...] } or {"ok": False, "error", "policy"}.
"""

from pathlib import Path

from .atomic import atomic_write_bytes, unique_target


def _image_bytes(img) -> tuple[bytes | None, str]:
    """Accept bytes or an existing path; returns (data, error)."""
    if isinstance(img, (bytes, bytearray)):
        return bytes(img), ""
    p = Path(img)
    try:
        return p.read_bytes(), ""
    except OSError as e:
        return None, f"cannot read source image: {p}: {e}"


def save(img, dest, policy: str = "save_as", lineage: dict | None = None) -> dict:
    warnings: list[str] = []
    data, err = _image_bytes(img)
    if err:
        return {"ok": False, "error": err, "policy": policy, "warnings": warnings}
    if policy not in ("save_as", "save_over", "promote"):
        return {"ok": False, "error": f"unknown policy: {policy!r}",
                "policy": policy, "warnings": warnings}

    dest = Path(dest)
    collision = False
    if policy == "save_over":
        if not dest.is_file():
            return {"ok": False, "policy": policy, "warnings": warnings,
                    "error": f"save_over requires an existing file: {dest}"}
    else:  # save_as / promote — never overwrite
        if dest.exists():
            collision = True
            dest = unique_target(dest.parent, dest.name)
            warnings.append(f"collision at destination — wrote {dest.name} "
                            "instead (nothing overwritten)")

    try:
        atomic_write_bytes(dest, data)
    except OSError as e:
        return {"ok": False, "policy": policy, "warnings": warnings,
                "error": f"write failed: {dest}: {e}"}

    if policy == "promote":
        warnings.extend(_record_promotion(dest, lineage))
    return {"ok": True, "path": str(dest), "policy": policy,
            "collision": collision, "warnings": warnings}


def _record_promotion(dest: Path, lineage: dict | None) -> list[str]:
    """Append a provenance record for a promoted image via the existing
    provenance module. Best-effort: failures become warnings, the file
    write stands."""
    warnings: list[str] = []
    try:
        from backend import provenance as prov
        lineage = lineage or {}
        rec = prov.record_for_image(
            str(dest), lineage.get("source_module", "media_io.promote"),
            prompt=lineage.get("prompt"),
            workflow=lineage.get("workflow"),
            input_image=lineage.get("input_image"),
            parent_image=lineage.get("parent_image"))
        prov.append_record(rec)
    except Exception as e:
        warnings.append(f"provenance record failed: {e}")
    return warnings
