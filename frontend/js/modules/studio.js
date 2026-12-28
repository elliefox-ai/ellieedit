// Studio — Stage 4 (settled layout, mock-1b, design doc §10). ONE working
// image: a single canvas (pan/zoom via zoom-viewer math) + a right rail
// with tabs Generate | Mask | Provenance. The Stage 3 sub-tab stacking
// (Update/FoxDen mounted as side-by-side surfaces) is gone — this module
// IS the consolidation: it talks to the same endpoints directly and owns
// one canvas, one candidate strip, one comprehensive save module, and a
// fullscreen (immersive) mode with touch-first chrome.
//
// Mount-once semantics (chunk-A bug class, pinned in tests/test_frontend.py):
// everything is configured exactly once at mount. Tab activation never
// re-fetches config and never touches the store — the working-image store
// lives outside any tab lifecycle (studio-state.js).
//
// Rollback path (design §5): foxden.js / update.js keep their register
// helpers unrouted; shell.js reverting to the Stage 3 studio (git) restores
// the previous layout for one release.
import { registerModule, registerReceiver, toast } from '../shell.js';
import { createMoreButton } from './ee-more.js';
import { saveWorkflow } from './workflow-save.js';
import { announceGalleryFiles, announceLibraryFiles } from './listing-sync.js';
import { studioState, galleryFileUrl, restoreReport, pickTwoInputWorkflow } from './studio-state.js';
import { createCandidates, pathFromViewUrl, candDrawerOpen } from './studio-candidates.js';
import { captureLast, lastMaskNote, planReapply, maskAlpha, startMaskGesture, maskGestureEvent, strokePoint,
  REVEAL_OPACITY_DEFAULT, REVEAL_FEATHER_DEFAULT, clampRevealOpacity, clampRevealFeather,
  compositeRevealPixels, blurMaskValues, planReveal, planRevealCommit } from './studio-mask.js';
import { askTag, loadTagMemory, recordTag } from '../components/tag-picker.js';
import { fetchTagsBatch, collectLineageTags, setTags, removeTag, createQueueSavePanel, maybeCompleteQueue, getQueueContext, setQueueContext, queueContextApplies, splitTagStates } from './work-tags.js';
import { buildSnapshot, validSnapshot, snapshotDiffers, markMissing } from './studio-session.js';
import {
  createStack, current, source, canRevert,
  pushRender, selectEntry, revert, revertToOriginal, setViewedAsBase, saveable,
  stepBack, ancestry, lineage,
} from './update-stack.js';
import { importImageAsWorking, copyImageToClipboard } from './image-clipboard.js';
import { normalizeState, presetState, debounce, cleanName, nextSeed, sizeFor, rebuildSelectPreserving, matchSize, nearestAspect } from './foxden-state.js';
import { createPins, clampMultiplier, effectiveStrength, formatStrength } from './foxden-loras.js';
import { LINK_LORAS_KEY, LINK_PROMPT_KEY, loadLink, saveLink, copyPins, syncOnSwitch } from './studio-link.js';
import { loraRootOf, loraDirPart, loraBaseName, loraMatchesQuery, planLoraFolder, pageLoraList, loraClassLabel, LORA_OVERLAY_PAGE } from './studio-loras.js';
import { sliderPosToValue, valueToSliderPos } from './lora-slider-map.js';
import { dist, pinchScale, clampPan, wheelScale } from './zoom-viewer.js';
import { clampBatch, batchFromRockerDrag, BATCH_MAX } from './studio-pips.js';
import { rollMotleyCast, clampCastSize, MOTLEY_GENRES } from './motley-random.js';

