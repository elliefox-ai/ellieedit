# EllieEdit UI Consistency Audit — 2026-12-26

**Audit only — no code changed.**
Scope: `frontend/js/modules/` panels (studio, foxden, gallery, dupe, facecycle, filters/tunes, review, update, puppet, library/work-tags) + panel-embedded CSS + shared `frontend/css/tokens.css`.

Architecture note that shapes everything below: **every panel generates its own HTML + CSS inside its JS module** (studio.js alone carries ~4,900 lines including ~450 lines of scoped CSS; tokens.css is only 50 lines). There is no shared component library, so each panel re-implements buttons, status lines, segmented controls, drawers, and presets from scratch. "Inconsistency" is therefore the default state; every uniformity you see was hand-copied.

---

## 1. Inventory of panel surfaces

| Panel | Module(s) | HTML source | CSS | Persist |
|---|---|---|---|---|
| Studio (generate) | studio.js | inline template, studio.js:654–1035 | scoped CSS in studio.js:40–560 | sessionStorage (`studio-state.js`), presets, `_last` |
| Studio mask sub-panel | studio.js:895–935 (helpers studio-mask.js) | same | same | via studio state |
| Studio motley randomizer | studio.js:765–800 (gen), 913–935 (mask copy) | same | same | presets |
| Candidates strip / save menu | studio.js:860–885, studio-candidates.js | same | same | sessionStorage |
| Workflow tab | studio-tabs.js, workflow-save.js, workflow-vault.js | — | — | vault (server) |
| Foxden | foxden.js + foxden-state/-inputs/-loras/-recipe | foxden.js:32–95 | scoped in foxden.js | localStorage presets, recent (`foxden-recent.js`) |
| Gallery | gallery.js, gallery-path/-scroll | gallery.js:~370–440 | scoped | localStorage (foldersMin) |
| Dupe review | dupe.js, dupe-view.js, dupe-signals.js | dupe.js:380–430 | scoped | localStorage |
| FaceCycle | facecycle.js + -layers/-queue/-sheets | facecycle.js:160–250 | scoped | localStorage |
| Filters/Tunes | filters.js, filters-tunes.js | filters.js:70–150 | scoped | presets (localStorage) |
| Review | review.js | review.js:~120 | scoped | — |
| Update | update.js | update.js:~110 | scoped | `_last`-style |
| Puppet | puppet.js, puppet-core.js, puppet.css | puppet.js:32–50 | puppet.css (the only real CSS file) | localStorage (lastProject, lastSize) |
| Library/work-tags | library.js, work-tags.js | library.js | scoped | localStorage + sessionStorage |
| Shared tokens | frontend/css/tokens.css | — | 50 lines — barely used by panels |

---

## 2. Panel × axis table (C = conforms to dominant pattern, NC = nonconform)

| Panel | 1. Mode control | 2. Reveal/toggle | 3. Naming/ids | 4. Buttons | 5. Status/feedback | 6. Layout rhythm | 7. Persistence |
|---|---|---|---|---|---|---|---|
| Studio generate | **C** segmented (`st-seg`, studio.js:762) | **C** `hidden` wrap + `.on` (studio.js:913) | **NC** dialect: `mprompt*`, `m-motley-*` vs `prompt*`, `motley-*` (studio.js:906–928 vs 760–800) | **C** `.primary` + `st-iconbtn` (studio.js:978, 869) | **NC** own toast clone (st-toast, studio.js:452, 4719) instead of shell `toast()` | **C** `st-segrow`/`row` | **C** rich (presets, sessionStorage) |
| Studio mask | **C** segmented copy (studio.js:908) | **C** `mmotley-wrap[hidden]` | **NC** `m-` prefix dialect | **NC** `window.confirm` for overwrite (studio.js:2455) | shares studio toast | C | via studio |
| Foxden | **NC** checkbox 🔒 lock, aspect buttons, `<select>` for sort/wf (foxden.js:43,49) | **C** `hidden` wraps | C `fx-` prefix consistent | **C** `ee-btn` + `.primary` (foxden.js:37) | **C** persistent `fx-status` lines (foxden.js:35–38) + shell toast | C `fx-row` | **C** localStorage presets + pins |
| Gallery | n/a mostly | **C** `hidden` (41 uses) | C `gal-` prefix | **C** `ee-btn gal-btn` (+ danger/toggled, gallery.js:120–121, 382) | **C** `gal-status` + shell toast (gallery.js:726–777) | C | C foldersMin |
| Dupe | **NC** own bespoke `seg-btn` segmented (dupe.js:381–382) — different classes/look from `st-seg` | C | C | **C** `ee-btn primary` | **NC** `id="dupe-status"` (dupe.js:428) — uses `id`, not `data-id`; **NC** 5× `window.confirm` (dupe.js:969, 1017, 3015, 3365) | C | C |
| FaceCycle | **NC** `<select>` for repaint source/method/count (facecycle.js) | **C** drawer contract (`fc-drawer[hidden]` + `fc-drawer-toggle` + `aria-expanded`, facecycle.js:164–246, 1012) — **the reference pattern**, filters.js:18 explicitly follows it | C `fc-` prefix | C `ee-btn` + warn | **C** `fc-status` bar with badges (facecycle.js:244, 540, 887) | C | C |
| Filters/Tunes | `<select>` for preset (fine) | **C** FaceCycle drawer contract, stated at filters.js:18 | C `flt-` prefix | C `ee-btn flt-drawer-toggle active-toggle` | **C** `flt-status` spans (filters.js:73,125,147) | C | **C** localStorage presets |
| Review | n/a | C | C `rv-` prefix | C `ee-btn primary pick` | **C** `rv-status` (review.js:123) | C | — |
| Update | n/a | minimal | **NC** uses `id="upd-status"` not `data-id` (update.js:110) | C `ee-btn` | C `upd-status` | C | `_last` |
| Puppet | C | minimal | C `pt-` prefix | C `ee-btn pt-btn pt-go` | **C** persistent `pt-status` lines incl. dedicated `conn` + `receipt` (puppet.js:39–47) | **NC** only panel with real CSS file (puppet.css) | C localStorage |
| Library/work-tags | n/a | C | C | C | C | C | C |

