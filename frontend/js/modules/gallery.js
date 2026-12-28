// Gallery module — browse generated images, view large, curate.
// Backend: /api/gallery/list|thumb|file, /api/pending (see backend/routers/).
// Curation contract (§9): multi-select thumbs → [Ladder N] launches the
// Champion Ladder over the selection; [Blend pair] hands two near-twins to
// the Ladder module's blend stage. Delete-mode (🚨) MARKS thumbs into the
// server-side pending-delete manifest; nothing deletes here — all
// destruction lives in the Pending (clemency) view's confirmed delete.
// Handoff events: window CustomEvents
//   'ellieedit:ladder-launch' { detail: { items } }  + activate 'ladder'
//   'ellieedit:blend-launch' { detail: { items } }   + activate 'ladder'
//   'ellieedit:facecycle-handoff' { urls, names }    + activate 'facecycle'
import { registerModule, toast } from '../shell.js';
import { isTypingTarget } from '../key-guards.js';
import { planFaceCycleHandoff } from '../handoff.js';
import { createSendMenu } from '../components/send-menu.js';
import { askTag, loadTagMemory, recordTag, tagChips } from '../components/tag-picker.js';
import { studioState } from './studio-state.js';
import { planMarkBatch, toggleMark, markRangeKeys } from './marking-batch.js';
import { loadBookmarks, saveBookmarks, toggleBookmark, loadLastDir, saveLastDir } from '../components/folder-memory.js';
import { crumbsFor, joinDir, isBrowsableDir, validateFolderName, parentOf } from './gallery-path.js';
import { MoveFolderCache, loadMoveLastDir, saveMoveLastDir, clearMoveLastDir, planMoveOpenDir } from './gallery-move.js';
import { bindViewerZoom } from './zoom-viewer.js';
import { openSimilarOverlay, SIMILAR_CSS } from './similar-overlay.js';
import { diffManifest, planManifestChange, pickSurvivor, scrollDeltaFor } from './gallery-scroll.js';
import { galleryDetails } from './viewer-details.js';
import { copyImageToClipboard } from './image-clipboard.js';
import { openReplaceSheet, refreshReplacedImage, isReplaceSheetOpen } from './image-replace.js';
import { loadImageMetadata, renderPromptSection } from './image-metadata.js';
import { loadProvenance, renderProvenanceSearch, renderProvenanceSection } from './provenance.js';
import { fetchNames, fetchQueues, openTagPicker, renderQueuePanel, getLastTagSet, getSticky, setTags, quickTagPlan, rollbackToggle } from './work-tags.js';
import { createMoreButton } from './ee-more.js';
import { saveWorkflow } from './workflow-save.js';
import { planGalleryInsert, announceGalleryFiles, announceLibraryFiles, nameOf }
  from './listing-sync.js';

