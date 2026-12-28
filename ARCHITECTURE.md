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
- Work-tag NAMES registry (2026-12-16 work queues; rename
  2026-12-19): a second append-only JSONL,
  `data/work-tag-names.jsonl` (env `ELLIEEDIT_WORK_TAG_REGISTRY`,
  default beside the assignments ledger), entries `{ts, event:"add",
  name}` and `{ts, event:"rename", from, to, merge}`. THIS IS A
  LEDGER-SHAPE CHANGE: the rename event is new, and every reader of
  the assignments ledger must fold tag names through the sequential
  rename events (append order, case-insensitive `from` match —
  chains and rename-back land correctly) or it resurrects
  renamed-away names. `media_io.tags` folds on read and
  canonicalizes on write; assignment entries are never rewritten.
  The effective named set is config seeds
  (`ELLIEEDIT_WORK_TAG_NAMES`/defaults) + registry adds in creation
  order + names already in use in the assignments ledger, each
  folded through renames (a renamed tag keeps its position) —
  existing assignments need no migration and survive seed-config
  changes. Names are human-entered only, validated (≤40 chars,
  label charset), case-insensitively de-duplicated (typing
  `facecycle` returns the existing `FaceCycle`, never forks the
  queue). Rename semantics: assignments follow via the fold;
  renaming onto an existing tag is a MERGE (queues union) and
  requires explicit `merge:true` (409 without; Settings arms then
  confirms); case-only renames allowed; a renamed-away name stays
  a reserved alias — adding it returns the current canonical tag,
  renaming a different tag onto it is refused, renaming the same
  tag back is allowed. Delete remains deferred, not implemented.
  A queue is one tag folded server-side
  over ALL roots/banks (`media_io.tags.all_tagged`: latest-wins per
  key, repoints followed forward, same-destination keys unioned);
  queue completion (`/api/worktags/queue/complete`) runs its
  destination (promote/set) BEFORE clearing the tag, so a destination
  failure leaves the item queued.
- Queue finish panel (2026-12-17; header consolidation same day):
  Studio has NO banner row and NO rail save stack. The Candidates
  header row carries queue info (🏷 tag queue · N left) + Next/Exit
  + a Save ▾ dropdown (Save over/new/Library + finish, Finish
  without saving — writes nothing, never "Mark done" — Not yet,
  destination defaults; menu opens upward, last-used primary
  first); the rail keeps only the resolve/keep chips glance.
  Non-queue, the same header slot is a normal Save ▾ dropdown
  (over/new/Library; hidden in queue mode) and ⬇ pushes the viewed
  candidate to the working image (fullscreen overlay keeps its
  own ⬇). Save All toggle hides/inert in queue mode. FaceCycle's
  banner carries the same chips + finish (no candidates header
  there).
  INTERIM (2026-12-17, Alexander): tag-chip display needs
  adjustment and takes too much space — chips hidden everywhere
  (Studio rail glance renders nothing, FaceCycle banner slim,
  prompt chipless; `TAG_CHIPS_HIDDEN` in work-tags.js) and
  finishing resolves ALL tags, no keeps, promote/Library ungated.
  Backend resolve/keep API unchanged for the display's return.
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
  current queue = compact "current" marker), header queue label
  ellipsizes. Destination defaults live in the Save dropdown on
  the prompt's remembered-destination storage (set still picked
  in the prompt). Keyboard 1/2/3/4 finishes + N next, never while
  typing. Generation closes the dropdown; a landed candidate
  leaves it closed. Desktop targets 36–44px; Studio and FaceCycle
  900px queries restore ≥44px for header/panel/chips (Studio
  header row wraps on phone, queue piece full-width second row).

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
  and prompt-source segments), pinned Generate, image full-bleed,
  candidates header (Save ▾ dropdown, ⬇ push, queue info in queue
  mode), prompt in the overlay drawer, Mask brush kit /
  Provenance panel per verb; **controls** is the full menu
  scrollable as one column (LoRAs + multiplier, size, seed,
  denoise, presets, full Mask settings, Provenance, History via
  the mode bar) with Generate + chips glance + Save All toggle
  pinned under it, and the candidates header row kept under the
  menu (canvas + slots hidden) so Save/queue stay reachable.
  Queue header piece shows in both modes.