const API = '/api/foxden';
const esc = s => String(s).replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function panelHTML() {
  return `
  <style>
    .st-root { height: 100%; display: flex; flex-direction: column; min-height: 0; background: #0f0f1a; }
    .st-root button { font: inherit; color: #e0e0f0; background: #1d1d33; border: 1px solid #4a4a6c;
      border-radius: 6px; padding: 8px 14px; cursor: pointer; min-height: 36px; -webkit-tap-highlight-color: transparent; touch-action: manipulation; }
    .st-root button:hover:not(:disabled) { background: #4a4a6c; }
    .st-root button.primary { background: #5b4a8a; border-color: #7a6aaa; color: #fff; }
    .st-root button:disabled { opacity: .4; cursor: default; }
    .st-root label { font-size: 11px; color: #8a8aaa; text-transform: uppercase; letter-spacing: .06em; display: block; margin: 10px 0 4px; }
    .st-root input, .st-root textarea, .st-root select { font: inherit; background: #161628; color: #e0e0f0;
      border: 1px solid #4a4a6c; border-radius: 6px; padding: 8px; width: 100%; box-sizing: border-box; }
    .st-root textarea { resize: vertical; }
    /* Candidates-header consolidation (2026-12-17 annotated
       screenshot): queue info/nav, Save dropdown and the ⬇ push
       button ride the candidates header row; no banner row, no
       rail save stack. Menus open upward, never clipped. */
    .st-striphead .st-headspacer { flex: 1; min-width: 0; }
    [data-id=queue-head] { display: contents; }
    .st-pushbtn { flex: none; min-width: 44px; font-size: 16px; color: #b39ae0; }
    .st-savedrop { position: relative; flex: none; }
    .st-savedrop > button { min-height: 36px; padding: 4px 12px; font-size: 12.5px; white-space: nowrap; }
    .st-savemenu { display: none; position: absolute; right: 0; bottom: calc(100% + 6px);
      z-index: 60; flex-direction: column; gap: 6px; min-width: 240px;
      max-width: min(320px, 92vw); max-height: 70dvh; overflow-y: auto;
      background: #1d1d33; border: 1px solid #4a4a6c; border-radius: 10px;
      padding: 8px; box-shadow: 0 8px 30px rgba(0,0,0,.6); box-sizing: border-box; }
    .st-savedrop.open .st-savemenu { display: flex; }
    .st-savemenu button { min-height: 44px; text-align: left; font-size: 12.5px; flex: none; }
    .st-head { display: flex; align-items: center; gap: 12px; padding: 8px 14px; background: #12121f;
      border-bottom: 1px solid #2a2a44; flex: 0 0 auto; flex-wrap: wrap; }
    .st-head h1 { font-size: 15px; font-weight: 600; margin: 0; }
    .st-provchip { display: flex; align-items: center; gap: 8px; background: #161628; border: 1px solid #4a4a6c;
      border-radius: 20px; padding: 4px 12px 4px 6px; font-size: 12px; color: #8a8aaa; max-width: 40vw; min-width: 0; overflow: hidden; }
    .st-provchip .dot { width: 22px; height: 22px; border-radius: 50%; flex: 0 0 auto;
      background: linear-gradient(135deg,#5b4a8a,#b39ae0); display: grid; place-items: center; font-size: 12px; }
    .st-provchip b { color: #e0e0f0; font-weight: 500; }
    .st-chipres { color: #b39ae0; font-size: 11px; white-space: nowrap; flex: none; }
    .st-provchip b { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .st-head .spacer { flex: 1; }
    .st-main { flex: 1; display: flex; min-height: 0; }
    /* ---- canvas column ---- */
    .st-stagecol { flex: 1; display: flex; flex-direction: column; min-width: 0; background: #0a0a12; position: relative; }
    .st-canvasarea { flex: 1; display: grid; place-items: center; padding: 20px; min-height: 0; overflow: hidden; touch-action: none; }
    .st-frame { position: relative; border: 1px solid #4a4a6c; border-radius: 8px; overflow: hidden;
      box-shadow: 0 8px 40px rgba(0,0,0,.5); touch-action: none; user-select: none; -webkit-user-select: none; transform-origin: center; }
    .st-frame img { display: block; max-width: min(100%, 1100px); max-height: 60vh; object-fit: contain; pointer-events: none; }
    /* img-a is explicitly sized to the primary layer's displayed scale
    (syncLayerScale), so it is absolutely positioned with no max clamps
    — the 60vh cap above and the 44vh mobile cap would distort it. */
    .st-frame img[data-id=img-a] { position: absolute; max-width: none; max-height: none; }
    .st-frame .st-imgb img { object-fit: contain; }
    .st-frame .st-imgb { position: absolute; inset: 0; overflow: hidden; }
    .st-frame .st-imgb img { max-width: none; max-height: none; width: 100%; height: 100%; object-fit: contain; position: absolute; inset: 0; }
    .st-maskview { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
    /* Reveal-original mode row + brush toggle active state (2026-12-22) */
    .st-maskmode button.on, .st-brushtoggle button.on { background: #5b4a8a; color: #fff; }
    /* Compare bar lives in the header now, not over the image: static,
    no bottom/transform; syncComparer still owns its visibility via
    inline display flex/none. */
    .st-cmpbar { position: static; transform: none; display: none;
      gap: 0; background: rgba(15,15,26,.9); border: 1px solid #4a4a6c; border-radius: 8px; overflow: hidden; }
    .st-cmpbar button { border: 0; border-radius: 0; background: transparent; min-height: 44px; font-size: 12px; color: #8a8aaa; }
    .st-cmpbar button.on { background: #5b4a8a; color: #fff; }
    .st-root .st-cmpbar button:disabled { opacity: .4; cursor: default; }
    .st-root .st-cmpbar [data-split] { border-left: 1px solid #4a4a6c; }
    .st-frame.comparing .st-imgb { clip-path: inset(0 var(--cmp, 50%) 0 0); }
    .st-cmpdiv { position: absolute; top: 0; bottom: 64px; left: 50%; width: 28px; margin-left: -14px; z-index: 7; display: none; cursor: ew-resize; touch-action: none; }
    .st-frame.comparing .st-cmpdiv { display: block; }
    .st-cmpdiv::before { content: ''; position: absolute; top: 0; bottom: 0; left: 13px; width: 2px; background: #b39ae0; box-shadow: 0 0 6px rgba(0,0,0,.6); }
    .st-cmpdiv::after { content: '‹ ›'; position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); background: rgba(15,15,26,.9); border: 1px solid #b39ae0; color: #b39ae0; border-radius: 14px; padding: 4px 6px; font-size: 11px; line-height: 1; pointer-events: none; }
    .st-emptymsg { color: #6c6c8e; font-size: 13px; text-align: center; max-width: 420px; padding: 20px; }
    .st-canvasarea.has-image .st-emptymsg { display: none; }
    /* ---- candidate strip ---- */
    /* Candidates drawer (2026-12-17): the strip is a drawer — header
       (toggle + count, latest mini thumbs while collapsed, Save all)
       always shows; the slot row expands below it. Collapsed, the
       stage keeps the height empty slots used to eat. Same DOM in
       both mobile modes (canvas slim strip composes: collapsed =
       header only, expanded = the slim strip); drawer state is
       shared across modes and remembered in localStorage. */
    .st-strip { flex: 0 0 auto; padding: 6px 20px 8px; border-top: 1px solid #2a2a44; background: #12121f; }
    .st-strip.st-running .st-cands { opacity: .55; }
    .st-strip.st-cand-collapsed .st-cands,
    .st-strip.st-cand-collapsed .st-histstrip { display: none; }
    .st-strip:not(.st-cand-collapsed) .st-candminis,
    .st-strip.st-tab-history .st-candminis { display: none; }
    /* Candidates | History tabs (2026-12-18): one drawer, two bodies —
       current run vs previous renders (the stack). Swap, never stack. */
    .st-striptabs { display: inline-flex; flex: none; border: 1px solid #4a4a6c;
      border-radius: 8px; overflow: hidden; }
    .st-striptabs button { border: 0; border-radius: 0; background: transparent;
      min-height: 36px; padding: 4px 12px; font-size: 12px; color: #8a8aaa; }
    .st-striptabs button.on { background: #5b4a8a; color: #fff; }
    .st-strip.st-tab-history .st-cands { display: none; }
    .st-strip:not(.st-tab-history) .st-histstrip { display: none; }
    .st-histstrip { margin-top: 6px; }
    .st-histbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .st-histbar button { min-height: 44px; }
    .st-histthumbs { display: flex; gap: 10px; overflow-x: auto; padding: 6px 0 4px;
      min-height: 90px; align-items: center; }
    .st-histthumb { flex: 0 0 128px; border: 2px solid transparent; border-radius: 8px;
      overflow: hidden; position: relative; cursor: pointer; background: #161628;
      padding: 0; min-height: 44px !important; }
    .st-histthumb img { display: block; width: 100%; height: 86px; object-fit: cover; }
    .st-histthumb.cur { border-color: #b39ae0; }
    .st-histthumb .tag { position: absolute; top: 4px; left: 4px; font-size: 10px;
      background: rgba(15,15,26,.85); border-radius: 4px; padding: 1px 6px; color: #b39ae0; }
    .st-histthumb .gone { position: absolute; inset: auto 4px 4px 4px; font-size: 10px;
      background: rgba(58,26,26,.92); border-radius: 4px; padding: 2px 6px; color: #ffb3b3; }
    .st-histthumb:disabled { opacity: .55; cursor: default; }
    /* History stage takeover bar: cycle / base / set-working / Esc. */
    .st-histview { position: absolute; top: 8px; left: 50%; transform: translateX(-50%);
      z-index: 8; display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
      justify-content: center; max-width: calc(100% - 16px);
      background: rgba(15,15,26,.92); border: 1px solid #b39ae0; border-radius: 10px;
      padding: 6px; box-shadow: 0 6px 24px rgba(0,0,0,.55); }
    .st-histview[hidden] { display: none; }
    .st-histview button { min-height: 44px; min-width: 44px; }
    .st-histview .st-histlabel { font-size: 12px; color: #e0e0f0; padding: 0 4px; white-space: nowrap; }
    .st-striphead { display: flex; align-items: center; gap: 10px; flex-wrap: nowrap; min-width: 0; }
    .st-striphead h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: #8a8aaa; margin: 0; }
    .st-candtoggle { background: transparent; border: 0; padding: 4px 2px; min-height: 36px;
      font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: #8a8aaa;
      white-space: nowrap; flex: none; }
    .st-candtoggle:hover:not(:disabled) { background: transparent; color: #e0e0f0; }
    .st-candminis { display: flex; gap: 4px; min-width: 0; overflow: hidden; }
    .st-candmini { flex: 0 0 auto; width: 44px; height: 36px; padding: 0; min-height: 0 !important;
      border: 2px solid transparent; border-radius: 6px; overflow: hidden; background: #161628; }
    .st-candmini.sel { border-color: #b39ae0; }
    .st-candmini img { display: block; width: 100%; height: 100%; object-fit: cover; }
    .st-strip .st-cands { margin-top: 6px; }
    .st-striphead .note { font-size: 11px; color: #6c6c8e; }
    .st-striphead .note em { color: #b39ae0; font-style: normal; }
    /* Save-all candidates (2026-11-18): on-demand, same endpoint as the
       checkbox flow; right-aligned in the striphead. */
    .st-striphead .st-saveall { min-height: 36px; font-size: 12px; flex: none; }
    .st-loraui { display: flex; flex-direction: column; gap: 8px; }
    .st-loramult { display: flex; align-items: center; gap: 8px; margin: 6px 0; }
    .st-loramult label { font-size: 11px; color: #8a8aaa; white-space: nowrap; }
    .st-loramult input[type="range"] { flex: 1; min-width: 0; min-height: 40px; }
    .st-loramult input[type="number"] { width: 64px; background: #1d1d33; color: #e0e0f0;
      border: 1px solid #4a4a6c; border-radius: 4px; padding: 6px; font-size: 12px; min-height: 40px; }
    .st-loramult button { background: none; border: 1px solid #4a4a6c; color: #b39ae0; border-radius: 6px;
      font-size: 12px; min-width: 38px; min-height: 40px; cursor: pointer; }
    .st-loramult.on label { color: #e8b84d; }
    .st-lsec { border: 1px solid #2a2a44; border-radius: 8px; background: #12121f; overflow: hidden; }
    .st-lsec-h { display: flex; align-items: center; gap: 8px; padding: 9px 12px; cursor: pointer;
      font-size: 11px; letter-spacing: .1em; color: #8a8aaa; user-select: none; }
    .st-lsec-h .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
    .st-lsec-h .n { color: #e0e0f0; }
    .st-lsec-b { display: none; border-top: 1px solid #1c1c30; max-height: 40vh; overflow-y: auto; }
    .st-lsec.open .st-lsec-b { display: block; }
    .st-lrow { display: flex; align-items: center; gap: 8px; min-height: 44px; padding: 0 12px; border-bottom: 1px solid #1c1c30;
      /* Row weight is hold-and-drag (2026-11-16): touch-action pan-y lets
         the browser own vertical scrolling while horizontal drags reach
         the page; user-select off so a hold doesn't select text. */
      touch-action: pan-y; user-select: none; -webkit-user-select: none; }
    .st-lrow:last-child { border-bottom: 0; }
    /* Armed while a hold-and-drag tunes the weight — same treatment as
       the batch rocker's .armed. */
    .st-lrow.armed { border-color: #b39ae0; background: #1d1d33; }
    .st-lrow .rn { flex: 1; min-width: 0; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .st-lrow.parked .rn { color: #c9b97a; }
    /* S4 (2026-12-09): the row's secondary folder line — small, dimmed,
       never competes with the basename. */
    .st-lrow .rn .rdir { font-size: 10px; color: #6c6c8e; }
    .st-lrow .str { font-size: 11px; color: #b39ae0; background: #161628; border-radius: 4px; padding: 2px 6px; }
    .st-lrow button { background: none; border: 1px solid #4a4a6c; color: #8a8aaa; border-radius: 6px;
      font-size: 12px; min-width: 38px; min-height: 40px; cursor: pointer; }
    .st-lorahead { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    /* Link toggles (2026-12-27): small, beside the LoRA / Prompt
       headers; .on = Generate and Mask stay in sync. */
    .st-prompthead { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .st-root .st-linktoggle { background: none; border: 1px solid #4a4a6c; color: #8a8aaa;
      border-radius: 12px; font-size: 11px; padding: 2px 10px; min-height: 30px;
      cursor: pointer; white-space: nowrap; }
    .st-root .st-linktoggle.on { background: #b39ae033; color: #e6dbff; border-color: #b39ae0; }
    .st-lorahead button { background: none; border: 1px solid #4a4a6c; color: #b39ae0; border-radius: 6px;
      font-size: 12px; padding: 4px 10px; min-height: 30px; cursor: pointer; white-space: nowrap; }
    .st-lroots { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; }
    .st-lroots button { background: none; border: 1px solid #4a4a6c; color: #8a8aaa; border-radius: 14px;
      font-size: 11px; padding: 4px 10px; min-height: 30px; cursor: pointer; white-space: nowrap; }
    .st-lroots button.on { background: #b39ae033; color: #e6dbff; border-color: #b39ae0; }
    .st-lsubs { display: flex; gap: 6px; flex-wrap: wrap; }
    .st-lsubs button { background: none; border: 1px solid #4a4a6c; color: #8a8aaa; border-radius: 14px;
      font-size: 11px; padding: 4px 10px; min-height: 30px; cursor: pointer; }
    .st-lsubs button.on { background: #b39ae033; color: #e6dbff; border-color: #b39ae0; }
    .st-lmore { display: block; width: 100%; background: none; border: 0; color: #b39ae0;
      font-size: 12px; padding: 10px 12px; min-height: 44px; cursor: pointer; text-align: left; }
    .st-lq { width: 100%; box-sizing: border-box; background: #12121f; border: 1px solid #2a2a44; color: #e0e0f0;
      border-radius: 8px; padding: 9px 12px; font-size: 16px; }
    .st-lwarn { font-size: 11px; padding: 6px 10px; border-radius: 6px; }
    .st-lwarn.amber { color: #e8b84d; background: #2a2410; }
    .st-lwarn.red { color: #e05a5a; background: #2a1414; }
    .st-segrow { display: flex; align-items: center; gap: 8px; margin: 6px 0 10px; flex-wrap: wrap; }
    .st-seglab { font-size: 11px; color: #8a8aaa; letter-spacing: .08em; }
    .st-seg { display: inline-flex; border: 1px solid #4a4a6c; border-radius: 8px; overflow: hidden; }
    .st-seg button { border: 0; border-radius: 0; background: transparent; min-height: 40px; min-width: 48px;
      font-size: 12px; color: #8a8aaa; padding: 0 12px; }
    .st-seg button.on { background: #b39ae033; color: #e6dbff; }
    .st-seg button:disabled { opacity: .35; }
    .st-cands { display: flex; gap: 10px; overflow-x: auto; padding-bottom: 4px; min-height: 90px; align-items: center; }
    .st-cand { flex: 0 0 128px; border: 2px solid transparent; border-radius: 8px; overflow: hidden;
      position: relative; cursor: pointer; background: #161628; padding: 0; min-height: 0 !important; }
    .st-cand img { display: block; width: 100%; height: 86px; object-fit: cover; }
    .st-cand .tag { position: absolute; top: 4px; left: 4px; font-size: 10px; background: rgba(15,15,26,.85);
      border-radius: 4px; padding: 1px 6px; color: #b39ae0; }
    .st-cand.sel { border-color: #b39ae0; }
    .st-cand .pick { position: absolute; bottom: 4px; right: 4px; font-size: 10px; background: #5b4a8a;
      color: #fff; border-radius: 4px; padding: 2px 7px; opacity: 0; }
    .st-cand.sel .pick { opacity: 1; }
    .st-cand.empty { display: grid; place-items: center; height: 86px; color: #6c6c8e; font-size: 11px;
      border: 2px dashed #2a2a44; background: transparent; cursor: default; }
    .st-src{position:relative;flex:0 0 auto;display:grid;place-items:center;min-height:88px;min-width:88px;border:1px dashed #4a4a6c;border-radius:8px;color:#8a8aaa;font-size:12px;cursor:pointer;overflow:hidden}
    .st-src.has{border-style:solid}
    .st-src.has img{width:88px;height:88px;object-fit:cover;display:block}
    /* Source group (2026-11-18): pinned to the row's right edge; the
       promote control is a full-height button LEFT of the thumbnail —
       the overlaid 44px circle was too small to target. */
    .st-srcgroup{display:flex;gap:8px;align-items:stretch;margin-left:auto}
    .st-src-promote{min-width:60px;font-size:22px;background:#161628;border:1px solid #4a4a6c;border-radius:8px;color:#b39ae0}
    .st-src-up{position:absolute;top:2px;left:2px;width:44px;height:44px;display:grid;place-items:center;background:#161628cc;border-radius:50%;font-size:16px;color:#b39ae0}
    .st-src-x{position:absolute;top:2px;right:2px;width:44px;height:44px;display:grid;place-items:center;background:#161628cc;border-radius:50%;font-size:14px;color:#fff}
    /* Reference 2 slot (2026-12-03, caps refs >= 2): the source slot's box,
       with a caption strip naming it. */
    .st-srclab{position:absolute;left:0;right:0;bottom:0;padding:1px 2px;font-size:10px;line-height:14px;text-align:center;letter-spacing:.04em;text-transform:uppercase;background:rgba(15,15,26,.85);color:#b39ae0;pointer-events:none}
    /* ---- right rail ---- */
    .st-rail { flex: 0 0 330px; min-width: 0; overflow: hidden; background: #12121f; border-left: 1px solid #2a2a44; display: flex; flex-direction: column; min-height: 0; }
    .st-verbswitch { display: flex; margin: 12px; background: #161628; border: 1px solid #4a4a6c; border-radius: 8px; overflow: hidden; }
    .st-verbswitch button { flex: 1; border: 0; border-radius: 0; background: transparent; color: #8a8aaa; min-height: 44px; font-size: 13px; }
    .st-verbswitch button.on { background: #5b4a8a; color: #fff; }
    .st-railbody { flex: 1; overflow-y: auto; padding: 4px 16px 16px; min-height: 0;
      scroll-padding-top: 4px; }
    .st-verbpanel > label:first-child { margin-top: 2px; }
    .st-verbpanel[hidden] { display: none; }
    /* Range inputs fill the panel: the four sliders (Generate size /
    denoise, Mask brush / denoise) sat at the browser's intrinsic ~130px
    in a ~298px panel with nothing beside them. Labels are already
    display: block, so this resolves cleanly, including the label-wrapped
    Brush / Mask-denoise inputs. (LoRA inspector sliders live outside
    the verb panels and are untouched.) */
    .st-verbpanel input[type=range] { width: 100%; box-sizing: border-box; }
    .st-railactions { flex: 0 0 auto; padding: 12px 16px; border-top: 1px solid #2a2a44; background: #161628; }
    .st-railactions .row { display: flex; gap: 8px; }
    .st-railactions .row + .row { margin-top: 8px; }
    .st-railactions button { flex: 1; font-size: 12.5px; min-width: 0; }
    /* Save All toggle (2026-12-17): full-width switch directly under
       the save buttons — bordered pill, filled when on, state word
       on the right. No explainer text; the title carries the detail. */
    .st-saveall-toggle { display: flex; align-items: center; gap: 10px; margin-top: 8px;
      padding: 10px 12px; min-height: 44px; border: 1px solid #4a4a6c; border-radius: 8px;
      background: #1d1d33; color: #c8c8e8; font-size: 13px; cursor: pointer; user-select: none; }
    .st-saveall-toggle input { width: 20px; height: 20px; accent-color: #7a6aaa; flex: none; margin: 0; }
    .st-saveall-toggle .st-saveall-state { margin-left: auto; font-weight: 700; color: #6c6c8e; }
    .st-saveall-toggle:has(input:checked) { background: #3a2f5e; border-color: #7a6aaa; color: #fff; }
    .st-saveall-toggle:has(input:checked) .st-saveall-state { color: #8ad08a; }
    /* Queue mode (2026-12-17 header consolidation): finishes live
       in the header Save dropdown; the rail keeps only the chips
       glance, and the Save All toggle hides (inert — generate
       path). The normal header Save dropdown hides in queue mode. */
    .st-railactions.st-queue-mode > .st-saveall-toggle { display: none; }
    .st-root.st-queue-mode .st-savedrop { display: none; }
    .st-railactions .wt-queuesavepanel { margin-top: 8px; }
    .st-railactions .wt-queuesavepanel button { flex: none; }
    .st-row2 { display: flex; gap: 8px; }
    .st-row2 > * { flex: 1; min-width: 0; }
    .st-presetrow { display: flex; gap: 8px; align-items: stretch; }
    .st-presetrow select { flex: 1; min-width: 0; }
    .st-iconbtn { flex: 0 0 44px; width: 44px; min-height: 44px; font-size: 16px;
      display: inline-flex; align-items: center; justify-content: center; cursor: pointer; }
    .st-hintline { font-size: 11px; color: #6c6c8e; margin-top: 4px; }
    .st-hintline b { color: #b39ae0; font-weight: 600; }
    /* Motley random preview (2026-11-28): one brief line by default —
       hover reveals the full rolled prompt so the panel stays
       uncluttered. The title attribute carries the same text for
       touch/long-press and screen readers. */
    .st-motley-preview { font-size: 12px; color: #b39ae0; background: #161628;
      border: 1px solid #4a4a6c; border-radius: 6px; padding: 8px 10px; margin-top: 6px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: default; }
    .st-motley-preview:hover { white-space: normal; overflow: visible; }
    .st-chips { display: flex; gap: 6px; flex-wrap: wrap; }
    .st-chip { font-size: 11px; padding: 6px 9px; border-radius: 12px; border: 1px solid #4a4a6c;
      color: #8a8aaa; cursor: pointer; background: #161628; min-height: 32px; }
    .st-chip.on { background: #5b4a8a; border-color: #7a6aaa; color: #fff; }
    /* aspect chips: a little box drawn at the true ratio replaces the word */
    .st-chip .st-ar { display: inline-block; border: 1.5px solid currentColor; border-radius: 2px;
      margin-right: 5px; vertical-align: -2px; box-sizing: border-box; }
    /* ---- batch rocker (usability pass 2026-11-15: replaces the drag pips) ---- */
    .st-pips { display: flex; align-items: center; gap: 10px; border: 1px solid #4a4a6c; border-radius: 8px;
      background: #161628; padding: 8px 12px; min-height: 52px; touch-action: none; cursor: ns-resize;
      user-select: none; -webkit-user-select: none; }
    .st-pips .st-rock-val { font-size: 22px; color: #e0e0f0; line-height: 1; }
    .st-pips .st-rock-val b { font-weight: 600; }
    .st-pips .st-rock-of { font-size: 12px; color: #6c6c8e; }
    .st-pips .st-rock-hint { font-size: 11px; color: #6c6c8e; margin-left: auto; }
    .st-pips .st-rock-chevs { display: flex; flex-direction: column; line-height: 1.1; color: #8a8aaa; font-size: 11px; }
    .st-pips.armed { border-color: #b39ae0; background: #1d1d33; }
    .st-pips.armed .st-rock-hint { color: #b39ae0; }
    /* ---- provenance panel ---- */
    .st-provtable { width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 6px; }
    .st-provtable td { padding: 7px 6px; border-bottom: 1px solid #2a2a44; vertical-align: top; }
    .st-provtable td:first-child { color: #8a8aaa; font-size: 11px; text-transform: uppercase;
      letter-spacing: .05em; width: 38%; padding-top: 9px; }
    .st-provtable td b { color: #e0e0f0; font-weight: 500; }
    .st-provtable .mono { font-family: ui-monospace, monospace; color: #b39ae0; font-size: 12px; }
    .st-parentchain { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
    .st-parentchain .node { display: flex; align-items: center; gap: 8px; background: #161628;
      border: 1px solid #4a4a6c; border-radius: 6px; padding: 6px 10px; font-size: 12px; }
    .st-parentchain .node small { color: #6c6c8e; display: block; font-size: 10.5px; }
    .st-parentchain .arrow { text-align: center; color: #6c6c8e; font-size: 11px; line-height: 1; }
    .st-parentchain .node.cur { border-color: #b39ae0; }
    /* ---- fullscreen (immersive) mode ---- */
    .st-root.st-immersive { position: fixed; inset: 0; z-index: 90; background: #000; }
    .st-root.st-immersive .st-head,
    .st-root.st-immersive .st-rail,
    .st-root.st-immersive .st-strip { display: none; }
    .st-root.st-immersive .st-main { display: block; }
    .st-root.st-immersive .st-stagecol { height: 100%; }
    .st-root.st-immersive .st-canvasarea { padding: 0; height: 100%; }
    .st-root.st-immersive .st-frame { border: 0; border-radius: 0; box-shadow: none; background: #000;
      max-width: 100vw; max-height: 100vh; display: grid; place-items: center; }
    .st-root.st-immersive .st-frame img { max-width: 100vw; max-height: 100vh; width: auto; height: auto; }
    .st-root.st-immersive .st-frame .st-imgb img { width: 100%; height: 100%; }
    .st-edgetab { position: fixed; right: env(safe-area-inset-right, 0px); top: env(safe-area-inset-top, 0px); z-index: 96; display: none; background: #161628;
      border: 1px solid #4a4a6c; border-right: 0; border-radius: 10px 0 0 10px; color: #b39ae0;
      font-size: 12px; letter-spacing: .12em; padding: 10px 14px; min-height: 44px; min-width: 72px;
      box-shadow: 2px 2px 12px rgba(0,0,0,.5); }
    .st-root.st-immersive .st-edgetab { display: block; }
    .st-genfab { position: fixed; right: calc(24px + env(safe-area-inset-right, 0px)); bottom: calc(24px + env(safe-area-inset-bottom, 0px)); z-index: 96; width: 76px; height: 76px;
      border-radius: 50%; display: none; place-items: center; background: #5b4a8a; border: 2px solid #7a6aaa;
      color: #fff; box-shadow: 0 6px 24px rgba(0,0,0,.6); padding: 0; overflow: hidden; }
    .st-root.st-immersive .st-genfab { display: grid; }
    .st-genfab .ring { position: absolute; inset: 0; border-radius: 50%;
      background: conic-gradient(#b39ae0 var(--p, 0%), transparent 0); opacity: .9; }
    .st-genfab .inner { position: relative; width: 62px; height: 62px; border-radius: 50%; background: #5b4a8a;
      display: grid; place-items: center; font-size: 11.5px; line-height: 1.2; text-align: center; }
    .st-genfab.running .inner { background: #3a2a5a; }
    .st-bottomhandle { display: none; }
    /* NOTE: data-id selectors in this stylesheet are unquoted —
       the fake-DOM caps harness materializes elements from the
       first quoted data-id attribute in the panel HTML string, and
       a quoted CSS selector would shadow the real markup element
       (it broke the workflow select, 2026-12-17). Keep them bare. */
    /* Mobile two-mode bar (2026-12-17): phone-only chrome. Desktop
       never sees it; every mode rule lives in the 900px query below,
       keyed off .st-mode-canvas / .st-mode-controls on the root. */
    .st-modebar { display: none; }
    .st-root.st-immersive .st-modebar { display: none; }
    /* The candidates tab lives in the drawer header (S1, 2026-12-09) —
       the old fixed floating tab and its JS-follow behavior are gone. */
    /* Immersive prompt drawer (2026-11-18): the rail — and its prompt
       fields — is hidden in fullscreen, so the prompt lives in a
       bottom-left pop-out. Toggle and drawer exist only in immersive. */
    .st-promptfab { position: fixed; left: calc(24px + env(safe-area-inset-left, 0px)); bottom: calc(24px + env(safe-area-inset-bottom, 0px)); z-index: 96; display: none;
      background: rgba(22,22,40,.9); border: 1px solid #4a4a6c; border-radius: 12px; color: #b39ae0;
      font-size: 12.5px; padding: 10px 16px; min-height: 44px; box-shadow: 0 6px 24px rgba(0,0,0,.6); }
    .st-root.st-immersive .st-promptfab { display: block; }
    .st-promptdrawer { position: fixed; left: calc(12px + env(safe-area-inset-left, 0px)); bottom: calc(84px + env(safe-area-inset-bottom, 0px)); z-index: 95; width: min(320px, calc(100vw - 24px));
      max-height: 50vh; display: none; flex-direction: column; gap: 8px; background: rgba(18,18,31,.97);
      pointer-events: none;
      border: 1px solid #4a4a6c; border-radius: 10px; padding: 12px; box-shadow: 0 8px 40px rgba(0,0,0,.6); }
    .st-root.st-immersive .st-promptdrawer.open { display: flex; pointer-events: auto; }
    .st-promptdrawer textarea { width: 100%; box-sizing: border-box; min-height: 90px; resize: vertical; }
    .st-promptdrawer .st-pd-head { display: flex; align-items: center; justify-content: space-between; font-size: 12px; color: #8a8aaa; }
    .st-promptdrawer .st-pd-head button { min-height: 44px; min-width: 44px; }
    /* Candidates drawer (2026-12-09, S1 rework): the CANDIDATES button IS
       the drawer's header — it sits at the top of the drawer, in flow,
       and moves with it; it never floats over the candidate strip or the
       save actions. The body (candidates + save bar) expands below the
       header only while .open is set; closed, just the header shows. */
    .st-candoverlay { position: fixed; left: 0; right: 0; bottom: 0; z-index: 95; background: rgba(18,18,31,.97);
      border-top: 1px solid #4a4a6c; padding: 0 20px; display: none; }
    .st-root.st-immersive .st-candoverlay { display: block; }
    .st-candoverlay .ov-head { display: flex; align-items: center; gap: 12px; padding: 10px 0; }
    .st-candoverlay .ov-head .st-bottomhandle { position: static; transform: none; min-height: 44px;
      font-size: 11px; letter-spacing: .08em; padding: 6px 18px; background: #161628;
      border: 1px solid #4a4a6c; border-radius: 10px; color: #8a8aaa; flex: 0 0 auto; }
    .st-candoverlay .ov-head .note { font-size: 11px; color: #6c6c8e; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .st-candoverlay .ov-body { display: none; max-height: 45vh; overflow-y: auto; padding-bottom: 18px; }
    .st-candoverlay.open .ov-body { display: block; }
    .st-candoverlay .ov-actions { display: flex; gap: 8px; margin-top: 12px; }
    .st-candoverlay .ov-actions button { flex: 1; font-size: 12.5px; min-height: 44px; min-width: 0; }
    /* LoRA inspector overlay (2026-11-16): the same bottom-sheet pattern
       as the candidates overlay, taller — full filenames, full paths and
       big weight sliders, for complicated setups. */
    .st-loraoverlay { position: fixed; left: 0; right: 0; bottom: 0; z-index: 95; background: rgba(18,18,31,.97);
      border-top: 1px solid #4a4a6c; padding: 14px 20px 18px; transform: translateY(105%); transition: transform .25s ease;
      max-height: 75vh; display: flex; flex-direction: column; overflow: hidden;
      pointer-events: none; }
    .st-loraoverlay.open { transform: translateY(0); pointer-events: auto; }
    /* header + close stay pinned (2026-11-27); only the list scrolls, with
       the search/filter controls sticky at the top of it */
    .st-loraoverlay > .st-striphead { flex: 0 0 auto; }
    .st-loraoverlay [data-id=loraovbody] { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
    .st-lovctl { position: sticky; top: 0; z-index: 2; background: rgba(18,18,31,.98); padding: 8px 0 6px;
      display: flex; flex-direction: column; gap: 6px; }
    /* S7 (2026-12-09): compact sort select in the inspector header —
       inline with the title row, never expands the header stack.
       Specificity >= (0,2,1) per the input-width rule. */
    .st-root select.st-lovsort { width: auto; flex: 0 0 auto; font-size: 11px; padding: 4px 8px; min-height: 30px; border-radius: 6px; }
    .st-lovctl .st-chip { min-height: 30px; padding: 4px 9px; }
    .st-lovsec { font-size: 11px; letter-spacing: .1em; color: #8a8aaa; margin: 14px 0 2px; }
    .st-lovsec.act { color: #7ee0a0; } .st-lovsec.pau { color: #e8b84d; }
    .st-lovrow { padding: 10px 0; border-bottom: 1px solid #1c1c30; }
    .st-lovrow:last-child { border-bottom: 0; }
    .st-lovrow .fn { font-size: 13px; color: #e0e0f0; overflow-wrap: anywhere; }
    .st-lovrow .fp { font-size: 11px; color: #6c6c8e; font-family: ui-monospace, monospace; overflow-wrap: anywhere; }
    .st-lovrow .ctl { display: flex; align-items: center; gap: 10px; margin-top: 6px; }
    /* st-root input sets width:100% at (0,2,1) — these need equal-or-higher
       specificity or the numeric box fills the row and crushes the slider
       (bug found live 2026-12-09, both browsers). */
    .st-root input.st-lovslider { flex: 1 1 auto; width: 100%; min-width: 0; }
    .st-root input.st-lovnum { width: 64px; flex: 0 0 64px; padding: 3px 5px; font-size: 12px; }
    .st-lovticks { position: relative; height: 14px; margin-top: 2px; flex: 1; min-width: 0; }
    .st-lovticks span { position: absolute; transform: translateX(-50%); font-size: 10px; color: #6c6c8e; }
    .st-lovrow .str { font-size: 12px; color: #b39ae0; background: #161628; border-radius: 4px; padding: 2px 8px; min-width: 52px; text-align: center; }
    .st-lovrow button { background: none; border: 1px solid #4a4a6c; color: #8a8aaa; border-radius: 6px;
      font-size: 12px; min-width: 38px; min-height: 40px; cursor: pointer; }
    .st-toast { position: fixed; top: 18px; left: 50%; transform: translate(-50%, -140%); z-index: 99;
      background: rgba(22,22,40,.95); border: 1px solid #b39ae0; border-radius: 10px; padding: 10px 18px;
      font-size: 13px; color: #e0e0f0; display: flex; align-items: center; gap: 10px;
      box-shadow: 0 6px 24px rgba(0,0,0,.6); transition: transform .3s ease;
      pointer-events: none; }
    .st-toast.show { transform: translate(-50%, 0); }
    .st-toast .tick { width: 20px; height: 20px; border-radius: 50%; background: #7de08a; color: #0f0f1a;
      display: grid; place-items: center; font-size: 12px; font-weight: 700; }
    /* ---- iPad / mobile: two-mode Studio (2026-12-17) ----
       Phone Studio stops sharing the screen between image and menu
       (Alexander's call, superseding form-first rail stacking and
       rail-collapsing). Canvas mode (default) is the loop: verb tabs,
       workflow select, pinned Generate + compact save row, image
       full-bleed, slim candidate strip, prompt drawer over the top.
       Controls mode swaps the stage for the full menu, scrollable,
       save panel (incl. Save All) pinned under it. The toggle is the
       bottom mode bar, thumb-reachable in both modes. This is a
       class switch on the SAME mounted DOM — nothing moves, nothing
       remounts, so canvas/candidates/prompt/settings/queue/mask state
       survive the toggle untouched. Desktop (>900px) has no mode
       rules at all. */
    @media (max-width: 900px) {
      .st-main { flex-direction: column; }
      .st-rail { order: 1; border-left: 0; border-top: 0; border-bottom: 1px solid #2a2a44; }
      .st-stagecol { order: 2; min-height: 0; }
      .st-verbswitch { margin: 0; border-radius: 0;
        border-left: 0; border-right: 0; background: #12121f; }
      .st-root button { min-height: 44px; }
      .st-root input, .st-root select, .st-root textarea { font-size: 16px; }
      .st-provchip { max-width: 34vw; }
      /* Header tuck (2026-12-17): Paste/Copy/History/Pin/Fullscreen
         live in the ⋯ More; canvas chrome (cmpbar, clear, fit) stays.
         History also gets a mode-bar button in controls mode. */
      .st-head [data-id=history],
      .st-head [data-id=paste],
      .st-head [data-id=copy],
      .st-head [data-id=pinbase],
      .st-head [data-id=imm] { display: none; }
      .st-head .st-hmore { display: inline-flex; min-height: 44px; }
      /* Generate hitbox (2026-12-18): the floating genfab used to
         show in canvas mode too, fixed bottom:76px/right:12px at
         76px — squarely over the pinned rail-actions Generate
         (mode bar ~72px + rail padding puts its right end under
         the fab) and the strip's Save-all. Two Generate surfaces,
         one silently eating the other's right-hand clicks: the
         "weird hitbox". Canvas mode's pinned Generate IS the
         thumb Generate; the fab is immersive-only now. */
      .st-root.st-immersive .st-genfab { bottom: calc(24px + env(safe-area-inset-bottom, 0px)); }
      .st-root.st-mode-controls:not(.st-immersive) .st-genfab { display: none; }
      /* Queue compact on desktop, thumb-sized on phone: every
         banner/panel act and chip returns to ≥44px here. */
      .wt-queuesavepanel button,
      .wt-queuehead button,
      .st-pushbtn,
      .st-savedrop > button { min-height: 44px; }
      /* Header row wraps on phone rather than crushing targets;
         minis yield first. */
      .st-striphead { flex-wrap: wrap; }
      .st-candminis { display: none; }
      .wt-queuehead { flex-basis: 100%; order: 5; }
      /* ---- mode bar: the toggle, both modes, thumb-reachable ---- */
      .st-modebar { display: flex; gap: 8px; flex: 0 0 auto; align-items: stretch;
        padding: 8px 12px calc(8px + env(safe-area-inset-bottom, 0px));
        background: #12121f; border-top: 1px solid #2a2a44; }
      .st-modebar button { min-height: 48px; font-size: 14px; }
      .st-modebar [data-id=mode-toggle] { flex: 1; font-weight: 600; }
      .st-modebar [data-id=mode-prompt],
      .st-modebar [data-id=mode-history] { flex: 0 0 auto; }
      /* Prompt summon belongs to canvas; History to controls. */
      .st-root.st-mode-controls [data-id=mode-prompt] { display: none; }
      .st-root.st-mode-canvas [data-id=mode-history] { display: none; }
      /* ---- canvas mode: image first, rail on a budget ----
         Phone screenshot 2026-12-17: rail above stage with no height
         budget buried the image below the fold. Canvas mode now
         budgets the column: slim header, stage
         (flex, min-height 0 — the image shrinks to fit, never
         scrolls), candidates drawer header, compact rail capped
         at 44dvh with its body scrolling internally, mode bar
         pinned. Root height is the shell's flex column (tab bar +
         module host + jobbar, body overflow hidden), so canvas
         mode cannot scroll the page. */
      .st-root.st-mode-canvas { overflow: hidden; }
      .st-root.st-mode-canvas .st-head { padding: 4px 10px; gap: 8px; flex-wrap: nowrap; }
      .st-root.st-mode-canvas .st-head h1 { display: none; }
      .st-root.st-mode-canvas .st-cmpbar button { min-height: 40px; padding: 4px 10px; }
      .st-root.st-mode-canvas .st-main { min-height: 0; overflow: hidden; }
      .st-root.st-mode-canvas .st-stagecol { order: 1; flex: 1 1 auto; min-height: 0; }
      .st-root.st-mode-canvas .st-rail { order: 2; flex: 0 1 auto; max-height: 44dvh;
        border-top: 1px solid #2a2a44; border-bottom: 0; }
      .st-root.st-mode-canvas .st-canvasarea { padding: 8px; min-height: 0; }
      .st-root.st-mode-canvas .st-frame { max-width: 100%; max-height: 100%; }
      .st-root.st-mode-canvas .st-frame img { max-height: 100%; object-fit: contain; }
      .st-root.st-mode-canvas .st-strip { flex: 0 0 auto; }
      .st-root.st-mode-canvas .st-railbody { padding: 0 12px; flex: 1 1 auto;
        min-height: 0; overflow-y: auto; }
      .st-root.st-mode-canvas .st-railactions { flex: 0 1 auto; overflow-y: auto; }
      .st-root.st-mode-canvas .st-modebar { position: sticky; bottom: 0; z-index: 5; }
      /* ---- controls mode: full menu, stage out of the way ---- */
      /* Header consolidation: the candidates header (Save ▾, ⬇,
         queue info) must stay reachable in controls too — stage
         column shrinks to the header row only, canvas + slots hide. */
      .st-root.st-mode-controls:not(.st-immersive) .st-stagecol {
        display: flex; flex: 0 0 auto; order: 2; }
      .st-root.st-mode-controls:not(.st-immersive) .st-canvasarea,
      .st-root.st-mode-controls:not(.st-immersive) .st-cands { display: none; }
      /* History tab composes in controls: the drawer body shows under
         the header (capped, scrolls) — mode-bar History lands here. */
      .st-root.st-mode-controls:not(.st-immersive) .st-strip.st-tab-history:not(.st-cand-collapsed) .st-histstrip {
        display: block; max-height: 38dvh; overflow-y: auto; }
      .st-striptabs button { min-height: 44px; }
      .st-root.st-mode-canvas .st-histthumbs { min-height: 64px; padding-right: 88px; }
      .st-root.st-mode-canvas .st-histthumb { flex-basis: 84px; }
      .st-root.st-mode-canvas .st-histthumb img { height: 52px; }
      .st-root.st-mode-controls .st-rail { flex: 1; min-height: 0; max-height: none; }
      .st-root.st-mode-controls .st-railbody { flex: 1; overflow-y: auto;
        padding: 0 16px 16px; min-height: 0; }
      /* ---- canvas contents (block 2): the loop, nothing else ----
         Generate verb in canvas shows only the input select row:
         Workflow label + select, the model/mode segment when the
         workflow has one, and the prompt-source segment. Prompt text
         lives in the drawer; size/seed/denoise/batch/presets/LoRAs/
         composition are controls-mode menu. Children are hidden, not
         moved — every handler stays wired. */
      .st-root.st-mode-canvas [data-panel="generate"] > * { display: none; }
      /* Compact inline rows under the stage: workflow + segments
         share wrapped rows instead of four stacked 44px rows.
         The Workflow label drops (select names itself); targets
         stay ≥40px. */
      .st-root.st-mode-canvas [data-panel="generate"]:not([hidden]) {
        display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 6px 0; }
      .st-root.st-mode-canvas [data-panel="generate"] > label:first-child { display: none; }
      .st-root.st-mode-canvas [data-panel="generate"] > select[data-id=wf] {
        display: block; min-height: 40px; flex: 1 1 150px; width: auto; }
      .st-root.st-mode-canvas [data-panel="generate"] > [data-id=segrow]:not([hidden]),
      .st-root.st-mode-canvas [data-panel="generate"] > [data-id=promptmode-row] {
        display: flex; margin: 0; flex: 0 1 auto; }
      .st-root.st-mode-canvas .st-seg button { min-height: 40px; }
      /* Save lives in the candidates header dropdown (queue
         finishes there too); the Save All toggle stays in
         controls. Generate is in the rail actions directly under
         the verb tabs — pinned in flow, never scrolled away. */
      .st-root.st-mode-canvas .st-railactions { padding: 8px 12px; }
      .st-root.st-mode-canvas .st-saveall-toggle { display: none; }
      /* Slim candidate strip under the image: tap previews only, ⬇
         promotes (standing rule, handler untouched). Right padding
         keeps the source group clear of the floating Generate. */
      .st-root.st-mode-canvas .st-strip { padding: 4px 12px 6px; }
      .st-root.st-mode-canvas .st-candtoggle,
      .st-root.st-mode-canvas .st-saveall { min-height: 44px; }
      .st-root.st-mode-canvas .st-candmini { width: 40px; height: 36px; }
      .st-root.st-mode-canvas .st-cands { min-height: 64px; padding-right: 88px; }
      .st-root.st-mode-canvas .st-cand { flex-basis: 84px; }
      .st-root.st-mode-canvas .st-cand img { height: 52px; }
      .st-root.st-mode-canvas .st-cand.empty { height: 52px; }
      .st-root.st-mode-canvas .st-src { min-height: 64px; min-width: 64px; }
      .st-root.st-mode-canvas .st-src.has img { width: 64px; height: 64px; }
      /* Prompt drawer in canvas: the immersive drawer, summoned from
         the mode bar instead of the floating fab. Fixed overlay —
         opening it never resizes or shifts the image; it slides up
         over the strip and dismisses back down. Same two-way sync
         with the active verb's prompt field. */
      .st-root.st-mode-canvas:not(.st-immersive) .st-promptdrawer {
        display: flex; left: 12px; right: 12px; width: auto;
        bottom: calc(72px + env(safe-area-inset-bottom, 0px));
        visibility: hidden; transform: translateY(calc(100% + 84px));
        transition: transform .25s ease, visibility .25s; }
      .st-root.st-mode-canvas:not(.st-immersive) .st-promptdrawer.open {
        visibility: visible; transform: translateY(0); pointer-events: auto; }
      /* ---- controls contents (block 3): the menu proper ----
         Everything the rail holds is here and reachable: workflow,
         prompt (+ motley), aspect/size, seed, denoise, scale, batch,
         presets, LoRAs + overall multiplier, composition; the full
         Mask settings; Provenance. The rail body scrolls as one
         column — LoRA sections uncap their inner 40vh scroll so
         there is no nested-scroll trap — and the rail actions
         (Generate, chips glance, Save All toggle)
         stay pinned under it. History is the mode-bar button. */
      .st-root.st-mode-controls .st-lsec-b { max-height: none; overflow-y: visible; }
      .st-root.st-mode-controls .st-railactions {
        padding: 12px 16px calc(12px + env(safe-area-inset-bottom, 0px)); }
      .st-root.st-mode-controls .st-verbpanel input[type=range] { min-height: 44px; }
      /* ---- Mask + Provenance in canvas (block 4) ----
         Masking happens on the canvas, so canvas mode keeps the
         minimal brush kit: Paint/Erase, brush size, Clear/Undo/
         Hide, reuse-last. Model, denoise and seed are controls;
         the mask prompt rides the prompt drawer (it mirrors the
         active verb's field). Run mask edit is the pinned rail
         action, relabelled by verb as before. */
      .st-root.st-mode-canvas .st-sharedlp { display: none; }
      .st-root.st-mode-canvas [data-panel="mask"] > * { display: none; }
      .st-root.st-mode-canvas [data-panel="mask"] > [data-id=mask] { display: block; }
      .st-root.st-mode-canvas [data-id=mask] label { margin-top: 8px; }
      .st-root.st-mode-canvas [data-id=brush] { min-height: 44px; }
      /* Provenance in canvas: the full panel, scroll-capped so the
         image keeps the rest of the screen; in controls it scrolls
         with the menu. Verb tabs stay visible in both modes — they
         are navigation, not controls. */
      .st-root.st-mode-canvas .st-railbody:has([data-panel="provenance"]:not([hidden])) {
        padding-bottom: 12px; }
    }
  </style>
  <div class="st-root st-mode-canvas">
    <header class="st-head">
      <h1>Studio</h1>
      <span class="st-provchip" title="Current image — filename and resolution live here, nowhere else" data-id="chip" hidden>
        <span class="dot">📌</span>
        <b data-id="chip-name">—</b><span class="st-chipres" data-id="chip-res"></span>
      </span>
      <span class="spacer"></span>
      <!-- Compare rework (2026-12-09): the bar is a reference SELECTOR
           (Result | Input | Pinned) plus a separate Split toggle. The
           selector chooses what the canvas shows as the reference view;
           Split compares Result against it. No hidden bar, no
           auto-compare: select + toggle are the whole state machine. -->
      <div class="st-cmpbar" data-id="cmpbar">
        <button class="on" data-ref="result" title="Show the current render">Result</button>
        <button data-ref="input" title="Show the working image (the pre-generation source)">Input</button>
        <button data-ref="pinned" hidden title="Show the pinned baseline">Pinned</button>
        <button data-split title="Split the view: Result vs the selected reference">⇔ Split</button>
      </div>
      <!-- Pin Current (2026-12-09, S6): pins the viewed render as the
           Before-side baseline. Persists per workflow family in
           localStorage; the button toggles to Unpin. -->
      <button data-id="pinbase" title="Pin the current image as the Before baseline for this workflow" hidden>📌 Pin</button>
      <button data-id="history" title="Generation history — view, re-base, or step back through the stack">🕘 History</button>
      <button data-id="paste" title="Paste an image from the clipboard as the working image">📋 Paste</button>
      <button data-id="workflow-save" title="Save the canvas image + its embedded Comfy workflow to the Workflow tab">🧩 Workflow</button>
      <button data-id="separate-figure" title="Separate the figure from the canvas image into a Puppet Theater project (figure layer + original background)">✂ Separate</button>
      <button data-id="copy" title="Copy the working image to the clipboard (downloads if clipboard is unavailable)">⧉ Copy</button>
      <button class="st-clear" data-id="clear" title="Clear working image" hidden>✕ clear</button>
      <button data-id="fit" title="Reset zoom to fit" hidden>⤢ Fit</button>
      <button data-id="imm" title="Hide chrome; image fills screen">⛶ Fullscreen</button>
    </header>
    <div data-id="session-banner"></div>

    <div class="st-main">
      <section class="st-stagecol">
        <div class="st-canvasarea" data-id="canvasarea">
          <div class="st-emptymsg">No working image yet.<br>
            Set one from the Gallery (📌 Set as working image), the Ladder verb, or a candidate below.</div>
          <div class="st-frame" data-id="frame" hidden>
            <img data-id="img-a" alt="working image">
            <span class="st-imgb" data-id="wrap-b"><img data-id="img-b" alt="current render"></span>
            <canvas class="st-maskview" data-id="maskview" hidden></canvas>
            <canvas class="st-maskview" data-id="revealview" hidden></canvas>
            <div class="st-cmpdiv" data-id="cmpdiv" title="Drag to compare"></div>
          </div>
        </div>
        <div class="st-histview" data-id="hist-view" hidden role="toolbar" aria-label="History viewing">
          <button data-id="hist-prev" title="Previous history entry" aria-label="Previous history entry">‹</button>
          <span class="st-histlabel" data-id="hist-label">History</span>
          <button data-id="hist-next" title="Next history entry" aria-label="Next history entry">›</button>
          <button data-id="hist-base" title="Make this entry the next run's source">Make base</button>
          <button data-id="hist-set" title="Set this entry as the working image">⬇ Set as working image</button>
          <button data-id="hist-close" title="Back (Esc)" aria-label="Back from history viewing">✕</button>
        </div>
        <div class="st-strip" data-id="strip">
          <div class="st-striphead">
            <button data-id="cand-toggle" class="st-candtoggle" aria-expanded="false"
              aria-controls="st-cands" title="Show/hide the Candidates / History drawer">Candidates · 0 ▸</button>
            <span class="st-striptabs" role="tablist" aria-label="Candidates or History">
              <button data-strip-tab="candidates" role="tab" aria-selected="true" class="on">Candidates</button>
              <button data-strip-tab="history" role="tab" aria-selected="false">History</button>
            </span>
            <span class="st-candminis" data-id="cand-minis"></span>
            <span data-id="queue-head"></span>
            <span class="st-headspacer"></span>
            <button data-id="push-canvas" class="st-pushbtn" disabled
              title="Push the viewed candidate to the working image"
              aria-label="Push viewed candidate to working image">⬇</button>
            <span class="st-savedrop" data-id="save-drop">
              <button data-id="save-toggle" class="primary" aria-haspopup="menu"
                aria-expanded="false" title="Save the canvas">Save ▾</button>
              <span class="st-savemenu st-savebar" data-id="save-menu" role="menu">
                <button data-save="over" role="menuitem" title="Save over the original file">Save over</button>
                <button data-save="new" role="menuitem" title="Save as a new file">Save new</button>
                <button data-save="library" role="menuitem" title="Save to Library">📚 Library</button>
              </span>
            </span>
            <button data-id="saveall" class="st-saveall" title="Save all candidates to the gallery">⬇ Save all</button>
          </div>
          <div class="st-cands" data-id="cands" id="st-cands" aria-label="Candidate outputs of this generation run"></div>
          <div class="st-histstrip" data-id="hist-strip" aria-label="Generation history — previous renders"></div>
        </div>
      </section>

      <aside class="st-rail">
        <div class="st-verbswitch" role="tablist" aria-label="Studio rail tabs">
          <button class="on" data-verb="generate" role="tab" aria-selected="true">⚡ Generate</button>
          <button data-verb="mask" role="tab" aria-selected="false">🎭 Mask</button>
          <button data-verb="provenance" role="tab" aria-selected="false">🧬 Provenance</button>
        </div>

        <div class="st-railbody">
          <!-- GENERATE -->
          <div class="st-verbpanel" data-panel="generate">
            <label>Workflow</label><select data-id="wf"></select>
            <div class="st-segrow" data-id="segrow" hidden>
              <span class="st-seglab" data-id="seg-model-lab">Model</span>
              <span class="st-seg" data-id="seg-model">
                <button type="button" data-m="9b">9B</button>
                <button type="button" data-m="4b">4B</button>
              </span>
              <span class="st-seglab">Mode</span>
              <span class="st-seg" data-id="seg-edit">
                <button type="button" data-e="0">Generate</button>
                <button type="button" data-e="1">Edit</button>
              </span>
            </div>
            <div class="st-segrow" data-id="promptmode-row" style="margin:2px 0 0">
              <span class="st-seglab">Prompt</span>
              <span class="st-seg" data-id="promptmode" role="tablist" aria-label="Prompt source">
                <button type="button" data-pm="prompt" class="on">Prompt</button>
                <button type="button" data-pm="random">🎲 Random</button>
              </span>
            </div>
            <div data-id="prompt-wrap">
              <div class="st-prompthead"><label>Prompt</label><button type="button" class="st-linktoggle" data-id="link-prompt" aria-pressed="false" title="Link prompt between Generate and Mask — when on, switching modes copies the prompt across. Default off: separate prompts.">🔗 Link</button></div>
              <textarea data-id="prompt" rows="6" placeholder="describe the image…"></textarea>
            </div>
            <details data-id="vlquery-wrap" class="st-vlquery">
              <summary>Reference query — override</summary>
              <label for="vlquery">VL query (default: neutral description)</label>
              <textarea data-id="vlquery" rows="2" placeholder="leave empty for the neutral describe-instruction"></textarea>
            </details>
            <div data-id="motley-wrap" hidden>
              <label>Motley cast — random context</label>
              <div class="st-row2">
                <div><label>Mode</label>
                  <select data-id="motley-mode">
                    <option value="serious">Serious</option>
                    <option value="satire">Satire</option>
                    <option value="babe">Babe</option>
                    <option value="random">🎲 Random</option>
                  </select>
                </div>
                <div><label>Genre</label>
                  <select data-id="motley-genre"></select>
                </div>
              </div>
              <div class="st-row2">
                <div><label>Cast size</label>
                  <input type="number" data-id="motley-count" min="1" max="8" value="5" aria-label="Cast size, 1 to 8">
                </div>
                <div><label>Seed</label>
                  <input type="number" data-id="motley-seed" placeholder="random" aria-label="Motley seed">
                </div>
                <div style="display:flex;align-items:end">
                  <button data-id="motley-reroll" title="Roll a new cast with a fresh seed">🎲 Reroll</button>
                </div>
              </div>
              <div class="st-motley-preview" data-id="motley-preview" title=""></div>
            </div>
            <div class="st-row2">
              <div><label>Aspect</label>
                <div class="st-chips" data-id="aspects">
                  <button class="st-chip on" data-a="landscape" title="Landscape 16:9"><i class="st-ar" style="width:16px;height:9px"></i>16:9</button>
                  <button class="st-chip" data-a="4:3" title="Landscape 4:3"><i class="st-ar" style="width:14px;height:10.5px"></i>4:3</button>
                  <button class="st-chip" data-a="square" title="Square 1:1"><i class="st-ar" style="width:12px;height:12px"></i>1:1</button>
                  <button class="st-chip" data-a="3:4" title="Portrait 3:4"><i class="st-ar" style="width:10.5px;height:14px"></i>3:4</button>
                  <button class="st-chip" data-a="portrait" title="Portrait 9:16"><i class="st-ar" style="width:9px;height:16px"></i>9:16</button>
                </div>
                <label>Size <span data-id="sizeval">1024×576</span></label>
                <input type="range" data-id="size" min="0" max="3" step="1" value="1" aria-label="Output size step">
              </div>
            </div>
            <div class="st-row2">
              <div><label>Seed</label><input type="number" data-id="seed" placeholder="random"></div>
              <div style="display:flex;align-items:end;gap:6px;flex-wrap:wrap;min-width:0">
                <label style="margin:0 0 8px"><input type="checkbox" data-id="lock" style="width:auto"> 🔒 lock</label>
                <button data-id="dice" title="Random seed">🎲</button>
              </div>
            </div>
            <label>Denoise <span data-id="dval">1.00</span></label>
            <input type="range" data-id="denoise" min="0.1" max="1" step="0.05" value="1" aria-label="Denoise">
            <span class="st-hintline">&lt;1 uses the working image as the img2img input</span>
            <div class="st-segrow" data-id="scalerow" hidden
              title="Rescale: the output takes the fitted size of Reference 1. Resize: the size picker sets the output size (img2img — denoise below 1 — always rescales).">
              <span class="st-seglab">Scale</span>
              <span class="st-seg" data-id="seg-scale" role="group" aria-label="Scale">
                <button type="button" data-s="rescale" class="on">Rescale</button>
                <button type="button" data-s="resize">Resize</button>
              </span>
            </div>
            <label style="margin-top:14px">Batch count</label>
            <div class="st-pips" data-id="pips" role="slider" aria-label="Batch count 1 to 4"
              aria-valuemin="1" aria-valuemax="${BATCH_MAX}" aria-valuenow="1" tabindex="0"
              title="Hold 1 second, then drag up or down">
              <span class="st-rock-val"><b data-id="batchval">1</b><span class="st-rock-of"> / 4</span></span>
              <span class="st-rock-chevs" aria-hidden="true"><span>▲</span><span>▼</span></span>
              <span class="st-rock-hint">hold 1s, drag ↕</span>
            </div>
            <label style="margin-top:14px">Composition</label>
            <button data-id="reuse" style="width:100%" title="Apply the working image's generation settings to this form">↺ Load settings from working image</button>
            <button data-id="restorepin" style="width:100%" title="Apply the pinned baseline image's generation settings to this form" hidden>Restore Settings from Pinned</button>
          </div>

          <div class="st-sharedlp" data-id="shared-lp">
            <!-- Presets ABOVE the LoRAs section (2026-12-09, S3 reorder).
                 Shared Generate/Mask component (2026-12-18): ONE block,
                 shown for both verbs; presets switch namespace by verb.
                 LoRA stacks are PER-VERB since 2026-12-27 (was one
                 shared stack); the 🔗 Link toggle syncs them. -->
            <label data-id="preset-label">Presets</label>
            <div class="st-presetrow">
              <select data-id="preset-pick"><option value="">Presets…</option></select>
              <button class="st-iconbtn" data-id="preset-save" title="Save preset — save current form as a preset" aria-label="Save preset">💾</button>
              <button class="st-iconbtn" data-id="preset-refresh" title="Refresh presets — reload the preset list" aria-label="Refresh presets">⟳</button>
              <button class="st-iconbtn" data-id="preset-del" title="Delete preset — delete the selected preset" aria-label="Delete preset">🗑</button>
            </div>
            <div class="st-lorahead"><label>LoRAs <span data-id="lcount"></span></label><span><button type="button" class="st-linktoggle" data-id="link-loras" aria-pressed="false" title="Link LoRA stack between Generate and Mask — when on, switching modes copies pins, paused tray and overall multiplier across. Default off: separate stacks.">🔗 Link</button> <button data-id="lorapop" title="Open the LoRA inspector — full names, paths and big sliders">⤢ Inspect</button></span></div>
            <div class="st-loramult" data-id="loramultrow">
              <label for="st-loramult" title="Overall LoRA strength multiplier — scales every listed strength together, ratios preserved. 1 = normal, 0.5 = half, 2 = double. Listed values are untouched.">Overall ×</label>
              <input type="range" id="st-loramult" data-id="loramult" min="0" max="2" step="0.05" value="1" aria-label="Overall LoRA strength multiplier">
              <input type="number" data-id="loramultnum" min="0" max="2" step="0.05" value="1" aria-label="Overall LoRA strength multiplier value">
              <button data-id="loramultreset" title="Reset overall multiplier to 1.0 (normal)">↺</button>
            </div>
            <div class="st-loraui" data-id="loraui"></div>
            <span class="st-hintline">LoRA stacks are per-verb; 🔗 Link keeps Generate and Mask in sync. Presets are per-verb.</span>
          </div>

          <!-- MASK -->
          <div class="st-verbpanel" data-panel="mask" hidden>
            <label>Model</label>
            <select data-id="mmodel"><option value="">loading…</option></select>
            <div class="st-mask" data-id="mask">
              <label>Mask — paint on the canvas</label>
              <div class="st-row2 st-maskmode" role="tablist" aria-label="Mask panel mode">
                <button data-id="mask-panel-paint" class="on" aria-pressed="true">🎭 Paint mask</button>
                <button data-id="mask-panel-reveal" aria-pressed="false" title="Paint over the latest result to reveal the pre-run original; commit flattens the mix into that result">↩ Reveal original</button>
              </div>
              <div class="st-row2 st-brushtoggle">
                <button data-id="mask-paint">🖌 Paint</button>
                <button data-id="mask-erase">🧽 Erase</button>
              </div>
              <label>Brush <input type="range" data-id="brush" min="4" max="120" value="40"></label>
              <div data-id="mask-paint-tools">
                <div class="st-row2">
                  <button data-id="mask-clear">Clear</button>
                  <button data-id="mask-undo" disabled>↩ Undo</button>
                  <button data-id="mask-hide" aria-pressed="false">👁 Hide mask</button>
                </div>
                <div class="st-row2">
                  <button data-id="mask-last" disabled title="No previous mask yet">↺ Reuse last mask</button>
                </div>
                <span class="st-hintline">White = regenerate; everything else stays pixel-exact.</span>
              </div>
              <div data-id="reveal-tools" hidden>
                <label>Feather <span data-id="reveal-feather-val">12px</span>
                  <input type="range" data-id="reveal-feather" min="0" max="64" step="1" value="12" aria-label="Reveal feather in pixels"></label>
                <label>Opacity <span data-id="reveal-opacity-val">100%</span>
                  <input type="range" data-id="reveal-opacity" min="0" max="100" step="1" value="100" aria-label="Reveal opacity percent"></label>
                <div class="st-row2">
                  <button data-id="reveal-undo" disabled>↩ Undo</button>
                  <button data-id="reveal-discard" disabled title="Abandon the reveal painting; the result stays untouched">Discard</button>
                  <button data-id="reveal-commit" class="primary" disabled title="Flatten the painted mix into this result — same candidate, no new History entry">✓ Commit</button>
                </div>
                <span class="st-hintline" data-id="reveal-status"></span>
              </div>
            </div>
            <div class="st-prompthead"><label>Prompt</label><button type="button" class="st-linktoggle" data-id="link-prompt-mask" aria-pressed="false" title="Link prompt between Generate and Mask — when on, switching modes copies the prompt across. Default off: separate prompts.">🔗 Link</button></div>
            <textarea data-id="mprompt" rows="6" placeholder="prompt for the masked region…"></textarea>
            <label>Denoise
              <input type="range" data-id="mdenoise" min="0.2" max="0.8" step="0.05" value="0.45">
              <span data-id="mdenoise-val">0.45</span></label>
            <div class="st-row2">
              <div><label>Seed</label><input type="number" data-id="mseed" value="0"></div>
              <div style="display:flex;align-items:end;flex-wrap:wrap;min-width:0"><label style="margin:0 0 8px"><input type="checkbox" data-id="mrandom" checked style="width:auto"> random</label></div>
            </div>
            <div style="display:flex;align-items:end;flex-wrap:wrap;min-width:0"><label style="margin:0 0 8px" title="FaceCycle Detail Crop: run the engine on a mask-focused crop enlarged 1.5× (clamped to 2048 long side) — more detail inside the mask; result composites back at the exact spot. Off = native resolution."><input type="checkbox" data-id="mdetail" checked style="width:auto"> Detail crop</label></div>
            <span class="st-hintline">⬇ beside the source thumbnail promotes a result to the next mask edit's source.</span>
            <span class="st-hintline" data-id="mstatus"></span>
          </div>

          <!-- PROVENANCE -->
          <div class="st-verbpanel" data-panel="provenance" hidden>
            <label style="margin-top:2px">Working image</label>
            <div data-id="provtable"><span class="st-hintline">no working image</span></div>
            <label style="margin-top:14px">Parent chain</label>
            <div class="st-parentchain" data-id="parentchain"><span class="st-hintline">no working image</span></div>
          </div>
        </div>

        <div class="st-railactions">
          <div class="row"><button class="primary" data-id="runbtn">⚡ Generate · batch 1</button></div>
          <div data-id="queue-savepanel"></div>
          <label class="st-saveall-toggle" title="When on, finished outputs are copied into the Gallery bank automatically (Gallery, not Library). Default off."><input type="checkbox" data-id="save-all"> Save all outputs to Gallery <span class="st-saveall-state" data-id="save-all-state">OFF</span></label>
        </div>
      </aside>
    </div>

    <!-- Mobile two-mode bar (2026-12-17): rendered always, shown only
         ≤900px. Prompt summons the drawer in canvas mode; History opens
         the history overlay in controls mode; the toggle swaps modes.
         All three dispatch to the existing mounted controls. -->
    <div class="st-modebar">
      <button data-id="mode-prompt" title="Edit the prompt in a drawer over the canvas">✎ Prompt</button>
      <button data-id="mode-history" title="Generation history — view, re-base, or step back through the stack">🕘 History</button>
      <button data-id="mode-toggle" aria-pressed="false" title="Show the full controls menu">🎛 Controls</button>
    </div>

    <!-- fullscreen chrome (touch-first: no hover/keyboard dependencies) -->
    <button class="st-edgetab" data-id="edgetab">RAIL ▸</button>
    <button class="st-genfab" data-id="genfab" aria-label="Generate">
      <span class="ring" data-id="fabring"></span><span class="inner" data-id="fabinner">⚡<br>Gen</span>
    </button>
    <button class="st-promptfab" data-id="promptfab" title="Edit the prompt in fullscreen">✎ Prompt</button>
    <div class="st-promptdrawer" data-id="promptdrawer">
      <div class="st-pd-head"><span>Prompt</span><button data-id="promptdrawer-close" title="Close prompt drawer">✕</button></div>
      <textarea data-id="promptdrawer-text" rows="4" placeholder="describe the image…"></textarea>
    </div>
    <div class="st-candoverlay" data-id="candoverlay">
      <div class="ov-head">
        <button class="st-bottomhandle" data-id="bottomhandle">CANDIDATES ▴</button>
      </div>
      <div class="ov-body">
        <div class="st-cands" data-id="ovcands"></div>
        <div class="ov-actions st-savebar">
          <button data-save="over" title="Save over the original file">Save over</button>
          <button data-save="new" title="Save as a new file">Save new</button>
          <button data-save="library" title="Save to Library">📚 Library</button>
        </div>
      </div>
    </div>
    <div class="st-loraoverlay" data-id="loraoverlay">
      <div class="st-striphead">
        <h2>LoRA inspector</h2>
        <!-- S7 (2026-12-09): header sort control. Date was removed —
             the listing carries no mtimes (DrvFs stat tax) and a sort
             that silently isn't date is worse than none; a real date
             sort needs cached mtimes (todo). -->
        <select class="st-lovsort" data-id="lovsort" aria-label="Sort order">
          <option value="name">Sort: Name</option>
        </select>
        <button class="ee-btn" data-id="loraclose">✕ Close</button>
      </div>
      <div data-id="loraovbody"></div>
    </div>
    <div class="st-toast" data-id="toast"><span class="tick">✓</span><span data-id="toasttext"></span></div>
  </div>`;
}

