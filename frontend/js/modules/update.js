// Update module — workflow runner + version stack (2026-10-09d).
// Dropdown-driven preset runner: workflows are JSON templates served by the
// backend (workflows/ dir); the page injects source image, prompt, seed.
// Renders stay in-session (stack); only an explicit Save writes to the
// Library via the save-family machinery. No delete here by design.
import { registerModule } from '../shell.js';
import { createMoreButton } from './ee-more.js';
import { announceGalleryFiles, announceLibraryFiles } from './listing-sync.js';
import { createSendMenu } from '../components/send-menu.js';
import { attachTagChips, recordTag } from '../components/tag-picker.js';
import {
  createStack, current, source, isOriginal, canRevert, compareEntry,
  pushRender, setViewedAsBase, selectEntry, revert, revertToOriginal, saveable,
} from './update-stack.js';
// Zoom gesture math is shared with the viewers (2026-10-29):
// pinchScale, clampPan, wheelScale, dist. The binding is NOT
// shared — the viewers bind one image + swipe + click-to-close,
// while Update binds a comparer + mask + divider, so only the
// pure math is reused here.
import { dist, pinchScale, clampPan, wheelScale } from './zoom-viewer.js';
import { studioState, galleryFileUrl } from './studio-state.js';

function panelHTML() {
  return `
  <style>
    .upd-layout { display: flex; height: 100%; min-height: 0; }
    .upd-side { width: 300px; flex: 0 0 300px; overflow-y: auto; background: #12121f;
      border-right: 1px solid #2a2a44; padding: 12px; display: flex;
      flex-direction: column; gap: 18px; }
    .upd-sec { display: flex; flex-direction: column; gap: 8px; }
    .upd-sec h4 { margin: 0; font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase;
      color: #8a8aaa; font-weight: 600; }
    .upd-side label { font-size: 12px; color: #8a8aaa; }
    .upd-side select, .upd-side input[type=number], .upd-side input[type=text] {
      background: #1d1d33; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 7px 8px; font-size: 12px; min-height: 40px; width: 100%;
      box-sizing: border-box; }
    .upd-side input[type=range] { width: 100%; }
    .upd-row { display: flex; gap: 8px; align-items: center; }
    .upd-row .ee-btn { flex: 1; }
    .upd-row .ee-btn.primary { flex: 2; }
    .upd-seedbox { display: flex; align-items: center; gap: 5px; font-size: 12px; color: #8a8aaa;
      white-space: nowrap; }
    .upd-status { font-size: 11px; color: #6c6c8e; }
    #upd-prompt { min-height: 64px; max-height: 140px; resize: vertical; width: 100%;
      box-sizing: border-box; background: #1d1d33; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 8px; font-size: 12px; font-family: inherit; }
    .upd-main { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; touch-action: none; }
    .upd-stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center;
      padding: 12px; position: relative; overflow: hidden; touch-action: none; }
    .cmp { position: relative; max-width: 100%; max-height: 100%;
      display: none; touch-action: none; user-select: none; -webkit-user-select: none;
      transform-origin: center; }
    .upd-stage-mask { transform-origin: center; }
    .cmp img { display: block; position: absolute; inset: 0; width: 100%;
      height: 100%; max-width: none; max-height: none; object-fit: contain; }
    .cmp .cmp-b { position: absolute; inset: 0; overflow: hidden; }
    .cmp .cmp-b img { max-height: none; height: 100%; width: 100%; }
    .cmp .cmp-div { position: absolute; top: 0; bottom: 0; width: 3px; background: #7a6aaa;
      cursor: ew-resize; outline: none; z-index: 4; }
    .cmp .cmp-div:focus-visible { background: #b39ae0; }
    .cmp .cmp-div::after { content: '⇔'; position: absolute; top: 50%; left: 50%;
      transform: translate(-50%,-50%); background: #7a6aaa; color: #fff; border-radius: 50%;
      width: 34px; height: 34px; line-height: 34px; text-align: center; font-size: 15px; }
    .cmp .cmp-tag { position: absolute; top: 6px; font-size: 10px; background: rgba(0,0,0,0.6);
      padding: 2px 8px; border-radius: 8px; color: #b0b0d0; z-index: 3; }
    .cmp .cmp-tag.a { left: 6px; } .cmp .cmp-tag.b { right: 6px; }
    .upd-empty { color: #6c6c8e; font-size: 13px; text-align: center; max-width: 480px; }
    .upd-stage-mask { position: absolute; z-index: 5; display: none;
      cursor: crosshair; touch-action: none; border: 1px solid rgba(122,106,170,0.5); }
    .upd-mask-tools { display: flex; flex-direction: column; gap: 8px;
      font-size: 11px; color: #8a8aaa; }
    .upd-mask-tools .ee-btn.active { background: #3a2a5a; border-color: #b39ae0; color: #fff; }
    .upd-caption { font-size: 11px; color: #6c6c8e; line-height: 1.4; }
    .upd-stack-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .upd-stack-grid .ee-btn { min-height: 44px; }
    .stackpos { font-size: 11px; color: #8a8aaa; text-align: center; }
    @media (max-width: 900px) {
      /* Mobile triage (2026-12-17): saved prompts + prompt management +
         ReUse tuck into ⋯ More — stage + Run/Cancel stay core. */
      #upd-saved, [data-act="upd-save-prompt"], [data-act="upd-del-prompt"],
      [data-act="upd-reuse-working"] { display: none; }
      .upd-layout .ee-more-btn { display: inline-flex; }
      .upd-layout { flex-direction: column; }
      .upd-side { width: auto; flex: 0 0 auto; max-height: 46%; border-right: none;
        border-bottom: 1px solid #2a2a44; }
    }
  </style>
  <div class="upd-layout">
    <aside class="upd-side">
      <section class="upd-sec">
        <h4>Run</h4>
        <label>Preset
          <select id="upd-preset"><option value="">loading…</option></select></label>
        <div class="upd-row">
          <label style="flex:1">Seed
            <input type="number" id="upd-seed" value="0"></label>
          <span class="upd-seedbox"><input type="checkbox" id="upd-random" checked> random</span>
        </div>
        <label id="upd-denoise-lbl" style="display:none">Denoise
          <input type="range" id="upd-denoise" min="0.2" max="0.8" step="0.05" value="0.45">
          <span id="upd-denoise-val">0.45</span></label>
        <div class="upd-row">
          <button class="ee-btn primary" data-act="upd-run" id="upd-run" disabled>▶ Run</button>
          <button class="ee-btn" data-act="upd-cancel" id="upd-cancel" disabled>✕ Cancel</button>
        </div>
        <div class="upd-row">
          <button class="ee-btn" data-act="upd-reuse-working" title="Apply the working image's generation settings to the FoxDen form (store-driven ReUse)">♻ ReUse working</button>
        </div>
        <span class="upd-status" id="upd-status">send an image from the Gallery lightbox (✎ Update)</span>
      </section>
      <section class="upd-sec">
        <h4>Prompt</h4>
        <textarea id="upd-prompt" placeholder="prompt for the transform…"></textarea>
        <select id="upd-saved"><option value="">saved prompts…</option></select>
        <div class="upd-row">
          <button class="ee-btn" data-act="upd-save-prompt" title="Save current prompt">💾 Save</button>
          <button class="ee-btn" data-act="upd-del-prompt" title="Delete selected saved prompt">🗑</button>
        </div>
      </section>
      <section class="upd-sec">
        <h4>View — zoom the stage image only</h4>
        <div class="upd-row">
          <button class="ee-btn" data-act="upd-zoom-out" title="Zoom out">−</button>
          <button class="ee-btn" data-act="upd-zoom-in" title="Zoom in">＋</button>
          <button class="ee-btn" data-act="upd-zoom-fit" title="Reset zoom to fit">Fit</button>
          <span id="upd-zoom-val" style="font-size:12px;color:#8a8aaa;min-width:44px;text-align:center">100%</span>
        </div>
        <span class="upd-caption">Pinch over the stage image to zoom; two fingers pan. The sidebar is never zoomed — only the image box. 1× = fit.</span>
      </section>
      <section class="upd-sec upd-mask" id="upd-mask" style="display:none">
        <h4>Mask — paint on the stage image</h4>
        <div class="upd-mask-tools">
          <div class="upd-row">
            <button class="ee-btn" data-act="upd-mask-paint">🖌 Paint</button>
            <button class="ee-btn" data-act="upd-mask-erase">🧽 Erase</button>
          </div>
          <label>Brush <input type="range" id="upd-brush" min="4" max="120" value="40"></label>
          <label>Overlay <input type="range" id="upd-mask-opacity" min="0" max="100" value="55"></label>
          <label><input type="checkbox" id="upd-mask-show" checked> Show mask</label>
          <div class="upd-row">
            <button class="ee-btn" data-act="upd-mask-clear">Clear</button>
            <button class="ee-btn" data-act="upd-mask-undo" id="upd-mask-undo" disabled>↩ Undo</button>
          </div>
          <span id="upd-mask-source"></span>
          <span id="upd-mask-last"></span>
          <div class="upd-row">
            <button class="ee-btn" data-act="upd-mask-reapply" title="Re-apply the last mask, if it matches this base's size">↩ Re-apply last mask</button>
          </div>
          <span class="upd-caption" title="White = regenerate. Paint the region to change; everything else stays pixel-exact.">White = regenerate. Paint on the stage image; everything else stays pixel-exact. The last mask is kept when you set a new base, and can be re-applied if it matches the new base's size; on a size mismatch it is not auto-applied — paint or edit first.</span>
        </div>
      </section>
      <section class="upd-sec">
        <h4>Versions</h4>
        <div class="upd-stack-grid">
          <button class="ee-btn" data-act="upd-compare" id="upd-compare" disabled title="Show the before/after divider, starting closed on the new render">⇔ Compare</button>
          <button class="ee-btn" data-act="upd-set-base" title="Accept the viewed entry as the next run's source">Set viewed as base</button>
          <button class="ee-btn" data-act="upd-revert">← Revert</button>
          <button class="ee-btn" data-act="upd-forward" title="View the next existing generation">Forward →</button>
          <button class="ee-btn" data-act="upd-revert-orig">Revert to original</button>
        </div>
        <span class="stackpos" id="upd-pos">no stack</span>
        <span class="stackpos" id="upd-base-ind">No base set yet</span>
        <button class="ee-btn primary" data-act="upd-save" id="upd-save" disabled>💾 Save…</button>
        <div id="upd-save-dialog" style="display:none;border:1px solid #4a4a6c;border-radius:6px;padding:8px;gap:8px;flex-direction:column">
          <span class="upd-caption" id="upd-save-note">Choose how to save the viewed entry.</span>
          <button class="ee-btn primary" data-act="upd-save-overwrite" title="Overwrite the original source in place — no new file">Overwrite source</button>
          <button class="ee-btn" data-act="upd-save-new" title="Save the viewed entry as a new version next to the source">Save as new version</button>
          <label>Promote tag
            <input type="text" id="upd-save-tag" value="zengosoft"></label>
          <button class="ee-btn" data-act="upd-save-promote" title="Promote to Library, same machinery as before">⬆ Promote to Library</button>
          <button class="ee-btn" data-act="upd-save-cancel">Cancel</button>
        </div>
      </section>
      <section class="upd-sec">
        <h4>Send</h4>
        <span class="upd-caption">Send the viewed entry to another tab — a reference, not a copy. Only saving creates a file. Mask does not travel with Send To (the shared payload carries urls, not masks); mask travelling is Update-local, via Re-apply last mask above.</span>
        <span id="upd-send-wrap"></span>
      </section>
    </aside>
    <main class="upd-main">
      <div class="upd-stage" id="upd-stage">
        <div class="upd-empty" id="upd-empty">
          No image loaded.<br>Open the Gallery, tap an image, then <b>✎ Update</b>
          to start a version stack here.</div>
        <div class="cmp" id="upd-cmp">
          <img id="upd-img-a" alt="previous">
          <div class="cmp-b" id="upd-wrap-b"><img id="upd-img-b" alt="current"></div>
          <div class="cmp-div" id="upd-div" tabindex="0" role="slider"
            aria-label="before/after divider" aria-valuemin="0" aria-valuemax="100"
            aria-valuenow="50"></div>
          <span class="cmp-tag a" id="upd-tag-a">before</span>
          <span class="cmp-tag b" id="upd-tag-b">after</span>
        </div>
        <canvas id="upd-mask-canvas" class="upd-stage-mask"></canvas>
      </div>
    </main>
  </div>`;
}