- It is a class switch (`.st-mode-canvas` / `.st-mode-controls` on
  `.st-root`) over the SAME mounted DOM: no reparenting, no
  remount — mount-once wiring and all state (canvas, candidates,
  prompt, settings, queue context, mask) survive the toggle
  structurally. Canvas-mode panel trimming is `display:none` on
  verb-panel children only. Do not "fix" it by moving nodes.
- Candidates drawer (2026-12-17, all widths): the candidate strip
  is a drawer — header (toggle+count, minis, queue info/nav,
  ⬇ push, Save ▾, Save all) always visible, slot row expands
  below. Explicit toggle remembered
  (`ellieedit.studio.candidatesDrawer`); no remembered choice =
  collapsed, and a finished run never auto-expands it (header
  consolidation — count/minis carry the news). Mini-thumb tap
  previews only, same handler as slot taps; header ⬇ promotes.
  One strip DOM, state shared across canvas/controls; immersive
  keeps its separate overlay drawer.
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

## Studio session resume + queue previews (2026-12-17)

- Last-session snapshot: ONE server slot (`data/foxden/session.json`,
  `GET/PUT/DELETE /api/foxden/session`, atomic replace, 256KB bound) —
  the last snapshot only, never a history of snapshots. Shape owned by
  `frontend/js/modules/studio-session.js` (pure): working image, stack
  entries+parents+idx/sourceIdx, candidates, queue context incl. chip
  states, collectState settings. Blob URLs never persist.
- Autosave debounced + change-hash + 4s tick + beforeunload keepalive.
  It stays PAUSED until the restore check answers and while the resume
  banner is up — a fresh page must never overwrite the snapshot it is
  about to offer. Banner only when the snapshot differs from fresh
  (history/candidates/queue/other image). Resume rebuilds stack,
  candidates, queue context, settings; vanished temp refs degrade
  marked-missing in History (entries kept, View disabled, candidates
  dropped) — history lives exactly as long as its temp reference.
  Finish/exit/clear update the slot to remaining state; no working
  image deletes it. Discard deletes it.
- Queue drawer: square-card grid (aspect-ratio 1 thumbs, name + all
  tags on card), not tiny rows. In-progress item (live context or
  snapshot queue) pins first with a badge; clears on finish/exit.

## Studio batch 2026-12-18

- History tab (item 1): the candidates drawer has Candidates |
  History tabs swapping one drawer body — current run vs previous
  renders. History IS the stack (one truth, no parallel list).
  Every landed render with a server path is recorded
  (`recordLandedInHistory`, dedupe by path) WITHOUT moving
  `sourceIdx`: multi-round attempts accumulate, the next run still
  renders from the working image / mask source, and promoting (⬇)
  remains the explicit base move. This fixes the one-entry History
  (push-on-promote-only + strip-replaces-each-run). Cap is the stack
  ring: 50 entries total, original pinned, oldest non-original
  falls off. Entries live while their temp files do — vanished
  entries stay marked ⚠ (resume HEAD check, thumb error), are
  disabled, and cycling skips them. Thumb click is a stage
  takeover (‹ › / arrow keys cycle, Esc / ✕ returns to the prior
  view, Make base and ⬇ Set as working image live in the takeover
  bar); the bottom-sheet history overlay is retired. Header /
  mode-bar / More History all open the drawer History tab; in
  mobile controls mode the history body shows capped under the
  drawer header, in canvas mode it is the slim strip body.
