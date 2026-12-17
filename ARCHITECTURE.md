# ARCHITECTURE.md — EllieEdit, with emphasis on the Dupe subsystem

**Purpose: the knowledge that is not in the code.** Written for contributors
working from a local clone (Echo, 2026-12-12): the invariants, contracts, and
trap history that code-reading alone will not surface. Most review-round bugs
of 2026-12-11/12 were "didn't know a non-obvious invariant existed." This file
exists so that never costs a round again. Keep it current — it is a contract,
not documentation.

## Repo map

- `backend/routers/dupe.py` — the HTTP surface: families listing (cached,
  paginated), family detail, verdicts (single + bulk), bulk-resolve/release,
  manual-link, split (+ split-suggest), scan-stragglers, provenance of
  members. Owns `_preview_member`, `_family_preview`, `_jailed_cheap`,
  `_member_source`, `_family_state`.
- `backend/cluster_engine.py` — the v2 cluster engine + `reconcile_existing`
  (deletion sweep, #66). **Do not modify v2 to prototype v3** — v3
  (`cluster_engine_v3.py`, medoid) is a separate engine by spec.
- `backend/dupe_scan.py` — straggler/import scan (v1) and the v2 wiring.
- `backend/dupe_calibrate.py` — READ-ONLY tool over ledger + family files;
  Alexander's calibration data lives here; future v3 boundary training reads
  it too.
- `backend/provenance_index.py` — provenance search index (snapshot+TTL,
  never walks on search; cold start answers "warming", never blocks).
- `frontend/js/modules/dupe.js` — the whole Dupe UI (takeover shell, verdict
  rail, Grid/Rows). Survey/sift/review-mode/spread were deleted in #68 — do
  not resurrect references to them.
- `frontend/js/modules/similar-overlay.js` — the ONE find-similar overlay,
  shared by Dupe (context family, Add-to offered), Gallery viewer
  (bank-relative query + `bank=`), and Library viewer (`lib:<rel>` query,
  include-query disabled: a final is searchable-from, never a member).
  Do not fork per-module copies; `/similar` returns `query.stored_path`,
  the only form include-query/manual-link may carry.
- `tests/` — pytest + node --test. Pins are era-scoped by design: a new
  score length gets its own test, old pins never stretch.

## The ledger is a public contract

Append-only JSONL, latest-entry-wins, consumed by THREE readers: the router,
`dupe_calibrate`, and future v3 boundary training. Entry shapes are
byte-stable contracts:

- verdict: `{ts, family, members:{path:verdict}, note?}` (verdicts: kept,
  rejected, melded, deferred, odds)
- release: `{ts, family, members:{path:"released"}, signal:"release"}`
- manual-link edges carry `signal:"manual"`; separate materialisation writes
  `separated_from`
- split: `{ts, family, members:{path:verdict}, signal:"split", split:{…}}`
  on every side — group families land kept or empty (queue), a staying
  remainder keeps its prior map restricted to the remainder, a retired
  original carries `{}` (plus `dissolved:true` for a 1-member staying
  remainder). Synthesised connectivity edges carry mode `"manual"` +
  `signal:"split"`. Split-suggest = components over stored edges passing
  the ATTACH bound (+ manual edges); weak formation edges never suggest.
- ghost tombstone: `{ts, family, death_row_dismissed:true, signal:"ghost"}`
- dissolve: `{ts, family, dissolved:true, signal:"dissolved"}`
- reformed: `{ts, family, members:{}, signal:"reformed"}`
- Work-tags ledger (data/work-tags.jsonl, same append-only/latest-wins
  conventions) carries `set` entries that record the MERGED result:
  a set unions with the current tags unless the caller passes explicit
  `replace:true` (PR #71 change 4, 2026-12-12 erasure bug). No calibrate
  reader exists for this ledger (verified — dupe_calibrate reads no
  tags); any future reader must fold merge-default `set` entries
  honestly, latest-entry-wins.
- Work-tag NAMES registry (2026-12-16 work queues): a second append-only
  JSONL, `data/work-tag-names.jsonl` (env `ELLIEEDIT_WORK_TAG_REGISTRY`,
  default beside the assignments ledger), entries `{ts, event:"add",
  name}` only. The effective named set is config seeds
  (`ELLIEEDIT_WORK_TAG_NAMES`/defaults) + registry adds in creation
  order + names already in use in the assignments ledger — existing
  assignments need no migration and survive seed-config changes.
  Names are human-entered only, validated (≤40 chars, label charset),
  case-insensitively de-duplicated (typing `facecycle` returns the
  existing `FaceCycle`, never forks the queue). Rename/delete are
  deferred, not implemented. A queue is one tag folded server-side
  over ALL roots/banks (`media_io.tags.all_tagged`: latest-wins per
  key, repoints followed forward, same-destination keys unioned);
  queue completion (`/api/worktags/queue/complete`) runs its
  destination (promote/set) BEFORE clearing the tag, so a destination
  failure leaves the item queued.
- Queue finish panel (2026-12-17): in queue mode Studio's rail save
  bar + Save All toggle are replaced by the queue finish panel
  (Save over/new/Library + finish, Finish without saving — writes
  nothing, never "Mark done" — Not yet/Next/Exit); FaceCycle's
  banner carries the same chips + finish (no takeover there).
  ALL work tags on the item are resolve/keep chips, default
  resolve-all, tap to keep; chip state + `lastSavedRef` live in the
  session queue context, so Save New → Not yet → finish acts on the
  new file, never the original. Completion takes `resolve_tags`
  (default `[tag]`; explicit `[]` sends everything back) +
  `keep_tags`: resolved clear from source/also_clear/saved, kept
  remain queued ON THE SAVED FILE (transferred off the source —
  one queued file per kept tag), and any keep gates promote/set
  AND Save-to-Library off (still needs work = no Library final),
  validated before any write so a rejected completion leaves the
  item fully queued. Current tag kept: advance goes to the next
  distinct item; Studio may stay on the item, FaceCycle
  Replace/Meld send the saved file back and advance/clear.
  Remembered destination (W-2) never auto-applies while a tag is
  kept — the modal reopens so the gate is seen. Compact layout
  (2026-12-17 screenshot): chips wrap/shrink/ellipsis inside their
  host (never overflow the rail; full tag+state in the title,
  current queue = compact "current" marker), banner is one line
  (label ellipsizes, Next/Exit). Panel is three layers: GLANCE
  always (queue name+count, chips, ONE primary finish = last-used
  remembered, split chevron), ACT one tap (other finishes +
  Not yet), DETAIL drawer (destination defaults on the prompt's
  remembered-destination storage — set still picked in the prompt
  — plus Next/Exit); every layer announces the next. Keyboard
  1/2/3/4 finishes + N next, never while typing. Generation
  auto-collapses to glance, landed candidate expands act, no-land
  restores prior layers. Desktop targets 36–44px; Studio and
  FaceCycle 900px queries restore ≥44px for banner/panel/chips.

Rules: append-only (never rewrite), one write per batch, fid-sorted, every
new signal must be folded into `_verdicts`/`_family_state` AND
`dupe_calibrate` in the same change. `deferred` never bars a member from
re-pooling; `kept/rejected/melded/odds` bar (odds also via release-cancellation,
see `ledger_barring`). Absolute stored paths must bar on their ABSOLUTE key —
the 2026-12-11 #67 bug was relative-key joins silently un-barring every
gather/gallery member.

## Invariants (breaking any of these is a review reject)

1. **Queue-hardening:** `_family_state` is the SOLE resolved-vs-unresolved
   truth. Every listing/count/status goes through it. Never re-derive.
2. **Stored-edges invariant:** every member of every formed family has a
   stored edge by construction. Pruning must remap edges in BOTH dialects
   (integer-indexed and dupelib path-keyed).
3. **Under-2 dissolve with born-singleton protection:** families falling
   below 2 live members dissolve — except proposal/ambiguity born-singletons.
4. **Root-presence guard:** absence of a member is trustworthy only under a
   present+readable containing root. An offline drive must never mass-
   tombstone. (Slow-mount empty-dir race is a known accepted gap.)
5. **No revival, no placeholders:** a tombstoned id never revives; returned
   files re-pool fresh via the `reformed` clearing entry.
6. **Determinism:** sorted iteration everywhere; same disk state → same
   tombstone/dissolve/formation set. Seeded rng in pages, never Math.random.
7. **Calibrate-safe:** any ledger write must leave `dupe_calibrate` able to
   read the ledger honestly. Test this on fixtures containing ALL signal
   shapes.
8. **Cheap jail is advisory:** `_jailed_cheap` is a string-prefix allowlist
   that knows DUPE_MEMBER_ROOTS only. A cheap-"bad" MUST be confirmed by the
   full `jailed()` before any thumb is nulled or member declared jailed
   (2026-12-12 bug: foxden members under the /mnt/e/comfyui/output bank were
   blank-carded alive).
9. **`_index()` returns shared read-only data** — deep-copy before mutating
   (reconciliation does; every new consumer must).
10. **Odds means never-pair-again; release is the only un-bar, and it
    cancels odds only.** Kept/rejected/melded claims survive release.

## Trap history (each cost a real round — do not re-earn)

- Proposal ids are minted from staging paths the same way family ids are:
  any "mint a new id from these paths" pattern collides with the proposal id
  (`fid == pid`). #68's separate-materialisation now materialises in place.
- `declined = []` resets only in `startPerf`: the Meeting strike outlasts the
  act — it is a receipt, not a cost token. Same question for any v0.3 token.
- FastAPI logs requests at COMPLETION: a hung endpoint is invisible in
  journals. Provenance search must never block on a walk (cold start answers
  "warming"); the service warms the index at startup.
- Walk-budget-exceeded indexes must mark themselves partial. A silently
  truncated index rendered as ghost cards and cost an evening (2026-12-12).
- Listing thumbs come from `_family_preview` (mtime+60s cache) — a family
  file untouched by a sweep keeps a stale cached preview. Thumb=None in the
  listing is NOT evidence a file is dead; check detail/disk.
- Watchdog-style probes: page fetches over tailnet + /mnt stat fan-out
  dominate perceived latency. Measure on the box before caching roots.
- `createPainted`+`createLife` (pixelcore pages) silently drop imported
  sprite art — direct PixelBuf writes are the working path.
- test_frontend string-pins go stale on UI refactors — update pins in the
  same PR that moves the strings, or the suite lies.

## Process contract with the reviewer (Ellie)

- Every PR is gated adversarially before merge: full gates run independently,
  invariants re-verified, ledger-shape changes checked against calibrate.
- PR bodies must state: base commit, file overlap with recent PRs, and every
  behavior change. Unrendered UI work is merged only with the rendered check
  as the first post-merge action.
- Anything reading the ledger is a public-contract change: say so in the body.
- Tiered gate: PRs that don't touch the ledger or a cluster engine run
  changed-file tests only (~2 min). The full independent suite is
  reserved for ledger/engine PRs.
- Builder-provided gates: the builder runs the suites and pastes the
  gate output (exact pass/fail counts + the failing list) into the PR
  body. The reviewer audits the numbers and spot-runs changed-file
  tests rather than re-running everything; a full independent re-run
  happens only for ledger/engine PRs or when the numbers disagree.

## Gallery/Library listing-sync + mkdir (2026-12-17)

- `POST /api/gallery/mkdir {dir, name, bank}` creates ONE folder:
  single-segment name (no separators/traversal/leading dot/reserved
  `ellieedit_tmp`), writable bank, jailed parent, 409 if anything
  exists there. `POST /api/gallery/move` accepts `dest_dir: ""`
  (bank root — previously always rejected).
- Listing-sync: after save/promote/replace/move, producers announce
  `ellieedit:gallery-files-changed` / `ellieedit:library-changed`
  with `{added, updated, removed}` entries (`{path, bank?}`; library
  detail also carries legacy `path`). Gallery/Library apply them to
  the in-memory listing only when loaded and the file belongs in the
  current view (folder/bank/filter/sort position — planners in
  `frontend/js/modules/listing-sync.js`); otherwise the file appears
  on navigation/scroll/Refresh. Page appends dedupe by identity, so
  an in-memory insert can never double-show. New producers must
  announce through `announceGalleryFiles`/`announceLibraryFiles`,
  not ad-hoc events.

## Mobile Studio two-mode (2026-12-17)

- ≤900px Studio is two modes, one toggle (bottom mode bar,
  🎛 Controls / 🖼 Canvas, ≥44px, visible in both): **canvas**
  (default) is the loop — verb tabs, Workflow select (+ model/mode
  and prompt-source segments), pinned Generate + compact save row
  (Save over/new/Library; queue finish panel takes the same spot in
  queue mode, takeover semantics unchanged), image full-bleed,
  slim candidate strip (tap previews, ⬇ promotes), prompt in the
  overlay drawer, Mask brush kit / Provenance panel per verb;
  **controls** is the full menu scrollable as one column (LoRAs +
  multiplier, size, seed, denoise, presets, full Mask settings,
  Provenance, History via the mode bar) with Generate + full save
  panel incl. Save All toggle pinned under it. Queue banner shows
  in both modes.
- It is a class switch (`.st-mode-canvas` / `.st-mode-controls` on
  `.st-root`) over the SAME mounted DOM: no reparenting, no
  remount — mount-once wiring and all state (canvas, candidates,
  prompt, settings, queue context, mask) survive the toggle
  structurally. Canvas-mode panel trimming is `display:none` on
  verb-panel children only. Do not "fix" it by moving nodes.
- Candidates drawer (2026-12-17, all widths): the candidate strip
  is a drawer — header (toggle+count, latest mini thumbs while
  collapsed, Save all) always visible, slot row expands below.
  Explicit toggle remembered (`ellieedit.studio.candidatesDrawer`);
  no remembered choice = slim when empty, finished run expands;
  remembered closed stays closed (count/minis carry the news).
  Mini-thumb tap previews only, same handler as slot taps; ⬇
  promotes. One strip DOM, state shared across canvas/controls;
  immersive keeps its separate overlay drawer.
- Canvas layout budget (2026-12-17 phone screenshot): stage
  first (`order:1`, flex, `min-height:0`), rail after it capped
  `44dvh` with body/actions scrolling internally, workflow +
  segments as compact inline rows under the stage, slim header,
  mode bar sticky-pinned. Canvas mode never scrolls the page —
  the image shrinks to its box. Pinned in
  `tests/js/mobile-studio.test.mjs`; do not restore rail-above-
  stage or an uncapped canvas rail.
- Desktop (>900px) has no mode rules: every mode selector lives in
  the 900px query; the mode bar is `display:none` outside it.
  `fitFrame` measures the real canvas box in canvas mode and skips
  fitting in controls mode (stage hidden; refit on toggle back) —
  the 26vh form-first cap is retired. Immersive composes with both
  modes (controls stage-hiding is `:not(.st-immersive)`-guarded).
