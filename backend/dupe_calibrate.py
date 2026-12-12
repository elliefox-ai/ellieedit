"""Verdict calibration report (2026-12-11) — read-only.

Compiles the existing approval/decline record (the append-only verdict
ledger) against the stored family edges, so clustering thresholds can
be tuned from evidence instead of vibes: per channel/mode and distance
bucket, how many families landed there, how often the reviewer marked
a member Odds ("not a duplicate" — the clean disagreement signal), how
often the family was fully affirmed, and how much is still deferred /
unresolved.

STRICTLY READ-ONLY: this module opens the ledger and family JSONs for
reading only. It writes nothing — no ledger appends, no family or index
rewrites, no cache files.

Formats (read from the code, not guessed):
  * Families: ``<dupe-data>/families/fam-*.json`` — members carry
    ``path``; edges carry ``a``/``b`` (member indexes, or paths in older
    trees), ``tier``, ``mode`` (exact|dhash|phash|style|proposal;
    absent on legacy dupelib edges) and ``distance``. Attachment-pass
    edges additionally carry ``attached: true``.
  * Ledger: JSONL, one entry per verdict POST —
    ``{ts, family, members: {path: verdict}, note}`` with verdict in
    kept|rejected|melded|deferred|odds. Append-only, latest entry per
    family wins; a death-row dismissal tombstone (flag, no members)
    flags the previous entry instead of replacing it (mirrors
    routers.dupe._verdicts). Deletion reconciliation (#66) adds
    memberless entries: ghost tombstone (flag + signal "ghost"),
    dissolve (signal "dissolved"), reformed clearing (empty members,
    signal "reformed") — all parse through the same latest-wins path;
    a ghost-tombstoned family counts as retired, not deferred.
    Odds release (2026-12-12, signal "release", members
    {path: "released"}) folds into the previous verdict map (mirrors
    routers.dupe._apply_verdict_entry): released members no longer
    count as Odds — the un-bar is a retraction of that signal, and the
    append-only history keeps the original ruling for anyone reading
    past the latest entry. Manual-link entries (signal "manual-link",
    same date) carry ordinary kept verdicts (or an empty map for
    send-to-queue) and parse as plain latest-wins; manual edges
    (mode "manual") are excluded from buckets like "related" links.
    Split entries (signal "split", 2026-12-12) likewise parse as
    plain latest-wins: a split-off group lands kept (or empty for
    send-to-queue), a staying remainder keeps its prior verdict map
    restricted to the remainder, a retired original carries an empty
    map and its family file is gone. Synthesised split edges carry
    mode "manual" and are excluded from buckets; carried-over stored
    edges keep their channels — a kept split group affirming its
    subgroup edges is honest signal, same as manual-link.
  * Proposal rulings are NOT an explicit ledger field. They are
    derived exactly as routers.dupe._proposal_decisions derives them:
    a proposed_merge family whose latest verdicts contain melded was
    accepted (merge), kept = declined (separate), rejected = declined
    (discard).

Attribution honesty: verdicts are per member, edges per pair. For a
pair family an Odds on either member condemns the pair's edge. For
larger families there is no per-edge precision in the data, so this
report is family-level: any Odds in the family marks every bucket the
family's edges fall into as containing an Odds family. A family with
edges in several buckets is counted once in EACH of those buckets
(never twice in the same bucket). Bucket percentages therefore
describe families, not edges, and need not sum to 100% across buckets.

CLI: python -m backend.dupe_calibrate [--dupe-root DIR]
     [--dupe-data DIR] [--ledger FILE]
Defaults follow the router's env conventions: ELLIEEDIT_DUPE_ROOT,
ELLIEEDIT_DUPE_DATA (default <root>/.dupes), ELLIEEDIT_DUPE_LEDGER
(default <repo>/.dupe-verdicts.jsonl).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

AFFIRMED = {"kept", "rejected", "melded"}

# Channel display order. "phash" mode in stored edges is the cluster
# engine's 63-bit DC-dropped phash, hence hash-phash63. "proposal"
# edges are merge-proposal links (distance = dhash distance to the
# matched existing member). "unknown" is legacy edges with no mode —
# reported as-is rather than guessed into a channel.
CHANNEL_ORDER = ["exact", "hash-dhash", "hash-phash63", "style",
                 "proposal", "unknown"]

_HASH_BUCKETS = ["0", "1", "2", "3", "4", "5", "6", "7-8", "9-12",
                 "13-20", "21+", "missing"]
_PHASH63_BUCKETS = ["0", "1-2", "3-4", "5-6", "7-8", "9-10", "11+",
                    "missing"]
_STYLE_BUCKETS = ["<0.70", "0.70-0.75", "0.75-0.80", "0.80-0.85",
                  "0.85-0.90", "0.90-0.95", "0.95-0.999", ">0.999",
                  "missing"]
BUCKET_ORDER = {
    "exact": ["0"],
    "hash-dhash": _HASH_BUCKETS,
    "hash-phash63": _PHASH63_BUCKETS,
    "style": _STYLE_BUCKETS,
    "proposal": _HASH_BUCKETS,
    "unknown": _HASH_BUCKETS,
}

SMALL_N = 10          # buckets under this many families get flagged


def _hash_bucket(d) -> str:
    if not isinstance(d, (int, float)) or isinstance(d, bool):
        return "missing"
    d = int(d)
    if d <= 6:
        return str(max(d, 0))
    if d <= 8:
        return "7-8"
    if d <= 12:
        return "9-12"
    if d <= 20:
        return "13-20"
    return "21+"


def _phash63_bucket(d) -> str:
    if not isinstance(d, (int, float)) or isinstance(d, bool):
        return "missing"
    d = int(d)
    if d <= 0:
        return "0"
    if d <= 2:
        return "1-2"
    if d <= 4:
        return "3-4"
    if d <= 6:
        return "5-6"
    if d <= 8:
        return "7-8"
    if d <= 10:
        return "9-10"
    return "11+"


def _style_bucket(r) -> str:
    if not isinstance(r, (int, float)) or isinstance(r, bool):
        return "missing"
    if r < 0.70:
        return "<0.70"
    if r < 0.75:
        return "0.70-0.75"
    if r < 0.80:
        return "0.75-0.80"
    if r < 0.85:
        return "0.80-0.85"
    if r < 0.90:
        return "0.85-0.90"
    if r < 0.95:
        return "0.90-0.95"
    if r <= 0.999:
        return "0.95-0.999"
    return ">0.999"


def edge_channel_bucket(edge: dict) -> tuple[str, str] | None:
    """Stored edge -> (channel, distance bucket), or None for edges
    excluded from calibration. "related" edges are cross-family links,
    not grouping evidence (cluster_engine.GROUPING_TIERS), so they are
    excluded and counted separately rather than blamed/credited for a
    family's verdicts."""
    tier = edge.get("tier")
    mode = edge.get("mode")
    dist = edge.get("distance")
    if tier == "related" or mode == "manual":
        # manual edges (2026-12-12) are human assertions with a measured
        # distance recorded for provenance — not hash evidence, so they
        # must not credit/blame a channel bucket.
        return None
    if mode == "exact" or tier in ("exact", "pixel-identical"):
        return "exact", "0"
    if mode == "dhash":
        return "hash-dhash", _hash_bucket(dist)
    if mode == "phash":
        return "hash-phash63", _phash63_bucket(dist)
    if mode == "style" or tier == "style":
        return "style", _style_bucket(dist)
    if mode == "proposal":
        return "proposal", _hash_bucket(dist)
    return "unknown", _hash_bucket(dist)


