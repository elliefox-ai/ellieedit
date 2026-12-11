// Dupe module — system-found near-dupe families (plan §9.1) with the
// STACK-SPREAD family-detail view (2026-10-07y).
//
// Verdicts, never writes: nothing here deletes. "Send rejected → Pending
// Delete" feeds the existing Pending queue; /api/pending/confirm stays the
// only destructive endpoint. Bottom-bar rule: destructive low, navigation top.
//
// STACK-SPREAD layout (touch-first, iPad PWA, no keyboard):
//   status header  — family id, N/M, picked/rejected/unhandled, verdict dots,
//                    DRAFT vs COMMITTED badge
//   fan band       — small overlapping challenger cards; TAP = duel champion
//   champion card  — BIG card, center. TAP = pick (→ strip, ordinal #N).
//                    SWIPE DOWN (or Reject button ≥44pt) = reject → discard
//                    row face-down. LONG-PRESS = menu (Meld / Defer remainder
//                    / Reject remainder / full-size). ⤢ = full-size image.
//   discard row    — face-down rejected cards; TAP = un-reject (reversible)
//   picks strip    — bottom edge, ordered chips with ordinals; drag reorder,
//                    TAP chip = un-pick
//   survey / focus — pinch-out on the fan (or Survey button) → grid; tap a
//                    grid cell → focus deck: one full-size image, swipe
//                    prev/next, tap = pick, verdict dots.
// Marks persist to the ledger as they are made (one verdict POST per mark,
// cumulative map); Commit confirms the family + send-pending and advances.
import { registerModule } from '../shell.js';
import { isTypingTarget } from '../key-guards.js';
import { sigIsOverride, sigChipText } from './dupe-signals.js';
import { zoomMembers, orderBySimilarity, twinInfo, nextUnhandled,
         TWIN_NEAR, listCacheDecision, listQuery, listCacheKey,
         TIER_CHIPS, tierChipLabel, stragglerChips,
         proposalChip, proposalPanelHtml, groupByDate,
         stragglerProgressText, proposalResultText, PROPOSAL_MOVE_LABEL,
         REVIEW_KEYMAP, REVIEW_HINT_TEXT, reviewAction, reviewStep,
         nextReviewFocus, reviewProgressText,
         FACECYCLE_TAG, acceptedMemberPaths, facecycleButtonState,
         pillLabels, facecycleTagSummary, VERDICT_CLICK_LABELS,
         meldSaveCommitOwed } from './dupe-view.js';

const api = (p, opts) => fetch(`/api/dupe${p}`, opts).then(r => {
  if (!r.ok) return r.json().then(e => Promise.reject(new Error(e.detail || r.status)));
  return r.json();
});

const tagsApi = (p, opts) => fetch(`/api/worktags${p}`, opts).then(r => {
  if (!r.ok) return r.json().then(e => Promise.reject(new Error(e.detail || r.status)));
  return r.json();
});

const fileUrl = (path) => `/api/dupe/file?path=${encodeURIComponent(path)}`;
const thumbUrl = (path) => `/api/dupe/thumb?path=${encodeURIComponent(path)}`;
// Only the server knows which members are jailed/missing (thumb=null there) —
// building thumb URLs client-side produced 400 console noise on bad members.
const setImg = (img, m) => {
  if (m && m.thumb) { img.src = m.thumb; }
  else { img.removeAttribute('src'); img.alt = 'unavailable';
         img.style.background = '#191926'; }
};

