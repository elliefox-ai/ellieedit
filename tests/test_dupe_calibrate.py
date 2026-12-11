"""Verdict calibration report tests (2026-12-11).

Fixture ledger + family JSONs covering the join (latest-entry-wins,
tombstone flagging), channel/bucket attribution (family-level, once
per bucket), outcome flags, derived proposal rulings, and the
read-only guarantee.
"""

import json
from pathlib import Path

from backend import dupe_calibrate as cal


def _fam(fid, members, edges, **kw):
    return {"format": "dupe-analyzer.family", "version": 1, "id": fid,
            "members": [{"path": p} for p in members], "edges": edges, **kw}


def _write_world(tmp_path, families, ledger_entries):
    data = tmp_path / ".dupes"
    fdir = data / "families"
    fdir.mkdir(parents=True)
    for fam in families:
        (fdir / f"{fam['id']}.json").write_text(json.dumps(fam))
    ledger = tmp_path / ".dupe-verdicts.jsonl"
    ledger.write_text("".join(json.dumps(e) + "\n"
                              for e in ledger_entries))
    return data, ledger


def _entry(fid, members, **kw):
    return {"ts": "2026-12-11T00:00:00", "family": fid,
            "members": members, "note": "", **kw}


FAMILIES = [
    # pair, dhash d=2, one Odds -> condemns the pair's bucket
    _fam("fam-000000000001", ["a.png", "b.png"],
         [{"a": 0, "b": 1, "tier": "near-identical", "mode": "dhash",
           "distance": 2}]),
    # pair, dhash d=2, fully affirmed
    _fam("fam-000000000002", ["c.png", "d.png"],
         [{"a": 0, "b": 1, "tier": "regional", "mode": "dhash",
           "distance": 2}]),
    # 3-member family spanning two buckets (style + attached dhash),
    # Odds beside a deferral: both flags, counted once per bucket
    _fam("fam-000000000003", ["e.png", "f.png", "g.png"],
         [{"a": 0, "b": 1, "tier": "style", "mode": "style",
           "distance": 0.87},
          {"a": 0, "b": 2, "tier": "regional", "mode": "dhash",
           "distance": 3, "attached": True},
          {"a": 1, "b": 2, "tier": "related", "distance": 12}]),
    # no stored edges (straggler shape): counted, never bucketed
    _fam("fam-000000000004", ["h.png", "i.png"], []),
    # proposal accepted (melded), proposal declined (kept)
    _fam("fam-000000000005", ["j.png"], [],
         proposed_merge={"family_id": "fam-000000000001", "distance": 1}),
    _fam("fam-000000000006", ["k.png"], [],
         proposed_merge={"family_id": "fam-000000000002", "distance": 4}),
    # legacy edge with no mode: unknown channel, not guessed
    _fam("fam-000000000007", ["l.png", "m.png"],
         [{"a": "l.png", "b": "m.png", "tier": "regional", "distance": 5}]),
]

LEDGER = [
    _entry("fam-000000000001", {"a.png": "kept", "b.png": "kept"}),
    # latest entry wins over the one above
    _entry("fam-000000000001", {"a.png": "kept", "b.png": "odds"}),
    _entry("fam-000000000002", {"c.png": "kept", "d.png": "rejected"}),
    # dismissal tombstone flags, does not replace, the verdict above
    {"ts": "2026-12-11T01:00:00", "family": "fam-000000000002",
     "members": {}, "death_row_dismissed": True},
    _entry("fam-000000000003",
           {"e.png": "kept", "f.png": "odds", "g.png": "deferred"}),
    _entry("fam-000000000005", {"j.png": "melded"}),
    _entry("fam-000000000006", {"k.png": "kept"}),
]


def _report(tmp_path):
    data, ledger = _write_world(tmp_path, FAMILIES, LEDGER)
    families, unreadable = cal.load_families(data / "families")
    verdicts = cal.load_ledger(ledger)
    return cal.build_report(families, verdicts, unreadable), data, ledger