class UpdateView {
  constructor(panel) {
    panel.innerHTML = panelHTML();
    this.panel = panel;
    this.el = {};
    for (const id of ['preset', 'seed', 'random', 'run', 'cancel', 'status', 'prompt',
      'saved', 'stage', 'empty', 'cmp', 'img-a', 'wrap-b', 'img-b', 'div',
      'tag-a', 'tag-b', 'pos', 'base-ind', 'save', 'save-dialog', 'save-tag',
      'send-wrap', 'compare', 'denoise', 'denoise-lbl',
      'denoise-val', 'mask', 'mask-canvas', 'mask-undo', 'mask-opacity',
      'mask-show', 'mask-source', 'mask-last', 'brush', 'zoom-val']) {
      this.el[id.replace(/-(\w)/g, (_, c) => c.toUpperCase())] =
        panel.querySelector(`#upd-${id}`);
    }
    this.stack = null;          // version-stack state (update-stack.js)
    this.presets = [];
    this.running = false;
    this.maskedMode = false;    // masked-inpaint recipe selected
    this.maskCanvas = null;     // offscreen mask (black bg, white = regen)
    this.maskImg = null;        // source image element for the mask view
    this.maskPainted = false;   // any white stroke laid down yet
    this.maskMode = 'paint';
    this.maskBrush = 40;
    this.maskOpacity = 0.55;
    this.maskShow = true;
    this.maskUndoStack = [];    // mask-canvas data URLs, one per stroke start
    this.lastMask = null;      // travelling mask: {dataUrl, width, height}
                               // kept when a new base is set; re-applied
                               // only if it matches the new base's size
    this.jobCancelled = false;
    // Zoom (2026-10-29): relative to fit — 1 = the fit size
    // fitComparer() computes, up to 4. The transform applies to
    // the comparer box AND the mask overlay only; the sidebar
    // (.upd-side) is a sibling of the stage and is never
    // transformed, so the tool panel stays in place.
    this.zoomScale = 1;
    this.zoomTx = 0; this.zoomTy = 0;
    this._zoomPinching = false;  // two fingers down: pinch/pan, never paint/drag
    this.compareOn = false;    // comparer is opt-in, never shown by default
    this.cmpPct = 100;          // when opened, start "closed" on the new render
    window.addEventListener('resize', () => this.fitComparer());

    this.loadPresets();
    this.loadSavedPrompts();
    this.bind();
    window.addEventListener('ellieedit:open-in-update',
      this.onOpenIn = e => this.openIn(e.detail || {}));
    window.addEventListener('ellieedit:tab-activated', e => {
      if (e.detail?.name === 'update') this.loadSavedPrompts();
    });
    // Stage 1: the working-image store lives outside the tab lifecycle —
    // an external "Set as working image" (Gallery 📌) loads here WITHOUT
    // any config-style reset: presets, prompt, seed, stack history all
    // keep their state. This subscription is the structural fix for the
    // chunk-A tab-reset bug class (pinned in tests/test_frontend.py).
    window.addEventListener('ellieedit:working-changed', e => {
      const d = e.detail || {};
      if (!d.path) return;
      const cur = this.stack ? source(this.stack).path : null;
      if (d.path === cur) return;   // own send-to already loaded it
      this.openIn({ url: galleryFileUrl(d.path), name: d.name, path: d.path });
    });
    studioState().subscribe(d => {
      if (!d.path) return;           // clearing never blank the stage
      if (d.path === (this.stack ? source(this.stack).path : null)) return;
      this.openIn({ url: galleryFileUrl(d.path), name: d.name, path: d.path });
    });
    studioState().restore();
    window.__upd = this;  // debug/probe hook
  }