def load_ledger(path: Path) -> dict[str, dict]:
    """family_id -> latest ledger entry (tombstone-aware, mirroring
    routers.dupe._verdicts). Read-only; torn lines skipped."""
    out: dict[str, dict] = {}
    try:
        fh = path.open()
    except OSError:
        return out
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not (isinstance(e, dict) and e.get("family")):
                continue
            fam = e["family"]
            if e.get("signal") == "release" and fam in out:
                # Odds release (2026-12-12) mirrors routers.dupe: fold
                # the released members into the previous verdict map
                # instead of replacing it, so a mixed kept+odds family
                # keeps its kept ruling (and its affirmed outcome) and
                # only the released members stop counting as Odds.
                prev = out[fam]
                out[fam] = {**prev,
                            "members": {**(prev.get("members") or {}),
                                        **(e.get("members") or {})},
                            "signal": "release"}
            elif e.get("death_row_dismissed") and not e.get("members") \
                    and fam in out:
                # signal rides along (#66 ghost vs operator dismissal),
                # mirroring routers.dupe._verdicts
                out[fam] = {**out[fam], "death_row_dismissed": True,
                            "signal": e.get("signal")}
            else:
                out[fam] = e
    return out


def load_families(families_dir: Path) -> tuple[list[dict], int]:
    """(families, unreadable_count) from fam-*.json. Read-only."""
    families, unreadable = [], 0
    if not families_dir.is_dir():
        return families, unreadable
    for p in sorted(families_dir.glob("fam-*.json")):
        try:
            fam = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            unreadable += 1
            continue
        if isinstance(fam, dict):
            fam.setdefault("id", p.stem)
            families.append(fam)
        else:
            unreadable += 1
    return families, unreadable


