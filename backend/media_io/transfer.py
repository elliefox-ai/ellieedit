"""media_io.move / copy / delete — file transfers with sidecar re-pointing
and reversible (staged) deletion.
"""

import shutil
from pathlib import Path

from .atomic import sha256_of, unique_target
from . import sidecars


def _jail_rel(p: Path, jail: Path | None) -> str:
    """Root-relative form when a jail root is given, else absolute string."""
    if jail is None:
        return str(p)
    try:
        return str(p.resolve().relative_to(Path(jail).resolve()))
    except ValueError:
        return str(p)


def move(paths, dest, *, jail=None, context=None) -> dict:
    """Move image file(s) into dest (a directory), then re-point every
    registered sidecar that references the old paths.

    Per-file safety: collision -> -N suffix (never overwrites), sha256
    verified identical after the move, optional jail-check. On hash
    mismatch the file is LEFT AT THE DESTINATION and reported as an error
    (legacy routers/dupe behavior — the bytes are intact, only the check
    failed, so moving back would discard a possibly-good copy).

    Returns {"moved": [{from, to, from_rel, to_rel, sha256}], "errors": [...],
             "sidecars": {...}} — errors use the same message formats as the
    legacy proposals move path.
    """
    dest_dir = Path(dest)
    if not dest_dir.is_dir():
        return {"moved": [], "errors": [f"destination is not a directory: {dest_dir}"],
                "sidecars": {}}
    moved, errors = [], []
    for entry in paths:
        # Entries may be plain paths or (label, path) pairs; the label keeps
        # caller-facing error strings in the caller's own path vocabulary.
        label, raw = entry if isinstance(entry, tuple) else (str(entry), entry)
        src = Path(raw)
        try:
            if jail is not None:
                src.resolve().relative_to(Path(jail).resolve())
            elif not src.is_absolute():
                errors.append(f"outside dupe root, not moved: {label}")
                continue
        except ValueError:
            errors.append(f"outside dupe root, not moved: {label}")
            continue
        if not src.is_file():
            errors.append(f"missing on disk, not moved: {label}")
            continue
        before = sha256_of(src)
        pre_stat = src.stat()
        dst = unique_target(dest_dir, src.name)
        try:
            shutil.move(str(src), str(dst))
        except OSError as e:
            errors.append(f"move failed: {label}: {e}")
            continue
        if sha256_of(dst) != before:
            errors.append(f"hash changed after move: {dst.name} — left in place")
            continue
        moved.append({
            "from_abs": str(src), "to_abs": str(dst),
            "from_rel": _jail_rel(src, jail), "to_rel": _jail_rel(dst, jail),
            "sha256": before,
            "from_mtime_ns": pre_stat.st_mtime_ns,
            "from_size": pre_stat.st_size,
        })
    result = {"moved": moved, "errors": errors, "sidecars": {}}
    if moved:
        result["sidecars"] = sidecars.repoint_all(moved, context)
    return result


def copy(paths, dest, *, jail=None, context=None) -> dict:
    """Copy image file(s) into dest (collision -> -N suffix). New paths are
    staged into the provenance hash cache; append-only ledgers are NOT
    re-pointed (the old paths still exist and their history stays true)."""
    dest_dir = Path(dest)
    if not dest_dir.is_dir():
        return {"copied": [], "errors": [f"destination is not a directory: {dest_dir}"],
                "sidecars": {}}
    copied, errors = [], []
    for raw in paths:
        src = Path(raw)
        if not src.is_file():
            errors.append(f"missing on disk, not copied: {raw}")
            continue
        dst = unique_target(dest_dir, src.name)
        try:
            shutil.copyfile(str(src), str(dst))
        except OSError as e:
            errors.append(f"copy failed: {raw}: {e}")
            continue
        copied.append({
            "from_abs": str(src), "to_abs": str(dst),
            "from_rel": _jail_rel(src, jail), "to_rel": _jail_rel(dst, jail),
            "sha256": sha256_of(dst),
        })
    result = {"copied": copied, "errors": errors, "sidecars": {}}
    if copied:
        warns: list[str] = []
        sidecars.register_hash_cache_entries([c["to_abs"] for c in copied], warns)
        result["sidecars"] = {"provenance_hash_cache": {"ok": not warns,
                                                         "warnings": warns}}
    return result


def delete(paths, policy: str = "trash", *, context=None) -> dict:
    """Stage-and-move into the configured trash root. NEVER hard-deletes
    (reversible-curation discipline): restoring a file is moving it out of
    the trash. policy must be 'trash' (the only supported one tonight)."""
    if policy not in ("trash", "stage"):
        return {"deleted": [], "errors": [f"unsupported delete policy: {policy!r} "
                                          "(only stage-and-move exists)"], "sidecars": {}}
    from .config import trash_root
    trash = trash_root()
    trash.mkdir(parents=True, exist_ok=True)
    deleted, errors = [], []
    for raw in paths:
        src = Path(raw)
        if not src.is_file():
            errors.append(f"missing on disk, not deleted: {raw}")
            continue
        dst = unique_target(trash, src.name)
        try:
            shutil.move(str(src), str(dst))
        except OSError as e:
            errors.append(f"delete (stage) failed: {raw}: {e}")
            continue
        deleted.append({"from_abs": str(src), "staged_to": str(dst),
                        "restorable": True})
    return {"deleted": deleted, "errors": errors, "sidecars": {}}
