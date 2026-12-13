# Dupe Workflow Rework Spec — 2026-12-12

**Author:** Ellie (with Alexander Dutton). **Status:** proposal; build order at
the end. Born from live operator pain on 2026-12-12: the mass-Odds
misunderstanding, the tag-erasure bug, Explorer moves invisible to the index,
and find-similar shipping without progress/feedback affordances. Read
ARCHITECTURE.md first — every mechanism below respects the ledger contract
and the invariants there.

## Part 1 — Engine negative feedback: Veto + steering

### The missing verb

Today's verdicts judge *members* (kept/rejected/melded) or bar *members*
(odds = member-level, permanent until released — operator-confirmed
semantics on 2026-12-12). There is no pair-level verb: "never propose THIS
pairing again, but leave both images live for other partners." Operators
reach for it constantly and currently misuse `odds` for it, with
queue-emptying consequences.

### 1.1 Veto signal (ledger)

Append-only entry, latest-wins, new signal:

```json
{"ts": "...", "pair": ["<pathA>", "<pathB>"], "signal": "veto"}
```

- `pair` is stored sorted (unordered-pair semantics), byte-stable shape —
  this is a public ledger contract addition (three readers rule applies:
  router, dupe_calibrate, and any future v3 trainer must fold `veto` in the
  same change it ships).
- Effects: (a) the pair is never proposed again — enforcement is a set
  lookup at proposal time; (b) the operator's UI action also detaches the
  member from its current family via the existing split/re-pool machinery
  (#71 split mode), so both images resurface elsewhere.
- Inverse: release-style retraction entry `{ts, pair: [...],
  signal: "unveto"}` — vetoes are retractable like odds, because operators
  mis-click. Retraction does not re-propose the pair immediately; it merely
  removes the bar.
- Batch semantics: vetoes apply to pairs, never members. A family-wide veto
  is expressed as N pair vetoes or is simply the existing `odds` verb — do
  not overload.

### 1.2 Channel attribution (the cheap first ship)

At proposal time, the engine records WHY a pair was proposed: which
channels fired and by how much. Append to proposal staging (not the public
ledger):

```json
{"pair": ["a", "b"], "channels": {"dhash": 6, "phash": 14, "coarse": 0.71,
 "color": 0.44}, "tiers_fired": ["t1", "t3"]}
```

Cost: logging only, no scoring change. Without this, vetoes carry no
explanation and the steering in 1.3 has nothing to learn from. Ship this
BEFORE the veto verb so early vetoes are attributable.

### 1.3 Steering math

Current score is a weighted sum of channel similarities against tier
thresholds (dhash <= 8, phash <= 20, corr >= 0.55 conj-rule). Veto feedback
becomes a penalty term, not a rule patch:

```
score'(A,B) = score(A,B) - lambda * veto(A,B)
              - sum_i lambda_i * decay(A, channel_i)
```

- `veto(A,B)`: 1 for explicit vetoes (the hard bar in 1.1; the penalty term
  is what makes a retracted veto recoverable — score recovers fully on
  unveto).
- `decay(A, channel_i)`: for each channel i that FIRED on the vetoed pair,
  penalize A against B's neighbors in channel i's space, decaying with
  distance. Intuition: if the bad pair was proposed because both images are
  dark-and-low-detail (coarse channel), A's coarse-similarity to
  B's coarse-neighborhood softens; dhash/phash structural evidence stays
  full-strength. Decay kernel: exponential in the channel-space distance,
  lambda_i scaled by how far above threshold the channel fired on the vetoed
  pair (`lambda_i = lambda * clamp((s_i - t_i)/t_i, 0, 1)`).
- Storage: penalty rows keyed by (path, channel) + reference embedding
  pointer, NOT by pair — bounded growth, no pairwise blowup. Cap penalty
  half-life (e.g. 90 days) so stale feedback fades.
- Calibration composition: every veto is a labeled NEGATIVE pair for the
  v3 engine (`dupe_calibrate` already stores boundary data; vetoes fold in
  as the negative class it has never had). The principled end state is
  thresholds learned from veto/keep history, not hand constants.

### 1.4 "Find a better one" falls out

Detach-and-veto re-pools the image; its next-best family surfaces
automatically, with the vetoed neighborhood down-weighted by 1.3. No extra
UI needed beyond surfacing where it landed (the queue is the answer).

## Part 2 — Verdict semantics and interface

Live operator findings from 2026-12-12; treat as confirmed UX requirements.

1. **Odds is misnamed and mis-scoped.** Actual semantics: member-level,
   permanent bar until Release. Rename to something like "Retire" or
   "Exclude", or keep the name but add a confirm-hint stating the member
   level + permanence on first use per session. Breaking change to the
   verdict vocabulary — full ledger-contract treatment required (all three
   readers in one change).
2. **Defer is the true "not sure"** (family-level, temporary, no bar) but
   is visually demoted today. Promote it as the visible undecided path in
   the rail.
3. **New verb: pair-level Veto** (Part 1.1) — "never this pairing, images
   stay live."
4. **Find-similar needs support affordances:** progress/spinner state while
   searching; result count; why-similar channel badges (uses 1.2 data);
   radius expansion control; breadcrumb back to the search origin; thumb
   requests must reuse the same path resolution the search used (2026-12-12
   bug: results rendered with thumb-endpoint-incompatible paths, screen
   looked dead).

## Part 3 — Tags: content-keyed, two-tier, safe

The 2026-12-12 tag-erasure bug (merge-default fix already shipped in PR
#71, commit bce9f5b) is the floor, not the design. Remaining rework:

1. **Content-keyed identity.** Tags resolve path -> fingerprint -> current
   owner, path as fallback. Kills the 145-orphan problem (2026-12-12
   audit); tags follow the image through same-content regeneration.
   Backfill: fingerprint-match the orphaned ledger keys to current files.
2. **Two-tier vocabulary.** Workflow tags stay named/config-managed
   (FaceCycle, Needs Regen, ...); note tags are freeform, visually distinct.
   Current 4-name set is MVP-scope.
3. **One resolution function everywhere** — single get, batch, and
   sidecar repoints share the same resolver (the single/batch asymmetry was
   half the erasure bug).
4. **Repair tooling:** ledger-history rebuild (recovers partial-write
   erasures; used once on 2026-12-12, 27 paths restored).

## Part 4 — Move as a first-class action

Explorer-side moves are invisible to `media_io/sidecars.py`'s repoint
machinery — the 2026-12-12 archaeology (19,099 stale fingerprint rows,
8,752 recovered by remap) existed because of this. Build a Move action
(files/folders, gallery + library + dupe roots) that routes through the
file handler so hash cache, verdicts, work-tags, and proposals repoint
atomically. Nice-to-have: an import watcher that detects out-of-band moves
by fingerprint match and offers one-click repoint (the restore worker's
matching logic, productized).

## Build order (suggested)

1. 1.2 channel attribution — logging only, unlocks everything else.
2. 1.1 veto ledger verb + pair-bar enforcement + detach UI.
3. Part 2 items 1-3 (verdict semantics fixes) — small, high operator value.
4. Part 3 tag identity rework — needs operator decisions on vocabulary
   scope (Alexander is still thinking; do not start without him).
5. 1.3 steering penalties — after 1.2 has accumulated real veto data.
6. Part 4 Move action + Part 2 item 4 find-similar UX.
