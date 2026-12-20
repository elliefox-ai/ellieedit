// Library module — browse promoted images (moved, never copied) with
// project tag chips + tag filter + Load more paging.
// Backend: /api/library/list|thumb|file|retag|pending-delete. Thumbnails
// reuse the same fingerprinted-thumb pipeline as gallery/dupe.
// Lightbox (2026-10-09e): thumbnails open the shared viewer experience —
// full image, nav within the filtered listing, Esc/backdrop close,
// tap/click nav zones or arrows to cycle (swipe removed 2026-11-16).
// Viewer bar: 🏷 retag (moved here from the cell) · ✎ send-to-update ·
// 🗑 delete (explicit confirm → /api/library/pending-delete: the file is
// MOVED to the deletion queue's pending area, never unlinked). No
// P-promote here — library items are already promoted.
import { registerModule } from '../shell.js';
import { createSendMenu } from '../components/send-menu.js';
import { fetchNames, openTagPicker, getLastTagSet, getSticky, setTags, quickTagPlan, rollbackToggle } from './work-tags.js';
import { createMoreButton } from './ee-more.js';
import { saveWorkflow } from './workflow-save.js';
import { isTypingTarget } from '../key-guards.js';
import { askTag, recordTags } from '../components/tag-picker.js';
import { buildListParams, countLine, sortParam } from './library-core.js';
import { planLibraryInsert, nameOf } from './listing-sync.js';
import { libraryDetails } from './viewer-details.js';
import { bindViewerZoom } from './zoom-viewer.js';
import { openSimilarOverlay, SIMILAR_CSS } from './similar-overlay.js';
import { openReplaceSheet, refreshReplacedImage, isReplaceSheetOpen } from './image-replace.js';
import { loadImageMetadata, renderPromptSection } from './image-metadata.js';
import { loadProvenance, renderProvenanceSearch, renderProvenanceSection } from './provenance.js';

const PAGE_SIZE = 40; // must match backend PAGE_SIZE for cursor math

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function pendingAge(mtime) {
  if (!mtime) return 'unknown age';
  const s = Date.now() / 1000 - mtime;
  if (s < 60) return 'just now';
  if (s < 3600) return Math.floor(s / 60) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  return Math.floor(s / 86400) + 'd ago';
}