Legend details: "persistent status line" = per-panel status span that stays until replaced (foxden/gallery/facecycle/filters/review/puppet/update/dupe); studio uses a transient toast and session banner; shell.js exports a shared `toast()` that studio re-implements.

---

## 3. Findings per axis

1. **Control vocabulary.** The same "pick one mode" job appears as: `.st-seg` span-with-role (studio), bespoke `.seg-btn` links (dupe.js:381), plain `ee-btn` toggle groups (foxden aspects, foxden.js:49–52), and `<select>` dropdowns (foxden sort/wf, facecycle repaint, studio motley scope/genre — studio.js:790). Prompt-source selection is segmented in both studio panels, but subject-scope is a `<select>` two rows below it in the *same panel* (studio.js:762 vs 790).

2. **Toggle/reveal.** FaceCycle's drawer contract (toggle button + `aria-expanded` + hidden drawer + `.active-toggle`) is documented as the standard (filters.js:18–19) but only filters + facecycle follow it. Studio reveals via bare `hidden` wraps with no toggle-button convention (studio.js:913, 3899); gallery/dupe use ad-hoc hidden toggles. The `hidden`-attribute mechanic is universal — the *interaction wrapper* (toggle button styling, aria state, active marker) is not.

3. **Naming/ids.** Drift clusters:
   - Studio mask panel is a full copy dialect: `mprompt`/`mpromptmode`/`mmotley-wrap`/`m-motley-scope` vs generate's `prompt`/`promptmode`/`motley-wrap`/`motley-scope` (studio.js:1044–1050 registers both sets). Two parallel handler stacks at studio.js:3828–3911 duplicate logic line-for-line with different names.
   - `dupe-status` and `upd-status` are `id=`-addressed while every other panel uses `data-id=` (dupe.js:428, update.js:110).
   - Otherwise prefixes are consistent (`fx-`, `gal-`, `fc-`, `flt-`, `pt-`, `rv-`).

4. **Buttons.** `ee-btn` + `.primary` is the house style and nearly universal. Nonconform: studio's `st-iconbtn` (studio.js:869) and `st-seg` internals; dupe's `seg-btn`. Danger styling exists only in gallery (`.gal-btn.danger`, gallery.js:120) — other panels mark destructive actions with plain buttons + `window.confirm`. Confirmation is a three-way split: native `window.confirm` (dupe ×5, foxden preset overwrite/delete foxden.js:392,403, facecycle region-clear facecycle.js:662, review overwrite review.js:702, studio overwrite studio.js:2455), two-step arm-confirm in UI (gallery delete-mode, studio batch rocker/pips `.armed` studio.js:202–330), and none-at-all for some destructive actions. The `arm` pattern exists in-app and is the most robust (visible armed state, no browser dialog) but is used in only two places.

5. **Status/feedback.** Two families: persistent per-panel status spans (8 panels — foxden `fx-status`, gallery `gal-status`, facecycle `fc-status`+badges, filters `flt-status`, review `rv-status`, puppet `pt-status`, update, dupe) vs transient toasts (shell `toast()` from shell.js:31, used by gallery/foxden; studio re-implements its own `st-toast` clone at studio.js:452+4719 instead of importing the shared one). Studio additionally has a session banner (studio.js:1335). Errors sometimes go to status, sometimes to toast, sometimes both, per panel.