  // ---- data ----------------------------------------------------------------
  async loadPresets() {
    try {
      const r = await fetch('/api/update/presets');
      const data = await r.json();
      this.presets = data.presets || [];
      const sel = this.el.preset;
      sel.innerHTML = '';
      for (const p of this.presets) {
        const o = document.createElement('option');
        o.value = p.file; o.textContent = p.name; o.title = p.description;
        sel.appendChild(o);
      }
      // Masked-inpaint recipe (2026-10-24): NOT a workflow file — it runs
      // Puppet's Klein inpaint graph + composite_back via /inpaint-async.
      const mi = document.createElement('option');
      mi.value = '__masked_inpaint'; mi.textContent = '🎭 Masked inpaint (Klein)';
      mi.title = 'Regenerate only the painted region, with a prompt. Unpainted pixels stay pixel-exact.';
      sel.appendChild(mi);
      this.updateButtons();
    } catch (err) {
      this.el.status.textContent = 'preset load failed: ' + err.message;
    }
  }

  async loadSavedPrompts() {
    try {
      const r = await fetch('/api/update/prompts');
      const data = await r.json();
      const sel = this.el.saved;
      const cur = sel.value;
      sel.innerHTML = '<option value="">saved prompts…</option>';
      for (const p of data.prompts || []) {
        const o = document.createElement('option');
        o.value = p.name; o.textContent = p.name; o.title = p.text.slice(0, 120);
        // Full text lives in dataset.text: title is only a tooltip, and
        // copying title into the prompt box truncated prompts at 120 chars.
        o.dataset.text = p.text;
        sel.appendChild(o);
      }
      if ([...sel.options].some(o => o.value === cur)) sel.value = cur;
    } catch { /* quiet — side feature */ }
  }

  // ---- mask editor (masked-inpaint recipe) --------------------------------
  setMaskedMode(on) {
    this.maskedMode = on;
    this.el.mask.style.display = on ? '' : 'none';
    this.el.denoiseLbl.style.display = on ? '' : 'none';
    if (on && this.stack) this.initMaskForSource();
    else this.updateStageMaskVisibility();
    this.updateButtons();
  }

  // Stage mask overlay visibility: the overlay canvas lives on the stage,
  // over the comparer, and only shows in masked mode with a stack. When
  // Compare is on, painting is suspended (pointer-events off) so the
  // divider can be dragged; painting resumes when Compare closes.
  updateStageMaskVisibility() {
    const vc = this.el.maskCanvas;
    if (!vc) return;
    vc.style.display = (this.maskedMode && this.stack) ? 'block' : 'none';
    vc.style.pointerEvents = this.compareOn ? 'none' : 'auto';
  }

  // Keep the current painted mask for travelling: called before a new
  // base's blank mask replaces it. The travelling mask is NOT auto-
  // applied — see reapplyLastMask().
  captureLastMask() {
    if (this.maskCanvas && this.maskHasWhite()) {
      this.lastMask = {
        dataUrl: this.maskCanvas.toDataURL('image/png'),
        width: this.maskCanvas.width, height: this.maskCanvas.height,
      };
      if (this.el.maskLast) {
        this.el.maskLast.textContent =
          `Last mask kept: ${this.lastMask.width}×${this.lastMask.height}. Re-apply it if it matches the new base.`;
      }
    }
  }

  // Re-apply the travelling mask, only when dimensions match. On a
  // mismatch, warn and do NOT apply — the user paints/edits first.
  // This is the warn/edit-first path, not a silent misaligned apply.
  reapplyLastMask() {
    if (!this.lastMask) { this.el.status.textContent = 'no last mask kept yet'; return; }
    if (!this.maskCanvas) { this.el.status.textContent = 'pick the masked-inpaint recipe and a base first'; return; }
    if (this.lastMask.width !== this.maskCanvas.width ||
        this.lastMask.height !== this.maskCanvas.height) {
      this.el.status.textContent =
        `last mask is ${this.lastMask.width}×${this.lastMask.height}, ` +
        `but this base is ${this.maskCanvas.width}×${this.maskCanvas.height} — ` +
        `not auto-applied. Paint or edit a mask for this base instead.`;
      return;
    }
    const img = new Image();
    img.onload = () => {
      const ctx = this.maskCanvas.getContext('2d');
      ctx.clearRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      ctx.drawImage(img, 0, 0);
      this.maskPainted = this.maskHasWhite();
      this.drawMaskView();
      this.el.status.textContent = 'last mask re-applied';
    };
    img.src = this.lastMask.dataUrl;
  }

  // (Re)build the mask for the CURRENT source entry: black canvas at the
  // source's natural size, painted on the stage image via the overlay.
  // Called when the recipe is picked, a source arrives, or Set viewed
  // as base moves the source — the previous mask is kept travelling
  // (captureLastMask), never silently carried over pixel-for-pixel.
  initMaskForSource() {
    const srcEntry = this.stack && source(this.stack);
    if (!srcEntry) return;
    this.captureLastMask();
    this.maskPainted = false;
    this.maskUndoStack = [];
    this.maskCanvas = null;  // stale mask must not paint over the new source
    const img = new Image();
    img.onload = () => {
      this.maskImg = img;
      const mc = document.createElement('canvas');
      mc.width = img.naturalWidth; mc.height = img.naturalHeight;
      mc.getContext('2d').fillStyle = '#000';
      mc.getContext('2d').fillRect(0, 0, mc.width, mc.height);
      this.maskCanvas = mc;
      this.setMaskTool(this.maskMode);
      this.updateMaskSourceLabel();
      this.drawMaskView();
    };
    img.src = srcEntry.url;
  }