def _member_paths(fam: dict) -> list[str]:
    return [str(m.get("path", "")).replace("\\", "/")
            for m in fam.get("members", []) if isinstance(m, dict)]


def family_outcome(fam: dict, entry: dict | None) -> dict:
    """Outcome flags for one family from its latest ledger entry.

    has_odds: any member marked Odds. fully_affirmed: every member
    kept/rejected/melded (hence no Odds, no deferral, nobody unruled).
    deferred_unresolved: no entry, or any member deferred/unruled.
    An all-Odds family is resolved (exclusions settle it), so it is
    has_odds but neither affirmed nor deferred. The flags can overlap
    (Odds beside a deferral sets two of them)."""
    members = _member_paths(fam)
    verdicts = {}
    if entry:
        verdicts = {str(p).replace("\\", "/"): v
                    for p, v in (entry.get("members") or {}).items()}
    vals = [verdicts.get(p) for p in members]
    # #66: a tombstone with no verdict map (ghost family, files deleted)
    # is retired, not deferred — nobody is being asked to rule on it.
    # A dissolve entry (also memberless) is NOT retired this way: if the
    # family id re-formed, it genuinely awaits review.
    retired = bool(entry and entry.get("death_row_dismissed")
                   and not entry.get("members"))
    return {
        "has_odds": any(v == "odds" for v in vals),
        "fully_affirmed": bool(members) and all(v in AFFIRMED for v in vals),
        "deferred_unresolved": not retired and (
            entry is None or not members or any(
                v is None or v == "deferred" for v in vals)),
        "has_entry": entry is not None,
    }


def _bucket_stats(families, verdicts, *, attached_only=False):
    """channel -> bucket -> {families, odds, affirmed, deferred} id sets.
    A family is counted once per bucket its (selected) edges fall into."""
    stats: dict[str, dict[str, dict[str, set]]] = {}
    for fam in families:
        outcome = family_outcome(fam, verdicts.get(fam["id"]))
        seen: set[tuple[str, str]] = set()
        for edge in fam.get("edges") or []:
            if not isinstance(edge, dict):
                continue
            if attached_only and not edge.get("attached"):
                continue
            cb = edge_channel_bucket(edge)
            if cb is None or cb in seen:
                continue
            seen.add(cb)
            channel, bucket = cb
            cell = stats.setdefault(channel, {}).setdefault(
                bucket, {"families": set(), "odds": set(),
                         "affirmed": set(), "deferred": set()})
            cell["families"].add(fam["id"])
            if outcome["has_odds"]:
                cell["odds"].add(fam["id"])
            if outcome["fully_affirmed"]:
                cell["affirmed"].add(fam["id"])
            if outcome["deferred_unresolved"]:
                cell["deferred"].add(fam["id"])
    return stats