def test_join_latest_wins_and_tombstone(tmp_path):
    report, _data, _ledger = _report(tmp_path)
    assert report["families"] == 7
    assert report["families_without_edges"] == 3
    assert report["odds_families"] == 2
    # fam-2 stays fully affirmed: the tombstone did not replace its
    # verdict, and fam-1's latest entry (Odds) replaced its first.
    # (The two single-member proposal families are affirmed too.)
    assert report["fully_affirmed_families"] == 3
    assert report["excluded_related_edges"] == 1
    assert report["attached_edges"] == 1


def test_bucket_attribution_family_level(tmp_path):
    report, _data, _ledger = _report(tmp_path)
    dhash = report["buckets"]["hash-dhash"]
    # d=2 bucket: fam-1 (Odds) + fam-2 (affirmed)
    cell = dhash["2"]
    assert cell["families"] == {"fam-000000000001", "fam-000000000002"}
    assert cell["odds"] == {"fam-000000000001"}
    assert cell["affirmed"] == {"fam-000000000002"}
    assert cell["deferred"] == set()
    # fam-3 counted once in EACH bucket its edges span; Odds and
    # deferred flags overlap on the same family.
    assert dhash["3"]["families"] == {"fam-000000000003"}
    assert dhash["3"]["odds"] == {"fam-000000000003"}
    assert dhash["3"]["deferred"] == {"fam-000000000003"}
    style = report["buckets"]["style"]["0.85-0.90"]
    assert style["families"] == {"fam-000000000003"}
    assert style["odds"] == {"fam-000000000003"}
    # legacy no-mode edge: unknown channel
    assert report["buckets"]["unknown"]["5"]["families"] == \
        {"fam-000000000007"}
    # attached-only view contains just the attachment edge's bucket
    attached = report["attached_buckets"]
    assert list(attached) == ["hash-dhash"]
    assert attached["hash-dhash"]["3"]["families"] == {"fam-000000000003"}


def test_proposal_rulings_derived(tmp_path):
    report, _data, _ledger = _report(tmp_path)
    assert report["proposals"] == 2
    assert report["proposal_counts"] == {"accept-merge": 1,
                                         "decline-separate": 1}


def test_format_and_read_only(tmp_path, capsys):
    _report_obj, data, ledger = _report(tmp_path)
    before = {p: p.read_bytes()
              for p in [ledger, *sorted((data / "families").glob("*.json"))]}
    rc = cal.main(["--dupe-data", str(data), "--ledger", str(ledger)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Attribution: family-level" in out
    assert "hash-dhash" in out and "0.85-0.90" in out
    assert "accept-merge" in out and "decline-separate" in out
    assert "no explicit accept/decline field" in out
    # strictly read-only: every input byte-identical afterwards
    after = {p: p.read_bytes()
             for p in [ledger, *sorted((data / "families").glob("*.json"))]}
    assert before == after


def test_outcome_flags():
    fam = _fam("fam-00000000000a", ["x.png", "y.png"], [])
    # all-Odds is resolved: neither affirmed nor deferred
    o = cal.family_outcome(fam, _entry(fam["id"],
                                       {"x.png": "odds", "y.png": "odds"}))
    assert o["has_odds"] and not o["fully_affirmed"] \
        and not o["deferred_unresolved"]
    # no entry: deferred/unresolved
    o = cal.family_outcome(fam, None)
    assert o["deferred_unresolved"] and not o["has_entry"]
    # one member unruled: not fully affirmed, deferred/unresolved
    o = cal.family_outcome(fam, _entry(fam["id"], {"x.png": "kept"}))
    assert not o["fully_affirmed"] and o["deferred_unresolved"]


def test_channel_buckets():
    assert cal.edge_channel_bucket(
        {"tier": "related", "distance": 3}) is None
    assert cal.edge_channel_bucket(
        {"tier": "pixel-identical", "distance": 0}) == ("exact", "0")
    assert cal.edge_channel_bucket(
        {"mode": "phash", "tier": "regional",
         "distance": 9}) == ("hash-phash63", "9-10")
    assert cal.edge_channel_bucket(
        {"mode": "style", "tier": "style",
         "distance": 0.9995}) == ("style", ">0.999")
    assert cal.edge_channel_bucket(
        {"mode": "proposal", "tier": "regional",
         "distance": 7}) == ("proposal", "7-8")
    assert cal.edge_channel_bucket(
        {"tier": "regional"}) == ("unknown", "missing")
