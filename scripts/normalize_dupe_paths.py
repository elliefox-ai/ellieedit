#!/usr/bin/env python3
"""Normalize dupe member paths to root-relative (2026-12-09, fix 4).

Family/index JSONs and the verdict ledger historically mix absolute
(_DupeGatherer/staging/...) and root-relative member paths. This script
rewrites ABSOLUTE paths that live under the dupe root to root-relative form
in:
  .dupes/families/*.json   (member "path" and "abs_path" fields,
                            index "first_member")
  .dupes/index.json        (row "first_member")

Dry-run by default: prints what WOULD change, writes nothing.
--apply: performs the rewrites (atomic tmp+replace per file) and APPENDS a
ledger note per changed family file recording the normalization. The
ledger's existing records are never rewritten — append-only by design.

Paths outside the dupe root (other allowlist roots, vanished files) are
SKIPPED, never touched. The jail is respected absolutely.

Usage:
  python3 scripts/normalize_dupe_paths.py [dupe_root]           # dry run
  python3 scripts/normalize_dupe_paths.py --apply [dupe_root]   # DO IT

DO NOT run --apply without reviewing the dry-run output first.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_ROOT = "/mnt/shared/_Incoming/DupeReview"


def inside_root(abs_path: Path, root: Path) -> bool:
    try:
        abs_path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def to_rel(member_path: str, root: Path) -> str | None:
    """Root-relative form for absolute in-root paths; None otherwise."""
    p = Path(str(member_path).replace("\\", "/"))
    if not p.is_absolute():
        return None                       # already relative — leave it
    if not inside_root(p, root):
        return None                       # outside the jail — skip
    return str(p.resolve().relative_to(root.resolve()))


def normalize_members(members: list, root: Path) -> tuple[dict, int]:
    """In-place member path rewrite -> ({old: new}, change count)."""
    changed: dict = {}
    for m in members or []:
        rel = to_rel(m.get("path", ""), root)
        if rel and rel != m.get("path"):
            changed[m["path"]] = rel
            m["path"] = rel
            if m.get("abs_path"):
                m["abs_path"] = rel
    return changed, len(changed)


def write_atomic(p: Path, data) -> None:
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=DEFAULT_ROOT)
    ap.add_argument("--apply", action="store_true",
                    help="write changes + append ledger notes (default: dry run)")
    args = ap.parse_args()

    root = Path(args.root)
    data_dir = root / ".dupes"
    ledger = Path(__file__).resolve().parents[1] / ".dupe-verdicts.jsonl"
    if not data_dir.is_dir():
        print(f"no .dupes data dir at {data_dir}", file=sys.stderr)
        return 1

    fam_dir = data_dir / "families"
    n_files = n_members = 0
    ledger_notes: list[str] = []

    for fp in sorted(fam_dir.glob("fam-*.json")):
        try:
            fam = json.loads(fp.read_text())
        except (OSError, json.JSONDecodeError) as e:
            print(f"SKIP {fp.name}: {e}")
            continue
        changed, n = normalize_members(fam.get("members"), root)
        if not n:
            continue
        n_files += 1
        n_members += n
        first = (fam.get("members") or [{}])[0].get("path", "")
        if first:
            fam["first_member"] = first
        note = "path normalization: " + "; ".join(f"{a} -> {b}" for a, b in changed.items())
        print(f"{'WOULD WRITE' if not args.apply else 'WRITE'} {fp.name}: "
              f"{n} member path(s)")
        for a, b in changed.items():
            print(f"    {a} -> {b}")
        if args.apply:
            write_atomic(fp, fam)
            ledger_notes.append(note)

    idx_path = data_dir / "index.json"
    try:
        idx = json.loads(idx_path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"SKIP index.json: {e}")
        idx = None
    if idx is not None:
        n_idx = 0
        for row in idx.get("families", []):
            rel = to_rel(row.get("first_member", ""), root)
            if rel and rel != row.get("first_member"):
                row["first_member"] = rel
                n_idx += 1
        if n_idx:
            print(f"{'WOULD WRITE' if not args.apply else 'WRITE'} index.json: "
                  f"{n_idx} first_member path(s)")
            n_files += 1
            n_members += n_idx
            if args.apply:
                write_atomic(idx_path, idx)

    print(f"\n{'' if args.apply else 'DRY RUN — '}"
          f"{n_files} file(s), {n_members} path(s) "
          f"{'changed' if args.apply else 'would change'}")

    if args.apply and ledger_notes:
        with ledger.open("a") as fh:
            for note in ledger_notes:
                fh.write(json.dumps({
                    "ts": datetime.now(timezone.utc).astimezone()
                              .isoformat(timespec="seconds"),
                    "family": "",
                    "members": {},
                    "note": note[:500],
                }, ensure_ascii=False) + "\n")
        print(f"appended {len(ledger_notes)} ledger note(s) to {ledger}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