- No Finish popup (item 3): generation closes the Save/Finish
  dropdowns at run start and a landed candidate reopens/expands
  nothing — not the queue dropdown (`setGenerating` has no landed
  parameter), not the normal Save dropdown, not the candidates
  drawer, not the immersive candidates overlay (handle-opened
  only). Multi-round is the norm; finishing is explicit.
- Generate hitbox (item 4): root cause was the floating genfab in
  mobile canvas mode (fixed bottom 76px/right 12px, 76px, z96)
  overlapping the pinned rail-actions Generate's right end and the
  strip Save-all — two Generate surfaces, one eating the other's
  clicks. The fab is immersive-only now; canvas mode's pinned
  Generate is the thumb Generate. Closed/invisible layers
  (LoRA sheet, prompt drawer, toasts) are `pointer-events:none`
  until open, so no invisible overlay can intercept.
- Filename in one place (item 5): the Studio header chip names the
  canvas image (previewed candidate, else viewed stack entry, else
  working image) with its natural resolution beside it
  (`syncChipDisplay`, refreshed on result paint + image load).
  Removed duplicates: shell tab-bar chip (📌 Working only), queue
  header name, Provenance Filename/Size rows, Provenance session-
  history section (History tab owns it), parent-chain current-node
  name, session-banner name, transient view/promote messages.
  Kept, deliberately: save-over confirm naming both files and save
  receipts (safety/identity of the write), parent-chain ancestor
  names (lineage identity), LoRA filenames, finish-prompt
  acts-on path.
- LoRAs + presets in Mask (item 6): ONE shared preset+LoRA block
  (`data-id="shared-lp"`) shown for Generate and Mask, hidden for
  Provenance and in mobile canvas mode (controls-menu material).
  Choice made then: the LoRA stack was SHARED between verbs — one
  pins tray, one overall multiplier. SUPERSEDED 2026-12-27 (see
  the link-toggle section below): per-verb stacks with an opt-in
  link. Mask runs send the mask stack's payload;
  backend `comfy.apply_loras` chains LoraLoaderModelOnly nodes
  after the mask graph's discovered model source (Krea: after its
  baked house chain) into every terminal model consumer, same
  fence as Generate (≤8, ±5, known names). Presets are per-verb:
  Mask has its own namespace (`mask_presets` beside `presets` in
  the same foxden presets file, `?namespace=mask`, default keeps
  the old shape); mask preset state is model/prompt/denoise/seed/
  random/detail-crop + the shared stack. `_last`/session carry a
  `mask` sub-state; Generate presets strip it (normalizeState).

## Gallery/Library + queue cards 2026-12-18

- Listing minimize: Gallery folder listing (grid folder cells +
  mobile strip) and Library tag listing collapse behind a header
  toggle (📁 Folders ▸/▾, 🏷 Tags ▸/▾), remembered in localStorage
  (`ellieedit.gallery.foldersMin`, `ellieedit.library.tagsMin`).
- Queue drawer cards are thumbnail-only square cards (190px grid);
  click reveals an overlay ON the thumbnail — filename, tags,
  Studio / FaceCycle / Info / Clear, one overlay open at a time.
  Info shows location path, modified, present/writable, and an
  Open-in-Gallery/Library link (`ellieedit:gallery-open` /
  `ellieedit:library-open`). Clear is arm-then-confirm (first
  click arms "Really clear? ✓", second within 3s clears, timeout
  or card click disarms) — no popup. In-progress pin preserved
  (live context or session snapshot, pins first + badge).

## Batch A 2026-12-19

- Mask opacity restore is a stroke act only: Generate / Run mask
  edit soften the tint; it returns to full only on a proven stroke
  (one-pointer move while masking, or the lift of a tap-stroke that
  never became a pinch — `maskRestoreOnStroke` in studio-mask.js).
  Pointerdown alone, pinch zoom, pan-drag, and a Paint-button click
  alone never restore. The stroke rule deliberately supersedes the
  2026-12-18 Paint-click restore. (2026-12-22: that rule alone leaked
  — a pinch's first finger moves before the second lands, restoring
  and un-hiding. The gesture tracker in studio-mask.js snapshots
  visibility at first finger, latches pinch/pan conversion for the
  whole gesture incl. 2→1 lifts, and reverts visibility on
  conversion; showing a hidden mask waits for the proven stroke.
  Painting, the explicit Hide toggle, and the render dip are the
  only mask-visibility acts.)