registerModule({
  name: 'dupe',
  label: 'Dupe',
  icon: '👯',
  mount(panel, jobbar) {
    panel.innerHTML = `
    <style>
      .dupe-wrap { display:flex; flex-direction:column; height:100%; overflow:hidden; }
      .dupe-top { display:flex; gap:8px; align-items:center; padding:8px 12px;
                  border-bottom:1px solid #2a2a44; flex-wrap:wrap; flex-shrink:0; }
      .dupe-top .status { font-size:11px; color:#8a8aaa; }
      .pill { background:#1d1d33; border:1px solid #2a2a44; color:#8a8aaa;
              padding:4px 12px; border-radius:14px; cursor:pointer; font-size:12px; }
      .pill.active { background:#5b4a8a; border-color:#7a6aaa; color:#fff; }
      .dupe-scroll { flex:1; overflow-y:auto; padding:12px; }
      .fam-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(340px,1fr)); gap:12px; }
      .fam-card { background:#161628; border:1px solid #2a2a44; border-radius:8px;
                  padding:10px; cursor:pointer; }
      .fam-card:hover { border-color:#4a4a6c; }
      .fam-card.resolved { opacity:0.65; border-color:#3a3a55; }
      /* Mass-resolve mode (2026-12-11): listing-level bulk triage —
         cards select instead of opening; selection must be unmistakable. */
      .fam-card { position:relative; }
      .fam-card.mass-selected { border-color:#e8c37a;
                                box-shadow:0 0 0 2px #e8c37a; }
      .fam-card.mass-ineligible { opacity:0.45; cursor:default; }
      .fam-check { display:none; position:absolute; top:6px; right:6px; z-index:2;
                   width:28px; height:28px; border-radius:50%;
                   background:#e8c37a; color:#1d1d33; font-weight:700;
                   align-items:center; justify-content:center; }
      .fam-card.mass-selected .fam-check { display:flex; }
      .fam-list.mass-mode .fam-strip { flex-wrap:wrap; }
      .fam-list.mass-mode .fam-strip img { flex:1 1 30%; width:auto; }
      .fam-more { flex:1 1 30%; display:flex; align-items:center;
                  justify-content:center; height:90px; border-radius:4px;
                  background:#1d1d33; color:#b0b0d0; font-size:12px; }
      #dupe-mass-toggle.active { background:#5b4a8a; border-color:#7a6aaa; color:#fff; }
      #dupe-mass-bar { display:flex; gap:8px; align-items:center; flex-wrap:wrap;
                       padding:8px 12px; border-top:1px solid #2a2a44;
                       background:#1d1d33; flex-shrink:0; }
      #dupe-mass-bar .ee-btn { min-height:44px; }
      #dupe-mass-count { font-weight:700; color:#e8c37a; }
      #dupe-mass-bar .mass-note { font-size:11px; color:#8a8aaa; }
      .fam-strip { display:flex; gap:4px; margin:6px 0; }
      .fam-strip img { width:25%; height:90px; object-fit:cover; border-radius:4px;
                       background:#0f0f1a; flex:1; min-width:0; }
      .fam-meta { font-size:11px; color:#8a8aaa; display:flex; gap:6px; flex-wrap:wrap; }
      .tier-badge { background:#2a2a44; border-radius:8px; padding:1px 7px; color:#b0b0d0; font-size:10px; }
      .tier-badge.exact, .tier-badge.near-identical { color:#e8c37a; }
      .verdict-tag { border-radius:8px; padding:1px 7px; font-size:10px; }
      .verdict-tag.kept { background:#1d3a25; color:#7de08a; }
      .verdict-tag.rejected { background:#3a1d1d; color:#e87a7a; }
      /* signal-conflict surfacing (2026-10-08d) */
      .sig-flag { background:#3a2d10; border:1px solid #7a5f1e; color:#e8c37a;
                  border-radius:8px; padding:1px 7px; font-size:10px; cursor:help; }
      #ss-signals { margin:6px 12px 0; padding:6px 10px; background:#14142680;
                    border:1px solid #2a2a44; border-radius:8px; font-size:11px;
                    color:#b0b0d0; flex-shrink:0; }
      #ss-signals .sig-line { display:flex; gap:6px; flex-wrap:wrap; align-items:center; }
      #ss-signals .sig-conflict { color:#e8c37a; cursor:help; }
      #ss-signals .sig-err { color:#e87a7a; }
      #ss-signals .sig-chip { background:#2a2a44; border-radius:8px; padding:1px 7px;
                              font-size:10px; color:#b0b0d0; max-width:220px;
                              overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      #ss-signals .sig-chip.conflict { background:#3a2d10; color:#e8c37a; }
      #ss-suggest { display:flex; gap:8px; align-items:center; flex-wrap:wrap;
                    margin-top:6px; padding-top:6px; border-top:1px solid #2a2a44; }
      #ss-suggest .lbl { color:#7de08a; }
      #ss-suggest .ee-btn { font-size:11px; padding:8px 14px; min-height:40px; }
      .sig-mini { position:absolute; top:2px; left:2px; background:#000000b0;
                  border-radius:6px; padding:0 5px; font-size:9px; color:#b0b0d0; }
      .sig-mini.reject { color:#e87a7a; } .sig-mini.keep { color:#7de08a; }
      .verdict-tag.melded { background:#1d2a3a; color:#7ab8e8; }
      .dupe-more { display:flex; justify-content:center; padding:12px; }
      .dupe-count { text-align:center; font-size:11px; color:#8a8aaa; padding:2px 0 8px; }
      .fam-card.skel { opacity:0.5; pointer-events:none; }
      .skel .fam-strip img { background:#22223a; }
      .rel-links a { color:#7ab8e8; cursor:pointer; text-decoration:underline; font-size:11px; }

      /* ── STACK-SPREAD detail ─────────────────────────────────────── */
      .dupe-detail { display:none; flex-direction:column; height:100%;
                     min-height:0; overflow:hidden; position:relative; }
      .dupe-detail.open { display:flex; }
      /* '.open' on the family list means HIDDEN — renderDetail adds it so the
         grid stops occupying space above the detail. This rule went missing
         once and iPad Safari showed the list instead of the detail
         (2026-10-07z bugfix). Keep it adjacent to the detail rules. */
      .fam-list.open { display:none; }
      /* count line + load-more are list-chrome: hidden whenever the detail
         is open (the .fam-list.open marker), so they can't push the detail
         out of the iPad viewport (2026-10-08n). */
      .fam-list.open ~ .dupe-count { display:none; }
      /* Load more carries an inline display:flex from listing render, so
         the sibling rule needs !important to actually hide it in detail
         (Phase A, 2026-12-11: it pushed the count line below the fold). */
      .fam-list.open ~ .dupe-more { display:none !important; }
      .ss-header { display:flex; gap:10px; align-items:center; flex-wrap:wrap;
                   padding:8px 12px; border-bottom:1px solid #2a2a44; flex-shrink:0;
                   font-size:12px; color:#8a8aaa; }
      .ss-header .fam-id { color:#d4d4e0; }
      .ss-dots { display:flex; gap:3px; align-items:center; flex-wrap:wrap; }
      .ss-dot { width:11px; height:11px; border-radius:50%; background:#33334d;
                border:1px solid #44445f; }
      .ss-dot.pick { background:#2f8a4f; border-color:#4fbf74; }
      .ss-dot.reject { background:#8a2f2f; border-color:#bf4f4f; }
      .ss-dot.meld { background:#2f5a8a; border-color:#4f8abf; }
      .ss-dot.defer { background:#8a7a2f; border-color:#bfa84f; }
      .ss-dot.odds { background:#4a3a6c; border-color:#8a6fcf; }
      .ss-badge { border-radius:8px; padding:2px 9px; font-size:10px; font-weight:600; }
      .ss-badge.draft { background:#3a2f1d; color:#e8c37a; }
      .ss-badge.committed { background:#1d3a25; color:#7de08a; }
      .ss-badge.saved { background:#1d3a25; color:#7de08a; }
      .ss-badge.save-fail { background:#3a1d1d; color:#e87a7a; }
      .ss-progress { font-weight:600; color:#b8b8d0; }
      .ss-fan { flex:0 0 130px; min-height:0; display:flex; gap:6px; padding:8px 12px;
                overflow-x:auto; overflow-y:auto; touch-action:pan-x pan-y; }
      .ss-fan-card { flex:0 0 92px; width:92px; height:112px; background:#161628;
                     border:1px solid #3a3a55; border-radius:8px; overflow:hidden;
                     cursor:pointer; position:relative; }
      .ss-fan-card img { width:100%; height:86px; object-fit:cover; background:#0f0f1a;
                         display:block; pointer-events:none; }
      .ss-fan-card .nm { font-size:9px; color:#8a8aaa; padding:2px 4px;
                         white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .ss-fan-card.champion-shadow { display:none; } /* champion never in fan */
      .ss-stage { flex:1; min-height:0; display:flex; align-items:center;
                  justify-content:center; gap:16px; padding:8px 12px; }
      .ss-champ { position:relative; height:100%; max-height:52vh; aspect-ratio:1;
                  max-width:min(52vh, 100%); background:#0f0f1a; border:2px solid #5b4a8a;
                  border-radius:12px; overflow:hidden; touch-action:none;
                  cursor:grab; user-select:none; -webkit-user-select:none; }
      .ss-champ img { width:100%; height:100%; object-fit:contain; display:block;
                      pointer-events:none; }
      .ss-champ .nm { position:absolute; left:0; right:0; bottom:0; font-size:10px;
                      color:#d4d4e0; background:rgba(15,15,26,0.85); padding:4px 8px;
                      pointer-events:none; white-space:nowrap; overflow:hidden;
                      text-overflow:ellipsis; }
      .ss-champ-tools { position:absolute; top:6px; right:6px; display:flex; gap:6px; }
      .ss-tool { min-width:44px; min-height:44px; border-radius:10px; border:1px solid #4a4a6c;
                 background:rgba(29,29,51,0.92); color:#d4d4e0; font-size:18px;
                 cursor:pointer; touch-action:manipulation; }
      .ss-side { display:flex; flex-direction:column; gap:10px; flex-shrink:0; }
      .ss-side .ee-btn { min-height:44px; min-width:44px; }
      .ss-reject { background:#3a1d1d; border-color:#6a2f2f; color:#e87a7a; font-size:15px; }
      .ss-reject:hover:not(:disabled) { background:#5a2a2a; }
      .ss-defer { background:#332c1a; border-color:#4a4a6c; color:#d4d4e0; font-size:15px; }
      .ss-defer:hover:not(:disabled) { background:#4a4230; }
      .ss-defer:disabled { opacity:.45; }
      .ss-odds { background:#262038; border-color:#4a3a6c; color:#b9a8e8; font-size:15px; }
      .ss-odds:hover:not(:disabled) { background:#382e52; }
      .ss-odds:disabled { opacity:.45; }
      .ss-gesture-hint { font-size:10px; color:#5a5a7a; text-align:center; max-width:150px; }
      .ss-discard { flex:0 0 78px; display:flex; gap:6px; padding:6px 12px;
                    overflow-x:auto; align-items:center; flex-shrink:0;
                    border-top:1px solid #22223a; }
      .ss-discard .lbl { font-size:10px; color:#5a5a7a; flex-shrink:0; }
      .ss-dead { flex:0 0 60px; width:60px; height:60px; border-radius:8px; background:#191926;
                 border:1px solid #4a2f2f; cursor:pointer; position:relative;
                 background-image:repeating-linear-gradient(45deg,transparent,transparent 6px,rgba(138,47,47,0.12) 6px,rgba(138,47,47,0.12) 12px); }
      .ss-dead img { width:100%; height:100%; object-fit:cover; opacity:0.18; filter:grayscale(1); }
      .ss-strip { flex:0 0 84px; display:flex; gap:6px; padding:8px 12px; overflow-x:auto;
                  align-items:center; flex-shrink:0; border-top:1px solid #2a2a44;
                  background:#12121f; touch-action:pan-x; }
      .ss-strip .lbl { font-size:10px; color:#5a5a7a; flex-shrink:0; }
      .ss-pick-chip { flex:0 0 64px; width:64px; height:64px; border-radius:8px; overflow:hidden;
                      position:relative; cursor:grab; border:2px solid #2f8a4f;
                      touch-action:none; background:#0f0f1a; }
      .ss-pick-chip img { width:100%; height:100%; object-fit:cover; pointer-events:none; }
      .ss-pick-chip .ord { position:absolute; top:2px; left:2px; background:#2f8a4f;
                           color:#fff; font-size:10px; font-weight:700; border-radius:6px;
                           padding:0 5px; pointer-events:none; }
      .ss-meld-chip { flex:0 0 auto; height:64px; display:flex; align-items:center; gap:4px;
                      border:2px solid #2f5a8a; border-radius:8px; padding:4px 8px;
                      background:#101a26; cursor:pointer; }
      .ss-meld-chip img { width:48px; height:48px; object-fit:cover; border-radius:4px; }
      .ss-empty-note { font-size:11px; color:#5a5a7a; }
      .ss-bottom { display:flex; gap:8px; padding:8px 12px; border-top:1px solid #2a2a44;
                   background:#12121f; flex-shrink:0; flex-wrap:wrap; align-items:center; }
      .ss-bottom .danger { background:#3a1d1d; border-color:#6a2f2f; color:#e87a7a; }
      .ss-bottom .danger:hover:not(:disabled) { background:#5a2a2a; }
      .dupe-note { flex:1; min-width:160px; background:#0f0f1a; color:#d4d4e0;
                   border:1px solid #2a2a44; border-radius:4px; padding:5px 8px; font-size:12px; }
      /* iPad thumb-reach (2026-10-08p): bottom-bar controls ≥44px tall */
      .dupe-bottom .ee-btn { min-height:44px; }
      .back { margin-right:auto; }
      .ss-menu { position:absolute; z-index:30; background:#1d1d33; border:1px solid #4a4a6c;
                 border-radius:10px; padding:6px; display:flex; flex-direction:column;
                 gap:4px; min-width:230px; box-shadow:0 8px 30px rgba(0,0,0,0.6); }
      .ss-menu .ee-btn { min-height:44px; text-align:left; }
      .ss-overlay { position:absolute; inset:0; z-index:40; background:#0c0c16;
                    display:flex; flex-direction:column; }
      /* Bug 5 (2026-11-24): the zoom overlay takes every touch gesture
         itself — a pinch starting anywhere inside it (top bar, tools,
         nav zones) must never reach the browser's page pinch-zoom, which
         shrinks the whole layout to thumbnail scale. The zoom overlay has
         no scrollable content, so touch-action:none is safe here; the
         survey/sift overlays keep their own behavior. The stage image
         gets its own contained pinch instead (see openZoom). */
      #ss-zoom { touch-action:none; }
      .ss-ov-top { display:flex; gap:8px; align-items:center; padding:8px 12px;
                   border-bottom:1px solid #2a2a44; flex-shrink:0; font-size:12px;
                   color:#8a8aaa; flex-wrap:wrap; }
      .ss-survey-grid { flex:1; overflow:auto; padding:10px; display:grid;
                        grid-template-columns:repeat(auto-fill,minmax(120px,1fr));
                        gap:8px; align-content:start; }
      .ss-cell { background:#161628; border:2px solid #2a2a44; border-radius:8px;
                 overflow:hidden; cursor:pointer; position:relative; }
      .ss-cell.pick { border-color:#2f8a4f; }
      .ss-cell.reject { border-color:#8a2f2f; }
      .ss-cell.odds { border-color:#4a3a6c; }
      .ss-cell.meld { border-color:#2f5a8a; }
      .ss-cell.meldsel { border-color:#4f8abf; box-shadow:0 0 0 2px #4f8abf, 0 0 10px rgba(79,138,191,0.6); }
      .ss-cell.meldsel::after { content:'⑂'; position:absolute; top:4px; left:4px;
        background:#2f5a8a; color:#fff; font-size:10px; font-weight:700;
        padding:1px 6px; border-radius:6px; }
      .ss-meld-bar { display:flex; gap:10px; align-items:center; padding:8px 12px;
        border-top:1px solid #2a2a44; background:#1d2438; }
      .ss-meld-bar .ee-btn { min-height:40px; }
      .ss-meld-result { display:flex; flex-direction:column; align-items:center; gap:6px; }
      .ss-meld-result img { max-width:320px; max-height:320px; object-fit:contain;
        border:2px solid #2f5a8a; border-radius:8px; background:#0f0f1a; }
      .ss-meld-result .tag { background:#1d2a3a; color:#7ab8e8; font-size:11px;
        font-weight:700; padding:2px 10px; border-radius:8px; letter-spacing:0.5px; }
      .ss-cell img { width:100%; height:110px; object-fit:cover; background:#0f0f1a; display:block; }
      .ss-cell .nm { font-size:9px; color:#8a8aaa; padding:2px 4px; white-space:nowrap;
                     overflow:hidden; text-overflow:ellipsis; }
      /* Phase A containment (2026-12-11): clip the stage like the
         Gallery/Library stages do, and give the stage images a definite
         box — a pinch-scaled image must crop at the stage edge, never
         paint over the top bar / count line or bury Reset. */
      .ss-focus { flex:1; min-height:0; display:flex; align-items:center;
                  justify-content:center; position:relative; touch-action:none;
                  overflow:hidden; }
      .ss-focus > img { width:100%; height:100%; min-width:0; min-height:0;
                        object-fit:contain; pointer-events:none; }
      .ss-focus .dots { position:absolute; bottom:10px; left:50%; transform:translateX(-50%);
                        display:flex; gap:4px; z-index:6; }
      #ss-zoom-pos { flex:1 1 auto; min-width:0; overflow:hidden;
                     text-overflow:ellipsis; white-space:nowrap; }
      .ss-zoom-reset-chip { position:absolute; left:8px; bottom:8px; z-index:7;
        min-height:44px; border-radius:10px; border:1px solid #4a4a6c;
        background:rgba(29,29,51,0.92); color:#d4d4e0; cursor:pointer;
        touch-action:manipulation; }
      /* zoom view filter (2026-10-08j re-scope) */
      .zoom-mode-btn.active { background:#5b4a8a; border-color:#7a6aaa; color:#fff; }
      .zoom-empty-hint { color:#8a8aaa; font-size:13px; text-align:center;
                         padding:20px; }
      .ss-focus .dots .ss-dot { width:14px; height:14px; }
      .ss-focus-tools { position:absolute; top:8px; right:8px; display:flex; gap:6px;
                        z-index:6; }
      .ss-nav { position:absolute; top:0; bottom:0; width:64px; display:flex; align-items:center;
                justify-content:center; font-size:26px; color:#8a8aaa; cursor:pointer;
                background:transparent; border:none; min-width:44px; min-height:44px;
                z-index:6; }
      .ss-nav.prev { left:0; } .ss-nav.next { right:0; }
      .ss-committed { flex:1; display:flex; flex-direction:column; align-items:center;
                      justify-content:center; gap:12px; padding:20px; }
      .ss-committed .big { font-size:16px; color:#7de08a; }
      .ss-committed .sum { font-size:12px; color:#8a8aaa; }
      .dupe-detail .err { color:#e87a7a; }

      /* ── SIFT view (2026-10-08c) — keep-K-of-N inside the family detail.
         Same draft model as the spread; entry/exit from the spread header. */
      .ss-sift-grid { flex:1; overflow:auto; padding:10px; display:grid;
                      grid-template-columns:repeat(auto-fill,minmax(120px,1fr));
                      gap:8px; align-content:start; }
      .ss-sift-grid .ss-cell { min-height:110px; }
      .ss-cell.keep { border-color:#2f8a4f; box-shadow:0 0 0 2px #2f8a4f; }
      .ss-cell .ord-badge { position:absolute; top:4px; left:4px; background:#2f8a4f;
                            color:#fff; font-size:11px; font-weight:700;
                            border-radius:6px; padding:1px 6px; pointer-events:none; }
      .ss-cell .sift-rej { position:absolute; top:2px; right:2px; min-width:44px;
                           min-height:44px; border-radius:8px; border:1px solid #6a2f2f;
                           background:rgba(58,29,29,0.88); color:#e87a7a; font-size:16px;
                           cursor:pointer; touch-action:manipulation; }
      .ss-cell.reject .sift-rej { background:#8a2f2f; color:#fff; }
      .ss-sift-bar { display:flex; gap:8px; align-items:center; padding:8px 12px;
                     border-top:1px solid #2a2a44; background:#12121f; flex-shrink:0;
                     flex-wrap:wrap; }
      .ss-sift-bar .keep-count { font-size:13px; color:#7de08a; font-weight:600; }
      .ss-sift-bar .ee-btn.sweep { background:#3a1d1d; border-color:#6a2f2f; color:#e87a7a;
                                   min-height:44px; }
      .ss-sift-bar .ee-btn.sweep:hover:not(:disabled) { background:#5a2a2a; }
      .ss-sift-bar .note { font-size:10px; color:#5a5a7a; flex:1; min-width:140px; }

      /* twin loop (2026-10-08m): zoom badges — big CURRENT / PINNED #n
         overlays; the stage border goes amber while the pinned twin shows */
      .ss-zoom-badge { position:absolute; top:8px; left:8px; z-index:5;
        background:rgba(15,15,26,0.85); color:#d4d4e0; font-size:12px;
        font-weight:700; letter-spacing:1px; padding:3px 10px;
        border-radius:8px; pointer-events:none; }
      .ss-zoom-badge.pin { background:rgba(58,42,10,0.9); color:#e8a13a;
        border:1px solid #e8a13a; }
      .ss-focus img { pointer-events:auto; }

      /* ── keyboard shortcuts (desktop-only affordance, 2026-10-08b) ──
         Handlers are keydown-only, so touch behavior is untouched; these
         styles merely hide the affordances on coarse/no-hover devices. */
      .kbd-btn { min-width:34px; min-height:34px; padding:0 8px; font-size:12px;
                 flex-shrink:0; }
      .ghost-chip { display:inline-block; font-size:10px; padding:1px 7px;
        border-radius:8px; margin-left:5px; }
      .ghost-chip.lib { background:rgba(70,140,90,0.25); color:#9fd0ae; }
      .ghost-chip.straggler { background:rgba(140,100,200,0.22); color:#c4aef0; }
      .ghost-chip.proposal { background:rgba(232,161,58,0.2); color:#e8c37a; }
      .seg { display:inline-flex; margin-left:6px; border:1px solid #2a2a44; border-radius:14px; overflow:hidden; }
      .seg-btn { padding:3px 10px; font-size:12px; cursor:pointer; color:#8a8aaa; user-select:none; }
      .seg-btn.active { background:#2a2a44; color:#e8e8f4; }
      .dupe-day { margin:6px 0 10px; }
      .dupe-day > summary { cursor:pointer; padding:4px 8px; font-size:12px; color:#b8b8d0; }
      .ss-proposal { margin:6px 12px 0; padding:8px 10px; background:#2a220f55; border:1px solid #5a4620;
        border-radius:8px; font-size:12px; color:#d4d4e0; flex-shrink:0; }
      .ss-proposal-pair { display:flex; gap:10px; margin:6px 0; }
      .ss-proposal figure { margin:0; flex:1 1 0; min-width:0; text-align:center; }
      .ss-proposal img { max-width:100%; max-height:150px; border-radius:6px; object-fit:contain; }
      .ss-proposal .ph { height:90px; display:flex; align-items:center; justify-content:center; color:#7a7a9a; }
      .ss-proposal figcaption, .ss-proposal-hint { font-size:11px; color:#9a9ab8; overflow:hidden; text-overflow:ellipsis; }
      .kbd-legend { position:absolute; z-index:60; right:12px; top:46px;
                    background:#1d1d33; border:1px solid #4a4a6c; border-radius:10px;
                    padding:10px 14px; font-size:12px; color:#d4d4e0;
                    display:flex; flex-direction:column; gap:4px;
                    box-shadow:0 8px 30px rgba(0,0,0,0.6); }
      .kbd-legend b { color:#e8c37a; margin-right:8px; font-weight:600; }
      .ss-kbd-pos { font-size:10px; color:#7a7a9a; }
      .ss-cell.kbd-focus { border-color:#d4d4e0; outline:2px solid #d4d4e0; }
      [data-kbd]::after { content:''; }
      @media (hover:hover) and (pointer:fine) {
        [data-kbd]::after { content:' (' attr(data-kbd) ')';
                            color:#8a8aaa; font-size:11px; }
      }
      @media (hover:none), (pointer:coarse) {
        .kbd-btn, .kbd-legend { display:none !important; }
      }

      /* ── Review mode (keyboard-first batch review, 2026-12-09) ──
         Desktop-keyboard-only flow: a vertical member stack, g/b/u marks
         on the focused row, commit-and-advance keys. The hint bar and
         review button are gated in JS on a fine-pointer check; the keys
         themselves are keydown-only so touch behavior is untouched. */
      .review-stack { flex:1; overflow:auto; padding:8px 10px; }
      .review-row { display:flex; gap:10px; align-items:center; padding:6px 8px;
        border:1px solid transparent; border-radius:10px; cursor:pointer; }
      .review-row.kbd-focus { border-color:#d4d4e0; background:#1d1d33;
        outline:2px solid #d4d4e0; }
      .review-row img { width:110px; height:110px; object-fit:contain;
        border-radius:8px; background:#0c0c16; flex-shrink:0; }
      .review-row .nm { font-size:11px; color:#8a8aaa; overflow:hidden;
        text-overflow:ellipsis; white-space:nowrap; }
      .review-row .vtag { margin-left:auto; font-size:12px; font-weight:700;
        flex-shrink:0; }
      .review-row .vtag.kept { color:#7de08a; }
      .review-row .vtag.rejected { color:#e87a7a; }
      .review-row .vtag.deferred { color:#e8c37a; }
      .review-row .vtag.odds { color:#b9a8e8; }
      .review-hint { display:flex; flex-wrap:wrap; gap:4px 12px; padding:8px 12px;
        border-top:1px solid #2a2a44; background:#12121f; flex-shrink:0;
        font-size:11px; color:#8a8aaa; }
      .review-hint b { color:#e8c37a; font-weight:600; margin-right:4px; }
      .review-head { display:flex; gap:10px; align-items:center; padding:8px 12px;
        border-bottom:1px solid #2a2a44; font-size:12px; color:#b8b8d0;
        flex-shrink:0; flex-wrap:wrap; }
      .review-head .sess { color:#9fd0ae; font-weight:600; }
      @media (hover:none), (pointer:coarse) {
        .review-hint { display:none !important; }
      }
    </style>
    <div class="dupe-wrap">
      <div class="dupe-top">
        <span class="pill" data-f="unresolved">Unresolved</span>
        <span class="pill" data-f="resolved" title="committed families — browse read-only, or re-open for review">Committed</span>
        <span class="pill" data-f="all">All</span>
        <span class="pill" data-f="straggler" title="import batch — files the original scan never indexed, found by the straggler scan">Stragglers</span>
      <span class="pill" data-f="folder" title="in-gallery incremental folder scans — new files checked against the existing families">Folder scans</span>
        <span class="pill" data-f="proposals" title="membership proposals from the cluster engine — rule on each with Meld / Keep / Reject">Proposals</span>
        <button class="ee-btn" id="dupe-scan-stragglers" title="run the straggler scan in the background — new files not in any family">Scan for stragglers</button>
        <span class="seg" id="dupe-viewseg" title="browse the same queue by family or by date">
          <span class="seg-btn active" data-v="families">Families</span><span class="seg-btn" data-v="dates">Dates</span>
        </span>
        <button class="ee-btn" id="dupe-mass-toggle" aria-pressed="false"
          title="mass-resolve: select whole families on this screen, then submit them all Odd or Approve">☑ Mass resolve</button>
        <span class="seg" id="dupe-tierseg"
          title="filter by strongest tier — each family in exactly one category (exact &gt; near-identical &gt; regional &gt; style; pixel-identical counts as exact). Style = style is the best evidence they belong together"></span>
        <span class="status" id="dupe-status"></span>
      </div>
      <div class="dupe-scroll" id="dupe-scroll">
        <div class="fam-list" id="fam-list"></div>
        <div class="dupe-count" id="dupe-count"></div>
        <div class="dupe-more" id="dupe-more" style="display:none">
          <button class="ee-btn" id="dupe-loadmore">Load more</button>
        </div>
        <div class="dupe-detail" id="dupe-detail"></div>
      </div>
      <div id="dupe-mass-bar" style="display:none">
        <span id="dupe-mass-count">0 selected</span>
        <button class="ee-btn ss-odds" id="dupe-mass-odds">◑ Mark Odd</button>
        <button class="ee-btn primary" id="dupe-mass-approve">✓ Approve</button>
        <button class="ee-btn" id="dupe-mass-clear">Clear selection</button>
        <button class="ee-btn" id="dupe-mass-exit">Exit mode</button>
        <span class="mass-note">click families to select · shift-click for a range</span>
      </div>
      <div class="dupe-bottom" id="dupe-bottom" style="display:none">
        <button class="ee-btn back" id="dupe-back">← Return to families</button>
        <input class="dupe-note" id="dupe-note" placeholder="note (optional)">
        <button class="ee-btn" id="dupe-facecycle" title="send the ACCEPTED members to FaceCycle">→ FaceCycle</button>
        <button class="ee-btn" id="dupe-facecycle-go" title="send the accepted members AND open them together in FaceCycle (default diff bar in place)">⇥ Send-and-go</button>
        <button class="ee-btn primary" id="dupe-commit">Commit &amp; next family ›</button>
      </div>
    </div>`;

    const el = {
      pills: [...panel.querySelectorAll('.dupe-top .pill')],
      status: panel.querySelector('#dupe-status'),
      list: panel.querySelector('#fam-list'),
      count: panel.querySelector('#dupe-count'),
      more: panel.querySelector('#dupe-more'),
      loadmore: panel.querySelector('#dupe-loadmore'),
      detail: panel.querySelector('#dupe-detail'),
      scroll: panel.querySelector('#dupe-scroll'),
      bottom: panel.querySelector('#dupe-bottom'),
      back: panel.querySelector('#dupe-back'),
      note: panel.querySelector('#dupe-note'),
      commit: panel.querySelector('#dupe-commit'),
      facecycle: panel.querySelector('#dupe-facecycle'),
      facecycleGo: panel.querySelector('#dupe-facecycle-go'),
      seg: [...panel.querySelectorAll('#dupe-viewseg .seg-btn')],
      massToggle: panel.querySelector('#dupe-mass-toggle'),
      massBar: panel.querySelector('#dupe-mass-bar'),
      massCount: panel.querySelector('#dupe-mass-count'),
      massOdds: panel.querySelector('#dupe-mass-odds'),
      massApprove: panel.querySelector('#dupe-mass-approve'),
      massClear: panel.querySelector('#dupe-mass-clear'),
      massExit: panel.querySelector('#dupe-mass-exit'),
      tierSeg: panel.querySelector('#dupe-tierseg'),
    };
    let viewMode = 'families';   // 'families' | 'dates' (inc.3: pure regrouping)
    let tierFilter = '';         // strongest-tier category ('' = all tiers)
    // Mass-resolve mode (2026-12-11): listing-level bulk triage. The
    // family is the unit; selection is by family id (grouping-agnostic).
    let massMode = false;
    let massSel = new Set();     // selected family ids
    let massAnchor = null;       // shift-click range anchor (family id)
    let massBusy = false;        // a bulk submit is in flight
    let shownItems = [];         // rows currently listed (re-grouped by Dates)
    let lastListData = null;
    let filter = 'unresolved';
    let cursor = '';
    let exhausted = false;
    let current = null;        // detail family (API shape)
    // Render-generation guard: the last render started wins. A stale async
    // renderList resolving AFTER renderDetail must never close the detail
    // (that was the flicker suspect; also guards tab-activated re-fires).
    let viewSeq = 0;
    // Debug trace: set localStorage.eeDupeDebug='1' to log state transitions
    // (browser→detail→browser) into the status row for iPad field diagnosis.
    const dupeDebug = (() => { try { return localStorage.eeDupeDebug === '1'; } catch (_) { return false; } })();
    function trace(msg) {
      if (!dupeDebug) return;
      const st = panel.querySelector('#dupe-status');
      if (st) st.textContent = `[trace] ${msg}`;
      console.log(`[dupe trace] ${msg}`);
    }
    // ── draft state ──
    let moveIntoFamily = false;   // proposal panel checkbox (2026-12-09)
    // Per-family drafts survive tab switches: switching away no longer
    // wipes an in-progress verdict when a family detail is open.
    const familyDrafts = new Map(); // family_id -> {verdicts, picks, melded}
    let draft = null;          // { verdicts:{path:v}, picks:[path], melded:[a,b]|null }
    let championIdx = 0;       // index into current.members
    let committed = false;
    let commitSummary = null;
    // ── PER-MARK VERDICT PERSISTENCE (Bug 4, 2026-11-24) ──
    // Every mark writes to the ledger immediately. The ledger's
    // latest-wins is WHOLE-ENTRY replacement, so each POST carries the
    // CUMULATIVE draft map (toCommitPayload) — a bare single-member POST
    // would clobber earlier marks. One POST per mark, no coalescing
    // (N marks = N new ledger records); POSTs serialize in order through
    // saveQueue, a failed POST retries, and the queue flushes on
    // visibilitychange (hidden) and beforeunload — but only when a write
    // is actually outstanding, so a clean session adds no extra records.
    // The draft stays the optimistic UI state; the ledger is the source
    // of truth. NOTE: the first non-deferred mark flips the family to
    // "resolved" server-side (_family_state), so a partially-marked
    // family leaves the unresolved queue until re-opened — resume goes
    // through the existing ↺ Re-open flow (prior verdicts re-seed the
    // draft); nothing here changes that.
    let saveState = 'idle';            // idle | saving | saved | failed
    let savePending = 0;               // POSTs queued or in flight
    let saveFailed = false;            // a POST failed and is owed a retry
    let saveQueue = Promise.resolve();
    let saveStamp = '';                // HH:MM:SS of the last saved mark
    function saveStateText() {
      if (saveState === 'saving') return 'saving…';
      if (saveState === 'failed') return '⚠ not saved — retrying';
      if (saveState === 'saved') return `✓ saved${saveStamp ? ' ' + saveStamp : ''}`;
      return 'marks save as you go';
    }
    function updateSaveBadge() {
      // jobbar badge — visible in every view, including the zoom overlay.
      jobbar.querySelectorAll('.badge.dupe-save').forEach(b => b.remove());
      if (!current || committed) return;
      const b = document.createElement('span');
      b.className = `badge dupe-save${saveState === 'failed' ? ' err' : ''}`;
      b.textContent = saveStateText();
      jobbar.appendChild(b);
      // spread header badge (renderSpread rebuilds it; update in place too)
      const hb = el.detail.querySelector('#ss-save-badge');
      if (hb) {
        hb.textContent = saveStateText();
        hb.className = `ss-badge ${saveState === 'failed' ? 'save-fail' : 'saved'}`;
      }
    }
    function persistDraft() {
      if (!current || committed || !draft) return;
      const fid = current.id;
      const payload = toCommitPayload();   // snapshot at mark time
      savePending++;
      saveState = 'saving';
      updateSaveBadge();
      const send = () => api(`/families/${fid}/verdict`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const attempt = (n) => send().catch(e =>
        n < 3 ? new Promise(r => setTimeout(r, 1000 * n)).then(() => attempt(n + 1))
              : Promise.reject(e));
      saveQueue = saveQueue.then(() => attempt(1)).then(
        (data) => {
          savePending--;
          saveFailed = false;
          saveState = savePending ? 'saving' : 'saved';
          saveStamp = new Date().toTimeString().slice(0, 8);
          listDirty = true;   // the family may have left the unresolved queue
          updateSaveBadge();
          // Proposal-flow feedback (2026-12-09): the verdict response reports
          // what the proposal ruling did — merged family + file disposition,
          // separate materialization, or a distinct failure line.
          const ptext = proposalResultText(data && data.proposal);
          if (ptext) job(ptext, data.proposal.success ? 'ok' : 'err');
        },
        (e) => {
          savePending--;
          saveFailed = true;
          saveState = 'failed';
          updateSaveBadge();
          job(`mark not saved (${e.message}) — will retry on the next mark`, 'err');
          trace(`persistDraft failed: ${e.message}`);
        });
    }
    function flushSaves(forClose) {
      // Best-effort flush for a mark made just before the tab hides or
      // closes. Only when a write is actually outstanding — a clean
      // session adds no ledger record.
      if (!current || committed || !draft) return;
      if (!savePending && !saveFailed) return;
      if (!Object.keys(draft.verdicts).length) return;
      // The race (2026-11-24): the beacon fires OUTSIDE the save queue,
      // so a mark made while an earlier POST is in flight can lose to it
      // — the beacon's newer payload lands first, then the in-flight
      // older POST lands after and wins latest-wins, dropping the newest
      // mark. On HIDE the page lives on, so the queue owns delivery: a
      // queued POST carries the latest cumulative payload, and the
      // beacon is skipped while a send is in flight or queued. On CLOSE
      // the page is dying — the queued POST would die with it and the
      // in-flight fetch is cancelled by unload — so the beacon still
      // fires: it is the last write and the only one that can win.
      if (!forClose && savePending) return;
      const url = `/api/dupe/families/${current.id}/verdict`;
      const body = JSON.stringify(toCommitPayload());
      try {
        if (navigator.sendBeacon) {
          navigator.sendBeacon(url, new Blob([body], { type: 'application/json' }));
        } else {
          fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                       body, keepalive: true }).catch(() => {});
        }
        saveFailed = false;
      } catch (_) { /* best-effort only */ }
    }
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) flushSaves(false);
    });
    window.addEventListener('beforeunload', () => flushSaves(true));
    // ── FACECYCLE SEND (2026-12-09 stopgap ahead of step 3) ── per-family
    // button in the bottom bar: tags the ACCEPTED members (kept/melded
    // draft verdicts) with the FaceCycle work tag through the batch
    // work-tags endpoint, so the family stays together when FaceCycle
    // handles it later. Unruled members are left behind. Clicking an
    // applied button removes the tag from the accepted members (toggle).
    // Tag state is cached per family id and re-derived on every spread
    // render — no fetch per mark.
    let fcTags = new Map();   // path -> tagged(bool), members of current family
    let fcFamily = null;      // family id the cache belongs to
    function facecycleState() {
      // accepted verdicts take priority; the meld multi-select is the
      // fallback source (2026-12-09) so a selection alone enables the send.
      // A tag cache from another family proves nothing — treated as untagged
      // until refreshFacecycle lands (2026-12-10 stale-guard).
      const tagged = (fcFamily === (current && current.id))
        ? [...fcTags.keys()].filter(p => fcTags.get(p)) : [];
      return facecycleButtonState(current.members, draft ? draft.verdicts : {},
        tagged, [...meldSel]);
    }
    function facecycleTitle(st) {
      return st.applied
        ? (st.selected ? `the ${st.selected} selected images carry the FaceCycle tag — click to remove it`
                       : 'accepted members carry the FaceCycle tag — click to remove it from them')
        : (st.disabled ? 'no accepted members — keep (A) or meld members first'
                       : (st.selected
                          ? `tag the ${st.selected} SELECTED images for FaceCycle`
                          : 'tag the ACCEPTED members for FaceCycle (rejected/unruled members stay untagged)'));
    }
    function paintZoomFacecycle(st) {
      // zoom mirror (2026-12-10): the zoom countLine carries its own copy
      // of the send button; both paint from the same facecycleState().
      const zb = el.detail && el.detail.querySelector('#ss-zoom-facecycle');
      if (!zb) return;
      if (!current || committed) { zb.style.display = 'none'; return; }
      zb.style.display = '';
      zb.textContent = st.label;
      zb.disabled = st.disabled;
      zb.title = facecycleTitle(st);
    }
    function paintGoFacecycle(st) {
      // send-and-go mirror (2026-12-10): same shared state, visible LABEL
      // (tablet has no hover) — the go variant additionally navigates.
      if (!el.facecycleGo) return;
      if (!current || committed) { el.facecycleGo.style.display = 'none'; return; }
      el.facecycleGo.style.display = '';
      el.facecycleGo.textContent = `⇥ ${st.label}`;
      el.facecycleGo.disabled = st.disabled;
      el.facecycleGo.title = facecycleTitle(st) + ' — then opens them together in FaceCycle';
    }
    function updateFacecycleBtn() {
      if (!el.facecycle) return;
      if (!current || committed) { el.facecycle.style.display = 'none'; return; }
      el.facecycle.style.display = '';
      const st = facecycleState();
      el.facecycle.textContent = st.label;
      el.facecycle.disabled = st.disabled;
      el.facecycle.title = facecycleTitle(st);
      paintZoomFacecycle(st);
      paintGoFacecycle(st);
    }
    // Committed-view indicator (2026-12-10): the send button hides on
    // commit — the committed screen still says whether the members carry
    // the FaceCycle tag (read-only; untagged renders visually distinct).
    function paintCommittedFacecycle() {
      const n = el.detail && el.detail.querySelector('#ss-committed-fc');
      if (!n || !current || !draft) return;
      const tagged = (fcFamily === current.id)
        ? [...fcTags.keys()].filter(p => fcTags.get(p)) : [];
      const s = facecycleTagSummary(current.members, draft.verdicts, tagged);
      n.textContent = `→ FaceCycle: ${s.label}`;
      n.classList.toggle('untagged', !s.tagged);
      n.classList.toggle('tagged', !!s.tagged);
    }
    function refreshFacecycle() {
      // committed allowed (2026-12-10): the tag fetch is read-only and the
      // committed view reports tag state from it.
      if (!current) return;
      const fid = current.id;
      const paths = current.members.map(m => m.path);
      fcFamily = fid;
      tagsApi('/batch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths }),
      }).then(d => {
        if (!current || current.id !== fid) return;
        fcTags = new Map(d.results.map(r => [r.path, r.tags.includes(FACECYCLE_TAG)]));
        updateFacecycleBtn();
        paintCommittedFacecycle();
      }).catch(() => {});   // tags are advisory chrome — never block the review
    }
    function sendFacecycle(go = false) {
      if (!current || committed) return;
      // selection is the fallback source (2026-12-09): accepted verdicts
      // win when present; otherwise the current multi-select gets sent.
      const acc = acceptedMemberPaths(current.members, draft.verdicts);
      const fromSel = !acc.length;
      const paths = fromSel ? [...meldSel] : acc;
      if (!paths.length) { job('no accepted members — keep or meld first', 'err'); return; }
      const cachedTags = (fcFamily === current.id)
        ? [...fcTags.keys()].filter(p => fcTags.get(p)) : [];
      const on = !(fromSel
        ? facecycleButtonState(current.members, draft.verdicts, cachedTags, paths).applied
        : facecycleButtonState(current.members, draft.verdicts, cachedTags).applied);
      tagsApi('/batch-tag', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths, tag: FACECYCLE_TAG, on }),
      }).then(d => {
        d.results.forEach(r => fcTags.set(r.path, r.tags.includes(FACECYCLE_TAG)));
        fcFamily = current.id;
        updateFacecycleBtn();
        paintCommittedFacecycle();
        job(on ? (fromSel ? `${paths.length} selected files → FaceCycle`
                          : `${paths.length} accepted files → FaceCycle`)
               : (fromSel ? `${paths.length} selected files — FaceCycle tag removed`
                          : `${paths.length} accepted files — FaceCycle tag removed`), 'ok');
        if (d.failed && d.failed.length)
          job(`could not tag: ${d.failed.join(', ')}`, 'err');
        // Send-and-go (2026-12-10): on a fresh tag (never on the untag
        // toggle), hand the SAME set to FaceCycle through the survey-meld
        // handoff path — doMeldHandoff's exact event shape: activate the
        // tab first (the handoff listener ignores inactive panels), then
        // the multi-image payload with meld context so the default diff
        // bar (Save back / Cancel / Pre-seed Δ) is in place on arrival.
        if (go && on) {
          const familyId = current.id;
          window.dispatchEvent(new CustomEvent('ellieedit:activate',
            { detail: { name: 'facecycle' } }));
          window.dispatchEvent(new CustomEvent('ellieedit:facecycle-handoff', {
            detail: {
              urls: paths.map(p => `/api/dupe/file?path=${encodeURIComponent(p)}`),
              names: paths.map(p => {
                const m = current.members.find(mm => mm.path === p);
                return (m && m.name) || p.split('/').pop();
              }),
              meld: { family: familyId, members: paths },
              provenance: { kind: 'dupe', family: familyId, paths },
            },
          }));
        }
      }).catch(e => job(`facecycle send failed: ${e.message}`, 'err'));
    }
    el.facecycle.addEventListener('click', () => sendFacecycle(false));
    if (el.facecycleGo) el.facecycleGo.addEventListener('click', () => sendFacecycle(true));
    // Single choke point for draft verdict mutations: mutate the draft
    // (optimistic UI) and persist the cumulative map immediately.
    // verdict null = un-mark. Keeps draft.picks in sync for kept marks.
    function setVerdict(path, verdict) {
      if (!draft) return;
      if (verdict) {
        draft.verdicts[path] = verdict;
        if (verdict === 'kept' && !draft.picks.includes(path)) draft.picks.push(path);
        if (verdict !== 'kept') draft.picks = draft.picks.filter(p => p !== path);
      } else {
        delete draft.verdicts[path];
        draft.picks = draft.picks.filter(p => p !== path);
      }
      persistDraft();
      // FaceCycle button re-sync (2026-12-10): every verdict mutation can
      // flip the accepted-set — the send button must re-evaluate with it,
      // not only on family entry.
      updateFacecycleBtn();
      // Family-level auto-commit REVERTED (2026-12-10, Alexander): a mark
      // completing the family must NOT commit it — Enter/C (commit-and-
      // advance) stays the deliberate gate so there's a moment to correct
      // anything before finalizing. The retired auto-commit is gone.
    }
    let surveyFocus = 0;       // keyboard-highlighted cell index in survey grid
    // signal-conflict surfacing (2026-10-08d)
    let signals = null;        // /families/{id}/signals payload for current
    let sigSuggestion = null;  // shown suggestion (for once-only override log)
    let sigDismissed = false;  // suggestion dismissed this detail visit
    let meldMode = false;      // survey multi-select for the FaceCycle meld
    let meldSel = new Set();   // member paths chosen as merge candidates
    let sigShownLogged = false;
    // TWIN-CLEARING LOOP (2026-10-08m): twin map for the current family
    // (path -> {twin, kind, dist}), rebuilt per detail render on the
    // similarity-ordered members.
    let twinMap = new Map();
    // families deferred this session — skipped by Commit & next (step 4)
    const deferredFamilies = new Set();

    // ── REVIEW MODE (keyboard-first batch review, 2026-12-09) ──────────
    // r toggles; g/b/u mark the focused member, j/k/arrows move focus,
    // Enter/c commit-and-advance, d defer-rest-and-skip, D defer the
    // focused member, Esc exits.
    // Desktop-keyboard-only: all handling is keydown; the hint bar and
    // the Review button render only on fine-pointer devices (touch keeps
    // the existing tap/swipe flow untouched). Session counters live in
    // this tab closure, so they survive family-to-family navigation.
    let reviewMode = false;
    let reviewFocus = 0;
    let sessionResolved = 0;   // families committed this session
    const sessionSeen = new Set();  // distinct families opened this session
    const finePointer = (() => {
      try { return window.matchMedia('(hover: hover) and (pointer: fine)').matches; }
      catch (_) { return false; }
    })();

    function toggleReviewMode() {
      if (!current || committed || !el.detail.classList.contains('open')) return;
      reviewMode = !reviewMode;
      if (reviewMode) {
        const firstOpen = current.members.findIndex(m => !draft.verdicts[m.path]);
        reviewFocus = firstOpen < 0 ? 0 : firstOpen;
        renderReviewMode();
      } else {
        renderSpread();
      }
    }

    function exitReviewMode() { reviewMode = false; renderSpread(); }

    function reviewMark(action) {
      const m = current.members[reviewFocus];
      if (!m) return;
      if (action === 'unmark' && verdictOf(m)) {
        setVerdict(m.path, null);           // un-mark stays on the row
      } else if (action === 'unmark') {
        setVerdict(m.path, 'deferred');
        reviewFocus = nextReviewFocus(current.members, draft.verdicts, reviewFocus);
      } else if (action === 'defer') {
        if (!verdictOf(m)) {
          setVerdict(m.path, 'deferred');
          reviewFocus = nextReviewFocus(current.members, draft.verdicts, reviewFocus);
        }
      } else if (action === 'odds') {
        const v = verdictOf(m);
        if (v === 'odds') {
          setVerdict(m.path, null);   // un-odds stays on the row
        } else if (!v) {
          setVerdict(m.path, 'odds');
          reviewFocus = nextReviewFocus(current.members, draft.verdicts, reviewFocus);
        }
      } else if (!verdictOf(m)) {
        sigLogOverride(m.path, action === 'keep' ? 'kept' : 'rejected');
        setVerdict(m.path, action === 'keep' ? 'kept' : 'rejected');
        reviewFocus = nextReviewFocus(current.members, draft.verdicts, reviewFocus);
      }
      renderReviewMode();
    }

    function reviewDeferSkip() {
      for (const m of unhandled()) draft.verdicts[m.path] = 'deferred';
      persistDraft();
      commitAndNext();
    }

    function renderReviewMode() {
      if (!current || committed || !reviewMode) return;
      closeMenu();
      el.detail.innerHTML = '';
      const head = document.createElement('div');
      head.className = 'review-head';
      const pk = picks().length, rj = rejectedMembers().length;
      const df = current.members.filter(m => verdictOf(m) === 'deferred').length;
      const od = current.members.filter(m => verdictOf(m) === 'odds').length;
      head.innerHTML =
        `<span class="fam-id">${current.id}</span>` +
        `<span>${current.members.length} members</span>` +
        `<span class="verdict-tag kept">${pk} picked</span>` +
        `<span class="verdict-tag rejected">${rj} rejected</span>` +
        `<span>${df} deferred</span>` +
        (od ? `<span>${od} odds</span>` : '') +
        `<span class="sess">${reviewProgressText(sessionResolved, sessionSeen.size)}</span>`;
      el.detail.appendChild(head);

      const stack = document.createElement('div');
      stack.className = 'review-stack';
      current.members.forEach((m, i) => {
        const row = document.createElement('div');
        row.className = `review-row${i === reviewFocus ? ' kbd-focus' : ''}`;
        const img = document.createElement('img');
        img.loading = 'lazy';
        setImg(img, m);
        const nm = document.createElement('div');
        nm.className = 'nm';
        nm.textContent = m.name;
        const v = verdictOf(m);
        const tag = document.createElement('span');
        tag.className = `vtag ${v ? DRAFT_CLASSES[v] : ''}`;
        tag.textContent = v ? `# ${i + 1} · ${v}` : `# ${i + 1}`;
        row.append(img, nm, tag);
        row.addEventListener('click', () => {
          reviewFocus = i;
          renderReviewMode();
        });
        stack.appendChild(row);
      });
      stack.querySelectorAll('.review-row')[reviewFocus]
        ?.scrollIntoView({ block: 'nearest' });
      el.detail.appendChild(stack);

      const hint = document.createElement('div');
      hint.className = 'review-hint';
      REVIEW_KEYMAP.forEach(([k, v]) => {
        const s = document.createElement('span');
        s.innerHTML = `<b>${k}</b>${v}`;
        hint.appendChild(s);
      });
      el.detail.appendChild(hint);
      updateSaveBadge();
    }

    function handleReviewKey(e) {
      const k = e.key;   // raw: d vs D stay DISTINCT actions here (defer-skip vs defer-member); reviewAction owns the case table
      if (k === 'Escape') { exitReviewMode(); e.preventDefault(); return; }
      const act = reviewAction(k);
      if (!act) return;
      e.preventDefault();
      if (act === 'keep' || act === 'reject' || act === 'unmark') reviewMark(act);
      else if (act === 'defer-member') reviewMark('defer');
      else if (act === 'odds-member') reviewMark('odds');
      else if (act === 'next') { reviewFocus = reviewStep(current.members, reviewFocus, 1); renderReviewMode(); }
      else if (act === 'prev') { reviewFocus = reviewStep(current.members, reviewFocus, -1); renderReviewMode(); }
      else if (act === 'commit') commitAndNext();
      else if (act === 'defer-skip') reviewDeferSkip();
    }
    // LIST CACHE (2026-10-08n): rendered listing payloads held in memory,
    // keyed by the index:ledger mtime key the server exposes on /status and
    // /families. Returning from a family (or re-activating the tab) with an
    // unchanged key re-renders from this cache — zero fetches. A commit
    // sets listDirty so the next render refetches for real.
    let listKey = null;                 // last server key seen
    let listDirty = false;              // a commit landed → refetch next time
    let detailPending = false;          // a renderDetail is in flight
    // keyed by listCacheKey(filter, tier, judgeable) — scopes must not
    // cross-contaminate (2026-12-11 tier filter + mass-view judgeable)
    const listCache = new Map();        // scope -> {items, next_cursor, counts, total, matched, tier_counts}
    function familiesUrl(cursor) {
      const q = listQuery(filter, { tier: tierFilter, judgeable: massMode });
      return `/families?state=${q.state}&source=${q.source}` +
        `&proposals=${q.proposals || 0}&tier=${q.tier || ''}` +
        `&judgeable=${q.judgeable || 0}` +
        `&cursor=${encodeURIComponent(cursor || '')}`;
    }
    function cacheScope() {
      return listCacheKey(filter, tierFilter, massMode);
    }

    function job(text, cls = '') {
      jobbar.querySelectorAll('.badge.dupe').forEach(b => b.remove());
      if (text) {
        const b = document.createElement('span');
        b.className = `badge dupe ${cls}`;
        b.textContent = text;
        jobbar.appendChild(b);
      }
    }

    // ── MASS-RESOLVE MODE (2026-12-11) ────────────────────────────────
    // Listing-level bulk triage: click-click-click whole families on the
    // overview, one submit as all Odd (dissolve) or Approve (affirm).
    // Guardrails: only unresolved, non-proposal families are selectable;
    // the mode itself is disabled in Committed and Proposals views
    // (proposal ruling has different semantics). Submit always confirms
    // with a count — Odds-ruled images never re-pool, so no silent bulk.
    function massFilterEligible() {
      return filter !== 'resolved' && filter !== 'proposals';
    }
    function massEligible(f) {
      return massMode && f.state === 'unresolved' && !f.proposed_merge;
    }
    function paintMass() {
      el.massToggle.disabled = !massFilterEligible() || !!current;
      el.massToggle.classList.toggle('active', massMode);
      el.massToggle.setAttribute('aria-pressed', massMode ? 'true' : 'false');
      el.massBar.style.display = massMode && !current ? 'flex' : 'none';
      el.massCount.textContent = `${massSel.size} selected`;
      const dis = !massSel.size || massBusy;
      el.massOdds.disabled = dis;
      el.massApprove.disabled = dis;
      el.massClear.disabled = dis;
    }
    function paintMassSelection() {
      el.list.querySelectorAll('.fam-card[data-fid]').forEach(card => {
        card.classList.toggle('mass-selected', massSel.has(card.dataset.fid));
      });
    }
    function setMassMode(on) {
      if (on && !massFilterEligible()) return;
      massMode = on;
      if (!on) { massSel.clear(); massAnchor = null; }
      // Mass view is server-scoped (judgeable=1: ineligible families —
      // proposals, resolved — are not rendered at all, Alexander
      // 2026-12-11), so entering/exiting refetches; the composite
      // list cache makes re-entry instant when nothing changed.
      if (!current) renderList();
      paintMass();
    }
    function toggleMassCard(f, e) {
      if (!massEligible(f)) return;
      const target = !massSel.has(f.id);
      if (e.shiftKey && massAnchor && massAnchor !== f.id) {
        // range in VISUAL order (Dates regroups the same rows)
        const visual = viewMode === 'dates'
          ? groupByDate(shownItems).flatMap(g => g.items)
          : shownItems;
        const a = visual.findIndex(x => x.id === massAnchor);
        const b = visual.findIndex(x => x.id === f.id);
        if (a >= 0 && b >= 0) {
          for (const x of visual.slice(Math.min(a, b), Math.max(a, b) + 1)) {
            if (!massEligible(x)) continue;
            if (target) massSel.add(x.id); else massSel.delete(x.id);
          }
        } else if (target) massSel.add(f.id); else massSel.delete(f.id);
      } else if (target) massSel.add(f.id);
      else massSel.delete(f.id);
      massAnchor = f.id;
      paintMassSelection();
      paintMass();
    }
    async function submitMass(verdict) {
      if (!massMode || massBusy || !massSel.size || current) return;
      const ids = [...massSel];
      if (ids.length > 200) {
        job(`mass-resolve: ${ids.length} selected — max 200 per submit`, 'err');
        return;
      }
      const noun = ids.length === 1 ? 'family' : 'families';
      const label = verdict === 'odds'
        ? `Mark ${ids.length} ${noun} Odd?`
        : `Approve ${ids.length} ${noun}?`;
      const warn = verdict === 'odds'
        ? '\n\nOdds-ruled images never re-pool in future scans.' : '';
      if (!confirm(label + warn)) return;
      massBusy = true;
      paintMass();
      try {
        const data = await api('/bulk-resolve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ family_ids: ids, verdict }),
        });
        const failed = data.failed || [];
        // stay in mode for the next batch; failures stay selected
        massSel = new Set(failed.map(x => x.id));
        massAnchor = null;
        listDirty = true;
        const msg = failed.length
          ? [`mass-resolve: ${data.resolved.length} resolved · ` +
             `${failed.length} failed — ` +
             failed.map(x => `${x.id} (${x.reason})`).join(', '), 'err']
          : [`mass-resolve: ${data.resolved.length} ${noun} ` +
             `${verdict === 'odds' ? 'marked Odd' : 'approved'}`, 'ok'];
        await renderList();
        job(msg[0], msg[1]);   // after renderList, which clears the job line
      } catch (err) {
        job(`mass-resolve failed: ${err.message} — selection kept`, 'err');
      } finally {
        massBusy = false;
        paintMass();
      }
    }
    el.massToggle.addEventListener('click', () => setMassMode(!massMode));
    el.massExit.addEventListener('click', () => setMassMode(false));
    // Tier filter chips (2026-12-11): strongest-tier partition, counts
    // from the payload's tier_counts. A tier change replaces the
    // visible set, so it clears the mass selection like a pill change.
    const tierChips = TIER_CHIPS.map(chip => {
      const b = document.createElement('span');
      b.className = 'seg-btn' + (chip.tier === tierFilter ? ' active' : '');
      b.dataset.tier = chip.tier;
      b.textContent = chip.label;
      b.addEventListener('click', () => {
        if (tierFilter === chip.tier) return;
        tierFilter = chip.tier;
        massSel.clear(); massAnchor = null;
        paintTierChips(lastListData);
        paintMass();
        renderList();
      });
      el.tierSeg.appendChild(b);
      return { chip, el: b };
    });
    function paintTierChips(data) {
      for (const { chip, el: b } of tierChips) {
        b.classList.toggle('active', chip.tier === tierFilter);
        b.textContent = tierChipLabel(chip, data && data.tier_counts);
      }
    }
    el.massClear.addEventListener('click', () => {
      massSel.clear(); massAnchor = null;
      paintMassSelection(); paintMass();
    });
    el.massOdds.addEventListener('click', () => submitMass('odds'));
    el.massApprove.addEventListener('click', () => submitMass('approve'));

    // ─────────────────────────────── family browser (unchanged, praised) ──
    el.pills.forEach(p => p.addEventListener('click', () => {
      filter = p.dataset.f;
      // a filter change replaces the visible set: drop the selection;
      // Committed/Proposals cannot run the mode at all
      massSel.clear(); massAnchor = null;
      if (!massFilterEligible()) massMode = false;
      paintMass();
      renderList();
    }));
    // Gallery queued a folder scan and finished: open its families here.
    window.addEventListener('ellieedit:dupe-folder-review', () => {
      filter = 'folder';
      tierFilter = '';   // land on the scan results unfiltered by tier
      listDirty = true;
      renderList();
    });
    el.loadmore.addEventListener('click', () => renderList(cursor));
    el.seg.forEach(b => b.addEventListener('click', () => {
      if (viewMode === b.dataset.v) return;
      viewMode = b.dataset.v;
      el.seg.forEach(x => x.classList.toggle('active', x.dataset.v === viewMode));
      if (lastListData && !current) renderCards(shownItems.slice(), lastListData, false);
    }));

    // Straggler scan progress (2026-10-09g): one status poll on mount, then
    // every 5s while a scan runs. Shows in the job bar either way — inline
    // scans surface here too, background ones keep the line alive.
    let scanPollTimer = null;
    async function pollStragglerScan() {
      try {
        const s = await api('/scan-stragglers/status');
        const text = stragglerProgressText(s);
        jobbar.querySelectorAll('.badge.dupe-scan').forEach(b => b.remove());
        if (text) {
          const b = document.createElement('span');
          b.className = 'badge dupe-scan';
          b.textContent = text;
          jobbar.appendChild(b);
          if (!scanPollTimer) scanPollTimer = setInterval(pollStragglerScan, 5000);
        } else if (scanPollTimer) {
          clearInterval(scanPollTimer);
          scanPollTimer = null;
        }
      } catch (_) { /* status endpoint is optional surface */ }
    }
    pollStragglerScan();

    // Straggler scan trigger (2026-12-09): the only control that FIRES the
    // scan (the poller above only watches it). Background mode + poll.
    panel.querySelector('#dupe-scan-stragglers')?.addEventListener('click', async () => {
      try {
        await api('/scan-stragglers', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ background: true }),
        });
        job('straggler scan started', 'ok');
        if (!scanPollTimer) scanPollTimer = setInterval(pollStragglerScan, 5000);
        pollStragglerScan();
      } catch (e) { job(`scan failed to start: ${e.message}`, 'err'); }
    });

    function skeletons(n = 6) {
      const grid = document.createElement('div');
      grid.className = 'fam-grid';
      for (let i = 0; i < n; i++) {
        const card = document.createElement('div');
        card.className = 'fam-card skel';
        const strip = document.createElement('div');
        strip.className = 'fam-strip';
        for (let j = 0; j < 4; j++) strip.appendChild(document.createElement('img'));
        const meta = document.createElement('div');
        meta.className = 'fam-meta';
        meta.innerHTML = '<span>…</span><span>loading</span>';
        card.append(strip, meta);
        grid.appendChild(card);
      }
      return grid;
    }

    async function renderStatus() {
      try {
        const s = await api('/status');
        if (!s.indexed) {
          el.status.textContent = `no index at ${s.root} — ${s.detail}`;
          return;
        }
        el.status.textContent =
          `${s.families} families · ${s.members} members · ` +
          `${s.unresolved} unresolved · index ${s.index_generated} · ${s.freshness}`;
      } catch (e) { el.status.textContent = `status failed: ${e.message}`; }
    }

    function cardFor(f) {
      const card = document.createElement('div');
      card.className = `fam-card ${f.state === 'resolved' ? 'resolved' : ''}` +
        (massMode && massEligible(f) ? ' mass-selectable' : '') +
        (massMode && !massEligible(f) ? ' mass-ineligible' : '') +
        (massSel.has(f.id) ? ' mass-selected' : '');
      card.dataset.fid = f.id;
      const check = document.createElement('span');
      check.className = 'fam-check';
      check.textContent = '✓';
      card.appendChild(check);
      const strip = document.createElement('div');
      strip.className = 'fam-strip';
      for (const m of (f.members || [])) {
        if (m.thumb) {
          const img = document.createElement('img');
          img.loading = 'lazy';
          img.src = m.thumb;
          strip.appendChild(img);
        }
      }
      // mass-resolve: all thumbnails on the card — the listing payload
      // carries preview members (cap 6); beyond that, say so honestly
      // instead of fetching per-family detail for the listing.
      const extra = (f.size || 0) - (f.members || []).length;
      if (massMode && extra > 0) {
        const more = document.createElement('div');
        more.className = 'fam-more';
        more.textContent = `+${extra} more`;
        strip.appendChild(more);
      }
      const meta = document.createElement('div');
      meta.className = 'fam-meta';
      // Straggler import batch (2026-10-09g): provenance badge + '✓ in
      // Library' reference chip for members whose counterpart lives in the
      // Library (reference only — never a member, never served).
      const ghostChips = stragglerChips(f);
      meta.innerHTML =
        `<span>${f.id}</span><span>${f.size} members</span>` +
        (f.tiers || []).map(t => `<span class="tier-badge ${t}">${t}</span>`).join('') +
        (f.conflict ? '<span class="sig-flag" title="signal conflict — prior verdict splits members the hashes call near-identical">⚡</span>' : '') +
        (f.state === 'resolved' ? '<span class="verdict-tag kept">resolved</span>' : '') +
        ghostChips + proposalChip(f);
      card.append(strip, meta);
      card.addEventListener('click', e => {
        if (massMode) { toggleMassCard(f, e); return; }
        renderDetail(f.id);
      });
      return card;
    }

    function renderCountLine(shown, data) {
      // "showing 40 of 627 families" (2026-10-08n pagination UI).
      // matched (2026-12-11) is the exact denominator for the loaded
      // scope (state + source/tier/judgeable narrowings); fall back to
      // the historical total/counts derivation for older payloads.
      const target = data.matched != null ? data.matched
        : (filter === 'all' || filter === 'straggler' || filter === 'proposals') ? data.total
        : (data.counts ? data.counts[filter] : null);
      el.count.textContent = (target != null && target !== shown)
        ? `showing ${shown} of ${target} families`
        : (shown ? `showing ${shown} families` : '');
    }

    function safeCard(f, grid) {
      try {
        grid.appendChild(cardFor(f));
      } catch (cardErr) {
        const ec = document.createElement('div');
        ec.className = 'fam-card';
        ec.style.color = '#e87a7a';
        ec.textContent = `card error (${f.id}): ${cardErr.message}`;
        grid.appendChild(ec);
        console.error('dupe card render failed', f.id, cardErr);
      }
    }

    function renderCards(items, data, append) {
      shownItems = append ? shownItems.concat(items) : items.slice();
      lastListData = data;
      el.list.classList.toggle('mass-mode', massMode);
      let grid = el.list.querySelector('.fam-grid');
      if (viewMode === 'dates') {
        // Dates view: same rows, regrouped by member mtime into collapsible
        // day buckets. Read-oriented — cards open the same detail/verdicts.
        el.list.innerHTML = '';
        grid = document.createElement('div');
        grid.className = 'fam-grid dates';
        grid.style.display = 'block';
        el.list.appendChild(grid);
        for (const g of groupByDate(shownItems)) {
          const det = document.createElement('details');
          det.className = 'dupe-day';
          det.open = true;
          const sum = document.createElement('summary');
          sum.textContent = `${g.day || 'undated'} · ${g.items.length} ` +
            `famil${g.items.length === 1 ? 'y' : 'ies'}`;
          const inner = document.createElement('div');
          inner.className = 'fam-grid';
          det.append(sum, inner);
          for (const f of g.items) safeCard(f, inner);
          grid.appendChild(det);
        }
      } else {
        if (!append || !grid || grid.classList.contains('dates')) {
          el.list.innerHTML = '';
          grid = document.createElement('div');
          grid.className = 'fam-grid';
          el.list.appendChild(grid);
        }
        for (const f of items) safeCard(f, grid);
      }
      // Honest pill badges (2026-12-10): counts come from the loaded
      // filter's own payload scope only (dupe-view pillLabels).
      const pills = pillLabels(filter, data);
      el.pills[0].textContent = pills.unresolved;
      el.pills[1].textContent = pills.committed;
      el.pills[2].textContent = pills.all;
      if (el.pills[3]) el.pills[3].textContent = pills.straggler;
      const pPill = el.pills.find(p => p.dataset.f === 'proposals');
      if (pPill) pPill.textContent = pills.proposals;
      paintTierChips(data);
      renderCountLine(shownItems.length, data);
      paintMass();
    }

    async function backgroundRefresh(seq) {
      // Silent revalidation for the cache-hit path: checks the index:ledger
      // key and, if it moved, refreshes the current filter's cache. NEVER
      // bumps viewSeq and never touches the DOM while a detail is open or a
      // renderDetail is in flight — a plain renderList() here races the
      // user's next card tap and cancels the detail render (2026-10-08n).
      try {
        const scope = cacheScope();
        const [s, data] = await Promise.all([
          api('/status'),
          api(familiesUrl('')),
        ]);
        if (seq !== viewSeq) return;      // user did something since — drop
        const freshKey = s.key || null;
        if (!freshKey || !listKey || freshKey === listKey) return;
        listKey = freshKey;
        listCache.set(scope, { items: data.items,
          next_cursor: data.next_cursor || '',
          counts: data.counts, total: data.total,
          matched: data.matched, tier_counts: data.tier_counts });
        if (!current && !detailPending &&
            !el.detail.classList.contains('open')) {
          renderCards(data.items, data, false);
          cursor = data.next_cursor || '';
          exhausted = !data.next_cursor;
          el.more.style.display = exhausted ? 'none' : 'flex';
        }
      } catch (_) { /* stale cache is fine until the next real render */ }
    }

    async function renderList(nextCursor = '') {
      const seq = ++viewSeq;
      trace(`renderList(seq=${seq})`);
      el.pills.forEach(p => p.classList.toggle('active', p.dataset.f === filter));
      el.detail.classList.remove('open');
      el.list.classList.remove('open');
      el.bottom.style.display = 'none';
      current = null;
      paintMass();
      const firstPage = !nextCursor;
      if (firstPage) {
        cursor = '';
        exhausted = false;
        el.list.innerHTML = '';
        el.list.appendChild(skeletons());
      }
      // list mode shows the grid; '.open' hides it via the .fam-list.open rule
      el.list.classList.remove('open');
      el.more.style.display = 'none';
      // Cache path (2026-10-08n): first page with an unchanged index:ledger
      // key re-renders from the in-memory payload — INSTANT tab returns (no
      // blocking /status call; a key change costs a 4s freshness walk there,
      // which must never sit in front of the paint). Revalidation runs in
      // the background: unchanged key → nothing; changed key → refetch.
      if (firstPage) {
        const cached = listCache.get(cacheScope());
        if (cached && listCacheDecision(listKey, listKey, listDirty) === 'reuse') {
          trace('renderList: cache hit');
          renderCards(cached.items, cached, false);
          cursor = cached.next_cursor || '';
          exhausted = !cached.next_cursor;
          el.more.style.display = exhausted ? 'none' : 'flex';
          job('');
          const mySeq = seq;
          backgroundRefresh(mySeq);
          return;
        }
      }
      job(firstPage ? 'loading families…' : 'loading more…');
      try {
        const scope = cacheScope();
        const data = await api(familiesUrl(nextCursor));
        if (seq !== viewSeq) { trace(`renderList(${seq}) stale — a newer render won`); return; }
        if (data.key) listKey = data.key;
        if (firstPage) listDirty = false;
        const cached = listCache.get(scope) ||
          { items: [], next_cursor: '', counts: data.counts, total: data.total };
        if (firstPage) cached.items = [];
        cached.items = cached.items.concat(data.items);
        cached.next_cursor = data.next_cursor || '';
        cached.counts = data.counts;
        cached.total = data.total;
        cached.matched = data.matched;
        cached.tier_counts = data.tier_counts;
        listCache.set(scope, cached);
        renderCards(data.items, data, !firstPage);
        cursor = data.next_cursor || '';
        exhausted = !data.next_cursor;
        el.more.style.display = exhausted ? 'none' : 'flex';
        job('');
      } catch (e) { job(`dupe: ${e.message}`, 'err'); }
    }

    // ───────────────────────────────────────── STACK-SPREAD detail view ──
    const DRAFT_CLASSES = { kept: 'pick', pick: 'pick', rejected: 'reject', melded: 'meld', deferred: 'defer', odds: 'odds' };

    function verdictOf(m) { return draft.verdicts[m.path] || null; }

    function unhandled() {
      return current.members.filter(m => !verdictOf(m));
    }
    function picks() { return draft.picks.map(p => current.members.find(m => m.path === p)).filter(Boolean); }
    function rejectedMembers() { return current.members.filter(m => verdictOf(m) === 'rejected'); }

    function championMember() {
      const m = current.members[championIdx];
      if (m && !verdictOf(m)) return m;
      // champion handled → promote next unhandled; fall back to first member
      const u = unhandled();
      return u[0] || m || current.members[0];
    }
    function fanMembers() {
      const champ = championMember();
      return current.members.filter(m => m !== champ && !verdictOf(m));
    }

    // ── Keyboard shortcuts (2026-10-08b, desktop-only) ─────────────────
    // keydown only → touch/iPad behavior is untouched. Level dispatch:
    // zoom → survey → spread. Esc always steps back one level
    // (zoom → survey → spread → families), matching the on-screen backs.
    function kbdLegendBtn(items) {
      const wrap = document.createElement('span');
      wrap.style.cssText = 'position:relative;display:inline-flex;';
      const btn = document.createElement('button');
      btn.className = 'ee-btn kbd-btn';
      btn.textContent = '⌨?';
      btn.title = 'keyboard shortcuts (desktop only)';
      const box = document.createElement('div');
      box.className = 'kbd-legend';
      box.style.display = 'none';
      box.innerHTML = items.map(([k, v]) => `<div><b>${k}</b>${v}</div>`).join('');
      btn.addEventListener('click', () => {
        box.style.display = box.style.display === 'none' ? 'flex' : 'none';
      });
      wrap.append(btn, box);
      return wrap;
    }

    function kbCycle(dir) {
      const cands = current.members.map((m, i) => ({ m, i }))
        .filter(x => !verdictOf(x.m));
      if (!cands.length) return;
      let pos = cands.findIndex(x => x.i === championIdx);
      if (pos < 0) pos = 0;
      pos = (pos + dir + cands.length) % cands.length;
      championIdx = cands[pos].i;
      renderSpread();
    }

    function paintSurveyFocus() {
      const cells = el.detail.querySelectorAll('#ss-survey .ss-cell');
      cells.forEach((c, i) => c.classList.toggle('kbd-focus', i === surveyFocus));
      cells[surveyFocus]?.scrollIntoView({ block: 'nearest' });
    }

    function surveyStep(key) {
      const cells = [...el.detail.querySelectorAll('#ss-survey .ss-cell')];
      if (!cells.length) return;
      // column count = cells sharing row 0's offsetTop
      const top0 = cells[0].offsetTop;
      const cols = Math.max(1, cells.filter(c => c.offsetTop === top0).length);
      const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols };
      surveyFocus = Math.max(0, Math.min(cells.length - 1, surveyFocus + (moves[key] || 0)));
      paintSurveyFocus();
    }

    function stepBackLevel() {
      const sift = el.detail.querySelector('#ss-sift');
      if (sift) { closeSift(); renderSpread(); return; }
      const zoom = el.detail.querySelector('#ss-zoom');
      if (zoom) { zoom.querySelector('#ss-zoom-back')?.click(); return; }
      const survey = el.detail.querySelector('#ss-survey');
      if (survey) {
        [...survey.querySelectorAll('.ss-ov-top .ee-btn')]
          .find(b => b.textContent.includes('Back to stack'))?.click();
        return;
      }
      if (el.detail.classList.contains('open')) el.back.click();
    }

    function onDupeKey(e) {
      if (!panel.classList.contains('active')) return;
      if (isTypingTarget(e)) return;   // shared guard (key-guards.js)
      if (!current || !el.detail.classList.contains('open')) return;
      try {
        // CASE-INSENSITIVE VERDICT KEYS (2026-12-10): normalize single
        // letters at the dispatch point; isTypingTarget above keeps input
        // fields untouched. Multi-char keys (Escape, Arrow*, Enter, ' ')
        // pass through unchanged. Review mode keeps the RAW key — its d/D
        // are two different actions (defer-skip vs defer-member).
        const raw = e.key;
        const k = raw.length === 1 ? raw.toLowerCase() : raw;
        if (reviewMode) { handleReviewKey(e); return; }   // review level first
        if (k === 'Escape') { stepBackLevel(); e.preventDefault(); return; }
        const sift = el.detail.querySelector('#ss-sift');
        if (sift) {                       // SIFT level: grid nav + keep/reject
          if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(k)) {
            siftStep(k); e.preventDefault(); return;
          }
          if (k === 'Enter' || k === 'p' || k === 'P') {
            siftToggleFocused(); e.preventDefault(); return;
          }
          if (k === 'f' || k === 'F') {
            siftRejectFocused(); e.preventDefault(); return;
          }
          return;
        }
        const zoom = el.detail.querySelector('#ss-zoom');
        if (zoom) {                       // ZOOM level
          if (k === 'ArrowLeft') zoom.querySelector('.ss-nav.prev').click();
          else if (k === 'ArrowRight') zoom.querySelector('.ss-nav.next').click();
          else if (k === 'a' || k === 'A') zoom.querySelector('#ss-zoom-pick')?.click();
          else if (k === 'f' || k === 'F') zoom.querySelector('#ss-zoom-reject')?.click();
          else if (k === 'd') zoom.querySelector('#ss-zoom-defer')?.click();   // case-insensitive (2026-12-10)
          else if (k === 'q') zoom.querySelector('#ss-zoom-odds')?.click();    // case-insensitive (2026-12-10)
          else if (k === 't' || k === 'T') zoom.querySelector('#ss-zoom-twin')?.click();
          else if (k === 's' || k === 'S') zoom.querySelector('#ss-zoom-survey')?.click();
          else if (k === 'p' || k === 'P') zoom.querySelector('#ss-zoom-pin')?.click();
          else if (k === 'r' || k === 'R') zoom.querySelector('#ss-zoom-reset')?.click();
          else if (k === ' ') zoom.querySelector('#ss-zoom-flip')?.click();
          else if (k === 'c' || k === 'C' || k === 'Enter') zoom.querySelector('#ss-zoom-commit')?.click();  // Enter: same path as C
          else return;
          e.preventDefault(); return;
        }
        const survey = el.detail.querySelector('#ss-survey');
        if (survey) {                     // SURVEY level: arrows + Enter only
          if (['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(k)) {
            surveyStep(k); e.preventDefault(); return;
          }
          if (k === 'Enter' || k === ' ') {
            openZoom(surveyFocus, 'survey'); e.preventDefault(); return;
          }
          return;
        }
        if (committed) return;            // SPREAD level
        if (k === 'r' || k === 'R') { toggleReviewMode(); e.preventDefault(); return; }
        if (k === 'ArrowLeft') kbCycle(-1);
        else if (k === 'ArrowRight') kbCycle(1);
        else if (k === 'a' || k === 'A') { const ch = championMember(); if (!verdictOf(ch)) doPick(ch); }
        else if (k === 'f' || k === 'F') { const ch = championMember(); if (!verdictOf(ch)) doReject(ch); }
        else if (k === 'd') {                       // defer the champion (toggle, like the zoom button; case-insensitive 2026-12-10)
          const ch = championMember();
          const v = verdictOf(ch);
          if (v === 'deferred') setVerdict(ch.path, null);   // un-defer
          else if (!v) setVerdict(ch.path, 'deferred');      // defer
        }
        else if (k === 'q') {                       // odds the champion (toggle, like the zoom button; case-insensitive 2026-12-10)
          const ch = championMember();
          const v = verdictOf(ch);
          if (v === 'odds') setVerdict(ch.path, null);   // un-odds
          else if (!v) setVerdict(ch.path, 'odds');      // odds
        }
        else if (k === 'c' || k === 'C' || k === 'Enter') { commitAndNext(); }  // Enter: same path/guards as C
        else return;
        e.preventDefault();
      } catch (err) {
        // same visibility contract as render errors: chip it, never swallow
        job(`kbd: ${err.message}`, 'err');
        console.error('dupe keyboard handler failed', err);
      }
    }
    document.addEventListener('keydown', onDupeKey);

    function openMenu(anchorX, anchorY) {
      closeMenu();
      const menu = document.createElement('div');
      menu.className = 'ss-menu';
      menu.id = 'ss-menu';
      const mk = (label, fn, disabled) => {
        const b = document.createElement('button');
        b.className = 'ee-btn';
        b.textContent = label;
        if (disabled) b.disabled = true;
        b.addEventListener('click', () => { closeMenu(); fn(); });
        return b;
      };
      const picksN = draft.picks.length;
      menu.append(
        mk(picksN === 2 ? 'Meld the 2 picks (blend entry)'
                         : `Meld (needs exactly 2 picks — have ${picksN})`,
           doMeld, picksN !== 2),
        mk('Defer family (mark unhandled → deferred)', doDeferFamily, false),
        mk('Reject family remainder', doRejectRemainder, false),
        mk('Cancel', () => {}, false),
      );
      el.detail.appendChild(menu);
      const mw = 240, mh = 220;
      menu.style.left = Math.max(4, Math.min(anchorX - mw / 2, el.detail.clientWidth - mw - 4)) + 'px';
      menu.style.top = Math.max(4, Math.min(anchorY - 10, el.detail.clientHeight - mh - 4)) + 'px';
      setTimeout(() => document.addEventListener('pointerdown', menuOutside), 0);
    }
    function menuOutside(e) { if (!e.target.closest('#ss-menu')) closeMenu(); }
    function closeMenu() {
      el.detail.querySelector('#ss-menu')?.remove();
      document.removeEventListener('pointerdown', menuOutside);
    }

    // Move checkbox (2026-12-09): delegated change listener — the proposal
    // panel is re-rendered per detail view, so bind once on the container.
    el.detail.addEventListener('change', (e) => {
      if (e.target && e.target.id === 'ss-move-into-family')
        moveIntoFamily = e.target.checked;
    });

    function doMeld() {
      if (draft.picks.length !== 2) return;
      draft.melded = [...draft.picks];
      draft.melded.forEach(p => { draft.verdicts[p] = 'melded'; });
      draft.picks = [];
      persistDraft();   // one POST for the meld action
      renderSpread();
    }
    function doDeferFamily() {
      for (const m of unhandled()) draft.verdicts[m.path] = 'deferred';
      draft.picks = [];
      persistDraft();   // one POST for the bulk action
      renderSpread();
    }
    function doRejectRemainder() {
      for (const m of unhandled()) draft.verdicts[m.path] = 'rejected';
      draft.picks = [];
      persistDraft();   // one POST for the bulk action
      renderSpread();
    }

    function doPick(m) {
      if (verdictOf(m)) return;
      sigLogOverride(m.path, 'kept');
      setVerdict(m.path, 'kept');
      renderSpread();
    }
    function unPick(m) {
      setVerdict(m.path, null);
      renderSpread();
    }
    function doReject(m) {
      if (verdictOf(m)) return;
      sigLogOverride(m.path, 'rejected');
      setVerdict(m.path, 'rejected');
      renderSpread();
    }
    function unReject(m) {
      setVerdict(m.path, null);
      renderSpread();
    }
    function duel(m) {
      const i = current.members.indexOf(m);
      if (i >= 0) { championIdx = i; renderSpread(); }
    }

    // ── SIGNAL-CONFLICT SURFACING (2026-10-08d) ────────────────────────
    // Two curation signals: dupelib hash tiers + prior verdict history.
    // Duel history is honestly unavailable (no .duel-curator state on this
    // host, not path-addressable) — the chips show verdict history only.
    // Disagreement is information, never an action: Apply fills the DRAFT.
    function sigEvent(event, detail) {
      if (!current) return Promise.resolve();
      return api('/signals/event', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ family: current.id, event, detail }),
      }).catch(e => trace(`sigEvent(${event}) failed: ${e.message}`));
    }

    async function loadSignals(fid) {
      signals = null; sigSuggestion = null; sigDismissed = false; sigShownLogged = false;
      try {
        const sig = await api(`/families/${fid}/signals`);
        if (!current || current.id !== fid) { trace('signals stale — dropped'); return; }
        signals = sig;
        trace(`signals: conflicts=${sig.conflicts.length} suggestion=${!!sig.suggestion}`);
        renderSignalsBar();
      } catch (e) {
        // error-chip instrumentation: never break the detail view
        trace(`signals failed: ${e.message}`);
        console.error('[dupe signals]', e.message);
        const bar = el.detail.querySelector('#ss-signals');
        if (bar) bar.innerHTML = `<div class="sig-err">signals unavailable: ${e.message}</div>`;
      }
    }

    function ensureSignalsBar() {
      let bar = el.detail.querySelector('#ss-signals');
      if (!bar) {
        bar = document.createElement('div');
        bar.id = 'ss-signals';
        el.detail.insertBefore(bar, el.detail.firstChild);
      }
      return bar;
    }

    function renderProposalPanel() {
      // v2 membership proposal (inc.3): side-by-side of the new file and the
      // matched member of the established family. Spread/committed path —
      // the zoom overlay mounts its own strip (proposalStrip) over this.
      let box = el.detail.querySelector(':scope > #ss-proposal');
      const pm = current && current.proposed_merge;
      if (!pm) { if (box) box.remove(); return; }
      if (!box) {
        box = document.createElement('div');
        box.id = 'ss-proposal';
        box.className = 'ss-proposal';
        el.detail.insertBefore(box, el.detail.firstChild);
      }
      box.innerHTML = proposalPanelHtml(pm, current.members);
    }

    function proposalStrip() {
      const pm = current && current.proposed_merge;
      if (!pm) return null;
      const d = document.createElement('div');
      d.className = 'ss-proposal';
      d.dataset.zoomProposal = '1';
      d.innerHTML = proposalPanelHtml(pm, current.members);
      return d;
    }

    function renderSignalsBar() {
      renderProposalPanel();
      // History chips + conflict lines render in committed mode too — a
      // resolved family being revisited is exactly where prior disagreements
      // matter. Only the Apply suggestion stays gated to uncommitted detail.
      if (!signals) return;
      const bar = ensureSignalsBar();
      bar.innerHTML = '';
      const line = document.createElement('div');
      line.className = 'sig-line';
      // per-member history chips (verdict history; duels unavailable)
      for (const m of current.members) {
        const h = signals.members[m.path];
        const t = sigChipText(h);
        if (!t) continue;
        const chip = document.createElement('span');
        chip.className = 'sig-chip' + (signals.conflict_members.includes(m.path) ? ' conflict' : '');
        chip.textContent = `${m.name}: ${t}`;
        chip.title = t === 'kept ×1' || t.startsWith('kept ×')
          ? 'prior verdict history — kept entries' : 'prior verdict history';
        line.appendChild(chip);
      }
      // explicit disagreement lines
      for (const c of signals.conflicts) {
        const d = document.createElement('span');
        d.className = 'sig-conflict';
        d.textContent = `⚡ ${c.detail}`;
        d.title = 'signals disagree — your verdicts vs the hash tiers. No auto-verdicts.';
        line.appendChild(d);
      }
      if (!line.children.length) {
        const n = document.createElement('span');
        n.textContent = 'no prior verdict history for this family';
        line.appendChild(n);
      }
      bar.appendChild(line);
      // suggestion — only on strong agreement, dismissible, never silent
      if (signals.suggestion && !sigDismissed && !committed) {
        const s = signals.suggestion;
        if (!sigShownLogged) { sigShownLogged = true; sigEvent('shown', s.label); }
        sigSuggestion = s;
        const row = document.createElement('div');
        row.id = 'ss-suggest';
        const lbl = document.createElement('span');
        lbl.className = 'lbl';
        lbl.textContent = `Signals suggest: keep ${Path_name(s.keep)}, reject rest`;
        const apply = document.createElement('button');
        apply.className = 'ee-btn primary';
        apply.id = 'ss-suggest-apply';
        apply.textContent = 'Apply suggestion';
        apply.title = 'fills the DRAFT and saves it to the ledger';
        apply.addEventListener('click', () => {
          for (const p of s.reject) draft.verdicts[p] = 'rejected';
          if (!draft.picks.includes(s.keep)) draft.picks.push(s.keep);
          draft.verdicts[s.keep] = 'kept';
          sigEvent('applied', s.label);
          sigDismissed = true;   // consumed — re-renders must not resurrect it
          persistDraft();   // one POST for the applied suggestion
          renderSpread();
          job('suggestion applied and saved — commit when ready');
        });
        const dis = document.createElement('button');
        dis.className = 'ee-btn';
        dis.id = 'ss-suggest-dismiss';
        dis.textContent = '✕ Dismiss';
        dis.title = 'dismiss — logged as calibration data';
        dis.addEventListener('click', () => {
          sigDismissed = true;
          sigEvent('dismissed', s.label);
          row.remove();
        });
        row.append(lbl, apply, dis);
        bar.appendChild(row);
      }
    }

    function Path_name(p) { return (p || '').split('/').pop(); }

    function sigLogOverride(path, verdict) {
      if (!sigSuggestion || !sigIsOverride(sigSuggestion, path, verdict)) return;
      sigEvent('override', `manual ${verdict} on ${path} vs suggestion: ${sigSuggestion.label}`);
      sigSuggestion = null;   // once per suggestion
    }

    // ── UNIFIED ZOOM (2026-10-08a) — one surface, entered from spread
    // (champion ⤢), survey (cell tap). Full-size /api/dupe/file image,
    // prev/next cycling across ALL family members (‹ › buttons + swipe),
    // position label, pick/reject in place. Exit: '‹ back to <parent>'
    // restores the origin (spread or survey) with draft intact; swipe-down
    // or tap on the top bar also dismisses. Each level has exactly one exit
    // to its parent: families ← spread ← survey ← zoom.
    //
    // ZOOM VIEW FILTER (2026-10-08j re-scope): a segmented All | Accepted |
    // Rejected control in the zoom chrome limits which members the cycle
    // visits — accepted = kept/melded, rejected = rejected (dupe-view.js).
    // Filtering only changes the visited set: never verdicts, ledger, or
    // the detail layout. Arrow/swipe cycling inherits the existing bindings
    // and works within the filtered set; label reads 'Accepted 3/7'. An
    // empty filtered set shows an inline hint, never a blank frame.
    const ZOOM_MODES = ['all', 'accepted', 'rejected'];
    function openZoom(startIdx, origin, startMode = 'all') {
      let zoomMode = ZOOM_MODES.includes(startMode) ? startMode : 'all';
      let list = zoomMembers(current.members, draft ? draft.verdicts : {}, zoomMode);
      let idx = Math.max(0, Math.min(startIdx, list.length - 1));
      trace(`zoom open idx=${idx + 1}/${list.length} mode=${zoomMode} origin=${origin}`);
      const ov = document.createElement('div');
      ov.className = 'ss-overlay';
      ov.id = 'ss-zoom';
      const top = document.createElement('div');
      top.className = 'ss-ov-top';
      const info = document.createElement('span');
      info.id = 'ss-zoom-pos';
      // Twin chip (2026-10-08m): '≈ exact · #5' — kind + the twin's 1-based
      // position in the visited order. Click (or T) jumps to the twin.
      const twinChip = document.createElement('button');
      twinChip.className = 'ee-btn ss-zoom-twin';
      twinChip.id = 'ss-zoom-twin';
      twinChip.style.minHeight = '32px';
      twinChip.title = 'jump to the twin (T)';
      twinChip.addEventListener('click', () => jumpTwin());
      // Auto-advance (2026-10-08m step 2): after A/F assigns a verdict,
      // jump to the next unhandled member of the visited set. Default ON,
      // toggled via localStorage.eeAutoAdvance ('0' = off — the probe
      // sets this before its legacy zoom_pick step).
      const autoAdvanceOn = () => {
        try { return localStorage.eeAutoAdvance !== '0'; } catch (_) { return true; }
      };
      const autoBtn = document.createElement('button');
      autoBtn.className = 'ee-btn';
      autoBtn.id = 'ss-zoom-auto';
      autoBtn.style.minHeight = '32px';
      autoBtn.title = 'after A/F, jump to the next unhandled member';
      autoBtn.addEventListener('click', () => {
        const on = autoAdvanceOn();
        try { localStorage.eeAutoAdvance = on ? '0' : '1'; } catch (_) {}
        paint();
      });
      // PIN indicator (top bar): 'PIN: none' | 'PIN: #2' — text only;
      // pinning itself lives on the stage Pin button (P key).
      const pinInfo = document.createElement('span');
      pinInfo.id = 'ss-zoom-pin-info';
      pinInfo.textContent = 'PIN: none';
      const back = document.createElement('button');
      back.className = 'ee-btn';
      back.id = 'ss-zoom-back';
      back.style.minHeight = '44px';
      back.textContent = origin === 'survey' ? '‹ back to survey' : '‹ back to spread';
      back.dataset.kbd = 'Esc';
      const dismiss = () => {
        trace(`zoom close → ${origin} (draft intact)`);
        ov.remove();
        if (origin === 'survey') openSurvey(); else renderSpread();
      };
      back.addEventListener('click', dismiss);
      // tap on the top bar (outside buttons) = dismiss; swipe-down likewise.
      top.addEventListener('click', e => { if (!e.target.closest('button')) dismiss(); });
      const stage = document.createElement('div');
      stage.className = 'ss-focus';
      // bottom line: unhandled counter ('3 of 7 unhandled' → 'all handled')
      const count = document.createElement('div');
      count.id = 'ss-zoom-count';
      count.style.cssText = 'text-align:center;padding:6px 0 10px;font-size:12px;color:#8a8aaa;flex-shrink:0;';
      // Commit & next (step 4): C key + button — commit only queues to the
      // reversible manifest (confirm dropped), then the next unresolved
      // family opens. Esc still backs out without committing.
      // SURVEY TOGGLE (2026-10-08p): zoom-first entry made survey a
      // secondary in-zoom view — this button steps from zoom straight to
      // the survey grid (spread stays reachable via '‹ back to spread').
      const surveyBtn = document.createElement('button');
      surveyBtn.className = 'ee-btn';
      surveyBtn.id = 'ss-zoom-survey';
      surveyBtn.style.minHeight = '44px';
      surveyBtn.title = 'survey grid — all members (S)';
      surveyBtn.textContent = '▦ Survey';
      surveyBtn.addEventListener('click', () => {
        trace('zoom → survey (secondary view toggle)');
        ov.remove();
        openSurvey();
      });
      const commitNext = document.createElement('button');
      commitNext.className = 'ee-btn primary';
      commitNext.id = 'ss-zoom-commit';
      commitNext.dataset.kbd = 'C';
      commitNext.style.minHeight = '44px';
      commitNext.title = 'commit the draft (reversible manifest — no confirm), then open the next family';
      commitNext.textContent = 'Commit & next ›';
      commitNext.addEventListener('click', () => { dismiss(); commitAndNext(); });
      const dots = document.createElement('div');
      dots.className = 'dots';
      // Member thumbnail strip (Alexander, 2026-12-11): full-image review
      // showed only verdict dots, so "are these even alike?" meant cycling
      // blind. ALL members (never the zoom-mode-filtered list — the glance
      // must work in Accepted/Rejected mode too), built once at open,
      // outside the stage so it never fights pinch handling. Click jumps.
      const thumbStrip = document.createElement('div');
      thumbStrip.id = 'ss-zoom-thumbs';
      thumbStrip.style.cssText = 'display:flex;gap:6px;overflow-x:auto;flex-shrink:0;' +
        'padding:6px 8px;touch-action:pan-x;scrollbar-width:thin;';
      const thumbCells = current.members.map(m => {
        const cell = document.createElement('button');
        cell.type = 'button';
        cell.title = m.name;
        cell.style.cssText = 'flex:0 0 auto;width:72px;height:72px;padding:0;cursor:pointer;' +
          'background:#191926;border:2px solid #33334d;border-radius:6px;overflow:hidden;';
        const tim = document.createElement('img');
        tim.loading = 'lazy';
        tim.alt = m.name;
        tim.style.cssText = 'width:100%;height:100%;object-fit:cover;display:block;pointer-events:none;';
        setImg(tim, m);
        cell.appendChild(tim);
        cell.addEventListener('click', () => {
          let ti = list.findIndex(x => x.path === m.path);
          if (ti < 0) {
            // Outside the visited set (Accepted/Rejected filter): widen
            // to All so the jump lands on the member he tapped.
            zoomMode = 'all';
            list = zoomMembers(current.members, draft ? draft.verdicts : {}, zoomMode);
            modeBtns.forEach(b => b.classList.toggle('active', b.dataset.zm === zoomMode));
            ti = list.findIndex(x => x.path === m.path);
          }
          if (ti < 0) return;
          idx = ti;
          showingPinned = false;
          trace(`zoom thumb jump → ${idx + 1} (${m.name})`);
          paint();
        });
        thumbStrip.appendChild(cell);
        return { m, cell };
      });
      // ── PIN + FLICKER-FREE FLIP (2026-10-08m step 3) ── two stacked
      // <img> elements: pinned + current. Flip swaps VISIBILITY only —
      // no src writes, so flipping costs zero network and never flickers.
      let pinned = null;      // member | null
      let pinnedIdx = -1;     // index of the pinned member in the visited set
      let showingPinned = false;
      const pinImg = document.createElement('img');
      pinImg.alt = 'pinned';
      // definite box, centered by object-fit exactly like the main img —
      // max-% anchored it top-left, so flip jumped on letterboxed images.
      pinImg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none;display:none;';
      const curBadge = document.createElement('div');
      curBadge.className = 'ss-zoom-badge';
      curBadge.textContent = 'CURRENT';
      const pinBadge = document.createElement('div');
      pinBadge.className = 'ss-zoom-badge pin';
      pinBadge.style.display = 'none';
      const flip = () => {
        if (!pinned) return;
        showingPinned = !showingPinned;
        trace(`zoom flip → ${showingPinned ? 'pinned' : 'current'}`);
        paint(false);   // visibility only — no src swap, no prefetch, zero network
      };
      const togglePin = () => {
        if (pinned) { pinned = null; pinnedIdx = -1; showingPinned = false; }
        else { pinned = list[idx]; pinnedIdx = idx; }
        trace(`zoom pin → ${pinned ? `#${pinnedIdx + 1}` : 'none'}`);
        paint();
      };
      const pinBtn = document.createElement('button');
      pinBtn.className = 'ee-btn';
      pinBtn.style.minHeight = '44px';
      pinBtn.id = 'ss-zoom-pin';
      pinBtn.dataset.kbd = 'P';
      pinBtn.addEventListener('click', togglePin);
      // hidden flip action — Space (keyboard) and stage taps both land here
      const flipBtn = document.createElement('button');
      flipBtn.id = 'ss-zoom-flip';
      flipBtn.style.display = 'none';
      flipBtn.addEventListener('click', flip);
      const img = document.createElement('img');
      img.alt = 'zoom';
      const prev = document.createElement('button');
      prev.className = 'ss-nav prev'; prev.textContent = '‹';
      const next = document.createElement('button');
      next.className = 'ss-nav next'; next.textContent = '›';
      const tools = document.createElement('div');
      tools.className = 'ss-focus-tools';
      // On-stage reset chip (Phase A): visible only while zoomed, above
      // the clipped image — the top-bar Reset can no longer be buried,
      // and this escape hatch sits where the gesture happened.
      const resetChip = document.createElement('button');
      resetChip.className = 'ss-zoom-reset-chip';
      resetChip.id = 'ss-zoom-reset-chip';
      resetChip.textContent = '⟲ Reset zoom';
      resetChip.title = 'reset the image view (R)';
      resetChip.style.display = 'none';
      const pickBtn = document.createElement('button');
      pickBtn.className = 'ee-btn';
      pickBtn.style.minHeight = '44px';
      pickBtn.id = 'ss-zoom-pick';
      pickBtn.dataset.kbd = 'A';
      const rejBtn = document.createElement('button');
      rejBtn.className = 'ee-btn ss-reject';
      rejBtn.style.minHeight = '44px';
      rejBtn.id = 'ss-zoom-reject';
      rejBtn.dataset.kbd = 'F';
      // Visible Defer (2026-12-10): member menus/keys were unreachable on
      // tablet (long-press = Safari context menu; review keys need a
      // keyboard) — deferred is an existing verdict, this is only its
      // click affordance. Same toggle semantics as Keep/Reject.
      const deferBtn = document.createElement('button');
      deferBtn.className = 'ee-btn ss-defer';
      deferBtn.style.minHeight = '44px';
      deferBtn.dataset.kbd = 'D';   // spread/zoom/review keyboard defer
      deferBtn.id = 'ss-zoom-defer';
      deferBtn.title = 'defer this member — tap again to un-defer';
      // Odds (2026-12-10): "not a duplicate — excluded from this family".
      // False groupings finally have their own verb; Q toggles like Defer.
      const oddsBtn = document.createElement('button');
      oddsBtn.className = 'ee-btn ss-odds';
      oddsBtn.style.minHeight = '44px';
      oddsBtn.dataset.kbd = 'Q';   // spread/zoom/review keyboard odds
      oddsBtn.id = 'ss-zoom-odds';
      oddsBtn.title = 'odds — not a duplicate, excluded from this family · tap again to clear';
      // Back to source folder (Alexander, 2026-12-11): acts on the
      // member currently shown; paint() re-aims it on every member
      // change. Backend resolution chain: bank containment, then an
      // existence-checked twin at the same relative path under a bank
      // (dupe/gather members whose image also lives in Gallery);
      // otherwise disabled with the backend's reason in the title —
      // never a broken half-route, never a silent dead state.
      const sourceBtn = document.createElement('button');
      sourceBtn.className = 'ee-btn';
      sourceBtn.style.minHeight = '44px';
      sourceBtn.id = 'ss-zoom-source';
      sourceBtn.textContent = '📁 Gallery';
      sourceBtn.disabled = true;
      sourceBtn.addEventListener('click', () => {
        const src = list[idx] && list[idx].source;
        if (!src || src.kind !== 'gallery') return;
        trace(`zoom → gallery source ${src.bank}:${src.path}`);
        window.dispatchEvent(new CustomEvent('ellieedit:activate',
          { detail: { name: 'gallery' } }));
        window.dispatchEvent(new CustomEvent('ellieedit:gallery-open',
          { detail: { bank: src.bank, path: src.path } }));
      });
      const VERDICT_BORDER = { kept: '#4fbf74', rejected: '#bf4f4f',
        melded: '#4f8abf', deferred: '#bfa84f', odds: '#8a6fcf' };
      const paintThumbStrip = () => {
        for (const { m, cell } of thumbCells) {
          const v = verdictOf(m);
          cell.style.borderColor = VERDICT_BORDER[v] || '#33334d';
          cell.style.outline = list[idx] === m ? '2px solid #d4d4e0'
            : m === pinned ? '2px solid #e8a13a' : '';
          cell.style.opacity = v === 'rejected' || v === 'odds' ? '0.55' : '';
        }
        const cur = thumbCells.find(({ m }) => list[idx] === m);
        if (cur) {
          thumbStrip.scrollLeft = Math.max(0,
            cur.cell.offsetLeft - thumbStrip.offsetLeft -
            thumbStrip.clientWidth / 2 + 36);
        }
      };
      const paint = (prefetch = true) => {
        if (!list.length) {
          // Empty state: plain inline hint in the stage, never a blank frame.
          img.removeAttribute('src');
          info.textContent = zoomMode === 'accepted' ? 'Accepted 0/0'
                           : zoomMode === 'rejected' ? 'Rejected 0/0' : '0/0';
          const hint = stage.querySelector('.zoom-empty-hint') ||
            Object.assign(document.createElement('div'),
                          { className: 'zoom-empty-hint' });
          hint.dataset.empty = zoomMode;
          hint.textContent = zoomMode === 'accepted'
            ? 'No accepted members in this family yet.'
            : zoomMode === 'rejected'
              ? 'No rejected members in this family yet.'
              : 'No members in this family.';
          if (!hint.isConnected) stage.insertBefore(hint, prev);
          pickBtn.disabled = rejBtn.disabled = deferBtn.disabled = oddsBtn.disabled = true;
          sourceBtn.disabled = true;
          dots.innerHTML = '';
          autoBtn.textContent = `Auto-advance: ${autoAdvanceOn() ? 'On' : 'Off'}`;
          count.textContent = '0 / 0 marked';
          count.style.color = '#7de08a';
          twinChip.style.display = 'none';
          pinInfo.textContent = `PIN: ${pinned ? '#' + (pinnedIdx + 1) : 'none'}`;
          pinBtn.textContent = pinned ? `📌 Unpin (#${pinnedIdx + 1})` : '📌 Pin';
          pinImg.style.display = 'none';
          img.style.visibility = 'visible';
          curBadge.style.display = 'none';
          pinBadge.style.display = 'none';
          paintThumbStrip();
          return;
        }
        stage.querySelector('.zoom-empty-hint')?.remove();
        pickBtn.disabled = rejBtn.disabled = deferBtn.disabled = oddsBtn.disabled = false;
        const m = list[idx];
        // stacked flip: both <img> keep their src; only visibility changes
        if (pinned) pinImg.src = fileUrl(pinned.path);
        pinImg.style.display = showingPinned && pinned ? 'block' : 'none';
        img.style.visibility = showingPinned && pinned ? 'hidden' : 'visible';
        if (!showingPinned || !pinned) img.src = fileUrl(m.path);
        stage.style.border = showingPinned && pinned ? '2px solid #e8a13a' : '';
        curBadge.style.display = showingPinned && pinned ? 'none' : '';
        pinBadge.style.display = showingPinned && pinned ? '' : 'none';
        pinBadge.textContent = `PINNED #${pinnedIdx + 1}`;
        pinBtn.textContent = pinned ? `📌 Unpin (#${pinnedIdx + 1})` : '📌 Pin';
        pinInfo.textContent = `PIN: ${pinned ? '#' + (pinnedIdx + 1) : 'none'}`;
        // prefetch neighbors + pinned: warm the cache, no layout cost.
        // Skipped on flip repaints — flipping must cost zero network.
        if (prefetch) {
          for (const ni of [idx - 1, idx + 1]) {
            const nm = list[(ni + list.length) % list.length];
            if (nm) {
              const im = new Image();
              im.src = fileUrl(nm.path);
              if (im.decode) im.decode().catch(() => {});
            }
          }
          if (pinned && !showingPinned) {
            const im = new Image();
            im.src = fileUrl(pinned.path);
            if (im.decode) im.decode().catch(() => {});
          }
        }
        const modeLbl = zoomMode === 'all' ? 'All'
                      : zoomMode === 'accepted' ? 'Accepted' : 'Rejected';
        info.textContent = `${modeLbl} ${idx + 1} / ${list.length} · ${m.name}`;
        // twin chip: kind + the twin's 1-based position in this visited set
        const tw = twinMap.get(m.path);
        const twIdx = tw ? list.findIndex(x => x.path === tw.twin) : -1;
        if (tw && twIdx >= 0) {
          twinChip.style.display = '';
          twinChip.textContent = `≈ ${tw.kind} · #${twIdx + 1}`;
          twinChip.title = `twin: ${list[twIdx].name} (${tw.kind}, d=${tw.dist}) — jump (T)`;
        } else {
          twinChip.style.display = 'none';
        }
        // auto-advance toggle label + bottom progress counter (Bug 6:
        // marked/total, not just unhandled)
        autoBtn.textContent = `Auto-advance: ${autoAdvanceOn() ? 'On' : 'Off'}`;
        const un = list.filter(mm => !verdictOf(mm)).length;
        const marked = list.length - un;
        count.textContent = un ? `${marked} / ${list.length} marked · ${un} unhandled`
                               : 'all handled';
        count.style.color = un ? '#8a8aaa' : '#7de08a';        const v = verdictOf(m);
        pickBtn.textContent = v === 'kept' ? `Un-pick ✓ (#${draft.picks.indexOf(m.path) + 1})`
                            : v ? `verdict: ${v}` : '✓ Keep';
        pickBtn.disabled = !!v && v !== 'kept';
        rejBtn.textContent = v === 'rejected' ? 'Un-reject' : '✕ Reject';
        rejBtn.disabled = !!v && v !== 'rejected';
        deferBtn.textContent = v === 'deferred' ? '… Un-defer' : '⏸ Defer';
        deferBtn.disabled = !!v && v !== 'deferred';
        deferBtn.style.borderColor = v === 'deferred' ? '#bfa84f' : '';
        deferBtn.style.color = v === 'deferred' ? '#e8c37a' : '';
        oddsBtn.textContent = v === 'odds' ? '◐ Not odds' : '◑ Odds';
        oddsBtn.disabled = !!v && v !== 'odds';
        oddsBtn.style.borderColor = v === 'odds' ? '#8a6fcf' : '';
        oddsBtn.style.color = v === 'odds' ? '#d9ccff' : '';
        const src = m.source;
        if (src && src.kind === 'gallery') {
          sourceBtn.disabled = false;
          sourceBtn.textContent = '📁 Gallery';
          sourceBtn.title = `open source folder in Gallery: ${src.dir || '(bank root)'}` +
            (src.via === 'twin' ? ' (matched twin in Gallery bank)' : '');
        } else if (src && src.kind === 'library') {
          sourceBtn.disabled = true;
          sourceBtn.textContent = '📁 Library';
          sourceBtn.title = src.reason ||
            'in Library — its flat tag listing has no folder to open';
        } else {
          // never a silent disabled state: the backend reason names
          // the stored path form and why no Gallery route resolved
          sourceBtn.disabled = true;
          sourceBtn.textContent = '📁 Gallery';
          sourceBtn.title = (src && src.reason) ||
            'not in a Gallery bank (dupe/gather tree) — no source folder in Gallery';
        }
        pickBtn.onclick = () => {
          const fresh = !v;
          if (v === 'kept') { unPickNoRender(m); } else if (!v) { setVerdict(m.path, 'kept'); }
          trace(`zoom pick idx=${idx + 1} verdict=${verdictOf(m)}`);
          if (fresh && autoAdvanceOn()) advance();
          else paint();
        };
        rejBtn.onclick = () => {
          const fresh = !v;
          if (v === 'rejected') { setVerdict(m.path, null); }
          else if (!v) { setVerdict(m.path, 'rejected'); }
          trace(`zoom reject idx=${idx + 1} verdict=${verdictOf(m)}`);
          if (fresh && autoAdvanceOn()) advance();
          else paint();
        };
        deferBtn.onclick = () => {
          if (v === 'deferred') { setVerdict(m.path, null); }   // un-defer
          else if (!v) { setVerdict(m.path, 'deferred'); }      // defer
          trace(`zoom defer idx=${idx + 1} verdict=${verdictOf(m)}`);
          paint();   // deferral is not a resolution — never auto-advance
        };
        oddsBtn.onclick = () => {
          const fresh = !v;
          if (v === 'odds') { setVerdict(m.path, null); }   // un-odds
          else if (!v) { setVerdict(m.path, 'odds'); }      // odds
          trace(`zoom odds idx=${idx + 1} verdict=${verdictOf(m)}`);
          // an exclusion IS a resolution (2026-12-10): it participates in
          // member-level auto-advance exactly like Keep/Reject. Defer
          // remains the only verdict that stays put.
          if (fresh && autoAdvanceOn()) advance();
          else paint();
        };
        dots.innerHTML = '';
        list.forEach((mm, i) => {
          const d = document.createElement('span');
          const vv = verdictOf(mm);
          d.className = 'ss-dot' + (vv ? ` ${DRAFT_CLASSES[vv]}` : '');
          if (i === idx) d.style.outline = '2px solid #d4d4e0';
          else if (mm === pinned) d.style.outline = '2px solid #e8a13a';  // ring on pinned
          else d.style.outline = '';
          d.title = mm.name;
          dots.appendChild(d);
        });
        paintThumbStrip();
      };
      // verdict helpers that DON'T re-render the spread (which would wipe
      // this overlay); draft mutation only, origin re-renders on exit.
      // (setVerdict persists the mark; it renders nothing itself.)
      function unPickNoRender(m) {
        setVerdict(m.path, null);
      }
      const setZoomMode = (mode) => {
        if (mode === zoomMode) return;
        zoomMode = mode;
        list = zoomMembers(current.members, draft ? draft.verdicts : {}, zoomMode);
        idx = 0;
        trace(`zoom mode → ${zoomMode} (${list.length} members)`);
        modeBtns.forEach(b => b.classList.toggle('active', b.dataset.zm === zoomMode));
        paint();
      };
      const modeBtns = ZOOM_MODES.map(mode => {
        const b = document.createElement('button');
        b.className = 'ee-btn zoom-mode-btn';
        b.dataset.zm = mode;
        b.style.minHeight = '40px';
        b.style.minWidth = '40px';
        b.textContent = mode[0].toUpperCase() + mode.slice(1);
        b.title = `zoom cycles ${mode} members only`;
        b.addEventListener('click', () => setZoomMode(mode));
        return b;
      });
      modeBtns.forEach(b => b.classList.toggle('active', b.dataset.zm === zoomMode));
      const jumpTwin = () => {
        const m = list[idx];
        const tw = m && twinMap.get(m.path);
        if (!tw) return;
        const ti = list.findIndex(x => x.path === tw.twin);
        if (ti < 0) return;
        idx = ti;
        trace(`zoom twin jump → ${idx + 1} (${tw.kind})`);
        paint();
      };
      // advance: next unhandled member of the visited set (wraps; stays
      // put when everything visible is handled) — then repaint via paint().
      const advance = () => {
        const ni = nextUnhandled(list, draft ? draft.verdicts : {}, idx);
        if (ni >= 0) idx = ni;
        paint();
      };
      const cycle = (dir) => {
        idx = (idx + dir + list.length) % list.length;
        trace(`zoom cycle → ${idx + 1}/${list.length}`);
        paint();
      };
      prev.addEventListener('click', () => cycle(-1));
      next.addEventListener('click', () => cycle(1));
      // ── CONTAINED PINCH-ZOOM (Bug 5, 2026-11-24) ──
      // Two-finger pinch scales ONLY the stage image (CSS transform on
      // the img, clamped 1–3×, pan clamped to the stage) — it can never
      // escape the viewport or shrink the layout to thumbnail scale. The
      // overlay itself has touch-action:none, so the browser's page
      // pinch-zoom never fires from a gesture starting inside it. The
      // transform persists across members (same region, next twin);
      // Reset view (button / R) restores the fit view without leaving
      // the family.
      let viewScale = 1, viewTx = 0, viewTy = 0;
      const applyView = () => {
        const t = `translate(${viewTx}px, ${viewTy}px) scale(${viewScale})`;
        img.style.transform = t;
        pinImg.style.transform = t;
        resetChip.style.display = viewScale > 1.001 ? '' : 'none';
      };
      const resetView = () => {
        viewScale = 1; viewTx = 0; viewTy = 0;
        applyView();
        trace('zoom reset view');
      };
      const clampView = () => {
        viewScale = Math.max(1, Math.min(3, viewScale));
        // Pan clamp from the RENDERED (letterboxed) image dims, not the
        // stage box — the letterboxed axis used to over-pan into empty
        // stage. Falls back to stage dims before the image loads.
        const vis = showingPinned && pinned ? pinImg : img;
        const sw = stage.clientWidth, sh = stage.clientHeight;
        let rw = sw, rh = sh;
        if (vis.naturalWidth && vis.naturalHeight && sw && sh) {
          const fit = Math.min(sw / vis.naturalWidth, sh / vis.naturalHeight);
          rw = vis.naturalWidth * fit;
          rh = vis.naturalHeight * fit;
        }
        const mx = Math.max(0, (rw * viewScale - sw) / 2);
        const my = Math.max(0, (rh * viewScale - sh) / 2);
        viewTx = Math.max(-mx, Math.min(mx, viewTx));
        viewTy = Math.max(-my, Math.min(my, viewTy));
      };
      const resetBtn = document.createElement('button');
      resetBtn.className = 'ee-btn';
      resetBtn.id = 'ss-zoom-reset';
      resetBtn.style.minHeight = '32px';
      resetBtn.dataset.kbd = 'R';
      resetBtn.title = 'reset the image view (R) — stays in this family';
      resetBtn.textContent = '⟲ Reset view';
      resetBtn.addEventListener('click', resetView);
      resetChip.addEventListener('click', resetView);
      // swipe: left/right = cycle, down = dismiss, tap = flip. Pointer based,
      // touch-action:none on the stage — no page-scroll fight.
      // (2026-10-08m step 3: tap-to-pick REMOVED — tap now flips pinned/
      // current; verdicts only via the ≥44px Pin/Pick/Reject buttons.)
      const pointers = new Map();   // pointerId -> {x, y}
      let pinch = null;             // {d0, mx0, my0, scale0, tx0, ty0} | null
      let pinched = false;          // a pinch happened this gesture: suppress tap/swipe
      let down = null;
      stage.addEventListener('pointerdown', e => {
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        if (pointers.size === 2) {
          const [p, q] = [...pointers.values()];
          pinch = { d0: Math.hypot(p.x - q.x, p.y - q.y) || 1,
                    mx0: (p.x + q.x) / 2, my0: (p.y + q.y) / 2,
                    scale0: viewScale, tx0: viewTx, ty0: viewTy };
          pinched = true;
          down = null;   // a pinch is not a swipe origin
        } else if (pointers.size === 1) {
          down = { x: e.clientX, y: e.clientY, t: Date.now(), moved: false };
        }
        try { stage.setPointerCapture(e.pointerId); } catch (_) {}
      });
      stage.addEventListener('pointermove', e => {
        if (!pointers.has(e.pointerId)) return;
        pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
        if (pinch && pointers.size === 2) {
          const [p, q] = [...pointers.values()];
          const d = Math.hypot(p.x - q.x, p.y - q.y);
          viewScale = pinch.scale0 * (d / pinch.d0);
          viewTx = pinch.tx0 + ((p.x + q.x) / 2 - pinch.mx0);
          viewTy = pinch.ty0 + ((p.y + q.y) / 2 - pinch.my0);
          clampView();
          applyView();
          return;
        }
        if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > 12) down.moved = true;
      });
      const endPointer = (e) => {
        pointers.delete(e.pointerId);
        if (pointers.size < 2) pinch = null;
      };
      stage.addEventListener('pointerup', e => {
        endPointer(e);
        if (!down) { if (!pointers.size) pinched = false; return; }
        const dx = e.clientX - down.x, dy = e.clientY - down.y;
        const tap = !down.moved && !pinched && Date.now() - down.t < 500;
        const wasPinch = pinched;
        down = null;
        if (!pointers.size) pinched = false;
        if (wasPinch) return;   // a pinch never cycles/dismisses/flips
        if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) {
          cycle(dx < 0 ? 1 : -1);
        } else if (dy > 80) {
          dismiss();
        } else if (tap && !e.target.closest('button')) {
          flip();
        }
      });
      stage.addEventListener('pointercancel', endPointer);
      stage.append(img, pinImg, curBadge, pinBadge, prev, next, dots, tools,
        resetChip, flipBtn);
      tools.append(pinBtn, pickBtn, rejBtn, deferBtn, oddsBtn, sourceBtn);
      top.append(back, ...modeBtns, info, twinChip, pinInfo, autoBtn, resetBtn,
        surveyBtn,
        kbdLegendBtn([
          ['←/→', 'cycle members'],
          ['A', 'pick this member'],
          ['F', 'reject this member'],
          ['D', 'defer this member'],
          ['q/Q', 'odds — not a duplicate'],
          ['P', 'pin / unpin'],
          ['Space', 'flip pinned ↔ current'],
          ['T', 'jump to the twin'],
          ['S', 'survey grid'],
          ['R', 'reset the image view'],
          ['C', 'commit & next family'],
          ['Esc', 'back'],
        ]));
      const countLine = document.createElement('div');
      countLine.style.cssText = 'display:flex;gap:10px;align-items:center;justify-content:center;flex-shrink:0;';
      // zoom mirror (2026-12-10): FaceCycle send lives beside commit — no
      // dismiss-overlay round trip per family.
      const zoomFc = document.createElement('button');
      zoomFc.id = 'ss-zoom-facecycle';
      zoomFc.className = 'ee-btn';
      zoomFc.style.minHeight = '44px';
      zoomFc.disabled = true;
      countLine.append(zoomFc, commitNext, count);
      const pStrip = proposalStrip();
      ov.append(top, ...(pStrip ? [pStrip] : []), stage, thumbStrip, countLine);
      el.detail.appendChild(ov);
      paint();
    }

    function openSurvey() {
      closeSurvey();
      // zoom-first entry (2026-10-08p): the auto-opened zoom overlay must
      // not linger beneath a survey opened from the spread/zoom toggle —
      // stale duplicate #ss-zoom ids break Esc/back disambiguation.
      el.detail.querySelector('#ss-zoom')?.remove();
      surveyFocus = 0;
      meldSel.clear();      // meld selection is per survey visit
      meldMode = false;
      const ov = document.createElement('div');
      ov.className = 'ss-overlay';
      ov.id = 'ss-survey';
      const top = document.createElement('div');
      top.className = 'ss-ov-top';
      const info = document.createElement('span');
      info.textContent = `Survey — all ${current.members.length} members · tap an image to inspect`;
      const close = document.createElement('button');
      close.className = 'ee-btn';
      close.textContent = '✕ Back to stack';
      close.dataset.kbd = 'Esc';
      close.addEventListener('click', () => { closeSurvey(); renderSpread(); });
      // ── MELD SELECT (2026-10-08g): multi-select members as merge
      // candidates — orthogonal to keep/reject verdicts. 1..8 cap reused
      // from the gallery handoff planner. On 'Meld these' the batch hands
      // off to FaceCycle with the family context; Save back there collapses
      // the group. This IS the dupe→FaceCycle handoff — no separate
      // non-meld path (operator decision, 2026-10-08).
      const meldBtn = document.createElement('button');
      meldBtn.className = 'ee-btn';
      meldBtn.id = 'ss-meld-mode';
      meldBtn.textContent = '⑂ Meld select';
      meldBtn.title = 'multi-select members to blend into one in FaceCycle';
      top.appendChild(meldBtn);
      const grid = document.createElement('div');
      grid.className = 'ss-survey-grid';
      current.members.forEach((m, i) => {
        const cell = document.createElement('div');
        const v = verdictOf(m);
        cell.className = 'ss-cell' + (v ? ` ${DRAFT_CLASSES[v]}` : '');
        const img = document.createElement('img');
        img.loading = 'lazy';
        setImg(img, m);
        const nm = document.createElement('div');
        nm.className = 'nm';
        nm.textContent = m.name;
        // no overlay icon — the whole cell is the tap target; near-twin
        // differences live in exactly the pixels an icon used to cover.
        cell.addEventListener('click', () => {
          if (meldMode) { toggleMeldSel(m, cell); return; }
          openZoom(i, 'survey');
        });
        cell.append(img, nm);
        grid.appendChild(cell);
      });
      // meld action bar (bottom, 40px touch targets)
      const bar = document.createElement('div');
      bar.className = 'ss-meld-bar';
      bar.id = 'ss-meld-bar';
      bar.style.display = 'none';
      const meldGo = document.createElement('button');
      meldGo.className = 'ee-btn primary';
      meldGo.id = 'ss-meld-go';
      meldGo.textContent = 'Meld these (0)';
      meldGo.disabled = true;
      meldGo.addEventListener('click', doMeldHandoff);
      const meldExit = document.createElement('button');
      meldExit.className = 'ee-btn';
      meldExit.textContent = 'Exit meld select';
      meldExit.addEventListener('click', () => {
        meldMode = false; meldSel.clear(); paintMeldBar();
        grid.querySelectorAll('.ss-cell.meldsel').forEach(c => c.classList.remove('meldsel'));
      });
      bar.append(meldGo, meldExit);
      meldBtn.addEventListener('click', () => {
        meldMode = !meldMode;
        paintMeldBar();
      });
      top.append(info, close,
        kbdLegendBtn([
          ['←/→/↑/↓', 'move the focus cell'],
          ['Enter / Space', 'inspect the focused cell'],
          ['Esc', 'back to spread'],
        ]));
      ov.append(top, grid, bar);
      el.detail.appendChild(ov);
      paintSurveyFocus();
    }
    function toggleMeldSel(m, cell) {
      if (meldSel.has(m.path)) { meldSel.delete(m.path); cell.classList.remove('meldsel'); }
      else { meldSel.add(m.path); cell.classList.add('meldsel'); }
      paintMeldBar();
    }
    function paintMeldBar() {
      const bar = el.detail.querySelector('#ss-meld-bar');
      if (!bar) return;
      bar.style.display = meldMode ? 'flex' : 'none';
      const go = bar.querySelector('#ss-meld-go');
      const n = meldSel.size;
      go.textContent = `Meld these (${n})`;
      go.disabled = !meldMode || n < 1 || n > 8;
    }
    // Hand the meld batch to FaceCycle through the SAME jailed-url planner
    // and event the gallery multi-select handoff uses, plus the family
    // context Save back needs. Dupe thumbs/files serve via /api/dupe —
    // FaceCycle fetches either URL shape identically.
    function doMeldHandoff() {
      const members = current.members.filter(m => meldSel.has(m.path));
      if (members.length < 1 || members.length > 8) return;
      const familyId = current.id;
      const memberPaths = members.map(m => m.path);
      window.dispatchEvent(new CustomEvent('ellieedit:activate',
        { detail: { name: 'facecycle' } }));
      window.dispatchEvent(new CustomEvent('ellieedit:facecycle-handoff', {
        detail: {
          urls: members.map(m => `/api/dupe/file?path=${encodeURIComponent(m.path)}`),
          names: members.map(m => m.name),
          meld: { family: familyId, members: memberPaths },
          provenance: { kind: 'dupe', family: familyId, paths: memberPaths },
        },
      }));
    }
    function closeSurvey() { el.detail.querySelector('#ss-survey')?.remove(); }

    // ── SIFT view (2026-10-08c) — keep-K-of-N over the family. Same draft
    // state as the spread (verdicts + picks); marks persist per-mark (Bug 4).
    // Shows members that are NOT rejected (unhandled + kept) as a grid;
    // tap toggles keep with an ordinal badge; ✕ rejects individually;
    // 'Reject the rest' sweeps all unhandled non-kept members to rejected.
    // Exit ('back to stack') restores the spread with the draft intact.
    let siftFocus = 0;   // keyboard-highlighted cell index in the sift grid
    function siftMembers() {
      return current.members.filter(m => verdictOf(m) !== 'rejected');
    }
    function openSift() {
      closeSift();
      trace('sift enter');
      siftFocus = 0;
      const ov = document.createElement('div');
      ov.className = 'ss-overlay';
      ov.id = 'ss-sift';
      const top = document.createElement('div');
      top.className = 'ss-ov-top';
      const info = document.createElement('span');
      info.textContent = 'Sift — tap to keep (ordered picks) · ✕ rejects · same draft';
      const close = document.createElement('button');
      close.className = 'ee-btn';
      close.textContent = '✕ Back to stack';
      close.dataset.kbd = 'Esc';
      close.addEventListener('click', () => { closeSift(); renderSpread(); });
      const grid = document.createElement('div');
      grid.className = 'ss-sift-grid';
      grid.id = 'ss-sift-grid';
      const bar = document.createElement('div');
      bar.className = 'ss-sift-bar';
      const count = document.createElement('span');
      count.className = 'keep-count';
      const sweep = document.createElement('button');
      sweep.className = 'ee-btn sweep';
      sweep.id = 'ss-sift-sweep';
      const note = document.createElement('span');
      note.className = 'note';
      note.textContent = 'state-in-layout: keeps + counter stay visible here; marks save as you go';
      sweep.addEventListener('click', () => {
        try {
          const n = unhandled().length;
          for (const m of unhandled()) draft.verdicts[m.path] = 'rejected';
          trace(`sift sweep — rejected ${n} remainder`);
          persistDraft();   // one POST for the bulk action
          renderSiftBody();
        } catch (err) {
          job(`sift sweep: ${err.message}`, 'err');
          console.error('sift sweep failed', err);
        }
      });
      bar.append(count, sweep, note);
      top.append(info, close, kbdLegendBtn([
        ['←/→/↑/↓', 'move the focus cell'],
        ['Enter / P', 'toggle keep on the focused cell'],
        ['F', 'reject the focused cell'],
        ['Esc', 'back to stack'],
      ]));
      ov.append(top, grid, bar);
      el.detail.appendChild(ov);
      renderSiftBody();
    }
    function closeSift() { el.detail.querySelector('#ss-sift')?.remove(); }

    function renderSiftBody() {
      const grid = el.detail.querySelector('#ss-sift-grid');
      const ov = el.detail.querySelector('#ss-sift');
      if (!grid || !ov) return;
      const mem = siftMembers();
      const keeps = draft.picks.length;
      const count = ov.querySelector('.keep-count');
      const sweep = ov.querySelector('#ss-sift-sweep');
      count.textContent = `${keeps} kept of ${current.members.length}`;
      sweep.textContent = 'Reject the rest';
      sweep.disabled = !unhandled().length;
      grid.innerHTML = '';
      mem.forEach((m, i) => {
        const v = verdictOf(m);
        const cell = document.createElement('div');
        cell.className = 'ss-cell' + (v === 'kept' ? ' keep' : v ? ` ${DRAFT_CLASSES[v]}` : '');
        const img = document.createElement('img');
        img.loading = 'lazy';
        setImg(img, m);
        const nm = document.createElement('div');
        nm.className = 'nm';
        nm.textContent = m.name;
        cell.append(img, nm);
        if (v === 'kept') {
          const ord = document.createElement('span');
          ord.className = 'ord-badge';
          const rank = draft.picks.indexOf(m.path) + 1;
          ord.textContent = rank === 1 ? '1st' : rank === 2 ? '2nd'
            : rank === 3 ? '3rd' : `${rank}th`;
          cell.appendChild(ord);
        } else if (!v) {
          const rej = document.createElement('button');
          rej.className = 'sift-rej';
          rej.textContent = '✕';
          rej.title = `reject ${m.name}`;
          rej.addEventListener('click', e => {
            e.stopPropagation();
            try {
              setVerdict(m.path, 'rejected');   // persists; no spread render
              trace(`sift reject ${m.name}`);
              renderSiftBody();
            }
            catch (err) { job(`sift reject: ${err.message}`, 'err'); console.error('sift reject failed', err); }
          });
          cell.appendChild(rej);
        }
        cell.addEventListener('click', () => {
          try {
            // draft mutation ONLY — renderSpread would wipe this overlay.
            if (v === 'kept') {
              setVerdict(m.path, null);
            } else if (!v) {
              setVerdict(m.path, 'kept');
            }
            trace(`sift toggle ${m.name} → ${verdictOf(m) || 'unhandled'}`);
            renderSiftBody();
          } catch (err) {
            job(`sift toggle: ${err.message}`, 'err');
            console.error('sift toggle failed', err);
          }
        });
        grid.appendChild(cell);
      });
      siftFocus = Math.max(0, Math.min(siftFocus, mem.length - 1));
      paintSiftFocus();
    }

    function paintSiftFocus() {
      const cells = el.detail.querySelectorAll('#ss-sift-grid .ss-cell');
      cells.forEach((c, i) => c.classList.toggle('kbd-focus', i === siftFocus));
      cells[siftFocus]?.scrollIntoView({ block: 'nearest' });
    }
    function siftStep(key) {
      const cells = [...el.detail.querySelectorAll('#ss-sift-grid .ss-cell')];
      if (!cells.length) return;
      const top0 = cells[0].offsetTop;
      const cols = Math.max(1, cells.filter(c => c.offsetTop === top0).length);
      const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols };
      siftFocus = Math.max(0, Math.min(cells.length - 1, siftFocus + (moves[key] || 0)));
      paintSiftFocus();
    }
    function siftToggleFocused() {
      const m = siftMembers()[siftFocus];
      if (!m) return;
      const v = verdictOf(m);
      // draft mutation ONLY — doPick/doReject re-render the spread, which
      // wipes this overlay; sift re-renders its own body instead.
      if (v === 'kept') {
        setVerdict(m.path, null);
      } else if (!v) {
        setVerdict(m.path, 'kept');
      }
      trace(`sift kbd toggle ${m.name} → ${verdictOf(m) || 'unhandled'}`);
      renderSiftBody();
    }
    function siftRejectFocused() {
      const m = siftMembers()[siftFocus];
      if (!m || verdictOf(m)) return;
      setVerdict(m.path, 'rejected');   // persists; sift re-renders its own body
      trace(`sift kbd reject ${m.name}`);
      renderSiftBody();
    }

    function toolBtn(txt, title, fn) {
      const b = document.createElement('button');
      b.className = 'ss-tool';
      b.textContent = txt;
      b.title = title;
      b.addEventListener('click', e => { e.stopPropagation(); fn(); });
      return b;
    }

    // Champion gestures: tap=pick, swipe-down=reject, long-press=menu,
    // buttons for reject + full-size (pilot both reject controls).
    function bindChampionGestures(champ, m) {
      let press = null, lpTimer = null;
      const clear = () => { if (lpTimer) { clearTimeout(lpTimer); lpTimer = null; } };
      champ.addEventListener('pointerdown', e => {
        if (e.target.closest('button')) return;
        press = { x: e.clientX, y: e.clientY, dy: 0, moved: false, menuFired: false };
        try { champ.setPointerCapture(e.pointerId); } catch (_) {}
        clear();
        lpTimer = setTimeout(() => {
          if (press && !press.moved) {
            press.menuFired = true;
            const r = champ.getBoundingClientRect();
            openMenu(r.left + r.width / 2, r.top + 20);
          }
        }, 500);
      });
      champ.addEventListener('pointermove', e => {
        if (!press) return;
        const dy = e.clientY - press.y;
        const dx = e.clientX - press.x;
        if (Math.hypot(dx, dy) > 10) {
          press.moved = true;
          clear();
        }
        if (dy > 0) {
          press.dy = dy;
          champ.style.transform = `translateY(${Math.min(dy, 200)}px) rotate(${dy / 40}deg)`;
          champ.style.opacity = String(Math.max(0.3, 1 - dy / 260));
        }
      });
      const finish = (e, cancelled) => {
        if (!press) return;
        const { dy, moved, menuFired } = press;
        press = null;
        clear();
        champ.style.transform = '';
        champ.style.opacity = '';
        if (cancelled || menuFired) return;
        if (dy > 80 && moved) { doReject(m); return; }
        if (!moved) doPick(m);
      };
      champ.addEventListener('pointerup', e => finish(e, false));
      champ.addEventListener('pointercancel', e => finish(e, true));
    }

    // Picks-strip drag reorder: pointerdown on a chip → track x → live swap.
    function bindChipDrag(chip, path) {
      let drag = null;
      chip.addEventListener('pointerdown', e => {
        drag = { startX: e.clientX, dx: 0, moved: false };
        try { chip.setPointerCapture(e.pointerId); } catch (_) {}
        e.preventDefault();
      });
      chip.addEventListener('pointermove', e => {
        if (!drag) return;
        drag.dx = e.clientX - drag.startX;
        if (Math.abs(drag.dx) > 6) drag.moved = true;
        if (drag.moved) {
          chip.style.transform = `translateX(${drag.dx}px)`;
          chip.style.zIndex = '5';
          const strip = chip.parentElement;
          const chips = [...strip.querySelectorAll('.ss-pick-chip')]
            .filter(c => c !== chip);
          const target = chips.find(c => {
            const r = c.getBoundingClientRect();
            return e.clientX >= r.left && e.clientX <= r.right;
          });
          if (target) {
            const from = draft.picks.indexOf(path);
            const to = draft.picks.indexOf(target.dataset.path);
            draft.picks.splice(from, 1);
            draft.picks.splice(to, 0, path);
            renderStripOnly();
            // keep dragging the same chip (it was re-rendered)
            const nue = strip.querySelector(`.ss-pick-chip[data-path="${CSS.escape(path)}"]`);
            if (nue) { drag.startX = e.clientX; drag.dx = 0; }
          }
        }
      });
      const end = (cancelled) => {
        if (!drag) return;
        const tap = !drag.moved && !cancelled;
        drag = null;
        renderStripOnly();
        if (tap) unPick(current.members.find(m => m.path === path));
      };
      chip.addEventListener('pointerup', () => end(false));
      chip.addEventListener('pointercancel', () => end(true));
    }

    function renderStripOnly() {
      const strip = el.detail.querySelector('#ss-strip');
      if (!strip) return renderSpread();
      const lbl = strip.querySelector('.lbl');
      strip.innerHTML = '';
      strip.appendChild(lbl);
      const ps = picks();
      if (draft.melded) {
        const a = current.members.find(m => m.path === draft.melded[0]);
        const b = current.members.find(m => m.path === draft.melded[1]);
        if (a && b) {
          const chip = document.createElement('div');
          chip.className = 'ss-meld-chip';
          chip.title = 'Melded pair — tap to undo';
          const ia = document.createElement('img'); setImg(ia, a);
          const ib = document.createElement('img'); setImg(ib, b);
          const t = document.createElement('span');
          t.textContent = 'meld';
          t.style.cssText = 'font-size:11px;color:#7ab8e8;';
          chip.append(ia, ib, t);
          chip.addEventListener('click', () => {
            draft.melded.forEach(p => delete draft.verdicts[p]);
            draft.melded = null;
            persistDraft();   // one POST for the undo action
            renderSpread();
          });
          strip.appendChild(chip);
        }
      }
      if (!ps.length && !draft.melded) {
        const n = document.createElement('span');
        n.className = 'ss-empty-note';
        n.textContent = 'tap the big card to pick it';
        strip.appendChild(n);
      }
      ps.forEach((m, i) => {
        const chip = document.createElement('div');
        chip.className = 'ss-pick-chip';
        chip.dataset.path = m.path;
        chip.title = `pick #${i + 1} — drag to reorder, tap to un-pick`;
        const img = document.createElement('img');
        setImg(img, m);
        const ord = document.createElement('span');
        ord.className = 'ord';
        ord.textContent = `#${i + 1}`;
        chip.append(img, ord);
        bindChipDrag(chip, m.path);
        strip.appendChild(chip);
      });
    }

    function renderSpread() {
      if (!current || committed) return;
      closeMenu();
      if (fcFamily !== current.id) refreshFacecycle(); else updateFacecycleBtn();
      const champ = championMember();
      if (!champ) return;
      el.detail.innerHTML = '';

      // header
      const head = document.createElement('div');
      head.className = 'ss-header';
      const pk = picks().length, rj = rejectedMembers().length, uh = unhandled().length;
      const marked = current.members.length - uh;
      const dots = current.members.map(m => {
        const v = verdictOf(m);
        return `<span class="ss-dot ${v ? DRAFT_CLASSES[v] : ''}" title="${m.name}${v ? ' · ' + v : ''}"></span>`;
      }).join('');
      head.innerHTML =
        `<span class="fam-id">${current.id}</span>` +
        `<span>${current.members.length} members</span>` +
        `<span class="verdict-tag kept">${pk} picked</span>` +
        `<span class="verdict-tag rejected">${rj} rejected</span>` +
        `<span>${uh} unhandled</span>` +
        `<span class="ss-progress" data-id="ss-progress">${marked} / ${current.members.length} marked</span>` +
        `<span class="ss-dots">${dots}</span>` +
        `<span class="ss-kbd-pos" id="ss-kbd-pos">⌨ ${current.members.indexOf(champ) + 1}/${current.members.length}</span>` +
        `<span class="ss-badge saved" id="ss-save-badge">${saveStateText()}</span>`;
      head.appendChild(kbdLegendBtn([
        ['←/→', 'cycle champion through challengers'],
        ['A', 'pick the champion'],
        ['F', 'reject the champion'],
        ['D', 'defer the champion'],
        ['q/Q', 'odds the champion — not a duplicate'],
        ['R', 'keyboard review mode — g/b/u per member'],
        ['Esc', 'back to families'],
      ]));
      if (finePointer) {
        const rv = document.createElement('button');
        rv.id = 'ss-review-btn';
        rv.className = 'ee-btn kbd-btn';
        rv.textContent = '⌨ Review';
        rv.dataset.kbd = 'R';
        rv.title = 'keyboard review mode: g keep · b reject · u unmark/defer · Enter commit & next';
        rv.addEventListener('click', toggleReviewMode);
        head.appendChild(rv);
      }
      el.detail.appendChild(head);

      // fan band
      const fan = document.createElement('div');
      fan.className = 'ss-fan';
      const fm = fanMembers();
      if (!fm.length) {
        const n = document.createElement('span');
        n.className = 'ss-empty-note';
        n.textContent = current.members.length === 1
          ? 'single member — pick or reject it below'
          : 'no challengers left — pick or reject the champion';
        fan.appendChild(n);
      }
      for (const m of fm) {
        const c = document.createElement('div');
        c.className = 'ss-fan-card';
        c.style.position = 'relative';
        c.title = `tap to duel the champion — ${m.name}`;
        const img = document.createElement('img');
        img.loading = 'lazy';
        setImg(img, m);
        const nm = document.createElement('div');
        nm.className = 'nm';
        nm.textContent = m.name;
        // prior-verdict history badge, if the operator has judged this
        // member before (signal chips, never auto-applied)
        const h = signals && signals.members[m.path];
        const ht = h && sigChipText(h);
        if (ht) {
          const badge = document.createElement('span');
          badge.className = 'sig-mini ' + (h.last === 'rejected' ? 'reject' : 'keep');
          badge.textContent = h.last === 'rejected' ? `✕${h.rejected}` : `✓${h.kept}`;
          badge.title = `prior verdicts: ${ht}`;
          c.appendChild(badge);
        }
        if (signals && signals.conflict_members.includes(m.path)) {
          const fl = document.createElement('span');
          fl.className = 'sig-mini';
          fl.style.color = '#e8c37a';
          fl.textContent = '⚡';
          fl.title = 'conflicts with hash tiers — see the signals bar';
          c.appendChild(fl);
        }
        c.append(img, nm);
        c.addEventListener('click', () => duel(m));
        fan.appendChild(c);
      }
      el.detail.appendChild(fan);

      // stage: champion + side controls
      const stage = document.createElement('div');
      stage.className = 'ss-stage';
      const big = document.createElement('div');
      big.className = 'ss-champ';
      const bigImg = document.createElement('img');
      bigImg.src = thumbUrl(champ.path);
      bigImg.alt = champ.name;
      const tools = document.createElement('div');
      tools.className = 'ss-champ-tools';
      tools.append(
        toolBtn('⤢', 'inspect full-size — cycle members, pick/reject in place',
                () => openZoom(current.members.indexOf(champ), 'spread')),
        toolBtn('☰', 'actions: meld / defer / reject remainder', (e) => {
          const r = e.target.getBoundingClientRect();
          openMenu(r.left, r.bottom + 6);
        }),
      );
      const nmBar = document.createElement('div');
      nmBar.className = 'nm';
      nmBar.textContent = `${champ.name}${verdictOf(champ) ? ' · ' + verdictOf(champ) : ''}`;
      big.append(bigImg, tools, nmBar);
      bindChampionGestures(big, champ);

      const side = document.createElement('div');
      side.className = 'ss-side';
      const rejBtn = document.createElement('button');
      rejBtn.id = 'ss-reject';
      rejBtn.className = 'ee-btn ss-reject';
      rejBtn.textContent = '✕ Reject';
      rejBtn.dataset.kbd = 'F';
      rejBtn.title = 'reject — or swipe the big card down';
      rejBtn.addEventListener('click', () => doReject(champ));
      const survBtn = document.createElement('button');
      survBtn.id = 'ss-survey-btn';
      survBtn.className = 'ee-btn';
      survBtn.textContent = '▦ Survey';
      survBtn.dataset.kbd = 'Esc';
      survBtn.title = 'spread all members into a grid (or pinch out)';
      survBtn.addEventListener('click', openSurvey);
      const siftBtn = document.createElement('button');
      siftBtn.id = 'ss-sift-btn';
      siftBtn.className = 'ee-btn';
      siftBtn.textContent = '⇅ Sift';
      siftBtn.title = 'keep-K-of-N pass over the whole family (same draft)';
      siftBtn.addEventListener('click', openSift);
      const hint = document.createElement('div');
      hint.className = 'ss-gesture-hint';
      hint.textContent = 'tap = pick · swipe down = reject · hold = menu · pinch out = survey';
      side.append(rejBtn, survBtn, siftBtn, hint);
      stage.append(big, side);
      el.detail.appendChild(stage);

      // discard row (face-down, tap to un-reject)
      const discard = document.createElement('div');
      discard.className = 'ss-discard';
      const dl = document.createElement('span');
      dl.className = 'lbl';
      dl.textContent = `rejected (${rejectedMembers().length}) — tap to undo`;
      discard.appendChild(dl);
      for (const m of rejectedMembers()) {
        const d = document.createElement('div');
        d.className = 'ss-dead';
        d.title = `rejected — tap to restore: ${m.name}`;
        const img = document.createElement('img');
        setImg(img, m);
        d.appendChild(img);
        d.addEventListener('click', () => unReject(m));
        discard.appendChild(d);
      }
      if (!rejectedMembers().length) {
        const n = document.createElement('span');
        n.className = 'ss-empty-note';
        n.textContent = 'none yet';
        discard.appendChild(n);
      }
      el.detail.appendChild(discard);

      // picks strip
      const strip = document.createElement('div');
      strip.className = 'ss-strip';
      strip.id = 'ss-strip';
      const sl = document.createElement('span');
      sl.className = 'lbl';
      sl.textContent = `picks (${pk}) — drag to reorder · tap to un-pick`;
      strip.appendChild(sl);
      el.detail.appendChild(strip);
      renderStripOnly();

      // pinch-out on the fan band opens survey
      let pinch = null;
      fan.addEventListener('touchstart', e => {
        if (e.touches.length === 2) {
          const [a, b] = e.touches;
          pinch = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        }
      }, { passive: true });
      fan.addEventListener('touchmove', e => {
        if (pinch && e.touches.length === 2) {
          const [a, b] = e.touches;
          const d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
          if (d / pinch > 1.4) { pinch = null; openSurvey(); }
        }
      }, { passive: true });
      fan.addEventListener('touchend', () => { pinch = null; }, { passive: true });

      // signals bar survives spread re-renders (renderSpread wipes
      // el.detail) — re-hung after every rebuild, suggestion state intact
      renderSignalsBar();
    }

    function renderCommitted(summary) {
      el.detail.innerHTML = '';
      const box = document.createElement('div');
      box.className = 'ss-committed';
      const big = document.createElement('div');
      big.className = 'big';
      big.textContent = '✓ Family committed';
      const sum = document.createElement('div');
      sum.className = 'sum';
      sum.textContent = summary;
      const dots = current.members.map(m => {
        const v = draft.verdicts[m.path];
        return `<span class="ss-dot ${v ? DRAFT_CLASSES[v] : ''}" title="${m.name}"></span>`;
      }).join('');
      const row = document.createElement('div');
      row.className = 'ss-dots';
      row.innerHTML = dots;
      const backBtn = document.createElement('button');
      backBtn.className = 'ee-btn primary';
      backBtn.textContent = '← Back to families';
      backBtn.addEventListener('click', () => renderList());
      // Frozen verdict badges (Task 4): read-only thumbs, verdict source =
      // the latest ledger entry (draft.verdicts was preloaded from it).
      const frozen = document.createElement('div');
      frozen.className = 'ss-survey-grid';
      frozen.style.cssText = 'flex:0 1 auto;max-height:46vh;width:100%';
      for (const m of current.members) {
        const v = draft.verdicts[m.path];
        const cell = document.createElement('div');
        cell.className = 'ss-cell' + (v ? ` ${DRAFT_CLASSES[v] || ''}` : '');
        cell.style.cursor = 'default';
        const img = document.createElement('img');
        setImg(img, m);
        const nm = document.createElement('div');
        nm.className = 'nm';
        const glyph = v === 'kept' ? '✓ ' : v === 'rejected' ? '✗ '
          : v === 'melded' ? '⑂ ' : v === 'deferred' ? '… ' : '';
        nm.textContent = glyph + m.name;
        cell.append(img, nm);
        frozen.appendChild(cell);
      }
      const reopen = document.createElement('button');
      reopen.className = 'ee-btn';
      reopen.id = 'ss-reopen';
      reopen.style.minHeight = '44px';
      reopen.textContent = '↺ Re-open for review';
      reopen.title = 'appends a new draft entry — old verdict history is never rewritten';
      reopen.addEventListener('click', async () => {
        try {
          await api(`/families/${current.id}/reopen`, { method: 'POST' });
          listDirty = true;
          window.dispatchEvent(new CustomEvent('ellieedit:pending-changed'));
          renderDetail(current.id);
        } catch (e) { job(`re-open: ${e.message}`, 'err'); }
      });
      box.append(big, sum, row, frozen, reopen, backBtn);
      // Meld result in place of the melded group (Save back flow): the
      // blend itself + which components collapsed into it.
      if (current.meld) {
        const mr = document.createElement('div');
        mr.className = 'ss-meld-result';
        const img = document.createElement('img');
        img.src = `/api/gallery/thumb?path=${encodeURIComponent(current.meld.result)}`;
        img.alt = current.meld.result;
        const tag = document.createElement('span');
        tag.className = 'tag';
        tag.textContent = `⑂ MELD RESULT — ${current.meld.members.length} members collapsed · ` +
          `${current.meld.result} (components queued for deletion)`;
        mr.append(img, tag);
        el.detail.appendChild(box);   // box must be a child before insertBefore
        el.detail.insertBefore(mr, box);
        return;
      }
      el.detail.appendChild(box);
    }

    async function renderDetail(fid) {
      const seq = ++viewSeq;
      detailPending = true;   // background list revalidation must not race us
      trace(`renderDetail(${fid}, seq=${seq})`);
      job('loading family…');
      try {
        const f = await api(`/families/${fid}`);
        if (seq !== viewSeq) { trace(`renderDetail(${fid}) stale — a newer render won`); detailPending = false; return; }
        current = f;
        committed = false;
        commitSummary = null;
        reviewMode = false;              // every new family opens in the spread/zoom
        sessionSeen.add(f.id);           // review-mode session progress
        // fresh family, fresh save display (the queue itself is untouched —
        // an in-flight POST from the previous family still completes).
        saveState = 'idle'; saveStamp = '';
        updateSaveBadge();
        // TWIN-CLEARING ORDER (2026-10-08m): applied once here, so spread,
        // survey, zoom and kbCycle all traverse nearest-hash-neighbors
        // first — twins get judged back-to-back.
        current.members = orderBySimilarity(f.members);
        twinMap = twinInfo(current.members, f.edges || []);
        // Restore a tab-switched draft, else start fresh.
        const saved = familyDrafts.get(fid);
        draft = saved ? { verdicts: { ...saved.verdicts },
                         picks: [...saved.picks], melded: saved.melded || null }
                      : { verdicts: {}, picks: [], melded: null };
        moveIntoFamily = false;   // per-family option — never leaks (2026-12-09)
        familyDrafts.delete(fid);
        loadSignals(fid);   // lazy, non-blocking — detail renders first
        // resolved families: pre-load existing verdicts as the committed truth
        for (const [p, v] of Object.entries(f.verdicts || {})) {
          if (v) draft.verdicts[p] = v;
          if (v === 'kept') draft.picks.push(p);
        }
        el.note.value = f.note || '';
        championIdx = 0;
        if (f.reopened && f.prior_verdicts) {
          // Re-opened for review (Task 4): the last committed verdicts seed a
          // fresh draft seeded from the prior verdicts; new marks persist
          // per-mark as they are made.
          for (const [p, v] of Object.entries(f.prior_verdicts)) {
            if (v && !draft.verdicts[p]) draft.verdicts[p] = v;
            if (v === 'kept' && !draft.picks.includes(p)) draft.picks.push(p);
          }
          job('re-opened — prior verdicts loaded as a draft · flip or commit');
        }
        if (f.state === 'resolved') {
          committed = true;
          const vs = draft.verdicts;
          const c = Object.values(vs).filter(x => x === 'kept').length;
          const r = Object.values(vs).filter(x => x === 'rejected').length;
          const mm = Object.values(vs).filter(x => x === 'melded').length;
          const df = Object.values(vs).filter(x => x === 'deferred').length;
          const oddsN = Object.values(vs).filter(x => x === 'odds').length;
          commitSummary =
            `saved verdict: ${c} kept · ${r} rejected · ${mm} melded · ${df} deferred` +
            (oddsN ? ` · ${oddsN} odds` : '');
        }
        el.list.classList.add('open');     // hide list (open = hidden)
        el.detail.classList.add('open');   // show detail
        el.bottom.style.display = 'flex';
        paintMass();   // mass bar/toggle never ride into detail
        el.scroll.scrollTop = 0;
      // ZOOM-FIRST ENTRY (2026-10-08p): opening a family lands directly in
      // the working zoom view. The spread DOM is still built underneath as
      // the zoom's 'back' origin; survey stays reachable from inside zoom
      // (▦ Survey toggle). The spread/survey are secondary views now —
      // never a mandatory intermediate step.
      el.commit.textContent = 'Commit & next family ›';
      el.commit.style.background = '';
      el.commit.style.borderColor = '';
      try {
        if (committed) renderCommitted(commitSummary);
        else {
          renderSpread();
          // Bug 6 resume: land on the first unmarked member. The draft
          // was seeded from the family's latest ledger entry above, so
          // this is the resume point across sessions — no localStorage.
          const firstOpen = current.members.findIndex(m => !draft.verdicts[m.path]);
          openZoom(firstOpen < 0 ? 0 : firstOpen, 'spread');
        }
      } catch (renderErr) {
          // red error panel INSIDE the detail — never a silent blank view
          console.error('dupe renderSpread failed', renderErr);
          trace(`renderSpread threw: ${renderErr.message}`);
          el.detail.innerHTML =
            `<div style="padding:16px;color:#e87a7a;font-size:13px;">` +
            `detail render failed: ${renderErr.message}</div>`;
        }
        trace(`detail open (list display=${getComputedStyle(el.list).display})`);
        job('');
      } catch (e) {
        trace(`renderDetail(${fid}) failed: ${e.message}`);
        job(`dupe: ${e.message}`, 'err');
        detailPending = false;
      }
    }

    el.back.addEventListener('click', () => {
      reviewMode = false;
      // Draft-loss report (2026-12-10): marks are ledgered per-mark, so the
      // in-session cache is safe to drop — but say so instead of looking
      // destructive.
      const d = current && familyDrafts.get(current.id);
      const nv = d && d.verdicts ? Object.keys(d.verdicts).length : 0;
      if (nv) job(`draft saved per-mark (${nv} marked) — resumable via re-open`, 'ok');
      familyDrafts.delete(current?.id);
      renderList();
    });

    // ── COMMIT (shared path, 2026-10-08m step 4) ── toCommitPayload()
    // builds the verdict POST body from the draft; commitFamily() sends it
    // (verdict + send-pending) and renders the committed view. window.confirm
    // is GONE: commit only queues to the reversible manifest — Esc/back
    // still backs out without committing, and Pending confirm remains the
    // only destructive endpoint.
    function toCommitPayload() {
      const payload = {
        members: draft.verdicts,
        note: el.note.value.trim(),
        // ADDITIVE rank payload (Sift, 2026-10-08c): 1-based order of the
        // picks. Server tolerates its absence; old clients never send it.
        ranks: Object.fromEntries(draft.picks.map((p, i) => [p, i + 1])),
      };
      // ADDITIVE proposal move option (2026-12-09): only sent when the
      // operator checked the box on the proposal panel.
      if (moveIntoFamily) payload.move_into_family = true;
      return payload;
    }

    async function commitFamily() {
      if (!current || committed) return false;
      const handled = draft.verdicts;
      const rejects = Object.values(handled).filter(v => v === 'rejected').length;
      const keeps = draft.picks.length;
      const melds = draft.melded ? 2 : 0;
      if (!Object.keys(handled).length) {
        job('nothing to commit — pick or reject at least one member', 'err');
        return false;
      }
      try {
        const data = await api(`/families/${current.id}/verdict`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(toCommitPayload()),
        });
        const ptext = proposalResultText(data && data.proposal);
        if (ptext) job(ptext, data.proposal.success ? 'ok' : 'err');
        let pendingNote = 'no rejects — ledger only';
        if (rejects) {
          const r = await api(`/families/${current.id}/send-pending`, { method: 'POST' });
          pendingNote = `pending: +${r.added} (${r.already_pending} already queued, ${r.missing} missing)`;
          window.dispatchEvent(new CustomEvent('ellieedit:pending-changed'));
        }
        committed = true;
        updateFacecycleBtn();   // sent-to-FaceCycle chrome hides on commit
        listDirty = true;   // listing state changed — next render refetches
        sessionResolved++;  // review-mode session counter (any commit path)
        const odds = Object.values(handled).filter(v => v === 'odds').length;
        commitSummary = `${pendingNote} · ${keeps} picked · ${melds} melded · ${rejects} rejected` +
          (odds ? ` · ${odds} odds` : '');
        renderCommitted(commitSummary);
        job(`committed — ${pendingNote}`, 'ok');
        return true;
      } catch (e) {
        job(`commit failed: ${e.message}`, 'err');
        return false;
      }
    }

    // Commit & next (unified primary action, 2026-10-08p): commit the
    // current family, show a brief visible confirmation on the SAME screen,
    // then open the next unresolved family — skipping families deferred
    // this session (client-side session set). Failure behavior: only a
    // successful (2xx) commit advances — a screen that does not advance
    // reads as not-committed. No next family → back to the browser grid.
    // Used by BOTH the bottom-right button (#dupe-commit) and the zoom C
    // shortcut / #ss-zoom-commit — same action in every state.
    // Advance-to-next helper (2026-12-10): shared by Commit & next and the
    // meld-saved fully-resolved path. Behavior identical to the original
    // commitAndNext loop: skip the just-committed family and any families
    // deferred this session; no next family → back to the browser grid.
    // Staleness guard: if the user navigated away while a commit/flash was
    // in flight (current null or a different family), no-op — never yank
    // the UI to a family they didn't ask for.
    async function advanceToNextFamily(fid) {
      if (!current || current.id !== fid) return;
      deferredFamilies.add(fid);
      job('loading next family…');
      try {
        let cursor = '';
        for (;;) {
          // tier filter threads through advance (2026-12-11): browsing
          // one tier exclusively must not advance out of it. (Source /
          // proposals scope still not threaded — snapshot advance is
          // the later phase that fixes ordering wholesale.)
          const data = await api(`/families?state=unresolved&tier=${tierFilter}&cursor=${encodeURIComponent(cursor)}`);
          const next = data.items.find(it =>
            it.id !== fid && !deferredFamilies.has(it.id));
          if (next) { await renderDetail(next.id); return; }
          if (!data.next_cursor) break;
          cursor = data.next_cursor;
        }
        job('no more unresolved families', 'ok');
        renderList();
      } catch (e) {
        job(`next family failed: ${e.message}`, 'err');
        renderList();
      }
    }

    async function commitAndNext() {
      const fid = current && current.id;
      if (!fid || committed) {
        // Reports over silence (2026-12-10): every guard says why it bailed.
        if (!fid) job('nothing to commit — no family open', 'err');
        else job('family already committed — open the next one', 'err');
        return;
      }
      const ok = await commitFamily();
      if (!ok) return;
      // COMMIT-ADVANCE FLASH: brief confirmation (2026-12-10: 800ms -> 200ms
      // — Alexander: the new flow makes state obvious, speed preferred).
      el.commit.textContent = '✓ committed — family cleared';
      el.commit.style.background = '#2e7d46';
      el.commit.style.borderColor = '#2e7d46';
      await new Promise(r => setTimeout(r, 200));
      await advanceToNextFamily(fid);
    }


    // AUTO-ADVANCE ON FULL RESOLUTION (2026-12-10): after any verdict mark
    // (keep/defer/reject/odds — the all-odds dissolve included), if every
    // member now has a verdict the family is fully handled: commit through
    // the SAME commitFamily path as Commit & next (odds exclusions and the
    // send-pending call for rejects fire naturally; all-odds has no rejects
    // so send-pending skips) and advance with the same flash. A partially
    // marked family NEVER advances — Pending sends stay an explicit gate.
    function familyFullyHandled() {
      return !!(current && draft && current.members.length &&
        current.members.every(m => draft.verdicts[m.path]));
    }
    function maybeAutoAdvance() {
      if (committed || !familyFullyHandled()) return;
      commitAndNext();
    }

    // Bottom-right primary: Commit & next family (2026-10-08p) — same
    // commitAndNext path as the zoom C shortcut, all states.
    el.commit.addEventListener('click', () => commitAndNext());

    // Diagnostics: surface thrown errors and unhandled rejections into the
    // status row so a silent blank grid can never happen again (iPad Safari).
    if (!window.__eeErrorHook) {
      window.__eeErrorHook = true;
      const show = (kind, msg) => {
        const st = document.querySelector('#dupe-status');
        if (st) st.textContent = `${kind}: ${msg}`;
        console.error(`[ellieedit ${kind}]`, msg);
      };
      window.addEventListener('error', e => show('error', e.message));
      window.addEventListener('unhandledrejection', e =>
        show('rejection', e.reason && e.reason.message || String(e.reason)));
    }

    panel.addEventListener('ellieedit:dupe-sync', () => renderList());
    // FaceCycle Save back: the blend landed, ledger + manifest updated
    // server-side — re-open the family so the result renders in place.
    window.addEventListener('ellieedit:dupe-meld-saved', e => {
      const fid = e.detail?.family;
      if (!fid) return;
      listDirty = true;   // ledger + manifest changed server-side
      // Save back returns to the Dupe module with the family's detail shown,
      // meld result in place of the group, ACCEPTED in the ledger.
      // The detail may have been torn down while FaceCycle was active
      // (current=null) — renderDetail re-opens it either way. A saved meld
      // is final ONLY when it fully resolved the family (send-and-go:
      // meld context is a FaceCycle work session — outstanding rejects
      // still need Commit & next to reach Pending, 2026-12-10).
      renderDetail(fid).then(async () => {
        if (!meldSaveCommitOwed(current)) {
          committed = true;
          // Clarity (2026-12-10): say WHY it's committed and WHEN — the
          // resolution happened at meld-save time, not at the click.
          commitSummary = 'FaceCycle meld saved — family fully resolved, nothing left to commit';
          job('✓ family resolved by the FaceCycle meld — no commit needed', 'ok');
          renderCommitted(commitSummary);
          // Auto-advance (2026-12-10): the meld-save IS the commit — same
          // flash and next-family advance as Commit & next. Staying on a
          // fully-resolved family's committed view is a dead end. The
          // helper's staleness guard no-ops if the user navigated away.
          const sfid = current && current.id;
          el.commit.textContent = '✓ committed — family cleared';
          el.commit.style.background = '#2e7d46';
          el.commit.style.borderColor = '#2e7d46';
          await new Promise(r => setTimeout(r, 200));
          await advanceToNextFamily(sfid);
        } else {
          job('meld saved — rejects still need Commit & next', 'ok');
        }
      }).catch(err => job(`meld re-open failed: ${err.message}`, 'err'));
    });
    window.addEventListener('ellieedit:tab-activated', e => {
      if (e.detail?.name !== 'dupe') return;
      // A family is open: stash its draft and leave the detail untouched —
      // re-rendering the list here used to wipe the in-progress verdict.
      if (current && !committed && draft) {
        familyDrafts.set(current.id, {
          verdicts: { ...draft.verdicts },
          picks: [...draft.picks],
          melded: draft.melded,
        });
        return;
      }
      if (!current) renderList();
    });
    renderStatus();
    renderList();
  },
});
