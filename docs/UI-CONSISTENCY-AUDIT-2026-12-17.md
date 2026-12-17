# EllieEdit UI Consistency Audit — 2026-12-17

Scope: `frontend/js/modules/*` (all 45 modules + foxden.css/puppet.css). Static audit of CSS blocks, inline `cssText` styles, and HTML templates. No code was modified.

## Method

Counted every hex color, `min-height`, `font-size`, `z-index`, toggle mechanism, and `aria-label` across all modules, then sampled the divergent sites directly. Line numbers refer to the files as of this audit.

---

## 1. Color drift

The suite nominally shares a palette (`#1d1d33` inputs, `#12121f` panels, `#2a2a44` strong borders, `#4a4a6c` borders, `#e0e0f0` text, `#6c6c8e` muted, `#b39ae0` accent, `#e0b34d` amber). In practice there are **~40 distinct hex values in active use**, with multiple candidates per role:

| Role | Canonical (best) | Drift variants (count of sites) |
|---|---|---|
| Panel bg | `#12121f` (18) | `#161628` (33), `#1a1a2e` (14), `#22223a` (23), `#1c1c30`, `#0f0f1a` |
| Border (strong) | `#2a2a44` (77) | consistent |
| Border (light) | `#4a4a6c` (74) | consistent |
| Muted text | `#8a8aaa` (63) | `#6c6c8e` (42), `#b0b0d0` (21), `#8a8ab0` (17), `#9a9ab8` (5) |
| Body text | `#e0e0f0` (27) | `#d4d4e0` (37), `#e8e8f4` (11), `#d8d8ee` (5) |
| Accent purple | `#b39ae0` (31) | `#b9a8e8` (5), `#7a6aaa`/`#5b4a8a` (44, but these are pressed/toggled fills — arguably a distinct role) |
| Amber | `#e0b34d` (4, context-specified) | `#e8b84d` (17), `#e8c37a` (19), `#e8a13a` (5) |
| Green (success) | `#7de08a` (14) | `#8ad08a` (4), `#2e7d46`/`#2f8a4f` (9, dark fills) |
| Red (danger) | `#e87a7a` (17) | `#a02020`/`#6a2020`/`#3a1d1d` (fills/bgs, likely intentional depth variants) |

Amber is the worst offender: **four different ambers** across dupe.js (21 sites, mostly `#e8c37a`), facecycle.js (8, `#e8b84d`), review.js, studio.js, library.js, gallery.js.

**Best reference:** border roles are actually clean — `#2a2a44`/`#4a4a6c` are used identically everywhere. Standardize the rest on the dominant value per role.

**Quick win fixes:**
- QW-1: Global find/replace amber → `#e8b84d` (or whichever is chosen); touch dupe.js:127/207, library.js, review.js, similar-overlay.js, gallery.js:1 site.
- QW-2: Collapse muted-text variants `#b0b0d0`/`#8a8ab0`/`#9a9ab8` → `#8a8aaa` (except where `#b0b0d0` is deliberately a "slightly brighter muted" — if so, keep exactly two muted tokens and document them).
- QW-3: Collapse text variants `#d4d4e0`/`#e8e8f4`/`#d8d8ee` → `#e0e0f0`.

*Medium:* panel-bg drift (`#161628` vs `#12121f` vs `#1a1a2e` vs `#22223a`) looks like an accidental 4-step elevation scale. Decide whether it's intentional (surface → raised → chip → input) and either document it as tokens or normalize. Needs a shared-CSS decision.

---

## 2. Touch targets (≥44px rule)

Height ladder currently in use: **30 / 32 / 34 / 36 / 40 / 44 / 48 / 52px** — eight sizes.

| Value | Where | Verdict |
|---|---|---|
| 44–48px | work-tags.js (everything 44/48/52), studio iconbtns (studio.js:209), prov search (provenance.js:63-66), studio.js:378 mobile rule `.st-root button { min-height:44px }` | ✅ best-in-class. work-tags is the newest code and the cleanest — use as the standard for bottom-sheet controls. |
| 40px | dupe rail/meld bar (dupe.js:85, 207, 272), gallery gal-bar (gallery.js:183), facecycle save/cancel (facecycle.js:213-214), similar-overlay head | ⚠️ borderline; 40 is acceptable on desktop-density bars but violates the stated rule |
| 34px | **every select/input in filters.js:46, library.js:104/132/150, update.js:34, studio.js:110/112/137/362** | ❌ the default input height everywhere is 34px |
| 32px | gallery.js:53/63/71, library.js:57/146, studio.js:223 | ❌ |
| 30px | studio LoRA chips/segments: studio.js:140/143/147/328/329 | ❌ |
| 36px | studio.js:45 | ❌ |
| 22px | library.js:121-124 `.lib-cell .sel`/`.rm` — 22×22px selection & remove buttons on gallery cells | ❌ smallest targets in the suite |