- Generate hitbox, prompt-focus (2026-12-19): with a prompt box
  focused, the first tap on Generate was spent blurring /
  dismissing the keyboard and the dvh rail + drawer shifted under
  it, so the click never synthesized on the button — a click
  elsewhere (blur) had to come first. Both Generate surfaces
  (rail runbtn, immersive genfab) now blur-and-fire in one motion
  via `wireRunButton`: pointer capture at pointerdown, prompt
  blurred by us, fire on pointerup inside the button, trailing
  click suppressed (no double-fire). Unfocused and keyboard
  activation keep the plain click path.
- Multi-reference workflows (caps refs ≥ 2): Reference 2 is
  optional by default — no second input bypasses silently, no
  warning, no refusal; the backend rewires past the second
  ReferenceLatent hop and Reference 1 (the working image, still
  required) drives a single-reference render. The frontend guard
  that contradicted the 2026-12-04 backend rule is gone.
- Work-tag "last" indicator: yellow highlight (1px border colour
  + inset ring) on the picker button, no text change — the old
  ' · last' suffix resized the button and jumped the row.
- Tagging is optimistic: picker toggle/create and quick-tag
  (T / grid 🏷, Gallery + Library) render instantly — cache, toast
  and sticky advance included — the server write resolves async,
  and a failure rolls back only that toggle (`rollbackToggle`,
  never clobbering a later tap) with a visible error. Quick-tag
  no longer pre-reads on a cache miss; merge-on-write is the
  backstop. The picker's open-time fresh read never overwrites a
  tap that landed before it answered.
- Quick tagging (T / grid 🏷 / repeat button) applies the last
  added tag SET, not a single tag: one picker session's adds
  accumulate into the set (removing a just-added tag shrinks it;
  an emptied set restores the prior one; a new sheet starts a new
  set), stored as `ellieedit.worktag.lastSet` with the legacy
  single-tag key as fallback/tail. Partially-carried applies the
  missing tags only; applying never changes the set. Every set
  member carries the yellow highlight in the picker.
- Settings gear (2026-12-19): fixed top-right in the shell (the
  tabbar scrolls on phone; build marker + working chip shift left
  of it). Panel v1 is tag management only — list with queue
  counts, rename with merge arm-then-confirm. No general prefs.
  A rename remaps local last-set + live queue context and
  broadcasts `ellieedit:worktags-renamed` so Gallery/Library drop
  stale name/tag caches.

## Batch B 2026-12-19

- Queue mode is a fullscreen takeover: `.gal-queuedrawer` fixed
  inset 0, internal scroll only (overscroll contained) — the grid
  never scrolls beneath it. ✕ Close / Escape returns to Gallery.
- Send 2 to Studio fills working image (reference 1) + Reference 2
  and switches to the nearest two-input workflow
  (`pickTwoInputWorkflow`, studio-state.js): keep current if
  refs ≥ 2, else same family+model other mode, same family other
  models, then other families in workflow config order; unavailable
  workflows never chosen. No candidate = honest refusal in Studio
  and Gallery (selection stays, Studio not activated) — the second
  image is never silently dropped.

## Workflow tab vault (2026-12-19)

- New **Workflow** tab (order 45, after Library — deliberately not a
  Library section: the image is still being worked on, the point is
  rescuing its workflow before anything happens to it). Save action
  🧩 Save workflow in Gallery viewer, Library lightbox, and Studio
  header (canvas image: previewed candidate, else viewed stack
  entry, else working image), one shared helper
  (`workflow-save.js`).