function panelHTML() {
  return `
  <style>
${SIMILAR_CSS}
    .gal-viewer .ss-overlay { touch-action: auto; }
    .gal-viewer .ss-grid-cells { touch-action: pan-y; }
    /* Two explicit header rows (2026-12-17): row 1 = identity/nav
       (title, Queues, crumbs, bookmark icon+dropdown, bank, sort),
       row 2 = actions, ALWAYS beginning with the refresh icon at a
       stable left position regardless of row-1 length or crumbs.
       Assumption flagged for Alexander: row contents are this split;
       on mobile row 2 stays behind the Controls toggle (refresh is
       still its first item) and bookmarks stay in row 1, reachable. */
    .gal-header {
      padding: 8px 20px; background: #161628; border-bottom: 1px solid #2a2a44;
      display: flex; flex-direction: column; gap: 6px;
    }
    .gal-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-height: 36px; }
    .gal-row2 .gal-refresh { flex: none; min-width: 44px; min-height: 36px; font-size: 16px; }
    .gal-header h1 { font-size: 17px; font-weight: 600; color: #e0e0f0; }
    .gal-header h1 .subtitle { color: #6c6c8e; font-weight: 400; font-size: 12px; margin-left: 8px; }
    /* Mobile header collapse (2026-12-08, rows 2026-12-17): row 2
       (.gal-ctl) is a real flex row on desktop and the collapsible
       controls drawer on mobile. The toggle is hidden above 900px. */
    .gal-ctl { display: flex; }
    [data-act="toggle-controls"] { display: none; }
    /* Breadcrumb folder navigation (2026-10-09e) */
    .gal-crumbs { display: flex; align-items: center; gap: 2px; flex-wrap: wrap; }
    .gal-crumbs .crumb {
      background: transparent; border: none; color: #8a8aaa; font-size: 12px;
      padding: 6px 6px; min-height: 32px; cursor: pointer; border-radius: 4px;
    }
    .gal-crumbs .crumb:hover { color: #e0e0f0; background: #22223a; }
    .gal-crumbs .crumb:last-child { color: #e0e0f0; font-weight: 600; }
    .gal-crumbs .csep { color: #4a4a6c; font-size: 12px; }
    /* Folder bookmarks (2026-11-29; icon+dropdown 2026-12-17): an
       icon-only star toggles the current folder (outline ☆ = not
       bookmarked, filled ★ = bookmarked); the adjacent caret opens
       the bookmark list to navigate. No text on the toggle. */
    .gal-bookmarks { position: relative; display: inline-flex; align-items: center; }
    .gal-bookmarks .bmark-toggle, .gal-bookmarks .bmark-caret {
      background: transparent; border: 1px solid #4a4a6c; color: #8a8aaa;
      min-width: 36px; min-height: 36px; padding: 4px 6px; cursor: pointer;
      font-size: 16px; line-height: 1;
    }
    .gal-bookmarks .bmark-toggle { border-radius: 4px 0 0 4px; border-right: none; }
    .gal-bookmarks .bmark-caret { border-radius: 0 4px 4px 0; font-size: 12px; min-width: 28px; }
    .gal-bookmarks .bmark-toggle:hover, .gal-bookmarks .bmark-caret:hover {
      color: #e0e0f0; background: #22223a; }
    .gal-bookmarks .bmark-toggle.on { color: #ffd479; border-color: #7a6aaa; }
    .gal-bookmarks .bmark-toggle:disabled { opacity: 0.4; cursor: default; }
    .gal-bookmarks .bmark-menu {
      position: absolute; top: calc(100% + 4px); left: 0; z-index: 95;
      min-width: 240px; max-width: min(340px, 86vw); max-height: 50vh; overflow-y: auto;
      background: #1d1d33; border: 1px solid #4a4a6c; border-radius: 8px;
      padding: 6px; display: flex; flex-direction: column; gap: 2px;
      box-shadow: 0 8px 24px rgba(0,0,0,0.5);
    }
    .gal-bookmarks .bmark-menu[hidden] { display: none; }
    .gal-bookmarks .bmark {
      display: flex; align-items: center; gap: 6px; text-align: left;
      background: transparent; border: none; color: #c8c8e8; font-size: 13px;
      padding: 8px 10px; min-height: 40px; cursor: pointer; border-radius: 4px;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    }
    .gal-bookmarks .bmark:hover { color: #fff; background: #22223a; }
    .gal-bookmarks .bmark.cur { color: #ffd479; font-weight: 600; }
    .gal-bookmarks .bmark .bx { color: #6c6c8e; margin-left: auto; padding: 2px 6px; }
    .gal-bookmarks .bmark .bx:hover { color: #e87a7a; }
    .gal-bookmarks .bmark-empty { color: #8a8aaa; font-size: 12px; padding: 8px 10px; }
    .gal-header select {
      background: #22223a; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 4px 8px; font-size: 12px; max-width: 220px;
    }
    .gal-status { font-size: 11px; color: #6c6c8e; flex: 1; }
    .gal-btn.toggled { background: #5b4a8a; border-color: #7a6aaa; color: #fff; }
    /* View filter: [All | Active | Pending] — server-side filtered listing */
    .gal-viewseg { display: flex; gap: 0; }
    .gal-viewseg .ee-btn { border-radius: 0; margin-right: -1px; font-size: 11px; padding: 4px 10px; }
    .gal-viewseg .ee-btn:first-child { border-radius: 4px 0 0 4px; }
    .gal-viewseg .ee-btn:last-child { border-radius: 0 4px 4px 0; margin-right: 0; }
    .gal-viewseg .ee-btn .cnt { color: #e87a7a; font-weight: 700; }
    /* Select mode: filled/inverted active pill, same treatment as view pills */
    .gal-btn.selecting { background: #3a3ab0; border-color: #7a7aff; color: #fff;
      box-shadow: 0 0 8px rgba(90,90,255,0.5); }
    .gal-btn.danger { border-color: #7a3a3a; color: #e87a7a; }
    .gal-btn.danger.toggled { background: #6a2020; color: #ffd0d0; box-shadow: 0 0 8px rgba(220,60,60,0.6); }
    /* G10 provenance drawer (2026-12-09): default closed everywhere.
       Scoped single-class selectors (no bare-element rules) — the
       (0,2,1) specificity lesson for anything near the search input. */
    .gal-btn .prov-badge { background: #5b4a8a; color: #fff; font-size: 10px;
      padding: 1px 6px; border-radius: 8px; font-weight: 700; margin-left: 4px; }
    .gal-provdrawer { border-top: 1px solid #2a2a44; background: #12121f; }
    .gal-provdrawer[hidden] { display: none; }
    /* Work queues (2026-12-16; fullscreen 2026-12-19): takeover owns
       the viewport — internal scroll only, grid never scrolls beneath. */
    .gal-queuedrawer { position: fixed; inset: 0; z-index: 150;
      background: #12121f; overflow-y: auto; overscroll-behavior: contain;
      padding-top: env(safe-area-inset-top); }
    .gal-queuedrawer[hidden] { display: none; }
    .gal-cell .gal-tagbtn { position: absolute; top: 4px; left: 4px;
      width: 44px; height: 44px; border-radius: 50%; border: none;
      background: rgba(0,0,0,0.55); color: #fff; font-size: 17px;
      cursor: pointer; opacity: 0; z-index: 2; }
    .gal-cell:hover .gal-tagbtn, .gal-cell .gal-tagbtn:focus-visible { opacity: 1; }
    @media (hover: none) { .gal-cell .gal-tagbtn { opacity: 0.85; } }
    #tabbar .tab .marking-badge {
      background: #a02020; color: #fff; font-size: 9px; padding: 1px 6px;
      border-radius: 8px; font-weight: 700; letter-spacing: 0.5px;
    }
    .gal-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
      grid-auto-rows: 130px; gap: 8px; padding: 12px 16px; overflow-y: auto; flex: 1; align-content: start;
      transition: box-shadow 0.2s;
    }
    .gal-grid.marking { box-shadow: inset 0 0 0 3px #a02020, inset 0 0 40px rgba(160,20,20,0.25); }
    .gal-grid.marking::after { content: ''; }
    .gal-cell { position: relative; border-radius: 6px; overflow: hidden; cursor: pointer;
      background: #1a1a2e; border: 2px solid transparent; }
    .gal-cell img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .gal-cell .check {
      position: absolute; top: 4px; right: 4px; width: 22px; height: 22px;
      border-radius: 50%; background: rgba(0,0,0,0.55); color: #fff;
      font-size: 13px; line-height: 22px; text-align: center; display: none;
    }
    .gal-cell.sel { border-color: #7a7aff; }
    .gal-cell.sel .check { display: block; background: #5a5aff; }
    .gal-cell.marked { border-color: #d04040; }
    .gal-cell.marked img { filter: brightness(0.7) sepia(0.3) hue-rotate(-30deg); }
    .gal-cell.marked .check { display: block; background: #a02020; }
    /* Async thumb reveal (2026-10-08i): skeleton shimmer until decoded,
       then a single opacity fade. Cells keep fixed grid geometry, so no
       reflow when images land. */
    .gal-cell.thumb-loading { background: linear-gradient(110deg, #1a1a2e 30%, #24243c 45%, #1a1a2e 60%); background-size: 200% 100%; animation: gal-shimmer 1.4s linear infinite; }
    .gal-cell.thumb-loading img { opacity: 0; }
    .gal-cell.thumb-loaded img { opacity: 1; transition: opacity 0.25s ease-in; }
    @keyframes gal-shimmer { to { background-position: -200% 0; } }
    /* Folder listing minimize (2026-12-18): remembered; the header
       📁 Folders toggle is the slim expand affordance. */
    .gal-folders-min .gal-cell.folder { display: none !important; }
    .gal-folders-min .gal-folders { display: none !important; }
    /* Folder cards (2026-10-09e): descend into subfolders */
    .gal-cell.folder { display: flex; flex-direction: column; align-items: center;
      justify-content: center; gap: 4px; background: #20203a; border-color: #3a3a5c; }
    .gal-cell.folder .ficon { font-size: 30px; }
    .gal-cell.folder .fname2 { color: #c8c8e8; font-size: 11px; max-width: 95%;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    /* Promote lives in the lightbox viewer bar (2026-10-09c): cards are
       clean thumbnails; 44px touch target on the viewer action. */
    /* Pending-delete badge (All view + pending filter): red edge + tint */
    .gal-cell.ispending { border-color: #d04040; }
    .gal-cell.ispending img { filter: sepia(0.35) hue-rotate(-30deg) brightness(0.8); }
    .gal-cell.ispending::before {
      content: 'DELETION'; position: absolute; top: 4px; left: 4px; z-index: 2;
      background: #a02020; color: #fff; font-size: 8px; font-weight: 700;
      padding: 1px 5px; border-radius: 6px; letter-spacing: 0.5px;
    }
    .gal-cell .pd-return { position: absolute; bottom: 20px; left: 50%;
      transform: translateX(-50%); display: none; font-size: 10px; padding: 2px 8px; }
    .gal-view-pending .gal-cell .pd-return { display: block; }
    /* Champion highlight (post-ladder): gold ring + one-time flash */
    .gal-cell.champion { border-color: #e8b84d; box-shadow: 0 0 10px rgba(232,184,77,0.55); }
    .gal-cell.champion::after {
      content: '👑'; position: absolute; top: 4px; right: 4px; font-size: 14px;
      text-shadow: 0 0 4px rgba(0,0,0,0.8);
    }
    @keyframes champ-flash { 0%,100% { box-shadow: 0 0 4px rgba(232,184,77,0.3); }
      50% { box-shadow: 0 0 26px rgba(232,184,77,0.95); } }
    .gal-cell.champion.flash { animation: champ-flash 1.2s ease-in-out 2; }
    .gal-cell .name {
      position: absolute; bottom: 0; left: 0; right: 0; padding: 2px 6px;
      background: rgba(0,0,0,0.6); color: #c8c8e8; font-size: 10px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    /* Sticky bars: curation action bar + delete-mode marking bar + pending bar */
    .gal-bar {
      display: none; align-items: center; gap: 10px; flex-wrap: wrap;
      padding: 8px 16px; background: #1d1d33; border-top: 1px solid #4a4a6c;
    }
    .gal-bar.on { display: flex; }
    .gal-bar .msg { font-size: 12px; color: #b0b0d0; flex: 1 1 180px;
      min-width: min(180px, 60vw); overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; }
    /* 40px touch convention (matches dupe.js touch buttons) for every
       multi-select bar action, → FaceCycle included. */
    .gal-bar .ee-btn { min-height: 40px; }
    .gal-bar.marking { background: #2a1216; border-top-color: #a02020; }
    /* Pending filter sticky bottom bar — destructive action lives LOW and LEFT
       (iPad thumb-zone rule): never top-right under the operator's thumb. */
    .gal-bar.pendingbar { background: #2a1216; border-top-color: #a02020; }
    .gal-bar.pendingbar .msg { white-space: pre-wrap; }
    .gal-bar.pendingbar .ee-btn.primary { background: #6a2020; border-color: #d04040; }
    .gal-bar.pendingbar.confirming .ee-btn.primary { background: #a02020; }
    /* G9 move sheet (2026-12-09): a plain modal list of candidate
       folders; scoped selectors keep specificity local. */
    .gal-movesheet { position: absolute; inset: 0; z-index: 90; background: rgba(8,8,16,0.7);
      display: flex; align-items: center; justify-content: center; }
    .gal-movesheet[hidden] { display: none; }
    .gal-movesheet-card { background: #1d1d33; border: 1px solid #4a4a6c; border-radius: 10px;
      padding: 14px 16px; min-width: min(320px, 86vw); max-height: 70vh;
      display: flex; flex-direction: column; gap: 10px; }
    .gal-movesheet-title { color: #e0e0f0; font-size: 14px; font-weight: 600; }
    .gal-movesheet-list { display: flex; flex-direction: column; gap: 6px; overflow-y: auto; }
    .gal-movesheet-list .mvdir { text-align: left; background: #22223a; color: #e0e0f0;
      border: 1px solid #4a4a6c; border-radius: 6px; padding: 8px 12px; min-height: 40px;
      font-size: 13px; cursor: pointer; }
    .gal-movesheet-list .mvdir:hover { border-color: #7a7aff; color: #fff; }
    .gal-movesheet-list .mvdir:disabled { opacity: 0.5; cursor: default; }
    .gal-movesheet-list .mvdir .mvn { color: #8a8aaa; font-size: 11px; }
    .gal-movecrumbs { display: flex; align-items: center; gap: 2px; flex-wrap: wrap; }
    .gal-movecrumbs .crumb { background: transparent; border: none; color: #8a8aaa;
      font-size: 12px; padding: 6px; min-height: 36px; cursor: pointer; border-radius: 4px; }
    .gal-movecrumbs .crumb:hover { color: #e0e0f0; background: #22223a; }
    .gal-movecrumbs .crumb:last-child { color: #e0e0f0; font-weight: 600; }
    .gal-movecrumbs .csep { color: #4a4a6c; font-size: 12px; }
    .gal-movefoot { display: flex; gap: 8px; }
    .gal-movefoot .ee-btn { flex: 1; min-height: 44px; }
    .gal-movesheet-sub { color: #8a8aaa; font-size: 11px; }
    .gal-viewer {
      display: none; position: absolute; inset: 0; background: rgba(8,8,16,0.96);
      z-index: 50; flex-direction: column; touch-action: none;
    }
    .gal-viewer .bar {
      display: flex; align-items: center; gap: 10px; padding: 10px 16px;
      background: #161628; border-bottom: 1px solid #2a2a44; flex-wrap: wrap;
    }
    /* Filename stays glanceable (2026-12-27): it had flex:1 with no
       floor, so the ~15 action buttons squeezed it to zero width.
       Now it holds a minimum share and the buttons wrap below it;
       truncation eats the trailing meta first, full path in title. */
    .gal-viewer .bar .fname { color: #e0e0f0; font-size: 13px; font-weight: 600;
      flex: 1 1 240px; min-width: min(240px, 70vw);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .gal-viewer .details { padding: 6px 16px; color: #8a8aaa; font-size: 12px;
      background: #161628; border-bottom: 1px solid #2a2a44;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .gal-viewer .details:empty { display: none; }
    /* Prompt/data drawer (2026-12-09): default collapsed — the image
       fills the viewer until ℹ️ Data is tapped. */
    .gal-viewer .gal-vdata { background: #161628; }
    .gal-viewer .gal-vdata[hidden] { display: none; }
    .gal-viewer .stage { position: relative; flex: 1; display: flex; align-items: center; justify-content: center;
      overflow: hidden; min-height: 0; touch-action: none; }
    .gal-viewer .stage img { max-width: 100%; max-height: 100%; object-fit: contain; touch-action: none; }
    .gal-viewer.zoomed .navzone { display: none; }
    .gal-viewer .bar .ee-btn { min-height: 44px; }
    .gal-viewer .moved-note {
      display: none; position: absolute; top: 50%; left: 50%; transform: translate(-50%,-50%);
      background: rgba(20,20,40,0.85); color: #b0b0d0; font-size: 14px;
      padding: 12px 20px; border-radius: 8px; border: 1px solid #4a4a6c;
      pointer-events: none;
    }
    /* Nav zones live inside the stage (2026-12-04): positioned
       against it, so they never cover the Prompt/Provenance
       sections below the stage — their Copy + expand controls
       were untappable behind the next zone. */
    .gal-viewer .navzone { position: absolute; top: 0; bottom: 0; width: 30%;
      display: flex; align-items: center; justify-content: center; font-size: 34px;
      color: rgba(255,255,255,0.25); cursor: pointer; user-select: none; -webkit-user-select: none;
      touch-action: none; }
    .gal-viewer .navzone:hover { color: rgba(255,255,255,0.6); }
    .gal-viewer .navzone.left { left: 0; }
    .gal-viewer .navzone.right { right: 0; }
    /* Mobile (2026-12-08): backstop floor so the grid can never collapse
       below a usable strip no matter what else loads above/below it. */
    @media (max-width: 900px) {
      /* Mobile triage (2026-12-17): bank + sort tuck into the ⋯ More
         menu — grid + viewer stay core. */
      .gal-header select[data-act="bank"],
      .gal-header select[data-act="sort"] { display: none; }
      .gal-header .ee-more-btn { display: inline-flex; }
      .gal-grid { min-height: 40vh; }
      /* Viewer bar tuck (2026-12-17): Promote, Data, zoom, × stay on
         the bar; the nine other actions live in the bar's ⋯ More. */
      .gal-viewer .bar [data-act="viewer-worktag"],
      .gal-viewer .bar [data-act="viewer-copy"],
      .gal-viewer .bar [data-act="set-working"],
      .gal-viewer .bar [data-act="to-update"],
      .gal-viewer .bar [data-act="viewer-delete"],
      .gal-viewer .bar [data-act="viewer-similar"],
      .gal-viewer .bar [data-act="viewer-refresh"],
      .gal-viewer .bar [data-act="viewer-replace"] { display: none; }
      .gal-viewer .bar .gal-vmore { display: inline-flex; }
      .gal-viewer .bar .fname { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      /* Tighten (2026-12-08b): the wrapped header rows read as loose
         bands on a phone; smaller gap + padding pulls them together. */
      .gal-header { gap: 4px; padding: 8px 12px; }
      .gal-row { gap: 6px; }
      /* Folder strip (2026-12-08b): on mobile folder cells leave the
         image grid and live in a horizontal chip row above it — the
         tree index stays reachable without eating grid real estate.
         syncFolderStrip() moves the cells; this styles them. */
      .gal-folders { display: none; gap: 8px; overflow-x: auto; padding: 8px 12px; scrollbar-width: none; }
      .gal-folders .gal-cell.folder { flex-direction: row; min-width: 110px; height: 44px;
        padding: 0 12px; gap: 8px; }
      .gal-folders .gal-cell.folder .ficon { font-size: 18px; }
      .gal-header h1 { font-size: 15px; }
      .gal-header h1 .subtitle { display: none; }
      [data-act="toggle-controls"] { display: inline-block; }
      .gal-ctl { display: none; }
      .gal-header.show-ctl .gal-ctl { display: flex; flex-wrap: wrap; gap: 10px; }
      .gal-crumbs { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; }
      /* Back-chip nav (2026-12-08c): replaces the crumb trail on mobile. */
      .crumb-up { background: #22223a; border: 1px solid #4a4a6c; color: #e0e0f0;
        min-height: 44px; padding: 0 14px; border-radius: 6px; font-size: 14px;
        cursor: pointer; flex: none; max-width: 60vw; overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap; }
      .crumb-up:hover { color: #e0e0f0; }
      .crumb-cur { color: #e0e0f0; font-weight: 600; font-size: 14px;
        overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      /* Viewer provenance (2026-12-08c): the head line and the no-record
         placeholders crowd the zoomed image on a phone — compact the
         section and hide the placeholder lines (body is already closed
         by default; ▾ expands). */
      .gal-viewer .bar { flex-wrap: wrap; gap: 6px; padding: 8px 10px; }
      .gal-viewer [data-id="viewer-prov"] .ee-prov { border-top: none; margin: 0; padding: 2px 16px 4px; }
      .gal-viewer [data-id="viewer-prov"] .ee-prov > .quiet { display: none; }
      .gal-viewer [data-id="viewer-prov"] .psummary { display: none; }
      .gal-crumbs .crumb { flex-shrink: 0; max-width: 42vw; overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap; }
      .gal-header select, .gal-header .ee-btn, .gal-crumbs .crumb,
      .gal-bookmarks .bmark, .gal-bookmarks .bmark-toggle,
      .gal-bookmarks .bmark-caret { min-height: 44px; min-width: 44px; }
      .gal-header select { font-size: 16px; }
    }
  </style>
  <div class="gal-header">
    <div class="gal-row gal-row1">
    <h1>Gallery <span class="subtitle">— generated images</span></h1>
    <button class="ee-btn gal-btn" data-act="toggle-controls" title="Show or hide the gallery controls">☰ Controls</button>
    <button class="ee-btn gal-btn" data-act="toggle-folders" title="Minimize or show the folder listing">📁 Folders ▾</button>
    <button class="ee-btn gal-btn" data-act="toggle-queues" title="Work queues — every tagged image across all folders and banks; open one in Studio or FaceCycle">🏷 Queues <span class="prov-badge" data-id="queue-count" hidden></span></button>
    <div class="gal-crumbs" data-id="crumbs"></div>
    <div class="gal-bookmarks" data-id="bookmarks"></div>
    <select data-act="bank" title="Gallery bank — primary is the Comfy output folder; extra banks are read-only unless marked writable"></select>
    <select data-act="sort" title="Sort — server-side, applies to the whole folder listing and its paging">
      <option value="new">Newest first</option>
      <option value="old">Oldest first</option>
      <option value="name">Name A→Z</option>
      <option value="name_desc">Name Z→A</option>
    </select>
    </div>
    <div class="gal-row gal-row2 gal-ctl">
    <button class="ee-btn gal-btn gal-refresh" data-act="refresh" title="Refresh — check the current folder for new/removed files (cheap: does nothing when nothing changed)" aria-label="Refresh">⟳</button>
    <button class="ee-btn gal-btn" data-act="new-folder" title="Create a new folder in the current folder">📁＋ New folder</button>
    <div class="gal-viewseg">
      <button class="ee-btn gal-btn" data-act="view-all">All</button>
      <button class="ee-btn gal-btn toggled" data-act="view-active">Active</button>
      <button class="ee-btn gal-btn" data-act="view-pending">🗑 Deletion (<span data-id="pending-count">0</span>)</button>
    </div>
    <span class="gal-status" data-id="status"></span>
    <button class="ee-btn gal-btn" data-act="toggle-provsearch" title="Open or close the provenance search panel">🔎 Provenance search <span class="prov-badge" data-id="prov-count" hidden></span></button>
    <button class="ee-btn gal-btn" data-act="dupe-review" title="Queue an incremental duplicate review of this folder — new files are checked against the existing dupe families, never a cold re-scan">🔍 Dupe review</button>
    <button class="ee-btn gal-btn" data-act="select-mode">☰ Select</button>
    <button class="ee-btn gal-btn danger" data-act="delete-mode" title="Mark images for pending delete" aria-label="Mark for deletion">🚨</button>
    </div>
  </div>
  <div class="gal-folders" data-id="folders"></div>
  <div class="gal-queuedrawer" data-id="queue-drawer" hidden></div>
  <div class="gal-grid" data-id="grid"></div>
  <!-- Issue #14 A2 / G10 (2026-12-09): provenance search lives in a
       drawer, default CLOSED on mobile AND desktop — the grid gets its
       space back until the operator asks for it. The in-drawer mobile
       results toggle (restoggle) still works where it serves. -->
  <div class="gal-provdrawer" data-id="prov-drawer" hidden>
    <div data-id="prov-search"></div>
  </div>
  <div class="gal-bar" data-id="action-bar">
    <span class="msg" data-id="sel-msg"></span>
    <button class="ee-btn" data-act="clear-sel">Clear</button>
    <button class="ee-btn" data-act="blend-pair" style="display:none">Blend pair</button>
    <button class="ee-btn" data-act="to-studio-two" style="display:none" title="Send both selected images to Studio as a two-image job — first clicked lands in slot 1">🎨 Send 2 to Studio</button>
    <button class="ee-btn" data-act="to-facecycle-multi" style="display:none">→ FaceCycle</button>
    <button class="ee-btn" data-act="to-puppet-multi" style="display:none">→ Puppet layers</button>
    <button class="ee-btn" data-act="move-multi" style="display:none" title="Move the selected images into another folder of the same bank">📁 Move to folder…</button>
    <button class="ee-btn" data-act="promote-multi" style="display:none">⬆ Promote</button>
    <button class="ee-btn primary" data-act="ladder">Ladder <span data-id="sel-count">0</span></button>
  </div>
  <div class="gal-bar marking" data-id="marking-bar">
    <span class="msg" data-id="mark-msg" title="Click toggles one image; shift-click marks the whole visible range from the last clicked image">Marking for delete — nothing is deleted until you confirm in the Deletion view. <small>Shift-click marks a range.</small></span>
    <button class="ee-btn" data-act="exit-marking">Exit marking</button>
    <button class="ee-btn primary" data-act="done-marking">✓ Done marking (<span data-id="mark-count">0</span>)</button>
  </div>
  <div class="gal-bar pendingbar" data-id="pending-bar">
    <button class="ee-btn primary" data-act="pd-delete-all">Delete all</button>
    <button class="ee-btn" data-act="pd-audit" title="Last pending-manifest mutations">◷ audit</button>
    <span class="msg" data-id="pd-msg"></span>
  </div>
  <div class="gal-movesheet" data-id="move-sheet" hidden>
    <div class="gal-movesheet-card">
      <div class="gal-movesheet-title">Move N images to…</div>
      <div class="gal-movecrumbs" data-id="move-crumbs"></div>
      <div class="gal-movesheet-sub" data-id="move-sub"></div>
      <div class="gal-movesheet-list" data-id="move-dirs"></div>
      <div class="gal-movefoot">
        <button class="ee-btn" data-act="move-cancel">Cancel</button>
        <button class="ee-btn primary" data-act="move-here">Move here</button>
      </div>
    </div>
  </div>
  <div class="gal-viewer" data-id="viewer">
    <div class="bar">
      <span class="fname" data-id="viewer-name"></span>
      <button class="ee-btn primary" data-act="viewer-promote" title="Promote to Library (P)">⬆ Promote</button>
      <button class="ee-btn" data-act="viewer-worktag" title="Work tags — tag into a queue, create a tag, sticky mode (Shift+T)">🏷 Tag…</button>
      <button class="ee-btn" data-act="viewer-worktag-repeat" title="Apply the last added tag set (T); in sticky mode also advances" hidden></button>
      <button class="ee-btn" data-act="viewer-workflow-save" title="Save this image + its embedded Comfy workflow to the Workflow tab">🧩 Save workflow</button>
      <button class="ee-btn" data-act="viewer-copy" title="Copy this image to the clipboard (downloads if clipboard is unavailable)">⧉ Copy</button>
      <button class="ee-btn" data-act="set-working" title="Set as the Studio working image — stays loaded across tabs and reloads">📌 Working</button>
      <button class="ee-btn" data-act="to-update" title="Set as the Studio working image and open Studio (Refine view)">🎨 Studio</button>
      <button class="ee-btn danger" data-act="viewer-delete" title="Mark for deletion (Delete key) — nothing is deleted until you confirm in the Deletion view">🗑 Delete</button>
      <button class="ee-btn" data-act="viewer-data" title="Show or hide the Prompt/data panel — collapsed by default so the image fills the viewer">ℹ️ Data</button>
      <button class="ee-btn" data-act="viewer-similar" title="Find similar — nearest fingerprinted neighbors (Odds-barred included); select and link into a true family by your eye">◎ Similar</button>
    <button class="ee-btn" data-act="viewer-zoom-out" title="Zoom out">−</button>
      <button class="ee-btn" data-act="viewer-zoom-in" title="Zoom in">＋</button>
      <button class="ee-btn" data-act="viewer-zoom-fit" title="Reset zoom to fit">Fit</button>
      <button class="ee-btn" data-act="viewer-refresh" title="Re-fetch this image fresh from the server — use after an overwrite, or when the cached image looks stale">↻ Refresh</button>
      <button class="ee-btn" data-act="viewer-replace" title="Replace this image in place — paste or browse a new version (asks first, overwrites the same file)">⇄ Replace…</button>
      <button class="ee-btn" data-act="close">✕</button>
    </div>
    <div class="stage"><img data-id="viewer-img" alt="">
      <div class="navzone left" data-act="prev">‹</div>
      <div class="navzone right" data-act="next">›</div>
    </div>
    <!-- Prompt/data drawer (2026-12-09): the details line + Prompt and
         Provenance sections live in one drawer below the stage,
         default COLLAPSED on every image open — the image fills the
         viewer until the operator asks for the data. The ℹ️ Data
         control toggles it; nothing is persisted (a tap sticks for
         this image only, matching the sections' own no-persistence
         rule). -->
    <div class="gal-vdata" data-id="viewer-data" hidden>
    <div class="details" data-id="viewer-details"></div>
    <div data-id="viewer-prompt"></div>
    <div data-id="viewer-prov"></div>
    </div>
    <div class="moved-note" data-id="viewer-note">already moved — › for next</div>
  </div>`;
}