def proposal_outcome(fam: dict, entry: dict | None) -> str:
    """Derived proposal ruling (see module docstring): the ledger has
    no explicit accept/decline field, so this mirrors the router's
    verb mapping over the latest verdicts."""
    if entry is None:
        return "unruled"
    members = set(_member_paths(fam))
    vals = {v for p, v in (entry.get("members") or {}).items()
            if str(p).replace("\\", "/") in members}
    if "melded" in vals:
        return "accept-merge"
    if "kept" in vals:
        return "decline-separate"
    if "rejected" in vals:
        return "decline-discard"
    if vals == {"odds"}:
        return "odds-excluded"
    return "unresolved"


def build_report(families: list[dict], verdicts: dict[str, dict],
                 unreadable: int = 0) -> dict:
    outcomes = {f["id"]: family_outcome(f, verdicts.get(f["id"]))
                for f in families}
    proposals = [f for f in families if f.get("proposed_merge")]
    proposal_counts: dict[str, int] = {}
    for f in proposals:
        k = proposal_outcome(f, verdicts.get(f["id"]))
        proposal_counts[k] = proposal_counts.get(k, 0) + 1
    return {
        "families": len(families),
        "unreadable_family_files": unreadable,
        "families_with_edges": sum(1 for f in families if f.get("edges")),
        "families_without_edges": sum(
            1 for f in families if not f.get("edges")),
        "families_with_verdicts": sum(
            1 for o in outcomes.values() if o["has_entry"]),
        "odds_families": sum(1 for o in outcomes.values() if o["has_odds"]),
        "fully_affirmed_families": sum(
            1 for o in outcomes.values() if o["fully_affirmed"]),
        "deferred_unresolved_families": sum(
            1 for o in outcomes.values() if o["deferred_unresolved"]),
        "excluded_related_edges": sum(
            1 for f in families for e in (f.get("edges") or [])
            if isinstance(e, dict) and e.get("tier") == "related"),
        "attached_edges": sum(
            1 for f in families for e in (f.get("edges") or [])
            if isinstance(e, dict) and e.get("attached")),
        "buckets": _bucket_stats(families, verdicts),
        "attached_buckets": _bucket_stats(families, verdicts,
                                          attached_only=True),
        "proposals": len(proposals),
        "proposal_counts": proposal_counts,
    }


def _pct(n: int, total: int) -> str:
    return f"{100.0 * n / total:.1f}%" if total else "—"


def _format_buckets(stats: dict) -> list[str]:
    lines = [f"{'channel':<14} {'bucket':<12} {'n fam':>6}  "
             f"{'Odds':>14}  {'fully affirmed':>16}  {'deferred/unres':>16}"]
    any_rows = False
    for channel in CHANNEL_ORDER:
        for bucket in BUCKET_ORDER[channel]:
            cell = stats.get(channel, {}).get(bucket)
            if not cell or not cell["families"]:
                continue
            any_rows = True
            n = len(cell["families"])
            flag = " *" if n < SMALL_N else ""
            lines.append(
                f"{channel:<14} {bucket:<12} {n:>6}  "
                f"{len(cell['odds']):>4}/{n:<4} {_pct(len(cell['odds']), n):>5}  "
                f"{len(cell['affirmed']):>4}/{n:<4} "
                f"{_pct(len(cell['affirmed']), n):>5}       "
                f"{len(cell['deferred']):>4}/{n:<4} "
                f"{_pct(len(cell['deferred']), n):>5}{flag}")
    if not any_rows:
        lines.append("(no stored edges in scope)")
    return lines