export function mountStudio(panel, jobbar) {
  panel.innerHTML = panelHTML();
  const root = panel.querySelector('.st-root');
  const $ = id => panel.querySelector(`[data-id="${id}"]`);
  const el = Object.fromEntries(['chip', 'chip-name', 'chip-res', 'clear', 'fit', 'imm',
    'history', 'paste', 'copy', 'workflow-save', 'separate-figure', 'hist-strip', 'hist-view', 'hist-prev', 'hist-next', 'hist-label', 'hist-base', 'hist-set', 'hist-close',
    'pinbase', 'restorepin',
    'canvasarea', 'frame', 'img-a', 'wrap-b', 'img-b', 'maskview', 'revealview', 'cmpbar', 'cmpdiv',
    'strip', 'cands', 'cand-toggle', 'cand-minis', 'push-canvas', 'save-drop', 'save-toggle', 'save-menu', 'wf', 'segrow', 'seg-model', 'seg-model-lab', 'seg-edit', 'prompt', 'promptmode', 'prompt-wrap', 'motley-wrap',
    'vlquery', 'vlquery-wrap',
    'motley-mode', 'motley-genre', 'motley-count', 'motley-seed', 'motley-reroll', 'motley-preview',
    'aspects', 'size', 'sizeval', 'seed', 'lock', 'dice',
    'denoise', 'dval', 'scalerow', 'seg-scale', 'pips', 'batchval', 'lcount', 'loraui', 'lorapop', 'loramultrow', 'loramult', 'loramultnum', 'loramultreset',
    'preset-label', 'preset-pick', 'preset-save', 'preset-refresh', 'preset-del', 'reuse', 'save-all', 'save-all-state', 'saveall',
    'shared-lp', 'link-loras', 'link-prompt', 'link-prompt-mask', 'mmodel', 'mprompt', 'mdenoise', 'mdenoise-val', 'mseed', 'mrandom', 'mdetail',
    'mask', 'mask-paint', 'mask-erase', 'brush', 'mask-clear', 'mask-undo', 'mask-hide', 'mask-last',
    'mask-panel-paint', 'mask-panel-reveal', 'mask-paint-tools', 'reveal-tools',
    'reveal-feather', 'reveal-feather-val', 'reveal-opacity', 'reveal-opacity-val',
    'reveal-undo', 'reveal-discard', 'reveal-commit', 'reveal-status',
    'mstatus',
    'provtable', 'parentchain', 'runbtn', 'edgetab', 'genfab', 'fabring', 'fabinner',
    'bottomhandle', 'candoverlay', 'ovcands', 'loraoverlay', 'loraovbody', 'loraclose', 'lovsort',
    'promptfab', 'promptdrawer', 'promptdrawer-text', 'promptdrawer-close',
    'mode-toggle', 'mode-prompt', 'mode-history',
    'toast', 'toasttext'].map(k => [k, $(k)]));

  let verb = 'generate';
  // Mobile triage (2026-12-17): the studio header tucks Paste/Copy/
  // History/Pin/Fullscreen into a ⋯ More at phone width — canvas,
  // candidate strip, verb tabs, and Generate stay core. Dispatches to
  // the same data-id buttons, so all handlers fire identically.
  {
    const head = root.querySelector('.st-head');
    const hid = (n) => root.querySelector(`[data-id="${n}"]`);
    const more = createMoreButton({ items: () => [
      { label: '🕘 History', onClick: () => hid('history')?.click() },
      { label: '📋 Paste image', onClick: () => hid('paste')?.click() },
      { label: '⧉ Copy', onClick: () => hid('copy')?.click() },
      { label: '📌 Pin baseline', onClick: () => hid('pinbase')?.click() },
      { label: '⛶ Fullscreen', onClick: () => hid('imm')?.click() },
    ] });
    more.el.classList.add('st-hmore');
    if (head) head.appendChild(more.el);
  }
  // Mobile two-mode toggle (2026-12-17): a class switch on the root,
  // nothing else. No DOM moves, no remount — canvas, candidates,
  // prompt, settings, queue context and mask are the same mounted
  // nodes before and after, so state preservation is structural.
  // Entering controls closes the prompt drawer (the prompt field is
  // in the menu there); the drawer text already synced both ways.
  function setMobileMode(mode) {
    const controls = mode === 'controls';
    root.classList.toggle('st-mode-controls', controls);
    root.classList.toggle('st-mode-canvas', !controls);
    el['mode-toggle'].textContent = controls ? '🖼 Canvas' : '🎛 Controls';
    el['mode-toggle'].title = controls ? 'Back to the canvas' : 'Show the full controls menu';
    el['mode-toggle'].setAttribute('aria-pressed', String(controls));
    if (controls) el.promptdrawer.classList.remove('open');
    requestAnimationFrame(fitFrame);
  }
  el['mode-toggle'].addEventListener('click', () =>
    setMobileMode(root.classList.contains('st-mode-controls') ? 'canvas' : 'controls'));
  // Mode-bar companions dispatch to the existing controls, exactly
  // like the header ⋯ More: one handler set, no second wiring.
  el['mode-prompt'].addEventListener('click', () => el.promptfab.click());
  el['mode-history'].addEventListener('click', () => el.history.click());
  let stack = null;            // update-stack state: original = working image at load
  // Compare rework (2026-12-09): the reference SELECTOR (Result | Input |
  // Pinned) plus a Split toggle replace the old compare flag. refMode
  // chooses the canvas's reference (before) side; splitOn engages the
  // split clip.
  let refMode = 'result', splitOn = false, cmpPct = 100;
  let zoomScale = 1, zoomTx = 0, zoomTy = 0;
  let batch = 1;
  let busy = false;
  let aspect = 'landscape', sizeIdx = 1;
  // Custom resolution (2026-12-09 restore-resolution): set only by restore
  // when a record's dims match no preset — the size range can't express
  // them. Generation consumes customDims directly; touching the aspect
  // buttons or the size range returns to preset space (clears this).
  let customDims = null;
  // Reference 2 + Scale toggle (2026-12-03): only workflows whose /config
  // caps ask for them show the controls (see capsOf/curCaps next to
  // composeWorkflow). The working image is reference 1; ref2 is the second
  // slot — the picked File itself, handed to ComfyUI by prepareInput2. It is
  // session-only: a File cannot outlive the tab.
  let ref2 = null;               // { file, name, url } | null
  let scaleMode = 'rescale';     // caps scale_mode: 'rescale' | 'resize'
  let allLoras = [];
  let loraClasses = {};   // cached audit classes from /config (badges/filter)
  let wfDefs = [];            // config workflow entries ({id, available, edit})
  // Per-verb LoRA stacks (2026-12-27): Generate and Mask each own
  // pins + paused tray + overall multiplier; `pins`/`loraMult` point
  // at the ACTIVE verb's, so the tray/inspector code is unchanged.
  // 🔗 Link toggles (default off, persisted) sync on verb switch —
  // studio-link.js owns the rules. This supersedes the 2026-12-18
  // one-shared-stack choice at Alexander's request.
  const pinsByVerb = { generate: createPins(), mask: createPins() };
  let pins = pinsByVerb.generate;
  const multByVerb = { generate: 1, mask: 1 };
  let loraMult = 1;   // overall LoRA strength multiplier (2026-12-16)
  let linkLoras = loadLink(LINK_LORAS_KEY);
  let linkPrompt = loadLink(LINK_PROMPT_KEY);
  let lastLinkVerb = 'generate';   // last Generate/Mask verb visited
  function applyLinkSync(from, to) {
    const state = { pins: pinsByVerb, mult: multByVerb,
      prompt: { generate: el.prompt.value, mask: el.mprompt.value },
      linkLoras, linkPrompt };
    const done = syncOnSwitch(state, from, to);
    if (done.prompt) {
      el.prompt.value = state.prompt.generate;
      el.mprompt.value = state.prompt.mask;
    }
    return done;
  }
  function activateVerbState(v) {
    if (v !== 'generate' && v !== 'mask') return;
    pins = pinsByVerb[v];
    loraMult = multByVerb[v];
    paintLoraMult();
  }
  const cands = createCandidates();
  let restored = false;
  let previewUrl = null;       // candidate preview URL shown on the canvas
  let previewed = null;        // candidate currently viewed (⬇ promotes it)
  let histView = null;         // history takeover return-state {idx, previewed, previewUrl} | null
  let maskCanvas = null, maskMode = 'paint', maskPainted = false, maskUndoStack = [], maskWhiteCount = 0;
  // Last used mask (2026-11-27, parity with Update's lastMask): ONE in-memory
  // entry {dataUrl, width, height} — global, not per source, gone on reload.
  let lastMask = null;
  // Hide-mask toggle state: session-persistent — never reset on verb
  // switch or source change (a fresh mask is all black, i.e. invisible
  // anyway, so keeping the state is harmless).
  let maskHidden = false;
  let maskSoft = false;   // overlay softens on Generate, full on paint (2026-12-18)
  let _maskLastPt = null;
  // Reveal-original (2026-12-22): panel mode inside the Mask section.
  // revealCtx binds ONE run's pre-run snapshot to that run's result —
  // the only revealable image (never any candidate / History entry).
  let maskPanelMode = 'paint';   // 'paint' | 'reveal'
  let revealCtx = null;          // {boundPath, boundUrl, sourceUrl, sourcePath, sourceImg, resultImg, sourceSize, resultSize, noneMsg}
  let revealCanvas = null, revealUndoStack = [], revealPaintedFlag = false;
  let revealOpacity = REVEAL_OPACITY_DEFAULT, revealFeather = REVEAL_FEATHER_DEFAULT;
  let revealPainting = false, _revealLastPt = null;
  let revealGestureSnapshot = null, revealGestureUndoPushed = false;
  let revealCommitting = false;
  let revealTmp = null;   // live-composite scratch canvas

  const say = (msg, isErr) => { if (jobbar) jobbar.innerHTML = `<span class="badge${isErr ? ' err' : ''}">${esc(msg)}</span>`; };

  // Work queues (2026-12-16): header queue info + save-completion. The context
  // applies only to the queue-opened working image (path match or the
  // 'workqueue' store origin for imported copies); a hand-changed
  // working image gets no queue effects.
  const queueProbe = () => ({
    path: stack && stack.entries[0] ? stack.entries[0].path : null,
    origin: studioState().get().origin,
  });
  async function queueCompleteAfterSave(savedRef, savedLabel) {
    try {
      const result = await maybeCompleteQueue({
        route: 'studio', probe: queueProbe(), savedRef, savedLabel });
      if (result && typeof result === 'object') {
        const kept = result.kept_tags || [];
        say(`🏷 finished${(result.resolved_tags || []).length
            ? ` — resolved ${(result.resolved_tags).join(', ')}` : ''}` +
          `${kept.length ? ` · still queued for ${kept.join(', ')}`
            + (result.kept_on ? ` on ${result.kept_on}` : '') : ''}` +
          `${result.library_path ? ` · Library: ${result.library_path}` : ''}` +
          `${result.set ? ` · set: ${result.set.name}` : ''}`);
      } else if (result === 'stayed') {
        say('still in queue — finish from the header Save menu when ready');
      }
      refreshQueueUI();
      return result;
    } catch (err) {
      // Destination failed server-side before clearing: item stays
      // queued, context kept for a retry.
      say(`queue completion failed (still queued): ${err.message}`, true);
      refreshQueueUI();
      return null;
    }
  }
  // Header consolidation (2026-12-17): no banner row. The queue
  // panel's header piece (info + Next/Exit + Save ▾ finishes) rides
  // the Candidates header; its chips glance stays in the rail.
  // saveAs is the same save the old bar ran, completion after.
  const queueSavePanel = createQueueSavePanel({
    probe: queueProbe, report: say,
    onSave: kind => saveAs(kind),
    onFinishWithoutSaving: () => queueCompleteAfterSave(null, null),
    canSave: () => !!(stack && saveable(stack) && stack.entries[0].path),
  });
  panel.querySelector('[data-id="queue-savepanel"]')
    .appendChild(queueSavePanel.el);
  panel.querySelector('[data-id="queue-head"]')
    .appendChild(queueSavePanel.headerEl);
  // Normal (non-queue) Save ▾ dropdown in the same header slot;
  // queue mode hides it (CSS) and the queue dropdown takes over.
  // Menu items are a .st-savebar, so wireSaveBars/updateSaveButtons
  // cover them with the fullscreen overlay bar.
  function closeSaveDrop() {
    el['save-drop'].classList.remove('open');
    el['save-toggle'].ariaExpanded = 'false';
    document.removeEventListener('pointerdown', onSaveOutside, true);
    document.removeEventListener('keydown', onSaveKey, true);
  }
  function onSaveOutside(e) {
    if (!el['save-drop'].contains(e.target)) closeSaveDrop();
  }
  function onSaveKey(e) { if (e.key === 'Escape') closeSaveDrop(); }
  el['save-toggle'].addEventListener('click', () => {
    if (el['save-drop'].classList.contains('open')) { closeSaveDrop(); return; }
    el['save-drop'].classList.add('open');
    el['save-toggle'].ariaExpanded = 'true';
    document.addEventListener('pointerdown', onSaveOutside, true);
    document.addEventListener('keydown', onSaveKey, true);
  });
  el['save-menu'].addEventListener('click', () => closeSaveDrop());
  // ⬇ in the header pushes the viewed candidate to the working
  // image (promoteCandidate; explicit only, never automatic).
  el['push-canvas'].addEventListener('click', () => {
    if (previewed && previewed.path) promoteCandidate(previewed);
  });
  // One sync point: header queue piece, chips glance, queue-mode
  // classes, and the fullscreen overlay save bar (relabelled
  // +finish, Library gated by kept tags).
  function refreshQueueUI() {
    const ctx = getQueueContext();
    const active = queueContextApplies(ctx, { route: 'studio', ...queueProbe() });
    root.classList.toggle('st-queue-mode', active);
    panel.querySelector('.st-railactions')
      ?.classList.toggle('st-queue-mode', active);
    const keep = active ? splitTagStates(ctx.tagStates || {}).keep : [];
    for (const b of panel.querySelectorAll('.ov-actions [data-save]')) {
      const kind = b.dataset.save;
      b.textContent = !active
        ? ({ over: 'Save over', new: 'Save new', library: '📚 Library' })[kind]
        : ({ over: 'Save over + finish', new: 'Save new + finish',
             library: '📚 Save to Library + finish' })[kind];
      const saveableNow = !!(stack && saveable(stack) && stack.entries[0].path);
      b.disabled = !saveableNow
        || (active && kind === 'library' && keep.length > 0);
    }
    queueSavePanel.refresh();
  }
  window.addEventListener('ellieedit:workqueue-context', refreshQueueUI);

  // ── last-session snapshot (2026-12-17) ──────────────────────────────
  // Single server slot, replace semantics: autosaved (debounced, only
  // on change) on meaningful Studio changes — working image, stack +
  // index, candidates, queue context + chip states, prompt/settings.
  // Autosave stays PAUSED until the restore check answers, so a fresh
  // page can never overwrite the snapshot it is about to offer. While
  // the resume banner is up it stays paused until Resume/Discard.
  // Finish/exit/clear update the slot to whatever state remains (next
  // queue item replaces it; no working image deletes it).
  let sessionReady = false;
  let sessionHash = '';
  function currentSnapshot() {
    const ctx = getQueueContext();
    const active = queueContextApplies(ctx, { route: 'studio', ...queueProbe() });
    return buildSnapshot({
      stack, candidates: cands.get(),
      queueCtx: active ? ctx : null,
      settings: (() => { try { return collectState(); } catch { return null; } })(),
      working: studioState().get(),
    });
  }
  async function saveSession(keepalive = false) {
    if (!sessionReady) return;
    const snap = currentSnapshot();
    const hash = snap ? JSON.stringify({ ...snap, saved_at: 0 }) : '';
    if (hash === sessionHash) return;
    sessionHash = hash;
    try {
      if (!snap) await fetch(API + '/session', { method: 'DELETE', keepalive });
      else await fetch(API + '/session', { method: 'PUT', keepalive,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ state: snap }) });
    } catch { sessionHash = ''; /* retry on next change tick */ }
  }
  const scheduleSessionSave = debounce(() => saveSession(), 1200);
  panel.addEventListener('input', scheduleSessionSave);
  panel.addEventListener('change', scheduleSessionSave);
  window.addEventListener('ellieedit:workqueue-context', scheduleSessionSave);
  const sessionTick = setInterval(() => saveSession(), 4000);   // stack/candidate mutations
  sessionTick.unref?.();   // node test harness must not hang on the tick
  window.addEventListener('beforeunload', () => saveSession(true));

  async function resumeSession(snap) {
    // Existence per referenced file: vanished temp refs degrade
    // marked-missing (history kept, candidates dropped), rest resumes.
    const checks = new Map();
    const probe = async e => {
      if (!checks.has(e.path)) {
        checks.set(e.path, (async () => {
          try {
            const r = await fetch(e.url || galleryFileUrl(e.path), { method: 'HEAD' });
            return r.ok;
          } catch { return true; }   // network ≠ absence
        })());
      }
      return checks.get(e.path);
    };
    const all = [...snap.stack.entries, ...(snap.candidates || [])];
    const alive = new Map();
    await Promise.all(all.map(async e => alive.set(e.path, await probe(e))));
    const { snapshot, missing } = markMissing(snap, e => alive.get(e.path) !== false);
    const entries = snapshot.stack.entries.map(e => ({
      ...e, url: e.url || galleryFileUrl(e.path) }));
    const prevStack = stack;
    stack = { entries, parents: snapshot.stack.parents,
              idx: snapshot.stack.idx, sourceIdx: snapshot.stack.sourceIdx };
    cands.startRun(snapshot.candidates.map(c => ({
      path: c.path, url: c.url || galleryFileUrl(c.path) })));
    if (snapshot.queue) setQueueContext(snapshot.queue);
    if (snapshot.settings) { try { applyState(snapshot.settings); } catch { /* form drift */ } }
    // Store set last: subscribe's openWorking same-path guard refreshes
    // the original's bytes in place, history intact.
    studioState().set(snapshot.working.path,
      snapshot.queue ? 'workqueue' : (snapshot.working.origin || 'restored'),
      { name: snapshot.working.name });
    revokeStackUrls(prevStack);
    histView = null; el['hist-view'].hidden = true;
    clearRevealContext(false);   // session snapshots carry no reveal context
    clearPreview(); showCurrent(); renderCandidates(); renderHistory(); refreshQueueUI();
    say(missing.length
      ? `session resumed — ${missing.length} temp file(s) gone, marked in History`
      : 'session resumed');
  }

  (async () => {
    let snap = null;
    try {
      const r = await fetch(API + '/session');
      if (r.ok) snap = (await r.json()).snapshot;
    } catch { /* no snapshot service = fresh start */ }
    if (!validSnapshot(snap)
        || !snapshotDiffers(snap, studioState().get().path)) {
      sessionReady = true; scheduleSessionSave(); return;
    }
    const host = panel.querySelector('[data-id="session-banner"]');
    const bar = document.createElement('div');
    bar.className = 'st-sessionbanner';
    bar.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;'
      + 'margin:6px 14px 0;background:#24302a;border:1px solid #5a8a6a;'
      + 'border-radius:10px;padding:6px 12px;font-size:13px;color:#dff0e4;';
    const when = snap.saved_at
      ? new Date(snap.saved_at).toLocaleString() : 'earlier';
    const label = document.createElement('span');
    label.textContent = '↩ Last session'
      + (snap.queue ? ` · ${snap.queue.tag} queue` : '')
      + ` · ${snap.stack.entries.length} history step(s) · ${when}`;
    const resume = document.createElement('button');
    resume.type = 'button'; resume.textContent = 'Resume';
    resume.style.cssText = 'min-height:44px;';
    const discard = document.createElement('button');
    discard.type = 'button'; discard.textContent = 'Discard';
    discard.style.cssText = 'min-height:44px;';
    resume.addEventListener('click', async () => {
      bar.remove(); sessionReady = true;
      await resumeSession(snap); sessionHash = ''; scheduleSessionSave();
    });
    discard.addEventListener('click', async () => {
      bar.remove(); sessionReady = true; sessionHash = 'discarded';
      try { await fetch(API + '/session', { method: 'DELETE' }); } catch { /* slot overwritten by next save */ }
      sessionHash = ''; scheduleSessionSave();
    });
    bar.append(label, resume, discard);
    host.appendChild(bar);
  })();

  // Candidates drawer state (2026-12-17): explicit toggle is
  // remembered; the header stays mostly collapsed — a finished
  // run no longer expands it (header consolidation: the header
  // row is the loop surface; count + mini thumbs carry the news).
  // Shared across desktop/mobile modes (same strip DOM);
  // immersive keeps its own overlay drawer.
  const CAND_DRAWER_KEY = 'ellieedit.studio.candidatesDrawer';
  let candDrawerStored = null;
  try { candDrawerStored = localStorage.getItem(CAND_DRAWER_KEY); } catch { /* private mode */ }
  let candDrawerIsOpen = candDrawerOpen(candDrawerStored, 0);
  // Drawer tab (2026-12-18): Candidates = current run, History =
  // previous renders (the stack). One drawer body at a time.
  let stripTab = 'candidates';
  function paintCandDrawer() {
    el.strip.classList.toggle('st-cand-collapsed', !candDrawerIsOpen);
    el.strip.classList.toggle('st-tab-history', stripTab === 'history');
    el['cand-toggle'].ariaExpanded = String(candDrawerIsOpen);
    const n = stripTab === 'history'
      ? (stack ? stack.entries.length : 0) : cands.count();
    el['cand-toggle'].textContent =
      `${stripTab === 'history' ? 'History' : 'Candidates'} · ${n} ${candDrawerIsOpen ? '▾' : '▸'}`;
    for (const b of panel.querySelectorAll('[data-strip-tab]')) {
      const on = b.dataset.stripTab === stripTab;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', String(on));
    }
  }
  function setStripTab(tab, expand) {
    stripTab = tab === 'history' ? 'history' : 'candidates';
    if (expand) setCandDrawer(true, true); else paintCandDrawer();
    if (stripTab === 'history') renderHistory();
  }
  function setCandDrawer(open, remember) {
    candDrawerIsOpen = !!open;
    if (remember) {
      candDrawerStored = candDrawerIsOpen ? 'open' : 'closed';
      try { localStorage.setItem(CAND_DRAWER_KEY, candDrawerStored); } catch { /* best-effort */ }
    }
    paintCandDrawer();
    requestAnimationFrame(fitFrame);   // stage height changed
  }
  el['cand-toggle'].addEventListener('click', () =>
    setCandDrawer(!candDrawerIsOpen, true));
  for (const b of panel.querySelectorAll('[data-strip-tab]')) {
    b.addEventListener('click', () => setStripTab(b.dataset.stripTab, true));
  }
  // A run landed: repaint count/minis; drawer state is the
  // operator's remembered choice, never auto-expanded.
  function noteCandidatesArrived() {
    paintCandDrawer();
  }
  paintCandDrawer();

  async function api(path, opts) {
    const r = await fetch(API + path, opts);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
    return j;
  }

  // ── working-image display: one canvas ──
  // The frame is sized from the PRIMARY layer: the output (img-b) in
  // stack mode, the candidate preview (img-a) while a preview is up.
  // Sizing from img-b unconditionally would break previews — in
  // particular the no-working-image run flow, where img-b is unset and
  // the frame would never size. (PR #31 fitted from img-a for the same
  // reason; the primary is whichever layer is on display.)
  // img-b is ALWAYS the primary: it paints over img-a, and under the
  // reference-selector contract img-b holds the displayed Result (a
  // candidate preview when one is up, else the stack's viewed entry)
  // while img-a is the reference layer revealed by Split.
  function fitFrame() {
    const primary = el['img-b'];
    const natW = primary.naturalWidth, natH = primary.naturalHeight;
    if (!natW || !natH || el.frame.hidden) return;
    const availW = Math.max(60, el.canvasarea.clientWidth - 24);
    // Phone fit history: the form-first column layout made the
    // canvasarea height content-driven and the image grew on every
    // ref switch (Alexander, 2026-12-17); that layout measured
    // against a 26vh viewport cap instead. Two-mode canvas gives
    // the stage a definite height again (see below).
    const immersive = root.classList.contains('st-immersive');
    const colMode = matchMedia('(max-width: 900px)').matches;
    // Two-mode (2026-12-17): in canvas mode the stage column has a
    // definite flex height (compact rail + slim strip), so the
    // canvasarea box is trustworthy and the image fills it — the old
    // 26vh viewport cap belonged to the form-first column. In
    // controls mode the stage is display:none; fitting against a
    // zero box would shrink the frame, so keep the last canvas size
    // and refit on the toggle back.
    if (!immersive && colMode && root.classList.contains('st-mode-controls')) return;
    const boxH = el.canvasarea.clientHeight;
    const availH = Math.max(60, boxH - 24);
    const scale = Math.min(availW / natW, availH / natH, root.classList.contains('st-immersive') ? 10 : 1.6);
    el.frame.style.width = Math.round(natW * scale) + 'px';
    el.frame.style.height = Math.round(natH * scale) + 'px';
    clampZoomPan(); applyZoom();
    syncLayerScale();
  }
  // The SECONDARY layer is stretched to exactly the primary's
  // displayed box (the frame), so Before/Split compares feature
  // against feature: with the shared width-scale of PR #32, source
  // and output aspects differing slightly left the two layers at
  // different displayed heights, both centered, so features drifted
  // apart from the center and a face did not continue across the
  // divider. The stretch is invisible at the small aspect
  // differences involved. The box IS the frame, so there is no
  // overflow to clip. sizeLayer sets object-fit: fill — the
  // stylesheet's contain would letterbox the stretch away. The
  // secondary no longer needs its natural dims, so it is sized
  // unconditionally (no sW/sH guard): even before it loads it lands
  // at the frame box, and its load re-fit only re-affirms it. At
  // idx 0 both layers hold the same image, so the stretch is the
  // identity there. The layer assignment is unchanged (img-a stays
  // the source/before, img-b the output/after); the Split
  // left/right flip between stack and preview modes stays as-is.
  // Mask note: the mask canvas is sized to source(stack) and painting
  // maps frame-fraction → mask pixels, so alignment needs the frame
  // aspect to equal the mask source's aspect. In the normal Mask flow
  // (viewing the run source) current == source, so img-b IS the mask
  // source and the frame now always matches it — this fixes the
  // idx > 0 different-aspect sub-case, which was misaligned before.
  // (In a flow where the viewed entry isn't the run source, the mask
  // already belonged to an undisplayed image; that is unchanged.)
  // The primary is untouched by the stretch (its box already equals
  // the frame), so mask painting coordinates are unaffected.
  function syncLayerScale() {
    const primary = el['img-b'];
    const secondary = el['img-a'];
    const pW = primary.naturalWidth, pH = primary.naturalHeight;
    const fW = el.frame.clientWidth, fH = el.frame.clientHeight;
    if (!pW || !pH || !fW || !fH) return;
    const scale = fW / pW;
    const sizeLayer = (img, w, h) => {
      img.style.width = Math.round(w) + 'px';
      img.style.height = Math.round(h) + 'px';
      img.style.left = '50%';
      img.style.top = '50%';
      img.style.transform = 'translate(-50%, -50%)';
      // fill, not the stylesheet's contain: a stretched box whose
      // aspect differs from the image's natural aspect would be
      // letterboxed back by contain, undoing the stretch.
      img.style.objectFit = 'fill';
    };
    sizeLayer(primary, pW * scale, pH * scale);
    sizeLayer(secondary, fW, fH);
  }
  window.addEventListener('resize', fitFrame);
  // S2 (2026-12-09): returning to the tab sometimes left the frame sized
  // for the PREVIOUS image (layout settled while hidden, or the last load
  // listener fired against a stale clientHeight). Re-fit on refocus using
  // the existing fitFrame — never a duplicate sizing routine.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) fitFrame(); });
  window.addEventListener('focus', fitFrame);

  function applyZoom() {
    const t = zoomScale === 1 ? '' : `translate(${zoomTx}px, ${zoomTy}px) scale(${zoomScale})`;
    el.frame.style.transform = t;
  }
  function clampZoomPan() {
    const c = clampPan(zoomTx, zoomTy, el.canvasarea.clientWidth, el.canvasarea.clientHeight,
      el.frame.clientWidth, el.frame.clientHeight, zoomScale);
    zoomTx = c.tx; zoomTy = c.ty;
  }
  function stepZoom(factor) {
    const old = zoomScale;
    zoomScale = Math.min(4, Math.max(1, zoomScale * factor));
    if (zoomScale === 1) { zoomTx = 0; zoomTy = 0; }
    else if (zoomScale !== old) clampZoomPan();
    applyZoom();
  }
  // Fit button: the dead stepZoom finally has a caller — reset to 1:1.
  el.fit.addEventListener('click', () => { if (zoomScale !== 1) stepZoom(1 / zoomScale); });
  function zoomAroundCursor(clientX, clientY, newScale) {
    const old = zoomScale;
    if (newScale === old) return;
    const r = el.frame.getBoundingClientRect();
    const cx = clientX - (r.left + r.width / 2), cy = clientY - (r.top + r.height / 2);
    const k = newScale / old;
    zoomTx += cx * (1 - k); zoomTy += cy * (1 - k);
    zoomScale = newScale;
    if (zoomScale <= 1) { zoomScale = 1; zoomTx = 0; zoomTy = 0; }
    else clampZoomPan();
    applyZoom();
  }

  // ── Pin Current baseline (2026-12-09, S6) ──
  // One pinned baseline for the Before side, keyed to the current workflow
  // family+composed id and persisted in localStorage (survives reload;
  // the URL is rebuilt from the stored server path on demand). Pinned
  // baseline survives new renders; Before/Split compare against it instead
  // of the stack's previous entry while it is active for this workflow.
  const PIN_KEY_PREFIX = 'ellieedit.studio.baseline.';
  let pin = null;              // { key, path, url } | null
  const pinKey = () => `${el.wf.value}/${composeWorkflow()}`;
  function loadPinForCurrentWf() {
    let touched = false;
    try {
      const raw = localStorage.getItem(PIN_KEY_PREFIX + el.wf.value);
      if (!raw) {
        if (pin) { pin = null; touched = true; }
      } else {
        const saved = JSON.parse(raw);
        if (!saved || typeof saved.path !== 'string' || !saved.path) touched = true;
        else if (pin && pin.path === saved.path && pin.key === saved.key) { /* unchanged */ }
        else { pin = { key: saved.key, path: saved.path, url: galleryFileUrl(saved.path) }; touched = true; }
      }
    } catch { touched = true; /* corrupt slot ignored */ }
    // Sync unconditionally: a fresh browser has no stored baseline, and
    // the early-return used to skip syncPinBtn entirely — the Pin button
    // then stayed hidden forever (bug 2026-12-09, fresh-browser report).
    if (touched || !pin) syncPinBtn();
  }
  function savePin(entry) {
    pin = { key: pinKey(), path: entry.path, url: entry.url };
    try { localStorage.setItem(PIN_KEY_PREFIX + el.wf.value,
      JSON.stringify({ key: pin.key, path: pin.path })); } catch { /* session-only then */ }
    // Never repaint the canvas here (bug fix 2026-12-09, Alexander: "when
    // I click pin, it swaps the canvas to the source image"): the old
    // showCurrent() call nulled the candidate preview, replacing the
    // displayed Result with the working image. Pinning ONLY records the
    // baseline — refresh the reference layer + buttons, leave img-b alone.
    syncRefImage(); syncPinBtn();
    say(`pinned baseline: ${entry.name || entry.path}`);
  }
  function unpin() {
    pin = null;
    try { localStorage.removeItem(PIN_KEY_PREFIX + el.wf.value); } catch { /* ignore */ }
    // Unpin while the Pinned reference was selected: fall back to Result.
    if (refMode === 'pinned') { refMode = 'result'; splitOn = false; }
    syncRefImage(); syncPinBtn();
    say('baseline unpinned');
  }
  // Belt-and-braces (cheap-wins 2026-12-11): Pinned selected but no
  // applicable pin (none stored, or pinned for another workflow
  // configuration) falls back to Result — the toggle must never stay
  // lit with nothing behind it. Returns true when it reset.
  function resetRefModeIfPinGone() {
    if (refMode === 'pinned' && (!pin || pin.key !== pinKey())) {
      refMode = 'result'; splitOn = false;
      return true;
    }
    return false;
  }
  function syncPinBtn() {
    resetRefModeIfPinGone();
    // Pinnable = a Result with a server path is displayed — the viewed
    // stack entry OR a candidate preview (bug fix 2026-12-09: a fresh
    // render previews without promoting, so stack-only gating hid Pin).
    el.pinbase.hidden = !(stack || (previewed && previewed.path));
    el.pinbase.textContent = pin ? '📌 Unpin' : '📌 Pin';
    el.pinbase.title = pin ? 'Unpin baseline'
      : 'Pin the current image as the Before baseline for this workflow';
    // Compare rework (2026-12-09): the Pinned select button exists only
    // while a pin is stored for this family (disabled when the pin's
    // composed workflow id differs from the current one), and the
    // Restore Settings from Pinned button is visible only while a pin
    // exists.
    const pinBtn = el.cmpbar.querySelector('[data-ref="pinned"]');
    if (pinBtn) {
      pinBtn.hidden = !pin;
      pinBtn.disabled = !pin || pin.key !== pinKey();
      pinBtn.title = pin && pin.key !== pinKey()
        ? `Baseline pinned for a different workflow configuration (${pin.key})`
        : 'Show the pinned baseline';
    }
    if (el.restorepin) el.restorepin.hidden = !pin;
  }
  el.pinbase.addEventListener('click', () => {
    if (pin) { unpin(); return; }
    const entry = (previewed && previewed.path) ? previewed
      : (stack && current(stack) && current(stack).path) ? current(stack) : null;
    if (!entry || !entry.path) { say('nothing pinnable — view a render with a server path first', true); return; }
    savePin(entry);
  });
  el.wf.addEventListener('change', loadPinForCurrentWf);

  // Reference URL for the canvas's before side under the current
  // selector choice. Input = the working image (the stack's source,
  // entry 0 — no stack depth needed); Pinned = the pinned baseline,
  // only when it belongs to this workflow configuration. null = Result
  // selected or the reference is unavailable — img-a then mirrors the
  // result and Split has nothing to split against.
  function refUrlFor(s) {
    if (!s) return null;
    if (refMode === 'input') return source(s).url;
    if (refMode === 'pinned' && pin && pin.key === pinKey()) return pin.url;
    return null;
  }
  // The URL of the RESULT the canvas displays: the candidate preview
  // when one is up, else the stack's viewed entry. Bug fix (2026-12-09,
  // Alexander's live report): a fresh render previews WITHOUT promoting
  // — it never touches the stack — so "Result" must read the preview,
  // not current(stack), or every selector mode shows the Input.
  function resultUrl() {
    if (previewUrl) return previewUrl;
    return stack ? current(stack).url : null;
  }
  // Refresh the canvas for a selector change. The reference must reach
  // the canvas whether Split is on or off: splitOn → split between the
  // Result and the selected reference; splitOn off → the reference shown
  // full. showResult owns all painting (bug fix 2026-12-09: the old
  // img-a-only repaint left img-b — the top layer — covering it, so
  // non-split clicks did nothing visually).
  function syncRefImage() {
    if (!stack && !previewUrl) return;
    showResult();
  }

  function showCurrent() {
    const s = stack;
    previewUrl = null;
    if (!s) {
      el.frame.hidden = true;
      el.canvasarea.classList.remove('has-image');
      syncPinBtn();
      updateSaveButtons();
      return;
    }
    const cur = current(s);
    if (s.idx === 0) splitOn = false;
    // All layer setting lives in showResult: img-b = Result, img-a =
    // reference, fit after load, comparer + pin buttons synced.
    showResult();
    updateSaveButtons();
  }
  // Put the current RESULT on the canvas: img-b (the top layer) gets
  // the displayed render — the candidate preview when one is up, else
  // the stack's viewed entry — and img-a gets the selected reference
  // (mirroring the result when Result is selected or no reference is
  // available). Bug fixes (2026-12-09, Alexander's live report): new
  // renders land here instead of on img-a, so the ref buttons stay
  // usable while a fresh result is displayed, and pinning no longer
  // repaints the canvas.
  function showResult() {
    if (!previewUrl && !stack) return;
    el.frame.hidden = false;
    el.canvasarea.classList.add('has-image');
    // img-b (the visible top layer) is assigned in syncComparer, which
    // owns the compare state: split → Result on img-b, reference on
    // img-a under the clip; no split → the selected reference full-view
    // (Result selected or no reference available → the Result).
    el['img-a'].src = refUrlFor(stack) || resultUrl();
    // Fit after load: fitting synchronously reads the previous image's
    // dimensions (the new image hasn't loaded), so a portrait→landscape
    // switch kept the portrait-tall frame. The once load listeners
    // mirror the old showCurrent pattern; both layers get one (each
    // layer's load re-fits, so whichever loads last sizes both); the
    // complete guard covers the same-URL re-select.
    el['img-a'].addEventListener('load', () => fitFrame(), { once: true });
    el['img-b'].addEventListener('load', () => fitFrame(), { once: true });
    if (el['img-b'].complete) fitFrame();
    syncComparer(); syncPinBtn(); syncChipDisplay(); syncRevealUI();
  }
  function syncComparer() {
    resetRefModeIfPinGone();
    const s = stack;
    // Split engages only when a real reference exists: Result selected
    // has nothing to split against (the toggle is disabled then).
    // Candidate preview keeps its own layering — img-a is the candidate
    // under img-b, so Split there compares candidate vs current render.
    const compare = !!(splitOn && refMode !== 'result' && refUrlFor(s) && (previewUrl || s));
    el.frame.classList.toggle('comparing', compare);
    el.cmpdiv.style.left = cmpPct + '%';
    // img-b paints over img-a: the clip is purely the Split state now —
    // the old preview clip-away branch is gone (img-b IS the preview
    // under the selector contract; bug fix 2026-12-09).
    el['wrap-b'].style.clipPath = compare ? `inset(0 ${100 - cmpPct}% 0 0)` : 'inset(0 0 0 0)';
    // The top layer's URL follows the view: split → Result; no split →
    // the full-view image (selected reference, or Result when Result is
    // selected / no reference exists). Same-URL guard avoids a reload
    // loop from drag-time syncComparer calls.
    const topUrl = compare ? resultUrl() : (refUrlFor(s) || resultUrl());
    if (el['img-b'].getAttribute('src') !== topUrl) {
      el['img-b'].src = topUrl;
      el['img-b'].addEventListener('load', () => fitFrame(), { once: true });
    }
    for (const b of el.cmpbar.querySelectorAll('[data-ref]')) {
      b.classList.toggle('on', b.dataset.ref === refMode);
      // Ref buttons are usable whenever a Result is displayed (stack or
      // candidate preview); only Input needs a working image (bug fix
      // 2026-12-09: the blanket previewUrl disable locked Result/Input
      // until Pin). Pinned's gating lives in syncPinBtn.
      b.disabled = b.dataset.ref === 'input' && !s;
    }
    // Split is a separate toggle beside the selector; with Result
    // selected it has nothing to compare against — disabled with a hint
    // (kinder than letting the user split an image against itself).
    const splitBtn = el.cmpbar.querySelector('[data-split]');
    splitBtn.disabled = refMode === 'result';
    splitBtn.title = refMode === 'result'
      ? 'Select Input or Pinned first — Split compares the Result against the selected reference'
      : 'Split the view: Result vs the selected reference';
    splitBtn.classList.toggle('on', compare);
    // The selector shows whenever a Result is displayed — a working
    // image OR a fresh candidate preview (bug fix 2026-12-09: a first
    // generation with no working image used to hide the whole bar).
    el.cmpbar.style.display = (s || previewUrl) ? 'flex' : 'none';
  }
  el.cmpbar.addEventListener('click', e => {
    const r = e.target.closest('[data-ref]');
    if (r && !r.disabled) {
      refMode = r.dataset.ref;
      // Result selected while split was on: nothing to split against.
      if (refMode === 'result') splitOn = false;
      // A fresh split opens at the middle — 100 left it
      // indistinguishable from Result (studio wishlist §2).
      if (refMode !== 'result' && cmpPct >= 100) cmpPct = 50;
      syncRefImage();
      return;
    }
    const sp = e.target.closest('[data-split]');
    if (sp && !sp.disabled) {
      splitOn = !splitOn;
      if (splitOn && cmpPct >= 100) cmpPct = 50;
      syncComparer();
    }
  });

  // Compare divider: drag it to move the split (studio wishlist §2).
  // The handle owns its own pointer capture — the frame's drags stay
  // pan/zoom, so the divider must be grabbed, not the frame.
  let cmpDrag = null;
  el.cmpdiv.addEventListener('pointerdown', e => {
    // Preview mode compares the candidate against the source with no
    // stack entry to step back to, so the idx > 0 gate is waived there.
    if (!el.frame.classList.contains('comparing')) return;
    cmpDrag = e.pointerId;
    el.cmpdiv.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  el.cmpdiv.addEventListener('pointermove', e => {
    if (cmpDrag !== e.pointerId) return;
    const r = el.frame.getBoundingClientRect();
    if (!r.width) return;
    cmpPct = Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100));
    syncComparer();
  });
  const endCmpDrag = e => { if (cmpDrag === e.pointerId) cmpDrag = null; };
  el.cmpdiv.addEventListener('pointerup', endCmpDrag);
  el.cmpdiv.addEventListener('pointercancel', endCmpDrag);

  // Revoke blob URLs minted for a replaced stack (studio eval §10): every
  // openWorking mints fresh object URLs, so the previous stack's are
  // orphaned unless revoked. Only blob: URLs are revoked — view/data URLs
  // belong to the server or the candidate and must be left alone. Call
  // only after the canvas has swapped to the new stack (showCurrent), so
  // nothing displayed is ever revoked.
  function revokeStackUrls(s) {
    if (!s) return;
    for (const en of s.entries) {
      if (en.url && en.url.startsWith('blob:')) URL.revokeObjectURL(en.url);
    }
  }
  // Fetch a working image's bytes (foxden outputs live outside the
  // gallery jail — fall back to the candidate's own view URL; strip
  // thumbnails prove it serves fine).
  async function fetchWorkingBlob(path, { reload = false } = {}) {
    // reload: force a fresh network fetch AND store the fresh response
    // back into the HTTP cache (cache:'reload') — used after a
    // save-over, when the bytes at this path have changed but the
    // browser cache still holds the old ones.
    const r0 = await fetch(galleryFileUrl(path), reload ? { cache: 'reload' } : undefined);
    const r = r0.ok ? r0 : await (cands.find(path)
      ? fetch(cands.find(path).url) : Promise.resolve(r0));
    if (!r.ok) throw new Error(r.status);
    return r.blob();
  }
  // Load a working image as the stack original. Same-path guard: the
  // store event, send-to, and our own promote must not rebuild a stack
  // that already contains this path (version history survives). But a
  // re-send of the same path may mean the file was overwritten in place
  // since the stack was built (stale-source bug 2026-11-16) — so a
  // same-path set refreshes that entry's bytes in place instead of
  // returning early: the canvas shows the current file, history intact.
  // (The painted mask is kept: it belongs to the entry, and a same-path
  // re-send is usually a re-select, not new bytes.)
  async function openWorking(path, name) {
    if (!path) return;
    const existing = stack && stack.entries.find(en => en.path === path);
    if (existing) {
      try {
        const blob = await fetchWorkingBlob(path);
        if (existing.url && existing.url.startsWith('blob:')) URL.revokeObjectURL(existing.url);
        existing.url = URL.createObjectURL(blob);
        showCurrent();
      } catch { /* keep the old bytes on fetch failure */ }
      return;
    }
    try {
      const blob = await fetchWorkingBlob(path);
      const outEntry = { url: URL.createObjectURL(blob), name: name || path.split('/').pop(), path };
      // An input image makes the compare real (studio wishlist §2): when
      // the working image's provenance names one, seed the stack with it
      // as entry 0 so Before/Split compare input vs output. Best-effort —
      // any failure falls back to the single-entry stack.
      let seeded = null;
      try {
        const pr = await fetch(`/api/foxden/provenance?path=${encodeURIComponent(path)}`);
        const rec = pr.ok ? await pr.json() : null;
        const input = rec && typeof rec.input_image === 'string' && rec.input_image && rec.input_image !== path
          ? rec.input_image : null;
        if (input) {
          const i0 = await fetch(galleryFileUrl(input));
          const ir = i0.ok ? i0 : await (cands.find(input)
            ? fetch(cands.find(input).url) : Promise.resolve(i0));
          if (ir.ok) {
            const ib = await ir.blob();
            seeded = pushRender(
              createStack({ url: URL.createObjectURL(ib), name: input.split('/').pop(), path: input }),
              outEntry);
            seeded = setViewedAsBase(seeded); // next run renders from the output, not the input
          }
        }
      } catch { /* fall through to the single-entry stack */ }
      const prevStack = stack;
      stack = seeded || createStack(outEntry);
      // New working image: selector back to Result (cheap-wins
      // 2026-12-11 — this reset omitted refMode, so Pinned stayed lit
      // and the pinned baseline painted full-view over the new image).
      refMode = 'result'; splitOn = false; cmpPct = 100;
      zoomScale = 1; zoomTx = 0; zoomTy = 0;
      clearRevealContext(true);
      captureLastMask(); maskCanvas = null; maskPainted = false; maskUndoStack = [];
      histView = null; el['hist-view'].hidden = true;
      clearPreview();
      showCurrent(); renderHistory();
      revokeStackUrls(prevStack);
      // The painted mask belongs to the source: a new working image gets a
      // fresh blank mask (only when the Mask verb is showing, so entering
      // it later still builds one — see showVerb).
      if (verb === 'mask') initMaskForSource();
    } catch (err) {
      say(`failed to load working image: ${err.message}`, true);
    }
  }
  studioState().subscribe(d => {
    syncChip(d);
    refreshQueueUI();
    renderCandidates();
    if (!d.path) {
      // Clearing the store must clear the canvas too (studio eval §3):
      // otherwise the old image and save buttons linger.
      const prevStack = stack;
      stack = null; previewed = null; previewUrl = null;
      histView = null; el['hist-view'].hidden = true;
      clearRevealContext(true);
      captureLastMask(); maskCanvas = null; maskPainted = false; maskUndoStack = [];
      showCurrent(); renderHistory();
      revokeStackUrls(prevStack);
      return;
    }
    // Provenance/settings emits carry no path change — the working image
    // is the same one openWorking already loaded; re-running it would
    // re-fetch the bytes on every provenance refresh.
    if (d.reason === 'provenance' || d.reason === 'provenance-failed' || d.reason === 'settings') return;
    openWorking(d.path, d.name);
    if (verb === 'provenance') renderProvenance();
  });
  el.clear.addEventListener('click', () => studioState().clear());
  function syncChip(d) {
    el.clear.hidden = !d.path;
    el.fit.hidden = !d.path;
    syncChipDisplay();
  }
  // Filename in ONE place (2026-12-18): the header chip names the
  // image on the canvas (previewed candidate, else viewed stack
  // entry, else working image) with its resolution beside it.
  // Tab bar, queue header and Provenance panel no longer repeat it.
  function syncChipDisplay() {
    const st = studioState().get();
    const name = (previewed && previewed.path)
      ? previewed.path.split('/').pop()
      : (stack && current(stack) && current(stack).name)
        || st.name || (st.path ? st.path.split('/').pop() : null);
    el.chip.hidden = !name;
    if (!name) return;
    el['chip-name'].textContent = name;
    const w = el['img-b'].naturalWidth, h = el['img-b'].naturalHeight;
    el['chip-res'].textContent = (w && h) ? `${w}×${h}` : '';
  }
  el['img-b'].addEventListener('load', syncChipDisplay);

  // ── canvas gestures: wheel zoom + pointer pinch/pan (zoom-viewer math) ──
  const zPointers = new Map();
  let zPinch = null;
  // Mask-visibility gesture tracker (2026-12-22): snapshot at first
  // finger, conversion to pinch/pan latches and reverts visibility.
  let maskGesture = null;
  const applyMaskGesture = act => {
    if (act.restore) { showMask(); setMaskSoft(false); }
    if (act.revert) {
      // The gesture converted after a restore fired: visibility goes
      // back to exactly what it was before the first finger landed.
      setMaskSoft(act.revert.soft);
      if (maskHidden !== act.revert.hidden) {
        maskHidden = act.revert.hidden; syncMaskHide();
      }
    }
  };
  el.canvasarea.addEventListener('pointerdown', e => {
    const first = zPointers.size === 0;
    zPointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (first) {
      maskGesture = startMaskGesture({
        masking: verb === 'mask' && !!maskCanvas && maskPanelMode === 'paint',
        soft: maskSoft, hidden: maskHidden });
    }
    if (zPointers.size >= 2) {
      // Second finger: this is a pinch, never a stroke — cancel any stroke
      // in progress so the second finger doesn't paint a dot (update.js),
      // and revert any visibility change the first finger already made.
      // Reveal (2026-12-22): pinch must not paint either — the first
      // finger's dot/stroke rolls back to the gesture snapshot, undo
      // entry included, so the whole gesture leaves the reveal mask
      // exactly as it was. The tracker latch then bars the remaining
      // finger (2→1 lift, moves, lift) from painting or restoring.
      masking = false; _maskLastPt = null;
      revealPainting = false; _revealLastPt = null;
      rollbackRevealGesture();
      applyMaskGesture(maskGestureEvent(maskGesture,
        { phase: 'down', pointers: zPointers.size }));
      const [a, b] = [...zPointers.values()];
      zPinch = { d0: dist(a, b), mid0: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
                 scale0: zoomScale, tx0: zoomTx, ty0: zoomTy };
    } else if (verb === 'mask' && maskPanelMode === 'reveal'
        && revealPlan().ok && revealViewable() && revealCanvas) {
      // Reveal arming: one pointer on the bound result. Snapshot the
      // reveal mask first so a pinch conversion can roll the stroke
      // back whole (see above); no mask-visibility act happens here.
      revealPainting = true; _revealLastPt = null;
      revealGestureSnapshot = copyCanvas(revealCanvas);
      pushRevealUndo(); revealGestureUndoPushed = true;
      el.canvasarea.setPointerCapture(e.pointerId);
      revealStroke(e);
    } else if (verb === 'mask' && maskPanelMode === 'paint' && !!maskCanvas) {
      // Mask arming, ported from update.js: one pointer, mask section open.
      // No visibility change here (2026-12-22): pointerdown is not yet a
      // stroke — a second finger makes it a pinch, and pinch/pan must not
      // change mask visibility at all. Showing a hidden mask and
      // restoring opacity both wait for the proven stroke (move /
      // tap-stroke lift) via the gesture tracker.
      masking = true; _maskLastPt = null;
      pushMaskUndo();
      el.canvasarea.setPointerCapture(e.pointerId);
      maskStroke(e);
    }
  });
  el.canvasarea.addEventListener('pointermove', e => {
    const p = zPointers.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (zPointers.size >= 2 && zPinch) {
      const [a, b] = [...zPointers.values()];
      const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      zoomScale = pinchScale(zPinch.scale0, zPinch.d0, dist(a, b));
      zoomTx = zPinch.tx0 + (m.x - zPinch.mid0.x);
      zoomTy = zPinch.ty0 + (m.y - zPinch.mid0.y);
      clampZoomPan(); applyZoom();
    } else if (zPointers.size === 1 && zoomScale > 1 && !masking && !revealPainting) {
      // Pan: latch conversion so this gesture (incl. the remaining
      // finger after a pinch, and its lift) can never restore — and
      // never paint: any reveal stroke this gesture began rolls back.
      applyMaskGesture(maskGestureEvent(maskGesture, { phase: 'pan' }));
      rollbackRevealGesture();
      zoomTx += dx; zoomTy += dy;
      clampZoomPan(); applyZoom();
    } else if (zPointers.size === 1 && revealPainting) {
      // Proven reveal stroke: paints the composite only. The tracker
      // was armed with masking=false in reveal mode, so no mask
      // visibility restore can fire from here.
      revealStroke(e);
    } else if (zPointers.size === 1 && masking) {
      applyMaskGesture(maskGestureEvent(maskGesture,
        { phase: 'move', pointers: zPointers.size, masking }));
      maskStroke(e);
    }
  });
  const zUp = e => {
    const act = maskGestureEvent(maskGesture,
      { phase: 'up', pointers: zPointers.size, masking });
    zPointers.delete(e.pointerId);
    // A stroke ends when its pointer lifts (update.js endMask).
    // A tap-stroke (down+up, never a pinch/pan) restores on lift; a
    // converted gesture's lifts (2→1, then the last finger) never do.
    applyMaskGesture(act);
    masking = false; _maskLastPt = null;
    revealPainting = false; _revealLastPt = null;
    if (zPointers.size === 0) {
      maskGesture = null;
      // Gesture over without conversion: the stroke stands, its undo
      // entry stays, the rollback snapshot is done.
      revealGestureSnapshot = null; revealGestureUndoPushed = false;
    }
    if (zPointers.size < 2) { zPinch = null; if (zoomScale <= 1.05) { zoomScale = 1; zoomTx = 0; zoomTy = 0; applyZoom(); } }
  };
  el.canvasarea.addEventListener('pointerup', zUp);
  el.canvasarea.addEventListener('pointercancel', zUp);
  el.canvasarea.addEventListener('wheel', e => {
    if (!stack) return;
    e.preventDefault();
    zoomAroundCursor(e.clientX, e.clientY, wheelScale(zoomScale, e.deltaY));
  }, { passive: false });

  // ── mask painting (masked-inpaint recipe) ──
  let masking = false;
  // The mask is paintable only while the Mask verb is active, a mask
  // canvas exists for the current source, and the overlay is not hidden
  // (can't paint what you can't see).
  function maskVisible() {
    return verb === 'mask' && !!maskCanvas && !maskHidden;
  }
  // Visible overlay: the mask itself is an offscreen canvas, so without
  // this the user would paint blind. Red tint, alpha = mask brightness,
  // drawn at low res (it's a guide) and stretched over the frame by CSS;
  // it lives inside the frame, so the zoom transform moves it for free.
  let maskViewTmp = null;
  function drawMaskView() {
    const mv = el.maskview;
    if (!mv) return;
    const show = verb === 'mask' && maskPanelMode === 'paint' && !!maskCanvas && !!stack && !maskHidden;
    mv.hidden = !show;
    if (!show) return;
    const OW = 320, OH = Math.max(1, Math.round(320 * maskCanvas.height / maskCanvas.width));
    if (!maskViewTmp) maskViewTmp = document.createElement('canvas');
    maskViewTmp.width = OW; maskViewTmp.height = OH;
    const tctx = maskViewTmp.getContext('2d');
    tctx.drawImage(maskCanvas, 0, 0, OW, OH);
    const src = tctx.getImageData(0, 0, OW, OH);
    mv.width = OW; mv.height = OH;
    const ctx = mv.getContext('2d');
    const out = ctx.createImageData(OW, OH);
    for (let i = 0; i < src.data.length; i += 4) {
      out.data[i] = 255; out.data[i + 1] = 64; out.data[i + 2] = 64;
      out.data[i + 3] = Math.round(src.data[i] * maskAlpha(maskSoft));
    }
    ctx.putImageData(out, 0, 0);
  }
  function initMaskForSource() {
    const srcEntry = stack && source(stack);
    if (!srcEntry) return;
    maskPainted = false; maskUndoStack = []; maskCanvas = null;
    const img = new Image();
    img.onload = () => {
      const mc = document.createElement('canvas');
      mc.width = img.naturalWidth; mc.height = img.naturalHeight;
      const ctx = mc.getContext('2d');
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, mc.width, mc.height);
      maskWhiteCount = 0;
      maskCanvas = mc;
      drawMaskView();
    };
    img.src = srcEntry.url;
  }
  // White-pixel count, maintained incrementally (studio eval §12): the old
  // maskHasWhite() re-scanned the whole canvas (O(W×H)) on every erase
  // move. The count is exact — every mutation goes through maskStroke
  // (bbox delta), mask-clear (zero), undo restore (full rescan, rare), or
  // initMaskForSource (blank canvas, zero) — so "any white" is just count > 0.
  function scanWhiteCount() {
    if (!maskCanvas) return 0;
    const data = maskCanvas.getContext('2d').getImageData(0, 0, maskCanvas.width, maskCanvas.height).data;
    let n = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i] > 0) n++;
    return n;
  }
  function maskHasWhite() {
    return !!maskCanvas && maskWhiteCount > 0;
  }
  function countWhiteIn(box) {
    if (!maskCanvas || box.w <= 0 || box.h <= 0) return 0;
    const data = maskCanvas.getContext('2d').getImageData(box.x, box.y, box.w, box.h).data;
    let n = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i] > 0) n++;
    return n;
  }
  function maskStroke(e) {
    if (!maskCanvas) return;
    // strokePoint maps through the frame's post-transform bounding
    // rect, so zoom/pan are accounted for (see studio-mask.js).
    const pt = strokePoint(e.clientX, e.clientY,
      el.frame.getBoundingClientRect(), maskCanvas.width, maskCanvas.height);
    if (!pt) return;
    const { x, y, sx } = pt;
    const ctx = maskCanvas.getContext('2d');
    const brush = parseInt(el.brush.value, 10) || 40;
    const lw = brush * sx;
    // Only the stroke's bounding box can change: count the white pixels
    // there before and after the draw, and adjust the running count by the
    // delta — O(brush²) per move instead of O(canvas). The box is expanded
    // by half the line width in both axes (plus 1px for antialiasing) so
    // it covers the round caps and the stroke fringe — the stroke is a
    // disc of radius lw/2 in canvas space, whatever the x/y scale ratio.
    const p0 = _maskLastPt || { x, y };
    const half = lw / 2 + 1;
    const bx = Math.max(0, Math.floor(Math.min(p0.x, x) - half));
    const by = Math.max(0, Math.floor(Math.min(p0.y, y) - half));
    const bx2 = Math.min(maskCanvas.width, Math.ceil(Math.max(p0.x, x) + half));
    const by2 = Math.min(maskCanvas.height, Math.ceil(Math.max(p0.y, y) + half));
    const box = { x: bx, y: by, w: bx2 - bx, h: by2 - by };
    const before = countWhiteIn(box);
    ctx.strokeStyle = maskMode === 'paint' ? '#fff' : '#000';
    ctx.lineWidth = lw;
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.beginPath();
    if (_maskLastPt) ctx.moveTo(_maskLastPt.x, _maskLastPt.y); else ctx.moveTo(x, y);
    ctx.lineTo(x, y); ctx.stroke();
    maskWhiteCount = Math.max(0, maskWhiteCount + countWhiteIn(box) - before);
    _maskLastPt = { x, y };
    maskPainted = maskMode === 'paint' ? true : maskHasWhite();
    drawMaskView();
  }
  function setMaskSoft(soft) {
    if (maskSoft === soft) return;
    maskSoft = soft;
    drawMaskView();
  }
  // Paint click alone does NOT restore opacity (2026-12-19): it only
  // arms the brush. The next actual stroke restores (see above) —
  // this deliberately supersedes the 2026-12-18 Paint-click restore.
  el['mask-paint'].addEventListener('click', () => { maskMode = 'paint'; });
  el['mask-erase'].addEventListener('click', () => { maskMode = 'erase'; });
  // Hide-mask toggle: hides only the overlay canvas — the mask data is
  // never cleared. Paint/Erase are disabled while hidden (clear
  // feedback); a proven canvas stroke turns the mask back on (see the
  // gesture tracker above — pinch/pan never do), and transfer-to-source
  // turns it back on too — the Hide toggle itself is the only other
  // writer of maskHidden.
  function syncMaskHide() {
    el['mask-hide'].textContent = maskHidden ? '👁 Show mask' : '👁 Hide mask';
    el['mask-hide'].setAttribute('aria-pressed', String(maskHidden));
    el['mask-paint'].disabled = maskHidden && maskPanelMode === 'paint';
    el['mask-erase'].disabled = maskHidden && maskPanelMode === 'paint';
    drawMaskView();
  }
  // Turn the mask overlay back on (2026-11-29): clears an explicit Hide
  // without touching the mask data.
  function showMask() {
    if (!maskHidden) return;
    maskHidden = false;
    syncMaskHide();
  }
  el['mask-hide'].addEventListener('click', () => { maskHidden = !maskHidden; syncMaskHide(); });
  el['mask-clear'].addEventListener('click', () => {
    if (!maskCanvas) return;
    pushMaskUndo();
    const ctx = maskCanvas.getContext('2d');
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, maskCanvas.width, maskCanvas.height);
    maskPainted = false;
    maskWhiteCount = 0;
    drawMaskView();
  });
  function pushMaskUndo() {
    if (!maskCanvas) return;
    maskUndoStack.push(maskCanvas.toDataURL('image/png'));
    if (maskUndoStack.length > 20) maskUndoStack.shift();
    el['mask-undo'].disabled = false;
  }
  el['mask-undo'].addEventListener('click', () => {
    const url = maskUndoStack.pop();
    if (!url || !maskCanvas) return;
    const img = new Image();
    img.onload = () => {
      const ctx = maskCanvas.getContext('2d');
      ctx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
      ctx.drawImage(img, 0, 0);
      maskWhiteCount = scanWhiteCount();
      maskPainted = maskHasWhite();
      el['mask-undo'].disabled = maskUndoStack.length === 0;
      drawMaskView();
    };
    img.src = url;
  });

  // Keep the current mask as the "last used" one. Called when a mask run
  // starts (that mask was used) and before the painted mask is dropped
  // (new working image, cleared canvas, history move). A blank mask never
  // overwrites a real one. The mask is NOT auto-applied to the next image.
  function captureLastMask(dataUrl) {
    if (!maskCanvas) return;
    const kept = captureLast(maskWhiteCount, maskCanvas.width, maskCanvas.height,
      dataUrl || (maskWhiteCount > 0 ? maskCanvas.toDataURL('image/png') : ''));
    if (!kept) return;
    lastMask = kept;
    syncLastMaskBtn();
  }
  function syncLastMaskBtn() {
    el['mask-last'].disabled = !lastMask;
    el['mask-last'].title = lastMaskNote(lastMask);
  }
  // Re-apply onto the CURRENT mask canvas, same size only (Update's rule).
  // Undoable like a fresh paint: the mask it replaces goes on the undo
  // stack first. Un-hides the mask so the restored shape is visible.
  el['mask-last'].addEventListener('click', () => {
    const plan = planReapply(lastMask,
      maskCanvas ? { width: maskCanvas.width, height: maskCanvas.height } : null);
    if (!plan.ok) { say(plan.msg, true); return; }
    const mc = maskCanvas, src = lastMask.dataUrl;
    const img = new Image();
    img.onload = () => {
      if (mc !== maskCanvas) return;          // working image changed while decoding
      pushMaskUndo();
      const ctx = mc.getContext('2d');
      ctx.clearRect(0, 0, mc.width, mc.height);
      ctx.drawImage(img, 0, 0);
      maskWhiteCount = scanWhiteCount();
      maskPainted = maskHasWhite();
      if (maskHidden) { maskHidden = false; syncMaskHide(); } else drawMaskView();
      say(plan.msg);
    };
    img.src = src;
  });
  syncLastMaskBtn();

  // ── reveal-original brush (2026-12-22, Alexander) ─────────────────
  // Paint over the latest run's result to reveal the pre-run original
  // through it; erase brings the result back; Commit flattens the mix
  // INTO that result (same path/candidate, no History entry, no extra
  // provenance record — still B, provenance at save). Bound to one
  // run's (snapshot, result) pair: other candidates and History
  // entries are never revealable. Live composite on the revealview
  // canvas while painting; commit flatten uses the exact pure math
  // (compositeRevealPixels + blurMaskValues in studio-mask.js).
  function copyCanvas(src) {
    const c = document.createElement('canvas');
    c.width = src.width; c.height = src.height;
    c.getContext('2d').drawImage(src, 0, 0);
    return c;
  }
  function revealPlan() {
    return planReveal({
      boundPath: revealCtx ? revealCtx.boundPath : null,
      previewedPath: previewed ? previewed.path : null,
      source: revealCtx ? revealCtx.sourceSize : null,
      result: revealCtx ? revealCtx.resultSize : null,
      noneMsg: revealCtx ? revealCtx.noneMsg : null,
    });
  }
  function revealViewable() {
    return !histView && refMode === 'result' && !splitOn;
  }
  function revealHasPaint() {
    if (!revealCanvas) { revealPaintedFlag = false; return false; }
    const data = revealCanvas.getContext('2d')
      .getImageData(0, 0, revealCanvas.width, revealCanvas.height).data;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i] > 0) { revealPaintedFlag = true; return true; }
    }
    revealPaintedFlag = false;
    return false;
  }
  // Uncommitted painting must never be silently lost or saved around:
  // save / promote / a new run refuse until Commit or Discard.
  function revealBlocks(action) {
    if (!revealPaintedFlag || !revealHasPaint()) return false;
    say(`uncommitted reveal painting — Commit or Discard it before ${action}`, true);
    return true;
  }
  // Snapshot point: the pre-run working image, captured at Generate /
  // mask-run time (before the run), decoded immediately so a later
  // blob-URL revoke cannot strand it. Bound to the result on landing;
  // a failed run leaves the previous context untouched.
  function captureRevealSnapshot(entry) {
    if (!entry || !entry.url) return null;
    const snap = { sourceUrl: entry.url, sourcePath: entry.path || null,
                   sourceImg: new Image(), sourceSize: null };
    snap.sourceImg.onload = () => {
      snap.sourceSize = { width: snap.sourceImg.naturalWidth,
                          height: snap.sourceImg.naturalHeight };
      if (revealCtx && revealCtx.sourceImg === snap.sourceImg) {
        revealCtx.sourceSize = snap.sourceSize;
        syncRevealUI();
      }
    };
    snap.sourceImg.src = entry.url;
    return snap;
  }
  function bindRevealContext(snapshot, cand, noneMsg) {
    revealCanvas = null; revealUndoStack = []; revealPaintedFlag = false;
    revealPainting = false; _revealLastPt = null;
    revealGestureSnapshot = null; revealGestureUndoPushed = false;
    if (!snapshot || !cand || !cand.path) {
      revealCtx = { boundPath: null, noneMsg: noneMsg || null,
                    sourceSize: null, resultSize: null };
      syncRevealUI();
      return;
    }
    const ctx = {
      boundPath: cand.path, boundUrl: cand.url, noneMsg: null,
      sourceUrl: snapshot.sourceUrl, sourcePath: snapshot.sourcePath,
      sourceImg: snapshot.sourceImg, sourceSize: snapshot.sourceSize,
      resultImg: new Image(), resultSize: null,
    };
    revealCtx = ctx;
    ctx.resultImg.onload = () => {
      if (revealCtx !== ctx) return;
      ctx.resultSize = { width: ctx.resultImg.naturalWidth,
                         height: ctx.resultImg.naturalHeight };
      ensureRevealCanvas();
      syncRevealUI();
    };
    ctx.resultImg.src = cand.url;
    syncRevealUI();
  }
  function clearRevealContext(warn) {
    if (warn && revealPaintedFlag && revealHasPaint()) {
      say('reveal painting dropped — the working image changed before Commit', true);
    }
    revealCtx = null; revealCanvas = null; revealUndoStack = [];
    revealPaintedFlag = false; revealPainting = false; _revealLastPt = null;
    revealGestureSnapshot = null; revealGestureUndoPushed = false;
    syncRevealUI();
  }
  function ensureRevealCanvas() {
    if (!revealCtx || !revealCtx.resultSize) return;
    const { width, height } = revealCtx.resultSize;
    if (revealCanvas && revealCanvas.width === width
        && revealCanvas.height === height) return;
    revealCanvas = document.createElement('canvas');
    revealCanvas.width = width; revealCanvas.height = height;
    const c = revealCanvas.getContext('2d');
    c.fillStyle = '#000'; c.fillRect(0, 0, width, height);
    revealUndoStack = []; revealPaintedFlag = false;
  }
  function syncRevealUI(draw = true) {
    if (!el['reveal-status']) return;
    const reveal = maskPanelMode === 'reveal';
    el['mask-panel-paint'].classList.toggle('on', !reveal);
    el['mask-panel-reveal'].classList.toggle('on', reveal);
    el['mask-panel-paint'].setAttribute('aria-pressed', String(!reveal));
    el['mask-panel-reveal'].setAttribute('aria-pressed', String(reveal));
    el['mask-paint-tools'].hidden = reveal;
    el['reveal-tools'].hidden = !reveal;
    el['mask-paint'].classList.toggle('on', maskMode === 'paint');
    el['mask-erase'].classList.toggle('on', maskMode === 'erase');
    el['mask-paint'].disabled = maskHidden && !reveal;
    el['mask-erase'].disabled = maskHidden && !reveal;
    el['reveal-feather-val'].textContent = `${revealFeather}px`;
    el['reveal-opacity-val'].textContent = `${Math.round(revealOpacity * 100)}%`;
    const plan = revealPlan();
    el['reveal-status'].textContent = plan.ok && !revealViewable()
      ? 'Reveal paints the Result view of the latest result — leave History viewing / compare and view that result to paint.'
      : plan.msg;
    el['reveal-commit'].disabled = !plan.ok || !revealViewable() || revealCommitting;
    el['reveal-discard'].disabled = !revealPaintedFlag;
    el['reveal-undo'].disabled = revealUndoStack.length === 0;
    drawMaskView();
    if (draw) drawRevealView();
  }
  function drawRevealView() {
    const rv = el.revealview;
    if (!rv) return;
    const plan = revealPlan();
    const show = verb === 'mask' && maskPanelMode === 'reveal' && plan.ok && revealViewable()
      && !!revealCanvas && !!revealCtx.resultImg && !!revealCtx.sourceImg
      && revealCtx.resultImg.complete && revealCtx.sourceImg.complete;
    rv.hidden = !show;
    if (!show) return;
    // Live composite, capped long side (the commit flatten is full
    // resolution): result under, original through the painted mask
    // (feather = blur on the mask alpha), opacity over the whole.
    const { width: W, height: H } = revealCtx.resultSize;
    const scale = Math.min(1, 1600 / Math.max(W, H));
    const vw = Math.max(1, Math.round(W * scale));
    const vh = Math.max(1, Math.round(H * scale));
    rv.width = vw; rv.height = vh;
    const ctx = rv.getContext('2d');
    ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
    ctx.drawImage(revealCtx.resultImg, 0, 0, vw, vh);
    if (!revealTmp) revealTmp = document.createElement('canvas');
    revealTmp.width = vw; revealTmp.height = vh;
    const tctx = revealTmp.getContext('2d');
    tctx.globalCompositeOperation = 'source-over'; tctx.globalAlpha = 1;
    tctx.drawImage(revealCtx.sourceImg, 0, 0, vw, vh);
    tctx.globalCompositeOperation = 'destination-in';
    try { tctx.filter = revealFeather ? `blur(${revealFeather * scale}px)` : 'none'; }
    catch { /* filter unsupported: live edge crisp, commit still feathers */ }
    tctx.drawImage(revealCanvas, 0, 0, vw, vh);
    try { tctx.filter = 'none'; } catch { /* ignore */ }
    ctx.globalAlpha = revealOpacity;
    ctx.drawImage(revealTmp, 0, 0);
    ctx.globalAlpha = 1;
  }
  function revealStroke(e) {
    if (!revealCanvas) return;
    // Same mapping as maskStroke: post-transform rect, so a zoomed
    // stroke lands where the finger is (see strokePoint).
    const pt = strokePoint(e.clientX, e.clientY,
      el.frame.getBoundingClientRect(), revealCanvas.width, revealCanvas.height);
    if (!pt) return;
    const { x, y, sx } = pt;
    const ctx = revealCanvas.getContext('2d');
    const brush = parseInt(el.brush.value, 10) || 40;
    ctx.strokeStyle = maskMode === 'paint' ? '#fff' : '#000';
    ctx.lineWidth = brush * sx;
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.beginPath();
    if (_revealLastPt) ctx.moveTo(_revealLastPt.x, _revealLastPt.y);
    else ctx.moveTo(x, y);
    ctx.lineTo(x, y); ctx.stroke();
    _revealLastPt = { x, y };
    if (maskMode === 'paint') revealPaintedFlag = true;
    drawRevealView();
    syncRevealUI(false);
  }
  function pushRevealUndo() {
    if (!revealCanvas) return;
    revealUndoStack.push(revealCanvas.toDataURL('image/png'));
    if (revealUndoStack.length > 20) revealUndoStack.shift();
  }
  // Pinch/pan conversion rollback: the gesture leaves the reveal mask
  // (and its undo stack) exactly as before the first finger landed.
  function rollbackRevealGesture() {
    if (!revealGestureSnapshot || !revealCanvas) return;
    const ctx = revealCanvas.getContext('2d');
    ctx.clearRect(0, 0, revealCanvas.width, revealCanvas.height);
    ctx.drawImage(revealGestureSnapshot, 0, 0);
    if (revealGestureUndoPushed) revealUndoStack.pop();
    revealGestureSnapshot = null; revealGestureUndoPushed = false;
    revealHasPaint();
    syncRevealUI();
  }
  function setMaskPanelMode(mode) {
    maskPanelMode = mode === 'reveal' ? 'reveal' : 'paint';
    if (maskPanelMode === 'reveal') ensureRevealCanvas();
    syncRevealUI();
  }
  el['mask-panel-paint'].addEventListener('click', () => setMaskPanelMode('paint'));
  el['mask-panel-reveal'].addEventListener('click', () => setMaskPanelMode('reveal'));
  // Brush toggle visual state (the maskMode handlers above stay the
  // single writers of maskMode; these only repaint the toggle).
  el['mask-paint'].addEventListener('click', () => syncRevealUI(false));
  el['mask-erase'].addEventListener('click', () => syncRevealUI(false));
  el['reveal-feather'].addEventListener('input', () => {
    revealFeather = clampRevealFeather(el['reveal-feather'].value);
    syncRevealUI();
  });
  el['reveal-opacity'].addEventListener('input', () => {
    revealOpacity = clampRevealOpacity(el['reveal-opacity'].value / 100);
    syncRevealUI();
  });
  el['reveal-undo'].addEventListener('click', () => {
    const url = revealUndoStack.pop();
    if (!url || !revealCanvas) return;
    const img = new Image();
    img.onload = () => {
      const ctx = revealCanvas.getContext('2d');
      ctx.clearRect(0, 0, revealCanvas.width, revealCanvas.height);
      ctx.drawImage(img, 0, 0);
      revealHasPaint();
      syncRevealUI();
    };
    img.src = url;
  });
  el['reveal-discard'].addEventListener('click', () => {
    // Discard abandons the reveal mask only — result untouched, no
    // server write, no History/provenance trace.
    if (revealCanvas) {
      const ctx = revealCanvas.getContext('2d');
      ctx.fillStyle = '#000';
      ctx.fillRect(0, 0, revealCanvas.width, revealCanvas.height);
    }
    revealUndoStack = []; revealPaintedFlag = false;
    syncRevealUI();
    say('reveal discarded — result untouched');
  });
  el['reveal-commit'].addEventListener('click', async () => {
    const gate = planRevealCommit({
      boundPath: revealCtx ? revealCtx.boundPath : null,
      previewedPath: previewed ? previewed.path : null,
      painted: revealHasPaint(),
    });
    if (!gate.ok) { say(gate.msg, true); syncRevealUI(false); return; }
    if (revealCommitting) return;
    revealCommitting = true; syncRevealUI(false);
    try {
      const { width: W, height: H } = revealCtx.resultSize;
      const px = img => {
        const c = document.createElement('canvas');
        c.width = W; c.height = H;
        // Source scaled to the result frame when resized (same aspect
        // only — planReveal refused the rest): feature-aligned.
        c.getContext('2d').drawImage(img, 0, 0, W, H);
        return c.getContext('2d').getImageData(0, 0, W, H).data;
      };
      const resultPx = px(revealCtx.resultImg);
      const sourcePx = px(revealCtx.sourceImg);
      const maskData = revealCanvas.getContext('2d')
        .getImageData(0, 0, W, H).data;
      const maskVals = new Float32Array(W * H);
      for (let i = 0, p = 0; p < W * H; i += 4, p++) maskVals[p] = maskData[i];
      const feathered = blurMaskValues(maskVals, W, H, revealFeather);
      const out = compositeRevealPixels(resultPx, sourcePx, feathered, revealOpacity);
      const flat = document.createElement('canvas');
      flat.width = W; flat.height = H;
      flat.getContext('2d').putImageData(new ImageData(out, W, H), 0, 0);
      const dataUrl = flat.toDataURL('image/png');
      const r = await fetch('/api/update/reveal-commit', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ render_path: revealCtx.boundPath, image_b64: dataUrl }),
      });
      if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
      // Flatten in place: same candidate identity/path everywhere it
      // is shown — preview, strip, History entry — only bytes change.
      // No pushRender/recordLandedInHistory, no provenance call.
      const path = revealCtx.boundPath;
      if (previewed && previewed.path === path) previewed.url = dataUrl;
      previewUrl = dataUrl;
      cands.updateUrl(path, dataUrl);
      if (stack) {
        const entry = stack.entries.find(en => en.path === path);
        if (entry) {
          if (entry.url && entry.url.startsWith('blob:')) URL.revokeObjectURL(entry.url);
          entry.url = dataUrl;
        }
      }
      revealCtx.boundUrl = dataUrl;
      const img = new Image();
      img.onload = () => { if (revealCtx) { revealCtx.resultImg = img; syncRevealUI(); } };
      img.src = dataUrl;
      // Fresh reveal mask over the committed mix: painting again
      // reveals more original; erase now brings back the committed
      // mix, not the pre-commit result — that is what flatten means.
      if (revealCanvas) {
        const ctx = revealCanvas.getContext('2d');
        ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
      }
      revealUndoStack = []; revealPaintedFlag = false;
      renderCandidates(); renderHistory(); showResult();
      // Bytes at this path changed: refresh HTTP/thumb caches so a
      // later promote/save view cannot resurrect the pre-commit image.
      try { await fetch(galleryFileUrl(path), { cache: 'reload' }); } catch { /* tmp renders may not be gallery-addressable */ }
      try { await fetch(`/api/gallery/thumb?path=${encodeURIComponent(path)}`, { cache: 'reload' }); } catch { /* best-effort */ }
      showToast('Reveal committed into this result');
      say('reveal committed — the mix is now this result (same candidate; provenance writes at save)');
    } catch (err) {
      say(`reveal commit failed: ${err.message} — painting kept`, true);
    }
    revealCommitting = false;
    syncRevealUI();
  });
  syncRevealUI();

  // ── rail verb switching: hidden + aria only; never a fetch, never a
  // store touch (chunk-A pin contract) ──
  function showVerb(v) {
    // Link sync: leaving a Generate/Mask verb for the other copies
    // the linked stack/prompt across (from the last link verb, so a
    // Provenance detour cannot skip it). Off = isolation.
    if ((v === 'generate' || v === 'mask') && lastLinkVerb !== v) {
      applyLinkSync(lastLinkVerb, v);
      lastLinkVerb = v;
    }
    verb = v;
    activateVerbState(v);
    if (el.promptdrawer.classList.contains('open')) {
      el['promptdrawer-text'].value = (v === 'mask' ? el.mprompt : el.prompt).value;
    }
    for (const b of panel.querySelectorAll('.st-verbswitch button')) {
      const on = b.dataset.verb === v;
      b.classList.toggle('on', on);
      b.setAttribute('aria-selected', String(on));
    }
    for (const p of panel.querySelectorAll('.st-verbpanel')) p.hidden = p.dataset.panel !== v;
    el['shared-lp'].hidden = v === 'provenance';
    if (v !== 'provenance') { loadPresets(); renderLoras(); }
    setRunLabel();
    // The Provenance panel reads the store lazily — render it on open, or
    // it shows whatever was last rendered (studio eval §2).
    if (v === 'provenance') renderProvenance();
    // Entering Mask with a working image and no mask yet builds a fresh
    // blank one for the source; an existing painted mask is kept — the
    // mask only resets when the source changes (see openWorking).
    if (v === 'mask' && stack && !maskCanvas) initMaskForSource();
    // The mask overlay only shows on the Mask verb; hide it when leaving,
    // show it when returning. Reveal composite/status follow the same rule.
    drawMaskView();
    syncRevealUI();
    // Phone two-mode: the canvas-mode rail height differs per verb
    // (workflow row / brush row / provenance list), so the stage box
    // changes with the tab — refit once layout settles.
    if (typeof matchMedia === 'function' && matchMedia('(max-width: 900px)').matches) requestAnimationFrame(fitFrame);
  }
  function setRunLabel() {
    el.runbtn.textContent =
      verb === 'generate' ? `⚡ Generate · batch ${batch}` :
      verb === 'mask' ? '🎭 Run mask edit' : '🧬 Info only';
  }
  panel.querySelector('.st-verbswitch').addEventListener('click', e => {
    const b = e.target.closest('[data-verb]');
    if (b) showVerb(b.dataset.verb);
  });
  // Blur-and-fire (2026-12-19 prompt-focus hitbox): with a prompt
  // box focused, the first tap on Generate was spent blurring /
  // dismissing the keyboard; the dvh-sized rail + prompt drawer
  // shift as it goes, so the button moves between pointerdown and
  // pointerup and the click synthesizes elsewhere (or nowhere) —
  // Generate only fired on a second tap, after a click elsewhere
  // had already blurred the prompt. Fix: when a prompt field holds
  // focus, capture the pointer on the button at pointerdown, blur
  // the prompt ourselves, and fire on pointerup (still inside the
  // button) in the same motion; the trailing click is suppressed
  // so it can never double-fire. Unfocused taps and keyboard
  // activation keep the plain click path untouched.
  function wireRunButton(btn, action) {
    let armedPointer = null, suppressClick = false;
    btn.addEventListener('pointerdown', e => {
      suppressClick = false;   // a fresh press is never the trailing click
      const ae = document.activeElement;
      if (btn.disabled || !ae
          || ![el.prompt, el.mprompt, el['promptdrawer-text']].includes(ae)) return;
      armedPointer = e.pointerId;
      try { btn.setPointerCapture(e.pointerId); } catch { /* capture is best-effort */ }
      if (ae === el['promptdrawer-text']) el.promptdrawer.classList.remove('open');
      ae.blur();
    });
    btn.addEventListener('pointerup', e => {
      if (armedPointer === null || e.pointerId !== armedPointer) return;
      armedPointer = null;
      suppressClick = true;
      const r = btn.getBoundingClientRect();
      const inside = !r.width || (e.clientX >= r.left && e.clientX <= r.right
        && e.clientY >= r.top && e.clientY <= r.bottom);
      if (inside && !btn.disabled) action();
    });
    btn.addEventListener('pointercancel', e => {
      if (e.pointerId === armedPointer) armedPointer = null;
    });
    btn.addEventListener('click', () => {
      if (suppressClick) { suppressClick = false; return; }
      action();
    });
  }
  wireRunButton(el.runbtn, () => {
    if (verb === 'generate') generate();
    else if (verb === 'mask') runMask();
    else showVerb('provenance');
  });

  // ── comprehensive save module (decision §7.1): one wiring, three
  // targets, present in the expanded rail AND the fullscreen overlay.
  // save-over / save-new act on the viewed stack entry vs the stack
  // original (the working image at load); Library promotes via
  // save-family — the same endpoints Update used, now one component.
  function wireSaveBars() {
    for (const bar of panel.querySelectorAll('.st-savebar')) {
      bar.addEventListener('click', e => {
        const b = e.target.closest('[data-save]');
        if (b) saveAs(b.dataset.save);
      });
    }
  }
  // Work-tag save-time carry (step 2 MVP). resolveWorkTagCarry returns:
  //   null                 — operator cancelled the prompt (save aborts)
  //   {found, kept}        — found = tags in the lineage; kept = subset to
  //                          carry (default ALL). Empty lineage never shows
  //                          UI (non-intrusion rule). The prompt mirrors the
  //                          design note: "This image carries: X, Y. Remove
  //                          any?" — checkboxes default ON, one Confirm click.
  async function resolveWorkTagCarry(...paths) {
    // fetchTagsBatch throws on read failure (work-tag erasure fix): a
    // failed lineage read must not read as "no tags to carry". Show it,
    // abort the save — the operator can retry.
    let byPath;
    try {
      byPath = await fetchTagsBatch(paths);
    } catch (err) {
      say(`work-tag read failed: ${err.message}`, true);
      return null;
    }
    const tagsByPath = new Map([...byPath].map(([p, v]) => [p, v.tags]));
    let found = collectLineageTags(tagsByPath);
    // Queue context owns ALL work tags on the item: the panel chips
    // already decided resolve/keep, and completion clears resolved /
    // transfers kept onto the saved file — the carry prompt must not
    // ask again or re-tag the saved file behind the chips' back.
    const qctx = getQueueContext();
    if (queueContextApplies(qctx, { route: 'studio', ...queueProbe() })) {
      return { found: [], kept: [] };
    }
    if (!found.length) return { found: [], kept: [] };   // zero new UI
    const kept = new Set(found);
    const msg = `This image carries: ${found.join(', ')}.
Uncheck any that are addressed; the save keeps the rest.`;
    const body = document.createElement('div');
    body.style.cssText = 'display:flex;flex-direction:column;gap:8px;font-size:13px;color:#e0e0f0;';
    const note = document.createElement('div');
    note.textContent = msg;
    body.appendChild(note);
    for (const t of found) {
      const lab = document.createElement('label');
      lab.style.cssText = 'display:flex;align-items:center;gap:8px;min-height:44px;cursor:pointer;';
      const cb = document.createElement('input');
      cb.type = 'checkbox'; cb.checked = true;
      cb.addEventListener('change', () => {
        if (cb.checked) kept.add(t); else kept.delete(t);
      });
      lab.append(cb, document.createTextNode(t));
      body.appendChild(lab);
    }
    // No native multi-choice: build a small modal sheet (click-only).
    const result = await new Promise(resolve => {
      const overlay = document.createElement('div');
      overlay.style.cssText = 'position:fixed;inset:0;z-index:400;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
      const sheet = document.createElement('div');
      sheet.style.cssText = 'background:#2d2d44;border:1px solid #5a5a7a;border-radius:12px;padding:16px;max-width:380px;width:min(92vw,380px);';
      sheet.appendChild(body);
      const bar = document.createElement('div');
      bar.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;margin-top:12px;';
      const cancel = document.createElement('button');
      cancel.type = 'button'; cancel.textContent = 'Cancel save';
      cancel.className = 'ee-btn';
      cancel.style.cssText = 'min-height:44px;min-width:44px;';
      const done = document.createElement('button');
      done.type = 'button'; done.textContent = 'Save'; done.className = 'ee-btn primary';
      done.style.cssText = 'min-height:44px;min-width:88px;';
      cancel.addEventListener('click', () => { overlay.remove(); resolve(null); });
      done.addEventListener('click', () => { overlay.remove(); resolve({ found, kept: [...kept] }); });
      bar.append(cancel, done);
      sheet.appendChild(bar);
      overlay.appendChild(sheet);
      document.body.appendChild(overlay);
    });
    return result;
  }

  // Apply the carry decision to the destination: set kept tags; for
  // save-over (destPath === a lineage path that carried tags) drop the
  // unchecked ones. Never touches FaceCycle here — that clear belongs to
  // FaceCycle processing (step 4 hook lives in the FaceCycle save path).
  async function applyWorkTagCarry(destPath, carry) {
    if (!carry || !carry.found.length) return;   // no tags anywhere: nothing happens
    const kept = carry.kept || [];
    for (const t of carry.found) {
      if (kept.includes(t)) continue;
      try { await removeTag(destPath, t); } catch { /* report-only */ }
    }
    if (kept.length) {
      try { await setTags(destPath, kept); } catch { /* report-only */ }
    }
  }

  function updateSaveButtons() {
    const ok = !!(stack && saveable(stack) && stack.entries[0].path);
    for (const bar of panel.querySelectorAll('.st-savebar')) {
      for (const b of bar.querySelectorAll('[data-save]')) b.disabled = !ok;
    }
    refreshQueueUI();
  }
  async function saveAs(kind) {
    if (revealBlocks('saving')) return;
    // Promote gate (queue mode): Save to Library is itself a promote,
    // so any tag kept queued disables it — panel and overlay alike.
    if (kind === 'library') {
      const qctx = getQueueContext();
      if (queueContextApplies(qctx, { route: 'studio', ...queueProbe() })) {
        const keep = splitTagStates(qctx.tagStates || {}).keep;
        if (keep.length) {
          say(`still needs work: ${keep.join(', ')} kept queued — `
            + 'Save to Library is off until every tag resolves', true);
          return;
        }
      }
    }
    const s = stack;
    if (!s || !saveable(s)) { say('nothing saveable on the canvas — run or promote first', true); return; }
    // Save acts on what the canvas shows (§10 review 12:34): a viewed
    // candidate if one is up, else the stack top. A viewed candidate with
    // no server path (a mask run whose render failed to store) can't save.
    const entry = (previewed && previewed.path) ? { path: previewed.path, name: previewed.path.split('/').pop() } : current(s);
    const orig = s.entries[0];
    if (!orig.path) { say('original source has no server path', true); return; }
    // Work-tag lineage check (step 2 MVP): non-intrusion rule — this is a
    // silent fetch unless tags exist somewhere in the lineage; only then
    // does the save-time prompt appear. Default keeps ALL tags; the saved
    // file inherits the kept ones (design note Lifecycle). FaceCycle is
    // never touched here — its auto-clear belongs to FaceCycle processing
    // itself (step 4 hook: after a face-cycle save, removeTag(FaceCycle)).
    const wtCarry = await resolveWorkTagCarry(orig.path, entry.path,
      ...ancestry(s, s.idx).map(e2 => e2.path).filter(Boolean));
    if (wtCarry === null) return;   // operator cancelled the tag prompt
    try {
      if (kind === 'over') {
        // Two-named confirm (2026-11-27): the old text named only the
        // file being overwritten — while viewing an older entry (e.g.
        // Before) it was easy to save over the wrong one. Name both.
        if (!confirm(`Overwrite ${orig.name} with ${entry.name}?\nNo new file will be created.`)) return;
        const r = await fetch('/api/update/save-back', { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ render_path: entry.path, source_path: orig.path }) });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
        const d = await r.json();
        // Save-over replaces the bytes at the original's path — if the
        // prepared img2img input was cached for that path, it is stale
        // (studio eval §9): drop it so the next run re-prepares.
        if (d.overwritten === inputParent) { inputName = null; inputParent = null; inputDims = null; inputTs = null; }
        showToast(`Saved over ${d.overwritten}`);
        announceGalleryFiles({ updated: [{ path: d.overwritten }] });
        say(`saved over ${d.overwritten} (${d.bytes} bytes)`);
        await applyWorkTagCarry(d.overwritten, wtCarry);   // path unchanged — removals only
        await queueCompleteAfterSave(
          { path: d.overwritten, root: 'gallery' }, d.overwritten);
        // Targeted refresh (2026-11-27): the bytes changed — make the
        // browser cache and the stack entry show them. Failures only
        // report; the save stands.
        await refreshOverwritten(orig);
      } else if (kind === 'new') {
        const r = await fetch('/api/update/save-new', { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ render_path: entry.path, source_path: orig.path }) });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
        const d = await r.json();
        showToast('Saved as new file');
        announceGalleryFiles({ added: [{ path: d.new_path }] });
        say(`saved as new file — ${d.new_path}`);
        await applyWorkTagCarry(d.new_path, wtCarry);   // lineage carry onto the new file
        await queueCompleteAfterSave(
          { path: d.new_path, root: 'gallery' }, d.new_path);
      } else {
        const picked = await askTag({ title: 'Save to Library — tag/project:',
          def: loadTagMemory().recent[0] || 'zengosoft', okLabel: 'Save' });
        if (picked === null) return;   // cancel aborts (the old prompt() saved anyway)
        const tag = cleanName(picked) || 'zengosoft';
        const r = await fetch('/api/update/save-family', { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            render_path: entry.path, original_path: orig.path, tag,
            // Intermediates are the viewed entry's ANCESTRY (parent
            // walk), not the flat slice(1, idx): a render branched from
            // B lists B only — the old slice wrongly listed a sibling
            // branch (e.g. C) as an intermediate of D.
            intermediates: ancestry(s, s.idx).map(e2 => e2.path).filter(Boolean),
            recipe: entry.recipe || null, masked: !!entry.masked,
          }) });
        if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
        const d = await r.json();
        recordTag(tag);
        clearRevealContext(false);   // render moved to Library; bound path is gone
        showToast('Saved to Library');
        // Final + travelling original land in Library; the render
        // leaves the Gallery (promote-move), original is copied.
        announceLibraryFiles({ added: [{ path: d.final },
                                       ...(d.original ? [{ path: d.original }] : [])] });
        if (entry.path) announceGalleryFiles({ removed: [{ path: entry.path }] });
        say(`saved — final ${d.final} · original ${d.original} (family ${d.family_id})`);
        await applyWorkTagCarry(d.final, wtCarry);   // lineage carry onto the family final
        await queueCompleteAfterSave(
          { path: d.final, root: 'library' }, d.final);
      }
    } catch (err) {
      say(`save failed: ${err.message}`, true);
    }
  }
  // Targeted refresh of an overwritten file (2026-11-27): Save Over
  // replaces the bytes at the original's path, but the browser cache
  // still holds the old ones (/file max-age=3600, /thumb max-age=86400,
  // no cache-buster on either URL), and the stack's original entry
  // still holds the blob URL fetched before the save. So: re-fetch
  // the file with cache:'reload' — a fresh network fetch that also
  // stores the fresh response back into the HTTP cache, so the
  // Gallery grid (after a folder refresh), the viewer, and a Studio
  // reload all show the new bytes — rebuild the entry's blob URL
  // from those bytes, and refresh the thumbnail cache entry the same
  // way. The save stands even if this fails: it only reports.
  async function refreshOverwritten(orig) {
    try {
      const blob = await fetchWorkingBlob(orig.path, { reload: true });
      const first = stack && stack.entries[0];
      if (first && first.path === orig.path) {
        const old = first.url;
        first.url = URL.createObjectURL(blob);
        if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);
      }
      // Thumbnail cache entry for the same path (primary bank —
      // mirrors Gallery.thumbUrl for a primary item).
      try {
        const tr = await fetch(`/api/gallery/thumb?path=${encodeURIComponent(orig.path)}`, { cache: 'reload' });
        if (!tr.ok) say(`thumbnail refresh failed: ${tr.status}`, true);
      } catch (err) { say(`thumbnail refresh failed: ${err.message}`, true); }
      // Re-render so the canvas and the source slot show the fresh
      // bytes. A live preview already shows the saved render — and
      // showCurrent() nulls previewUrl — so while a preview is up the
      // canvas is left alone (the hidden layer picks up the fresh
      // entry URL the next time it renders); otherwise showCurrent
      // re-reads the entry URLs.
      renderCandidates();
      if (!previewed) showCurrent();
      // Ellie's review (PR #38): an open history pop-up or provenance
      // panel holds row images pointing at the (now revoked) blob —
      // re-render them so they pick up the fresh entry URL. Both
      // calls are safe when their panels are closed.
      renderHistory();   // history thumbs pick up the fresh entry URL
      refreshProvenanceIfOpen();
    } catch (err) {
      say(`refresh after save-over failed: ${err.message} — the file was saved; reload the tab to see the new image`, true);
    }
  }
  wireSaveBars();

  // ── candidate strip: docked + fullscreen overlay share one renderer ──
  // File picker → the shared import (image-clipboard.js): the upload→
  // set flow lives in exactly one place — paste and Claude's candidate
  // behavior call the same function.
  let filePick = null;
  function pickSource() {
    if (!filePick) {
      filePick = document.createElement('input');
      filePick.type = 'file'; filePick.accept = 'image/*';
      filePick.style.display = 'none';
      filePick.addEventListener('change', async () => {
        const f = filePick.files && filePick.files[0];
        // Clear up front: every exit (busy, error) leaves the picker
        // re-pickable, including picking the same file again.
        filePick.value = '';
        if (!f) return;
        // Same busy guard as the paste paths (2026-11-27): a mid-run file
        // pick replaces the stack under the completion handler.
        if (busy) return;
        say('uploading source…');
        try {
          const p = await importImageAsWorking(f, { name: f.name, origin: 'gallery-upload' });
          say(`working image: ${p}`);
        } catch (err) { say(`upload failed: ${err.message}`, true); }
      });
      panel.appendChild(filePick);
    }
    filePick.click();
  }
  // Reference 2 slot state (caps refs >= 2, 2026-12-03): the picked File
  // itself. Reference order is selection order — the working image is
  // reference 1, this slot is reference 2; no roles, no swap. The blob URL
  // is revoked on replace/clear, like every stack URL.
  function setRef2(v) {
    if (ref2 && ref2.url) URL.revokeObjectURL(ref2.url);
    ref2 = v;
    renderCandidates();
  }
  // Reference 2 upload: the picked file lands in the slot and is handed to
  // ComfyUI by prepareInput2 at run time — straight to the ComfyUI input
  // dir, never the working-image store. Same busy guard and same-file
  // re-pick as the source picker above.
  let filePick2 = null;
  function pickRef2() {
    if (!filePick2) {
      filePick2 = document.createElement('input');
      filePick2.type = 'file'; filePick2.accept = 'image/*';
      filePick2.style.display = 'none';
      filePick2.addEventListener('change', () => {
        const f = filePick2.files && filePick2.files[0];
        filePick2.value = '';
        if (!f) return;
        if (busy) return;   // same busy guard as pickSource: a mid-run pick changes the references under the run
        setRef2({ file: f, name: f.name || 'reference-2', url: URL.createObjectURL(f) });
        say(`reference 2: ${ref2.name}`);
      });
      panel.appendChild(filePick2);
    }
    filePick2.click();
  }
  // Advance the viewed candidate to the working image (multi-stage work):
  // the result becomes the source for the next mask edit. Explicit only —
  // never automatic — so several attempts at one fix stay possible.
  // History-preserving: the candidate is pushed onto the stack FIRST, so
  // openWorking's same-path guard keeps the version history (the comparer
  // keeps its before; earlier stages stay reachable) instead of rebuilding
  // a fresh single-entry stack. And the run source moves with it
  // (setViewedAsBase) — without that, the next run would still render
  // from the original. The painted mask belongs to the source, so it is
  // reset for the new working image.
  function promoteCandidate(c) {
    if (revealBlocks('promoting')) return;
    if (!c || !c.path) { say('nothing to use as source', true); return; }
    clearRevealContext(false);   // result becomes working image; reveal scope ends
    histView = null; el['hist-view'].hidden = true;
    const entry = { url: c.url, name: c.path.split('/').pop(), path: c.path,
      recipe: c.recipe || null, masked: !!c.masked };
    let prevStack = null;
    if (!stack) stack = createStack(entry);
    else if (stack.entries.some(en => en.path === c.path)) {
      stack = selectEntry(stack, stack.entries.findIndex(en => en.path === c.path));
    } else {
      prevStack = stack;
      stack = pushRender(stack, entry);
    }
    stack = setViewedAsBase(stack);
    splitOn = false; cmpPct = 100;
    showCurrent();
    // Ring cap (2026-11-27): pushRender trims the oldest renders past
    // 50 entries — revoke their blob URLs so they don't leak for the
    // session. Entries are shared by reference, so dropped = in prev,
    // not in new; the canvas has already swapped to the new entry, so
    // nothing displayed is ever revoked.
    if (prevStack) revokeStackUrls({ entries: prevStack.entries.filter(en => !stack.entries.includes(en)) });
    captureLastMask(); maskCanvas = null; maskPainted = false; maskUndoStack = [];
    renderHistory();
    studioState().set(c.path, 'foxden-output', { name: entry.name });
    if (verb === 'mask') initMaskForSource();
    // Transfer-to-source turns the mask back on if it was hidden
    // (2026-11-29): the new working image gets a fresh mask, and the
    // user should see it rather than a hidden blank canvas.
    showMask();
    say('working image updated');
  }
  // Caption strip naming the Reference 2 slot (see .st-srclab).
  function srcLabel(text) {
    const l = document.createElement('span');
    l.className = 'st-srclab'; l.textContent = text;
    return l;
  }
  // Landed renders enter History (2026-12-18). WHY History held one
  // entry: the stack was pushed ONLY on promote (⬇), while landed
  // candidates previewed without touching it and the next run replaced
  // the candidate strip — multi-round work without promoting left
  // History at the original alone. Now every landed render with a
  // server path is pushed (dedupe by path); sourceIdx does NOT move,
  // so the next run still renders from the working image / mask
  // source and attempts stay attempts. idx lands on the first landed
  // entry, matching the preview. Cap is the stack ring (50 total,
  // original pinned, oldest non-original falls off — update-stack).
  // No stack yet (t2i): the first landed render seeds it, the rest push.
  function recordLandedInHistory(list) {
    const landed = (list || []).filter(c => c && c.path);
    if (!landed.length) return;
    histView = null; el['hist-view'].hidden = true;
    const prevStack = stack;
    let firstIdx = null;
    for (const c of landed) {
      const entry = { url: c.url, name: c.path.split('/').pop(), path: c.path,
        recipe: c.recipe || null, masked: !!c.masked };
      if (!stack) stack = createStack(entry);
      else if (!stack.entries.some(en => en.path === c.path)) {
        stack = pushRender(stack, entry);
      }
      if (firstIdx === null) {
        firstIdx = stack.entries.findIndex(en => en.path === c.path);
      }
    }
    if (firstIdx >= 0) stack = selectEntry(stack, firstIdx);
    if (prevStack) {
      revokeStackUrls({ entries: prevStack.entries.filter(en => !stack.entries.includes(en)) });
    }
    renderHistory();
  }
  // Candidate tap = preview only, in the slot row and the collapsed
  // drawer's mini thumbs alike; header ⬇ promotes.
  function previewCandidate(c) {
    histView = null; el['hist-view'].hidden = true;
    previewed = c;
    previewUrl = c.url;
    // Keep the viewed stack entry in step with the previewed candidate
    // (landed renders are history entries now), so History's CURRENT
    // mark and save ancestry describe what is on the canvas.
    if (stack && c.path) {
      const i = stack.entries.findIndex(en => en.path === c.path);
      if (i >= 0) stack = selectEntry(stack, i);
    }
    // The preview always lands, comparer or not: a new Result resets
    // the selector to Result (the thing being viewed) and clears the
    // split. showResult lands it on img-b with the reference layer
    // behind it; the ref buttons stay usable (bug fix 2026-12-09).
    refMode = 'result'; splitOn = false; cmpPct = 100;
    showResult();
    renderCandidates(); renderHistory();
    say('viewing candidate — tap ⬇ in the Candidates header to use it');
  }
  function renderCandidates() {
    const list = cands.get();
    // The viewed candidate keeps its ring across the rebuild: the strips
    // are recreated from scratch, so re-apply .sel from previewed (the
    // old selBtn/selPath read was voided and never did this).
    const selPath = previewed ? previewed.path : null;
    for (const target of [el.cands, el.ovcands]) {
      target.innerHTML = '';
      list.forEach((c, i) => {
        const d = document.createElement('button');
        d.className = 'st-cand';
        if (selPath && c.path === selPath) d.classList.add('sel');
        d.title = 'Preview candidate';
        const tag = document.createElement('span');
        tag.className = 'tag'; tag.textContent = `c${i + 1}`;
        const im = document.createElement('img');
        im.src = c.url; im.alt = `candidate ${i + 1}`;
        const pick = document.createElement('span');
        pick.className = 'pick'; pick.textContent = 'promote';
        d.append(tag, im, pick);
        // Viewing ONLY (§7.2/§10 review 12:23): a candidate tap previews it
        // on the canvas; becoming the working image is the explicit
        // down-arrow beside the source slot.
        d.addEventListener('click', () => previewCandidate(c));
        target.appendChild(d);
      });
      for (let i = list.length; i < 4; i++) {
        const d = document.createElement('span');
        d.className = 'st-cand empty';
        d.textContent = `slot ${i + 1}`;
        target.appendChild(d);
      }
      // Source group: pinned to the row's right edge, visually separate
      // from candidates (§10 review 12:23). The promote control is a
      // full-height button LEFT of the thumbnail (2026-11-18) — the
      // overlaid 44px circle was too small to target. ✕ clears; upload
      // when empty.
      const st = studioState().get();
      const group = document.createElement('span');
      group.className = 'st-srcgroup';
      const src = document.createElement('span');
      src.className = 'st-src' + (st.path ? ' has' : '');
      // Promote is offered only when the viewed candidate has a server
      // path — a mask run whose render failed to store still previews (its
      // image is a data URL) but cannot become the working image.
      // Header ⬇ is the push control in the main strip; the
      // fullscreen overlay (header hidden there) keeps its own.
      if (target === el.ovcands && previewed && previewed.path) {
        const dn = document.createElement('button');
        dn.className = 'st-src-promote'; dn.textContent = '⬇';
        dn.title = 'Use viewed image as source';
        dn.setAttribute('aria-label', 'Use viewed image as source');
        dn.addEventListener('click', (e) => {
          e.stopPropagation();
          promoteCandidate(previewed);
        });
        group.appendChild(dn);
      }
      if (st.path) {
        const im = document.createElement('img');
        im.src = galleryFileUrl(st.path); im.alt = 'source image';
        im.title = 'source image';
        const x = document.createElement('span');
        x.className = 'st-src-x'; x.textContent = '✕';
        x.title = 'Clear working image';
        x.addEventListener('click', (e) => {
          e.stopPropagation(); studioState().clear(); say('working image cleared');
        });
        src.appendChild(im); src.appendChild(x);
      } else {
        const up = document.createElement('span');
        up.className = 'st-src-up'; up.textContent = '＋';
        up.title = 'Upload an image as the working image';
        up.addEventListener('click', (e) => { e.stopPropagation(); pickSource(); });
        src.appendChild(up);
      }
      group.appendChild(src);
      // Reference 2 slot (caps refs >= 2, 2026-12-03): the source slot is
      // reference 1, this is the second reference — its own upload, and the
      // order is the reference order (no roles, no swap). Rendered in both
      // strips like the source slot; absent for every other workflow.
      if ((curCaps().refs || 0) >= 2) {
        const r2 = document.createElement('span');
        r2.className = 'st-src st-ref2' + (ref2 ? ' has' : '');
        r2.title = ref2 ? `reference 2: ${ref2.name}` : 'Reference 2';
        if (ref2) {
          const im2 = document.createElement('img');
          im2.src = ref2.url; im2.alt = 'reference 2';
          const x2 = document.createElement('span');
          x2.className = 'st-src-x'; x2.textContent = '✕';
          x2.title = 'Clear Reference 2';
          x2.setAttribute('aria-label', 'Clear Reference 2');
          x2.addEventListener('click', (e) => {
            e.stopPropagation(); setRef2(null); say('reference 2 cleared');
          });
          r2.appendChild(im2);
          r2.appendChild(x2);
        } else {
          const up2 = document.createElement('span');
          up2.className = 'st-src-up'; up2.textContent = '＋';
          up2.title = 'Upload Reference 2';
          up2.setAttribute('aria-label', 'Upload Reference 2');
          up2.addEventListener('click', (e) => { e.stopPropagation(); pickRef2(); });
          r2.appendChild(up2);
        }
        r2.appendChild(srcLabel('Reference 2'));
        group.appendChild(r2);
      }
      target.appendChild(group);
    }
    el.strip.classList.toggle('st-running', busy);
    // Drawer header: count + latest mini thumbs (collapsed view;
    // CSS hides them expanded). Save all stays in the header, so it
    // is reachable in both states; queue mode never touches it (the
    // Save All *toggle* is the inert one there).
    paintCandDrawer();
    const minis = el['cand-minis'];
    minis.innerHTML = '';
    list.slice(-4).forEach((c, j) => {
      const i = list.length - Math.min(4, list.length) + j;
      const b = document.createElement('button');
      b.className = 'st-candmini' + (selPath && c.path === selPath ? ' sel' : '');
      b.title = `Preview candidate ${i + 1}`;
      b.setAttribute('aria-label', `Preview candidate ${i + 1}`);
      const im = document.createElement('img');
      im.src = c.url; im.alt = '';
      b.appendChild(im);
      b.addEventListener('click', () => previewCandidate(c));
      minis.appendChild(b);
    });
    // Save-all button: disabled while no candidate has a server path.
    el.saveall.disabled = !list.some(c => c.path);
    // Header ⬇: enabled only while a viewed candidate can push.
    el['push-canvas'].disabled = !(previewed && previewed.path);
    el['push-canvas'].title = 'Push the viewed candidate to the working image';
  }

  // ── generate: batch N = N sequential runs, one candidate set ──
  // Prepared-input cache (stale-source bug 2026-11-16): keyed on the
  // working-image path AND the store timestamp. set() refreshes ts on
  // every set — even the same path — so a re-send of an overwritten
  // file re-prepares instead of returning the old upload.
  let inputName = null, inputParent = null, inputDims = null, inputTs = null;
  async function prepareInput() {
    const st = studioState().get();
    const denoise = parseFloat(el.denoise.value) || 1;
    if (!st.path) { inputName = null; inputParent = null; inputTs = null; return null; }   // denoise gating lives in generate(); edit workflows always inject
    if (inputParent === st.path && inputTs === st.ts && inputName) return inputName;   // cached per working image
    say('preparing working image as img2img input…');
    const r0 = await fetch(galleryFileUrl(st.path));
    if (!r0.ok) throw new Error(`working image fetch failed: ${r0.status}`);
    const blob = await r0.blob();
    const fname = st.name || st.path.split('/').pop();
    const fd = new FormData();
    fd.append('image', new File([blob], fname, { type: blob.type || 'image/png' }));
    // ComfyUI /upload/image keeps the first file's bytes under a
    // colliding name unless overwrite is sent (backend/comfy.py
    // _comfy_upload passes overwrite=true for the same reason) — two
    // different images sharing a basename would otherwise silently
    // generate from the first one's bytes.
    fd.append('overwrite', 'true');
    const j = await api('/upload', { method: 'POST', body: fd });
    inputName = j.subfolder ? `${j.subfolder}/${j.name}` : j.name;
    inputParent = st.path;   // provenance parent chain: generation links back
    inputTs = st.ts;
    return inputName;  }

  // Reference 2's prepared input (caps refs >= 2, 2026-12-03): the second
  // prepareInput — the slot's own File goes straight to the ComfyUI input
  // dir. Cached per File. The upload name carries a fixed prefix: the input
  // dir is flat, and overwrite=true below would otherwise let a Reference 2
  // sharing the working image's basename replace it — both slots would then
  // read the same bytes.
  let inputName2 = null, inputFile2 = null;
  async function prepareInput2() {
    if (!ref2) { inputName2 = null; inputFile2 = null; return null; }
    if (inputFile2 === ref2.file && inputName2) return inputName2;   // cached per file
    say('uploading reference 2…');
    // Upload name from the picked file's name: only [A-Za-z0-9._-] survive,
    // dot runs collapse (no ".."), and it never starts with "." or "-" — so
    // the name the backend validates and ComfyUI stores is always clean.
    const safe = (ref2.name || 'reference-2').replace(/[^\w.-]+/g, '_').replace(/\.{2,}/g, '.').slice(-60).replace(/^[.-]+/, '') || 'reference-2';
    const fd = new FormData();
    fd.append('image', new File([ref2.file], 'ee_ref2_' + safe, { type: ref2.file.type || 'image/png' }));
    fd.append('overwrite', 'true');
    const j = await api('/upload', { method: 'POST', body: fd });
    inputName2 = j.subfolder ? `${j.subfolder}/${j.name}` : j.name;
    inputFile2 = ref2.file;
    return inputName2;
  }

  async function generate() {
    setMaskSoft(true);   // Generate clicked: mask tint softens
    closeSaveDrop();     // Save/Finish menus close at run start, stay closed on landing
    if (busy) return;
    if (revealBlocks('generating again')) return;
    // Random mode runs the rolled cast prompt, not the typed one — the
    // typed prompt stays untouched in its (hidden) textarea.
    if (motleyOn && !motleyRoll) motleyRollNow(false);
    const promptText = motleyOn ? (motleyRoll ? motleyRoll.text : '') : el.prompt.value.trim();
    if (!promptText) { say(motleyOn ? 'roll a cast first' : 'type a prompt first', true); return; }
    busy = true;
    el.runbtn.disabled = true; el.genfab.disabled = true;
    el.strip.classList.add('st-running');
    // Queue panel auto-collapses to glance while generating.
    queueSavePanel.setGenerating(true);
    setFabProgress(0, '0%');
    const collected = [];
    try {
      const denoise = parseFloat(el.denoise.value) || 1;
      const wfId = composeWorkflow();
      const wfDef = wfDefs.find(w => w.id === wfId);
      const isEdit = !!(wfDef && wfDef.edit);
      const caps = capsOf(wfId);
      const alwaysRef = !!caps.always_reference;
      const twoRef = (caps.refs || 0) >= 2;
      const st0 = studioState().get();
      // guard only for the Edit toggle's always-feed graphs: the klein
      // family shares gen/edit ids, so isEdit alone is true in Generate
      // mode and would refuse t2i without a working image (2026-11-21).
      if (isEdit && wfEdit && !st0.path) {
        say('edit workflows need a working image — set one from Gallery or a candidate first', true);
        return;
      }
      // Reference-slot guard (2026-12-03, narrowed 2026-12-19): on a
      // workflow whose caps keep references in every mode (or carry
      // two slots), the working image IS Reference 1 and must be set
      // — the graph's baked LoadImage defaults are never what the
      // operator meant to render. Reference 2 is OPTIONAL by
      // default: no second input bypasses silently, no warning —
      // the backend rewires past the second ReferenceLatent hop and
      // reference 1 drives a single-reference render (the
      // 2026-12-04 backend rule this guard used to contradict).
      if ((alwaysRef || twoRef) && !st0.path) {
        say('this workflow uses the working image as Reference 1 — set one from Gallery or a candidate first', true);
        return;
      }
      // edit graphs consume the reference at any denoise — always inject.
      // BUT "edit" in the config means the id is reachable as an edit role,
      // and the klein family shares ONE id for gen+edit (denoise-gated
      // self-edit). Only the Edit toggle (wfEdit) selects an always-feed
      // graph; in Generate mode the denoise slider alone gates i2i —
      // otherwise a shared gen/edit id poisons Generate into always
      // injecting the working image even at denoise 1.0 (2026-11-21 bug:
      // workflow=klein denoise=1.0 input_image=<set>).
      const useInput = (denoise < 1 || (isEdit && wfEdit) || alwaysRef || twoRef)
        ? await prepareInput() : null;
      // Reveal snapshot (2026-12-22): the pre-run working image, only
      // when it actually fed this run — a t2i result has no original
      // to reveal. Bound to the leading candidate on landing (batch
      // siblings are not revealable: not any-candidate).
      const revealSnapshot = useInput ? captureRevealSnapshot(
        (stack && stack.entries.find(en => en.path === st0.path))
        || { url: galleryFileUrl(st0.path), path: st0.path }) : null;
      const useInput2 = twoRef ? await prepareInput2() : null;   // Reference 2 (caps refs >= 2)
      let seed = nextSeed({ locked: el.lock.checked, current: el.seed.value });
      for (let i = 0; i < batch; i++) {
        if (i > 0 && !el.lock.checked) seed = String(Math.floor(Math.random() * 2 ** 31));
        el.seed.value = seed;
        let [width, height] = customDims || sizeFor(aspect, sizeIdx);
        // i2i sizing (2026-11-21): the SIZE PICKER wins — its long side
        // bounds the render and the input image contributes only its
        // aspect (backend snaps the long side into the workflow's size
        // constant; the resize node keeps the input ratio). Never send
        // the input's raw pixel dims — a 2896px source used to drag the
        // render up to its own resolution (the slow-render bug).
        // (inputDims retained only for cache invalidation.)
        const body = {
          workflow: wfId, prompt: promptText, width, height,
          loras: pinsByVerb.generate.payload(multByVerb.generate), suspended_loras: pinsByVerb.generate.suspendedPayload(),
          denoise, seed,
          // Scale toggle (caps scale_mode, 2026-12-03): always sent like
          // denoise — the backend acts on it only where the cap applies.
          scale_mode: scaleMode,
          // reference conditioning is EDIT machinery (2026-11-21): Generate
          // may use an image as latent start (i2i) but never as reference.
          // Workflows whose caps keep references in every mode (or carry
          // two slots) ask for them explicitly, whatever the Mode toggle.
          reference: (isEdit && wfEdit) || alwaysRef || twoRef,
          // VL query override (krea2-ref, 2026-12-13): sent only when the
          // closed-by-default panel box has text — the graph's neutral
          // describe-instruction stands otherwise.
          ...(el.vlquery && el.vlquery.value.trim() ? { vl_query: el.vlquery.value.trim() } : {}),
        };
        if (useInput) { body.input_image = useInput; body.parent_image = inputParent; }
        if (useInput2) body.input_image2 = useInput2;
        say(`generating candidate ${i + 1}/${batch}…`);
        setFabProgress(i / batch, `${Math.round((i / batch) * 100)}%`);
        const j = await api('/generate', { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        el.seed.value = j.seed;
        const outs = await poll(j.prompt_id, i);
        for (const u of outs) {
          const p = pathFromViewUrl(u);
          if (p) collected.push({ url: u, path: p });
        }
      }
      // cleanup rule (decision §7.2): the NEXT run replaces the strip;
      // History keeps every landed render across runs.
      recordLandedInHistory(collected);
      cands.startRun(collected);
      noteCandidatesArrived();
      renderCandidates();
      showToast(`Run complete — ${collected.length} candidate${collected.length === 1 ? '' : 's'}`);
      // Canvas previews the leading candidate without promoting (§7.2/§10
      // review: see results without changing the working image). Cleared by
      // showCurrent() on the next working-image change or run.
      if (collected.length) {
        previewed = collected[0];
        previewUrl = collected[0].url;
        // A new Result resets the selector to Result and clears the
        // split; showResult lands it on img-b and keeps the ref buttons
        // usable with or without a working image (bug fix 2026-12-09:
        // Result/Input used to stay locked until Pin).
        refMode = 'result'; splitOn = false; cmpPct = 100;
        showResult();
        bindRevealContext(revealSnapshot, collected[0],
          !revealSnapshot
            ? 'That Generate run had no input image to reveal — reveal needs a run fed by the working image (denoise < 1, Edit, or a reference workflow), or a mask edit.'
            : 'That result was not stored on the server, so reveal cannot flatten into it.');
        // Re-render so header buttons track the landing preview
        // (2026-12-17: ⬇ push-canvas stayed greyed after a run — its
        // disabled state is written only in renderCandidates, which
        // ran before previewed was set, and showResult never re-renders).
        renderCandidates();
      }
      // No auto-promote (decision §7.2/§10): outputs become the working
      // image only on explicit candidate selection — otherwise edit chains
      // silently drift off the user's chosen source image.
      // Save All toggle hides in queue mode; hidden must also mean
      // inert, or outputs would auto-save behind the finish panel.
      const queueActive = queueContextApplies(getQueueContext(),
        { route: 'studio', ...queueProbe() });
      if (el['save-all'].checked && !queueActive && collected.length) await saveAllOutputs(collected.map(c => c.path));
      say(`done — ${collected.length} candidate${collected.length === 1 ? '' : 's'}`);
    } catch (err) {
      say(`generate failed: ${err.message}`, true);
      showToast('Run failed');
    } finally {
      // One reset for every exit (studio eval §13): the early return used
      // to duplicate this, so a future early return could leave Generate
      // permanently disabled. Resting label is ⚡Gen (null), not blank.
      busy = false;
      el.runbtn.disabled = false; el.genfab.disabled = false;
      el.strip.classList.remove('st-running');
      setFabProgress(0, null);
      // Landed candidate expands nothing: drawer, Save and Finish
      // menus all stay exactly as the operator left them.
      queueSavePanel.setGenerating(false);
    }
    renderCandidates();
  }

  async function poll(pid, candIdx) {
    const t0 = Date.now();
    while (Date.now() - t0 < 15 * 60 * 1000) {
      const s = await api('/status/' + pid);
      if (s.state === 'done') return s.outputs || [];
      if (s.state === 'error') {
        throw new Error((s.error || 'generation failed') +
          ((s.log_tail || []).length ? '\n\n' + s.log_tail.slice(-8).join('\n') : ''));
      }
      // Progress ring: candidate index + sub-progress within this poll cycle,
      // as a 0..1 fraction of the whole batch (studio eval §7).
      const frac = Math.min(0.99, (Date.now() - t0) / 120000);
      setFabProgress((candIdx + frac) / batch, `${candIdx + 1}/${batch}`);
      say(`${s.state}… ${Math.round((Date.now() - t0) / 1000)}s`);
      await new Promise(r => setTimeout(r, 1500));
    }
    throw new Error('timed out waiting for ComfyUI');
  }

  async function saveAllOutputs(paths) {
    // Save-all is a save path like any other (Ellie review, PR #86):
    // uncommitted reveal painting must not land pre-commit bytes in
    // the gallery silently. The Generate auto-save caller is safe —
    // a new run was already blocked by revealBlocks, and the freshly
    // bound context has no painting yet.
    if (revealBlocks('saving all outputs')) return;
    try {
      const r = await fetch(`${API}/save-outputs`, { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths }) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const j = await r.json();
      say(`saved ${j.saved.length} output${j.saved.length === 1 ? '' : 's'} to gallery`);
      announceGalleryFiles({ added: (j.saved || []).map(path => ({ path })) });
    } catch (e) { say(`save all failed: ${e.message}`, true); }
  }

  // Save-all candidates button (2026-11-18): same endpoint/toast as the
  // checkbox flow, but on demand for the current strip. Wired once at
  // mount — the striphead is static markup. Disabled while no candidate
  // has a server path; renderCandidates() refreshes that state.
  el['save-all'].addEventListener('change', () => {
    if (el['save-all-state']) el['save-all-state'].textContent =
      el['save-all'].checked ? 'ON' : 'OFF';
  });
  el.saveall.addEventListener('click', async () => {
    const paths = cands.get().filter(c => c.path).map(c => c.path);
    if (!paths.length) return;
    await saveAllOutputs(paths);
  });

  // ── batch rocker (usability pass 2026-11-15, replaces the drag pips):
  // hold ~1s to arm, then drag vertically — up adds, down subtracts, 1..4.
  // The hold stops accidental bumps; the armed state is visible on the
  // control. Arrow keys step it without the hold (keyboard is deliberate).
  const ROCKER_HOLD_MS = 1000, ROCKER_STEP_PX = 28;
  let rockerArmTimer = null, rockerArmed = false, rockerStartY = 0, rockerStartBatch = 1;
  function setBatch(v) {
    batch = clampBatch(v);
    el.pips.setAttribute('aria-valuenow', String(batch));
    el.batchval.textContent = String(batch);
    setRunLabel();
  }
  const disarmRocker = () => {
    if (rockerArmTimer) { clearTimeout(rockerArmTimer); rockerArmTimer = null; }
    rockerArmed = false;
    el.pips.classList.remove('armed');
  };
  el.pips.addEventListener('pointerdown', e => {
    el.pips.setPointerCapture(e.pointerId);
    if (rockerArmTimer || rockerArmed) return;
    rockerStartY = e.clientY; rockerStartBatch = batch;
    rockerArmTimer = setTimeout(() => {
      rockerArmTimer = null; rockerArmed = true;
      el.pips.classList.add('armed');
    }, ROCKER_HOLD_MS);
  });
  el.pips.addEventListener('pointerup', disarmRocker);
  el.pips.addEventListener('pointercancel', disarmRocker);
  el.pips.addEventListener('pointermove', e => {
    if (!rockerArmed) return;
    setBatch(batchFromRockerDrag(rockerStartBatch, rockerStartY, e.clientY, ROCKER_STEP_PX));
  });
  el.pips.addEventListener('keydown', e => {
    if (e.key === 'ArrowUp') { e.preventDefault(); setBatch(batch + 1); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setBatch(batch - 1); }
  });
  setBatch(1);

  // ── generate form: config / loras / aspects / presets / _last ──
  // Model+mode toggles (§10 review 12:44): families with variants offer a
  // model segmented control and an edit toggle; the concrete workflow id is
  // composed from the selection so the backend registry stays flat.
  // family → model → {gen, edit}; populated from /config families so any
  // family with variants gets the toggles (klein 9b/4b, moss turbo, …)
  let FAMILY_MODELS = {};
  // Per-family model/mode memory: switching families (or a config reload)
  // restores each family's last selection instead of resetting it.
  const FAMILY_STATE = {};
  let wfModel = null, wfEdit = false;
  const familyVariants = () => (FAMILY_MODELS[el.wf.value] || {}).models || null;
  function restoreFamilyState() {
    const s = FAMILY_STATE[el.wf.value];
    wfModel = s ? s.model : null;
    wfEdit = s ? !!s.edit : false;
  }
  function saveFamilyState() {
    FAMILY_STATE[el.wf.value] = { model: wfModel, edit: wfEdit };
  }
  function composeWorkflow() {
    const v = familyVariants();
    if (!v) return el.wf.value;
    const m = v[wfModel] || Object.values(v)[0];
    return (wfEdit && m.edit) ? m.edit : m.gen;
  }
  // Capabilities (WORKFLOW_CAPS, served per workflow by /config as `caps`):
  // they follow the COMPOSED workflow — the model/mode toggles pick it — and
  // are never stored here: the config payload is the only truth. A refs >= 2
  // workflow shows the Reference 2 slot; a scale_mode one the Scale toggle.
  function capsOf(wfId) {
    const def = wfDefs.find(w => w.id === wfId);
    return (def && def.caps) || {};
  }
  function curCaps() { return capsOf(composeWorkflow()); }
  // Capability-gated controls re-sync whenever the composed workflow may
  // have changed: config load, family/model/mode toggle, state restore.
  function renderCaps() {
    el.scalerow.hidden = !curCaps().scale_mode;
    renderCandidates();
  }
  function renderVariants() {
    const v = familyVariants();
    el.segrow.hidden = !v;
    if (!v) { saveFamilyState(); renderCaps(); return; }
    if (!v[wfModel]) wfModel = Object.keys(v)[0];
    // Per-model visibility: the variant picker (e.g. klein 9b/4b) only
    // renders when the family actually has more than one model — a single-
    // model family like moss doesn't get a redundant "TURBO" button.
    const multiModel = Object.keys(v).length > 1;
    el['seg-model'].hidden = !multiModel;
    el['seg-model-lab'].hidden = !multiModel;
    // rebuild model buttons for this family
    el['seg-model'].innerHTML = '';
    for (const key of Object.keys(v)) {
      const b = document.createElement('button');
      b.type = 'button'; b.dataset.m = key;
      b.textContent = key.toUpperCase();
      if (key === wfModel) b.classList.add('on');
      el['seg-model'].appendChild(b);
    }
    const editId = v[wfModel] && v[wfModel].edit;
    const editOk = !!editId && wfDefs.some(w => w.id === editId && w.available);
    for (const b of el['seg-edit'].querySelectorAll('button')) {
      b.disabled = !editOk && b.dataset.e === '1';
      b.title = editOk ? '' : 'no edit graph for this model';
      b.classList.toggle('on', wfEdit === (b.dataset.e === '1'));
    }
    if (!editOk) wfEdit = false;
    saveFamilyState();
    renderCaps();
  }
  el['seg-model'].addEventListener('click', e => {
    const b = e.target.closest('button[data-m]');
    if (!b) return;
    wfModel = b.dataset.m;
    const v = familyVariants();
    const editId = v && v[wfModel] && v[wfModel].edit;
    if (!editId || !wfDefs.some(w => w.id === editId && w.available)) wfEdit = false;
    renderVariants();
    // Model switch changes the composed workflow id the pin is keyed
    // to — re-sync so a now-inapplicable pin un-lights Pinned.
    loadPinForCurrentWf();
    if (stack || previewUrl) syncRefImage();
  });
  el['seg-edit'].addEventListener('click', e => {
    const b = e.target.closest('button[data-e]');
    if (!b || b.disabled) return;
    wfEdit = b.dataset.e === '1';
    renderVariants();
    loadPinForCurrentWf();
    if (stack || previewUrl) syncRefImage();
    say(wfEdit ? 'edit mode — working image will be used as the source'
               : 'generate mode — fresh t2i');
  });
  // Scale toggle (caps scale_mode, 2026-12-03): Rescale | Resize, default
  // Rescale, rendered only for a workflow whose caps say scale_mode. No
  // greying under img2img — the backend enforces the rule (denoise < 1
  // always rescales) and the row's tooltip says so.
  function setScale(mode) {
    scaleMode = mode === 'resize' ? 'resize' : 'rescale';
    for (const b of el['seg-scale'].querySelectorAll('button')) {
      b.classList.toggle('on', b.dataset.s === scaleMode);
    }
  }
  el['seg-scale'].addEventListener('click', e => {
    const b = e.target.closest('button[data-s]');
    if (!b) return;
    setScale(b.dataset.s);
    say(scaleMode === 'resize'
      ? 'scale: resize — the size picker sets the output size (img2img always rescales)'
      : 'scale: rescale — the output takes the fitted size of reference 1');
  });
  async function loadConfig() {
    try {
      const c = await api('/config');
      const fams = [...new Set(c.workflows.map(w => w.family || w.id))];
      // default_workflow may be a family name ("klein") or a concrete
      // workflow id ("moss-edit") — the family is the first segment, never
      // a families-map lookup (a concrete id is not a family key; the old
      // lookup silently fell back to klein for any concrete id).
      const defFam = (c.default_workflow || 'klein').split('-')[0];
      rebuildSelectPreserving(el.wf, fams.map(f => {
        const anyAvail = c.workflows.some(w => (w.family || w.id) === f && w.available);
        return `<option value="${esc(f)}" ${anyAvail ? '' : 'disabled'}>${esc(f)}${anyAvail ? '' : ' (file missing)'}</option>`;
      }).join(''), fams.includes(defFam) ? defFam : 'klein');
      allLoras = c.loras;
      loraClasses = c.lora_classes || {};
      wfDefs = c.workflows || [];
      FAMILY_MODELS = c.families || {};
      restoreFamilyState();          // keep each family's last model/mode across reloads
      renderVariants();
      renderLoras();
    } catch (e) { say('config failed: ' + e.message, true); }
  }
  // ── LoRA section (§10 review 13:51): ACTIVE / PAUSED accordion drawers
  // plus a folder-accordion library. Folders ARE the tags (real tree:
  // _Flux2Klein/Style/…). Workflow sets the default folder; pins stay in
  // place in the library marked 📌/⏸. pins API unchanged (payload same).
  const LORA_WF_FOLDER = { klein: '_Flux2Klein', krea2: '_Krea2', qwen21: '_Qwen21',
                           moss: 'moss', zengorestyle: '_Flux2Klein' };
  const loraUI = { q: '', auto: true, root: null, sub: null, classFilter: null, openRoot: null,
                   openActive: true, openPaused: false, ovQ: '',
                   ovStatus: 'all', ovRoot: null, ovSort: 'name',
                   shown: {}, ovShown: {} };   // show-more rows revealed, per folder
  // S7 (2026-12-09): inspector sort. The /config listing is bare strings —
  // the backend scan deliberately stats nothing (the per-entry stat was the
  // DrvFs tax) — so no file mtime exists in the listing data, and there is
  // no manifest either. Date therefore sorts by FIRST-SEEN: the pins Set
  // preserves insertion order, so pinned loras come first, oldest pin
  // first; everything unpinned keeps Name order after them. Default Name.
  const loraFirstSeenIndex = name => {
    const a = [...pins.active.keys()].indexOf(name);
    if (a >= 0) return a;
    const s = [...pins.suspended.keys()].indexOf(name);
    return s >= 0 ? 1000 + s : Infinity;
  };
  const sortLoraNames = list => {
    if (loraUI.ovSort === 'date') {
      return [...list].sort((x, y) => {
        const fx = loraFirstSeenIndex(x), fy = loraFirstSeenIndex(y);
        if (fx !== fy) return fx - fy;
        return x.localeCompare(y);
      });
    }
    return [...list].sort((x, y) => x.localeCompare(y));
  };
  // Folder planning (root/sub/search/paging) lives in studio-loras.js —
  // one planner so header count, chips, and list can never contradict.
  const loraDefFolder = () => verb === 'mask'
    ? ((el.mmodel && el.mmodel.value || '').startsWith('krea') ? '_Krea2' : '_Flux2Klein')
    : (LORA_WF_FOLDER[el.wf.value] || null);

  // LoRA row weight by hold-and-drag (2026-11-16, replaces the
  // click-to-expand slider): press-and-hold ~300ms arms the row, then
  // drag left/right to tune strength (inner travel 120px per 1.0 up to ±2,
  // then 2→5 compresses into the remaining travel via lora-slider-map.js;
  // full travel ±5, step 0.05). A quick tap does nothing; a scroll starts moving before the
  // hold completes, so it never arms — same hold-to-arm guard as the
  // batch rocker. Works on active AND paused rows (suspended pins keep
  // their strength); unpinned rows have nothing to tune.
  const LORA_DRAG_PX_PER_UNIT = 120, LORA_DRAG_PX_PER_POS = 300, LORA_HOLD_MS = 300, LORA_DRAG_CANCEL_PX = 8;
  function wireLoraRowDrag(row, name) {
    let armTimer = null, armed = false, startX = 0, startY = 0, startVal = 0;
    const cur = () => pins.active.has(name) ? pins.active.get(name)
      : pins.suspended.has(name) ? pins.suspended.get(name) : null;
    const disarm = (commit) => {
      if (armTimer) { clearTimeout(armTimer); armTimer = null; }
      if (armed) {
        armed = false; row.classList.remove('armed');
        if (commit) renderLoras();
      }
    };
    row.addEventListener('pointerdown', e => {
      if (e.target.closest('button')) return;  // suspend/unpin keep working
      if (cur() === null) return;
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      startX = e.clientX; startY = e.clientY; startVal = cur();
      armTimer = setTimeout(() => {
        armTimer = null; armed = true;
        row.classList.add('armed');
        try { row.setPointerCapture(e.pointerId); } catch (_) {}
      }, LORA_HOLD_MS);
    });
    row.addEventListener('pointermove', e => {
      if (armTimer && Math.hypot(e.clientX - startX, e.clientY - startY) > LORA_DRAG_CANCEL_PX) {
        // Moved before the hold completed: a scroll or a flick, not an arm.
        clearTimeout(armTimer); armTimer = null;
      }
      if (!armed) return;
      const v = Math.round(sliderPosToValue(
        valueToSliderPos(startVal) + (e.clientX - startX) / LORA_DRAG_PX_PER_POS) * 20) / 20;
      pins.setStrength(name, v);
      const tag = row.querySelector('.str');
      if (tag) tag.textContent = formatStrength(v, loraMult);
    });
    row.addEventListener('pointerup', () => disarm(true));
    row.addEventListener('pointercancel', () => disarm(false));
  }

  function loraRow(name, st, parked, box) {
    const row = document.createElement('div');
    row.className = 'st-lrow' + (parked ? ' parked' : '');
    // The name shows the beginning of the filename (ellipsis cuts the
    // tail); the directory no longer takes up to 40% of the row — the
    // full path stays in the title tooltip and the inspector.
    const rn = document.createElement('span');
    rn.className = 'rn';
    // Windows paths use backslashes — normalize before the basename
    // split or the tray shows the full path (bug 2026-12-09, screenshot).
    rn.textContent = name.replace(/\\/g, '/').split('/').pop().replace(/\.safetensors$/i, '');
    rn.title = name;
    row.appendChild(rn);
    // The strength tag is the live readout for the hold-and-drag, on
    // active AND paused rows (suspended pins keep their strength).
    const tag = document.createElement('span');
    tag.className = 'str'; tag.textContent = formatStrength(st, loraMult);
    row.appendChild(tag);
    const tog = document.createElement('button');
    tog.textContent = parked ? '▶' : '⏸';
    tog.title = parked ? 'restore' : 'suspend';
    tog.addEventListener('click', () => {
      if (parked) pins.restore(name); else pins.suspend(name);
      renderLoras();
    });
    const del = document.createElement('button');
    del.textContent = '✕'; del.title = 'unpin';
    del.addEventListener('click', () => { pins.remove(name); renderLoras(); });
    row.append(tog, del);
    wireLoraRowDrag(row, name);
    box.appendChild(row);
  }

  function loraSection(label, dotColor, open, onToggle, fill) {
    const sec = document.createElement('div');
    sec.className = 'st-lsec' + (open ? ' open' : '');
    const h = document.createElement('div');
    h.className = 'st-lsec-h';
    h.innerHTML = `<span class="dot" style="background:${dotColor}"></span>${label}`;
    h.addEventListener('click', onToggle);
    const b = document.createElement('div');
    b.className = 'st-lsec-b';
    fill(b);
    sec.append(h, b);
    return sec;
  }

  // Overall multiplier control (2026-12-16): slider + numeric + reset,
  // static in the panel (renderLoras rebuilds only the tray below it, so
  // a drag is never destroyed). Changing it re-renders tray readouts
  // (listed → effective) and schedules the _last save like other
  // controls; presets carry it via collectState when ≠1.
  function paintLoraMult() {
    if (el.loramult) el.loramult.value = String(loraMult);
    if (el.loramultnum) el.loramultnum.value = loraMult.toFixed(2);
    if (el.loramultrow) el.loramultrow.classList.toggle('on', loraMult !== 1);
  }
  function setLoraMult(v, repaint = true, targetVerb = null) {
    const target = targetVerb
      || (verb === 'mask' ? 'mask' : 'generate');
    multByVerb[target] = clampMultiplier(v);
    if (target === (verb === 'mask' ? 'mask' : 'generate')) {
      loraMult = multByVerb[target];
      paintLoraMult();
    }
    if (repaint) { renderLoras(); scheduleSave(); }
  }
  el.loramult.addEventListener('input', () => setLoraMult(el.loramult.value));
  el.loramultnum.addEventListener('change', () => setLoraMult(el.loramultnum.value));
  el.loramultreset.addEventListener('click', () => setLoraMult(1));

  function renderLoras() {
    el.lcount.textContent = pins.count() ? `(${pins.count()} on)` : '';
    el.loraui.innerHTML = '';
    const act = [...pins.active], pau = [...pins.suspended];

    // weight warning
    const heavy = [...act].filter(([, v]) => effectiveStrength(v, loraMult) > 0.8).length;
    const total = act.reduce((a, [, v]) => a + effectiveStrength(v, loraMult), 0);
    if (heavy >= 3 || total > 4) {
      const w = document.createElement('div');
      w.className = 'st-lwarn red';
      w.textContent = `heavy stack: ${heavy} strong / total ×${total.toFixed(2)}`;
      el.loraui.appendChild(w);
    } else if (heavy >= 2 || total > 2.5) {
      const w = document.createElement('div');
      w.className = 'st-lwarn amber';
      w.textContent = `getting heavy: ${heavy} strong / total ×${total.toFixed(2)}`;
      el.loraui.appendChild(w);
    }

    // Row weight is hold-and-drag: hold a row ~300ms, then drag ↔.
    const hint = document.createElement('div');
    hint.className = 'st-hintline';
    hint.textContent = 'hold a row, drag ↔ to tune strength';
    el.loraui.appendChild(hint);

    el.loraui.appendChild(loraSection(
      `ACTIVE (${act.length})`, '#7ee0a0', loraUI.openActive,
      () => { loraUI.openActive = !loraUI.openActive; renderLoras(); },
      b => {
        if (!act.length) { b.innerHTML = '<div class="st-hintline" style="padding:8px 12px">nothing pinned — ＋ in the library</div>'; return; }
        for (const [n, v] of act) loraRow(n, v, false, b);
      }));

    el.loraui.appendChild(loraSection(
      `PAUSED (${pau.length})`, '#e8b84d', loraUI.openPaused,
      () => { loraUI.openPaused = !loraUI.openPaused; renderLoras(); },
      b => {
        if (!pau.length) { b.innerHTML = '<div class="st-hintline" style="padding:8px 12px">nothing paused — ⏸ parks a pin</div>'; return; }
        for (const [n, v] of pau) loraRow(n, v, true, b);
      }));

    const q = document.createElement('input');
    q.className = 'st-lq'; q.placeholder = 'search this folder…'; q.value = loraUI.q;
    // 16px keeps iOS from auto-zooming on focus; the attrs keep the
    // keyboard in search mode without autocorrect (usability pass).
    q.setAttribute('inputmode', 'search');
    q.setAttribute('autocomplete', 'off');
    q.setAttribute('autocapitalize', 'off');
    q.addEventListener('input', () => {
      loraUI.q = q.value;
      // Typing a search clears the sub-folder chip (2026-12-22): search
      // means "find it in this model folder", and a chip left over from
      // browsing silently ate the result — header said 1, list said none.
      loraUI.sub = null;
      loraUI.shown = {};
      const pos = q.selectionStart;
      renderLoras();
      // renderLoras rebuilds the tray, including this input — restore
      // focus and caret, or typing stops after one character (studio
      // eval §1).
      const nq = el.loraui.querySelector('.st-lq');
      if (nq) { nq.focus(); try { nq.setSelectionRange(pos, pos); } catch { /* ignore */ } }
    });
    el.loraui.appendChild(q);

    // folder chips: auto (workflow default) + every root present
    const roots = [...new Set(allLoras.map(loraRootOf))];
    const defF = loraDefFolder();
    const chips = document.createElement('div');
    chips.className = 'st-lroots';
    const autoBtn = document.createElement('button');
    autoBtn.textContent = defF ? `auto: ${defF}` : 'all';
    autoBtn.className = loraUI.auto ? 'on' : '';
    autoBtn.title = 'follow the selected workflow';
    autoBtn.addEventListener('click', () => { loraUI.auto = true; loraUI.root = null; loraUI.sub = null; loraUI.shown = {}; renderLoras(); });
    chips.appendChild(autoBtn);
    for (const r of roots.filter(r => r !== defF)) {
      const b = document.createElement('button');
      const cnt = allLoras.filter(n => loraRootOf(n) === r).length;
      b.textContent = `${r} (${cnt})`;
      b.className = (!loraUI.auto && loraUI.root === r) ? 'on' : '';
      b.addEventListener('click', () => { loraUI.auto = false; loraUI.root = r; loraUI.sub = null; loraUI.shown = {}; loraUI.openRoot = r; renderLoras(); });
      chips.appendChild(b);
    }
    el.loraui.appendChild(chips);

    // library accordion: folders of the focused root (auto → default folder)
    const focus = loraUI.auto ? defF : loraUI.root;
    const folders = focus ? [focus] : roots;
    for (const f of folders) {
      // One planner for count + chips + list (studio-loras.js): a stale
      // sub chip drops instead of zeroing the list under a nonzero count.
      const plan = planLoraFolder(allLoras, f, loraUI.q, loraUI.sub, loraUI.shown[f],
        { classes: loraClasses, classFilter: loraUI.classFilter });
      if (folders.length === 1) { loraUI.sub = plan.sub; loraUI.classFilter = plan.classFilter; }
      const pinsInF = plan.inFolder.filter(n => pins.active.has(n) || pins.suspended.has(n)).length;
      const sec = document.createElement('div');
      sec.className = 'st-lsec' + (loraUI.openRoot === f ? ' open' : '');
      const h = document.createElement('div');
      h.className = 'st-lsec-h';
      h.innerHTML = `<span class="dot" style="background:#4a4a6c"></span><span class="n">${esc(f)}</span>` +
        `<span style="color:#6c6c8e">${plan.headerLabel}</span>` +
        (pinsInF ? `<span style="margin-left:auto;color:#b39ae0">📌 ${pinsInF}</span>` : '');
      h.addEventListener('click', () => { loraUI.openRoot = loraUI.openRoot === f ? null : f; renderLoras(); });
      sec.appendChild(h);
      const body = document.createElement('div');
      body.className = 'st-lsec-b';
      // sub-chips (second-level folders; deeper nesting groups under its
      // first sub and shows the rest of the path on the row)
      if (plan.subs.length) {
        const subRow = document.createElement('div');
        subRow.className = 'st-lsubs';
        const all = document.createElement('button');
        all.textContent = `all (${plan.inFolder.length})`;
        all.className = !plan.sub ? 'on' : '';
        all.addEventListener('click', () => { loraUI.sub = null; loraUI.shown = {}; renderLoras(); });
        subRow.appendChild(all);
        for (const { name: s, count: cnt } of plan.subs) {
          const b = document.createElement('button');
          const on = plan.sub === s;
          b.textContent = `${s} (${cnt})` + (on ? ' ✕' : '');
          b.className = on ? 'on' : '';
          b.title = on ? 'clear sub-folder filter' : `only ${s}`;
          b.addEventListener('click', () => { loraUI.sub = on ? null : s; loraUI.shown = {}; renderLoras(); });
          subRow.appendChild(b);
        }
        body.appendChild(subRow);
      }
      // Audit class chips (2026-12-22): from the cached class map only;
      // after segregation the 4B/9B sub-chips do this job by folder,
      // the class filter still catches misplaced files pre-move.
      if (plan.classes.length > 1) {
        const classRow = document.createElement('div');
        classRow.className = 'st-lsubs';
        for (const { name: c, count: cnt } of plan.classes) {
          const b = document.createElement('button');
          const on = plan.classFilter === c;
          b.textContent = `${loraClassLabel(c) || c} (${cnt})` + (on ? ' ✕' : '');
          b.className = on ? 'on' : '';
          b.title = on ? 'clear architecture filter' : `only ${c}`;
          b.addEventListener('click', () => {
            loraUI.classFilter = on ? null : c; loraUI.shown = {}; renderLoras();
          });
          classRow.appendChild(b);
        }
        body.appendChild(classRow);
      }
      for (const n of plan.visible) {
        const row = document.createElement('div');
        row.className = 'st-lrow';
        const pinnedA = pins.active.get(n), pinnedS = pins.suspended.has(n);
        const rn = document.createElement('span');
        rn.className = 'rn';
        // S4 (2026-12-09): the FILENAME is the identifying part — the
        // folder context already lives in the folder tree (root header +
        // sub chips), so the row shows the basename prominently and the
        // full path stays in the tooltip. A subfolder (root/sub/file)
        // still gets a small secondary folder line so two same-named
        // files in different subfolders are distinguishable.
        const dirPart = loraDirPart(n);
        rn.innerHTML = (pinnedA !== undefined ? '📌 ' : pinnedS ? '⏸ ' : '') +
          esc(loraBaseName(n)) +
          (dirPart ? ` <span class="rdir">${esc(dirPart)}</span>` : '');
        rn.title = n;
        row.appendChild(rn);
        const clsLabel = loraClassLabel(loraClasses[n]);
        if (clsLabel) {
          const badge = document.createElement('span');
          badge.className = 'rdir';
          badge.textContent = clsLabel;
          badge.title = `architecture: ${loraClasses[n]} (audit cache)`;
          row.appendChild(badge);
        }
        if (pinnedA !== undefined || pinnedS) {
          const tag = document.createElement('span');
          tag.className = 'str';
          tag.textContent = '×' + (pinnedA !== undefined ? pinnedA : pins.suspended.get(n)).toFixed(2);
          row.appendChild(tag);
        }
        const btn = document.createElement('button');
        btn.textContent = pinnedA !== undefined || pinnedS ? (pinnedS ? '▶' : '⏸') : '＋';
        btn.title = pinnedA !== undefined ? 'suspend' : pinnedS ? 'restore' : 'pin at 1.0';
        btn.addEventListener('click', () => {
          if (pinnedA !== undefined) pins.suspend(n);
          else if (pinnedS) pins.restore(n);
          else pins.pin(n, 1.0);
          renderLoras();
        });
        row.appendChild(btn);
        wireLoraRowDrag(row, n);
        body.appendChild(row);
      }
      if (plan.hidden > 0) {
        // Expandable cap (2026-12-22): the old "+N more" hint note was
        // a dead end when search was the thing already typed.
        const more = document.createElement('button');
        more.className = 'st-lmore';
        more.textContent = `show more (+${plan.hidden} more)`;
        more.addEventListener('click', () => { loraUI.shown[f] = plan.nextShown; renderLoras(); });
        body.appendChild(more);
      }
      if (!plan.list.length) {
        const none = document.createElement('div');
        none.className = 'st-hintline'; none.style.padding = '8px 12px';
        none.textContent = 'no LoRAs match';
        body.appendChild(none);
      }
      sec.appendChild(body);
      el.loraui.appendChild(sec);
    }
  }
  // LoRA inspector overlay (2026-11-16): full filenames, full paths and
  // big sliders, for complicated setups — the same bottom-sheet pattern
  // as the candidates overlay. Same pins as the tray; the tray
  // re-renders behind it on every change. Grouped by workflow folder
  // (all roots, default folder first); search narrows the list.
  function renderLoraOverlay() {
    const body = el.loraovbody;
    body.innerHTML = '';
    const baseName = n => n.replace(/\\/g, '/').split('/').pop().replace(/\.safetensors$/i, '');
    const query = (loraUI.ovQ || '').trim().toLowerCase();
    const roots = [...new Set(allLoras.map(loraRootOf))];
    const defF = loraDefFolder();
    roots.sort((x, y) => (x === defF ? -1 : y === defF ? 1 : x.localeCompare(y)));
    if (loraUI.ovRoot && !roots.includes(loraUI.ovRoot)) loraUI.ovRoot = null;
    const matches = n => loraMatchesQuery(n, query) &&
      (!loraUI.ovRoot || loraRootOf(n) === loraUI.ovRoot);

    // Sticky controls: search + status filter + folder filter.
    const ctl = document.createElement('div');
    ctl.className = 'st-lovctl';
    const q = document.createElement('input');
    q.className = 'st-lq'; q.placeholder = 'search loras…'; q.value = loraUI.ovQ;
    q.setAttribute('inputmode', 'search');
    q.setAttribute('autocomplete', 'off');
    q.setAttribute('autocapitalize', 'off');
    q.addEventListener('input', () => {
      loraUI.ovQ = q.value;
      loraUI.ovShown = {};
      const pos = q.selectionStart;
      renderLoraOverlay();
      // renderLoraOverlay rebuilds the overlay, including this input —
      // restore focus and caret, or typing stops after one character.
      const nq = el.loraovbody.querySelector('.st-lq');
      if (nq) { nq.focus(); try { nq.setSelectionRange(pos, pos); } catch { /* ignore */ } }
    });
    ctl.appendChild(q);
    const chipRow = (items, isOn, onPick) => {
      const row = document.createElement('div');
      row.className = 'st-chips';
      for (const [val, label] of items) {
        const c = document.createElement('button');
        c.type = 'button'; c.className = 'st-chip' + (isOn(val) ? ' on' : ''); c.textContent = label;
        c.addEventListener('click', () => { onPick(val); loraUI.ovShown = {}; renderLoraOverlay(); });
        row.appendChild(c);
      }
      return row;
    };
    ctl.appendChild(chipRow(
      [['all', 'All'], ['active', `Active (${pins.active.size})`],
       ['paused', `Paused (${pins.suspended.size})`], ['off', 'Not pinned']],
      v => loraUI.ovStatus === v, v => { loraUI.ovStatus = v; }));
    if (roots.length > 1) {
      ctl.appendChild(chipRow(
        [[null, 'All folders'], ...roots.map(r => [r, r])],
        v => loraUI.ovRoot === v, v => { loraUI.ovRoot = v; }));
    }
    body.appendChild(ctl);

    // One row: full name, full path, strength slider (pinned), pin/suspend
    // toggle, unpin. Same behavior as before the sections were split out.
    const lovRow = n => {
      const pinnedA = pins.active.has(n), pinnedS = pins.suspended.has(n);
      const val = pinnedA ? pins.active.get(n) : pinnedS ? pins.suspended.get(n) : null;
      const row = document.createElement('div');
      row.className = 'st-lovrow';
      const fn = document.createElement('div');
      fn.className = 'fn';
      fn.textContent = (pinnedA ? '📌 ' : pinnedS ? '⏸ ' : '') + baseName(n);
      row.appendChild(fn);
      const fp = document.createElement('div');
      fp.className = 'fp'; fp.textContent = n;
      row.appendChild(fp);
      const rc = document.createElement('div');
      rc.className = 'ctl';
      if (val !== null) {
        const sl = document.createElement('input');
        sl.type = 'range'; sl.className = 'st-lovslider'; sl.min = -1; sl.max = 1; sl.step = 0.001;
        sl.value = valueToSliderPos(val);
        sl.setAttribute('aria-label', `strength for ${baseName(n)}`);
        const tag = document.createElement('span');
        tag.className = 'str'; tag.textContent = formatStrength(val, loraMult);
        // Exact numeric entry (escape hatch for the compressed 2..5 region);
        // clamps to ±5 and moves the thumb to the mapped position.
        const num = document.createElement('input');
        num.type = 'number'; num.className = 'st-lovnum'; num.min = -5; num.max = 5; num.step = 0.01;
        num.value = val; num.setAttribute('aria-label', `exact strength for ${baseName(n)}`);
        // Live-update the value in place while dragging; re-render
        // once on release so the drag isn't destroyed mid-gesture.
        sl.addEventListener('input', () => {
          const v = sliderPosToValue(+sl.value);
          pins.setStrength(n, v);
          tag.textContent = formatStrength(v, loraMult);
          num.value = v.toFixed(2);
        });
        num.addEventListener('input', () => {
          const raw = parseFloat(num.value);
          if (!Number.isFinite(raw)) return;
          const v = Math.min(5, Math.max(-5, raw));
          pins.setStrength(n, v);
          sl.value = valueToSliderPos(v);
          tag.textContent = formatStrength(v, loraMult);
        });
        // Sync fix (2026-12-16): numeric entry had no change handler, so
        // the panel tray readout stayed stale after typing a strength.
        num.addEventListener('change', () => { renderLoras(); renderLoraOverlay(); });
        const ticks = document.createElement('div');
        ticks.className = 'st-lovticks';
        for (const tv of [-5, -2, -1, 0, 1, 2, 5]) {
          const t = document.createElement('span');
          t.textContent = tv; t.style.left = ((valueToSliderPos(tv) + 1) / 2 * 100) + '%';
          ticks.appendChild(t);
        }
        const col = document.createElement('div');
        col.style.cssText = 'display:flex;flex-direction:column;flex:1;min-width:0;';
        col.append(sl, ticks);
        sl.addEventListener('change', () => { renderLoras(); renderLoraOverlay(); });
        rc.append(col, tag, num);
      }
      const btn = document.createElement('button');
      btn.textContent = pinnedA ? '⏸' : pinnedS ? '▶' : '＋';
      btn.title = pinnedA ? 'suspend' : pinnedS ? 'restore' : 'pin at 1.0';
      btn.addEventListener('click', () => {
        if (pinnedA) pins.suspend(n);
        else if (pinnedS) pins.restore(n);
        else pins.pin(n, 1.0);
        renderLoras(); renderLoraOverlay();
      });
      rc.appendChild(btn);
      if (val !== null) {
        const del = document.createElement('button');
        del.textContent = '✕'; del.title = 'unpin';
        del.addEventListener('click', () => { pins.remove(n); renderLoras(); renderLoraOverlay(); });
        rc.appendChild(del);
      }
      row.appendChild(rc);
      return row;
    };
    const section = (cls, label) => {
      const sec = document.createElement('div');
      sec.className = 'st-lovsec ' + cls;
      sec.textContent = label;
      body.appendChild(sec);
    };

    const st = loraUI.ovStatus;
    // ACTIVE — pinned and on; PAUSED — pinned but suspended. Both come
    // first (pins keep their order), regardless of folder grouping below.
    if (st === 'all' || st === 'active') {
      const list = sortLoraNames([...pins.active.keys()].filter(matches));
      if (list.length) { section('act', `ACTIVE — ${list.length}`); for (const n of list) body.appendChild(lovRow(n)); }
    }
    if (st === 'all' || st === 'paused') {
      const list = sortLoraNames([...pins.suspended.keys()].filter(matches));
      if (list.length) { section('pau', `PAUSED — ${list.length}`); for (const n of list) body.appendChild(lovRow(n)); }
    }
    // NOT PINNED — everything else, grouped by workflow folder
    // (default folder first), capped per folder; search narrows.
    if (st === 'all' || st === 'off') {
      for (const root of roots) {
        const inF = sortLoraNames(allLoras.filter(n => loraRootOf(n) === root && matches(n) &&
          !pins.active.has(n) && !pins.suspended.has(n)));
        if (!inF.length) continue;
        section('', `${root} — ${inF.length} not pinned`);
        const page = pageLoraList(inF, loraUI.ovShown[root], LORA_OVERLAY_PAGE);
        for (const n of page.visible) body.appendChild(lovRow(n));
        if (page.hidden > 0) {
          const more = document.createElement('button');
          more.className = 'st-lmore';
          more.textContent = `show more (+${page.hidden} more)`;
          more.addEventListener('click', () => { loraUI.ovShown[root] = page.nextShown; renderLoraOverlay(); });
          body.appendChild(more);
        }
      }
    }
    if (!body.querySelector('.st-lovrow')) {
      const none = document.createElement('div');
      none.className = 'st-hintline'; none.style.padding = '8px 0';
      none.textContent = 'no LoRAs match';
      body.appendChild(none);
    }
  }

  // Segregation moves (Settings audit, 2026-12-22): apply the
  // server-returned old->new map to client-side state — pins keep
  // order/strength, the name list and class map follow the files.
  // Server-side presets/last/session were already rewritten.
  window.addEventListener('ellieedit:loras-moved', e => {
    const map = (e.detail && e.detail.renamed) || {};
    if (!Object.keys(map).length) return;
    pinsByVerb.generate.renameAll(map);
    pinsByVerb.mask.renameAll(map);
    allLoras = allLoras.map(n => map[n] || n);
    const nextClasses = {};
    for (const [n, c] of Object.entries(loraClasses)) {
      nextClasses[map[n] || n] = c;
    }
    loraClasses = nextClasses;
    renderLoras();
    scheduleSave();
  });

  // workflow switch re-aims the default folder (auto mode follows)
  el.wf.addEventListener('change', () => {
    restoreFamilyState();             // per-family memory instead of hard reset
    if (loraUI.auto) loraUI.openRoot = null;
    renderVariants(); renderLoras();
  });
  el.aspects.addEventListener('click', e => {
    const b = e.target.closest('[data-a]');
    if (!b) return;
    aspect = b.dataset.a;
    customDims = null;
    el.aspects.querySelectorAll('[data-a]').forEach(x => x.classList.toggle('on', x === b));
    paintSize();
  });
  function paintSize() {
    const [w, h] = customDims || sizeFor(aspect, sizeIdx);
    el.size.value = String(sizeIdx);
    el.sizeval.textContent = customDims ? `${w}×${h} (custom)` : `${w}×${h}`;
  }
  el.size.addEventListener('input', () => {
    sizeIdx = Math.min(3, Math.max(0, parseInt(el.size.value, 10) || 0));
    customDims = null;
    paintSize();
  });
  el.dice.addEventListener('click', () => { el.seed.value = Math.floor(Math.random() * 2 ** 31); });

  // ── Motley random context (2026-11-28, Studio proof) ──
  // Toggle in the prompt box parent section: basic prompt box is the
  // default; Random replaces it with the roll controls. The toggle
  // only hides/shows — the textarea keeps its value untouched, so
  // flipping back restores the typed prompt exactly. The roll itself
  // is session-only: presets / _last keep saving the typed prompt.
  let motleyOn = false;
  let motleyRoll = null;
  for (const g of MOTLEY_GENRES) {
    const o = document.createElement('option');
    o.value = g; o.textContent = g.replace('_', ' ');
    el['motley-genre'].appendChild(o);
  }
  el['motley-genre'].value = 'modern';
  function motleyRead() {
    return {
      mode: el['motley-mode'].value,
      genre: el['motley-genre'].value,
      castSize: clampCastSize(el['motley-count'].value),
      seed: el['motley-seed'].value === '' ? Math.floor(Math.random() * 2 ** 31) : parseInt(el['motley-seed'].value, 10),
    };
  }
  function motleyPaint() {
    if (!motleyRoll) { el['motley-preview'].textContent = 'No cast rolled yet — pick a mode and press 🎲 Reroll.'; el['motley-preview'].title = ''; return; }
    el['motley-preview'].textContent = motleyRoll.brief;
    el['motley-preview'].title = motleyRoll.text;
  }
  function motleyRollNow(freshSeed) {
    const cfg = motleyRead();
    if (freshSeed) { cfg.seed = Math.floor(Math.random() * 2 ** 31); el['motley-seed'].value = String(cfg.seed); }
    motleyRoll = rollMotleyCast(cfg);
    motleyPaint();
  }
  function setMotley(on) {
    motleyOn = on;
    el['prompt-wrap'].hidden = on;
    el['motley-wrap'].hidden = !on;
    el.promptmode.querySelectorAll('[data-pm]').forEach(b =>
      b.classList.toggle('on', b.dataset.pm === (on ? 'random' : 'prompt')));
    if (on && !motleyRoll) motleyRollNow(false);
  }
  el.promptmode.querySelectorAll('[data-pm]').forEach(b =>
    b.addEventListener('click', () => setMotley(b.dataset.pm === 'random')));
  for (const id of ['motley-mode', 'motley-genre', 'motley-count']) {
    el[id].addEventListener('change', () => { if (motleyOn) motleyRollNow(false); });
  }
  el['motley-seed'].addEventListener('change', () => { if (motleyOn) motleyRollNow(false); });
  el['motley-reroll'].addEventListener('click', () => motleyRollNow(true));
  function setDenoise(v) {
    const d = Math.min(1, Math.max(0.1, Number.isFinite(Number(v)) ? Number(v) : 1));
    el.denoise.value = String(d); el.dval.textContent = d.toFixed(2);
  }
  el.denoise.addEventListener('input', () => setDenoise(el.denoise.value));

  function collectMaskState() {
    return {
      model: (el.mmodel && el.mmodel.value) || 'klein-4b',
      prompt: el.mprompt.value,
      denoise: parseFloat(el.mdenoise.value) || 0.45,
      seed: el.mseed.value === '' ? null : parseInt(el.mseed.value),
      random: !!el.mrandom.checked,
      detail_crop: !!(el['mdetail'] && el['mdetail'].checked),
      loras: pinsByVerb.mask.payload(), suspended_loras: pinsByVerb.mask.suspendedPayload(),
      ...(multByVerb.mask !== 1 ? { lora_multiplier: multByVerb.mask } : {}),
    };
  }
  function applyMaskState(st, opts = {}) {
    if (!st || typeof st !== 'object') return;
    if (st.model && [...el.mmodel.options].some(o => o.value === st.model && !o.disabled)) {
      el.mmodel.value = st.model;
      maskModel = st.model;
    }
    if (typeof st.prompt === 'string') el.mprompt.value = st.prompt;
    if (st.denoise != null) {
      el.mdenoise.value = String(Math.min(0.8, Math.max(0.2, Number(st.denoise) || 0.45)));
      el['mdenoise-val'].textContent = (+el.mdenoise.value).toFixed(2);
    }
    if (st.seed != null) el.mseed.value = String(st.seed);
    if (typeof st.random === 'boolean') el.mrandom.checked = st.random;
    if (typeof st.detail_crop === 'boolean' && el['mdetail']) el['mdetail'].checked = st.detail_crop;
    if (Array.isArray(st.loras)) {
      pinsByVerb.mask.restoreFrom(st.loras, st.suspended_loras);
      setLoraMult(st.lora_multiplier ?? 1, false, 'mask');
    }
    // A mask preset applied with links on carries across to
    // Generate; a _last/session restore (no syncLink) must not —
    // both sides were restored explicitly there.
    if (opts.syncLink) applyLinkSync('mask', 'generate');
    activateVerbState(verb);
    renderLoras();
  }
  function collectState() {
    return { ...normalizeState({
      workflow: el.wf.value, prompt: el.prompt.value, aspect, size_idx: sizeIdx,
      // Custom resolution: recorded only while active (preset space keeps
      // the old shape — every pre-custom state round-trips unchanged).
      ...(customDims ? { width: customDims[0], height: customDims[1] } : {}),
      seed: el.seed.value === '' ? null : parseInt(el.seed.value),
      loras: pinsByVerb.generate.payload(), suspended_loras: pinsByVerb.generate.suspendedPayload(),
      // Multiplier saved only when ≠1 (listed strengths + multiplier
      // restore exactly; old presets/_last keep their shape). Provenance
      // reuse carries effective strengths and no multiplier, so it can
      // never double-apply.
      ...(multByVerb.generate !== 1 ? { lora_multiplier: multByVerb.generate } : {}),
      denoise: parseFloat(el.denoise.value),
      model: wfModel, edit: wfEdit,
      // Scale toggle: remembered only where it applies (caps scale_mode), so
      // every other workflow's presets and `_last` keep their old shape.
      ...(curCaps().scale_mode ? { scale_mode: scaleMode } : {}),
    }), mask: collectMaskState() };
  }
  // Derive family + model from a concrete workflow id (see applyState).
  // ROLE (2026-12-09, S5): provenance records carry only the concrete id —
  // never an explicit Generate/Edit flag — and the klein family shares ONE
  // id between gen and edit (denoise-gated self-edit), so for such ids the
  // record genuinely cannot say which mode produced the image. Role is
  // 'edit' only when the id matches an edit graph DISTINCT from its gen
  // graph (moss-edit); 'gen' when it uniquely matches a gen graph; null
  // when ambiguous or unknown. applyState leaves the current mode untouched
  // on null — never assume.
  function deriveWorkflow(id) {
    for (const [fam, fd] of Object.entries(FAMILY_MODELS)) {
      const models = (fd && fd.models) || {};
      for (const [model, mv] of Object.entries(models)) {
        if (mv && mv.gen === id && mv.edit !== id) return { family: fam, model, role: 'gen' };
        if (mv && mv.edit === id && mv.gen !== id) return { family: fam, model, role: 'edit' };
        if (mv && mv.gen === id && mv.edit === id) return { family: fam, model, role: null };
      }
    }
    return null;
  }
  // Restore-resolution (2026-12-09): recorded width×height drive the size
  // control, not just aspect+sizeIdx. Exact preset match -> that (aspect,
  // idx); non-preset dims -> customDims override (generation sends them
  // verbatim; the control shows "W×H (custom)"). No recorded dims -> the
  // old behavior (aspect + size_idx ?? 1), untouched for old states.
  function applyRecordedSize(st) {
    if (st.width != null && st.height != null) {
      const m = matchSize(st.width, st.height);
      if (m) {
        aspect = m.aspect; sizeIdx = m.idx; customDims = null;
      } else {
        customDims = [st.width, st.height];
        aspect = nearestAspect(st.width, st.height);
      }
    } else {
      customDims = null;
      aspect = st.aspect;
      sizeIdx = st.size_idx ?? 1;
    }
  }
  function applyState(raw, opts = {}) {
    const st = normalizeState(raw);
    if (st.workflow) {
      const dw = deriveWorkflow(st.workflow);
      let matched = false;
      if (dw && [...el.wf.options].some(o => o.value === dw.family)) {
        el.wf.value = dw.family;
        wfModel = dw.model;
        // S5 (2026-12-09): the record's id identifies the ROLE only when it
        // distinguishes gen from edit. Ambiguous (klein shared ids) or
        // unknown -> the user's current Generate/Edit choice stands, never
        // overridden by a guess. A distinct edit graph (moss-edit) still
        // selects Edit mode.
        if (dw.role === 'edit') wfEdit = true;
        else if (dw.role === 'gen') wfEdit = false;
        matched = true;
      } else if ([...el.wf.options].some(o => o.value === st.workflow && !o.disabled)) {
        el.wf.value = st.workflow;
        matched = true;
      }
      if (matched) {
        // A saved model (from _last or a preset) wins over the derived
        // default — but only when it names a real model of this family;
        // an explicit edit:true in the saved state selects Edit only when
        // that model has an edit graph (studio wishlist §6a).
        const v = familyVariants();
        if (st.model && v && v[st.model]) {
          wfModel = st.model;
          if (st.edit === true) wfEdit = !!(v[st.model].edit);
        }
        saveFamilyState(); renderVariants();
      }
    }
    el.prompt.value = st.prompt;
    applyRecordedSize(st);
    el.aspects.querySelectorAll('[data-a]').forEach(x => x.classList.toggle('on', x.dataset.a === aspect));
    paintSize();
    el.seed.value = st.seed === null ? '' : st.seed;
    pinsByVerb.generate.restoreFrom(st.loras, st.suspended_loras);
    setLoraMult(st.lora_multiplier ?? 1, false, 'generate');
    renderLoras();
    setDenoise(st.denoise);
    setScale(st.scale_mode);   // absent in states saved before the Scale toggle -> default Rescale
    // Programmatic workflow changes (preset/ReUse/restore) never fired
    // el.wf's change event, so the previous family's pin survived into
    // a family that has none (cheap-wins 2026-12-11). Reload + repaint.
    loadPinForCurrentWf();
    if (raw && raw.mask) applyMaskState(raw.mask);
    else if (opts.syncLink) applyLinkSync('generate', 'mask');
    else {
      // Pre-split _last/session (shared-stack era, no mask
      // sub-state): Mask inherits the stack it used to share.
      copyPins(pinsByVerb.generate, pinsByVerb.mask);
      multByVerb.mask = multByVerb.generate;
      if (linkPrompt) el.mprompt.value = el.prompt.value;
    }
    activateVerbState(verb);
    renderLoras();
    if (stack || previewUrl) syncRefImage();
  }
  let savedPresets = [];
  const presetNamespace = () => (verb === 'mask' ? 'mask' : 'generate');
  async function loadPresets() {
    const ns = presetNamespace();
    el['preset-label'].textContent = ns === 'mask' ? 'Mask presets' : 'Presets';
    try {
      const d = await api('/presets?namespace=' + ns);
      if (presetNamespace() !== ns) return null;   // verb moved on mid-fetch
      savedPresets = d.presets || [];
      const cur = el['preset-pick'].value;
      el['preset-pick'].innerHTML = `<option value="">${ns === 'mask' ? 'Mask presets…' : 'Presets…'}</option>` +
        savedPresets.map(p => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join('');
      if (savedPresets.some(p => p.name === cur)) el['preset-pick'].value = cur;
      return d.last;
    } catch { return null; }
  }
  el['preset-pick'].addEventListener('change', () => {
    const p = savedPresets.find(x => x.name === el['preset-pick'].value);
    if (!p) return;
    if (verb === 'mask') applyMaskState(p.state, { syncLink: true }); else applyState(p.state, { syncLink: true });
    say(`applied ${verb === 'mask' ? 'mask ' : ''}preset “${p.name}”`);
  });
  el['preset-refresh'].addEventListener('click', async () => {
    await loadPresets();
    say('presets refreshed');
  });
  el['preset-save'].addEventListener('click', async () => {
    const name = cleanName(prompt('Preset name:', el['preset-pick'].value || ''));
    if (!name) return;
    try {
      await api('/presets', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, namespace: presetNamespace(),
          state: verb === 'mask' ? collectMaskState()
            : presetState(collectState(), el.lock.checked) }) });
      await loadPresets();
      el['preset-pick'].value = name;
      say(`saved preset “${name}”`);
    } catch (e) { say(e.message, true); }
  });
  el['preset-del'].addEventListener('click', async () => {
    const name = el['preset-pick'].value;
    if (!name) { say('pick a preset to delete', true); return; }
    if (!confirm(`Delete preset “${name}”?`)) return;
    try {
      await api('/presets/' + encodeURIComponent(name) + '?namespace=' + presetNamespace(), { method: 'DELETE' });
      await loadPresets();
      say(`deleted preset “${name}”`);
    } catch (e) { say(e.message, true); }
  });
  const saveLast = () => {
    if (!restored) return;
    fetch(API + '/last', { method: 'PUT', keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ state: collectState() }) }).catch(() => {});
  };
  const scheduleSave = debounce(saveLast, 800);
  for (const ev of ['input', 'change', 'click']) {
    panel.addEventListener(ev, e => {
      if (!e.target.closest('[data-panel="generate"], [data-panel="mask"], [data-id="shared-lp"]')) return;
      if (e.target.closest('.st-verbswitch, [data-id="pips"]')) return;
      // LoRA tray changes belong in _last too (studio eval §6) — but not
      // every slider tick / search keystroke: those save on release.
      if (ev === 'input' && e.target.closest('.st-loraui')) return;
      scheduleSave();
    });
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden && scheduleSave.pending()) scheduleSave.flush(); });

  // Link toggles (2026-12-27): persisted, default off. Turning one
  // ON syncs immediately from the current verb; switching verbs
  // syncs in showVerb. The prompt toggle has two surfaces (Generate
  // + Mask prompt heads) sharing one state.
  function paintLinkToggles() {
    const paint = (btn, on) => {
      if (!btn) return;
      btn.classList.toggle('on', on);
      btn.setAttribute('aria-pressed', String(on));
      btn.textContent = on ? '🔗 Linked' : '🔗 Link';
    };
    paint(el['link-loras'], linkLoras);
    paint(el['link-prompt'], linkPrompt);
    paint(el['link-prompt-mask'], linkPrompt);
  }
  function setLink(kind, on) {
    if (kind === 'loras') { linkLoras = on; saveLink(LINK_LORAS_KEY, on); }
    else { linkPrompt = on; saveLink(LINK_PROMPT_KEY, on); }
    if (on && (verb === 'generate' || verb === 'mask')) {
      applyLinkSync(verb, verb === 'mask' ? 'generate' : 'mask');
      renderLoras();
      scheduleSave();
    }
    paintLinkToggles();
  }
  el['link-loras'].addEventListener('click', () => setLink('loras', !linkLoras));
  el['link-prompt'].addEventListener('click', () => setLink('prompt', !linkPrompt));
  el['link-prompt-mask'].addEventListener('click', () => setLink('prompt', !linkPrompt));
  paintLinkToggles();

  el.reuse.addEventListener('click', async () => {
    const recipe = await studioState().applySettingsTo();
    const st = studioState().get();
    if (!recipe) {
      say(st.path ? 'working image has no usable provenance record' : 'no working image — set one from Gallery, Ladder, or a candidate', true);
      return;
    }
    applyState(recipe, { syncLink: true });
    say(await restoreReportLine(recipe));
  });

  // Restore Settings from Pinned (2026-12-09): the pinned baseline's own
  // embedded recipe, loaded through the SAME provenance endpoint +
  // recipeFromRecord normalizer as ReUse (applySettingsFromPath in
  // studio-state.js). applyState carries the S5 rule: an ambiguous or
  // unknown workflow id (klein's shared gen/edit graphs) leaves the
  // current Generate/Edit mode untouched — never a guess.
  el.restorepin.addEventListener('click', async () => {
    if (!pin) return;
    const recipe = await studioState().applySettingsFromPath(pin.path);
    if (!recipe) {
      say('pinned image has no usable provenance record', true);
      return;
    }
    applyState(recipe, { syncLink: true });
    say(await restoreReportLine(recipe));
  });

  // Restore report (2026-12-09): one-line "what restored / what couldn't"
  // instead of silently applying partial settings. The only fetch-checked
  // field is input_image — same HEAD gallery-file check the working store
  // uses for validity (restoreReport in studio-state.js builds the line).
  async function restoreReportLine(recipe) {
    const missing = [];
    if (recipe.input_image) {
      try {
        const r = await fetch(galleryFileUrl(recipe.input_image), { method: 'HEAD' });
        if (!r.ok) missing.push('input image (file missing)');
      } catch { missing.push('input image (file missing)'); }
    }
    return restoreReport(recipe, missing);
  }

  // ── mask: its own generation panel. The mask run is single-shot and
  // lands as a CANDIDATE — never auto-promoted; the user picks the masked
  // result over the source with ⬇. The painted mask stays across runs on
  // the same source and resets only when the source changes (openWorking /
  // showVerb own that). The model picker is driven by the workflow schema,
  // not a preset dropdown: the verb picks the variant (mask-inpaint), the
  // user picks the model.
  //
  // Enabled set — which edit workflows have a Studio mask path. Klein
  // family routes to comfy_inpaint_klein / klein_9b_v2 (the composite-back
  // engines); 'krea2-ref' routes to comfy_repaint — the FaceCycle Krea2
  // repaint engine, wired into update.py inpaint (2026-12-18). 'moss-edit'
  // stays listed-disabled: foxden/generate has no mask field and no Moss
  // masked workflow exists yet.
  const MASK_EDIT_WORKFLOWS = new Set(['klein-4b', 'klein', 'klein_9b_v2', 'krea2-ref']);   // klein-4b self-edits via denoise (2026-11-17 swap)
  let maskModel = 'klein-4b';   // selected edit workflow id
  const modelLabel = m => /^[0-9]/.test(m) ? m.toUpperCase() : m[0].toUpperCase() + m.slice(1);
  async function loadMaskModels() {
    let families = null;
    try {
      const s = await fetch('/api/foxden/workflows/schema');
      if (s.ok) families = (await s.json()).families || null;
    } catch { /* fall back to the /config families map below */ }
    if (!families) families = FAMILY_MODELS;
    const sel = el.mmodel;
    sel.innerHTML = '';
    const options = [];
    for (const [fam, fd] of Object.entries(families || {})) {
      for (const [model, v] of Object.entries((fd && fd.models) || {})) {
        if (!v || !v.edit) continue;   // edit-role models only
        options.push({ family: fam, model, edit: v.edit,
          label: `${modelLabel(fam)} ${modelLabel(model)}` });
      }
    }
    // klein workflows self-edit via denoise (2026-11-17 swap) — their family
    // entries have no edit role, so add them explicitly or the picker only
    // offers moss.
    const kleinAdd = [['4b', 'klein-4b', 'Klein 4B'], ['9b', 'klein', 'Klein 9B']];
    for (const [model, id, label] of kleinAdd) {
      if (!options.some(o => o.edit === id))
        options.unshift({ family: 'klein', model, edit: id, label });
    }
    for (const o of options)
      if (o.edit === 'klein_9b_v2') o.label = 'Klein 9B v2 (2 refs)';
    // Both sources failed: Klein 4B is the one mask path that exists.
    if (!options.length) options.push({ family: 'klein', model: '4b', edit: 'klein-4b', label: 'Klein 4B' });
    for (const o of options) {
      const opt = document.createElement('option');
      opt.value = o.edit;
      const enabled = MASK_EDIT_WORKFLOWS.has(o.edit);
      opt.disabled = !enabled;
      opt.textContent = enabled ? o.label : `${o.label} (mask path coming)`;
      sel.appendChild(opt);
    }
    const firstEnabled = options.find(o => MASK_EDIT_WORKFLOWS.has(o.edit));
    maskModel = firstEnabled ? firstEnabled.edit : options[0].edit;
    sel.value = maskModel;
  }
  el.mmodel.addEventListener('change', () => { maskModel = el.mmodel.value; if (loraUI.auto) loraUI.openRoot = null; renderLoras(); });
  el.mdenoise.addEventListener('input', () => {
    el['mdenoise-val'].textContent = (+el.mdenoise.value).toFixed(2);
  });

  let maskRunning = false;
  async function runMask() {
    setMaskSoft(true);   // Run mask edit clicked: mask tint softens
    closeSaveDrop();
    if (revealBlocks('running another mask edit')) return;
    if (maskRunning || !stack) { if (!stack) say('no working image — set one first', true); return; }
    const srcEntry = source(stack);
    if (!srcEntry.path) { say('working image has no server path', true); return; }
    if (!MASK_EDIT_WORKFLOWS.has(maskModel)) { say('this model has no mask path yet', true); return; }
    if (!maskCanvas || !maskHasWhite()) { say('paint a region to regenerate first', true); return; }
    // Reveal snapshot: the pre-run working image (the mask source),
    // captured now and bound to the result when it lands.
    const revealSnapshot = captureRevealSnapshot(srcEntry);
    const useRandom = el.mrandom.checked;
    const seed = useRandom ? null : (parseInt(el.mseed.value, 10) || 0);
    maskRunning = true;
    el.runbtn.disabled = true;
    busy = true;
    setFabProgress(0.05, '…');
    queueSavePanel.setGenerating(true);
    try {
      const maskUrl = maskCanvas.toDataURL('image/png');
      captureLastMask(maskUrl);               // this mask is now the "last used" one
      const body = { path: srcEntry.path, prompt: el.mprompt.value,
        loras: pinsByVerb.mask.payload(multByVerb.mask),
        mask_b64: maskUrl,
        denoise: parseFloat(el.mdenoise.value) || 0.45,
        seed, random: useRandom,
        detail_crop: !!(el['mdetail'] && el['mdetail'].checked),
        workflow: maskModel };
      const r = await fetch('/api/update/inpaint-async', { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
      const { job_id } = await r.json();
      const data = await pollJob(job_id);
      el.mseed.value = String(data.seed);
      // Candidate flow (mirrors generate()'s completion): the masked result
      // lands as a candidate and is previewed — it never auto-promotes, and
      // the painted mask stays put for the next run on the same source.
      // data.image is a data URL (base64 PNG), not a view URL — it works as
      // an img src for the strip and the canvas. data.render_path is the
      // gallery path, or null when the store failed: the candidate still
      // previews, but ⬇ stays unavailable (see renderCandidates).
      const cand = { url: data.image, path: data.render_path || '', recipe: 'masked-inpaint', masked: true };
      recordLandedInHistory([cand]);   // pathless (store failed) stays candidate-only
      cands.startRun([cand]);
      noteCandidatesArrived();
      renderCandidates();
      previewed = cand;
      previewUrl = cand.url;
      // The preview always lands (see the candidate tap): a new Result
      // resets the selector and lands on img-b.
      refMode = 'result'; splitOn = false; cmpPct = 100;
      showResult();
      bindRevealContext(revealSnapshot, cand,
        'That mask result was not stored on the server, so reveal cannot flatten into it — it previews only.');
      // Re-render so header buttons track the landing preview (2026-12-18:
      // same race the generate path had — renderCandidates ran before
      // previewed was set, so ⬇ push-canvas landed greyed after a mask run).
      renderCandidates();
      // render_path is null when the store failed: the candidate still
      // previews from its data URL, but ⬇ and saving stay unavailable —
      // say so plainly instead of pointing at a ⬇ that isn't there.
      if (data.render_path) {
        showToast(`Mask edit complete — seed ${data.seed}`);
        say(`mask edit done (seed ${data.seed}) — tap ⬇ by the source thumbnail to advance it to the working image`);
      } else {
        toast(`Mask edit complete — but the render could not be saved to the gallery, so it previews only; ⬇ and saving stay unavailable`, true);
        say(`mask edit done (seed ${data.seed}) — the render could not be saved to the gallery, so it previews only and ⬇ stays unavailable`);
      }
    } catch (err) {
      say('mask run failed: ' + err.message, true);
    }
    maskRunning = false; busy = false;
    el.runbtn.disabled = false;
    setFabProgress(0, null);
    queueSavePanel.setGenerating(false);
  }
  async function pollJob(jobId) {
    const started = Date.now();
    for (;;) {
      if (Date.now() - started > 15 * 60 * 1000) throw new Error('job timed out after 15 minutes');
      await new Promise(res => setTimeout(res, 2000));
      const r = await fetch(`/api/update/jobs/${jobId}`);
      if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail || r.status));
      const job = await r.json();
      if (job.status === 'done') return job.result;
      if (job.status === 'error') throw new Error(job.error || 'job failed');
      el.mstatus.textContent = `ComfyUI ${job.status}…`;
      setFabProgress(Math.min(0.9, (Date.now() - started) / 300000), '⏳');
    }
  }

  // Preview reset: clears a candidate preview off the canvas (openWorking
  // calls it when the working image changes) and repaints the stack view.
  function clearPreview() {
    if (!previewUrl) return;
    previewUrl = null;
    if (stack) showCurrent(); else syncComparer();
  }

  // ── provenance panel ──
  async function renderProvenance() {
    const st = studioState().get();
    if (!st.path) {
      el.provtable.innerHTML = '<span class="st-hintline">no working image</span>';
      el.parentchain.innerHTML = '<span class="st-hintline">no working image</span>';
      return;
    }
    let rec = st.provenance;
    if (!rec || st.dirty.provenance) rec = await studioState().refreshProvenance();
    if (!rec) {
      el.provtable.innerHTML = '<span class="st-hintline">no provenance record (pre-provenance image)</span>';
      el.parentchain.innerHTML = '';
      return;
    }
    const rows = [
      ['Workflow', esc(rec.workflow || '—')],
      ['Seed', `<span class="mono">${rec.seed ?? '—'}</span>`],
      ['Steps', esc(rec.steps ?? '—')],
      ['LoRAs', (rec.loras || []).map(l => `<span class="mono">${esc(l.name)} ${l.strength_model}</span>`).join('<br>') || '—'],
      ['Denoise', rec.denoise != null ? rec.denoise : '—'],
      ['Prompt', esc(rec.prompt || '—')],
    ];
    el.provtable.innerHTML = `<table class="st-provtable">${rows.map(([k, v]) =>
      `<tr><td>${k}</td><td>${v}</td></tr>`).join('')}</table>`;
    // Parent chain: walk parent_image upward (bounded), current highlighted.
    const chain = [{ rec }];
    let p = rec.parent_image, guard = 0;
    while (p && guard < 8) {
      try {
        const r = await fetch(`${API}/provenance?path=${encodeURIComponent(p)}`);
        if (!r.ok) { chain.push({ path: p, rec: null }); break; }
        const pr = await r.json();
        chain.push({ rec: pr });
        p = pr.parent_image;
      } catch { chain.push({ path: p, rec: null }); break; }
      guard++;
    }
    chain.reverse();   // oldest first
    el.parentchain.innerHTML = chain.map((n, i) => {
      const isCur = i === chain.length - 1;
      const nm = n.rec ? n.rec.path.split('/').pop() : (n.path || '?').split('/').pop();
      const sub = n.rec ? `${n.rec.source_module || ''}${n.rec.workflow ? ' · ' + n.rec.workflow : ''}${n.rec.seed != null ? ' · seed ' + n.rec.seed : ''}` : 'record missing';
      return `${i > 0 ? '<span class="arrow">▼</span>' : ''}` +
        `<div class="node${isCur ? ' cur' : ''}"><div><b>${isCur ? 'current' : esc(nm)}</b><small>${esc(sub)}</small></div></div>`;
    }).join('');
  }

  // ── generation history (2026-11-27) ──
  // The stack as an interactive list, oldest first. View jumps to an
  // entry; Make base makes it the next run's source (the view follows —
  // the base is always the viewed entry); Back steps to the previous
  // entry and re-bases to it in one move. Before stays the compare
  // preview (display-only). Provenance below is the read-only record
  // of the same rows.
  // The painted mask belongs to the run source: when the base changes,
  // the old mask is for the wrong image — reset it, mirroring
  // promoteCandidate (which does the same on advance).
  function resetMaskForSourceChange() {
    captureLastMask(); maskCanvas = null; maskPainted = false; maskUndoStack = [];
    if (verb === 'mask') initMaskForSource();
  }
  // Leaving a preview behind when the history moves the view: saveAs
  // prefers a previewed candidate, so a stale preview would make Save
  // act on the candidate, not the viewed entry.
  function dropPreview() {
    previewed = null;
    clearPreview();
    renderCandidates();
  }
  function renderHistory() {
    const body = el['hist-strip'];
    if (!body) return;
    paintCandDrawer();
    body.innerHTML = '';
    const bar = document.createElement('div');
    bar.className = 'st-histbar';
    const back = document.createElement('button');
    back.textContent = '↩ Back';
    back.title = 'Step back one entry and make it the base';
    back.disabled = !(stack && canRevert(stack));
    back.addEventListener('click', stepBackInHistory);
    const hint = document.createElement('span');
    hint.className = 'st-hintline';
    hint.textContent = stack
      ? "Viewing restores pixels only — the seed, prompt and LoRA settings stay as they are, so generating from an old entry uses today's settings."
      : 'no working image — landed renders will collect here';
    bar.append(back, hint);
    body.appendChild(bar);
    if (!stack) return;
    const thumbs = document.createElement('div');
    thumbs.className = 'st-histthumbs';
    for (const row of lineage(stack)) {
      const e = row.entry;
      const b = document.createElement('button');
      b.className = 'st-histthumb' + (row.isCurrent ? ' cur' : '');
      b.disabled = !!e.missing;
      b.title = e.missing ? `History entry ${row.index + 1} — temp file gone`
        : `View history entry ${row.index + 1} on the stage`;
      b.setAttribute('aria-label', b.title);
      const im = document.createElement('img');
      im.src = e.url; im.alt = '';
      // Entries live while their temp files do: a thumb that stops
      // loading marks the entry gone (honest, kept in place, cycle
      // skips it) instead of pretending it is still viewable.
      im.addEventListener('error', () => {
        if (!e.missing) { e.missing = true; renderHistory(); }
      });
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = [row.isCurrent ? 'CURRENT' : '', row.isBase ? 'BASE' : '',
        row.index === 0 ? 'ORIGINAL' : ''].filter(Boolean).join(' · ') || `#${row.index + 1}`;
      b.append(im, tag);
      if (e.missing) {
        const gone = document.createElement('span');
        gone.className = 'gone'; gone.textContent = '⚠ temp file gone';
        b.appendChild(gone);
      }
      b.addEventListener('click', () => openHistoryEntry(row.index));
      thumbs.appendChild(b);
    }
    body.appendChild(thumbs);
  }
  // History thumb click = stage takeover: the entry fills the stage
  // (pan/zoom as usual), ‹ › cycle through history, Esc / ✕ returns
  // to whatever was viewed before, Set as working image promotes it.
  function openHistoryEntry(index) {
    if (!stack) return;
    const entry = stack.entries[index];
    if (!entry || entry.missing) return;
    if (!histView) {
      histView = { idx: stack.idx, previewed, previewUrl };
    }
    stack = selectEntry(stack, index);
    previewed = { path: entry.path, url: entry.url,
      recipe: entry.recipe || null, masked: !!entry.masked };
    previewUrl = entry.url;
    refMode = 'result'; splitOn = false; cmpPct = 100;
    el['hist-view'].hidden = false;
    el['hist-label'].textContent = `History ${index + 1}/${stack.entries.length}`;
    el['hist-base'].disabled = index === stack.sourceIdx;
    el['hist-set'].disabled = !entry.path;
    showResult();
    renderCandidates(); renderHistory();
  }
  function cycleHistory(dir) {
    if (!stack || !histView) return;
    const n = stack.entries.length;
    for (let step = 1; step <= n; step++) {
      const i = ((stack.idx + dir * step) % n + n) % n;
      if (!stack.entries[i].missing) { openHistoryEntry(i); return; }
    }
  }
  function closeHistoryView(restore = true) {
    if (!histView) { el['hist-view'].hidden = true; return; }
    const back = histView;
    histView = null;
    el['hist-view'].hidden = true;
    if (!restore || !stack) { renderHistory(); return; }
    stack = selectEntry(stack, Math.min(back.idx, stack.entries.length - 1));
    previewed = back.previewed;
    previewUrl = back.previewUrl;
    if (previewUrl) showResult(); else showCurrent();
    renderCandidates(); renderHistory();
  }
  function stepBackInHistory() {
    if (!stack || !canRevert(stack)) return;
    const wasViewing = !!histView;
    stack = stepBack(stack);
    dropPreview();
    showCurrent();
    resetMaskForSourceChange();
    if (wasViewing) openHistoryEntry(stack.idx);
    renderHistory();
    refreshProvenanceIfOpen();
    say(`back to ${current(stack).name} — base follows`);
  }
  // ── fullscreen (immersive) mode ──
  // Candidates drawer (S1, 2026-12-09): the CANDIDATES button is the
  // drawer's in-flow header (see .st-candoverlay .ov-head) — it always
  // sits at the top of the drawer and moves with it, so it can never
  // cover the candidates or the save actions. Toggling just expands /
  // collapses the drawer BODY below the header; the label arrow tracks
  // the state. The old fixed floating tab + JS height-following
  // (syncBottomHandle) are gone entirely.
  function syncCandHead() {
    el.bottomhandle.textContent = el.candoverlay.classList.contains('open')
      ? 'CANDIDATES ▾' : 'CANDIDATES ▴';
  }
  function setImmersive(on) {
    root.classList.toggle('st-immersive', on);
    el.imm.textContent = on ? '⧉ Expanded' : '⛶ Fullscreen';
    if (!on) { el.candoverlay.classList.remove('open'); el.loraoverlay.classList.remove('open'); el.promptdrawer.classList.remove('open'); syncCandHead(); }
    else fitFrame();
    if (!on) requestAnimationFrame(fitFrame);
  }
  el.imm.addEventListener('click', () => setImmersive(!root.classList.contains('st-immersive')));
  el.edgetab.addEventListener('click', () => setImmersive(false));   // the ONLY way back — always visible
  el.bottomhandle.addEventListener('click', () => { el.candoverlay.classList.toggle('open'); syncCandHead(); });
  el.candoverlay.addEventListener('click', e => {
    if (e.target === el.candoverlay) { el.candoverlay.classList.remove('open'); syncCandHead(); }
  });
  // LoRA inspector overlay: same bottom-sheet open/close as the
  // candidates overlay (button, ✕, backdrop tap).
  el.lorapop.addEventListener('click', () => { renderLoraOverlay(); el.loraoverlay.classList.add('open'); });
  // S7: sort select — re-render only while the inspector is open.
  el.lovsort.addEventListener('change', () => {
    loraUI.ovSort = el.lovsort.value === 'date' ? 'date' : 'name';
    if (el.loraoverlay.classList.contains('open')) renderLoraOverlay();
  });
  // Closing re-renders the tray (2026-12-16): covers numeric entry and
  // mid-drag closes that never fired a change event.
  const closeLoraOverlay = () => { el.loraoverlay.classList.remove('open'); renderLoras(); };
  el.loraclose.addEventListener('click', closeLoraOverlay);
  el.loraoverlay.addEventListener('click', e => {
    if (e.target === el.loraoverlay) closeLoraOverlay();
  });
  // Generation history (2026-12-18): the drawer History tab beside
  // Candidates — header / mode-bar / More all land there.
  el.history.addEventListener('click', () => setStripTab('history', true));
  el['hist-prev'].addEventListener('click', () => cycleHistory(-1));
  el['hist-next'].addEventListener('click', () => cycleHistory(1));
  el['hist-close'].addEventListener('click', () => closeHistoryView(true));
  el['hist-set'].addEventListener('click', () => {
    if (stack && current(stack)) promoteCandidate(current(stack));
  });
  el['hist-base'].addEventListener('click', () => {
    if (!stack) return;
    stack = setViewedAsBase(stack);
    resetMaskForSourceChange();
    el['hist-base'].disabled = true;
    renderHistory();
    say(`base: ${current(stack).name}`);
  });
  // Takeover keys: ‹ › cycle, Esc back — never while typing.
  document.addEventListener('keydown', e => {
    if (!histView || !panel.classList.contains('active')) return;
    const t = e.target;
    if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
    if (e.key === 'Escape') { e.preventDefault(); closeHistoryView(true); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); cycleHistory(-1); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); cycleHistory(1); }
  });
  // ── clipboard round-trip (2026-11-27) ──
  // Paste: the button reads the clipboard (needs permission + a secure
  // context, so it is usually unavailable over tailnet http); Ctrl/Cmd+V
  // uses the paste event, which needs no clipboard-read permission.
  // The listener is document-level — a paste with focus on the body
  // never reaches the panel — but fires only while Studio is the active
  // tab. Image items are checked FIRST (2026-11-28): an image paste
  // used to die silently whenever focus sat in a text field, because
  // the focus check ran before the clipboard was ever looked at — and
  // an image can't be pasted into a text field anyway, so intercepting
  // it there loses nothing. With no image item the event is left
  // completely alone, so text pastes proceed normally. The pasted image
  // becomes the working image (not a silent candidate) — that is what
  // "paste it back as an update" means.
  async function pasteFromClipboard() {
    // Guard paste while a render is busy (2026-11-27): a mid-run repaste
    // replaces the stack, and the completion handler then lands its
    // preview on the wrong stack — ⬇ would push the old source's render
    // onto the pasted image's stack.
    if (busy) return;
    if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') {
      say('clipboard read is unavailable here — copy an image, then paste it with Ctrl/Cmd+V (long-press → Paste on touch)', true);
      return;
    }
    let items;
    try { items = await navigator.clipboard.read(); }
    catch (err) { say(`clipboard read failed (${err.message}) — copy an image, then paste it with Ctrl/Cmd+V (long-press → Paste on touch)`, true); return; }
    for (const item of items || []) {
      const type = (item.types || []).find(t => t.indexOf('image/') === 0);
      if (!type) continue;
      try {
        const blob = await item.getType(type);
        const ext = (type.split('/')[1] || 'png').split('+')[0];
        const p = await importImageAsWorking(blob, { name: `pasted-image.${ext}`, origin: 'paste' });
        say(`working image: ${p}`);
      } catch (err) { say(`paste failed: ${err.message}`, true); }
      return;
    }
    say('no image on the clipboard', true);
  }
  el.paste.addEventListener('click', pasteFromClipboard);
  document.addEventListener('paste', async e => {
    if (!panel.classList.contains('active')) return;
    // Image items first (2026-11-28): the focus check used to run before
    // the clipboard was ever looked at, so an image paste died silently
    // whenever focus sat in a text field. An image can't be pasted into
    // a text field anyway, so an image item is intercepted no matter
    // where focus is; with no image item the event is left completely
    // alone and a text paste proceeds normally.
    const dt = e.clipboardData;
    const files = dt ? [...dt.items].filter(it => it.kind === 'file' && it.type.indexOf('image/') === 0)
      .map(it => it.getAsFile()).filter(Boolean) : [];
    if (!files.length) {
      // No image on the clipboard: a text paste proceeds normally, but
      // if focus is NOT in a text field the user almost certainly meant
      // an image paste — say so instead of failing silently. Focus in a
      // text field stays silent (they are probably pasting text).
      const t = e.target;
      if (!(t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable))) {
        say('no image on the clipboard — copy an image first', true);
      }
      return;
    }
    // Same busy guard as the Paste button (2026-11-27) — a mid-run
    // repaste replaces the stack under the completion handler. It
    // reports instead of failing silently, but only for image pastes:
    // text pastes during a render stay silent.
    if (busy) { say('a render is running — try the paste again when it finishes', true); return; }
    e.preventDefault();
    try {
      const p = await importImageAsWorking(files[0], { name: files[0].name || 'pasted-image.png', origin: 'paste' });
      say(`working image: ${p}`);
    } catch (err) { say(`paste failed: ${err.message}`, true); }
  });
  // Copy the working image: clipboard when available, download when
  // not — the message says which path was taken, never silent.
  el.copy.addEventListener('click', async () => {
    const st = studioState().get();
    if (!st.path) { say('no working image to copy', true); return; }
    try {
      const how = await copyImageToClipboard(galleryFileUrl(st.path), st.name || 'image.png');
      if (how === 'clipboard') say('copied to clipboard');
      else say('clipboard unavailable — downloaded the file instead', true);
    } catch (err) { say(`copy failed: ${err.message}`, true); }
  });
  // Save workflow (2026-12-19): rescue the canvas image's embedded
  // Comfy workflow into the Workflow tab vault — previewed candidate
  // first (what's on canvas), else viewed stack entry, else working.
  el['workflow-save'].addEventListener('click', () => {
    const path = (previewed && previewed.path)
      || (stack && current(stack) && current(stack).path)
      || studioState().get().path;
    if (!path) { say('no image on canvas to save a workflow from', true); return; }
    saveWorkflow({ root: 'studio', path }, (m, err) => say(m, err));
  });
  // Separate figure (2026-12-19): the canvas image (previewed candidate,
  // else viewed stack entry, else working image — same choice as Save
  // workflow) goes to Puppet Theater as a one-action separation. The
  // original file is untouched; Puppet builds a new project from a copy.
  el['separate-figure'].addEventListener('click', () => {
    const path = (previewed && previewed.path)
      || (stack && current(stack) && current(stack).path)
      || studioState().get().path;
    if (!path) { say('no image on canvas to separate', true); return; }
    window.dispatchEvent(new CustomEvent('ellieedit:send-to', { detail: {
      target: 'puppet', as: 'separate',
      urls: [galleryFileUrl(path)],
      names: [path.split('/').pop() || 'image.png'],
      source: 'Studio' } }));
  });
  wireRunButton(el.genfab, () => {
    if (busy) return;
    // The fab runs the ACTIVE tab: Generate generates, Mask runs the
    // mask edit, Provenance has nothing to run — go generate instead.
    if (verb === 'mask') runMask();
    else if (verb === 'generate') generate();
    else { showVerb('generate'); generate(); }
  });
  // Immersive prompt drawer (2026-11-18): the rail (and its prompt
  // fields) is hidden in fullscreen, so a bottom-left pop-out mirrors
  // the ACTIVE verb's prompt — Generate → prompt, Mask → mprompt,
  // Provenance falls back to the Generate prompt. Two-way sync: opening
  // fills from the field, typing in the drawer writes back, and typing
  // in the main field while the drawer is open updates the drawer.
  const activePromptEl = () => (verb === 'mask' ? el.mprompt : el.prompt);
  const syncDrawerFromField = () => { el['promptdrawer-text'].value = activePromptEl().value; };
  const openPromptDrawer = () => { syncDrawerFromField(); el.promptdrawer.classList.add('open'); };
  const closePromptDrawer = () => el.promptdrawer.classList.remove('open');
  el.promptfab.addEventListener('click', () => {
    el.promptdrawer.classList.contains('open') ? closePromptDrawer() : openPromptDrawer();
  });
  el['promptdrawer-close'].addEventListener('click', closePromptDrawer);
  el['promptdrawer-text'].addEventListener('input', () => { activePromptEl().value = el['promptdrawer-text'].value; });
  el.prompt.addEventListener('input', () => { if (el.promptdrawer.classList.contains('open') && verb !== 'mask') syncDrawerFromField(); });
  el.mprompt.addEventListener('input', () => { if (el.promptdrawer.classList.contains('open') && verb === 'mask') syncDrawerFromField(); });
  let toastTimer;
  function showToast(msg) {
    el.toasttext.textContent = msg;
    el.toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove('show'), 2600);
  }
  // Candidates overlay (immersive): opened only by its CANDIDATES
  // handle — a landed run never auto-expands it (2026-12-18).
  function setFabProgress(frac, label) {
    el.fabring.style.setProperty('--p', frac > 0 ? `${Math.round(frac * 100)}%` : '0%');
    el.genfab.classList.toggle('running', frac > 0 && frac < 1);
    el.fabinner.innerHTML = label != null ? label : '⚡<br>Gen';
  }

  // ── send-to receive (Studio target): set the working image ──
  registerReceiver('studio', { canAccept: () => ({ ok: true }) });
  window.addEventListener('ellieedit:studio-set-working', async e => {
    const d = e.detail || {};
    if (d.path) {
      studioState().set(d.path, String(d.source || 'send').toLowerCase(), { name: d.name });
      return;
    }
    if (!d.url) return;
    // Path-less payload (Puppet composite export URL): bound it to a
    // gallery-addressable path first — one bounded /api/filters/store
    // write, source_module "studio" — then set the store.
    try {
      const blob = await (await fetch(d.url)).blob();
      const dataUrl = await new Promise((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(fr.result); fr.onerror = rej;
        fr.readAsDataURL(blob);
      });
      const r = await fetch('/api/filters/store', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ image_b64: dataUrl, source_module: 'studio' }) });
      if (!r.ok) throw new Error(`store failed: ${r.status}`);
      const { render_path } = await r.json();
      studioState().set(render_path, String(d.source || 'send').toLowerCase(), { name: d.name });
    } catch (err) {
      toast(`could not set working image: ${err.message}`, true);
    }
  });

  // ── Gallery pair bridge (G11, 2026-12-09; event-based 2026-12-19f)
  // ── pairs arrive via the ellieedit:studio-send-pair window event —
  // the SAME mechanism as the set-working listener above, which is
  // proven to work on every device (the module-state bridge kept
  // failing to wire in the field). acceptPairFromGallery is hoisted.
  // workflow already two-image (caps.refs >= 2) → keep it; (b) the current
  // family has a two-image variant → switch the model toggle; (c) first
  // available two-image workflow in config order wins. Slots: image1 →
  // working image (reference 1) via the existing send-to mechanism,
  // image2 → the Reference 2 slot (a gallery path, fetched into the slot
  // like a picked File).
  window.addEventListener('ellieedit:studio-send-pair', e => {
    const d = e.detail || {};
    if (!d.path1 || !d.path2) return;
    acceptPairFromGallery(d.path1, d.path2).catch(err => toast(`send 2 failed: ${err.message}`, true));
  });
  async function acceptPairFromGallery(path1, path2) {
    if (!path1) return false;
    // Nearest two-input workflow (2026-12-19): keep current, else same
    // model other mode, same family, then config order. No candidate =
    // honest refusal, second image never silently dropped.
    const target = pickTwoInputWorkflow({
      family: el.wf.value, model: wfModel, edit: wfEdit,
      families: FAMILY_MODELS, wfDefs });
    if (!target) { toast('no two-image workflow available for the pair', true); return false; }
    if (!target.keep) {
      if (![...el.wf.options].some(o => o.value === target.family && !o.disabled)) {
        toast(`cannot switch to ${target.family} — unavailable`, true);
        return false;
      }
      el.wf.value = target.family;
      restoreFamilyState();
      const v2 = familyVariants();
      if (target.model && v2 && v2[target.model]) wfModel = target.model;
      wfEdit = !!target.edit;
      saveFamilyState(); renderVariants();
      if (loraUI.auto) loraUI.openRoot = null;
      renderLoras();
    }
    // Slots: image 1 becomes the working image (reference 1), image 2 the
    // Reference 2 slot.
    try {
      const blob = await (await fetch(galleryFileUrl(path2))).blob();
      setRef2({ file: new File([blob], path2.split('/').pop(), { type: blob.type || 'image/png' }),
                name: path2.split('/').pop(), url: URL.createObjectURL(blob) });
    } catch (err) { toast(`reference 2 fetch failed: ${err.message}`, true); return false; }
    sendImageToStudio(path1);
    say(`pair received: working + ref2 → keep=${!!target.keep} composed=${composeWorkflow()} refs=${(curCaps().refs || 0)} (${target.keep ? 'workflow kept' : 'switched'})`);
    return true;
  }
  // (2026-12-19f: the old module-state pair bridge was removed — its
  // wiring never completed on one device in the field, silently
  // dropping pairs forever. Pairs now arrive via the window event
  // above, the same proven path as single-image sends.)

  // ── first paint: everything configures exactly ONCE, at mount. No
  // activation-event config reload — the store + session state survive
  // tab switches (chunk-A structural fix). ──
  (async () => {
    await loadConfig();
    loadPinForCurrentWf();   // after config: the pin is keyed to the family
    loadMaskModels();   // after loadConfig: the /config families map is its fallback
    const last = await loadPresets();
    if (last) applyState(last);
    restored = true;
  })();
  studioState().restore();
  showVerb('generate');
  renderCandidates(); renderHistory();
  void revert; void revertToOriginal;   // stack API surface (kept for the version contract; canRevert + stepBack are used by the History pop-up)

  return { showVerb, setBatch, saveAs, setImmersive };
}