- Backend `routers/workflow_vault.py` (`/api/workflow-vault`):
  verifies embedded Comfy data parses valid — UI `workflow` chunk
  preferred (nodes with id+type), else API `prompt` graph
  (class_type+inputs) — absent/invalid/oversized rejected 422
  honestly, nothing guessed. Stores the PAIR under
  `data/workflow-vault/<id>/` (env `ELLIEEDIT_WORKFLOW_VAULT`):
  image copy + workflow.json + meta.json (name/date/source
  root+path/kind/node count/hash). Dedupe by canonical workflow
  hash: re-saving returns the existing entry. Sources jailed per
  root (gallery bank / library / studio resolve_source). Cards:
  thumb, name/date/source, Export JSON download, Open image,
  arm-then-confirm delete. No ledger involvement.

## Puppet Theater figure separation (2026-12-19)

- One-action Separate (Gallery/Library Send-to, Studio header ✂, and
  Puppet's own Separate section): image → NEW theater project, canvas =
  image size, background = original, ONE merged figure layer = original
  pixels + cutout mask, identity-placed (x=y=0, full size, unrotated);
  the composite of that state reproduces the original. Source file never
  touched; inside the project the original asset is shared by the
  background and the figure layer's `source`, the mask is the only new
  truth. Async job: `POST/GET /api/puppet/separate` on the rmbg job
  discipline; segmentation runs before anything is written, so an
  unavailable engine leaves no half-project.
- **Segmentation seam:** every foreground cut (Cut Out and separation)
  goes through `segment_foreground()` in `backend/routers/puppet.py`;
  `SEGMENTATION_ENGINE` (env `PUPPET_SEGMENTATION_ENGINE`) names the
  engine. Today rembg/u2net — because it was already wired and cached,
  NOT on a verified quality/performance comparison (why u2net
  originally is unrecorded; do not invent a reason). BiRefNet/SAM lands
  as a branch in `segment_foreground()` after a mask grade on real
  images + a box inventory check; contract is bytes in → RGBA PNG out,
  alpha = figure. An unwired engine name refuses honestly, never
  pretends the box has it. u2net gives ONE merged foreground mask:
  multi-figure images arrive as a single merged figure layer
  (per-figure/instance layers deferred, UI says so).
- State gains `separation` (validated both sides, junk → null):
  `{figure_id, original_background, engine, figure_fraction}`.
  `original_background` is the untouched original asset, kept across a
  hole-inpaint background swap for undo / Restore original background.
  The three mask channels (cutout / erase / rendermask) still never
  alias; the hole mask is its own `holemask` asset kind, referenced by
  nothing in state.
- Hole inpaint is OFFERED, never a gate (skip it when the figure will
  grow to cover the hole): `POST /projects/{id}/hole-inpaint` repaints
  the figure footprint in the ORIGINAL background (layers excluded;
  re-runs never inpaint an already-inpainted background) through the
  existing Klein inpaint (default) / Krea2 repaint graphs, prompt +
  fenced denoise (default 0.65) + dilate (default 12px, clamp 0–64).
  Mask derived server-side from the saved cutout at its identity
  footprint, so it stays correct after the layer moves. **Polarity:**
  white = regenerate (Fill Area / composite_back convention), so the
  hole mask is the figure footprint DILATED — the inverse of
  background-keep. A literal invert of the cutout (white = figure)
  would repaint everything except the figure: exactly backwards; do
  not "fix" it to match that phrasing. Preview-accept swaps the
  background only. Hole fraction ≥ 50% warns honestly (generation, not
  inpainting) and still runs.
- Mask polish (Tools): erode (0–6px) then feather (0–8px) pure ops in
  `puppet-core.js`, applied to the selected layer's cut channel only,
  one undoable commit; red mask-overlay preview tints the figure area
  at the layer's live transform for edge grading. Rescale (handles)
  and settle (final pass) are the existing machinery, not rebuilt.
- Unverified until Alexander/Ellie's box: u2net mask grade on
  illustrated work, hole-inpaint quality at large fractions, whether
  settle denoise invents a contact shadow, rmbg latency at full res.

## LoRA library filtering (2026-12-22)

- Model-folder filtering is deliberate (Alexander): Studio LoRA search
  narrows WITHIN the focused workflow folder (`_Flux2Klein` etc.), never
  across models. The placeholder says "search this folder…".
- Count/chips/list are planned in ONE pure place
  (`frontend/js/modules/studio-loras.js` `planLoraFolder`) so they can
  never contradict. The bug it replaced: header counted root+search,
  the list then applied a stale sub-folder chip — "_Flux2Klein, 1 loras"
  over "no LoRAs match". Typing a search clears the sub chip; a sub chip
  absent from the current results auto-drops in the planner (workflow
  switch / config reload); a live sub narrows header and list together
  ("3 of 156 loras") and its chip shows ✕ / clears on tap.
- Row caps are expandable, never dead-end notes: tray 60/folder,
  inspector overlay 100/folder, "show more (+N more)" reveals the next
  page; paging resets on search/root/sub/status changes.
- Nesting: backend `_scan_loras_root` walks recursively at any depth
  (backslash-joined names); depth >2 groups under its first sub-folder
  chip, the row directory line carries the remaining path, search
  matches any path segment either separator, pins carry the full name.

## LoRA architecture audit + Klein segregation (2026-12-22)

- Settings gear section, explicit action only: the audit NEVER runs
  on config/Studio load, and `/config` carries only the cached class
  map (`lora_classes`, for tray badges/class filter) read from the
  audit cache file — no loras-dir walk, no LoRA file opened at load.
  The name-only stale-while-revalidate scan is unchanged.
- Classification is header-only (`backend/lora_audit.py`): safetensors
  8-byte LE header length + JSON tensor names/shapes, never tensor
  data; `.pt/.ckpt/.pth` via zip central directory / bounded pickle
  string scan, never unpickled. `__metadata__` is advisory evidence,
  never the sole basis. Signatures: Klein 4B hidden 3072 5+20 blocks,
  Klein 9B 4096 8+24, Flux.1 3072 19+38, Flux.2 dev 6144 8+48,
  SDXL/SD1.5 by UNet context dim 2048/768. Partial LoRAs classify by
  width + depth bounds/exact-depth; width fitting several families
  with insufficient depth is `ambiguous` with candidates, families
  without a repo-known signature (Qwen/Krea2/Moss/…) are `unknown`,
  unparseable containers are `unknown-format`. Never guess.
- Cache contract: `data/foxden/lora-audit-cache.json`
  `{version, loras_dir, updated, entries: {rel: {size, mtime_ns,
  class, candidates, confidence, evidence}}, last_report}`, atomic
  replace. Incremental: size+mtime_ns hit = header not re-read.
  Background job with progress polling (`POST /api/foxden/lora-audit/
  start`, `GET .../{job_id}`); `GET .../report` serves the last
  report from cache with no scan. Audit is report-only — it moves
  nothing. Report: counts per class × folder, mismatches vs the
  folder→expected-class map (Klein folder accepts 4B+9B; not in its
  `4B/`/`9B/` subfolder = unsegregated, not a mismatch), unknowns.
- Segregation moves only from a server-recomputed plan
  (`POST .../move {froms}`; anything not in the current plan is
  refused per-file — not a general rename API), arm-then-confirm in
  Settings. Klein → `_Flux2Klein/4B|9B/<preserved subpath>` (known
  model root and any existing 4B/9B segment stripped; already-correct
  excluded). Other known classes → their model root only if that
  root already exists in the tree, else reported with no move.
  Ambiguous/unknown never move. Collision (destination on disk or
  claimed twice) = skip + report, NEVER overwrite; paths jailed
  inside `loras_dir`; symlink sources skipped; per-file results, no
  silent drops.
- References follow moves: server-side presets + `_last` +
  session snapshot get exact-string name rewrites (either separator);
  recent/provenance history is NOT rewritten (it records what was
  used). The move response returns the old→new map and Settings
  broadcasts `ellieedit:loras-moved`; Studio remaps live pins
  (order/strength preserved), the name list, and the class map.
  Audit cache entries follow their files; the scan cache is dropped
  so the next `/config` lists the segregated tree. After segregation
  the tray's 4B/9B sub-chips filter by folder as usual.

## Reveal-original brush (2026-12-22)

- Mask panel mode row (Paint mask / Reveal original) inside the
  existing Mask section — no separate UI. Paint reveals the pre-run
  original through the result, erase brings the result back, shared
  Paint/Erase toggle + brush size, feather (px at result resolution,
  default 12) and opacity (default 100%) sliders, live composite on
  the canvas, stroke undo, Discard abandons the reveal mask with the
  result untouched.
- **Bound context, narrow scope:** the source is the pre-run working
  image snapshot captured at Generate/mask-run time (Generate only
  when the working image actually fed the run — denoise < 1, Edit,
  or a reference workflow; a t2i result has no original to reveal),
  bound on landing to that run's result (mask result; Generate's
  leading candidate — batch siblings are not revealable). Reveal
  paints ONLY that bound result while it is on the canvas: never any
  candidate tapped later, never a History entry (viewing either
  disables reveal with the reason named; returning to the bound
  result resumes the session). Working-image change / promote /
  session resume drop the context; uncommitted painting blocks
  save (including Save-all outputs — the gate lives inside
  `saveAllOutputs`, so the strip button and the Generate auto-save
  checkbox both inherit it), promote, and a new run until Commit or
  Discard, so it is never silently lost or saved around.