function panelHTML() {
  return `
  <style>
${SIMILAR_CSS}
    .lib-viewer .ss-overlay { touch-action: auto; }
    .lib-viewer .ss-grid-cells { touch-action: pan-y; }
    .lib-header {
      padding: 10px 20px; background: #161628; border-bottom: 1px solid #2a2a44;
      display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    }
    .lib-header h1 { font-size: 17px; font-weight: 600; color: #e0e0f0; }
    .lib-status { font-size: 11px; color: #6c6c8e; flex: 1; }
    .lib-tags-min .lib-tags { display: none !important; }
    .lib-tags { display: flex; gap: 6px; flex-wrap: wrap; padding: 8px 16px;
      background: #12121f; border-bottom: 1px solid #2a2a44; }
    .lib-tag {
      background: #22223a; color: #c8c8e8; border: 1px solid #4a4a6c;
      border-radius: 12px; padding: 6px 14px; font-size: 12px; cursor: pointer;
      min-height: 32px;
    }
    .lib-tag.active { background: #3a3ab0; border-color: #7a7aff; color: #fff; }
    .lib-cell .lib-tagbtn { opacity: 0; }
    .lib-cell:hover .lib-tagbtn, .lib-cell .lib-tagbtn:focus-visible { opacity: 1; }
    @media (hover: none) { .lib-cell .lib-tagbtn { opacity: 0.85; } }
    .lib-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
      grid-auto-rows: 150px; gap: 8px; padding: 12px 16px; overflow-y: auto;
      flex: 1; align-content: start;
    }
    .lib-cell { position: relative; border-radius: 6px; overflow: hidden;
      background: #1a1a2e; cursor: pointer; }
    .lib-cell img { width: 100%; height: 120px; object-fit: contain; display: block; }
    /* Gallery-style thumb reveal (2026-10-29): skeleton shimmer until
      decoded, then a short fade — thumbnails never pop in raw. */
    .lib-cell.thumb-loading { background: linear-gradient(110deg, #1a1a2e 30%, #24243c 45%, #1a1a2e 60%); background-size: 200% 100%; animation: lib-shimmer 1.4s linear infinite; }
    .lib-cell.thumb-loading img { opacity: 0; }
    .lib-cell.thumb-loaded img { opacity: 1; transition: opacity 0.25s ease-in; }
    @keyframes lib-shimmer { from { background-position: 200% 0; } to { background-position: -200% 0; } }
    .lib-cell .lib-chips { display: flex; gap: 4px; flex-wrap: wrap; padding: 3px 5px; }
    .lib-cell .chip {
      background: #22223a; color: #a8b8ff; border-radius: 8px;
      font-size: 9px; padding: 1px 6px; border: 1px solid #4a4a6c;
    }
    .lib-cell .name {
      position: absolute; bottom: 0; left: 0; right: 0; padding: 2px 6px;
      background: rgba(0,0,0,0.55); color: #b0b0d0; font-size: 9px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none;
    }
    /* Version-family badge (Phase 0): finals that have an original. */
    .lib-cell .lib-fambadge {
      position: absolute; top: 4px; right: 4px; z-index: 2;
      background: rgba(20,20,40,0.8); color: #e8b84d; font-size: 13px;
      padding: 1px 6px; border-radius: 8px; border: 1px solid #4a4a6c;
    }
    .lib-foot { padding: 10px 16px; display: flex; justify-content: center;
      border-top: 1px solid #2a2a44; }
    .lib-foot .ee-btn { min-height: 44px; min-width: 160px; }
    /* Sets + subject/shot filters (2026-10-29): the set bar and filter
      row sit under the tag chips; the dashboard is the training-set
      balance view for the set currently open. */
    .lib-filters, .lib-setbar { display: flex; gap: 8px; flex-wrap: wrap;
      padding: 8px 16px; background: #12121f; border-bottom: 1px solid #2a2a44;
      align-items: center; }
    .lib-filters select, .lib-setbar select, .lib-filters input {
      background: #1d1d33; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 7px 8px; font-size: 12px; min-height: 40px; }
    .lib-filters input { flex: 1; min-width: 160px; }
    /* Provenance drawer (2026-12-16): mirror Gallery G10 — default
       closed on mobile AND desktop, grid keeps its space. */
    .lib-provdrawer { border-top: 1px solid #2a2a44; background: #12121f; }
    .lib-provdrawer[hidden] { display: none; }
    .lib-filters .ee-btn.toggled { background: #5b4a8a; border-color: #7a6aaa; color: #fff; }
    .lib-filters .prov-badge { background: #5b4a8a; color: #fff; font-size: 10px;
      padding: 1px 6px; border-radius: 8px; font-weight: 700; margin-left: 4px; }
    .lib-dash { padding: 10px 16px; background: #1a1a2e; border-bottom: 1px solid #2a2a44;
      font-size: 12px; color: #b0b0d0; line-height: 1.6; }
    .lib-dash b { color: #e0e0f0; }
    .lib-cell.selected { outline: 2px solid #7a7aff; outline-offset: -2px; }
    .lib-cell .sel { position: absolute; top: 4px; left: 4px; z-index: 2;
      width: 28px; height: 28px; border-radius: 6px; border: 1px solid #4a4a6c;
      background: rgba(20,20,40,0.85); color: #fff; font-size: 15px;
      line-height: 26px; text-align: center; cursor: pointer; }
    .lib-cell .rm { position: absolute; top: 4px; right: 4px; z-index: 2;
      width: 28px; height: 28px; border-radius: 6px; border: 1px solid #4a4a6c;
      background: rgba(20,20,40,0.85); color: #e87a7a; font-size: 14px;
      line-height: 26px; text-align: center; cursor: pointer; }
    /* touch: always visible, fat-finger sized (audit 2026-12-17 QW-4) */
    @media (hover: none) {
      .lib-cell .sel, .lib-cell .rm { opacity: 0.85; min-width: 44px; min-height: 44px;
        line-height: 42px; font-size: 17px; }
    }
    .lib-meta { display: none; position: absolute; inset: 0; z-index: 60;
      background: rgba(8,8,16,0.7); align-items: center; justify-content: center; }
    .lib-meta .box { background: #161628; border: 1px solid #4a4a6c; border-radius: 8px;
      padding: 16px; display: flex; flex-direction: column; gap: 10px; width: min(340px, 90vw); }
    .lib-meta .box label { font-size: 12px; color: #8a8aaa; display: flex;
      flex-direction: column; gap: 4px; }
    .lib-meta .box select, .lib-meta .box input { background: #1d1d33; color: #e0e0f0;
      border: 1px solid #4a4a6c; border-radius: 4px; padding: 7px 8px; font-size: 12px; min-height: 40px; }
    /* Always-there meta side panel (2026-10-29): filters and meta
      editing live here as clickable chips — tap to add, tap again
      to remove — instead of dropdowns and a dialog. */
    .lib-layout { display: flex; height: 100%; min-height: 0; }
    .lib-side { width: 280px; flex: 0 0 280px; overflow-y: auto; background: #12121f;
      border-right: 1px solid #2a2a44; padding: 12px; display: flex;
      flex-direction: column; gap: 18px; }
    .lib-main { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; position: relative; }
    .lib-sec { display: flex; flex-direction: column; gap: 8px; }
    .lib-sec h4 { margin: 0; font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase;
      color: #8a8aaa; font-weight: 600; }
    .lib-chiprow { display: flex; gap: 6px; flex-wrap: wrap; }
    .lib-sidechip { background: #22223a; color: #c8c8e8; border: 1px solid #4a4a6c;
      border-radius: 12px; padding: 6px 12px; font-size: 12px; cursor: pointer; min-height: 32px; }
    .lib-sidechip.active { background: #3a3ab0; border-color: #7a7aff; color: #fff; }
    .lib-sidechip.mixed { border-style: dashed; color: #e8b84d; }
    .lib-side input { background: #1d1d33; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 7px 8px; font-size: 12px; min-height: 40px; width: 100%; box-sizing: border-box; }
    .lib-side .note { font-size: 11px; color: #6c6c8e; line-height: 1.4; }
    .lib-pending-row { background: #1a1a2e; border: 1px solid #2a2a44; border-radius: 6px;
      padding: 8px; display: flex; flex-direction: column; gap: 4px; }
    .lib-pending-row .pname { font-size: 12px; color: #e0e0f0; word-break: break-all; }
    .lib-pending-row .pmeta { font-size: 11px; color: #8a8aaa; line-height: 1.4; }
    .lib-pending-row .ee-btn.danger.confirming { background: #6a2020; color: #ffd0d0;
      box-shadow: 0 0 8px rgba(220,60,60,0.6); }
    @media (max-width: 900px) {
      .lib-layout { flex-direction: column; }
      /* Mobile triage (2026-12-17): sort + refresh tuck into ⋯ More. */
      .lib-filters #lib-sort { display: none; }
      .lib-filters .ee-more-btn { display: inline-flex; }
      .lib-layout { flex-direction: column; }
      .lib-side { width: auto; flex: 0 0 auto; max-height: 42%; border-right: none;
        border-bottom: 1px solid #2a2a44; }
    }
    /* Lightbox viewer (2026-10-09e): same experience as the Gallery viewer */
    .lib-viewer {
      display: none; position: absolute; inset: 0; background: rgba(8,8,16,0.96);
      z-index: 50; flex-direction: column; touch-action: none;
    }
    .lib-viewer .bar {
      display: flex; align-items: center; gap: 10px; padding: 10px 16px;
      background: #161628; border-bottom: 1px solid #2a2a44; flex-wrap: wrap;
    }
    .lib-viewer .bar .fname { color: #b0b0d0; font-size: 12px; flex: 1;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .lib-viewer .details { padding: 6px 16px; color: #8a8aaa; font-size: 12px;
      background: #161628; border-bottom: 1px solid #2a2a44;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .lib-viewer .details:empty { display: none; }
    .lib-viewer .bar .ee-btn { min-height: 44px; }
    .lib-viewer .bar .ee-btn.danger { border-color: #7a3a3a; color: #e87a7a; }
    .lib-viewer .bar .ee-btn.danger.confirming {
      background: #6a2020; color: #ffd0d0; box-shadow: 0 0 8px rgba(220,60,60,0.6); }
    .lib-viewer .stage { position: relative; flex: 1; display: flex; align-items: center; justify-content: center;
      overflow: hidden; min-height: 0; touch-action: none; }
    .lib-viewer .stage img { max-width: 100%; max-height: 100%; object-fit: contain; touch-action: none; }
    .lib-viewer.zoomed .navzone { display: none; }
    .lib-viewer .gone-note {
      display: none; position: absolute; top: 50%; left: 50%; transform: translate(-50%,-50%);
      background: rgba(20,20,40,0.85); color: #b0b0d0; font-size: 14px;
      padding: 12px 20px; border-radius: 8px; border: 1px solid #4a4a6c;
      pointer-events: none;
    }
    /* Nav zones live inside the stage (2026-12-04): positioned
       against it, so they never cover the Prompt/Provenance
       sections below the stage — their Copy + expand controls
       were untappable behind the next zone. */
    .lib-viewer .navzone { position: absolute; top: 0; bottom: 0; width: 30%;
      display: flex; align-items: center; justify-content: center; font-size: 34px;
      color: rgba(255,255,255,0.25); cursor: pointer; user-select: none; -webkit-user-select: none;
      touch-action: none; }
    .lib-viewer .navzone:hover { color: rgba(255,255,255,0.6); }
    .lib-viewer .navzone.left { left: 0; }
    .lib-viewer .navzone.right { right: 0; }
  </style>
  <div style="height:100%;position:relative">
  <div class="lib-layout">
    <aside class="lib-side">
      <section class="lib-sec">
        <h4>Filter — tap to add, tap again to remove</h4>
        <span class="note">Subject</span>
        <div class="lib-chiprow" id="lib-subject"></div>
        <span class="note">Shot</span>
        <div class="lib-chiprow" id="lib-shot"></div>
        <button class="ee-btn" id="lib-clear-filters">Clear filters</button>
      </section>
      <section class="lib-sec">
        <h4>Meta — selected images</h4>
        <span class="note" id="lib-side-meta-status">Select images in the grid, then tap a chip below to set it on all of them. Tap an active chip again to remove it. No dropdowns, no dialog.</span>
        <span class="note">Subject</span>
        <div class="lib-chiprow" id="lib-side-meta-subject"></div>
        <span class="note">Shot</span>
        <div class="lib-chiprow" id="lib-side-meta-shot"></div>
        <span class="note">Figures</span>
        <div class="lib-chiprow" id="lib-side-meta-figures"></div>
        <span class="note">Detail</span>
        <input id="lib-side-detail" placeholder="e.g. woman, horse, car">
        <button class="ee-btn" id="lib-side-detail-save">Set detail on selected</button>
      </section>
      <section class="lib-sec">
        <h4>Sets</h4>
        <span class="note">Sets and the balance dashboard live in the bar above the grid. Add the selection to a set there, then watch its balance.</span>
      </section>
      <section class="lib-sec">
        <h4 id="lib-pending-title">Pending deletions (0)</h4>
        <span class="note">Deleted files are not gone — they sit here until purged. Restore puts one back at its exact original path. Purge deletes everything here permanently.</span>
        <div id="lib-pending" style="display:flex;flex-direction:column;gap:8px"></div>
        <button class="ee-btn danger" id="lib-pending-purge" style="display:none">Confirm purge</button>
      </section>
    </aside>
    <div class="lib-main">
    <div class="lib-header">
      <h1>Library <span style="color:#6c6c8e;font-weight:400;font-size:12px">promoted · moved, never copied</span></h1>
      <div class="lib-status" id="lib-status"></div>
      <button class="ee-btn" id="lib-toggle-tags" title="Minimize or show the tag/folder listing">🏷 Tags ▾</button>
    </div>
    <div class="lib-tags" id="lib-tags"></div>
    <div class="lib-filters" id="lib-filters">
      <input id="lib-search" placeholder="search name, detail, tag…">
      <select id="lib-sort" title="Sort — server-side, applies to the whole listing and its paging">
        <option value="new">Newest first</option>
        <option value="old">Oldest first</option>
        <option value="name">Name A→Z</option>
        <option value="name_desc">Name Z→A</option>
        <option value="tag">Tag A→Z</option>
      </select>
      <button class="ee-btn" id="lib-select">☐ Select</button>
      <button class="ee-btn" id="lib-prov-toggle" title="Open or close the provenance search panel">🔎 Provenance search <span class="prov-badge" id="lib-prov-count" hidden></span></button>
      <button class="ee-btn" id="lib-refresh" title="Check the current listing for new/removed files — cheap: does nothing when nothing changed, in-place update otherwise">⟳ Refresh</button>
    </div>
    <!-- Issue #14 A2: provenance search/browse — global across gallery
         banks + the library; opening a result views it here when it is
         a library file, else a new tab. Drawer default CLOSED
         (2026-12-16, mirrors Gallery G10) — images get the screen. -->
    <div class="lib-provdrawer" id="lib-provdrawer" hidden>
      <div id="lib-provsearch"></div>
    </div>
    <div class="lib-setbar" id="lib-setbar">
      <select id="lib-set"><option value="">no set</option></select>
      <button class="ee-btn" id="lib-set-new">＋ New set</button>
      <button class="ee-btn" id="lib-set-view">View set</button>
      <button class="ee-btn" id="lib-set-add" disabled>Add selected to set</button>
      <a class="ee-btn" id="lib-set-export" style="display:none">⬇ Export set</a>
      <span class="lib-status" id="lib-sel-count"></span>
    </div>
    <div class="lib-dash" id="lib-dash" style="display:none"></div>
    <div class="lib-meta" id="lib-meta">
      <div class="box">
        <b>Subject / shot metadata</b>
        <span style="font-size:11px;color:#6c6c8e">Human-entered, never auto-generated.
          For a selection, "keep" leaves that field untouched.</span>
        <label>Subject <select id="libm-subject"></select></label>
        <label>Shot <select id="libm-shot"></select></label>
        <label>Figures <select id="libm-figures"></select></label>
        <label>Detail (e.g. woman, horse, car) <input id="libm-detail"></label>
        <div style="display:flex;gap:8px">
          <button class="ee-btn" id="libm-save" style="flex:1">Save</button>
          <button class="ee-btn" id="libm-cancel" style="flex:1">Cancel</button>
        </div>
      </div>
    </div>
    <div class="lib-grid" id="lib-grid"></div>
    <div class="lib-foot"><button class="ee-btn" id="lib-more">Load more</button></div>
    </div>
  </div>
    <div class="lib-viewer" id="lib-viewer">
      <div class="bar">
        <span class="fname" id="libv-name"></span>
        <button class="ee-btn" id="libv-retag" title="Retag">🏷 Retag</button>
        <button class="ee-btn" id="libv-worktag" title="Work tags — tag into a queue, create a tag, sticky mode (Shift+T)">🏷 Tag…</button>
        <button class="ee-btn" id="libv-worktag-repeat" title="Apply the last added tag set (T); in sticky mode also advances" hidden></button>
        <button class="ee-btn" id="libv-workflow-save" title="Save this image + its embedded Comfy workflow to the Workflow tab">🧩 Save workflow</button>
        <button class="ee-btn" id="libv-meta" title="Subject / shot metadata">🎬 Meta</button>
        <button class="ee-btn" id="libv-family" style="display:none" title="Show this final's original (Update version family)">⧉ Original</button>
        <span id="libv-sendwrap"></span>
        <button class="ee-btn danger" id="libv-delete" title="Move to deletion queue pending area — nothing is deleted until you confirm">🗑 Delete</button>
        <button class="ee-btn" data-act="viewer-zoom-out" title="Zoom out">−</button>
        <button class="ee-btn" data-act="viewer-zoom-in" title="Zoom in">＋</button>
        <button class="ee-btn" data-act="viewer-zoom-fit" title="Reset zoom to fit">Fit</button>
        <button class="ee-btn" id="libv-similar" title="Find similar — nearest fingerprinted neighbors (Odds-barred included); select and link into a true family by your eye. This Library image is the query only, never a member">◎ Similar</button>
        <button class="ee-btn" id="libv-replace" title="Replace this image in place — paste or browse a new version (asks first, overwrites the same file)">⇄ Replace…</button>
        <button class="ee-btn" id="libv-close">✕</button>
      </div>
      <div class="details" id="libv-details"></div>
      <div class="stage"><img id="libv-img" alt="">
        <div class="navzone left" id="libv-prev">‹</div>
        <div class="navzone right" id="libv-next">›</div>
      </div>
      <div id="libv-prompt"></div>
      <div id="libv-prov"></div>
      <div class="gone-note" id="libv-note">already queued — › for next</div>
    </div>
  </div>`;
}