6. **Layout rhythm.** Every panel rolls its own row/label classes (`st-segrow`, `fx-row`, `gal-*`, `fc-*`, `flt-*`) but the visual rhythm is similar because they were hand-copied. tokens.css (50 lines) supplies almost nothing; panel CSS redeclares near-identical colors/borders/radii hundreds of times (e.g. `#7a6aaa`/`#b39ae0` borders in studio, facecycle, filters, gallery). No shared control-row, section-header, or spacing utility. Divergence is latent, not yet loud — but any restyle must be repeated 8+ times.

7. **State persistence.** All major panels persist something, but inconsistently: named presets exist in studio, foxden, filters (three independent preset save/load/delete implementations with different confirm behavior); storage is split across localStorage (7 modules), sessionStorage (studio-state, work-tags), and server vault (workflow). No panel documents which tier its settings live in.

---

## 4. Ranked inconsistencies by user-visible impact

### (a) Quick mechanical unifications — rename/restyle, low risk (S each)

1. **Studio duplicate-id dialect** (`mprompt*`/`m-motley-*` → reuse generate's names in a scoped element map). Touches studio.js only; handlers at 3828–3911 can share code. **M** (mechanical but ~30 ids).
2. **`id="dupe-status"` / `id="upd-status"` → `data-id`** to match house convention. **S**.
3. **Import shell `toast()` in studio** and delete the `st-toast` clone (studio.js:452–458, 4719–4725). **S**.
4. **Restyle dupe's `seg-btn` to the `st-seg` look** (or promote `st-seg` to a shared class). **S**.
5. **Add shared danger-button style** (generalize gallery's `.gal-btn.danger`) and apply to all destructive buttons. **S**.

### (b) Behavioral unifications — needs a design decision; proposed winner per item

1. **Mode selection control.** Three patterns for "pick one of N". **Winner: segmented control** (most used across mode-like choices: studio model/mode/promptsource/scale, dupe zoom filter; always-visible, one-tap, aria-friendly) — reserve `<select>` for long option lists (>5, e.g. workflow, preset, genre) and checkboxes only for boolean. This changes foxden aspect buttons and facecycle repaint selects only where options ≤5.
2. **Reveal/collapse pattern.** **Winner: the FaceCycle drawer contract** (toggle button + `aria-expanded` + hidden drawer + `.active-toggle`), already documented as the standard in filters.js:18 and proven in two panels. Extend to studio's bare `hidden` wraps and gallery/dupe toggles — this gives every panel a consistent "More ▸" affordance.
3. **Confirmation pattern.** **Winner: two-step arm-confirm** (gallery delete + studio rocker `.armed` model) for destructive batch actions; keep native `confirm()` only for single-shot irreversibles during migration. Removes 9 scattered `window.confirm` calls over time. Needs a small shared `armButton()` helper.
4. **Status/feedback.** **Winner: persistent per-panel status span for state/errors + shared `toast()` for transient acks** (gallery already models this mix correctly). Studio stops re-implementing toast; every panel gets exactly one status element with one class convention (e.g. `ee-status`).
5. **Preset save/load.** **Winner: one shared preset helper** modeled on foxden's (localStorage, lock-seed option, overwrite confirm) reused by studio and filters. Third implementation in filters today.

### (c) Judgment calls to surface to Alexander

- **Extract a shared panel CSS layer** (control rows, `ee-seg`, `ee-btn` variants, status span, drawer) into a real stylesheet beyond the 50-line tokens.css — biggest structural win, but touches every panel; decide how much visual variance per panel is intentional.
- **Persistence tiers** — should panel settings be localStorage, sessionStorage (studio's choice), or server vault (workflow's choice)? Pick a policy, e.g. form-state = localStorage, working images = sessionStorage, pipelines = vault.
- **Mask panel as copy-of-generate** — unify the two handler stacks (studio.js:3828 vs 3880) into one parameterized module, or accept the duplication as isolation.

### Effort estimate

| Cluster | Effort |
|---|---|
| (a) mechanical (5 items) | S each; **~half a day total** |
| (b1) segmented standardization | M |
| (b2) drawer contract rollout | M–L (studio is the big one) |
| (b3) arm-confirm helper + migration | M |
| (b4) status/toast unification | M |
| (b5) shared presets helper | M |
| (c) shared CSS layer | **L** (multi-day, do after b) |

Overall: group (a) + the M-size (b) items ≈ **one focused day**; the full program including the shared CSS layer is **multi-day**. Recommend landing (a) first — pure wins, no design risk.