def format_report(report: dict, *, families_dir: Path,
                  ledger: Path) -> str:
    lines = [
        "Dupe verdict calibration (read-only)",
        f"families: {families_dir}",
        f"ledger:   {ledger}",
        "",
        "Attribution: family-level. Verdicts are per member, edges per",
        "pair; any Odds in a family marks every bucket its edges fall",
        "into. A family counts once per bucket, and in each bucket its",
        "edges span. Percentages describe families, not edges, and the",
        "three outcome rates can overlap (Odds beside a deferral).",
        "'Fully affirmed' = every member kept/rejected/melded.",
        "'Deferred/unres' = no verdict entry, or a member deferred/unruled.",
        f"* = small-n bucket (< {SMALL_N} families): read the counts,",
        "not just the rate.",
        "",
        f"families: {report['families']} "
        f"({report['families_with_edges']} with stored edges, "
        f"{report['families_without_edges']} without — no-edge families "
        "cannot be bucketed)",
        f"with a verdict entry: {report['families_with_verdicts']} · "
        f"containing Odds: {report['odds_families']} · "
        f"fully affirmed: {report['fully_affirmed_families']} · "
        f"deferred/unresolved: {report['deferred_unresolved_families']}",
    ]
    if report["unreadable_family_files"]:
        lines.append(f"unreadable family files skipped: "
                     f"{report['unreadable_family_files']}")
    if report["excluded_related_edges"]:
        lines.append(f"excluded 'related' edges (cross-family links, not "
                     f"grouping evidence): {report['excluded_related_edges']}")
    lines += ["", "== All stored edges, by channel x distance bucket =="]
    lines += _format_buckets(report["buckets"])
    lines += ["", f"== Attachment-pass edges only "
                  f"({report['attached_edges']} stored) =="]
    if report["attached_edges"]:
        lines += _format_buckets(report["attached_buckets"])
    else:
        lines.append("(none yet — attachment edges appear after the "
                     "next scan with the attachment pass)")
    lines += ["", "== Merge proposals ==",
              "The ledger records no explicit accept/decline field; "
              "rulings are derived from the proposal family's latest "
              "verdicts (melded=accept-merge, kept=decline-separate, "
              "rejected=decline-discard), as the router derives them."]
    total = report["proposals"]
    if not total:
        lines.append("(no proposal families)")
    else:
        ruled = sum(v for k, v in report["proposal_counts"].items()
                    if k not in ("unruled", "unresolved"))
        for k in ("accept-merge", "decline-separate", "decline-discard",
                  "odds-excluded", "unresolved", "unruled"):
            n = report["proposal_counts"].get(k, 0)
            if n:
                lines.append(f"{k:<18} {n:>4}/{total} "
                             f"({_pct(n, total)} of proposals"
                             + (f", {_pct(n, ruled)} of ruled)" if ruled
                                and k not in ("unruled", "unresolved")
                                else ")"))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    repo = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(
        prog="backend.dupe_calibrate",
        description="Read-only verdict calibration report over dupe "
                    "families + verdict ledger")
    ap.add_argument("--dupe-root",
                    default=os.environ.get(
                        "ELLIEEDIT_DUPE_ROOT",
                        "/mnt/shared/_Incoming/DupeReview"),
                    help="dupe root (default: ELLIEEDIT_DUPE_ROOT)")
    ap.add_argument("--dupe-data", default=os.environ.get(
        "ELLIEEDIT_DUPE_DATA"),
        help="dupe data dir holding families/ "
             "(default: ELLIEEDIT_DUPE_DATA or <dupe-root>/.dupes)")
    ap.add_argument("--ledger", default=os.environ.get(
        "ELLIEEDIT_DUPE_LEDGER", str(repo / ".dupe-verdicts.jsonl")),
        help="verdict ledger JSONL (default: ELLIEEDIT_DUPE_LEDGER)")
    args = ap.parse_args(argv)
    dupe_data = Path(args.dupe_data) if args.dupe_data \
        else Path(args.dupe_root) / ".dupes"
    families_dir = dupe_data / "families"
    ledger = Path(args.ledger)
    families, unreadable = load_families(families_dir)
    verdicts = load_ledger(ledger)
    report = build_report(families, verdicts, unreadable)
    print(format_report(report, families_dir=families_dir, ledger=ledger),
          end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