registerModule({
  name: 'studio',
  label: 'Studio',
  icon: '🎨',
  order: 0,
  mount: (panel, jobbar) => mountStudio(panel, jobbar),
});

// ── Gallery → Studio bridge (2026-12-09, G11) ──
// The Gallery agent sends ONE or TWO images to Studio without editing
// studio.js's internals: these module-level exports delegate into the
// mounted instance via a registry mountStudio fills at mount.
//
//   sendImageToStudio(path, name)  — single image: reuses the EXISTING
//     send-to mechanism (ellieedit:studio-set-working), so the working
//     image flow is unchanged for Gallery's current single-image send.
//   sendPairToStudio(path1, path2) — two images. Precedence chain:
//     (a) Studio's current composed workflow already takes two images
//         (caps.refs >= 2) → keep it; images go to the working image
//         (reference 1) and Reference 2.
//     (b) else the current FAMILY has a two-image variant (e.g. klein
//         9b-v2) → switch the model toggle to it, same slots.
//     (c) else switch to the first family (config order) that has a
//         two-image workflow, same slots.
//     The single-image slot uses the same path event as above; Reference
//     2 accepts a gallery path by fetching its bytes into the slot.
//
// Both return false when Studio is not mounted (nothing to bridge into).
export async function sendImageToStudio(path, name) {
  if (!path) return false;
  window.dispatchEvent(new CustomEvent('ellieedit:studio-set-working',
    { detail: { path, name, source: 'gallery' } }));
  return true;
}
export async function sendPairToStudio(path1, path2) {
  // Event-based (2026-12-19f): the pair travels the SAME window-event
  // path as the single-image send above — Studio's mounted listener
  // (registered with the set-working listener at mount) picks it up.
  // The previous module-state bridge kept failing to wire on one device
  // (queue toast forever) while single sends worked — same mechanism,
  // no module-state dependency, no instance mismatch, no queue needed.
  if (!path1 || !path2) return false;
  window.dispatchEvent(new CustomEvent('ellieedit:studio-send-pair',
    { detail: { path1, path2 } }));
  return true;
}