export class Gallery {
  constructor(panel) {
    panel.innerHTML = panelHTML();
    this.panel = panel;
    this.el = {
      folders: panel.querySelector('[data-id="folders"]'),
      queueDrawer: panel.querySelector('[data-id="queue-drawer"]'),
      queueCount: panel.querySelector('[data-id="queue-count"]'),
      grid: panel.querySelector('[data-id="grid"]'),
      crumbs: panel.querySelector('[data-id="crumbs"]'),
      bookmarks: panel.querySelector('[data-id="bookmarks"]'),
      status: panel.querySelector('[data-id="status"]'),
      provDrawer: panel.querySelector('[data-id="prov-drawer"]'),
      provCount: panel.querySelector('[data-id="prov-count"]'),
      selectBtn: panel.querySelector('[data-act="select-mode"]'),
      deleteBtn: panel.querySelector('[data-act="delete-mode"]'),
      viewBtns: {
        all: panel.querySelector('[data-act="view-all"]'),
        active: panel.querySelector('[data-act="view-active"]'),
        pending: panel.querySelector('[data-act="view-pending"]'),
      },
      pendingCount: panel.querySelector('[data-id="pending-count"]'),
      actionBar: panel.querySelector('[data-id="action-bar"]'),
      selMsg: panel.querySelector('[data-id="sel-msg"]'),
      selCount: panel.querySelector('[data-id="sel-count"]'),
      blendPairBtn: panel.querySelector('[data-act="blend-pair"]'),
      studioTwoBtn: panel.querySelector('[data-act="to-studio-two"]'),
      fcBtn: panel.querySelector('[data-act="to-facecycle-multi"]'),
      markingBar: panel.querySelector('[data-id="marking-bar"]'),
      markMsg: panel.querySelector('[data-id="mark-msg"]'),
      markCount: panel.querySelector('[data-id="mark-count"]'),
      viewer: panel.querySelector('[data-id="viewer"]'),
      viewerData: panel.querySelector('[data-id="viewer-data"]'),
      viewerName: panel.querySelector('[data-id="viewer-name"]'),
      viewerDetails: panel.querySelector('[data-id="viewer-details"]'),
      viewerPrompt: panel.querySelector('[data-id="viewer-prompt"]'),
      viewerProv: panel.querySelector('[data-id="viewer-prov"]'),
      viewerImg: panel.querySelector('[data-id="viewer-img"]'),
      viewerNote: panel.querySelector('[data-id="viewer-note"]'),
      pendingBar: panel.querySelector('[data-id="pending-bar"]'),
      bankSel: panel.querySelector('[data-act="bank"]'),
      sortSel: panel.querySelector('[data-act="sort"]'),
      pdMsg: panel.querySelector('[data-id="pd-msg"]'),
      pdDeleteAll: panel.querySelector('[data-act="pd-delete-all"]'),
      moveSheet: panel.querySelector('[data-id="move-sheet"]'),
      moveDirs: panel.querySelector('[data-id="move-dirs"]'),
      moveCrumbs: panel.querySelector('[data-id="move-crumbs"]'),
      moveSub: panel.querySelector('[data-id="move-sub"]'),
      moveHere: panel.querySelector('[data-act="move-here"]'),
      moveTitle: panel.querySelector('.gal-movesheet-title'),
      newFolderBtn: panel.querySelector('[data-act="new-folder"]'),
    };
    // Issue #14 A2 / G10 (2026-12-09): provenance search in a drawer,
    // default CLOSED on every breakpoint. Opening is explicit (the
    // 🔎 control); a MutationObserver on the search status line feeds
    // the cheap count badge on the control. This supersedes the
    // mobile-only controls-drawer placement (2026-12-08b).
    if (this.el.provDrawer) {
      renderProvenanceSearch(this.el.provDrawer.querySelector('[data-id="prov-search"]'), {
        onOpen: (r) => this.openProvenanceResult(r),
      });
      const statusEl = this.el.provDrawer.querySelector('.ee-provsearch .status');
      if (statusEl) {
        this._provObs = new MutationObserver(() => {
          const m = statusEl.textContent.match(/^(\d+) result/);
          if (m) { this.el.provCount.textContent = m[1]; this.el.provCount.hidden = false; }
        });
        this._provObs.observe(statusEl, { childList: true, characterData: true, subtree: true });
      }
      this.bindProvToggle();
    }
    this.items = [];
    this.cursor = null;
    // Mobile folder strip: keep cells on the correct side of the 900px
    // breakpoint when the window flips (rotate, resize, devtools).
    window.matchMedia('(max-width: 900px)').addEventListener('change',
      () => this.syncFolderStrip());
    // Folder bookmarks + last folder (2026-11-29): the last-opened
    // folder is restored on reload ('' = root); bookmarks are plain
    // folder paths in localStorage, bank-agnostic like the restore.
    this.dir = loadLastDir();
    this.bookmarks = loadBookmarks();
    this._bmarkOpen = false;
    this.writable = true;   // current bank writability, from the listing
    this.moveBrowseDir = '';
    this._moveGen = 0;
    // Move-picker folder cache (2026-12-27): browsed levels render
    // instantly on reopen; invalidation is stale-while-revalidate
    // (gallery-move.js). Seeded by the listing itself below.
    this.moveCache = new MoveFolderCache();
    this.bank = 'primary';
    this.sort = 'new';   // Chunk D: server-side sort (new|old|name|name_desc)
    this.banks = [];
    this.lastSelKey = null;   // shift-click range anchor (keyOf)
    this.lastMarkKey = null;  // shift-click range anchor for delete-marking (keyOf) — separate from select mode
    this.lastMarkDir = null;  // direction of the anchor's last plain-click toggle — the range follows it
    this.dupePoll = null;
    this.viewIdx = -1;
    this.viewFilter = 'active';    // all | active | pending (server-side filter)
    this.pendingSet = new Set();   // manifest paths, mirrors /api/pending
    this.pdBytes = 0;
    this.championPath = null;      // last ladder champion, for Gallery highlight
    this.loading = false;
    this.listingLoaded = false;  // a listing page has landed (listing-sync gate)
    this.gen = 0;                 // bumps on reload: in-flight loadMore results from an older view are dropped
    this.anchor = null;           // {path, off, top}: where the user is, tracked while the tab is visible
    this.anchorRaf = 0;
    this.championPending = false; // flash/scroll to the champion once per Ladder round
    this.selectMode = false;
    this.deleteMode = false;
    // Work queues (2026-12-16): per-item tag cache (invalidated on
    // every picker/queue change — never a stale filter answer) + the
    // named set for the picker. No permanent chip row: queues live in
    // the header drawer, tagging in the viewer/grid picker.
    this.wtByPath = new Map();
    this.wtNames = [];
    this.queuePanel = null;
    this.selected = new Map();  // path -> item (ladder/blend selection)
    this.pdBytes = 0;
    this.markTouched = new Map(); // path -> desired on-state; committed on exit
    this.io = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const img = e.target.querySelector('img');
        if (img && img.dataset.src) { img.src = img.dataset.src; delete img.dataset.src; }
        this.io.unobserve(e.target);
      }
    }, { rootMargin: '900px' });   // thumbs are warmed server-side: ask a few rows early
    this.el.grid.addEventListener('scroll', () => {
      // Prefetch ~1.5 screens ahead so the next page is usually in before you get there.
      if (this.el.grid.scrollTop + this.el.grid.clientHeight >= this.el.grid.scrollHeight - 1500) this.loadMore();
      this.noteScroll();
    });
    this.bindChrome();
    this.bindViewer();
    this.bindCrossModule();
    this.renderCrumbs();
    this.renderBookmarks();
    this.refreshWorkTagNames();
    this.syncManifest();
    this.reload();  // initial listing — never rely on syncManifest's changed-path
  }

  fileUrl(item) {
    const path = typeof item === 'string' ? item : relOf(item);
    const bank = typeof item === 'string' ? null : item.bank;
    return `/api/gallery/file?path=${encodeURIComponent(path)}` +
      (bank && bank !== 'primary' ? `&bank=${encodeURIComponent(bank)}` : '');
  }

  thumbUrl(item) {
    const path = relOf(item);
    const bank = item.bank;
    return `/api/gallery/thumb?path=${encodeURIComponent(path)}` +
      (bank && bank !== 'primary' ? `&bank=${encodeURIComponent(bank)}` : '');
  }

  // G10 drawer toggle (2026-12-09): the labeled control opens/closes the
  // provenance search drawer on BOTH mobile and desktop; the grid keeps
  // its space whenever it is closed. The drawer body lazily starts the
  // search only when first opened (renderProvenanceSearch runs one browse
  // query on mount — deferring mount to first open keeps the default
  // closed state truly zero-cost).
  bindProvToggle() {
    const btn = this.panel.querySelector('[data-act="toggle-provsearch"]');
    btn.addEventListener('click', () => {
      const open = this.el.provDrawer.hidden;
      this.el.provDrawer.hidden = !open;
      btn.classList.toggle('toggled', open);
    });
  }

  // ---- toolbar / sticky bars --------------------------------------------
  bindChrome() {
    const act = n => this.panel.querySelector(`[data-act="${n}"]`);
    // Mobile header collapse (2026-12-08): the toggle is display:none
    // above 900px, so this listener is inert on desktop.
    act('toggle-controls').addEventListener('click', () => {
      const header = this.panel.querySelector('.gal-header');
      const open = header.classList.toggle('show-ctl');
      act('toggle-controls').textContent = open ? '✕ Controls' : '☰ Controls';
    });
    this.el.selectBtn.addEventListener('click', () => this.setSelectMode(!this.selectMode));
    this.el.deleteBtn.addEventListener('click', () => this.setDeleteMode(!this.deleteMode));
    act('clear-sel').addEventListener('click', () => this.clearSelection());
    act('ladder').addEventListener('click', () => this.launchLadder());
    this.el.blendPairBtn.addEventListener('click', () => this.launchBlendPair());
    this.el.studioTwoBtn.addEventListener('click', () => this.launchStudioTwo());
    this.el.fcBtn.addEventListener('click', () => this.launchFaceCycle());
    act('done-marking').addEventListener('click', () => this.setDeleteMode(false));
    act('exit-marking').addEventListener('click', () => this.setDeleteMode(false));
    for (const v of ['all', 'active', 'pending']) {
      this.el.viewBtns[v].addEventListener('click', () => this.setViewFilter(v));
    }
    this.el.pdDeleteAll.addEventListener('click', () => this.pdConfirmStep());
    act('pd-audit').addEventListener('click', () => this.pdAudit());
    act('refresh').addEventListener('click', () => this.cheapRefresh());
    act('dupe-review').addEventListener('click', () => this.queueDupeReview());
    act('toggle-queues').addEventListener('click', () => this.toggleQueues());
    // Folder listing minimize (2026-12-18), remembered across reloads.
    this._foldersMin = false;
    try { this._foldersMin = localStorage.getItem('ellieedit.gallery.foldersMin') === '1'; } catch {}
    this.applyFoldersMin();
    act('toggle-folders').addEventListener('click', () => {
      this._foldersMin = !this._foldersMin;
      try { localStorage.setItem('ellieedit.gallery.foldersMin', this._foldersMin ? '1' : '0'); } catch {}
      this.applyFoldersMin();
    });
    act('to-puppet-multi').addEventListener('click', () => this.launchPuppetMulti());
    act('move-multi').addEventListener('click', () => this.openMoveSheet());
    act('move-cancel').addEventListener('click', () => { this.el.moveSheet.hidden = true; });
    act('move-here').addEventListener('click', () => this.moveSelected(this.moveBrowseDir));
    act('new-folder').addEventListener('click', () => this.createFolder());
    // Bookmark dropdown closes on outside click / Escape.
    document.addEventListener('click', (e) => {
      if (this._bmarkOpen && !this.el.bookmarks.contains(e.target)) {
        this._bmarkOpen = false; this.renderBookmarks();
      }
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && this._bmarkOpen) {
        this._bmarkOpen = false; this.renderBookmarks();
      }
    });
    act('promote-multi').addEventListener('click', () => this.promoteMulti());
    this.el.bankSel.addEventListener('change', () => this.setBank(this.el.bankSel.value));
    this.el.sortSel.addEventListener('change', () => {
      this.sort = this.el.sortSel.value || 'new';
      this.reload();
    });
    this.loadBanks();
  }

  async loadBanks() {
    try {
      const j = await fetch('/api/gallery/banks').then(r => r.json());
      this.banks = j.banks || [];
      this.el.bankSel.innerHTML = '';
      for (const b of this.banks) {
        const o = document.createElement('option');
        o.value = b.id;
        o.textContent = b.writable ? b.label : `${b.label} (read-only)`;
        this.el.bankSel.appendChild(o);
      }
      this.el.bankSel.value = this.bank;
    } catch { /* single-bank fallback: the select stays empty */ }
  }

  setBank(bank) {
    if (this.bank === bank) return;
    this.bank = bank;
    this.dir = '';
    saveLastDir('');
    this.renderCrumbs();
    this.renderBookmarks();
    this.reload();
  }

  // New folder (2026-12-17): prompt, validate client-side (server
  // re-validates + jails), create in the current folder, slide the
  // folder card in place — no listing refetch.
  async createFolder() {
    if (!this.writable) { this.toast('This bank is read-only — cannot create folders', true); return; }
    const raw = window.prompt(`New folder in ${this.dir || 'the bank root'}:`);
    if (raw === null) return;
    const v = validateFolderName(raw);
    if (!v.ok) { this.toast(v.error, true); return; }
    try {
      const r = await fetch('/api/gallery/mkdir', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ dir: this.dir, name: v.name, bank: this.bank }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || r.status);
      this.moveCache.addFolder(this.bank, this.dir, v.name);
      if (this.viewFilter !== 'pending') this.addFolderCell(v.name);
      this.toast(`Created folder ${j.dir || v.name}`);
    } catch (err) {
      this.toast(`New folder failed: ${err.message}`, true);
    }
  }

  // ---- in-gallery dupe review queue (v1.5) -------------------------------
  // Scoped to the current bank + folder; the server scan is incremental
  // against the existing family graph. Polls until done, then opens the
  // Dupe tab filtered to the folder-scan families.
  async queueDupeReview() {
    if (this.dupePoll) return;
    const btn = this.panel.querySelector('[data-act="dupe-review"]');
    btn.disabled = true;
    const label0 = btn.textContent;
    btn.textContent = '⏳ Dupe review…';
    try {
      const r = await fetch('/api/dupe/scan-folder', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          bank: this.bank,
          dir: this.viewFilter === 'pending' ? '' : this.dir,
          background: true }),
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || r.status);
      }
      this.toast(`Dupe review queued — scanning ${this.dir || 'the bank root'}…`);
      this.dupePoll = setInterval(async () => {
        let st;
        try { st = await fetch('/api/dupe/scan-folder/status').then(x => x.json()); }
        catch { return; }   // keep polling through transient failures
        if (st.running) return;
        clearInterval(this.dupePoll); this.dupePoll = null;
        btn.disabled = false; btn.textContent = label0;
        const last = st.last || {};
        if (last.error) { this.toast('Dupe review failed: ' + last.error, true); return; }
        this.toast(`Dupe review done — ${last.families || 0} new families, ` +
          `${last.proposals || 0} merge proposals. Opening review…`);
        window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'dupe' } }));
        window.dispatchEvent(new CustomEvent('ellieedit:dupe-folder-review',
          { detail: { source: 'cluster-engine-v2' } }));
      }, 2000);
    } catch (err) {
      this.toast('Dupe review failed: ' + err.message, true);
      btn.disabled = false; btn.textContent = label0;
    }
  }

  async pdAudit() {
    // Last manifest mutations, inline (reads GET /api/pending/audit).
    try {
      const r = await fetch('/api/pending/audit?limit=10');
      const { lines } = await r.json();
      this.el.pdMsg.textContent = (lines || []).map(l =>
        `${l.ts} ${l.ip ?? '-'} ${l.action} n=${l.count}${(l.paths || []).length ? ' ' + l.paths.join(', ') : ''}`
      ).join('\n') || 'no audit entries';
    } catch { this.el.pdMsg.textContent = 'audit fetch failed'; }
  }

  setViewFilter(v) {
    if (this.viewFilter === v) return;
    this.viewFilter = v;
    for (const k of ['all', 'active', 'pending']) {
      this.el.viewBtns[k].classList.toggle('toggled', k === v);
    }
    this.el.grid.classList.toggle('gal-view-pending', v === 'pending');
    this.pdDisarm();
    this.reload();
  }

  // ---- cross-module sync -------------------------------------------------
  // Every path that changes the manifest funnels through syncManifest(); the
  // visible Gallery view always re-reads the live manifest, so marked/badge
  // state can never go stale (Ladder → Gallery returns included).
  bindCrossModule() {
    window.addEventListener('ellieedit:tab-activated', e => {
      if (e.detail?.name !== 'gallery') return;
      // Inactive tabs are display:none, which resets the grid's scroll to 0.
      // Put the user back on the image they were looking at BEFORE anything async.
      this.restoreAnchor(this.anchor);
      this.syncManifest().then(() => { this.flashChampion(); this.maybeFill(); });
      this.refreshQueueBadge();
    });
    window.addEventListener('ellieedit:pending-changed', () => this.syncManifest());
    // Tag rename (Settings): names + cached assignments are stale
    // under the old spelling — refetch names, drop the tag cache,
    // refresh badge + repeat button.
    window.addEventListener('ellieedit:worktags-renamed', () => {
      this.wtByPath.clear();
      this.refreshWorkTagNames();
      this.refreshQueueBadge();
      this.syncTagRepeatBtn();
    });
    // Dupe zoom 'back to source folder' (2026-12-11): reuse the
    // provenance-result navigation (bank + folder + page-walk to file).
    window.addEventListener('ellieedit:gallery-open', e => {
      const d = e.detail || {};
      if (d.path) this.openProvenanceResult({ bank: d.bank || 'primary', path: d.path });
    });
    // Listing sync (2026-12-17): saves/promotes/replaces/moves from
    // other modules slide into this listing in memory — loaded or
    // not visible, no refetch. Legacy single-path event kept.
    window.addEventListener('ellieedit:gallery-files-changed', e => {
      this.applyGalleryFilesChanged(e.detail || {});
    });
    window.addEventListener('ellieedit:gallery-file-added', e => {
      const p = e.detail?.path;
      if (p) this.applyGalleryFilesChanged({ added: [{ path: p }] });
    });
    window.addEventListener('ellieedit:ladder-complete', e => {
      const ch = e.detail?.champion;
      this.championPath = ch ? (typeof ch === 'string' ? ch : keyOf(ch)) : null;
      this.championPending = !!this.championPath;
      this.applyChampion();
    });
  }

  async syncManifest() {
    try {
      // Cheap badge source (2026-10-08n): manifest keys only — no per-entry
      // stats on every Gallery activation. Bytes load lazily when the
      // Deletion view actually opens (ensurePdBytes).
      const j = await fetch('/api/pending/count').then(r => r.json());
      const fresh = new Set(j.paths || []);
      const diff = diffManifest(this.pendingSet, fresh);
      this.pendingSet = fresh;
      this.pdBytes = null;      // unknown until the Deletion view opens
      this.el.pendingCount.textContent = j.count;
      // 2026-10-15: no more wipe-and-refetch on every manifest change. Images
      // that just went pending leave the grid in place (scroll anchored);
      // only an image that came BACK needs a refetch, and that one keeps the
      // user's place too.
      const plan = planManifestChange(this.viewFilter, diff);
      if (plan.removeLocal.size) this.removeCells(plan.removeLocal);
      if (plan.reload) await this.reload({ keepPosition: true });
      else this.applyBadges();
      this.updatePendingBar();
    } catch { /* backend unavailable: leave as-is */ }
  }

  // ---- place-keeping ------------------------------------------------------
  isVisible() {
    return this.panel.classList.contains('active') && this.el.grid.clientHeight > 0;
  }

  // Remember the image at the top of the viewport (by path, so it survives
  // removals and column-count changes) plus the raw offset as a fallback.
  captureAnchor() {
    const g = this.el.grid, gr = g.getBoundingClientRect();
    for (const dy of [12, 48, 96]) {
      for (const fx of [0.5, 0.2, 0.8]) {
        const hit = document.elementFromPoint(gr.left + gr.width * fx, gr.top + dy);
        const cell = hit && hit.closest ? hit.closest('.gal-cell') : null;
        if (cell && cell.dataset.path && g.contains(cell)) {
          return { path: cell.dataset.path, off: cell.getBoundingClientRect().top - gr.top, top: g.scrollTop };
        }
      }
    }
    return { path: null, off: 0, top: g.scrollTop };
  }

  noteScroll() {
    if (this.anchorRaf || !this.isVisible()) return;
    this.anchorRaf = requestAnimationFrame(() => {
      this.anchorRaf = 0;
      if (this.isVisible()) this.anchor = this.captureAnchor();
    });
  }

  currentAnchor() { return this.isVisible() ? this.captureAnchor() : this.anchor; }

  restoreAnchor(a) {
    if (!a || !this.isVisible()) return;   // hidden: keep the stored anchor for activation
    const g = this.el.grid;
    const cell = a.path ? [...g.children].find(c => c.dataset.path === a.path) : null;
    if (cell) {
      g.scrollTop += scrollDeltaFor(cell.getBoundingClientRect().top, g.getBoundingClientRect().top, a.off);
    } else {
      g.scrollTop = a.top;
    }
  }

  // Remove cells for `set` (paths) without touching anything else, and keep
  // the user's place. Server cursors tolerate the removed items, so paging
  // simply continues from the last loaded image.
  removeCells(set) {
    if (!set.size) return;
    const g = this.el.grid;
    const visible = this.isVisible();
    let anchor = this.currentAnchor();
    if (anchor && anchor.path && set.has(anchor.path)) {
      const alt = pickSurvivor([...g.children].map(c => c.dataset.path || null), anchor.path, set);
      anchor = { path: alt, off: alt ? anchor.off : 0, top: anchor.top };
    }
    const viewing = this.el.viewer.style.display === 'flex' ? this.items[this.viewIdx] : null;
    for (const cell of [...g.children]) {
      if (cell.dataset.path && set.has(cell.dataset.path)) cell.remove();
    }
    this.items = this.items.filter(i => !set.has(keyOf(i)));
    for (const p of set) this.selected.delete(p);
    if (set.has(this.lastMarkKey)) { this.lastMarkKey = null; this.lastMarkDir = null; }
    if (viewing) {
      if (!set.has(viewing.path)) this.viewIdx = this.items.indexOf(viewing);
      else if (!this.items.length) this.closeViewer();
      else this.openViewer(Math.min(this.viewIdx, this.items.length - 1));
    }
    if (anchor) { if (visible) this.restoreAnchor(anchor); else this.anchor = anchor; }
    this.updateStatus();
    this.applyBadges();
    this.updateActionBars();
    this.updateMarkCount();
    this.maybeFill();
  }

  // After removals the grid may no longer reach the prefetch threshold (and
  // then no scroll event would ever fire): top it up.
  async maybeFill() {
    const g = this.el.grid;
    while (this.cursor && !this.loading && this.isVisible() &&
           g.scrollHeight - g.scrollTop - g.clientHeight < 1500) {
      const before = this.items.length;
      await this.loadMore();
      if (this.items.length === before) break;
    }
  }

  updateStatus() {
    this.el.status.textContent =
      `${this.items.length} images${this.cursor ? ' +' : ''}` +
      (this.viewFilter === 'all' && this.pendingSet.size
        ? ` · ${this.pendingSet.size} pending` : '');
  }

  // ---- work queues (2026-12-16) ---------------------------------------
  // The queue drawer replaces the permanent chip row: universal,
  // server-side, counts on the header button. Tagging happens in the
  // viewer (🏷 Tag… / T repeat) and from the grid cell 🏷 button.
  async refreshWorkTagNames() {
    this.wtNames = await fetchNames();
    this.refreshQueueBadge();
    this.syncTagRepeatBtn();
  }

  async refreshQueueBadge() {
    // Mobile triage (2026-12-17): bank + sort tuck into a ⋯ More menu at
    // phone width — grid/viewer stay core. Idempotent init on first call.
    if (!this._moreInit) {
      this._moreInit = true;
      const bankSel = this.panel.querySelector('select[data-act="bank"]');
      const sortSel = this.panel.querySelector('select[data-act="sort"]');
      if (bankSel && sortSel) {
        const opts = (sel) => [...sel.options].map(o => ({
          label: `${o.value === sel.value ? '✓' : '\u2003'} ${o.textContent}`,
          onClick: () => { sel.value = o.value; sel.dispatchEvent(new Event('change')); },
        }));
        const more = createMoreButton({ items: () => [
          { note: 'Bank' }, ...opts(bankSel),
          { note: 'Sort' }, ...opts(sortSel),
        ] });
        const head = this.panel.querySelector('.gal-row1');
        if (head) head.appendChild(more.el);
        // Mobile triage (2026-12-17): the viewer bar keeps Promote, Data,
        // zoom, and close visible — the nine other actions tuck into a
        // ⋯ More on the bar itself, dispatched to the same handlers.
        const vbar = this.panel.querySelector('.gal-viewer .bar');
        if (vbar) {
          const vb = (n) => vbar.querySelector(`[data-act="${n}"]`);
          const vmore = createMoreButton({ items: () => [
            { label: '🏷 Tag…', onClick: () => vb('viewer-worktag')?.click() },
            { label: '⧉ Copy', onClick: () => vb('viewer-copy')?.click() },
            { label: '📌 Set as Working', onClick: () => vb('set-working')?.click() },
            { label: '🎨 Open in Studio', onClick: () => vb('to-update')?.click() },
            { label: '◎ Similar', onClick: () => vb('viewer-similar')?.click() },
            { label: '⇄ Replace…', onClick: () => vb('viewer-replace')?.click() },
            { label: '↻ Refresh image', onClick: () => vb('viewer-refresh')?.click() },
            { label: '🗑 Delete', danger: true, onClick: () => vb('viewer-delete')?.click() },
          ], align: 'left' });
          vmore.el.classList.add('gal-vmore');
          vbar.appendChild(vmore.el);
        }
      }
    }
    try {
      const d = await fetchQueues();
      if (this.el.queueCount) {
        this.el.queueCount.textContent = d.total;
        this.el.queueCount.hidden = !d.total;
      }
    } catch { /* badge is advisory */ }
  }

  toggleQueues(force) {
    const open = force != null ? force : this.el.queueDrawer.hidden;
    this.el.queueDrawer.hidden = !open;
    this.panel.querySelector('[data-act="toggle-queues"]')
      .classList.toggle('toggled', open);
    if (!open) return;
    if (!this.queuePanel) {
      this.queuePanel = renderQueuePanel(this.el.queueDrawer, {
        onChanged: () => {
          this.wtByPath.clear();   // cache invalidation on queue change
          this.refreshQueueBadge();
        },
        onClose: () => this.toggleQueues(false),
      });
      this.el.queueDrawer.addEventListener('keydown', e => {
        if (e.key === 'Escape') this.toggleQueues(false);
      });
    } else {
      this.queuePanel.refresh();
    }
  }

  // One picker entry for viewer + grid. Path is bank-relative (relOf)
  // with root 'gallery' — a manifest key or same-rel primary file can
  // never answer for a banked image.
  openWorkTagPicker(item) {
    const key = keyOf(item);
    openTagPicker({
      path: relOf(item),
      bank: item.bank && item.bank !== 'primary' ? item.bank : null,
      root: 'gallery',
      names: this.wtNames,
      current: this.wtByPath.get(key) || [],
      onChanged: tags => {
        this.wtByPath.set(key, tags);
        this.refreshQueueBadge();
        this.syncTagRepeatBtn();
      },
      onNamesChanged: names => { this.wtNames = names; },
    });
  }

  syncTagRepeatBtn() {
    const btn = this.panel.querySelector('[data-act="viewer-worktag-repeat"]');
    if (!btn) return;
    const lastSet = getLastTagSet();
    btn.hidden = !lastSet.length;
    if (lastSet.length) btn.textContent = `🏷+ ${lastSet.join(' + ')}${getSticky() ? ' ▸' : ''}`;
  }

  // T / repeat button: apply the last added tag SET without the picker;
  // advances to the next image (no wrap at the end of the listing).
  async applyLastTag() {
    await this.applyTagToItem(this.items[this.viewIdx], { advance: getSticky() });
  }

  // W-3 (UX audit 2026-12-17): grid cell 🏷 shares the viewer's sticky
  // plan — tap applies the last added tag set (1 tap instead of
  // picker+2), fully-carried is a friendly no-op, no set opens the picker.
  async applyTagToItem(item, { advance = false } = {}) {
    if (!item) return;
    const bank = item.bank && item.bank !== 'primary' ? item.bank : null;
    // Optimistic (2026-12-19): cache + toast + sticky advance land
    // instantly, the write resolves behind them, a failure rolls
    // the cache back and says so. No pre-read on a cache miss —
    // setTags merge-on-write is the backstop for tags we haven't
    // seen, so an unseen carried tag is a harmless union write.
    const key = keyOf(item);
    const hadCache = this.wtByPath.has(key);
    const current = this.wtByPath.get(key) || [];
    const plan = quickTagPlan({ lastTags: getLastTagSet(), current,
                                sticky: advance });
    if (plan.action === 'none') { this.openWorkTagPicker(item); return; }
    if (plan.action === 'apply') {
      this.wtByPath.set(key, [...new Set([...current, ...plan.tags])]);
      this.toast(`🏷 ${plan.tags.join(' + ')} → ${item.name}`);
      this.refreshQueueBadge();
    } else {
      this.toast(`${item.name} already carries ${plan.tags.join(' + ')}`);
    }
    if (plan.advance) {
      if (this.viewIdx + 1 < this.items.length) this.openViewer(this.viewIdx + 1);
      else this.toast('Last image in this listing — sticky tagging done here');
    }
    if (plan.action !== 'apply') return;
    try {
      await setTags(relOf(item), plan.tags, bank, 'gallery');
    } catch (err) {
      let rolled = this.wtByPath.get(key) || [];
      for (const t of plan.missing) rolled = rollbackToggle(rolled, t, 'add');
      if (rolled.length || hadCache) this.wtByPath.set(key, rolled);
      else this.wtByPath.delete(key);
      this.refreshQueueBadge();
      this.toast(`tag failed — rolled back: ${err.message}`, true);
    }
  }

  applyBadges() {
    for (const cell of this.el.grid.children) {
      cell.classList.toggle('ispending', this.pendingSet.has(cell.dataset.path));
    }
    this.updatePendingBar();
  }

  async ensurePdBytes() {
    // Bytes/sizes cost a stat per manifest entry on /mnt — pay only when
    // the Deletion view (or its confirm step) actually needs them.
    if (this.pdBytes != null || this.pdFetching) return;
    this.pdFetching = true;
    try {
      const j = await fetch('/api/pending').then(r => r.json());
      this.pdBytes = j.bytes;
      if (this.viewFilter === 'pending') this.updatePendingBar();
    } catch { /* leave unknown */ }
    finally { this.pdFetching = false; }
  }

  updatePendingBar() {
    const on = this.viewFilter === 'pending';
    this.el.pendingBar.classList.toggle('on', on);
    if (!on) return;
    const n = this.pendingSet.size;
    const bytes = this.pdBytes == null ? '' : ` · ${fmtBytes(this.pdBytes)}`;
    this.el.pdMsg.textContent = n
      ? `Deletion queue — ${n} image${n === 1 ? '' : 's'}${bytes}. Nothing is deleted until you confirm.`
      : 'Deletion queue — nothing marked.';
    this.el.pdDeleteAll.style.display = n ? '' : 'none';
    if (n) this.ensurePdBytes();
  }

  pdDisarm() {
    this.el.pendingBar.classList.remove('confirming');
    this.el.pdDeleteAll.disabled = false;
    this.el.pdDeleteAll.textContent = 'Delete all';
  }

  setSelectMode(on) {
    this.selectMode = on && !this.deleteMode;
    this.updateSelectBtn();
    if (!this.selectMode) this.clearSelection();
    else this.updateActionBars();
  }

  updateSelectBtn() {
    this.el.selectBtn.classList.toggle('selecting', this.selectMode);
    const n = this.selected.size;
    this.el.selectBtn.innerHTML = this.selectMode && n
      ? `☰ Selecting (${n})` : '☰ Select';
  }

  setDeleteMode(on) {
    this.deleteMode = on;
    this.el.deleteBtn.classList.toggle('toggled', on);
    this.el.grid.classList.toggle('marking', on);
    this.el.markingBar.classList.toggle('on', on);
    if (on) this.setSelectMode(false);
    else { this.lastMarkKey = null; this.lastMarkDir = null; this.flushMarkBatch(); }
    // MARKING badge on the Gallery tab
    const tab = document.querySelector('#tabbar .tab[data-name="gallery"]');
    let badge = tab && tab.querySelector('.marking-badge');
    if (on && tab && !badge) {
      badge = document.createElement('span');
      badge.className = 'marking-badge';
      badge.textContent = 'MARKING';
      tab.appendChild(badge);
    }
    if (!on && badge) badge.remove();
    this.updateActionBars();
  }

  // ---- deferred marking commit -------------------------------------------
  // Marking taps are local-only; both exit paths (Done marking / Exit
  // marking) funnel here: ONE batched manifest write + ONE syncManifest,
  // i.e. a single grid refresh instead of one per tap. Marks that were
  // never committed (page reload before Done) simply never existed server-
  // side — same clemency contract as before, just batched.
  async flushMarkBatch() {
    const { toAdd, toRemove } = planMarkBatch(this.pendingSet, this.markTouched);
    this.markTouched = new Map();
    if (!toAdd.length && !toRemove.length) return;
    try {
      if (toAdd.length) {
        await fetch('/api/pending', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ paths: toAdd }),
        });
      }
      if (toRemove.length) {
        await fetch('/api/pending', {
          method: 'DELETE', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ paths: toRemove }),
        });
      }
      await this.syncManifest();
    } catch (err) {
      this.toast('Manifest update failed: ' + err.message, true);
    }
  }

  updateMarkCount() {
    const n = this.panel.querySelectorAll('.gal-cell.marked').length;
    this.el.markCount.textContent = n;
  }

  // Visible grid order for delete-marking ranges: DOM order of the image
  // cells as the user sees them. Folder cards have no dataset.path, so
  // they never enter a range; server-side filtering (view/tag/search)
  // only ever changes which cells exist, so the order is always current.
  visibleMarkKeys() {
    return [...this.el.grid.children]
      .map(c => c.dataset.path)
      .filter(Boolean);
  }

  // One place that flips a cell's mark visuals AND records the desired
  // state for the deferred flush — plain clicks and shift-click ranges
  // share it, so a range mark is the same state a plain click produces.
  setCellMarked(cell, key, on) {
    cell.classList.toggle('marked', on);
    const check = cell.querySelector('.check');
    if (check) check.textContent = on ? '✕' : '';
    this.markTouched.set(key, on);
  }

  clearSelection() {
    this.selected.clear();
    this.lastSelKey = null;
    for (const c of this.el.grid.children) c.classList.remove('sel');
    this.updateActionBars();
  }

  cellForKey(key) {
    return [...this.el.grid.children].find(c => c.dataset.path === key) || null;
  }

  setCellSelected(item, on) {
    const key = keyOf(item);
    const cell = this.cellForKey(key);
    if (on) {
      this.selected.set(key, item);
      cell?.classList.add('sel');
      const check = cell?.querySelector('.check');
      if (check) check.textContent = '✓';
    } else {
      this.selected.delete(key);
      cell?.classList.remove('sel');
      const check = cell?.querySelector('.check');
      if (check) check.textContent = '';
    }
  }

  updateActionBars() {
    const n = this.selected.size;
    const showBar = this.selectMode && n >= 2;
    this.el.actionBar.classList.toggle('on', showBar);
    this.el.selCount.textContent = n;
    const selItems = [...this.selected.values()];
    this.el.selMsg.textContent = !n ? 'Tap images to select'
      : n === 1 ? `1 selected · ${selItems[0].name}`
      : `${n} selected · ${selItems[selItems.length - 1].name}`;
    this.el.selMsg.title = selItems.map(i => relOf(i)).join('\n');
    this.el.blendPairBtn.style.display = n === 2 ? '' : 'none';
    // G11: exactly two selected → the two-image Studio handoff appears.
    this.el.studioTwoBtn.style.display = n === 2 ? '' : 'none';
    this.el.fcBtn.style.display = n >= 1 ? '' : 'none';
    this.panel.querySelector('[data-act="to-puppet-multi"]').style.display = n >= 1 ? '' : 'none';
    const pm = this.panel.querySelector('[data-act="promote-multi"]');
    pm.style.display = n >= 1 ? '' : 'none';
    pm.textContent = `⬆ Promote ${n}`;
    const mv = this.panel.querySelector('[data-act="move-multi"]');
    mv.style.display = n >= 1 ? '' : 'none';
    mv.textContent = `📁 Move ${n} to folder…`;
    this.updateSelectBtn();
  }

  // Multi-select send-to (v1.5.1): one Puppet layer per image, stacked in
  // selection order. Puppet's receiver already places multi-url payloads
  // as layers in order — the gallery side is just this dispatch.
  launchPuppetMulti() {
    const items = [...this.selected.values()];
    if (!items.length) return;
    window.dispatchEvent(new CustomEvent('ellieedit:send-to', { detail: {
      target: 'puppet', as: 'layer',
      urls: items.map(i => this.fileUrl(i)),
      names: items.map(i => i.name),
      source: 'Gallery',
      provenance: { kind: 'gallery', paths: items.map(i => relOf(i)) } } }));
  }

  launchLadder() {
    const items = [...this.selected.values()];
    if (items.length < 2) return;
    window.dispatchEvent(new CustomEvent('ellieedit:ladder-launch', { detail: { items } }));
    window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'ladder' } }));
    this.setSelectMode(false);
    this.clearSelection();
  }

  // G11 (2026-12-09): send exactly two selected images to Studio as its
  // two references. Selection ORDER is the click order — this.selected is
  // an insertion-ordered Map, so first clicked = slot 1, second = slot 2
  // (shift-range clicks land in list order, which is still "the order the
  // user selected them").
  //
  // The bridge lives Studio-side (acceptStudioTwoImage(path1, path2),
  // exported from studio.js; a parallel branch owns that file). The import
  // is defensive: feature-detect the export and catch the dynamic-import
  // failure, so this branch still loads and degrades to a toast if it
  // lands before the Studio branch does.
    // G11 reconciliation (2026-12-09): the landed Studio-side bridge is
    // sendPairToStudio(path1, path2) / sendImageToStudio(path) — feature-
    // detected, with the originally agreed acceptStudioTwoImage name kept
    // as a fallback so either landing order works.
    async launchStudioTwo() {
    const items = [...this.selected.values()];
    if (items.length !== 2) return;
    const [a, b] = items;
    let mod;
    try {
      mod = await import('./studio.js');
    } catch (err) {
      this.toast(`Studio bridge unavailable: ${err.message}`, true);
      return;
    }
    const bridge = typeof mod.sendPairToStudio === 'function' ? 'sendPairToStudio'
      : typeof mod.acceptStudioTwoImage === 'function' ? 'acceptStudioTwoImage' : null;
    if (!bridge) {
      this.toast('Studio does not accept two images yet — update the Studio branch', true);
      return;
    }
    try {
      const ok = await mod[bridge](relOf(a), relOf(b));
      if (ok === false) {
        this.toast('Send 2 failed — no two-image workflow available; both images stay selected here', true);
        return;
      }
    } catch (err) {
      this.toast(`Studio handoff failed: ${err.message}`, true);
      return;
    }
    window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'studio' } }));
  }

  launchBlendPair() {
    const items = [...this.selected.values()];
    if (items.length !== 2) return;
    window.dispatchEvent(new CustomEvent('ellieedit:blend-launch', { detail: { items } }));
    window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'ladder' } }));
    this.setSelectMode(false);
    this.clearSelection();
  }

  // Handoff: selection stays selected so the rings are still visible when
  // the user comes back to Gallery (👑-ring precedent: outcome visible on
  // return). FaceCycle loads a fresh stack from the jailed file URLs.
  launchFaceCycle() {
    const items = [...this.selected.values()];
    const plan = planFaceCycleHandoff(items);
    if (plan.error) { this.toast(plan.error, true); return; }
    window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'facecycle' } }));
    window.dispatchEvent(new CustomEvent('ellieedit:facecycle-handoff',
      { detail: { urls: plan.urls, names: plan.names, provenance: plan.provenance } }));
  }

  // ── G9 multi-select move (2026-12-09; navigable picker 2026-12-17) ──
  // The old picker listed bank root + ancestors + visible subfolders as
  // one-tap destinations, reading folder cells from the GRID only — on
  // mobile the cells live in the folder strip, so it showed just
  // "Bank root", and nowhere could you descend into a subfolder's
  // subfolders. Now: browse the bank's folder tree (breadcrumb + up +
  // enter subfolder, fetched per level via the dirs_only listing),
  // then "Move here" commits. Each item moves within its own bank
  // (POST /api/gallery/move); the server verifies every file at its
  // destination and the UI reports exactly what moved.
  async openMoveSheet() {
    const n = this.selected.size;
    if (!n) return;
    this.el.moveTitle.textContent = `Move ${n} image${n === 1 ? '' : 's'} to…`;
    const banks = new Set([...this.selected.values()].map(i => i.bank || 'primary'));
    this.el.moveSub.textContent = banks.size > 1
      ? 'Mixed banks: each image moves to this folder in its own bank.'
      : '';
    this.el.moveSheet.hidden = false;
    // Reopen at the last-accessed move folder for this bank
    // (localStorage, survives reload); first use opens at the
    // selection's folder, as before.
    const saved = loadMoveLastDir(this.bank);
    const start = planMoveOpenDir(saved, this.dir);
    await this.browseMoveDir(start, { savedFallback: saved != null && saved !== this.dir });
  }

  async fetchMoveDirs(dir) {
    const p = new URLSearchParams({ dir, pending: 'active', bank: this.bank, dirs_only: '1' });
    const r = await fetch('/api/gallery/list?' + p);
    if (!r.ok) throw new Error(r.status);
    return ((await r.json()).subdirs || []).filter(isBrowsableDir);
  }

  renderMoveDirs(dir, subdirs) {
    const list = this.el.moveDirs;
    list.innerHTML = '';
    if (dir) {
      const up = document.createElement('button');
      up.className = 'mvdir';
      up.textContent = '⬆ Up one level';
      up.addEventListener('click', () => this.browseMoveDir(parentOf(dir)));
      list.appendChild(up);
    }
    for (const d of subdirs) {
      const b = document.createElement('button');
      b.className = 'mvdir';
      b.textContent = `📁 ${d} ›`;
      b.title = `Open ${joinDir(dir, d)}`;
      b.addEventListener('click', () => this.browseMoveDir(joinDir(dir, d)));
      list.appendChild(b);
    }
    if (!subdirs.length) {
      const e = document.createElement('div');
      e.className = 'gal-movesheet-sub';
      e.textContent = 'No subfolders here.';
      list.appendChild(e);
    }
  }

  async browseMoveDir(dir, opts = {}) {
    const gen = ++this._moveGen;
    this.moveBrowseDir = dir;
    saveMoveLastDir(this.bank, dir);   // last-accessed, per bank
    const n = this.selected.size;
    const here = dir === this.dir;
    this.el.moveHere.disabled = here;
    this.el.moveHere.textContent = here ? 'Already here'
      : `Move ${n} here${dir ? ` — ${dir}` : ' — bank root'}`;
    // Breadcrumb: root + each ancestor, click to jump up.
    const crumbs = this.el.moveCrumbs;
    crumbs.innerHTML = '';
    crumbsFor(dir).forEach((c, i) => {
      if (i) {
        const sep = document.createElement('span');
        sep.className = 'csep'; sep.textContent = '›';
        crumbs.appendChild(sep);
      }
      const b = document.createElement('button');
      b.className = 'crumb';
      b.textContent = c.dir ? c.name : '📁 Bank root';
      b.title = c.dir || 'Bank root';
      b.addEventListener('click', () => this.browseMoveDir(c.dir));
      crumbs.appendChild(b);
    });
    const cached = this.moveCache.get(this.bank, dir);
    if (cached) {
      // Instant render from cache — the whole point. A stale entry
      // (invalidated by a move / Refresh) revalidates behind it and
      // re-renders only if this level is still on screen.
      this.renderMoveDirs(dir, cached.subdirs);
      if (cached.stale) {
        this.fetchMoveDirs(dir).then(subdirs => {
          this.moveCache.set(this.bank, dir, subdirs);
          if (gen === this._moveGen && !this.el.moveSheet.hidden
              && this.moveBrowseDir === dir) this.renderMoveDirs(dir, subdirs);
        }).catch(err => {
          // Cached level whose folder is gone: drop it, forget the
          // remembered folder, fall back like the uncached path.
          if (String(err.message) === '404' && gen === this._moveGen
              && !this.el.moveSheet.hidden && this.moveBrowseDir === dir
              && dir !== this.dir) {
            this.moveCache.delete(this.bank, dir);
            clearMoveLastDir(this.bank);
            this.el.moveSub.textContent = `Last move folder “${dir}” is gone — opened here instead.`;
            this.browseMoveDir(this.dir);
          }
          /* otherwise keep the cached render; stays stale */
        });
      }
      return;
    }
    const list = this.el.moveDirs;
    list.innerHTML = '';
    const loading = document.createElement('div');
    loading.className = 'gal-movesheet-sub';
    loading.textContent = 'Loading folders…';
    list.appendChild(loading);
    let subdirs;
    try {
      subdirs = await this.fetchMoveDirs(dir);
    } catch (err) {
      if (gen !== this._moveGen) return;
      // The remembered folder is gone (deleted/renamed outside the
      // app): forget it and open at the selection's folder instead
      // of stranding the modal on an error.
      if (opts.savedFallback) {
        clearMoveLastDir(this.bank);
        this.el.moveSub.textContent = `Last move folder “${dir}” is gone — opened here instead.`;
        await this.browseMoveDir(this.dir);
        return;
      }
      list.innerHTML = '';
      const e = document.createElement('div');
      e.className = 'gal-movesheet-sub';
      e.textContent = `Could not list folders: ${err.message}`;
      list.appendChild(e);
      return;
    }
    this.moveCache.set(this.bank, dir, subdirs);
    if (gen !== this._moveGen) return;   // a newer browse superseded this
    this.renderMoveDirs(dir, subdirs);
  }

  async moveSelected(destDir) {
    const items = [...this.selected.values()];
    if (!items.length) { this.el.moveSheet.hidden = true; return; }
    for (const b of this.el.moveDirs.children) b.disabled = true;
    this.el.moveHere.disabled = true;
    this.el.moveTitle.textContent = `Moving ${items.length}…`;
    try {
      const r = await fetch('/api/gallery/move', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          dest_dir: destDir,
          items: items.map(i => ({ path: relOf(i), bank: i.bank || 'primary' })),
        }),
      });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
      const j = await r.json();
      const failed = [];
      const movedKeys = new Set();
      for (const res of (j.results || [])) {
        const item = items.find(i => relOf(i) === res.path && (i.bank || 'primary') === res.bank);
        if (!item) continue;
        if (res.ok && res.dest) movedKeys.add(keyOf(item));
        else failed.push(`${item.name} — ${res.error || 'move failed'}`);
      }
      // Move completion invalidates the touched levels (source +
      // destination, each item's bank). Stale-while-revalidate: the
      // next open still renders instantly, then refreshes behind it.
      if (movedKeys.size) {
        this.moveCache.invalidate(this.bank, destDir);
        for (const i of items) {
          if (!movedKeys.has(keyOf(i))) continue;
          this.moveCache.invalidate(i.bank || 'primary', destDir);
          this.moveCache.invalidate(i.bank || 'primary', parentOf(relOf(i)));
        }
        saveMoveLastDir(this.bank, destDir);
      }
      // Reflect reality: moved files leave the grid (their folder changed).
      for (const k of movedKeys) {
        const cell = this.cellForKey(k);
        cell?.remove();
        this.items = this.items.filter(i => keyOf(i) !== k);
        this.selected.delete(k);
      }
      this.el.moveSheet.hidden = true;
      if (failed.length) {
        this.toast(`Moved ${movedKeys.size}, failed ${failed.length}: ${failed.join('; ')}`, true);
        this.updateActionBars();   // failures stay selected
      } else {
        this.toast(`Moved ${movedKeys.size} to ${destDir || 'the bank root'}`);
        this.clearSelection();
      }
      this.updateStatus();
      this.updateMarkCount();
      announceGalleryFiles({
        added: (j.results || []).filter(r => r.ok && r.dest)
          .map(r => ({ path: r.dest, bank: r.bank })),
        removed: items.filter(i => movedKeys.has(keyOf(i)))
          .map(i => ({ path: relOf(i), bank: i.bank || 'primary' })),
      });
    } catch (err) {
      this.toast(`Move failed: ${err.message}`, true);
      this.el.moveSheet.hidden = true;
    } finally {
      for (const b of this.el.moveDirs.children) b.disabled = false;
      this.el.moveHere.disabled = this.moveBrowseDir === this.dir;
    }
  }

  // ---- pending delete manifest -------------------------------------------
  // Manifest state lives in this.pendingSet (kept fresh by syncManifest).

  async pdConfirmStep() {
    // Two-step confirm: first tap arms the button with the real cost.
    if (!this.el.pendingBar.classList.contains('confirming')) {
      await this.ensurePdBytes();
      this.el.pendingBar.classList.add('confirming');
      const bytes = this.pdBytes == null ? 'sizes loading' : fmtBytes(this.pdBytes);
      this.el.pdDeleteAll.textContent =
        `Really delete ${this.pendingSet.size} images (${bytes})? This cannot be undone.`;
      return;
    }
    this.pdConfirmExecute();
  }

  async pdConfirmExecute() {
    try {
      // Optimistic-concurrency: send the count the view showed the operator.
      // A 409 means the queue changed under us — re-sync and ask for a retry.
      const r = await fetch('/api/pending/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ expected_count: this.pendingSet.size }),
      });
      if (r.status === 409) {
        await this.syncManifest();
        this.toast('Queue changed — review and retry', true);
        this.pdDisarm();
        return;
      }
      const j = await r.json();
      this.toast(`Deleted ${j.deleted} images (${fmtBytes(j.bytes)})`);
      this.pdDisarm();
      if (this.viewFilter !== 'pending') this.setViewFilter('active');
      await this.syncManifest();
      this.reload();
    } catch (err) {
      this.toast('Delete failed: ' + err.message, true);
    }
  }

  // ---- promote to library ----------------------------------------------
  // Returns an outcome so callers can react: 'moved' | 'already' (source
  // file was already gone — treated as resolved) | 'cancel' | 'error'.
  //
  // Tag memory (v1.5.1): the dialog no longer starts blank. It is prefilled
  // with the most recent tag, and offers chips for the recent tags plus the
  // most commonly used ones (localStorage, per browser).
  // Tag memory + dialog live in components/tag-picker.js (shared with
  // Library retag, Studio save, Update promote, Filters save). These thin
  // delegates keep the call sites below unchanged.
  loadTagMemory() { return loadTagMemory(); }
  recordTag(tag) { recordTag(tag); }
  tagChips(mem) { return tagChips(mem); }
  askTag(def, mem) {
    return askTag({ title: 'Promote to Library — tag/project:', def, mem, okLabel: 'Promote' });
  }

  async promoteCell(item, cell, tagOverride) {
    // Read-only banks cannot be promoted: promote is a MOVE (server 400s
    // too — this is the friendly client-side stop).
    if (item.writable === false) {
      this.toast(`${item.name} lives on a read-only bank — cannot promote (move)`, true);
      return 'error';
    }
    let tag = tagOverride;
    let derived = '';
    if (tag === undefined) {
      try {
        const q = new URLSearchParams({ path: relOf(item) });
        if (item.bank && item.bank !== 'primary') q.set('bank', item.bank);
        const d = await fetch(`/api/library/derive?${q}`).then(r => r.json());
        derived = d.tag || '';
      } catch { /* derive is best-effort — empty prompt is fine */ }
      const mem = this.loadTagMemory();
      tag = await this.askTag(mem.recent[0] || derived, mem);
      if (tag === null) return 'cancel';
      tag = tag || derived;
    }
    try {
      const r = await fetch('/api/library/promote', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: relOf(item), tag,
          bank: item.bank && item.bank !== 'primary' ? item.bank : undefined }),
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        if (r.status === 404) {  // double-promote: source already moved
          this.toast(`${item.name} already promoted`);
          cell?.remove();         // reflect reality — no ghost card
          this.items = this.items.filter(i => keyOf(i) !== keyOf(item));
          this.updateActionBars();
          return 'already';
        }
        throw new Error(err.detail || r.status);
      }
      const j = await r.json().catch(() => ({}));
      // Move succeeded: the file is gone from its bank — remove the
      // card, don't show a ghost.
      cell?.remove();
      this.items = this.items.filter(i => keyOf(i) !== keyOf(item));
      this.selected.delete(keyOf(item));
      this.updateActionBars();
      this.updateMarkCount();
      if (tagOverride === undefined) this.recordTag(tag);
      this.toast(`Promoted ${item.name} → ${tag}`);
      // The destination path lets the Library slide the new item
      // in at its list position instead of reloading the grid.
      if (j.path) announceLibraryFiles({ added: [{ path: j.path }] });
      return 'moved';
    } catch (err) {
      this.toast(`Promote failed: ${err.message}`, true);
      return 'error';
    }
  }

  // Mass promote (v1.5.1): one tag dialog for the whole selection, applied
  // to every selected image. Read-only-bank items are skipped up front.
  async promoteMulti() {
    const items = [...this.selected.values()];
    if (!items.length) return;
    const blocked = items.filter(i => i.writable === false);
    const todo = items.filter(i => i.writable !== false);
    if (!todo.length) {
      this.toast('All selected images are on read-only banks — nothing to promote', true);
      return;
    }
    if (blocked.length) this.toast(`${blocked.length} read-only-bank image(s) skipped`, true);
    let derived = '';
    try {
      const q = new URLSearchParams({ path: relOf(todo[0]) });
      if (todo[0].bank && todo[0].bank !== 'primary') q.set('bank', todo[0].bank);
      const d = await fetch(`/api/library/derive?${q}`).then(r => r.json());
      derived = d.tag || '';
    } catch { /* best-effort */ }
    const mem = this.loadTagMemory();
    const tag = await this.askTag(mem.recent[0] || derived, mem);
    if (tag === null) return;
    const finalTag = tag || derived;
    let moved = 0, failed = 0;
    for (const item of todo) {
      const cell = this.cellForKey(keyOf(item));
      const res = await this.promoteCell(item, cell, finalTag);
      if (res === 'moved' || res === 'already') moved++;
      else failed++;
    }
    if (moved) this.recordTag(finalTag);
    this.toast(failed
      ? `Promoted ${moved} → ${finalTag} (${failed} failed)`
      : `Promoted ${moved} → ${finalTag}`);
    this.clearSelection();
  }

  // Lightbox promote (P / ⬆ button): promote, then advance to the image
  // that now sits at the same index (next-in-listing). CLOSE-AT-END: when
  // the promoted image was the last one, the lightbox closes — no wrap,
  // so a promote session ends instead of re-looping promoted work.
  async promoteFromViewer() {
    const idx = this.viewIdx;
    const item = this.items[idx];
    if (!item) return;
    const cell = this.cellForKey(keyOf(item));
    const res = await this.promoteCell(item, cell);
    if (res !== 'moved' && res !== 'already') return;  // cancel/error: stay
    if (this.el.viewer.style.display !== 'flex') return;
    if (!this.items.length || idx >= this.items.length) { this.closeViewer(); return; }
    this.openViewer(Math.min(idx, this.items.length - 1));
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

  // Lightbox delete (🗑 / Delete key, 2026-10-09e): two-step confirm, then
  // enqueue into the EXISTING pending-delete manifest — never an unlink.
  // Then advance exactly like promote (close-at-end).
  armViewerDelete() {
    const item = this.items[this.viewIdx];
    if (item && item.writable === false) {
      this.toast(`${item.bank_label || 'This bank'} is read-only — cannot mark for deletion`, true);
      return;
    }
    const btn = this.panel.querySelector('[data-act="viewer-delete"]');
    if (!btn.dataset.armed) {
      btn.dataset.armed = '1';
      btn.textContent = 'Really delete? ✓ Confirm';
      return;
    }
    this.disarmViewerDelete();
    this.deleteFromViewer();
  }

  disarmViewerDelete() {
    const btn = this.panel.querySelector('[data-act="viewer-delete"]');
    delete btn.dataset.armed;
    btn.textContent = '🗑 Delete';
  }

  async deleteFromViewer() {
    const idx = this.viewIdx;
    const item = this.items[idx];
    if (!item) return;
    try {
      const r = await fetch('/api/pending', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: [keyOf(item)] }),
      });
      if (!r.ok) throw new Error(r.status);
      this.toast(`Marked ${item.name} for deletion — confirm in the Deletion view`);
    } catch (err) {
      this.toast(`Delete failed: ${err.message}`, true);
      return;
    }
    await this.syncManifest();
    // Advance like promote: remove from the listing, next image takes the
    // same index; close-at-end when it was the last one.
    const cell = this.cellForKey(keyOf(item));
    cell?.remove();
    this.items = this.items.filter(i => keyOf(i) !== keyOf(item));
    this.selected.delete(keyOf(item));
    this.updateActionBars();
    this.updateMarkCount();
    if (this.el.viewer.style.display !== 'flex') return;
    if (!this.items.length || idx >= this.items.length) { this.closeViewer(); return; }
    this.openViewer(Math.min(idx, this.items.length - 1));
  }

  // ---- champion highlight (post-ladder visibility) ------------------------
  applyChampion() {
    for (const cell of this.el.grid.children) {
      cell.classList.toggle('champion',
        !!this.championPath && cell.dataset.path === this.championPath);
    }
  }

  flashChampion() {
    // Once per Ladder round — otherwise every tab switch would yank the grid
    // back to the champion and fight place-keeping.
    if (!this.championPath || !this.championPending) return;
    this.championPending = false;
    const cell = [...this.el.grid.children].find(c => c.dataset.path === this.championPath);
    if (!cell) return;
    const gr = this.el.grid.getBoundingClientRect(), cr = cell.getBoundingClientRect();
    if (cr.bottom < gr.top || cr.top > gr.bottom) {      // only travel if it's off-screen
      cell.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    cell.classList.remove('flash');
    requestAnimationFrame(() => cell.classList.add('flash'));
  }

  // ---- browse --------------------------------------------------------------
  renderCrumbs() {
    const host = this.el.crumbs;
    host.innerHTML = '';
    // Mobile (2026-12-08c): a back chip + current folder name replaces
    // the trail — no horizontal scroll, no wrap-nudge into the next row.
    // Desktop keeps the full breadcrumb trail.
    if (window.matchMedia('(max-width: 900px)').matches) {
      if (this.dir) {
        const parent = this.dir.includes('/') ? this.dir.slice(0, this.dir.lastIndexOf('/')) : '';
        const up = document.createElement('button');
        up.className = 'crumb-up';
        up.textContent = '‹ ' + (parent ? parent.split('/').pop() : 'root');
        up.title = 'Up one level';
        up.addEventListener('click', () => { this.setDir(parent); });
        host.appendChild(up);
      }
      const cur = document.createElement('span');
      cur.className = 'crumb-cur';
      cur.textContent = this.dir ? this.dir.split('/').pop() : 'All folders';
      host.appendChild(cur);
      return;
    }
    const crumbs = crumbsFor(this.dir);
    crumbs.forEach((c, i) => {
      if (i) {
        const sep = document.createElement('span');
        sep.className = 'csep'; sep.textContent = '›';
        host.appendChild(sep);
      }
      const b = document.createElement('button');
      b.className = 'crumb'; b.textContent = c.name;
      b.addEventListener('click', () => { this.setDir(c.dir); });
      host.appendChild(b);
    });
  }

  // Folder bookmarks (2026-11-29; icon+dropdown 2026-12-17): the
  // star is icon-only — ☆ outline when the current folder is not
  // bookmarked, ★ filled when it is — and toggles it. The caret
  // opens the dropdown listing bookmarks to navigate to (each with
  // ✕ to remove). Always rendered, root included, so the affordance
  // is discoverable; the star is disabled at root (the '/' crumb
  // already is root) while the caret still navigates. Lives in
  // header row 1, so it is reachable on mobile without the drawer.
  renderBookmarks() {
    const host = this.el.bookmarks;
    if (!host) return;
    host.innerHTML = '';
    const on = !!this.dir && this.bookmarks.includes(this.dir);
    const t = document.createElement('button');
    t.className = 'bmark-toggle' + (on ? ' on' : '');
    t.textContent = on ? '★' : '☆';
    t.setAttribute('aria-pressed', String(on));
    t.setAttribute('aria-label', on ? 'Remove bookmark for this folder' : 'Bookmark this folder');
    t.title = !this.dir ? 'Open a folder to bookmark it (root needs none)'
      : on ? 'Remove this folder from bookmarks' : 'Bookmark this folder';
    t.disabled = !this.dir;
    t.addEventListener('click', () => {
      this.bookmarks = toggleBookmark(this.bookmarks, this.dir);
      saveBookmarks(this.bookmarks);
      this.renderBookmarks();
    });
    const caret = document.createElement('button');
    caret.className = 'bmark-caret';
    caret.textContent = '▾';
    caret.setAttribute('aria-haspopup', 'menu');
    caret.setAttribute('aria-expanded', String(this._bmarkOpen));
    caret.setAttribute('aria-label', 'Bookmarked folders');
    caret.title = 'Bookmarked folders';
    caret.addEventListener('click', (e) => {
      e.stopPropagation();
      this._bmarkOpen = !this._bmarkOpen;
      this.renderBookmarks();
    });
    host.append(t, caret);
    const menu = document.createElement('div');
    menu.className = 'bmark-menu';
    menu.setAttribute('role', 'menu');
    menu.hidden = !this._bmarkOpen;
    if (!this.bookmarks.length) {
      const e = document.createElement('div');
      e.className = 'bmark-empty';
      e.textContent = 'No bookmarks yet — ☆ bookmarks the current folder.';
      menu.appendChild(e);
    }
    for (const d of this.bookmarks) {
      const b = document.createElement('button');
      b.className = 'bmark' + (d === this.dir ? ' cur' : '');
      b.setAttribute('role', 'menuitem');
      b.title = d;
      const label = document.createElement('span');
      label.textContent = `★ ${d}`;
      const x = document.createElement('span');
      x.className = 'bx'; x.textContent = '✕'; x.title = 'Remove bookmark';
      x.addEventListener('click', (e) => {
        e.stopPropagation();
        this.bookmarks = toggleBookmark(this.bookmarks, d);
        saveBookmarks(this.bookmarks);
        this.renderBookmarks();
      });
      b.append(label, x);
      b.addEventListener('click', () => {
        this._bmarkOpen = false;
        this.setDir(d);
        this.renderBookmarks();
      });
      menu.appendChild(b);
    }
    host.appendChild(menu);
  }

  setDir(dir) {
    if (this.dir === dir) return;
    this.dir = dir;
    saveLastDir(dir);
    this.lastSelKey = null;
    this.lastMarkKey = null;
    this.lastMarkDir = null;
    this.renderCrumbs();
    this.renderBookmarks();
    this.reload();
  }

  // keepPosition: refetch as many pages as were loaded and put the user back
  // on the image they were looking at (used for manifest changes). A plain
  // reload() is a deliberate "new view" (folder / filter change): top of list.
  async reload(opts = {}) {
    const keep = opts.keepPosition
      ? { n: this.items.length, a: this.currentAnchor() } : null;
    this.gen++;                  // drop any in-flight page from the old view
    this.loading = false;
    if (!keep) this.anchor = null;
    this.el.grid.innerHTML = '';
    this.el.folders.innerHTML = '';
    this.items = []; this.cursor = null;
    this.selected.clear();
    this.lastSelKey = null;
    this.lastMarkKey = null;
    this.lastMarkDir = null;
    await this.loadMore();
    if (keep) {
      while (this.cursor && this.items.length < keep.n) {
        const before = this.items.length;
        await this.loadMore();
        if (this.items.length === before) break;
      }
      this.restoreAnchor(keep.a);
    }
    this.updateActionBars();
    this.updateMarkCount();
  }

  async loadMore() {
    if (this.loading || (this.cursor === null && this.items.length)) return;
    this.loading = true;
    const gen = this.gen;
    try {
      // Pending is a GLOBAL inbox: always list the whole manifest regardless of
      // the folder dropdown, so status count and grid count agree by
      // construction (both come from this same fetch → this.items).
      const dir = this.viewFilter === 'pending' ? '' : this.dir;
      const p = new URLSearchParams({ dir, pending: this.viewFilter, bank: this.bank });
      if (this.cursor) p.set('cursor', this.cursor);
      if (this.sort !== 'new') p.set('sort', this.sort);
      // Structure first (2026-12-05): on the first page of a browse level,
      // fetch subdirs + the page's file names without dims — no header
      // reads, no thumb warming — and render the folder cards + reserved
      // placeholder cells immediately, so navigation never waits on the
      // pixels. The normal listing below fills the placeholders in place
      // (addCell replaces a placeholder at its own position). A structure
      // failure just falls back to the old single-fetch path.
      let placeholders = [];
      if (this.items.length === 0 && this.viewFilter !== 'pending') {
        try {
          const sp = new URLSearchParams({ dir, pending: this.viewFilter, bank: this.bank, dirs_only: '1' });
          if (this.sort !== 'new') sp.set('sort', this.sort);
          const sr = await fetch('/api/gallery/list?' + sp);
          if (sr.ok) {
            const sdata = await sr.json();
            if (gen === this.gen) {
              this.moveCache.set(this.bank, dir,
                (sdata.subdirs || []).filter(isBrowsableDir));
              let sfolders = 0;
              for (const d of (sdata.subdirs || [])) {
                if (!isBrowsableDir(d)) continue;
                this.addFolderCell(d);
                sfolders++;
              }
              if (sfolders) {
                await new Promise(r => requestAnimationFrame(r));
                if (gen !== this.gen) return;
              }
              for (const n of (sdata.names || [])) placeholders.push(this.addPlaceholderCell(n, sdata.bank_label));
            }
          }
        } catch (e) { /* structure call is best-effort; the full listing below still renders everything */ }
      }
      const r = await fetch('/api/gallery/list?' + p);
      if (!r.ok) throw new Error(r.status);
      const data = await r.json();
      if (gen !== this.gen) return;   // view was reloaded while this page was in flight
      if (typeof data.writable === 'boolean') {
        this.writable = data.writable;
        if (this.el.newFolderBtn) {
          this.el.newFolderBtn.disabled = !data.writable;
          this.el.newFolderBtn.title = data.writable
            ? 'Create a new folder in the current folder'
            : 'This bank is read-only — cannot create folders';
        }
      }
      const start = this.items.length;
      // v1.5 normalization: rel + bank + cross-bank identity on every item.
      for (const it of data.items) {
        it.rel = it.path;
        it.bank = it.bank || 'primary';
        it.manifest_key = it.manifest_key || it.path;
        it.writable = it.writable !== false;
      }
      // Dedupe on append (listing-sync backstop): an in-memory insert
      // shifts offset/mtime paging, so a later page can re-offer an
      // item already shown — never show it twice.
      const knownKeys = new Set(this.items.map(i => keyOf(i)));
      data.items = data.items.filter(i => !knownKeys.has(keyOf(i)));
      this.items.push(...data.items);
      this.listingLoaded = true;
      this.cursor = data.next_cursor;
      // Folder cards render FIRST on the first page of a browse level
      // (2026-11-29): a page holds up to 100 images, and building every
      // thumbnail cell before the folders meant the folders waited
      // behind the whole loop. Folders go in before any image cell is
      // built, then the browser gets a frame to paint them before the
      // thumbnail loop runs — thumbnails never block folder rendering.
      // Subfolders of the CURRENT depth come straight from the listing;
      // ellieedit_tmp is filtered out. Final order is unchanged: folder
      // cards sit above the images either way (addFolderCell inserts at
      // the top). The yield only fires when folders actually rendered,
      // and re-checks gen like the fetch guard above — a reload during
      // the frame drops this page the same way.
      let folders = 0;
      if (start === 0 && this.viewFilter !== 'pending') {
        this.moveCache.set(this.bank, dir,
          (data.subdirs || []).filter(isBrowsableDir));
      }
      if (start === 0) {
        for (const d of (data.subdirs || [])) {
          if (!isBrowsableDir(d)) continue;
          this.addFolderCell(d);
          folders++;
        }
        if (folders) {
          await new Promise(r => requestAnimationFrame(r));
          if (gen !== this.gen) return;
        }
      }
      for (let i = 0; i < data.items.length; i++) this.addCell(data.items[i], start + i);
      // Placeholders whose path never arrived in the full page (the tree
      // moved between the two fetches) are dropped, not left shimmering.
      // Upgraded placeholders are already detached, so isConnected picks
      // out exactly the orphans.
      for (const ph of placeholders) if (ph.isConnected) ph.remove();
      this.updateStatus();
      this.applyBadges();
      this.applyChampion();
    } catch (err) {
      if (gen !== this.gen) return;
      this.el.status.textContent = 'Load failed: ' + err.message;
    }
    this.loading = false;
  }

  // Mobile folder strip (2026-12-08b): under 900px folder cells live in
  // .gal-folders above the grid; desktop keeps them as the grid's first
  // cells (layout unchanged). Called after every folder insert and on
  // breakpoint flips so a rotated/resized window stays consistent.
  applyFoldersMin() {
    this.panel.classList.toggle('gal-folders-min', !!this._foldersMin);
    const b = this.panel.querySelector('[data-act="toggle-folders"]');
    if (b) b.textContent = this._foldersMin ? '📁 Folders ▸' : '📁 Folders ▾';
  }

  syncFolderStrip() {
    if (!this.el.folders) return;
    const mobile = window.matchMedia('(max-width: 900px)').matches;
    if (mobile) {
      for (const c of Array.from(this.el.grid.children))
        if (c.classList.contains('folder')) this.el.folders.appendChild(c);
      this.el.folders.style.display = this.el.folders.children.length ? 'flex' : 'none';
    } else {
      for (const c of Array.from(this.el.folders.children))
        this.el.grid.insertBefore(c, this.el.grid.firstChild);
      this.el.folders.style.display = 'none';
    }
  }

  addFolderCell(name) {
    // Idempotent: the structure-first fetch and the full listing both
    // render folders, and the second pass must not duplicate the first.
    // Checks both hosts: on mobile the first pass landed in the strip.
    const hosts = [this.el.grid, this.el.folders];
    if (hosts.some(h => Array.from(h.children).some(c => c.dataset.folder === name))) return;
    const cell = document.createElement('div');
    cell.className = 'gal-cell folder';
    cell.dataset.folder = name;
    const icon = document.createElement('div');
    icon.className = 'ficon'; icon.textContent = '📁';
    const label = document.createElement('div');
    label.className = 'fname2'; label.textContent = name;
    cell.append(icon, label);
    cell.addEventListener('click', () => this.setDir(joinDir(this.dir, name)));
    this.el.grid.insertBefore(cell, this.el.grid.firstChild);
    this.syncFolderStrip();
  }

  buildCellShell(item) {
    // Reserved slot: the fixed 130px grid row already fixes the cell
    // geometry, so the grid never jumps when an image lands; the 4/3
    // aspect is a default, corrected to width/height when the dims arrive.
    const cell = document.createElement('div');
    cell.className = 'gal-cell';
    cell.dataset.path = keyOf(item);
    cell.style.aspectRatio = '4 / 3';
    cell.classList.add('thumb-loading');
    const name = document.createElement('div');
    name.className = 'name';
    // Pending spans folders: show the folder-qualified path as the label.
    // Non-primary banks get their bank label up front (bank indicator).
    name.textContent = item.bank && item.bank !== 'primary'
      ? `${item.bank_label || item.bank} · ${item.name}`
      : (item.path.includes('/') ? item.path : item.name);
    name.title = name.textContent;   // full label when truncated
    cell.append(name);
    return cell;
  }

  addPlaceholderCell(entry, bankLabel) {
    // Reserved slot for a file whose dims haven't arrived yet (structure-
    // first load): shimmer + name, inert until the full item replaces it
    // at the same position — no image, no click handler.
    const item = { path: entry.path, rel: entry.path, name: entry.name,
                   bank: this.bank, bank_label: bankLabel,
                   manifest_key: entry.manifest_key || entry.path };
    const cell = this.buildCellShell(item);
    cell.dataset.placeholder = '1';
    this.el.grid.appendChild(cell);
    return cell;
  }

  addCell(item, idx) {
    // A placeholder cell for this key already reserves the slot: build the
    // full cell and put it exactly where the placeholder was, so the grid
    // order never shifts when the dims arrive.
    const ph = this.cellForKey(keyOf(item));
    const anchor = (ph && ph.dataset.placeholder) ? ph.nextSibling : null;
    if (ph && ph.dataset.placeholder) ph.remove();
    const cell = this.buildCellShell(item);
    if (item.width && item.height) cell.style.aspectRatio = `${item.width} / ${item.height}`;
    if (item.pending || this.pendingSet.has(keyOf(item))) cell.classList.add('ispending');
    if (keyOf(item) === this.championPath) cell.classList.add('champion');
    const img = document.createElement('img');
    img.dataset.src = this.thumbUrl(item);
    img.alt = item.name; img.loading = 'lazy'; img.decoding = 'async';
    // Skeleton now; IO assigns src; decode/decode-failure reveals once.
    const reveal = () => {
      cell.classList.remove('thumb-loading');
      cell.classList.add('thumb-loaded');
      this.io.unobserve(cell);
    };
    img.addEventListener('load', () => { if (img.decode) img.decode().then(reveal).catch(reveal); else reveal(); });
    img.addEventListener('error', reveal);
    const check = document.createElement('div');
    check.className = 'check';
    // The name div lives in the shell (buildCellShell), so the placeholder
    // already shows it; the append below restores the original child order.
    const name = cell.querySelector('.name');
    // Clemency: per-cell Return in the Pending filter view.
    const ret = document.createElement('button');
    ret.className = 'ee-btn pd-return'; ret.textContent = 'Return';
    ret.addEventListener('click', async e => {
      e.stopPropagation();
      await fetch('/api/pending', {
        method: 'DELETE', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: [keyOf(item)] }),
      });
      this.toast(`Returned ${item.name} to Active`);
      await this.syncManifest();
    });
    const tagBtn = document.createElement('button');
    tagBtn.type = 'button';
    tagBtn.className = 'gal-tagbtn';
    tagBtn.textContent = '🏷';
    tagBtn.title = 'Work tags — tag into a queue without opening';
    tagBtn.setAttribute('aria-label', `Work tags for ${item.name}`);
    tagBtn.addEventListener('click', e => {
      e.stopPropagation();
      // W-3: sticky — applies the last added tag set in one tap; picker when none.
      this.applyTagToItem(item);
    });
    cell.append(img, check, name, ret, tagBtn);
    cell.addEventListener('click', (e) => {
      if (this.deleteMode) {
        // Read-only banks cannot be marked: delete is blocked at the gate.
        if (item.writable === false) {
          this.toast(`${item.bank_label || 'This bank'} is read-only — cannot mark for deletion`, true);
          return;
        }
        const key = keyOf(item);
        // Shift-click range: apply the anchor's toggle direction to every
        // visible item between the anchor (the last plain-clicked item)
        // and this one, in visible grid order. The anchor is NOT moved, so
        // repeated shift-clicks keep extending from the same anchor
        // (select-mode precedent). No anchor, or anchor no longer visible
        // → plain click below.
        if (e.shiftKey && this.lastMarkKey) {
          const range = markRangeKeys(this.visibleMarkKeys(), this.lastMarkKey, key);
          if (range.length) {
            for (const k of range) {
              const c = this.cellForKey(k);
              if (!c) continue;
              const it = this.items.find(i => keyOf(i) === k);
              if (it && it.writable === false) continue;   // read-only bank: never marked
              this.setCellMarked(c, k, this.lastMarkDir);
            }
            this.updateMarkCount();
            return;
          }
        }
        // Plain click: toggle this one item (deferred: visual flip only —
        // no fetch, no re-render, no grid swap), set the range anchor, and
        // remember the toggle direction — the next shift-click range
        // follows it.
        const on = toggleMark(cell.classList.contains('marked'));
        this.setCellMarked(cell, key, on);
        this.lastMarkKey = key;
        this.lastMarkDir = on;
        this.updateMarkCount();
        return;
      }
      if (this.selectMode) {
        // Shift-click range (v1.5.1): select everything between the anchor
        // and this cell, in listing order.
        if (e.shiftKey && this.lastSelKey) {
          const a = this.items.findIndex(i => keyOf(i) === this.lastSelKey);
          const b = this.items.findIndex(i => keyOf(i) === keyOf(item));
          if (a >= 0 && b >= 0) {
            const [lo, hi] = [Math.min(a, b), Math.max(a, b)];
            for (let k = lo; k <= hi; k++) this.setCellSelected(this.items[k], true);
            this.updateActionBars();
            return;
          }
        }
        const key = keyOf(item);
        this.setCellSelected(item, !this.selected.has(key));
        this.lastSelKey = key;
        this.updateActionBars();
        return;
      }
      // Index at click time: removals shift positions, a captured idx would go stale.
      const at = this.items.indexOf(item);
      if (at >= 0) this.openViewer(at);
    });
    if (anchor) this.el.grid.insertBefore(cell, anchor);
    else this.el.grid.appendChild(cell);
    this.io.observe(cell);
    return cell;
  }

  // ── Listing sync (2026-12-17) — manual in-memory updates ──
  // Added files that belong in the current folder/bank/view slide in
  // at their sort position; updated files refresh their thumb in
  // place; removed files leave. Anything else (other folder, beyond
  // loaded pages, listing never loaded) is skipped honestly — it
  // appears on navigation/scroll/Refresh. No refetch, no duplicates
  // (planner update-action + loadMore dedupe).
  applyGalleryFilesChanged(detail = {}) {
    if (!this.listingLoaded) return;
    let changed = false;
    for (const entry of detail.removed || []) {
      const bank = entry.bank || 'primary';
      const idx = this.items.findIndex(i =>
        i.path === entry.path && (i.bank || 'primary') === bank);
      if (idx < 0) continue;
      const [gone] = this.items.splice(idx, 1);
      this.cellForKey(keyOf(gone))?.remove();
      this.selected.delete(keyOf(gone));
      changed = true;
    }
    const upsert = (entry) => {
      const plan = planGalleryInsert({
        items: this.items, dir: this.dir, bank: this.bank, sort: this.sort,
        viewFilter: this.viewFilter, cursor: this.cursor, entry });
      if (plan.action === 'skip') return;
      if (plan.action === 'update') {
        const item = this.items[plan.index];
        if (entry.mtime) item.mtime = entry.mtime;
        if (entry.width) item.width = entry.width;
        if (entry.height) item.height = entry.height;
        const img = this.gridImgFor(item);
        if (img) {
          const bust = `${this.thumbUrl(item)}&t=${Date.now()}`;
          if (img.dataset.src) img.dataset.src = bust; else img.src = bust;
        }
        changed = true;
        return;
      }
      const item = {
        path: entry.path, rel: entry.path,
        name: entry.name || nameOf(entry.path),
        bank: entry.bank || 'primary',
        bank_label: entry.bank_label,
        manifest_key: (entry.bank && entry.bank !== 'primary')
          ? `bank:${entry.bank}:${entry.path}` : entry.path,
        writable: true, pending: false,
        mtime: entry.mtime || Math.floor(Date.now() / 1000),
        width: entry.width, height: entry.height,
      };
      this.items.splice(plan.index, 0, item);
      const cell = this.addCell(item, plan.index);
      // Position among image cells (folder cells stay above images):
      // before the image cell now following it, else at the end.
      const next = this.items[plan.index + 1];
      const anchor = next ? this.cellForKey(keyOf(next)) : null;
      if (anchor) this.el.grid.insertBefore(cell, anchor);
      else this.el.grid.appendChild(cell);
      changed = true;
    };
    for (const entry of detail.added || []) upsert(entry);
    for (const entry of detail.updated || []) upsert(entry);
    if (changed) {
      this.updateStatus();
      this.applyBadges();
      this.updateActionBars();
      this.updateMarkCount();
    }
  }

  // Back-compat wrapper (FaceCycle Replace era callers/tests).
  insertNewTop(path) {
    this.applyGalleryFilesChanged({ added: [{ path }] });
  }

  // Cheap refresh: fetch ONE page of the current listing and compare paths.
  // Unchanged → "up to date" in the status line, zero grid churn. Changed →
  // reload keeping scroll position (the rare path; still no wipe-and-jump).
  async cheapRefresh() {
    if (this.loading) return;
    this.moveCache.invalidate();   // Refresh = folder structure may have changed anywhere
    const el0 = this.el.status.textContent;
    this.el.status.textContent = 'Checking…';
    try {
      const p = new URLSearchParams({ dir: this.viewFilter === 'pending' ? '' : this.dir, pending: this.viewFilter, bank: this.bank });
      if (this.sort !== 'new') p.set('sort', this.sort);
      const j = await fetch('/api/gallery/list?' + p).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });
      if (this.viewFilter !== 'pending') {
        this.moveCache.set(this.bank, this.dir,
          (j.subdirs || []).filter(isBrowsableDir));
      }
      const fresh = (j.items || []).map(i => i.path);
      const known = this.items.slice(0, fresh.length).map(i => i.path);
      const same = fresh.length === known.length && fresh.every((v, k) => v === known[k]);
      if (same) {
        this.el.status.textContent = 'Up to date · ' + el0;
        setTimeout(() => { if (this.el.status.textContent.startsWith('Up to date · ')) this.el.status.textContent = el0; }, 2500);
      } else {
        await this.reload({ keepPosition: true });
      }
    } catch (err) {
      this.el.status.textContent = 'Refresh failed: ' + err.message;
    }
  }

  // ---- viewer ------------------------------------------------------------
  openViewer(idx) {
    this.viewIdx = idx;
    const it = this.items[idx];
    this.viewerZoom?.reset();  // every new image starts at fit
    this.resetViewerData();    // the Prompt/data drawer starts collapsed on every image
    this.disarmViewerDelete();
    this.el.viewerNote.style.display = 'none';
    this.el.viewerImg.onload = () => { this.el.viewerNote.style.display = 'none'; };
    this.el.viewerImg.onerror = () => {
      // Quiet "already moved" state: file gone (promoted/deleted elsewhere);
      // navigation still works — no error dialog.
      if (this.el.viewer.style.display === 'flex') this.el.viewerNote.style.display = 'block';
    };
    // A manual refresh swaps the viewer to a blob URL; drop it when the
    // viewer moves on so it does not leak.
    if (this.el.viewerImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.viewerImg.src);
    this.el.viewerImg.src = this.fileUrl(it);
    this.updateViewerName(it);
    this.el.viewerDetails.textContent = galleryDetails(it, idx, this.items.length);
    this.loadViewerPrompt(it);
    this.loadViewerProvenance(it);
    // Read-only banks: the destructive/move buttons go inert in the viewer.
    const w = it.writable !== false;
    const delBtn = this.panel.querySelector('[data-act="viewer-delete"]');
    const proBtn = this.panel.querySelector('[data-act="viewer-promote"]');
    const repBtn = this.panel.querySelector('[data-act="viewer-replace"]');
    if (delBtn) { delBtn.disabled = !w; delBtn.title = w ? delBtn.title : 'Read-only bank — cannot mark for deletion'; }
    if (proBtn) { proBtn.disabled = !w; proBtn.title = w ? 'Promote to Library (P)' : 'Read-only bank — cannot promote (move)'; }
    if (repBtn) { repBtn.disabled = !w; repBtn.title = w ? 'Replace this image in place — paste or browse a new version (asks first, overwrites the same file)' : 'Read-only bank — cannot replace'; }
    this.syncTagRepeatBtn();
    this.el.viewer.style.display = 'flex';
  }

  // Prompt/data drawer (2026-12-09): collapsed on every image open —
  // the image fills the viewer until ℹ️ Data is tapped. A tap sticks
  // for this image only; nothing is persisted across images or reloads.
  resetViewerData() {
    if (!this.el.viewerData) return;
    this.el.viewerData.hidden = true;
    const btn = this.panel.querySelector('[data-act="viewer-data"]');
    if (btn) btn.classList.remove('toggled');
  }

  updateViewerName(item) {
    const meta = `${item.width}×${item.height} · ${new Date(item.mtime * 1000).toLocaleString()}` +
      (item.bank && item.bank !== 'primary' ? ` · 🏦 ${item.bank_label || item.bank}` : '');
    this.el.viewerName.textContent = `${item.name} · ${meta}`;
    // Tooltip: the full bank-relative path, for when truncation ate it.
    this.el.viewerName.title = `${relOf(item)} · ${meta}`;
  }

  gridImgFor(item) {
    const key = keyOf(item);
    const cell = [...this.el.grid.children].find(c => c.dataset.path === key);
    return cell ? cell.querySelector('img') : null;
  }

  async replaceFromViewer() {
    const item = this.items[this.viewIdx];
    if (!item) return;
    if (item.writable === false) { this.toast('Read-only bank — cannot replace', true); return; }
    openReplaceSheet({
      name: item.name,
      onConfirm: async (file) => {
        const fd = new FormData();
        fd.append('file', file, file.name || item.name);
        fd.append('path', relOf(item));
        if (item.bank && item.bank !== 'primary') fd.append('bank', item.bank);
        const r = await fetch('/api/gallery/replace', { method: 'POST', body: fd });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || `replace failed: ${r.status}`);
        // Targeted refresh (the PR #38 pattern, shared): the file URL
        // is unchanged, so the viewer + grid thumb need the reload-fetch
        // swap. A refresh failure only reports; the replace stands.
        await refreshReplacedImage({
          fileUrl: this.fileUrl(item), thumbUrl: this.thumbUrl(item),
          imgEl: this.el.viewerImg, gridImgEl: this.gridImgFor(item),
          onLoaded: ({ width, height, mtime }) => {
            if (this.items[this.viewIdx] !== item) return;
            item.width = width; item.height = height;
            if (mtime) item.mtime = mtime;
            this.updateViewerName(item);
          },
          report: m => toast(m, true),
        });
        this.toast(`Replaced ${item.name}`);
      },
    });
  }

  // Prompt section (2026-11-28): lazy metadata fetch per viewed image,
  // cached per path+mtime in image-metadata.js — never for grid
  // thumbnails. A fetch failure shows a quiet line and never blocks
  // the viewer; a stale response (navigated on) is ignored.
  async loadViewerPrompt(item) {
    const el = this.el.viewerPrompt;
    if (!el) return;
    el.innerHTML = '';
    if (!item || !item.path) return;
    const url = `/api/gallery/metadata?path=${encodeURIComponent(relOf(item))}` +
      (item.bank && item.bank !== 'primary' ? `&bank=${encodeURIComponent(item.bank)}` : '');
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
  // provenance.js, quiet on failure, stale responses ignored. Shows
  // the recorded recipe, or the honest no-record state.
  async loadViewerProvenance(item) {
    const el = this.el.viewerProv;
    if (!el) return;
    el.innerHTML = '';
    if (!item || !item.path) return;
    const url = `/api/gallery/provenance?path=${encodeURIComponent(relOf(item))}` +
      (item.bank && item.bank !== 'primary' ? `&bank=${encodeURIComponent(item.bank)}` : '');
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

  // Open a provenance-search result in this viewer. Library results
  // open in a new tab (a different viewer owns them); gallery results
  // in another bank or folder navigate there, walking pages until the
  // file is found — the listing is paged, so the first page may not
  // hold it. A file that never turns up leaves a quiet toast, never
  // a dialog.
  async openProvenanceResult(r) {
    if (!r || !r.path) return;
    const bank = r.bank || 'primary';
    if (bank === 'library') {
      window.open(`/api/library/file?path=${encodeURIComponent(r.path)}`, '_blank');
      return;
    }
    const dir = r.path.includes('/') ? r.path.slice(0, r.path.lastIndexOf('/')) : '';
    if (this.bank !== bank || this.dir !== dir) {
      this.bank = bank;
      this.dir = dir;
      saveLastDir(dir);
      this.renderCrumbs();
      this.renderBookmarks();
      await this.reload();
    }
    const match = (i) => relOf(i) === r.path && (i.bank || 'primary') === bank;
    let idx = this.items.findIndex(match);
    let pages = 0;
    while (idx < 0 && this.cursor && pages < 20) {
      await this.loadMore();
      idx = this.items.findIndex(match);
      pages += 1;
    }
    if (idx >= 0) this.openViewer(idx);
    else toast(`In folder ${dir || '/'} — ${r.path}`);
  }

  closeViewer() {
    if (this.sendMenu) this.sendMenu.close();
    this.disarmViewerDelete();
    this.el.viewer.style.display = 'none';
    if (this.el.viewerImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.viewerImg.src);
    this.el.viewerImg.src = '';
  }

  nav(dir) {
    if (!this.items.length) return;
    this.openViewer((this.viewIdx + dir + this.items.length) % this.items.length);
  }

  bindViewer() {
    const act = n => this.panel.querySelector(`[data-act="${n}"]`);
    act('close').addEventListener('click', () => this.closeViewer());
    // Prompt/data drawer (2026-12-09): ℹ️ Data opens/closes the
    // details + Prompt/Provenance drawer. Nothing is persisted — the
    // drawer re-collapses on the next image (resetViewerData).
    act('viewer-data').addEventListener('click', () => {
      const drawer = this.el.viewerData;
      if (!drawer) return;
      drawer.hidden = !drawer.hidden;
      act('viewer-data').classList.toggle('toggled', !drawer.hidden);
    });
    act('prev').addEventListener('click', () => this.nav(-1));
    act('next').addEventListener('click', () => this.nav(1));
    act('viewer-promote').addEventListener('click', () => this.promoteFromViewer());
    act('viewer-worktag').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (item) this.openWorkTagPicker(item);
    });
    act('viewer-worktag-repeat').addEventListener('click', () => this.applyLastTag());
    // Copy the lightboxed image (2026-11-27): clipboard when available,
    // download when not — the toast says which path was taken.
    act('viewer-copy').addEventListener('click', async () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      try {
        const how = await copyImageToClipboard(this.fileUrl(item), item.name);
        toast(how === 'clipboard' ? 'Copied to clipboard' : 'Clipboard unavailable — downloaded instead');
      } catch (err) { toast(`copy failed: ${err.message}`, true); }
    });
    // Manual refresh (2026-11-27): re-fetch the lightboxed image with
    // cache:'reload' — fresh bytes from the server, stored back into
    // the HTTP cache — and swap the viewer to a blob of them, so an
    // image overwritten in place (Save Over) shows its new bytes
    // without a reload. The mechanism lives in image-replace.js
    // (refreshReplacedImage, shared with the Replace flow since
    // 2026-11-28); only the img srcs change, so zoom/pan state is
    // preserved — reset() is NOT called (that is openViewer's job for
    // a new image). A refresh failure only reports; the image stays.
    act('viewer-refresh').addEventListener('click', async () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      const ok = await refreshReplacedImage({
        fileUrl: this.fileUrl(item), thumbUrl: this.thumbUrl(item),
        imgEl: this.el.viewerImg, gridImgEl: this.gridImgFor(item),
        onLoaded: ({ width, height, mtime }) => {
          if (this.items[this.viewIdx] !== item) return;
          item.width = width; item.height = height;
          if (mtime) item.mtime = mtime;
          this.updateViewerName(item);
        },
        report: m => toast(m, true),
      });
      if (ok) toast('Image refreshed');
    });
    // Replace in place (2026-11-28): the explicit "put the edited
    // version back" path — the sheet names the file, takes a paste or
    // a browse, and writes nothing before Confirm.
    act('viewer-replace').addEventListener('click', () => this.replaceFromViewer());
    // Find similar from any Gallery image (2026-12-12): the shared
    // overlay (similar-overlay.js) over this viewer; Esc/back returns
    // here with folder, scroll, and open image untouched. No context
    // family in Gallery — Form-new-family is the primary act. Query
    // is bank-relative; the server resolves + hashes on demand.
    act('viewer-similar').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      openSimilarOverlay({
        mount: this.el.viewer,
        name: item.name,
        queryPath: relOf(item),
        bank: item.bank || 'primary',
        report: (m, cls) => { if (m) toast(m, cls === 'err'); },
      });
    });
    // Stage 1 working-image store (design doc §4): loads the lightboxed
    // image into the store — Update (and later Studio) picks it up. Never
    // touches Ladder state (decision #4).
    act('set-working').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      studioState().set(relOf(item), 'gallery', { name: item.name });
      toast(`working image: ${item.name}`);
    });
    act('viewer-workflow-save').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (item) saveWorkflow({ root: 'gallery', path: relOf(item), bank: item.bank || 'primary' },
        (m, err) => toast(m, err));
    });
    act('viewer-delete').addEventListener('click', () => this.armViewerDelete());
    // v1.4 "Send to ▸": Puppet Theater (layer / background) and FoxDen
    // (input image) beside ✎ Update. Single image = the one in the lightbox.
    // 2026-10-26: FaceCycle joins it — the single-image route the
    // multi-select bar can't serve (the bar only appears at >= 2 selected).
    // Payload is server urls + provenance paths, never data urls; the
    // shell router caps FaceCycle at 8 and the receiver accepts 1..8.
    const sendMenu = createSendMenu({
      className: 'ee-btn',
      entries: [
        { label: '🎭 Puppet Theater — new layer', target: 'puppet', as: 'layer' },
        { label: '🎭 Puppet Theater — as background', target: 'puppet', as: 'background' },
        { label: '✂ Puppet Theater — separate figure', target: 'puppet', as: 'separate' },
        { label: '🎨 Studio — set as working image', target: 'studio' },
        { label: '→ FaceCycle', target: 'facecycle' },
        { label: '🎛 Filters', target: 'filters' },
      ],
      getPayload: () => {
        const item = this.items[this.viewIdx];
        if (!item) return { error: 'No image open.' };
        return { urls: [this.fileUrl(item)], names: [item.name], source: 'Gallery',
          provenance: { kind: 'gallery', paths: [relOf(item)] } };
      },
    });
    act('to-update').before(sendMenu.el);
    this.sendMenu = sendMenu;
    act('to-update').addEventListener('click', () => {
      const item = this.items[this.viewIdx];
      if (!item) return;
      // Stage 3: the working image IS the Update handoff. Store set, then
      // open Studio — the refine sub-view consumes the working image via
      // the store subscription (no per-tab open-in-update reset).
      studioState().set(relOf(item), 'gallery', { name: item.name });
      window.dispatchEvent(new CustomEvent('ellieedit:activate', { detail: { name: 'studio' } }));
      this.closeViewer();
    });
    this.el.viewerImg.addEventListener('click', e => {
      // Click-to-close is fit-only: while zoomed, a tap is part of
      // examining, not closing (the zoom module also stops the
      // click from reaching here, but keep the guard explicit).
      if (e.target === this.el.viewerImg && !this.el.viewer.classList.contains('zoomed')) this.closeViewer();
    });
    this.onKey = e => {
      if (this.el.viewer.style.display !== 'flex') return;
      if (this.el.viewer.querySelector('#ss-similar')) return;  // overlay owns keys (Esc closes it first)
      if (isReplaceSheetOpen()) return;   // the sheet owns the keys while open
      if (isTypingTarget(e)) return;   // shared guard (key-guards.js)
      if (e.key === 'Escape') this.closeViewer();
      else if (e.key === 'p' || e.key === 'P') this.promoteFromViewer();
      else if (e.key === 'Delete') { e.preventDefault(); this.armViewerDelete(); }
      else if (e.key === 'ArrowLeft') this.nav(-1);
      else if (e.key === 'ArrowRight') this.nav(1);
      else if ((e.key === 't' || e.key === 'T') && e.shiftKey) {
        const item = this.items[this.viewIdx];
        if (item) this.openWorkTagPicker(item);
      }
      else if (e.key === 't' || e.key === 'T') this.applyLastTag();
    };
    document.addEventListener('keydown', this.onKey);
    // Zoom stage (2026-10-29, swipe removed 2026-11-16): pinch to zoom,
    // pan while zoomed. No drag ever changes images — cycling is
    // tap/click on the nav zones or buttons, or the keyboard arrows.
    // A pinch finger may start on a nav zone; the binder tracks
    // pointers at the viewer root so the pinch still forms.
    this.viewerZoom = bindViewerZoom({
      stage: this.el.viewer.querySelector('.stage'),
      img: this.el.viewerImg, viewer: this.el.viewer,
    });
  }
}

// Cross-bank identity (v1.5): the manifest key is the gallery-wide identity
// (primary bank: plain rel path; extra banks: 'bank:<id>:<rel>').
function keyOf(item) { return item.manifest_key || item.path; }
function relOf(item) { return item.rel || item.path; }

function fmtBytes(b) {
  if (b >= 1024 * 1024) return (b / 1048576).toFixed(1) + ' MB';
  if (b >= 1024) return (b / 1024).toFixed(1) + ' KB';
  return b + ' B';
}

registerModule({
  name: 'gallery',
  label: 'Gallery',
  icon: '🖼️',
  order: -1,  // first tab — the entry point
  mount: (panel) => new Gallery(panel),
});