  // The mask belongs to the source entry, not the viewed entry: say so in
  // the panel, so painting after a Revert is not mistaken for painting
  // on the viewed image. Set viewed as base to make the viewed image
  // the source; the previous mask is then kept travelling, not auto-applied.
  updateMaskSourceLabel() {
    if (!this.el.maskSource) return;
    const s = this.stack;
    this.el.maskSource.textContent = s
      ? `Mask applies to source entry ${s.sourceIdx + 1} of ${s.entries.length}.`
      : '';
  }

  // True only if some mask pixel is actually white. A stroke counter is
  // not enough: erasing everything must count as an empty mask, or the
  // backend rejects it after a wasted queue.
  maskHasWhite() {
    const mc = this.maskCanvas;
    if (!mc) return false;
    const data = mc.getContext('2d').getImageData(0, 0, mc.width, mc.height).data;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i] > 0) return true;
    }
    return false;
  }

  setMaskTool(mode) {
    this.maskMode = mode;
    for (const act of ['upd-mask-paint', 'upd-mask-erase']) {
      const btn = this.panel.querySelector(`[data-act="${act}"]`);
      if (btn) btn.classList.toggle('active', mode === (act.endsWith('paint') ? 'paint' : 'erase'));
    }
  }

  pushMaskUndo() {
    if (!this.maskCanvas) return;
    this.maskUndoStack.push(this.maskCanvas.toDataURL('image/png'));
    if (this.maskUndoStack.length > 20) this.maskUndoStack.shift();
    if (this.el.maskUndo) this.el.maskUndo.disabled = false;
  }

  restoreMaskUndo() {
    const url = this.maskUndoStack.pop();
    if (!url || !this.maskCanvas) return;
    const img = new Image();
    img.onload = () => {
      const ctx = this.maskCanvas.getContext('2d');
      ctx.clearRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
      ctx.drawImage(img, 0, 0);
      this.maskPainted = this.maskHasWhite();
      if (this.el.maskUndo) this.el.maskUndo.disabled = this.maskUndoStack.length === 0;
      this.drawMaskView();
    };
    img.src = url;
  }

  drawMaskView() {
    const vc = this.el.maskCanvas, cmp = this.el.cmp, mc = this.maskCanvas;
    if (!vc || !cmp || !mc) return;
    this.updateStageMaskVisibility();
    if (vc.style.display === 'none') return;
    // Overlay geometry follows the comparer container, which is sized
    // by fitComparer() to the source aspect — so the overlay sits
    // exactly over the stage image, at stage size, not over a thumbnail.
    const vw = cmp.clientWidth, vh = cmp.clientHeight;
    if (!vw || !vh) return;
    vc.width = vw; vc.height = vh;
    vc.style.left = cmp.offsetLeft + 'px';
    vc.style.top = cmp.offsetTop + 'px';
    const ctx = vc.getContext('2d');
    ctx.clearRect(0, 0, vw, vh);
    if (!this.maskShow) return;
    // Red overlay of the painted (white) regions, built from luminance:
    // alpha = mask brightness, so unpainted black areas stay transparent
    // and only painted regions go red. The stage image itself is already
    // underneath, so the overlay is red-only, never a source redraw.
    const ov = document.createElement('canvas');
    ov.width = vw; ov.height = vh;
    const octx = ov.getContext('2d');
    octx.drawImage(mc, 0, 0, vw, vh);
    const imageData = octx.getImageData(0, 0, vw, vh);
    const d = imageData.data;
    for (let i = 0; i < d.length; i += 4) {
      const luminance = d[i];  // mask is grayscale: black keep, white regen
      d[i] = 255; d[i + 1] = 59; d[i + 2] = 48; d[i + 3] = luminance;
    }
    octx.putImageData(imageData, 0, 0);
    ctx.globalAlpha = this.maskOpacity;
    ctx.drawImage(ov, 0, 0);
    ctx.globalAlpha = 1;
  }

  maskStroke(e) {
    const vc = this.el.maskCanvas, mc = this.maskCanvas;
    if (!vc || !mc) return;
    const rect = vc.getBoundingClientRect();
    const sx = mc.width / rect.width, sy = mc.height / rect.height;
    const x = (e.clientX - rect.left) * sx, y = (e.clientY - rect.top) * sy;
    const ctx = mc.getContext('2d');
    ctx.strokeStyle = this.maskMode === 'paint' ? '#fff' : '#000';
    ctx.lineWidth = this.maskBrush * sx;
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.beginPath();
    if (this._lastMaskPt) { ctx.moveTo(this._lastMaskPt.x, this._lastMaskPt.y); }
    else { ctx.moveTo(x, y); }
    ctx.lineTo(x, y); ctx.stroke();
    this._lastMaskPt = { x, y };
    // Erasing everything must clear the painted flag, not leave it true.
    this.maskPainted = this.maskMode === 'paint' ? true : this.maskHasWhite();
    this.drawMaskView();
  }

  // ---- handoff -------------------------------------------------------------
  // Gallery lightbox ✎ Update dispatches 'ellieedit:open-in-update'
  // { url, name, path }; url is a jailed gallery file link.
  async openIn({ url, name, path }) {
    if (!url) return;
    // Same-path guard: a store-driven set plus the legacy open-in-update
    // event (Gallery ✎ Update now does both) must not double-fetch or
    // rebuild the stack — the second arrival is a no-op.
    if (path && this.stack && source(this.stack).path === path) {
      this.el.status.textContent = `source: ${this.stack.entries[0].name} (already loaded)`;
      return;
    }
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(r.status);
      const blob = await r.blob();
      const objUrl = URL.createObjectURL(blob);
      this.stack = createStack({ url: objUrl, name: name || 'image.png', path: path || '' });
      this.compareOn = false; this.cmpPct = 100;
      this.resetZoom();  // a new stack starts at fit; version changes do not
      this.showCurrent();
      if (this.maskedMode) this.initMaskForSource();
      this.el.status.textContent = `source: ${this.stack.entries[0].name}`;
    } catch (err) {
      this.el.status.textContent = 'failed to load image: ' + err.message;
    }
  }

  // ---- render --------------------------------------------------------------
  // Async submit/poll (2026-10-24): the old sync /run blocked the request
  // up to 900 s. Both recipes now submit and poll /jobs/{id}; the sync
  // endpoint stays server-side for old callers.
  async run() {
    if (this.running || !this.stack) return;
    const preset = this.el.preset.value;
    if (!preset) { this.el.status.textContent = 'pick a preset first'; return; }
    const srcEntry = source(this.stack);
    if (!srcEntry.path) { this.el.status.textContent = 'current source has no server path'; return; }
    const useRandom = this.el.random.checked;
    const seed = useRandom ? null : (parseInt(this.el.seed.value, 10) || 0);
    if (!useRandom) this.el.seed.value = String(seed);
    const prompt = this.el.prompt.value;
    this.running = true;
    this.jobCancelled = false;
    this.el.run.disabled = true;
    this.updateButtons();
    try {
      let url, body;
      if (this.maskedMode) {
        if (!this.maskCanvas || !this.maskHasWhite()) {
          throw new Error('paint a region to regenerate first');
        }
        url = '/api/update/inpaint-async';
        body = { path: srcEntry.path, prompt,
          mask_b64: this.maskCanvas.toDataURL('image/png'),
          denoise: parseFloat(this.el.denoise.value) || 0.45,
          seed, random: useRandom };
        this.el.status.textContent = 'inpaint queued to ComfyUI…';
      } else {
        url = '/api/update/run-async';
        body = { preset, path: srcEntry.path, prompt, seed, random: useRandom };
        this.el.status.textContent = 'queued to ComfyUI…';
      }
      const r = await fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const { job_id } = await r.json();
      const data = await this.pollJob(job_id);
      this.lastSeed = data.seed;
      this.el.seed.value = String(data.seed);
      this.stack = pushRender(this.stack, {
        url: data.image, name: `render seed=${data.seed}`,
        path: data.render_path || '',
        recipe: data.recipe || preset, masked: !!data.masked,
      });
      // A new render starts as a single image, not a split view. The
      // user opens Compare deliberately, and it starts closed (100%).
      this.compareOn = false; this.cmpPct = 100;
      this.showCurrent();
      // Stage 3 output-becomes-working: a completed run auto-promotes its
      // stored render to the working image (origin 'update'). Unstored
      // renders (storage failure) cannot address a path — they stay
      // session-only on the stack.
      if (data.render_path) {
        studioState().set(data.render_path, 'update', { name: `render seed=${data.seed}` });
      }
      this.el.status.textContent = data.render_path
        ? `render done (seed ${data.seed})`
        : `render done (seed ${data.seed}) — warning: render could not be stored, Save is unavailable`;
    } catch (err) {
      this.el.status.textContent = 'run failed: ' + err.message;
    }
    this.running = false;
    this.el.run.disabled = false;
    this.updateButtons();
  }

  async pollJob(jobId) {
    // Cancel stops polling (the server job, if any, may still finish in
    // the background — there is no server-side cancel). Timeout is 15
    // minutes, matching the old synchronous run ceiling, instead of
    // polling forever on a hung Comfy job.
    const started = Date.now();
    for (;;) {
      if (this.jobCancelled) throw new Error('job cancelled');
      if (Date.now() - started > 15 * 60 * 1000) {
        throw new Error('job timed out after 15 minutes');
      }
      await new Promise(res => setTimeout(res, 2000));
      if (this.jobCancelled) throw new Error('job cancelled');
      const r = await fetch(`/api/update/jobs/${jobId}`);
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const job = await r.json();
      if (job.status === 'done') return job.result;
      if (job.status === 'error') throw new Error(job.error || 'job failed');
      this.el.status.textContent = `ComfyUI ${job.status}…`;
    }
  }

  // ---- save, three-way -----------------------------------------------------
  // Save dialog: Overwrite source (in place, no new file), Save as new
  // version (a deliberate duplicate next to the source), or Promote to
  // Library (the previous save-family machinery, unchanged). Overwrite
  // targets the ORIGINAL entry's path — overwriting a render tmp file
  // would be meaningless — and the backend rejects Library finals.
  toggleSaveDialog(show) {
    if (!this.el.saveDialog) return;
    this.el.saveDialog.style.display = show ? 'flex' : 'none';
    if (show && this.el.saveTag) {
      // Recent/most-used tag chips under the promote-tag input (shared
      // component); rebuilt on each open so a just-saved tag shows up.
      if (!this.tagChips) this.tagChips = attachTagChips(this.el.saveTag);
      else this.tagChips.refresh();
    }
    if (show && this.stack) {
      const orig = this.stack.entries[0];
      if (this.el.saveNote) {
        this.el.saveNote.textContent =
          `Viewed: ${current(this.stack).name}. Overwrite will replace the original source in place: ${orig.name}.`;
      }
    }
  }

  async saveOverwrite() {
    if (!this.stack || !saveable(this.stack)) return;
    const entry = current(this.stack);
    const orig = this.stack.entries[0];
    if (!orig.path) { this.el.status.textContent = 'original source has no server path'; return; }
    if (!confirm(`Overwrite the original source in place?\n${orig.name}\nNo new file will be created.`)) return;
    try {
      const r = await fetch('/api/update/save-back', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ render_path: entry.path, source_path: orig.path }),
      });
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const data = await r.json();
      this.toggleSaveDialog(false);
      this.el.status.textContent = `saved back — overwrote ${data.overwritten} (${data.bytes} bytes)`;
      announceGalleryFiles({ updated: [{ path: data.overwritten }] });
    } catch (err) {
      this.el.status.textContent = 'save-back failed: ' + err.message;
    }
  }

  async saveNew() {
    if (!this.stack || !saveable(this.stack)) return;
    const entry = current(this.stack);
    const orig = this.stack.entries[0];
    try {
      const r = await fetch('/api/update/save-new', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ render_path: entry.path, source_path: orig.path }),
      });
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const data = await r.json();
      this.toggleSaveDialog(false);
      this.el.status.textContent = `saved as new version — ${data.new_path}`;
      announceGalleryFiles({ added: [{ path: data.new_path }] });
    } catch (err) {
      this.el.status.textContent = 'save-as-new failed: ' + err.message;
    }
  }

  async savePromote() {
    if (!this.stack || !saveable(this.stack)) return;
    const entry = current(this.stack);
    const tag = (this.el.saveTag && this.el.saveTag.value.trim()) || 'zengosoft';
    try {
      const r = await fetch('/api/update/save-family', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          render_path: entry.path,
          original_path: this.stack.entries[0].path,
          tag,
          intermediates: this.stack.entries.slice(1, this.stack.idx)
            .map(e => e.path).filter(Boolean),
          recipe: entry.recipe || null,
          masked: !!entry.masked,
        }),
      });
      if (!r.ok) throw new Error((await r.json()).detail || r.status);
      const data = await r.json();
      recordTag(tag);
      this.toggleSaveDialog(false);
      this.el.status.textContent =
        `saved — final ${data.final} · original ${data.original} (family ${data.family_id})`;
      announceLibraryFiles({ added: [{ path: data.final },
        ...(data.original ? [{ path: data.original }] : [])] });
    } catch (err) {
      this.el.status.textContent = 'save failed: ' + err.message;
    }
  }

  // ---- saved prompts -------------------------------------------------------
  async savePrompt() {
    const text = this.el.prompt.value;
    if (!text.trim()) { this.el.status.textContent = 'nothing to save — prompt box is empty'; return; }
    const name = prompt('Name this prompt:');
    if (name === null || !name.trim()) return;
    await fetch('/api/update/prompts', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: name.trim(), text }),
    });
    await this.loadSavedPrompts();
    this.el.saved.value = name.trim();
    this.el.status.textContent = `prompt saved: ${name.trim()}`;
  }

  async deletePrompt() {
    const name = this.el.saved.value;
    if (!name) return;
    if (!confirm(`Delete saved prompt "${name}"?`)) return;
    await fetch(`/api/update/prompts?name=${encodeURIComponent(name)}`, { method: 'DELETE' });
    await this.loadSavedPrompts();
    this.el.status.textContent = `prompt deleted: ${name}`;
  }

  // ---- stack / display -----------------------------------------------------
  showCurrent() {
    const s = this.stack;
    if (!s) return;
    const cur = current(s), prev = compareEntry(s);
    // No distinct previous entry at the original: there is nothing to
    // compare, so the comparer stays off regardless of its last state.
    if (s.idx === 0) this.compareOn = false;
    this.el.empty.style.display = 'none';
    this.el.cmp.style.display = 'block';
    this.el.imgA.src = prev.url;
    this.el.imgB.src = cur.url;
    this.updateMaskSourceLabel();
    // ONE container sized to the source image (2026-10-09f): both layers
    // fill it inset:0 with object-fit:contain, so same-size sources yield
    // pixel-identical layer boxes — the divider only moves the clip.
    this.el.imgA.onload = () => this.fitComparer();
    this.fitComparer();
    this.updateButtons();
  }

  fitComparer() {
    const img = this.el.imgA, st = this.el.stage, cmp = this.el.cmp;
    const natW = img.naturalWidth || 0, natH = img.naturalHeight || 0;
    if (!natW || !natH || cmp.style.display === 'none') return;
    const availW = Math.max(60, st.clientWidth - 24);
    const availH = Math.max(60, Math.min(st.clientHeight - 24,
      window.innerHeight * 0.76));
    const scale = Math.min(availW / natW, availH / natH);
    cmp.style.width = Math.round(natW * scale) + 'px';
    cmp.style.height = Math.round(natH * scale) + 'px';
    this.syncComparer();
    this.drawMaskView();
    this.clampZoomPan();
    this.applyZoom();
  }

  // ---- zoom (2026-10-29) -------------------------------------------------
  // The transform goes on the comparer box and the mask overlay
  // together — same size, same position, same transform, so they
  // stay aligned. The overlay's getBoundingClientRect() then
  // already includes the scale, which is why maskStroke needs
  // no new mapping: its pointer → rect → natural-size ratio
  // accounts for zoom for free. Same for the divider drag,
  // which maps through imgA's bounding rect. The sidebar is
  // never touched by this transform.
  applyZoom() {
    const t = this.zoomScale === 1 ? '' :
      `translate(${this.zoomTx}px, ${this.zoomTy}px) scale(${this.zoomScale})`;
    this.el.cmp.style.transform = t;
    if (this.el.maskCanvas) this.el.maskCanvas.style.transform = t;
    if (this.el.zoomVal) this.el.zoomVal.textContent = Math.round(this.zoomScale * 100) + '%';
  }

  clampZoomPan() {
    const st = this.el.stage, cmp = this.el.cmp;
    if (!st || !cmp) return;
    const c = clampPan(this.zoomTx, this.zoomTy, st.clientWidth, st.clientHeight,
      cmp.clientWidth, cmp.clientHeight, this.zoomScale);
    this.zoomTx = c.tx; this.zoomTy = c.ty;
  }

  resetZoom() {
    this.zoomScale = 1; this.zoomTx = 0; this.zoomTy = 0;
    this.applyZoom();
  }

  stepZoom(factor) {
    const old = this.zoomScale;
    this.zoomScale = Math.min(4, Math.max(1, this.zoomScale * factor));
    if (this.zoomScale === 1) { this.zoomTx = 0; this.zoomTy = 0; }
    else if (this.zoomScale !== old) this.clampZoomPan();
    this.applyZoom();
  }

  zoomAroundCursor(clientX, clientY, newScale) {
    const old = this.zoomScale;
    if (newScale === old) return;
    // Transform origin is the box centre: to keep the point under
    // the cursor fixed, the translate moves by (1 - k) * (cursor
    // - centre), where k = new/old.
    const r = this.el.cmp.getBoundingClientRect();
    const cx = clientX - (r.left + r.width / 2);
    const cy = clientY - (r.top + r.height / 2);
    const k = newScale / old;
    this.zoomTx += cx * (1 - k);
    this.zoomTy += cy * (1 - k);
    this.zoomScale = newScale;
    if (this.zoomScale <= 1) { this.zoomScale = 1; this.zoomTx = 0; this.zoomTy = 0; }
    else this.clampZoomPan();
    this.applyZoom();
  }

  syncComparer() {
    // Clip-only divider (2026-10-09f): the top layer keeps its full box and
    // is clipped by inset() from the right — no width resize, so the layers
    // never reflow or squash as the divider moves.
    // Single-view mode (compare off): the top layer is unclipped, so the
    // stage shows only the current image, and the divider/tags hide.
    const s = this.stack;
    const compare = !!(this.compareOn && s && s.idx > 0);
    this.el.wrapB.style.clipPath = compare
      ? `inset(0 ${100 - this.cmpPct}% 0 0)` : 'inset(0 0 0 0)';
    this.el.div.style.display = compare ? '' : 'none';
    this.el.div.style.left = this.cmpPct + '%';
    this.el.div.setAttribute('aria-valuenow', String(Math.round(this.cmpPct)));
    this.el.tagA.style.display = compare ? '' : 'none';
    this.el.tagB.style.display = compare ? '' : 'none';
    this.el.tagA.textContent = s && s.idx > 0 ? 'previous' : 'original';
    this.el.tagB.textContent = s && current(s) ? current(s).name : 'current';
    if (this.el.compare) {
      this.el.compare.disabled = !s || s.idx === 0;
      this.el.compare.textContent = compare ? '✕ Close compare' : '⇔ Compare';
      this.el.compare.setAttribute('aria-pressed', compare ? 'true' : 'false');
    }
    this.updateStageMaskVisibility();
  }

  updateButtons() {
    const s = this.stack;
    this.el.run.disabled = this.running || !s || !this.el.preset.value;
    if (this.el.cancel) this.el.cancel.disabled = !this.running;
    this.el.save.disabled = !s || !saveable(s);
    this.el.pos.textContent = s ? `entry ${s.idx + 1}/${s.entries.length} · source ${s.sourceIdx + 1}` : 'no stack';
    // Viewing/Base indicator: always present in the Versions section.
    if (this.el.baseInd) {
      this.el.baseInd.textContent = s
        ? `Viewing entry ${s.idx + 1} of ${s.entries.length} · Base entry ${s.sourceIdx + 1} of ${s.entries.length}` +
          (s.idx === s.sourceIdx ? ' (viewing the base)' : '')
        : 'No base set yet';
    }
    this.syncComparer();
  }

  // ---- events --------------------------------------------------------------
  bind() {
    this.el.preset.addEventListener('change', () => {
      this.setMaskedMode(this.el.preset.value === '__masked_inpaint');
    });
    this.el.denoise.addEventListener('input', () => {
      this.el.denoiseVal.textContent = (+this.el.denoise.value).toFixed(2);
    });
    this.el.brush.addEventListener('input', () => {
      this.maskBrush = parseInt(this.el.brush.value, 10) || 40;
    });
    if (this.el.maskOpacity) {
      this.el.maskOpacity.addEventListener('input', () => {
        this.maskOpacity = (parseInt(this.el.maskOpacity.value, 10) || 0) / 100;
        this.drawMaskView();
      });
    }
    if (this.el.maskShow) {
      this.el.maskShow.addEventListener('change', () => {
        this.maskShow = this.el.maskShow.checked;
        this.drawMaskView();
      });
    }
    this.panel.querySelector('[data-act="upd-mask-paint"]')
      .addEventListener('click', () => { this.setMaskTool('paint'); });
    // Store-driven ReUse (Stage 2): the working image's provenance becomes
    // the recipe; FoxDen's form listens on the same event the viewer's
    // ReUse data path feeds. No tab-lifecycle coupling — the store carries it.
    this.panel.querySelector('[data-act="upd-reuse-working"]')
      .addEventListener('click', async () => {
        const recipe = await studioState().applySettingsTo();
        const st = studioState().get();
        if (!recipe) {
          this.el.status.textContent = st.path
            ? 'working image has no usable provenance record'
            : 'no working image — set one from Gallery, Ladder, or a candidate';
          return;
        }
        window.dispatchEvent(new CustomEvent('ellieedit:reuse-settings', { detail: recipe }));
        this.el.status.textContent = `applied settings from ${st.name || st.path} — FoxDen form updated`;
      });
    this.panel.querySelector('[data-act="upd-mask-erase"]')
      .addEventListener('click', () => { this.setMaskTool('erase'); });
    this.panel.querySelector('[data-act="upd-mask-clear"]')
      .addEventListener('click', () => {
        if (!this.maskCanvas) return;
        this.pushMaskUndo();
        const ctx = this.maskCanvas.getContext('2d');
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, this.maskCanvas.width, this.maskCanvas.height);
        this.maskPainted = false;
        this.drawMaskView();
      });
    if (this.el.maskUndo) {
      this.el.maskUndo.addEventListener('click', () => this.restoreMaskUndo());
    }
    const mvc = this.el.maskCanvas;
    let masking = false;
    mvc.addEventListener('pointerdown', e => {
      // Second finger: this is a pinch, never a stroke. The stage's
      // capture handler (below) has already set _zoomPinching and
      // cancelled any stroke in progress, so this must not start
      // a new one — otherwise the second finger would paint a dot
      // and push a bogus undo snapshot.
      if (this._zoomPinching) return;
      if (!this.maskCanvas) { this.el.status.textContent = 'load an image first'; return; }
      masking = true; this._lastMaskPt = null;
      this.pushMaskUndo();
      mvc.setPointerCapture(e.pointerId);
      this.maskStroke(e);
    });
    mvc.addEventListener('pointermove', e => { if (masking) this.maskStroke(e); });
    const endMask = () => { masking = false; this._lastMaskPt = null; };
    mvc.addEventListener('pointerup', endMask);
    mvc.addEventListener('pointercancel', endMask);
    this.el.run.addEventListener('click', () => this.run());
    if (this.el.cancel) {
      this.el.cancel.addEventListener('click', () => { this.jobCancelled = true; });
    }
    if (this.el.compare) {
      this.el.compare.addEventListener('click', () => {
        if (!this.stack || this.stack.idx === 0) return;
        this.compareOn = !this.compareOn;
        if (this.compareOn) this.cmpPct = 100;  // open closed, on the new render
        this.syncComparer();
      });
    }
    // Seed box is meaningless while "random" is checked: disable it so the
    // displayed seed is not mistaken for a reusable fixed seed.
    const syncSeedBox = () => { this.el.seed.disabled = this.el.random.checked; };
    this.el.random.addEventListener('change', syncSeedBox);
    syncSeedBox();
    this.el.save.addEventListener('click', () => this.toggleSaveDialog(true));
    this.panel.querySelector('[data-act="upd-save-overwrite"]')
      .addEventListener('click', () => this.saveOverwrite());
    this.panel.querySelector('[data-act="upd-save-new"]')
      .addEventListener('click', () => this.saveNew());
    this.panel.querySelector('[data-act="upd-save-promote"]')
      .addEventListener('click', () => this.savePromote());
    this.panel.querySelector('[data-act="upd-save-cancel"]')
      .addEventListener('click', () => this.toggleSaveDialog(false));
    this.panel.querySelector('[data-act="upd-mask-reapply"]')
      .addEventListener('click', () => this.reapplyLastMask());
    // Send To (existing shared system, not a new router): viewed entry
    // only, as a gallery server url + provenance path. Targets are
    // exactly the ones planSend supports, minus Update itself (sending
    // to yourself would just replace your own stack). Library/Gallery
    // are NOT planSend targets, so they are not offered here — Promote
    // (above) is the Library route. Payload carries no mask: see the
    // Send section note — mask travelling stays Update-local.
    if (this.el.sendWrap) {
      const sendMenu = createSendMenu({
        className: 'ee-btn',
        entries: [
          { label: '→ FaceCycle', target: 'facecycle' },
          { label: '🎛 Filters', target: 'filters' },
          { label: '🎭 Puppet Theater — new layer', target: 'puppet', as: 'layer' },
          { label: '🎭 Puppet Theater — as background', target: 'puppet', as: 'background' },
        ],
        getPayload: () => {
          const entry = this.stack && current(this.stack);
          if (!entry || !entry.path) return { error: 'Viewed entry has no server path.' };
          return {
            urls: [`/api/gallery/file?path=${encodeURIComponent(entry.path)}`],
            names: [entry.name],
            source: 'Update',
            provenance: { kind: 'update', paths: [entry.path] },
          };
        },
      });
      this.el.sendWrap.appendChild(sendMenu.el);
      this.sendMenu = sendMenu;
    }
    this.el.saved.addEventListener('change', () => {
      const name = this.el.saved.value;
      if (!name) return;
      const opt = this.el.saved.selectedOptions[0];
      if (opt && opt.dataset.text) this.el.prompt.value = opt.dataset.text;
      else if (opt && opt.title) this.el.prompt.value = opt.title;
    });
    this.panel.querySelector('[data-act="upd-save-prompt"]')
      .addEventListener('click', () => this.savePrompt());
    this.panel.querySelector('[data-act="upd-del-prompt"]')
      .addEventListener('click', () => this.deletePrompt());
    // Mobile triage (2026-12-17): saved prompts + prompt management +
    // ReUse tuck into ⋯ More at phone width — stage + Run/Cancel stay core.
    if (!this._moreInit) {
      this._moreInit = true;
      const saved = this.el.saved;
      const act = (n) => this.panel.querySelector(`[data-act="${n}"]`);
      const more = createMoreButton({ items: () => [
        { note: 'Saved prompts' },
        ...[...saved.options].filter(o => o.value).map(o => ({
          label: `${o.value === saved.value ? '✓' : '\u2003'} ${o.textContent || o.value}`,
          onClick: () => { saved.value = o.value; saved.dispatchEvent(new Event('change')); },
        })),
        { label: '♻ ReUse working', onClick: () => act('upd-reuse-working')?.click() },
        { label: '💾 Save current prompt', onClick: () => act('upd-save-prompt')?.click() },
        { label: '🗑 Delete saved prompt', danger: true,
          onClick: () => act('upd-del-prompt')?.click() },
      ] });
      const row = saved.closest('label') || saved.parentElement;
      if (row && row.parentElement) row.parentElement.appendChild(more.el);
    }
    this.panel.querySelector('[data-act="upd-set-base"]')
      .addEventListener('click', () => {
        if (!this.stack) return;
        this.stack = setViewedAsBase(this.stack);
        this.el.status.textContent = `base set to entry ${this.stack.sourceIdx + 1} (viewing entry ${this.stack.idx + 1})`;
        if (this.maskedMode) this.initMaskForSource();  // keeps the old mask travelling
        this.showCurrent();
      });
    this.panel.querySelector('[data-act="upd-revert"]')
      .addEventListener('click', () => {
        if (!canRevert(this.stack)) return;
        this.stack = revert(this.stack);
        this.showCurrent();
      });
    this.panel.querySelector('[data-act="upd-forward"]')
      .addEventListener('click', () => {
        if (!this.stack || this.stack.idx >= this.stack.entries.length - 1) return;
        this.stack = selectEntry(this.stack, this.stack.idx + 1);
        this.showCurrent();
      });
    this.panel.querySelector('[data-act="upd-revert-orig"]')
      .addEventListener('click', () => {
        if (!this.stack) return;
        this.stack = revertToOriginal(this.stack);
        this.showCurrent();
      });

    // Draggable comparer divider — pointer events cover mouse + iPad touch.
    const stage = this.el.cmp;
    const drag = e => {
      const rect = this.el.imgA.getBoundingClientRect();
      if (!rect.width) return;
      const pct = Math.min(100, Math.max(0, ((e.clientX - rect.left) / rect.width) * 100));
      this.cmpPct = pct;
      this.syncComparer();
    };
    let dragging = false;
    stage.addEventListener('pointerdown', e => {
      if (!this.compareOn) return;  // single view is not draggable
      if (this._zoomPinching) return;  // second finger: pinch, not a drag
      dragging = true;
      this._dragStartPct = this.cmpPct;  // restored if a pinch cancels the drag
      stage.setPointerCapture(e.pointerId);
      drag(e);
    });
    stage.addEventListener('pointermove', e => { if (dragging) drag(e); });
    stage.addEventListener('pointerup', () => { dragging = false; });
    stage.addEventListener('pointercancel', () => { dragging = false; });

    // Keyboard divider adjust (2026-10-09f): arrows move the clip; shift =
    // coarse steps. The divider is a pure overlay — keys change nothing but
    // the clip position.
    this.el.div.addEventListener('keydown', e => {
      if (!this.compareOn) return;
      const step = e.shiftKey ? 10 : 2;
      if (e.key === 'ArrowLeft') {
        this.cmpPct = Math.max(0, this.cmpPct - step);
      } else if (e.key === 'ArrowRight') {
        this.cmpPct = Math.min(100, this.cmpPct + step);
      } else return;
      e.preventDefault();
      this.syncComparer();
    });

    // ---- zoom gestures (2026-10-29) ------------------------------------
    // One shared pointer map on the stage, in CAPTURE phase so it
    // runs before the mask/divider target handlers above. That
    // ordering is the whole gate: when the second finger lands,
    // _zoomPinching is already true before the mask/divider
    // handlers see the event, so they refuse to start, and any
    // stroke/drag already in progress is cancelled here —
    // restoreMaskUndo() on the snapshot pushed at stroke start
    // (no jump line, no half-stroke), divider percentage
    // restored from drag start. While two fingers are down,
    // pinch distance scales and two-finger drag pans; with one
    // finger, zoomed, and neither painting nor dragging, drag
    // pans. One finger at fit with no tool active does nothing,
    // as before. The sidebar buttons and wheel are the mouse
    // paths: the stage has nothing to scroll, so plain wheel
    // zooms around the cursor.
    const zs = this.el.stage;
    const zPointers = new Map();
    let zPinch = null;
    zs.addEventListener('pointerdown', e => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      if (!this.stack) return;
      zPointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (zPointers.size >= 2) {
        this._zoomPinching = true;
        if (masking) { masking = false; this._lastMaskPt = null; this.restoreMaskUndo(); }
        if (dragging) {
          dragging = false;
          if (this._dragStartPct != null) { this.cmpPct = this._dragStartPct; this.syncComparer(); }
        }
        const [a, b] = [...zPointers.values()];
        zPinch = { d0: dist(a, b), mid0: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
                   scale0: this.zoomScale, tx0: this.zoomTx, ty0: this.zoomTy };
      }
    }, true);
    zs.addEventListener('pointermove', e => {
      const p = zPointers.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p.x, dy = e.clientY - p.y;
      p.x = e.clientX; p.y = e.clientY;
      if (zPointers.size >= 2 && zPinch) {
        const [a, b] = [...zPointers.values()];
        const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        this.zoomScale = pinchScale(zPinch.scale0, zPinch.d0, dist(a, b));
        this.zoomTx = zPinch.tx0 + (m.x - zPinch.mid0.x);
        this.zoomTy = zPinch.ty0 + (m.y - zPinch.mid0.y);
        this.clampZoomPan(); this.applyZoom();
      } else if (zPointers.size === 1 && this.zoomScale > 1 && !masking && !dragging) {
        this.zoomTx += dx; this.zoomTy += dy;
        this.clampZoomPan(); this.applyZoom();
      }
    });
    const zUp = e => {
      zPointers.delete(e.pointerId);
      if (zPointers.size < 2) {
        this._zoomPinching = false; zPinch = null;
        if (this.zoomScale <= 1.05) this.resetZoom();
      }
    };
    zs.addEventListener('pointerup', zUp);
    zs.addEventListener('pointercancel', zUp);
    zs.addEventListener('wheel', e => {
      if (!this.stack) return;
      e.preventDefault();
      this.zoomAroundCursor(e.clientX, e.clientY, wheelScale(this.zoomScale, e.deltaY));
    }, { passive: false });
    this.panel.querySelector('[data-act="upd-zoom-out"]')
      .addEventListener('click', () => this.stepZoom(1 / 1.25));
    this.panel.querySelector('[data-act="upd-zoom-in"]')
      .addEventListener('click', () => this.stepZoom(1.25));
    this.panel.querySelector('[data-act="upd-zoom-fit"]')
      .addEventListener('click', () => this.resetZoom());
  }
}

// Stage 3: Studio mounts this same surface as a sub-view; the standalone
// tab registration moves behind registerUpdateTab() (one-release rollback
// path, design §5).
export function mountUpdate(panel) { return new UpdateView(panel); }

// Rollback path only — Studio (shell.js) routes 'studio' instead.
export function registerUpdateTab() {
  registerModule({ name: 'update', label: 'Update', icon: '✎', order: 0, mount: (panel) => new UpdateView(panel) });
}