**Best pattern:** `studio.js:378` (`@media` block forcing `.st-root button { min-height: 44px }`) plus work-tags' uniform 44/48. Note gallery.js:270 already does exactly this for mobile (`.gal-grid` media block, min-height:44) — that mobile-override approach is proven and low-risk.

**Fixes:**
- **Quick win QW-4:** add the studio.js:378-style mobile min-height:44px override for `.lib-cell .sel/.rm` and the gallery equivalents (gallery.js:107 tagbtn) — pure CSS, biggest fat-finger win.
- **Quick win QW-5:** raise the shared input rule (34px → 40px desktop is safe; keep 44 in the mobile override). Single-line change per module: filters.js:46, library.js:104/132/150, update.js:34, studio.js:110/137.
- **Medium:** decide a 3-size ladder (32 compact-desktop / 40 default / 44+ touch) and migrate the 30/36px stragglers (studio.js:140-147, 328-329, 45).

---

## 3. Button style duplication vs `.ee-btn`

`.ee-btn` usage is widespread (dupe 64, gallery 49, library 33, puppet 30, update 28, facecycle 25, foxden 21…) — but:

- **studio.js uses `.ee-btn` only 5 times** despite being the biggest module (3857 lines). Hand-rolled buttons: `.st-lorahead button` (studio.js:138), `.st-lroots button` (142), `.st-lsubs button` (147), `.st-seg button` (157), `.st-cmpbar button` (84). Some hand-rolling is justified (segmented controls, chips), but `.st-lorahead button` is visually a plain button that re-implements `.ee-btn` borders/padding.
- **work-tags.js uses `.ee-btn` 9 times but styles its sheet buttons entirely via inline `cssText` strings** (work-tags.js:374, 417, 458, 517, 573, 713, 792). Duplicated border/background/radius logic per button.
- review.js, provenance.js, image-metadata.js, viewer-details.js hand-roll to varying degrees.

**Best pattern:** dupe.js — it always starts from `.ee-btn` and only layers contextual overrides (`.ss-rail .ee-btn { min-height:48px }`, dupe.js:93).

**Fixes:**
- Quick win QW-6: add `class="ee-btn"` to work-tags.js sheet buttons and move the repeated `cssText` color/border/radius into the sheet's CSS block (behavior-neutral if backgrounds match).
- Medium: migrate `.st-lorahead button` and provenance.js buttons onto `.ee-btn` + contextual overrides.
- Structural: introduce one shared `frontend/css/tokens.css` (or a JS-exported `EE_CSS` string) holding the palette + button base, imported by every module's injected style — kills the whole class of drift.

---

## 4. Drawer / sheet / overlay patterns

Toggle mechanisms (all three styles coexist):
- `[hidden]` attribute + `.x[hidden]{display:none}`: gallery provdrawer (gallery.js:97-98, 325), library provdrawer (library.js:108-109, 262), filters.js, facecycle (4 sites), foxden (5), studio (16) — **this is the G10 reference pattern; Library correctly mirrors it (library.js:104-109 comment says so).**
- `style.display = 'flex'/'none'` in JS: lib-meta (library.js:125 + JS), similar-overlay, image-replace (image-replace.js:34), gal-movesheet (gallery.js:193).
- `classList` add/remove: scattered (181 combined hits).

Drawer chrome (border/bg):
- Provdrawers (the standard): `border-top: 1px solid #2a2a44; background: #12121f` — gallery.js:97, library.js:108 ✅ identical.
- Studio bottom sheets: `background: rgba(18,18,31,.97)` — studio.js:300/315/333 (cand/lora/history overlays) — consistent among themselves ✅ but different from drawers (expected: sheet vs drawer is a different pattern).
- gal-movesheet overlay scrim: `rgba(8,8,16,0.7)` (gallery.js:193) vs lib-meta scrim `rgba(8,8,16,0.8)` (library.js:125) vs image-replace/work-tags `rgba(0,0,0,.55)` (image-replace.js:34, work-tags.js:345/687) — **three different scrim colors for the same "dim the page" role.**