class LibraryView {
  constructor(panel) {
    panel.innerHTML = panelHTML();
    this.panel = panel;
    this.el = {
      status: panel.querySelector('#lib-status'),
      tags: panel.querySelector('#lib-tags'),
      grid: panel.querySelector('#lib-grid'),
      more: panel.querySelector('#lib-more'),
      viewer: panel.querySelector('#lib-viewer'),
      vName: panel.querySelector('#libv-name'),
      vDetails: panel.querySelector('#libv-details'),
      vPrompt: panel.querySelector('#libv-prompt'),
      vProv: panel.querySelector('#libv-prov'),
      provSearch: panel.querySelector('#lib-provsearch'),
      provDrawer: panel.querySelector('#lib-provdrawer'),
      provToggle: panel.querySelector('#lib-prov-toggle'),
      provCount: panel.querySelector('#lib-prov-count'),
      vImg: panel.querySelector('#libv-img'),
      vNote: panel.querySelector('#libv-note'),
      vRetag: panel.querySelector('#libv-retag'),
      vWorktag: panel.querySelector('#libv-worktag'),
      vWorktagRepeat: panel.querySelector('#libv-worktag-repeat'),
      vMeta: panel.querySelector('#libv-meta'),
      vFamily: panel.querySelector('#libv-family'),
      vReplace: panel.querySelector('#libv-replace'),
      vSimilar: panel.querySelector('#libv-similar'),
      vSendWrap: panel.querySelector('#libv-sendwrap'),
      vDelete: panel.querySelector('#libv-delete'),
      subject: panel.querySelector('#lib-subject'),
      shot: panel.querySelector('#lib-shot'),
      search: panel.querySelector('#lib-search'),
      sort: panel.querySelector('#lib-sort'),
      selectBtn: panel.querySelector('#lib-select'),
      refresh: panel.querySelector('#lib-refresh'),
      setSel: panel.querySelector('#lib-set'),
      setNew: panel.querySelector('#lib-set-new'),
      setView: panel.querySelector('#lib-set-view'),
      setAdd: panel.querySelector('#lib-set-add'),
      setExport: panel.querySelector('#lib-set-export'),
      sideMetaStatus: panel.querySelector('#lib-side-meta-status'),
      sideMetaSubject: panel.querySelector('#lib-side-meta-subject'),
      sideMetaShot: panel.querySelector('#lib-side-meta-shot'),
      sideMetaFigures: panel.querySelector('#lib-side-meta-figures'),
      sideDetail: panel.querySelector('#lib-side-detail'),
      sideDetailSave: panel.querySelector('#lib-side-detail-save'),
      clearFilters: panel.querySelector('#lib-clear-filters'),
      pendingTitle: panel.querySelector('#lib-pending-title'),
      pendingList: panel.querySelector('#lib-pending'),
      pendingPurge: panel.querySelector('#lib-pending-purge'),
      selCount: panel.querySelector('#lib-sel-count'),
      dash: panel.querySelector('#lib-dash'),
      metaDlg: panel.querySelector('#lib-meta'),
      mSubject: panel.querySelector('#libm-subject'),
      mShot: panel.querySelector('#libm-shot'),
      mFigures: panel.querySelector('#libm-figures'),
      mDetail: panel.querySelector('#libm-detail'),
    };
    // Issue #14 A2: provenance search/browse under the filters — global
    // across gallery banks + the library; opening a library result
    // views it here, a gallery result opens in a new tab.
    if (this.el.provSearch) {
      renderProvenanceSearch(this.el.provSearch, {
        onOpen: (r) => this.openProvenanceResult(r),
      });
      const statusEl = this.el.provSearch.querySelector('.ee-provsearch .status');
      if (statusEl && this.el.provCount) {
        this._provObs = new MutationObserver(() => {
          const m = statusEl.textContent.match(/^(\d+) result/);
          if (m) { this.el.provCount.textContent = m[1]; this.el.provCount.hidden = false; }
        });
        this._provObs.observe(statusEl, { childList: true, characterData: true, subtree: true });
      }
      if (this.el.provToggle && this.el.provDrawer) {
        this.el.provToggle.addEventListener('click', () => {
          const open = this.el.provDrawer.hidden;
          this.el.provDrawer.hidden = !open;
          this.el.provToggle.classList.toggle('toggled', open);
        });
      }
    }
    this.tag = '';
    this.subject = '';
    this.shot = '';
    this.q = '';
    this.sort = 'new';   // Chunk D: server-side sort, see lib-sort select
    // Work queues (2026-12-16): per-path tag cache, invalidated on
    // picker change. No permanent chip row — queues live in the
    // Gallery header drawer; tagging is viewer/grid picker + T.
    this.wtByPath = new Map();
    this.wtNames = [];
    this.cursor = 0;
    this.total = 0;
    this.shown = 0;
    this.items = [];   // flat filtered listing — the lightbox navigates this
    this.viewIdx = -1;
    this.viewingOriginal = false;   // family toggle state in the viewer
    this.selectMode = false;
    this.selected = new Set();  // library paths, in selection order
    this.setId = '';
    this.setViewMode = false;
    this.currentSet = null;
    this.metaPaths = [];
    this.loading = false;
    this.gen = 0;
    // Gallery-style streaming (2026-10-29): thumbnails are only
    // requested when near the viewport, and the next page loads
    // automatically near the bottom — no "Load more" click, no
    // 40-at-once thumbnail burst.
    this.io = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const img = e.target.querySelector('img');
        if (img && img.dataset.src) { img.src = img.dataset.src; delete img.dataset.src; }
        this.io.unobserve(e.target);
      }
    }, { rootMargin: '900px' });
    this.el.grid.addEventListener('scroll', () => {
      const g = this.el.grid;
      this.noteScroll();
      if (g.scrollTop + g.clientHeight >= g.scrollHeight - 1500) this.load();
    });
    this.el.more.addEventListener('click', () => this.load());
    this.refreshWorkTagNames();
    this.el.vWorktag.addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (item) this.openWorkTagPicker(item);
    });
    this.el.vWorktagRepeat.addEventListener('click', () => this.applyLastTag());
    this.el.clearFilters.addEventListener('click', () => {
      this.subject = ''; this.shot = ''; this.tag = '';
      this.renderFilterChips();
      this.reload();
    });
    this.el.sideDetailSave.addEventListener('click', () => this.applySideDetail());
    this.el.pendingPurge.addEventListener('click', () => this.purgePending());
    this.el.search.addEventListener('input', () => {
      clearTimeout(this._searchT);
      this._searchT = setTimeout(() => { this.q = this.el.search.value.trim(); this.reload(); }, 400);
    });
    this.el.sort.addEventListener('change', () => {
      this.sort = sortParam(this.el.sort.value) ? this.el.sort.value : 'new';
      this.reload();
    });
    this.el.selectBtn.addEventListener('click', () => this.toggleSelectMode());
    this.el.setNew.addEventListener('click', () => this.createSet());
    this.el.setView.addEventListener('click', () => this.toggleSetView());
    this.el.setAdd.addEventListener('click', () => this.addSelectedToSet());
    this.el.setSel.addEventListener('change', () => { this.setId = this.el.setSel.value; this.updateSetBar(); });
    this.panel.querySelector('#libm-cancel').addEventListener('click', () => this.closeMeta());
    this.panel.querySelector('#libm-save').addEventListener('click', () => this.saveMeta());
    this.loadSets();
    this.loadPending();
    this.el.refresh.addEventListener('click', () => this.cheapRefresh());
    // Tag/folder listing minimize (2026-12-18), remembered.
    this._tagsMin = false;
    try { this._tagsMin = localStorage.getItem('ellieedit.library.tagsMin') === '1'; } catch {}
    this.applyTagsMin();
    panel.querySelector('#lib-toggle-tags').addEventListener('click', () => {
      this._tagsMin = !this._tagsMin;
      try { localStorage.setItem('ellieedit.library.tagsMin', this._tagsMin ? '1' : '0'); } catch {}
      this.applyTagsMin();
    });
    // Queue Info link (2026-12-18): open a library item by path.
    window.addEventListener('ellieedit:library-open', e => {
      const d = e.detail || {};
      if (d.path) this.openProvenanceResult({ bank: 'library', path: d.path });
    });
    // Keep-alive (2026-10-30, Gallery parity): switching tabs must
    // NOT reload the Library. Inactive panels are display:none,
    // which resets the grid's scroll to 0, so the anchor captured
    // on scroll is restored synchronously on activation, before
    // anything async — and the thumbnails, already in the DOM,
    // simply stay loaded. Only a never-loaded (or empty, hence
    // retryable) grid loads on activation. The pending sidebar
    // still refreshes in place, since it never touches the grid.
    window.addEventListener('ellieedit:tab-activated', e => {
      if (e.detail?.name === 'library') {
        if (!this.items.length && !this.loading) this.reload();
        else { this.restoreAnchor(this._anchor); this.maybeTopUp(); }
        this.loadPending();
      }
    });
    // A Gallery promote no longer reloads the Library either: the
    // new item is slid in at its list position (or ignored if it
    // is filtered out / beyond the first page), in place.
    window.addEventListener('ellieedit:library-changed', e => {
      this.loadPending();
      const d = e.detail || {};
      const added = d.added?.length ? d.added
        : (d.path ? [{ path: d.path }] : []);
      this.applyLibraryFilesChanged({ added, updated: d.updated || [],
                                      removed: d.removed || [] });
    });
    window.addEventListener('ellieedit:worktags-renamed', () => {
      this.wtByPath.clear();
      this.refreshWorkTagNames();
      this.syncTagRepeatBtn();
    });
    this.bindViewer();
  }

  applyTagsMin() {
    this.panel.classList.toggle('lib-tags-min', !!this._tagsMin);
    const b = this.panel.querySelector('#lib-toggle-tags');
    if (b) b.textContent = this._tagsMin ? '🏷 Tags ▸' : '🏷 Tags ▾';
  }

  fileUrl(path) { return `/api/library/file?path=${encodeURIComponent(path)}`; }

  async reload(opts = {}) {
    // keepPosition (cheapRefresh's changed path, Gallery parity):
    // capture the anchor BEFORE wiping, then page back to the
    // previous item count and restore it — no wipe-and-jump.
    // A plain reload() (tag/filter/search/set view) is a genuine
    // view change and starts at the top, as before.
    const keep = opts.keepPosition
      ? { n: this.items.length, a: this.captureAnchor() } : null;
    this.gen++;  // drop any in-flight page from the old view
    this.loading = false;
    this.cursor = 0;
    this.items = [];
    this.el.grid.innerHTML = '';
    if (this.setViewMode) { await this.loadSet(); if (keep) this.restoreAnchor(keep.a); return; }
    await this.load();
    if (keep) {
      while (this.cursor != null && this.items.length < keep.n) {
        const before = this.items.length;
        await this.load();
        if (this.items.length === before) break;
      }
      this.restoreAnchor(keep.a);
    }
  }

  // ---- scroll anchor (Gallery parity) ---------------------------------
  // display:none on an inactive panel resets scrollTop to 0, so
  // the anchor — the top visible cell's path + offset — is kept
  // on scroll and restored synchronously on activation.
  isVisible() {
    return this.panel.classList.contains('active') && this.el.grid.clientHeight > 0;
  }

  captureAnchor() {
    const g = this.el.grid, gr = g.getBoundingClientRect();
    for (const dy of [12, 48, 96]) {
      for (const fx of [0.5, 0.2, 0.8]) {
        const hit = document.elementFromPoint(gr.left + gr.width * fx, gr.top + dy);
        const cell = hit && hit.closest ? hit.closest('.lib-cell') : null;
        if (cell && cell.dataset.path && g.contains(cell)) {
          return { path: cell.dataset.path, off: cell.getBoundingClientRect().top - gr.top, top: g.scrollTop };
        }
      }
    }
    return { path: null, off: 0, top: g.scrollTop };
  }

  noteScroll() {
    if (this._anchorRaf || !this.isVisible()) return;
    this._anchorRaf = requestAnimationFrame(() => {
      this._anchorRaf = 0;
      if (this.isVisible()) this._anchor = this.captureAnchor();
    });
  }

  restoreAnchor(a) {
    if (!a || !this.isVisible()) return;
    const g = this.el.grid;
    const cell = a.path ? [...g.children].find(c => c.dataset.path === a.path) : null;
    if (cell) {
      g.scrollTop += cell.getBoundingClientRect().top - g.getBoundingClientRect().top - a.off;
    } else {
      g.scrollTop = a.top;
    }
  }

  // Cheap refresh (Gallery parity): fetch ONE page of the current
  // listing and compare paths. Unchanged → "up to date" in the
  // status line, zero grid churn. First page changed → reload
  // keeping position. Total changed but first page unchanged
  // (a new item landed beyond the first page, e.g. by old
  // mtime) → totals/tags updated in place, no reload: the item
  // is reachable by scrolling, and reloading to chase it
  // would cost the very delay this work removes.
  async cheapRefresh() {
    if (this.loading) return;
    const el0 = this.el.status.textContent;
    this.el.status.textContent = 'Checking…';
    try {
      const qs = buildListParams({ tag: this.tag, cursor: 0,
        subject: this.subject, shot: this.shot, q: this.q, sort: this.sort });
      const d = await fetch('/api/library/list?' + qs).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });
      const fresh = (d.items || []).map(i => i.path);
      const known = this.items.slice(0, fresh.length).map(i => i.path);
      const same = fresh.length === known.length && fresh.every((v, k) => v === known[k]);
      if (same) {
        if (d.total !== this.total || d.total_all !== this._totalAll) {
          this.total = d.total; this._totalAll = d.total_all;
          this.renderTags(d.tags, d.total_all ?? d.total);
          this.el.status.textContent = countLine(this.shown, d.total, this.tag);
        } else {
          this.el.status.textContent = 'Up to date · ' + el0;
          setTimeout(() => { if (this.el.status.textContent.startsWith('Up to date · ')) this.el.status.textContent = el0; }, 2500);
        }
      } else {
        await this.reload({ keepPosition: true });
      }
    } catch (err) {
      this.el.status.textContent = 'Refresh failed: ' + err.message;
    }
  }

  // Listing sync (2026-12-17): added/updated/removed applied to the
  // in-memory listing. Entries carrying name/mtime insert manually
  // with NO fetch; path-only entries (promote) fall back to the
  // first-page fetch below, once for the batch. Filtered-out /
  // set-view / beyond-loaded entries skip honestly.
  applyLibraryFilesChanged({ added = [], updated = [], removed = [] } = {}) {
    let changed = false;
    for (const entry of removed) {
      const idx = this.items.findIndex(i => i.path === entry.path);
      if (idx < 0) continue;
      this.items.splice(idx, 1);
      [...this.el.grid.children]
        .find(c => c.dataset.path === entry.path)?.remove();
      this.selected.delete(entry.path);
      this.total = Math.max(0, this.total - 1);
      changed = true;
    }
    const manual = [];
    const fetchPaths = [];
    for (const entry of [...added, ...updated]) {
      if (entry.name || entry.mtime
          || this.items.some(i => i.path === entry.path)) manual.push(entry);
      else fetchPaths.push(entry.path);
    }
    for (const entry of manual) {
      if (!this.items.length && !this._listingLoaded) continue;
      const plan = planLibraryInsert({
        items: this.items, sort: this.sort, cursor: this.cursor,
        tag: this.tag, subject: this.subject, shot: this.shot, q: this.q,
        setViewMode: this.setViewMode, entry });
      if (plan.action === 'skip') continue;
      if (plan.action === 'update') {
        const item = this.items[plan.index];
        if (entry.mtime) item.mtime = entry.mtime;
        const cell = [...this.el.grid.children]
          .find(c => c.dataset.path === item.path);
        const img = cell?.querySelector('img');
        if (img) {
          const bust = `/api/library/thumb?path=${encodeURIComponent(item.path)}&t=${Date.now()}`;
          if (img.dataset.src) img.dataset.src = bust; else img.src = bust;
        }
        changed = true;
        continue;
      }
      const item = { path: entry.path, name: entry.name || nameOf(entry.path),
                     mtime: entry.mtime || Math.floor(Date.now() / 1000),
                     tags: entry.tags || [], meta: entry.meta || {} };
      this.items.splice(plan.index, 0, item);
      const cell = this.addCell(item, plan.index);
      if (cell) this.el.grid.insertBefore(cell, this.el.grid.children[plan.index] || null);
      this.total += 1;
      changed = true;
    }
    if (changed) {
      this.shown = this.el.grid.children.length;
      this.el.status.textContent = countLine(this.shown, this.total, this.tag);
    }
    if (fetchPaths.length) this.insertLibraryItems(fetchPaths);
  }

  // Slide one newly promoted item in at its list position, in
  // place — no reload, no scroll move, no thumbnail burst (the
  // cell's thumb is assigned by the IntersectionObserver when
  // it nears the viewport, as with every other cell). Skipped
  // when the grid is not loaded, when in set view (the item is
  // not in that set), when already present, or when the item
  // is not on the first page of the current filtered listing
  // (filtered out, or beyond page one — it appears on scroll
  // or Refresh, and totals/tags are still updated in place).
  async insertLibraryItem(path) { return this.insertLibraryItems([path]); }

  async insertLibraryItems(paths) {
    const want = paths.filter(p => !this.items.some(i => i.path === p));
    if (this.setViewMode || !this.items.length || !want.length) return;
    let d;
    try {
      const qs = buildListParams({ tag: this.tag, cursor: 0,
        subject: this.subject, shot: this.shot, q: this.q, sort: this.sort });
      d = await fetch('/api/library/list?' + qs).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });
    } catch { return; }
    this.total = d.total;
    this.renderTags(d.tags, d.total_all ?? d.total);
    const fresh = d.items || [];
    let inserted = false;
    for (const path of want) {
      if (this.items.some(i => i.path === path)) continue;
      const idx = fresh.findIndex(i => i.path === path);
      if (idx === -1) continue;   // filtered out / beyond page one
      const item = fresh[idx];
      // Insertion point: the first current cell that sits after
      // the new item in list order (fresh index > idx, or not on
      // the fresh first page at all, hence after it).
      let insertAt = this.items.length;
      for (let i = 0; i < this.items.length; i++) {
        const fi = fresh.findIndex(f => f.path === this.items[i].path);
        if (fi === -1 || fi > idx) { insertAt = i; break; }
      }
      this.items.splice(insertAt, 0, item);
      const cell = this.addCell(item, insertAt);
      if (cell) this.el.grid.insertBefore(cell, this.el.grid.children[insertAt] || null);
      inserted = true;
    }
    this.shown = this.el.grid.children.length;
    this.el.status.textContent = countLine(this.shown, d.total, this.tag);
    return inserted;
  }

  async load() {
    if (this.loading) return;
    if (this.cursor !== 0 && this.cursor == null) return;
    this.loading = true;
    const gen = this.gen;
    try {
      const qs = buildListParams({ tag: this.tag, cursor: this.cursor,
        subject: this.subject, shot: this.shot, q: this.q, sort: this.sort });
      const r = await fetch('/api/library/list?' + qs);
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      if (gen !== this.gen) { this.loading = false; return; }  // view changed while paging
      if (this.cursor === 0) {
        this._totalAll = d.total_all ?? d.total;
        this.renderTags(d.tags, d.total_all ?? d.total);
        this.renderMetaFilters(d.meta_vocab);
      }
      this._listingLoaded = true;
      for (const item of d.items) {
        // Dedupe on append (listing-sync backstop): an in-memory
        // insert shifts the offset cursor, so a later page can
        // re-offer an item already shown — never show it twice.
        if (this.items.some(i => i.path === item.path)) continue;
        this.items.push(item);
        this.addCell(item, this.items.length - 1);
      }
      this.cursor = d.next_cursor;
      this.total = d.total;
      this.shown = this.el.grid.children.length;
      // Infinite scroll replaces the Load more button (Gallery-style);
      // the button stays in the DOM as a fallback but is not shown.
      this.el.more.style.display = 'none';
      this.el.status.textContent = countLine(this.shown, d.total, this.tag);
    } catch (err) {
      if (gen !== this.gen) { this.loading = false; return; }
      this.el.status.textContent = 'Library load failed: ' + err.message;
    }
    this.loading = false;
    if (gen === this.gen) this.maybeTopUp();
  }

  // If the grid is not yet scrollable (short listing, tall viewport),
  // no scroll event will ever fire — top it up until it is, or the
  // listing is exhausted. Same pattern as the Gallery.
  maybeTopUp() {
    const g = this.el.grid;
    if (this.cursor != null && !this.loading &&
        g.scrollHeight - g.scrollTop - g.clientHeight < 1500) this.load();
  }

  renderTags(tags, total) {
    const host = this.el.tags;
    host.innerHTML = '';
    const all = document.createElement('button');
    all.className = 'lib-tag' + (this.tag ? '' : ' active');
    all.textContent = `all (${total})`;
    all.addEventListener('click', () => { this.tag = ''; this.reload(); });
    host.appendChild(all);
    for (const t of tags) {
      const b = document.createElement('button');
      b.className = 'lib-tag' + (t === this.tag ? ' active' : '');
      b.textContent = t;
      b.addEventListener('click', () => { this.tag = t; this.reload(); });
      host.appendChild(b);
    }
  }

  renderMetaFilters(vocab) {
    if (vocab) this._vocab = vocab;
    this.renderFilterChips();
    this.renderSideMetaChips();
  }

  // Filter chips (side panel): tap to set, tap the active one again
  // to clear. No dropdown, no separate Apply — a filter change is a
  // genuine view change, so it reloads (with streaming, cleanly).
  renderFilterChips() {
    if (!this._vocab) return;
    for (const [host, values, current, field] of [
      [this.el.subject, this._vocab.subjects, this.subject, 'subject'],
      [this.el.shot, this._vocab.shots, this.shot, 'shot']]) {
      host.innerHTML = '';
      for (const v of values) {
        const b = document.createElement('button');
        b.className = 'lib-sidechip' + (current === v ? ' active' : '');
        b.textContent = v;
        b.addEventListener('click', () => {
          this[field] = this[field] === v ? '' : v;
          this.renderFilterChips();
          this.reload();
        });
        host.appendChild(b);
      }
    }
  }

  // ---- work queues (2026-12-16) ---------------------------------------
  async refreshWorkTagNames() {
    this.wtNames = await fetchNames();
    this.syncTagRepeatBtn();
  }

  // Root 'library' always: a same-rel gallery file never answers for
  // a Library image (bank-blind batch bug).
  openWorkTagPicker(item) {
    openTagPicker({
      path: item.path, bank: null, root: 'library',
      names: this.wtNames,
      current: this.wtByPath.get(item.path) || [],
      onChanged: tags => {
        this.wtByPath.set(item.path, tags);
        this.syncTagRepeatBtn();
      },
      onNamesChanged: names => { this.wtNames = names; },
    });
  }

  syncTagRepeatBtn() {
    const btn = this.el.vWorktagRepeat;
    if (!btn) return;
    const lastSet = getLastTagSet();
    btn.hidden = !lastSet.length;
    if (lastSet.length) btn.textContent = `🏷+ ${lastSet.join(' + ')}${getSticky() ? ' ▸' : ''}`;
  }

  async applyLastTag() {
    await this.applyTagToItem(this.items[this.viewIdx], { advance: getSticky() });
  }

  // W-3 (UX audit 2026-12-17): grid cell 🏷 shares the viewer's sticky
  // plan — one tap applies the last added tag set, fully-carried is a
  // friendly no-op, no set opens the picker.
  async applyTagToItem(item, { advance = false } = {}) {
    if (!item) return;
    // Optimistic (2026-12-19), same shape as Gallery: cache + toast
    // + sticky advance instantly, write resolves behind, failure
    // rolls the cache back visibly. Merge-on-write covers unseen
    // tags on a cache miss.
    const hadCache = this.wtByPath.has(item.path);
    const current = this.wtByPath.get(item.path) || [];
    const plan = quickTagPlan({ lastTags: getLastTagSet(), current,
                                sticky: advance });
    if (plan.action === 'none') { this.openWorkTagPicker(item); return; }
    if (plan.action === 'apply') {
      this.wtByPath.set(item.path, [...new Set([...current, ...plan.tags])]);
      this.toast(`🏷 ${plan.tags.join(' + ')} → ${item.name}`);
    } else {
      this.toast(`${item.name} already carries ${plan.tags.join(' + ')}`);
    }
    if (plan.advance) {
      if (this.viewIdx + 1 < this.items.length) this.openViewer(this.viewIdx + 1);
      else this.toast('Last image in this listing — sticky tagging done here');
    }
    if (plan.action !== 'apply') return;
    try {
      await setTags(item.path, plan.tags, null, 'library');
    } catch (err) {
      let rolled = this.wtByPath.get(item.path) || [];
      for (const t of plan.missing) rolled = rollbackToggle(rolled, t, 'add');
      if (rolled.length || hadCache) this.wtByPath.set(item.path, rolled);
      else this.wtByPath.delete(item.path);
      this.toast(`tag failed — rolled back: ${err.message}`, true);
    }
  }

  // Side-panel meta chips: the same tap-to-add / tap-again-to-remove
  // pattern, applied to the current selection. A chip is active when
  // every selected image already carries that value, dashed ("mixed")
  // when only some do. Applying updates items and cells in place —
  // never a grid reload, or the flicker fix would be undone.
  renderSideMetaChips() {
    if (!this._vocab) return;
    const selItems = this.items.filter(i => this.selected.has(i.path));
    this.el.sideMetaStatus.textContent = selItems.length
      ? `${selItems.length} selected — tap a chip to set it on all of them, tap an active chip again to remove it.`
      : 'Select images in the grid, then tap a chip below to set it on all of them. Tap an active chip again to remove it. No dropdowns, no dialog.';
    const groups = [
      [this.el.sideMetaSubject, this._vocab.subjects, 'subject'],
      [this.el.sideMetaShot, this._vocab.shots, 'shot'],
      [this.el.sideMetaFigures, this._vocab.figures || ['none', '1', '2', '3+'], 'figures'],
    ];
    for (const [host, values, field] of groups) {
      host.innerHTML = '';
      const vals = new Set(selItems.map(i => (i.meta || {})[field] || ''));
      const common = vals.size === 1 ? [...vals][0] : '';
      for (const v of values) {
        const b = document.createElement('button');
        b.className = 'lib-sidechip' +
          (common === v ? ' active' : (vals.has(v) ? ' mixed' : ''));
        b.textContent = v;
        b.addEventListener('click', () => this.applySideMeta(field, common === v ? '' : v));
        host.appendChild(b);
      }
    }
  }

  async applySideMeta(field, value) {
    if (!this.selected.size) { this.toast('Select images first', true); return; }
    const body = { paths: [...this.selected], subject: null, shot: null, figures: null, detail: null };
    body[field] = value;
    const r = await fetch('/api/library/meta/bulk', { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { this.toast('Meta save failed: ' + r.status, true); return; }
    this.updateItemsMetaInPlace([...this.selected], { [field]: value });
    this.renderSideMetaChips();
  }

  async applySideDetail() {
    const detail = this.el.sideDetail.value.trim();
    if (!this.selected.size) { this.toast('Select images first', true); return; }
    if (!detail) { this.toast('Type a detail first', true); return; }
    const r = await fetch('/api/library/meta/bulk', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: [...this.selected], subject: null, shot: null, figures: null, detail }) });
    if (!r.ok) { this.toast('Meta save failed: ' + r.status, true); return; }
    this.updateItemsMetaInPlace([...this.selected], { detail });
    this.renderSideMetaChips();
  }

  // ── Pending deletions + restore (2026-10-29) ──────────────────────
  // The UI door to recovery that was missing: deleted files sit in
  // LIBRARY_ROOT/.pending-delete/ until purged, but nothing ever
  // called GET /pending. This section is the only place that does.
  // Rendering is in-place in the sidebar only. Restore and purge
  // NEVER call reload() — the grid must not flicker for a sidebar
  // action (the flicker guards exist for exactly this). A restored
  // file reappears in the grid on the next grid refresh (filter
  // change, tab switch), deliberately, rather than via a reload.
  async loadPending() {
    let data;
    try {
      const r = await fetch('/api/library/pending');
      if (!r.ok) return;
      data = await r.json();
    } catch { return; }
    this.pendingItems = data.items || [];
    this.renderPending();
  }

  renderPending() {
    const items = this.pendingItems || [];
    this.el.pendingTitle.textContent = `Pending deletions (${items.length})`;
    this.el.pendingPurge.style.display = items.length ? '' : 'none';
    this.disarmPurge();
    if (!items.length) {
      this.el.pendingList.innerHTML = '<span class="note">No pending deletions.</span>';
      return;
    }
    this.el.pendingList.innerHTML = '';
    for (const it of items) {
      const row = document.createElement('div');
      row.className = 'lib-pending-row';
      const age = pendingAge(it.mtime);
      const orig = it.path ? it.path : 'unattributed — no deletion record';
      const tags = (it.tags || []).length ? (it.tags || []).join(', ') : 'no tags';
      row.innerHTML = `<span class="pname">${esc(it.name)}</span>
        <span class="pmeta">${esc(orig)} · ${age} · ${esc(tags)}</span>`;
      const btn = document.createElement('button');
      btn.className = 'ee-btn';
      btn.textContent = it.restorable ? 'Restore' : 'Cannot restore';
      btn.disabled = !it.restorable;
      if (!it.restorable) btn.title = 'No deletion record, or the original path is already occupied — restoring would guess or overwrite, so it is refused.';
      btn.addEventListener('click', () => this.restorePending(it.name, row));
      row.appendChild(btn);
      this.el.pendingList.appendChild(row);
    }
  }

  async restorePending(name, row) {
    try {
      const r = await fetch('/api/library/pending/restore', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      const res = await r.json();
      row.remove();
      this.pendingItems = (this.pendingItems || []).filter(i => i.name !== name);
      this.el.pendingTitle.textContent = `Pending deletions (${this.pendingItems.length})`;
      if (!this.pendingItems.length) {
        this.el.pendingList.innerHTML = '<span class="note">No pending deletions.</span>';
        this.el.pendingPurge.style.display = 'none';
      }
      // Deliberately no reload(): the restored file reappears on
      // the next grid refresh, and the grid must not flicker.
      this.toast(`Restored ${res.path}`);
    } catch (err) {
      this.toast(`Restore failed: ${err.message}`, true);
    }
  }

  async purgePending() {
    if (!this.el.pendingPurge.dataset.armed) {
      this.el.pendingPurge.dataset.armed = '1';
      this.el.pendingPurge.classList.add('confirming');
      this.el.pendingPurge.textContent = 'Really purge all? ✓ Confirm';
      return;
    }
    this.disarmPurge();
    try {
      const r = await fetch('/api/library/pending/confirm', { method: 'POST' });
      if (!r.ok) throw new Error(r.status);
      const res = await r.json();
      this.pendingItems = [];
      this.renderPending();
      this.toast(`Purged ${res.deleted} file${res.deleted !== 1 ? 's' : ''}`);
    } catch (err) {
      this.toast(`Purge failed: ${err.message}`, true);
    }
  }

  disarmPurge() {
    delete this.el.pendingPurge.dataset.armed;
    this.el.pendingPurge.classList.remove('confirming');
    this.el.pendingPurge.textContent = 'Confirm purge';
  }

  updateItemsMetaInPlace(paths, patch) {
    const set = new Set(paths);
    for (const item of this.items) {
      if (!set.has(item.path)) continue;
      item.meta = { ...(item.meta || {}), ...patch };
      const cell = [...this.el.grid.children].find(c => c.dataset.path === item.path);
      if (!cell) continue;
      const meta = item.meta;
      const text = [meta.subject, meta.shot, meta.detail].filter(Boolean).join(' · ');
      let chip = cell.querySelector('.meta-chip');
      if (!text) { chip?.remove(); continue; }
      if (!chip) {
        chip = document.createElement('span');
        chip.className = 'chip meta-chip';
        cell.querySelector('.lib-chips')?.appendChild(chip);
      }
      chip.textContent = text;
    }
  }

  // Selection must never reload the grid (2026-10-29 flicker fix):
  // reload() clears grid.innerHTML and rebuilds every cell, so every
  // thumbnail re-renders — once when Select is clicked, and again
  // on every single selection. Selection is purely local state, so
  // it updates the existing cells in place: checkbox text + outline
  // + selection bar only. No fetch, no re-render, no flicker.
  toggleSelectMode() {
    this.selectMode = !this.selectMode;
    if (!this.selectMode) this.selected.clear();
    this.el.selectBtn.textContent = this.selectMode ? '☑ Select' : '☐ Select';
    this.updateSelectionBar();
    this.syncSelectionUI();
  }

  toggleCellSelection(cell, path) {
    if (this.selected.has(path)) this.selected.delete(path);
    else this.selected.add(path);
    cell.classList.toggle('selected', this.selected.has(path));
    const sel = cell.querySelector('.sel');
    if (sel) sel.textContent = this.selected.has(path) ? '✓' : '';
    this.updateSelectionBar();
  }

  syncSelectionUI() {
    for (const cell of this.el.grid.children) {
      const path = cell.dataset.path;
      let sel = cell.querySelector('.sel');
      if (!this.selectMode) {
        sel?.remove();
        cell.classList.remove('selected');
        continue;
      }
      if (!sel) {
        sel = document.createElement('span');
        sel.className = 'sel';
        sel.addEventListener('click', (e) => {
          e.stopPropagation();
          this.toggleCellSelection(cell, path);
        });
        cell.appendChild(sel);
      }
      sel.textContent = this.selected.has(path) ? '✓' : '';
      cell.classList.toggle('selected', this.selected.has(path));
    }
  }

  updateSelectionBar() {
    this.el.selCount.textContent = this.selected.size
      ? `${this.selected.size} selected` : '';
    this.el.setAdd.disabled = !this.selected.size;
    this.renderSideMetaChips();
  }

  async loadSets() {
    // Mobile triage (2026-12-17): sort + refresh tuck into ⋯ More at
    // phone width — grid + viewer stay core. Idempotent init.
    if (!this._moreInit) {
      this._moreInit = true;
      const sortSel = this.el.sortSel || this.panel.querySelector('#lib-sort');
      const refreshBtn = this.el.refresh || this.panel.querySelector('#lib-refresh');
      if (sortSel && refreshBtn) {
        const opts = () => [...sortSel.options].map(o => ({
          label: `${o.value === sortSel.value ? '✓' : '\u2003'} ${o.textContent}`,
          onClick: () => { sortSel.value = o.value; sortSel.dispatchEvent(new Event('change')); },
        }));
        const more = createMoreButton({ items: () => [
          { note: 'Sort' }, ...opts(),
          { label: '⟳ Refresh listing', onClick: () => refreshBtn.click() },
        ] });
        const row = this.panel.querySelector('.lib-filters');
        if (row) row.appendChild(more.el);
      }
    }
    try {
      const d = await (await fetch('/api/library/sets')).json();
      const cur = this.el.setSel.value;
      this.el.setSel.innerHTML = '<option value="">no set</option>';
      for (const s of d.sets || []) {
        const o = document.createElement('option');
        o.value = s.id; o.textContent = `${s.name} (${s.member_count})${s.status === 'locked' ? ' 🔒' : ''}`;
        this.el.setSel.appendChild(o);
      }
      if ([...this.el.setSel.options].some(o => o.value === cur)) this.el.setSel.value = cur;
      this.setId = this.el.setSel.value;
    } catch { /* quiet — sets are optional */ }
    this.updateSetBar();
  }

  updateSetBar() {
    this.el.setView.textContent = this.setViewMode ? 'All library' : 'View set';
    this.el.setExport.style.display = (this.setViewMode && this.setId) ? '' : 'none';
    if (this.setId) this.el.setExport.href = `/api/library/sets/${this.setId}/export`;
    this.el.dash.style.display = (this.setViewMode && this.currentSet) ? '' : 'none';
  }

  async createSet() {
    const name = prompt('New set name (e.g. color-hold-v2):');
    if (!name || !name.trim()) return;
    const r = await fetch('/api/library/sets', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name.trim(), purpose: 'LoRA training' }) });
    if (!r.ok) { this.toast('Set creation failed', true); return; }
    await this.loadSets();
    const created = await r.json();
    this.el.setSel.value = created.id;
    this.setId = created.id;
    this.toast(`Set "${created.name}" created`);
  }

  async toggleSetView() {
    if (this.setViewMode) {
      this.setViewMode = false;
      this.currentSet = null;
      this.updateSetBar();
      await this.reload();
      return;
    }
    if (!this.setId) { this.toast('Pick a set first', true); return; }
    this.setViewMode = true;
    await this.reload();
  }

  async loadSet() {
    try {
      const d = await (await fetch(`/api/library/sets/${this.setId}`)).json();
      this.currentSet = d;
      this.items = d.members.filter(m => !m.missing)
        .map(m => ({ path: m.path, name: m.name, tags: m.tags, meta: m.meta }));
      this.el.grid.innerHTML = '';
      this.items.forEach((item, i) => this.addCell(item, i));
      this.total = d.member_count;
      this.shown = this.items.length;
      this.el.more.style.display = 'none';
      this.el.status.textContent = `set "${d.name}" — ${d.member_count} members` +
        (d.missing_count ? ` (${d.missing_count} missing from disk)` : '') +
        (d.status === 'locked' ? ' · 🔒 locked' : '');
      this.renderDash(d);
      this.renderSideMetaChips();
    } catch (err) {
      this.el.status.textContent = 'Set load failed: ' + err.message;
    }
    this.updateSetBar();
  }

  renderDash(d) {
    const dist = d.distribution || {};
    const top = (obj) => Object.entries(obj || {}).sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `${k} ${v}`).join(', ') || '—';
    const topCombo = Object.entries(dist.by_combo || {}).sort((a, b) => b[1] - a[1])[0];
    let note = '';
    if (topCombo && d.member_count >= 10 && topCombo[1] / d.member_count >= 0.5) {
      note = `<br>⚠ Top combo is ${topCombo[0]} at ${Math.round(topCombo[1] / d.member_count * 100)}% — ` +
        'if you want balance, look for other subjects or shots next.';
    }
    this.el.dash.innerHTML = `<b>Balance</b> — by subject: ${top(dist.by_subject)}` +
      `<br>by shot: ${top(dist.by_shot)}` +
      `<br>by subject/shot: ${top(dist.by_combo)}` + note;
  }

  async addSelectedToSet() {
    if (!this.setId) {
      await this.createSet();
      if (!this.setId) return;
    }
    const r = await fetch(`/api/library/sets/${this.setId}/members`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: [...this.selected] }) });
    if (!r.ok) { this.toast('Add to set failed: ' + r.status, true); return; }
    this.toast(`Added ${this.selected.size} to set`);
    this.selected.clear();
    this.updateSelectionBar();
    await this.loadSets();
  }

  async removeFromSet(path) {
    const r = await fetch(`/api/library/sets/${this.setId}/members/remove`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: [path] }) });
    if (!r.ok) { this.toast('Remove failed', true); return; }
    await this.loadSet();
  }

  openMeta(paths, initial, bulk) {
    this.metaPaths = paths;
    const fill = (sel, values, current) => {
      sel.innerHTML = '';
      if (bulk) {
        const k = document.createElement('option');
        k.value = '__keep__'; k.textContent = 'keep';
        sel.appendChild(k);
      } else {
        const e = document.createElement('option');
        e.value = ''; e.textContent = '—';
        sel.appendChild(e);
      }
      for (const v of values) {
        const o = document.createElement('option');
        o.value = v; o.textContent = v;
        if (!bulk && current === v) o.selected = true;
        sel.appendChild(o);
      }
    };
    fill(this.el.mSubject, ['person', 'animal', 'vehicle', 'building', 'landscape', 'object', 'other'], initial?.subject);
    fill(this.el.mShot, ['close-up', 'medium', 'wide', 'full', 'other'], initial?.shot);
    fill(this.el.mFigures, ['none', '1', '2', '3+'], initial?.figures);
    this.el.mDetail.value = bulk ? '' : (initial?.detail || '');
    this.el.mDetail.placeholder = bulk ? 'leave blank to keep' : 'e.g. woman, horse, car';
    this.el.metaDlg.style.display = 'flex';
  }

  closeMeta() { this.el.metaDlg.style.display = 'none'; }

  async saveMeta() {
    const pick = (v) => (v === '__keep__' ? null : v);
    const paths = this.metaPaths;
    const url = paths.length > 1 ? '/api/library/meta/bulk' : '/api/library/meta';
    const body = paths.length > 1
      ? { paths, subject: pick(this.el.mSubject.value), shot: pick(this.el.mShot.value),
          figures: pick(this.el.mFigures.value),
          detail: this.el.mDetail.value.trim() ? this.el.mDetail.value.trim() : null }
      : { path: paths[0], subject: this.el.mSubject.value, shot: this.el.mShot.value,
          figures: this.el.mFigures.value, detail: this.el.mDetail.value.trim() };
    const r = await fetch(url, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { this.toast('Meta save failed: ' + r.status, true); return; }
    this.closeMeta();
    this.toast(paths.length > 1 ? `Meta saved for ${paths.length} images` : 'Meta saved');
    await this.reload();
  }

  addCell(item, idx) {
    const cell = document.createElement('div');
    cell.className = 'lib-cell';
    cell.dataset.path = item.path;
    const img = document.createElement('img');
    // Gallery-style: src is assigned by the IntersectionObserver when
    // the cell nears the viewport, not for all 40 thumbnails at once.
    img.dataset.src = `/api/library/thumb?path=${encodeURIComponent(item.path)}`;
    img.alt = item.name; img.loading = 'lazy'; img.decoding = 'async';
    cell.classList.add('thumb-loading');
    const reveal = () => {
      cell.classList.remove('thumb-loading');
      cell.classList.add('thumb-loaded');
      this.io.unobserve(cell);
    };
    img.addEventListener('load', () => { if (img.decode) img.decode().then(reveal).catch(reveal); else reveal(); });
    img.addEventListener('error', reveal);
    const chips = document.createElement('div');
    chips.className = 'lib-chips';
    for (const t of (item.tags || [])) {
      const c = document.createElement('span');
      c.className = 'chip'; c.textContent = t;
      chips.appendChild(c);
    }
    // Subject/shot chip, so a set's balance is scannable in the grid.
    const meta = item.meta || {};
    if (meta.subject || meta.shot) {
      const c = document.createElement('span');
      c.className = 'chip meta-chip';
      c.textContent = [meta.subject, meta.shot, meta.detail].filter(Boolean).join(' · ');
      chips.appendChild(c);
    }
    const name = document.createElement('div');
    name.className = 'name'; name.textContent = item.name;
    cell.append(img, chips, name);
    const tagBtn = document.createElement('button');
    tagBtn.type = 'button';
    tagBtn.className = 'lib-tagbtn';
    tagBtn.textContent = '🏷';
    tagBtn.title = 'Work tags — tag into a queue without opening';
    tagBtn.setAttribute('aria-label', `Work tags for ${item.name}`);
    tagBtn.style.cssText = 'position:absolute;top:4px;left:4px;width:44px;height:44px;' +
      'border-radius:50%;border:none;background:rgba(0,0,0,0.55);color:#fff;' +
      'font-size:17px;cursor:pointer;z-index:2;';
    tagBtn.addEventListener('click', e => {
      e.stopPropagation();
      // W-3: sticky — applies the last added tag set in one tap; picker when none.
      this.applyTagToItem(item);
    });
    cell.appendChild(tagBtn);
    if (this.selectMode) {
      const sel = document.createElement('span');
      sel.className = 'sel';
      sel.textContent = this.selected.has(item.path) ? '✓' : '';
      if (this.selected.has(item.path)) cell.classList.add('selected');
      sel.addEventListener('click', (e) => {
        e.stopPropagation();
        this.toggleCellSelection(cell, item.path);
      });
      cell.appendChild(sel);
    }
    if (this.setViewMode && this.currentSet?.status !== 'locked') {
      const rm = document.createElement('span');
      rm.className = 'rm'; rm.textContent = '✕'; rm.title = 'Remove from set';
      rm.addEventListener('click', (e) => { e.stopPropagation(); this.removeFromSet(item.path); });
      cell.appendChild(rm);
    }
    // ⧉ badge on finals that carry a version family (Phase 0).
    if (item.kind === 'version-family' && item.original) {
      const b = document.createElement('span');
      b.className = 'lib-fambadge'; b.textContent = '⧉';
      b.title = 'Version family — open to see the original';
      cell.appendChild(b);
    }
    // Lightbox instead of raw-file navigation (2026-10-09e); in select
    // mode a cell click toggles selection instead of opening the viewer.
    // The viewer index is resolved by path at click time, not from
    // the creation-time idx: insertLibraryItem splices items in
    // front of existing cells, which would otherwise shift every
    // later cell's index by one and open the wrong image.
    cell.addEventListener('click', () => {
      if (this.selectMode) {
        this.toggleCellSelection(cell, item.path);
        return;
      }
      this.openViewer(this.items.findIndex(i => i.path === item.path));
    });
    this.el.grid.appendChild(cell);
    this.io.observe(cell);
    return cell;
  }

  // ---- lightbox viewer -----------------------------------------------------
  openViewer(idx) {
    this.viewIdx = idx;
    const it = this.items[idx];
    if (!it) return;
    this.viewerZoom?.reset();  // every new image starts at fit
    this.disarmDelete();
    this.viewingOriginal = false;
    this.el.vNote.style.display = 'none';
    this.el.vImg.onerror = () => {
      if (this.el.viewer.style.display === 'flex') this.el.vNote.style.display = 'block';
    };
    // A replace swaps the viewer to a blob URL; drop it when the viewer
    // moves on so it does not leak (mirrors the Gallery viewer).
    if (this.el.vImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.vImg.src);
    this.el.vImg.src = this.fileUrl(it.path);
    const tags = (it.tags || []).join(', ');
    this.el.vName.textContent = `${it.name}${tags ? ' · ' + tags : ''}`;
    this.el.vDetails.textContent = libraryDetails(it, idx, this.items.length);
    // Replace targets the FINAL: viewing the original shows a gallery /
    // dupe file, which the Gallery viewer replaces directly.
    this.el.vReplace.disabled = false;
    this.el.vReplace.title = 'Replace this image in place — paste or browse a new version (asks first, overwrites the same file)';
    this.loadViewerPrompt(it);
    this.loadViewerProvenance(it);
    // Family toggle (Phase 0): finals with an original offer it directly.
    const hasFam = !!(it.family_id && it.original);
    this.el.vFamily.style.display = hasFam ? '' : 'none';
    this.el.vFamily.textContent = '⧉ Original';
    this.syncTagRepeatBtn();
    this.el.viewer.style.display = 'flex';
  }

  // Toggle the viewer between a final and its version original (Phase 0).
  toggleFamily() {
    const it = this.items[this.viewIdx];
    if (!it || !it.original) return;
    this.viewerZoom?.reset();  // a different image starts at fit
    this.viewingOriginal = !this.viewingOriginal;
    if (this.el.vImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.vImg.src);
    this.el.vImg.src = this.fileUrl(this.viewingOriginal ? it.original : it.path);
    this.el.vFamily.textContent = this.viewingOriginal ? '⧉ Final' : '⧉ Original';
    // Replace is finals-only (see openViewer): an original is a gallery
    // / dupe file, replaced from the Gallery viewer instead.
    this.el.vReplace.disabled = this.viewingOriginal;
    this.el.vReplace.title = this.viewingOriginal
      ? 'Switch back to the final to replace — the original is replaced from the Gallery'
      : 'Replace this image in place — paste or browse a new version (asks first, overwrites the same file)';
    const tags = (it.tags || []).join(', ');
    this.el.vName.textContent = `${it.name}${tags ? ' · ' + tags : ''}` +
      (this.viewingOriginal ? ' · original' : '');
    this.el.vDetails.textContent = libraryDetails(it, this.viewIdx, this.items.length) +
      (this.viewingOriginal ? ' · original' : '');
    this.loadViewerPrompt(it);
    this.loadViewerProvenance(it);
  }

  // Prompt section (2026-11-28): lazy metadata fetch per viewed image,
  // cached per path+mtime in image-metadata.js — never for grid
  // thumbnails. A fetch failure shows a quiet line and never blocks
  // the lightbox; a stale response (navigated on) is ignored. The
  // original/final toggle re-loads: the two files carry different
  // metadata.
  async loadViewerPrompt(item) {
    const el = this.el.vPrompt;
    if (!el) return;
    el.innerHTML = '';
    if (!item) return;
    const path = this.viewingOriginal && item.original ? item.original : item.path;
    const url = `/api/library/metadata?path=${encodeURIComponent(path)}`;
    const token = (this._promptToken = (this._promptToken || 0) + 1);
    try {
      const data = await loadImageMetadata(url, item.mtime);
      if (token !== this._promptToken || this.items[this.viewIdx] !== item) return;
      renderPromptSection(el, data);
    } catch {
      if (token !== this._promptToken || this.items[this.viewIdx] !== item) return;
      renderPromptSection(el, null);
    }
  }

  // Provenance section (issue #14, A2): same shape as the Prompt
  // section — lazy fetch per viewed image, cached per path+mtime in
  // provenance.js, quiet on failure, stale responses ignored. The
  // original/final toggle re-loads, like the prompt: the two files
  // carry different records.
  async loadViewerProvenance(item) {
    const el = this.el.vProv;
    if (!el) return;
    el.innerHTML = '';
    if (!item) return;
    const path = this.viewingOriginal && item.original ? item.original : item.path;
    const url = `/api/library/provenance?path=${encodeURIComponent(path)}`;
    const token = (this._provToken = (this._provToken || 0) + 1);
    try {
      const data = await loadProvenance(url, item.mtime);
      if (token !== this._provToken || this.items[this.viewIdx] !== item) return;
      renderProvenanceSection(el, data);
    } catch {
      if (token !== this._provToken || this.items[this.viewIdx] !== item) return;
      renderProvenanceSection(el, null);
    }
  }

  // Open a provenance-search result. A library file views here when
  // it is in the current listing (walking pages until it is found —
  // the listing is paged); anything else opens in a new tab, never
  // a dialog.
  async openProvenanceResult(r) {
    if (!r || !r.path) return;
    if (r.bank !== 'library') {
      const bank = r.bank && r.bank !== 'primary'
        ? `&bank=${encodeURIComponent(r.bank)}` : '';
      window.open(`/api/gallery/file?path=${encodeURIComponent(r.path)}${bank}`, '_blank');
      return;
    }
    let idx = this.items.findIndex(i => i.path === r.path);
    let pages = 0;
    while (idx < 0 && this.cursor != null && pages < 20) {
      await this.loadMore();
      idx = this.items.findIndex(i => i.path === r.path);
      pages += 1;
    }
    if (idx >= 0) this.openViewer(idx);
    else window.open(`/api/library/file?path=${encodeURIComponent(r.path)}`, '_blank');
  }

  closeViewer() {
    if (this.sendMenu) this.sendMenu.close();
    this.disarmDelete();
    this.el.viewer.style.display = 'none';
    if (this.el.vImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.vImg.src);
    this.el.vImg.src = '';
  }

  gridImgFor(item) {
    const cell = [...this.el.grid.children].find(c => c.dataset.path === item.path);
    return cell ? cell.querySelector('img') : null;
  }

  async replaceFromViewer() {
    const item = this.items[this.viewIdx];
    if (!item) return;
    // Finals only: viewing the original shows a gallery / dupe file,
    // replaced from the Gallery viewer instead (the button is disabled
    // in that state; this is the backstop).
    if (this.viewingOriginal) { this.toast('Switch back to the final to replace', true); return; }
    openReplaceSheet({
      name: item.name,
      onConfirm: async (file) => {
        const fd = new FormData();
        fd.append('file', file, file.name || item.name);
        fd.append('path', item.path);
        const r = await fetch('/api/library/replace', { method: 'POST', body: fd });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || `replace failed: ${r.status}`);
        // Targeted refresh (the PR #38 pattern, shared): the file URL
        // is unchanged, so the viewer + grid thumb need the reload-fetch
        // swap. A refresh failure only reports; the replace stands.
        await refreshReplacedImage({
          fileUrl: this.fileUrl(item.path),
          thumbUrl: `/api/library/thumb?path=${encodeURIComponent(item.path)}`,
          imgEl: this.el.vImg, gridImgEl: this.gridImgFor(item),
          onLoaded: ({ width, height, mtime }) => {
            if (this.items[this.viewIdx] !== item) return;
            item.width = width; item.height = height;
            if (mtime) {
              item.mtime = mtime;
              this.el.vDetails.textContent = libraryDetails(item, this.viewIdx, this.items.length);
            }
          },
          report: m => this.toast(m, true),
        });
        this.toast(`Replaced ${item.name}`);
      },
    });
  }

  nav(dir) {
    if (!this.items.length) return;
    this.openViewer((this.viewIdx + dir + this.items.length) % this.items.length);
  }

  disarmDelete() {
    this.el.vDelete.classList.remove('confirming');
    this.el.vDelete.textContent = '🗑 Delete';
    delete this.el.vDelete.dataset.armed;
  }

  armDelete() {
    if (!this.el.vDelete.dataset.armed) {
      const it = this.items[this.viewIdx];
      const which = (this.viewingOriginal && it && it.original) ? 'the ORIGINAL' : 'this image';
      this.el.vDelete.dataset.armed = '1';
      this.el.vDelete.classList.add('confirming');
      this.el.vDelete.textContent = `Really delete ${which}? ✓ Confirm`;
      return;
    }
    this.disarmDelete();
    this.deleteFromViewer();
  }

  async deleteFromViewer() {
    const idx = this.viewIdx;
    const item = this.items[idx];
    if (!item) return;
    // Delete what the viewer is SHOWING (2026-10-29): the ⧉ toggle switches the
    // image between the final and its version original, but delete used to send
    // item.path unconditionally — so "cycle to original, delete" removed the
    // final. Target the displayed variant and never the other one.
    const deletingOriginal = !!(this.viewingOriginal && item.original);
    const targetPath = deletingOriginal ? item.original : item.path;
    try {
      const r = await fetch('/api/library/pending-delete', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: targetPath }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      this.toast(`Queued ${deletingOriginal ? 'the original' : item.name} for deletion — confirm to purge`);
      this.loadPending();  // sidebar queue only — no grid reload
    } catch (err) {
      this.toast(`Delete failed: ${err.message}`, true);
      return;
    }
    if (deletingOriginal) {
      // The final survives; only its family reference is now dangling. Detach it
      // locally and return to the final so the viewer cannot keep showing a file
      // that is already in the pending area.
      item.original = null;
      this.viewingOriginal = false;
      this.openViewer(idx);
      return;
    }
    // Remove from listing + advance like promote (close-at-end). The file
    // itself now sits in the pending area; the index carries deleted_soon.
    const cell = [...this.el.grid.children].find(c => c.dataset.path === item.path);
    cell?.remove();
    this.items = this.items.filter(i => i.path !== item.path);
    this.shown = this.el.grid.children.length;
    this.el.status.textContent = countLine(this.shown, Math.max(this.total - 1, 0), this.tag);
    if (this.el.viewer.style.display !== 'flex') return;
    if (!this.items.length || idx >= this.items.length) { this.closeViewer(); return; }
    this.openViewer(Math.min(idx, this.items.length - 1));
  }

  async retagFromViewer() {
    const item = this.items[this.viewIdx];
    if (!item) return;
    const tags = await askTag({ title: `Retag ${item.name} — comma-separated:`,
      def: item.tags || [], okLabel: 'Retag', mode: 'list' });
    if (tags === null || !tags.length) return;
    try {
      const r = await fetch('/api/library/retag', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: item.path, tags }),
      });
      if (!r.ok) throw new Error(r.status);
      item.tags = tags;
      recordTags(tags);
      // Refresh the grid cell's chips + the viewer title, no full reload.
      const cell = [...this.el.grid.children].find(c => c.dataset.path === item.path);
      if (cell) {
        const chips = cell.querySelector('.lib-chips');
        chips.innerHTML = '';
        for (const t of tags) {
          const c = document.createElement('span');
          c.className = 'chip'; c.textContent = t;
          chips.appendChild(c);
        }
      }
      this.el.vName.textContent = `${item.name} · ${tags.join(', ')}`;
      this.toast(`Retagged ${item.name}`);
    } catch (err) {
      this.toast(`Retag failed: ${err.message}`, true);
    }
  }

  bindViewer() {
    this.panel.querySelector('#libv-close').addEventListener('click', () => this.closeViewer());
    this.panel.querySelector('#libv-prev').addEventListener('click', () => this.nav(-1));
    this.panel.querySelector('#libv-next').addEventListener('click', () => this.nav(1));
    this.el.vRetag.addEventListener('click', () => this.retagFromViewer());
    this.el.vMeta.addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (item) this.openMeta([item.path], item.meta || {}, false);
    });
    this.el.vFamily.addEventListener('click', () => this.toggleFamily());
    this.el.vReplace.addEventListener('click', () => this.replaceFromViewer());
    // Send to ▸ (Phase 0 → Stage 3): Update's entry is retired — the
    // Studio entry below IS the handoff (set-working). Puppet /
    // FaceCycle remain on the shared bus. The viewer closes on send.
    const sendMenu = createSendMenu({
      className: 'ee-btn',
      entries: [
        { label: '🎭 Puppet Theater — new layer', target: 'puppet', as: 'layer' },
        { label: '🎭 Puppet Theater — as background', target: 'puppet', as: 'background' },
        { label: '✂ Puppet Theater — separate figure', target: 'puppet', as: 'separate' },
        { label: '🎨 Studio — set as working image', target: 'studio' },
        { label: '→ FaceCycle', target: 'facecycle' },
      ],
      getPayload: () => {
        const item = this.items[this.viewIdx];
        if (!item) return { error: 'No image open.' };
        return { urls: [this.fileUrl(item.path)], names: [item.name],
          source: 'Library',
          provenance: { kind: 'library', paths: [item.path] } };
      },
    });
    this.el.vSendWrap.appendChild(sendMenu.el);
    this.sendMenu = sendMenu;
    this.panel.querySelector('#libv-workflow-save').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (item) saveWorkflow({ root: 'library', path: item.path },
        (m, err) => this.toast(m, err));
    });
    this.el.vDelete.addEventListener('click', () => this.armDelete());
    // Find similar from a Library final (2026-12-12): shared overlay
    // over this viewer; the final is query-only (lib:<rel> cache-key
    // form, include-query disabled — library images are searchable,
    // never linkable). Esc/back returns with state untouched.
    this.el.vSimilar.addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      openSimilarOverlay({
        mount: this.el.viewer,
        name: item.name,
        queryPath: `lib:${item.path}`,
        includeQuery: false,
        report: (m, cls) => { if (m) this.toast(m, cls === 'err'); },
      });
    });
    this.el.vImg.addEventListener('click', e => {
      if (e.target === this.el.vImg && !this.el.viewer.classList.contains('zoomed')) this.closeViewer();
    });
    this.onKey = e => {
      if (this.el.viewer.style.display !== 'flex') return;
      if (this.el.viewer.querySelector('#ss-similar')) return;  // overlay owns keys (Esc closes it first)
      if (isReplaceSheetOpen()) return;   // the sheet owns the keys while open
      if (isTypingTarget(e)) return;
      if (e.key === 'Escape') this.closeViewer();
      else if (e.key === 'ArrowLeft') this.nav(-1);
      else if (e.key === 'ArrowRight') this.nav(1);
      else if ((e.key === 't' || e.key === 'T') && e.shiftKey) {
        const item = this.items[this.viewIdx];
        if (item) this.openWorkTagPicker(item);
      }
      else if (e.key === 't' || e.key === 'T') this.applyLastTag();
    };
    document.addEventListener('keydown', this.onKey);
    // Zoom stage (2026-10-29, swipe removed 2026-11-16): same shared
    // module as Gallery — pinch to zoom, pan while zoomed. No drag
    // ever changes images; cycling is tap/click or the arrows.
    this.viewerZoom = bindViewerZoom({
      stage: this.el.viewer.querySelector('.stage'),
      img: this.el.vImg, viewer: this.el.viewer,
    });
  }

  toast(msg, isErr) {
    const t = document.createElement('div');
    t.style.cssText = 'position:fixed;bottom:70px;left:50%;transform:translateX(-50%);' +
      'background:' + (isErr ? '#7a2a2a' : '#2a5a3a') + ';color:#fff;padding:10px 18px;' +
      'border-radius:8px;font-size:13px;z-index:500;max-width:80vw';
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 4000);
  }
}

registerModule({
  name: 'library',
  label: 'Library',
  icon: '📚',
  order: 40,
  mount(panel) { new LibraryView(panel); },
});