- **Commit flattens in place, still B:** `POST /api/update/
  reveal-commit` replaces the result file's bytes at the SAME path
  (atomic temp+replace; PNG only; dimensions must equal the existing
  result's, both sides EXIF-transposed so orientation-carrying
  images compare by displayed size — commit never resizes; Library
  finals refused, same stale-index rationale as save-back;
  gallery/dupe jail with foxden delivery fallback). Same candidate identity in preview/strip/
  History (only display URLs change), NO new History entry, and NO
  extra provenance record — the endpoint deliberately never calls
  `_record_embedded`/the provenance log. B generated off A, A painted
  back, is still B; provenance is written at save as for any B
  (save paths carry B's recipe by path). B's own embedded text
  chunks (ComfyUI workflow/prompt, `ellieedit_provenance`, carried
  `original_*`) are spliced verbatim into the new pixel bytes
  (`carry_text_chunks`) — still B's metadata under B's keywords, not
  save-over's `original_` prefixing. After commit the reveal mask
  clears: painting again reveals more original, erase brings back
  the committed mix, not the pre-commit result. Bytes changed under
  a stable path, so commit invalidates what was keyed on the old
  bytes: dupe fingerprint rows naming the file are dropped from
  both cache.db tables (scan stores validate on size + whole-second
  mtime; similar-search trusts rows unvalidated — neither may keep
  the old pixels' hashes; family JSON member hashes are not
  rewritten), and the pre-commit cached thumbnail is unlinked (the
  thumb cache itself is path + mtime_ns + size keyed, and dupe
  thumb URLs fingerprint mtime_ns + size). The atomic-write temp
  (`.<name>.ee-reveal-<pid>.tmp`) can orphan on a crash mid-commit:
  its dotfile `.tmp` shape is skipped by every listing/save path
  (gallery/dupe/library/provenance walks skip dotfiles, listings
  filter by image extension, save-outputs skips dot names), and
  aged orphans are swept at startup over the bounded staging dirs
  (foxden delivery, gallery tmp tree — never a recursive walk of
  the gallery/dupe roots) plus opportunistically in the dest
  directory on every commit, age-guarded so a concurrent commit's
  live temp is never unlinked.
- **Size mismatch:** a same-aspect original is scaled to the result
  frame (feature-aligned, like the compare layers' stretch; the
  status line names both sizes) — results are routinely resized vs
  the source (size picker, detail crop). A different aspect cannot
  align feature-to-feature, so reveal refuses with both sizes named
  rather than painting a misregistered original. Commit flatten is
  the exact pure math (`compositeRevealPixels` + `blurMaskValues`,
  studio-mask.js); the live canvas composite approximates feather
  with `ctx.filter` blur at capped resolution.
- **Gestures:** painting is the only reveal act. The mask gesture
  tracker is armed with `masking=false` in reveal mode, so no
  mask-visibility restore can fire; pinch/pan conversion latches
  (incl. 2→1 lifts) and rolls the reveal stroke back whole to the
  gesture-start snapshot, undo entry included — a pinch/pan leaves
  the reveal mask and mask visibility exactly as before the gesture.
  One-finger painting wins over one-finger pan while zoomed (same as
  mask painting); stroke coordinates map through the frame's
  post-transform bounding rect (`strokePoint`, studio-mask.js,
  shared by mask and reveal strokes), so a zoomed stroke lands
  under the finger and the brush keeps a constant screen size.

## Gallery move picker + filename, Studio link toggles (2026-12-27)

- Move picker cache (`frontend/js/modules/gallery-move.js`): each
  browsed level caches per bank, seeded by the gallery listing
  itself (structure-first + full listing + Refresh response), so
  reopening the modal and walking a known tree renders instantly
  with no fetch. Invalidation marks entries STALE, never drops
  them: a stale level renders from cache and revalidates in the
  background (stale-while-revalidate), so invalidation on move
  completion (source + destination levels, each item's bank) and
  on Refresh cannot reintroduce the wait on the
  reopen-at-destination path. New-folder creation updates the
  cached parent incrementally (sorted insert, stays fresh).
  External folder changes are picked up on Refresh or the next
  invalidation of that level — a cached level is otherwise
  trusted; the server still verifies every move destination.
- Last-accessed move folder: per bank in localStorage
  (`ellieedit.gallery.moveLastDir`, the folder-memory pattern),
  saved on every modal browse, so the modal reopens where it was
  last browsed across opens and reloads (root is a real saved
  value). A remembered folder that no longer exists is forgotten
  and the modal opens at the selection's folder with a note,
  never stranded on an error.
- Gallery filename visibility: the viewer bar wraps and the
  filename holds a minimum share (`flex: 1 1 240px`, floor
  `min(240px, 70vw)`) — it previously had `flex: 1` with no floor
  and the action buttons squeezed it to zero. Name first so
  truncation eats trailing meta; full bank-relative path in the
  tooltip. Grid cell names carry their full label as tooltip;
  the selection bar names the latest pick, all selected paths in
  its title.
- Studio link toggles (Alexander; supersedes the 2026-12-18
  shared-stack choice): Generate and Mask each own their LoRA
  stack (pins + paused tray + overall multiplier) and prompt.
  Small 🔗 Link toggles beside the LoRA section header and both
  prompt headers, default OFF, persisted in localStorage
  (`ellieedit.studio.linkLoras` / `.linkPrompt`). When a link is
  on, switching verbs copies the leaving verb onto the entering
  one (both directions; rules in `studio-link.js`
  `syncOnSwitch`), turning a link on syncs immediately from the
  current verb, and preset/reuse applies carry across. A
  Provenance detour cannot skip a sync (sync source is the last
  Generate/Mask verb). Off = full isolation. `_last`/session
  carry both stacks (Generate state + `mask` sub-state, as
  before) and restores never cross-sync; a pre-split state with
  no mask sub-state seeds Mask from the formerly shared stack.
  Segregation renames apply to both stacks.