**Fixes:**
- Quick win QW-7: normalize scrim to one value (`rgba(8,8,16,0.7)` — most used). Touch gallery.js:193, library.js:125, image-replace.js:34, work-tags.js:345/687.
- Medium: audit the `style.display` toggles for aria (`aria-hidden`/`inert`) — none of the three mechanisms manage focus or `aria-expanded` today.

---

## 5. Z-index / overlay stacking

Current implicit ladder: cell badges 2–7 → facecycle in-canvas 30 → similar-overlay 40 → more-menu 50 → lib-meta 60 / review rv-duel 60 → gal-movesheet 90 / studio immersive 90 → studio sheets & FABs 95–96 → toast 99 → toast-js 200 (gallery.js:1446, library.js:1623, review.js:729 duplicate inline toasts) → work-tags sheets 400/410 → studio mask confirm 400 (studio.js:1642) / image-replace 300.

**Bugs/risks found:**
- **Toast z-index duplication:** the exact same inline toast (`z-index:200`) is copy-pasted in gallery.js:1446, library.js:1623, and review.js:729 — three copies of one helper. Quick win QW-8: extract to one shared module.
- **Stacking hazard:** work-tags' fixed z-400/410 sheets (work-tags.js:345, 687) will cover studio's toasts (99) and inline toasts (200) — a work-tags sheet can hide its own success toast. Medium: define a documented ladder (e.g. sheets 90s, dialogs 300s, toasts 500s).
- studio mask-confirm overlay at 400 (studio.js:1642) sits above sheets at 95 ✅ correct, but there's no single place documenting the ladder.

---

## 6. Spacing scale

Recurring paddings: 4, 6, 7, 8, 9, 10, 12, 14, 16, 20px. A 4px scale (4/8/12/16/20) exists but is violated constantly by **7px** (every select/input: filters.js:46, library.js:104, update.js:34 — `padding: 7px 8px`) and **9px** (`padding: 9px 12px` studio.js:148, various). These are fudge values to make 34px inputs. Fixing QW-5 (input height) lets 7px→8px disappear.

**Quick win QW-9:** after QW-5, replace `7px 8px` → `8px 8px` in the shared input rules; replace `9px 12px` → `8px 12px`.

---

## 7. Font sizes

Distribution: 12px (99), 11px (72), 13px (30), 10px (24), 15px (15), 14px (13), 16px (9), plus oddballs 12.5px (studio.js:286, 311), 11.5px, 10.5px, 9px.

Drift:
- **10px vs 11px for the same badge role:** dupe.js:186/188/193/201 use 10px badges while dupe.js:195 uses 11px for a visually similar chip; library prov-badge (library.js:112-113) is 10px. Pick 10px for badges/eyebrows, 11px for meta-labels, and split the current mix.
- **11px vs 12px for muted meta text:** dupe.js:67/94/138/181/185 use 11px `#8a8aaa`; the equivalent meta lines in gallery/library use 12px. This is the largest count drift (72 sites of 11px overall).
- **Non-integer sizes:** 12.5px (studio.js:286, 311) — fine if intentional for overlay buttons, but nothing else uses fractional sizes.

**Fix:** Medium — declare the scale (10/11/12/14/16) in the token file; sweep 9/9.5/10.5/11.5/12.5px oddballs. Pure CSS but many sites → medium, not quick win.

---

## 8. Icon-only buttons: labeling coverage

`aria-label`/`title` counts: studio 60, gallery 27, facecycle 21, dupe 18, foxden 16, library 15, update 15, puppet 8, review 5, dupe-view 4, **work-tags 2, filters 1, image-replace 1, provenance 1**.

Given work-tags.js is mostly icon-less text buttons, its 2 is plausible; but **filters.js, image-replace.js, provenance.js at 1 each are almost certainly under-labeled** for their icon-only controls (e.g. provenance.js refreshbtn/restoggle — provenance.js:63-66 — are icon/text hybrid buttons with no label found). Puppet's 8 across 1872 lines is also thin.

**Quick win QW-10:** sweep icon-only buttons in filters.js, image-replace.js, provenance.js, review.js, puppet.js; add `aria-label` + `title`. Zero behavior risk.

---

## 9. Focus / hover / disabled states

Coverage is very uneven:
- **`focus-visible` exists in only 3 places in the entire suite:** gallery.js:108, library.js:61, update.js:59. Keyboard focus indication is otherwise absent.
- Hover states: dupe (37 combined :focus/:hover/:disabled hits), studio 29, facecycle 21 vs **filters 3, library 6, review 4, work-tags 1, puppet 5**.
- Disabled: logic is widely used (foxden.js:430/457, review.js:294/419/494, dupe) but **very few modules define a `:disabled` visual** — dupe and studio do; filters/library/update's `.ee-btn` instances inherit whatever base `.ee-btn` defines (check global style; modules that hand-roll buttons have no disabled look at all, e.g. work-tags inline `cssText` buttons).

**Best pattern:** gallery.js:108's `.gal-cell:hover .gal-tagbtn, …:focus-visible { opacity:1 }` — clean combined hover/focus treatment.

**Fixes:**
- **Quick win QW-11 (highest a11y value):** add one global rule in each module's CSS (or better, the token file): `.ee-btn:focus-visible, button:focus-visible { outline: 2px solid #b39ae0; outline-offset: 1px; }` and `.ee-btn:disabled { opacity:.45; cursor:default; }`. Pure CSS, keyboard usability jumps.
- Medium: add hover treatments to library/filters/review interactive rows to match dupe/studio density.

---

## 10. Actual bugs noticed (beyond inconsistency)

1. **Toast z-index collision** (see §5): work-tags fixed sheets at z-400/410 will cover toasts at z≤200, including the inline toast used *inside* those flows — success/error feedback can be invisible while a sheet is open. work-tags.js:345/687 vs gallery.js:1446/library.js:1623/review.js:729.
2. **Three divergent copies of the same inline-toast helper** (gallery.js:1446, library.js:1623, review.js:729 — identical `z-index:200;max-width:80vw` strings). Any toast fix must currently be made three times; they have already drifted (different border-radius values in at least one copy).
3. **22×22px touch targets** for select/remove on library cells (library.js:121-124) and gallery tag buttons default `opacity:0` until hover (gallery.js:107, library.js:57-61) — on a touch device with no hover, these are invisible *and* tiny; the focus-visible escape hatch (library.js:61) doesn't help touch users. The mobile 44px override should also force `opacity:1` on touch.
4. **`min-height: 0 !important`** on `.st-cands .st-cand` (studio.js:163) — an `!important` fighting the module's own mobile rule at studio.js:378 (`.st-root button { min-height:44px }`). Candidate thumbnails are `<button>`s, so the mobile rule inflates them and the `!important` was added to undo it — the two rules contradict each other per media query; fragile and worth restructure (medium).

---

## Ranked summary

### Quick wins (pure CSS/attribute, no behavior risk)
1. **QW-11** — global `:focus-visible` outline + `:disabled` styling for buttons/inputs.
2. **QW-4** — mobile 44px override for library/gallery cell select/remove/tag buttons (+ `opacity:1` on touch).
3. **QW-10** — aria-label/title sweep on icon-only buttons (filters, image-replace, provenance, review, puppet).
4. **QW-1** — amber unification to one hex.
5. **QW-5** — shared input rule 34px → 40px (filters.js:46, library.js:104/132/150, update.js:34, studio.js:110/137).
6. QW-2/QW-3 — muted-text & body-text hex collapse.
7. QW-7 — scrim color normalization.
8. QW-8 — extract the triplicated inline-toast helper.
9. QW-6 — work-tags sheet buttons onto `.ee-btn`.
10. QW-9 — 7px/9px padding stragglers into the 4px scale (after QW-5).

### Medium (needs a shared-CSS decision)
- Panel-bg elevation scale: name or normalize `#161628`/`#12121f`/`#1a1a2e`/`#22223a`.
- Touch-target ladder decision (32/40/44) and migration of 30/36px stragglers.
- Font-size scale declaration; split 10px-badge vs 11px-meta roles.
- Document the z-index ladder; fix toast-below-sheet ordering.
- Hover-state parity for library/filters/review.
- studio.js:163 `!important` vs studio.js:378 contradiction restructure.

### Structural (design discussion)
- Shared token file (`tokens.css` or exported `EE_CSS`) for palette + button base + focus rules, imported by all modules — the root-cause fix for §1, §3, §7, §9.
- Unified overlay/sheet manager (one toggle mechanism, focus trap, aria-expanded) replacing the three coexisting `[hidden]`/`display`/`classList` styles.

---

*Prepared as a read-only audit. No code, builds, or services were touched.*
