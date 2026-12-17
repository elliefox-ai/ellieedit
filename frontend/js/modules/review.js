// Ladder module — the Champion Ladder over a Gallery selection, plus the
// blend stage. The Ladder tab has NO browsing grid (§9): Gallery multi-select
// → [Ladder N] launches a round here via 'ellieedit:ladder-launch'; with no
// active round this tab shows a quiet hint. [Blend pair] in Gallery arrives
// via 'ellieedit:blend-launch'. Blend saves are the only writes
// (POST /api/review/save); ladder verdicts are decisions, never saves.
// Blend is 100% client-side canvas (no server deps): either a draggable split
// wipe (all of B right of the slider) or a rectangle mask (only that rect of B).

import { registerModule } from '../shell.js';
import { computeEdgeMap, buildRectMask } from '../edge-stop.js';
import { ChampionLadder } from '../champion-ladder.js';
import { showDoneBar } from './ee-done.js';
import { bindPanZoom, mirrorView, ZOOM_MIN } from './pan-zoom.js';
import { studioState } from './studio-state.js';
import { announceGalleryFiles } from './listing-sync.js';

function panelHTML() {
  return `
  <style>
    .rv-header {
      padding: 10px 20px; background: #161628; border-bottom: 1px solid #2a2a44;
      display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
    }
    .rv-header h1 { font-size: 17px; font-weight: 600; color: #e0e0f0; }
    .rv-header .subtitle { color: #6c6c8e; font-weight: 400; font-size: 12px; margin-left: 8px; }
    .rv-header select {
      background: #22223a; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 4px 8px; font-size: 12px; max-width: 220px;
    }
    .rv-status { font-size: 11px; color: #6c6c8e; flex: 1; }
    .rv-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr));
      grid-auto-rows: 130px; gap: 8px; padding: 12px 16px; overflow-y: auto; flex: 1; align-content: start;
    }
    .rv-cell { position: relative; border-radius: 6px; overflow: hidden; cursor: pointer;
      background: #1a1a2e; border: 2px solid transparent; }
    .rv-cell img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .rv-cell.sel { border-color: #7a7aff; }
    .rv-cell .check {
      position: absolute; top: 4px; right: 4px; width: 22px; height: 22px;
      border-radius: 50%; background: rgba(0,0,0,0.55); color: #fff;
      font-size: 13px; line-height: 22px; text-align: center; display: none;
    }
    .rv-cell.sel .check { display: block; background: #5a5aff; }
    .rv-cell .name {
      position: absolute; bottom: 0; left: 0; right: 0; padding: 2px 6px;
      background: rgba(0,0,0,0.6); color: #b0b0d0; font-size: 9px;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .rv-full {
      display: none; position: absolute; inset: 0; background: #0a0a14;
      z-index: 60; flex-direction: column;
    }
    .rv-full .bar {
      display: flex; align-items: center; gap: 10px; padding: 10px 16px;
      background: #161628; border-bottom: 1px solid #2a2a44; flex-wrap: wrap;
    }
    .rv-full .bar .fname { color: #b0b0d0; font-size: 12px; flex: 1; min-width: 120px; }
    .rv-stage { flex: 1; position: relative; min-height: 0; display: flex;
      align-items: center; justify-content: center; overflow: hidden; touch-action: none; }
    .rv-stage canvas { max-width: 100%; max-height: 100%; object-fit: contain; }
    .rv-split { position: absolute; top: 0; bottom: 0; width: 3px; background: #e8b84d;
      cursor: ew-resize; display: none; }
    .rv-split::after { content: '⟷'; position: absolute; top: 50%; left: 50%;
      transform: translate(-50%,-50%); background: #e8b84d; color: #111;
      border-radius: 50%; width: 30px; height: 30px; line-height: 30px; text-align: center; }
    .rv-mask-box { position: absolute; border: 2px dashed #e8b84d; background: rgba(232,184,77,0.12);
      display: none; pointer-events: none; }
    .rv-compare { flex: 1; display: none; flex-direction: column; min-height: 0; }
    .rv-duel { flex: 1; display: flex; flex-direction: row; gap: 2px; min-height: 0; }
    .rv-duel.hidden { display: none; }
    .rv-duel .half { flex: 1; position: relative; display: flex; align-items: center;
      justify-content: center; overflow: hidden; }
    .rv-duel .half img { max-width: 100%; max-height: 100%; object-fit: contain; }
    .rv-duel .half .tag { position: absolute; top: 6px; left: 8px; font-size: 11px;
      color: #b0b0d0; background: rgba(0,0,0,0.5); padding: 2px 8px; border-radius: 4px; }
    .rv-duel .half.champ { border-right: 1px solid #2a2a44; }
    .rv-duel .half.champ .tag { color: #e8b84d; font-weight: 600; }
    .rv-duel .half .pick { position: absolute; bottom: 10px; }
    .rv-duel .half .rv-x { position: absolute; top: 4px; right: 4px; width: 24px; height: 24px;
      border-radius: 50%; background: rgba(0,0,0,0.55); color: #fff; font-size: 14px;
      line-height: 22px; text-align: center; padding: 0; }
    .rv-duel .half .rv-x:hover { background: #8a3a3a; }
    .rv-duel .half img { will-change: transform; }
    .rv-mirror { position: absolute; top: 6px; left: 50%; transform: translateX(-50%);
      font-size: 11px; color: #b0b0d0; background: rgba(0,0,0,0.5); padding: 3px 8px;
      border-radius: 4px; display: flex; align-items: center; gap: 4px; z-index: 2; }
    .rv-rejected { display: flex; gap: 6px; padding: 6px 10px; overflow-x: auto;
      background: #101020; border-top: 1px solid #2a2a44; min-height: 54px; align-items: center; }
    .rv-rejected .rj-cell { flex: 0 0 44px; height: 44px; border-radius: 4px; overflow: hidden;
      cursor: pointer; background: #1a1a2e; border: 2px solid transparent; position: relative; }
    .rv-rejected .rj-cell img { width: 100%; height: 100%; object-fit: contain; display: block; }
    .rv-rejected .rj-cell.runner { border-color: #5a5aff; }
    .rv-rejected .rj-label { font-size: 10px; color: #6c6c8e; flex: 0 0 auto; }
    .rv-results { flex: 1; display: none; flex-direction: column; align-items: center;
      justify-content: center; gap: 10px; padding: 14px; overflow-y: auto; }
    .rv-results .rr-title { font-size: 15px; font-weight: 600; color: #e0e0f0; }
    .rv-results .rr-summary { font-size: 12px; color: #6c6c8e; }
    .rv-results .rr-pair { display: flex; gap: 18px; align-items: flex-end; flex-wrap: wrap;
      justify-content: center; }
    .rv-results .rr-fig { display: flex; flex-direction: column; align-items: center; gap: 6px; }
    .rv-results .rr-fig img { object-fit: contain; border-radius: 6px;
      border: 2px solid #2a2a44; background: #1a1a2e; }
    .rv-results .rr-fig.champ img { max-width: 46vw; max-height: 44vh; border-color: #e8b84d; }
    .rv-results .rr-fig.runner img { max-width: 26vw; max-height: 26vh; }
    .rv-results .rr-fig .rr-label { font-size: 12px; color: #b0b0d0; }
    .rv-results .rr-fig.champ .rr-label { color: #e8b84d; font-weight: 600; }
    .rv-results .rr-actions { display: flex; gap: 10px; flex-wrap: wrap; justify-content: center; }
    input.rv-name-in {
      background: #22223a; color: #e0e0f0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 4px 8px; font-size: 12px; width: 180px;
    }
    .rv-hint { font-size: 11px; color: #6c6c8e; }
    .rv-idle {
      flex: 1; display: flex; flex-direction: column; align-items: center;
      justify-content: center; gap: 8px; color: #6c6c8e;
    }
    .rv-idle .big { font-size: 15px; color: #8a8aaa; }
  </style>
  <div class="rv-header">
    <h1>Ladder <span class="subtitle">— keep the best of N</span></h1>
    <span class="rv-status" data-id="status"></span>
  </div>
  <div class="rv-idle" data-id="idle">
    <div class="big">Select images in Gallery, then Ladder N</div>
    <div>Multi-select thumbs, tap <b>Ladder N</b>. First pick becomes Champion; every challenger gets one duel.</div>
  </div>

  <div class="rv-full" data-id="full">
    <div class="bar">
      <span class="fname" data-id="phase-label"></span>
      <button class="ee-btn" data-act="mode-compare">Compare</button>
      <button class="ee-btn" data-act="mode-blend">Blend</button>
      <button class="ee-btn" data-act="exit">✕ Done</button>
    </div>
    <div class="rv-compare" data-id="compare">
      <label class="rv-mirror" title="Both images zoom and pan to the same relative area"><input type="checkbox" data-id="mirror-zoom" checked> ⇄ Mirror zoom</label>
      <div class="rv-duel">
        <div class="half champ">
          <span class="tag">Champion</span>
          <img data-id="img-a" alt="">
          <button class="ee-btn rv-x" data-act="drop-a" title="Remove from comparison (not marked for deletion)">×</button>
          <button class="ee-btn primary pick" data-act="keep-champion">Keep Champion</button>
        </div>
        <div class="half">
          <span class="tag" data-id="challenger-tag">Challenger</span>
          <img data-id="img-b" alt="">
          <button class="ee-btn rv-x" data-act="drop-b" title="Remove from comparison (not marked for deletion)">×</button>
          <button class="ee-btn primary pick" data-act="keep-challenger">Keep Challenger</button>
        </div>
      </div>
      <div class="rv-results" data-id="results">
        <div class="rr-title">Round complete</div>
        <div class="rr-pair">
          <div class="rr-fig champ">
            <img data-id="res-champ-img" alt="">
            <div class="rr-label" data-id="res-champ-label"></div>
            <button class="ee-btn" data-act="res-champ-working" title="Load this image into the Studio working-image store. Never changes Ladder state (decision #5).">Use as working image</button>
          </div>
          <div class="rr-fig runner">
            <img data-id="res-runner-img" alt="">
            <div class="rr-label" data-id="res-runner-label"></div>
            <button class="ee-btn" data-act="res-runner-working" title="Load this image into the Studio working-image store. Never changes Ladder state (decision #5).">Use as working image</button>
          </div>
        </div>
        <div class="rr-summary" data-id="res-summary"></div>
        <div class="rr-actions">
          <button class="ee-btn primary" data-act="res-blend">Blend these two</button>
          <button class="ee-btn" data-act="res-keep-exit">Keep Champion &amp; exit</button>
          <button class="ee-btn" data-act="res-redo">Redo round</button>
          <button class="ee-btn" data-act="res-send-pending">Send rejected → Deletion queue</button>
        </div>
      </div>
      <div class="rv-rejected" data-id="rejected">
        <span class="rj-label" data-id="rejected-label">Rejected — tap to make Blend partner</span>
      </div>
    </div>
    <div class="rv-stage" data-id="stage">
      <canvas data-id="canvas"></canvas>
      <div class="rv-split" data-id="split"></div>
      <div class="rv-mask-box" data-id="maskbox"></div>
    </div>
    <div class="bar">
      <span class="rv-hint" data-id="blend-hint">Drag the divider, or switch to rect mask and drag a box on the image.</span>
      <label class="rv-hint"><input type="checkbox" data-id="use-mask"> rect mask (only masked area from B)</label>
      <input class="rv-name-in" data-id="save-name" placeholder="merged.png">
      <button class="ee-btn primary" data-act="save">Save</button>
    </div>
  </div>`;
}

export class Review {
  constructor(panel) {
    panel.innerHTML = panelHTML();
    this.panel = panel;
    this.el = {
      status: panel.querySelector('[data-id="status"]'),
      idle: panel.querySelector('[data-id="idle"]'),
      full: panel.querySelector('[data-id="full"]'),
      phaseLabel: panel.querySelector('[data-id="phase-label"]'),
      compare: panel.querySelector('[data-id="compare"]'),
      imgA: panel.querySelector('[data-id="img-a"]'),
      imgB: panel.querySelector('[data-id="img-b"]'),
      stage: panel.querySelector('[data-id="stage"]'),
      duel: panel.querySelector('.rv-duel'),
      canvas: panel.querySelector('[data-id="canvas"]'),
      split: panel.querySelector('[data-id="split"]'),
      maskBox: panel.querySelector('[data-id="maskbox"]'),
      useMask: panel.querySelector('[data-id="use-mask"]'),
      saveName: panel.querySelector('[data-id="save-name"]'),
      blendHint: panel.querySelector('[data-id="blend-hint"]'),
      challengerTag: panel.querySelector('[data-id="challenger-tag"]'),
      mirrorZoom: panel.querySelector('[data-id="mirror-zoom"]'),
      rejected: panel.querySelector('[data-id="rejected"]'),
      rejectedLabel: panel.querySelector('[data-id="rejected-label"]'),
      results: panel.querySelector('[data-id="results"]'),
      resChampImg: panel.querySelector('[data-id="res-champ-img"]'),
      resRunnerImg: panel.querySelector('[data-id="res-runner-img"]'),
      resChampLabel: panel.querySelector('[data-id="res-champ-label"]'),
      resRunnerLabel: panel.querySelector('[data-id="res-runner-label"]'),
      resSummary: panel.querySelector('[data-id="res-summary"]'),
    };
    this.items = [];
    this.selected = new Map(); // path -> item
    this.ladder = null;       // ChampionLadder state for the compare loop
    this.ladderSel = [];      // selections the ladder runs over
    this.blendPair = null;    // {a, b, imgA, imgB}
    this.splitFrac = 0.5;
    this.maskRect = null;     // {x,y,w,h} in image coords
    // Mirrored pan/zoom (Chunk C): shared relative viewport + per-half local
    // views. Mirroring is a toggle (default ON): when off, each half pans and
    // zooms independently; when on, any gesture on one half is replayed onto
    // the other via the normalized-centre math in pan-zoom.js.
    this.pzViews = { a: { scale: 1, tx: 0, ty: 0 }, b: { scale: 1, tx: 0, ty: 0 } };
    this.bindDuelPanZoom();
    this.io = new IntersectionObserver(entries => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const img = e.target.querySelector('img');
        if (img && img.dataset.src) { img.src = img.dataset.src; delete img.dataset.src; }
        this.io.unobserve(e.target);
      }
    }, { rootMargin: '300px' });
    this.bindFull();
    this.bindLaunchEvents();
  }

  fileUrl(path) { return `/api/gallery/file?path=${encodeURIComponent(path)}`; }

  // ---- launch handoff from Gallery ---------------------------------------
  bindLaunchEvents() {
    window.addEventListener('ellieedit:ladder-launch', e => {
      const items = e.detail.items || [];
      if (items.length < 2) return;
      this.startReview(items);
    });
    window.addEventListener('ellieedit:blend-launch', e => {
      const items = e.detail.items || [];
      if (items.length !== 2) return;
      this.selected.clear();
      this.selected.set(items[0].path, items[0]);
      this.selected.set(items[1].path, items[1]);
      this.startBlend();
    });
  }

  // ---- compare loop: champion ladder -----------------------------------
  // First selection is the CHAMPION (fixed left). Each other selection cycles
  // through as CHALLENGER (right). Keep Champion discards the challenger;
  // Keep Challenger promotes it and discards the old champion. The last image
  // that lost to the champion stays as runner-up so Blend always has two
  // images; tapping a rejected-strip thumb swaps the Blend partner.
  startReview(items) {
    this.ladderSel = items || [...this.selected.values()];
    this.el.idle.style.display = 'none';
    this.ladder = new ChampionLadder(this.ladderSel);
    this.ladderStartedAt = Date.now();
    this.showFull('Compare');
    this.showPair();
  }

  // Feed the rejected pile into the server-side pending-delete manifest.
  async sendRejectedToPending() {
    const l = this.ladder;
    if (!l || !l.rejected.length) return;
    const paths = l.rejected.map(r => r.item.path);
    try {
      await fetch('/api/pending', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths }),
      });
      window.dispatchEvent(new CustomEvent('ellieedit:pending-changed'));
      const btn = this.panel.querySelector('[data-act="res-send-pending"]');
      if (btn) btn.disabled = true;
      this.toast(`${paths.length} marked for delete`);
    } catch (err) {
      this.toast("Send to Deletion queue failed: " + err.message, true);
    }
  }

  // ---- mirrored pan/zoom (Chunk C) -----------------------------------------
  // Each duel half is a pan/zoom stage via the shared bindPanZoom component.
  // With mirroring on, the gesture result on the active half is converted to
  // a shared viewport (zoom + normalized centre) and replayed onto the other
  // half — images with different aspect ratios track the same RELATIVE area
  // because each side's fit box already contains its own aspect ratio.
  bindDuelPanZoom() {
    const applyHalf = (which) => {
      const img = which === 'a' ? this.el.imgA : this.el.imgB;
      const v = this.pzViews[which];
      img.style.transform = v.scale === 1 ? '' : `translate(${v.tx}px, ${v.ty}px) scale(${v.scale})`;
    };
    const halfOf = which => which === 'a' ? this.el.imgA.closest('.half') : this.el.imgB.closest('.half');
    const bindHalf = (which, other) => {
      const half = halfOf(which);
      const getLocal = () => {
        const img = which === 'a' ? this.el.imgA : this.el.imgB;
        const r = half.getBoundingClientRect();
        const natW = img.naturalWidth, natH = img.naturalHeight;
        const s = natW && natH && r.width && r.height
          ? Math.min(r.width / natW, r.height / natH) : 0;
        return s ? { stageW: r.width, stageH: r.height, fitW: natW * s, fitH: natH * s } : null;
      };
      bindPanZoom({
        stage: half,
        getView: () => this.pzViews[which],
        setView: v => {
          this.pzViews[which] = v;
          applyHalf(which);
          if (this.el.mirrorZoom.checked) {
            const gSrc = getLocal(), gDst = getLocalFor(other);
            if (gSrc && gDst) {
              this.pzViews[other] = mirrorView(
                { ...gSrc, ...v }, { ...gDst, scale: this.pzViews[other].scale });
              applyHalf(other);
            }
          }
        },
        // Pick buttons and the X stay interactive; the binder only pans when
        // a pointer actually lands on the stage and moves, and clicks pass
        // through untouched.
      });
    };
    const getLocalFor = which => {
      const img = which === 'a' ? this.el.imgA : this.el.imgB;
      const r = halfOf(which).getBoundingClientRect();
      const natW = img.naturalWidth, natH = img.naturalHeight;
      const s = natW && natH && r.width && r.height
        ? Math.min(r.width / natW, r.height / natH) : 0;
      return s ? { stageW: r.width, stageH: r.height, fitW: natW * s, fitH: natH * s } : null;
    };
    bindHalf('a', 'b');
    bindHalf('b', 'a');
    if (this.el.mirrorZoom) {
      this.el.mirrorZoom.addEventListener('change', () => {
        // Turning mirroring ON re-syncs the passive half to the active view
        // immediately, so the two never sit at different areas.
        if (!this.el.mirrorZoom.checked) return;
        this.syncMirror('a', 'b');
      });
    }
  }

  syncMirror(src, dst) {
    const gSrc = (() => {
      const img = src === 'a' ? this.el.imgA : this.el.imgB;
      const half = (src === 'a' ? this.el.imgA : this.el.imgB).closest('.half');
      const r = half.getBoundingClientRect();
      const natW = img.naturalWidth, natH = img.naturalHeight;
      const s = natW && natH && r.width && r.height
        ? Math.min(r.width / natW, r.height / natH) : 0;
      return s ? { stageW: r.width, stageH: r.height, fitW: natW * s, fitH: natH * s } : null;
    })();
    const gDst = (() => {
      const img = dst === 'a' ? this.el.imgA : this.el.imgB;
      const half = (dst === 'a' ? this.el.imgA : this.el.imgB).closest('.half');
      const r = half.getBoundingClientRect();
      const natW = img.naturalWidth, natH = img.naturalHeight;
      const s = natW && natH && r.width && r.height
        ? Math.min(r.width / natW, r.height / natH) : 0;
      return s ? { stageW: r.width, stageH: r.height, fitW: natW * s, fitH: natH * s } : null;
    })();
    if (!gSrc || !gDst) return;
    this.pzViews[dst] = mirrorView({ ...gSrc, ...this.pzViews[src] }, gDst);
    const img = dst === 'a' ? this.el.imgA : this.el.imgB;
    const v = this.pzViews[dst];
    img.style.transform = v.scale === 1 ? '' : `translate(${v.tx}px, ${v.ty}px) scale(${v.scale})`;
  }

  resetPanzoom() {
    this.pzViews = { a: { scale: 1, tx: 0, ty: 0 }, b: { scale: 1, tx: 0, ty: 0 } };
    this.el.imgA.style.transform = '';
    this.el.imgB.style.transform = '';
  }

  // Corner-X removal: drop an image from the comparison set. This is NOT a
  // verdict — the removed image never enters `rejected`, so it can never be
  // marked pending-deletion by the results view.
  dropFromLadder(which) {
    const l = this.ladder;
    if (!l) return;
    const gone = l.remove(which);
    if (!gone) return;
    this.toast(`${gone.name} removed from comparison (not marked)`);
    if (l.done && !l.champion) {
      this.exitReview();
      return;
    }
    this.resetPanzoom();
    this.showPair();
  }

  // Restart the ladder over the same selection (results-view Redo round).
  redoRound() {
    if (!this.ladderSel || this.ladderSel.length < 2) return;
    this.ladder = new ChampionLadder(this.ladderSel);
    this.ladderStartedAt = Date.now();
    const btn = this.panel.querySelector('[data-act="res-send-pending"]');
    if (btn) btn.disabled = false;
    this.showPair();
  }

  async showPair() {
    const l = this.ladder;
    if (!l) return;
    this.el.results.style.display = 'none';
    this.el.duel.classList.remove('hidden');
    if (l.done) { this.finishReview(); return; }
    this.el.phaseLabel.textContent =
      `Challenger ${l.k} of ${l.total - 1} — ${l.challenger.name}`;
    this.el.imgA.src = this.fileUrl(l.champion.path);
    this.el.imgB.src = this.fileUrl(l.challenger.path);
    this.el.challengerTag.textContent = `Challenger ${l.k}/${l.total - 1}`;
    this.resetPanzoom();
    this.renderRejected();
    this.el.compare.style.display = 'flex';
    this.el.stage.style.display = 'none';
  }

  renderRejected() {
    const l = this.ladder;
    const cont = this.el.rejected;
    cont.innerHTML = '';
    const label = document.createElement('span');
    label.className = 'rj-label';
    label.textContent = l.done
      ? `Final champion: ${l.champion.name}`
      : 'Rejected — tap to make Blend partner';
    cont.appendChild(label);
    for (const r of l.rejected) {
      const cell = document.createElement('div');
      cell.className = 'rj-cell' + (l.runnerUp && r.item.path === l.runnerUp.path ? ' runner' : '');
      cell.title = r.item.name;
      const img = document.createElement('img');
      img.src = `/api/gallery/thumb?path=${encodeURIComponent(r.item.path)}`;
      img.alt = r.item.name;
      cell.appendChild(img);
      cell.addEventListener('click', () => {
        l.setRunnerUp(r.item);
        this.renderRejected();
        this.toast(`Blend partner: ${r.item.name}`);
      });
      cont.appendChild(cell);
    }
  }

  pick(which) {
    const l = this.ladder;
    if (!l || l.done) return;
    if (which === 'a') l.keepChampion(); else l.keepChallenger();
    this.showPair();
  }

  finishReview() {
    const l = this.ladder;
    // Announce the outcome so Gallery can badge rejections and spotlight the
    // champion on return (§ Ladder visibility).
    window.dispatchEvent(new CustomEvent('ellieedit:ladder-complete', {
      detail: { champion: l.champion, rejected: l.rejected.map(r => r.item) },
    }));
    this.renderRejected();
    this.el.phaseLabel.textContent =
      `Round complete — champion: ${l.champion.name}` +
      (l.runnerUp ? ` · blend partner: ${l.runnerUp.name}` : '');
    const secs = Math.round((Date.now() - (this.ladderStartedAt || Date.now())) / 1000);
    this.el.resChampImg.src = this.fileUrl(l.champion.path);
    this.el.resChampLabel.textContent = `Champion — ${l.champion.name}`;
    this.el.resRunnerImg.src = l.runnerUp ? this.fileUrl(l.runnerUp.path) : '';
    this.el.resRunnerLabel.textContent = l.runnerUp ? `Blend partner — ${l.runnerUp.name}` : 'No blend partner';
    this.el.resSummary.textContent =
      `${l.total} images compared · ${l.rejected.length} rejected · done in ${l.rejected.length} decisions`;
    const sendBtn = this.panel.querySelector('[data-act="res-send-pending"]');
    if (sendBtn) {
      sendBtn.disabled = !l.rejected.length;
      sendBtn.textContent = `Send ${l.rejected.length} rejected → Deletion queue`;
    }
    this.el.results.style.display = 'flex';
    this.el.duel.classList.add('hidden');
    this.el.compare.style.display = 'flex';
    this.el.stage.style.display = 'none';
  }

  // Explicit 'use as working image' verb for a ladder result image.
  useAsWorking(pick) {
    const l = this.ladder;
    const item = l && l.done ? pick(l) : null;
    if (!item) { this.toast('no image to promote', true); return; }
    studioState().set(item.path, 'ladder', { name: item.name });
    this.toast(`working image: ${item.name}`);
  }

  // Return to the grid with the champion highlighted so the operator sees
  // what the round decided.
  keepChampionExit() {
    const champ = this.ladder && this.ladder.champion;
    this.exitFull();
    if (champ) this.toast(`Champion: ${champ.name}`);
  }

  // Verdict-only exit: no grid here to highlight — the decision is the result.
  highlightGrid() { /* dissolved with the Ladder's browsing grid */ }

  // ---- blend -------------------------------------------------------------
  // Blend the ladder's champion vs runner-up (or the two grid selections if
  // the ladder hasn't run).
  async startBlend() {
    let a, b;
    if (this.ladder && this.ladder.done) {
      a = this.ladder.champion;
      b = this.ladder.runnerUp || this.ladder.rejected[0]?.item;
    } else {
      [a, b] = [...this.selected.values()];
    }
    if (!a || !b) { this.toast('Need two images to blend', true); return; }
    this.blendPair = { a, b };
    this._edgeMap = null; // edge map is per-pair; recompute on new blend
    this.showFull('Blend');
    this.el.compare.style.display = 'none';
    this.el.stage.style.display = 'flex';
    this.el.blendHint.textContent =
      `A = ${a.name} · B = ${b.name}. Drag the divider, or rect-mask an area to take from B.`;
    const [imgA, imgB] = await Promise.all([a, b].map(it => new Promise((res, rej) => {
      const im = new Image();
      im.onload = () => res(im); im.onerror = () => rej(new Error('load ' + it.name));
      im.src = this.fileUrl(it.path);
    })));
    this.blendPair.imgA = imgA;
    this.blendPair.imgB = imgB;
    this.splitFrac = 0.5;
    this.maskRect = null;
    this.el.useMask.checked = false;
    const def = this.el.saveName.value ||
      'merged-' + a.name.replace(/\.[^.]+$/, '') + '+' + b.name.replace(/\.[^.]+$/, '') + '.png';
    this.el.saveName.value = def;
    this.renderBlend();
    this.bindStageGestures();
  }

  renderBlend() {
    const { imgA, imgB } = this.blendPair;
    const cv = this.el.canvas;
    cv.width = imgA.naturalWidth;
    cv.height = imgA.naturalHeight;
    const ctx = cv.getContext('2d');
    ctx.drawImage(imgA, 0, 0);
    const useMask = this.el.useMask.checked;
    this.el.split.style.display = useMask ? 'none' : 'block';
    this.el.maskBox.style.display = useMask ? 'block' : 'none';
    if (useMask) {
      // Edge-stopped containment (ported from Meld): the feather stops at the
      // base image's strong linework instead of bleeding across it. estop 0.8
      // matches Meld's default strength; edge map is cached per blend pair.
      const ESTOP = 0.8;
    if (this.maskRect && this.maskRect.w > 1 && this.maskRect.h > 1) {
      const { x, y, w, h } = this.maskRect;
      const out = document.createElement('canvas');
      out.width = cv.width; out.height = cv.height;
      const octx = out.getContext('2d');
      octx.drawImage(imgB, 0, 0);
      if (!this._edgeMap) {
        const ed = document.createElement('canvas');
        ed.width = cv.width; ed.height = cv.height;
        const ectx = ed.getContext('2d', { willReadFrequently: true });
        ectx.drawImage(imgA, 0, 0);
        this._edgeMap = computeEdgeMap(
          ectx.getImageData(0, 0, cv.width, cv.height).data, cv.width, cv.height);
      }
      const feather = Math.max(6, Math.round(Math.min(w, h) * 0.08));
      const alpha = buildRectMask(cv.width, cv.height, this.maskRect, this._edgeMap, ESTOP, feather);
      const m = document.createElement('canvas');
      m.width = cv.width; m.height = cv.height;
      const mctx = m.getContext('2d');
      const idata = mctx.createImageData(cv.width, cv.height);
      for (let i = 0; i < alpha.length; i++) idata.data[i * 4 + 3] = Math.round(alpha[i] * 255);
      mctx.putImageData(idata, 0, 0);
      octx.globalCompositeOperation = 'destination-in';
      octx.drawImage(m, 0, 0);
      ctx.drawImage(out, 0, 0);
    }
      this.drawMaskOverlay();
      return;
    }
    // Split wipe: B right of the divider, with a soft 24px seam.
    const sx = Math.round(this.splitFrac * cv.width);
    const feather = Math.min(24, Math.max(1, Math.round(cv.width * 0.02)));
    const tmp = document.createElement('canvas');
    tmp.width = cv.width; tmp.height = cv.height;
    const tctx = tmp.getContext('2d');
    const g = tctx.createLinearGradient(sx - feather, 0, sx + feather, 0);
    g.addColorStop(0, 'rgba(0,0,0,0)');
    g.addColorStop(1, 'rgba(0,0,0,1)');
    tctx.fillStyle = '#000';
    tctx.fillRect(sx + feather, 0, cv.width - sx - feather, cv.height);
    tctx.fillStyle = g;
    tctx.fillRect(sx - feather, 0, feather * 2, cv.height);
    tctx.globalCompositeOperation = 'source-in';
    tctx.drawImage(imgB, 0, 0);
    ctx.drawImage(tmp, 0, 0);
    this.positionSplit();
  }

  drawMaskOverlay() {
    const box = this.el.maskBox;
    if (!this.maskRect) { box.style.display = 'none'; return; }
    const { width: cw, height: ch } = this.el.canvas.getBoundingClientRect();
    const s = cw / this.el.canvas.width;
    box.style.display = 'block';
    box.style.left = (this.maskRect.x * s) + 'px';
    box.style.top = (this.maskRect.y * (ch / this.el.canvas.height)) + 'px';
    box.style.width = (this.maskRect.w * s) + 'px';
    box.style.height = (this.maskRect.h * (ch / this.el.canvas.height)) + 'px';
  }

  positionSplit() {
    const r = this.el.canvas.getBoundingClientRect();
    const sr = this.el.stage.getBoundingClientRect();
    this.el.split.style.left = (r.left - sr.left + this.splitFrac * r.width) + 'px';
  }

  canvasPoint(e) {
    const r = this.el.canvas.getBoundingClientRect();
    return {
      x: (e.clientX - r.left) / r.width * this.el.canvas.width,
      y: (e.clientY - r.top) / r.height * this.el.canvas.height,
    };
  }

  bindStageGestures() {
    if (this._gesturesBound) { this.renderBlend(); return; }
    this._gesturesBound = true;
    let mode = null; // 'split' | 'rect'
    let start = null;
    this.el.split.addEventListener('pointerdown', e => {
      if (this.el.useMask.checked) return;
      mode = 'split'; this.el.split.setPointerCapture(e.pointerId);
    });
    this.el.stage.addEventListener('pointerdown', e => {
      if (!this.el.useMask.checked || e.target === this.el.split) return;
      mode = 'rect'; start = this.canvasPoint(e);
      this.maskRect = { x: start.x, y: start.y, w: 0, h: 0 };
      this.el.stage.setPointerCapture(e.pointerId);
      this.renderBlend();
    });
    this.el.stage.addEventListener('pointermove', e => {
      if (mode === 'split') {
        const r = this.el.canvas.getBoundingClientRect();
        this.splitFrac = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
        this.renderBlend();
      } else if (mode === 'rect') {
        const p = this.canvasPoint(e);
        this.maskRect = {
          x: Math.min(start.x, p.x), y: Math.min(start.y, p.y),
          w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y),
        };
        this.renderBlend();
      }
    });
    const end = () => { mode = null; start = null; };
    this.el.stage.addEventListener('pointerup', end);
    this.el.stage.addEventListener('pointercancel', end);
    window.addEventListener('resize', () => {
      if (this.el.full.style.display === 'flex') this.renderBlend();
    });
  }

  // ---- save ---------------------------------------------------------------
  async saveBlend() {
    if (!this.blendPair) return;
    let name = this.el.saveName.value.trim();
    if (!name) { alert('Enter a filename'); return; }
    if (!/\.(png|jpg|jpeg|webp)$/i.test(name)) name += '.png';
    const dataUrl = this.el.canvas.toDataURL('image/png');
    try {
      const r = await fetch('/api/review/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: name, data: dataUrl }),
      });
      if (r.status === 409) {
        if (!confirm('File exists — overwrite?')) return;
        const r2 = await fetch('/api/review/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ filename: name, data: dataUrl, overwrite: true }),
        });
        if (!r2.ok) throw new Error((await r2.json()).detail || r2.status);
        const j2 = await r2.json();
        this._notifyGalleryFileAdded(j2.saved);
        this.toast(`Saved ${j2.saved} (overwritten)`);
      } else if (!r.ok) {
        throw new Error((await r.json()).detail || r.status);
      } else {
        const j = await r.json();
        this._notifyGalleryFileAdded(j.saved);
        this.toast(`Saved ${j.saved}`);
      }
      const savedName = name;
      const champ = this.ladder && this.ladder.champion;
      const msg = `Saved ${savedName}` + (champ ? ` — champion: ${champ.name}` : '');
      this.exitFull();
      this.toast(msg);
    } catch (err) {
      this.toast('Save failed: ' + err.message, true);
    }
  }

  // W-4 (UX audit 2026-12-17): blend saves update the Gallery in place
  // via the same event FaceCycle's replace flow uses (gallery.js listener
  // at ellieedit:gallery-file-added → insertNewTop).
  _notifyGalleryFileAdded(saved) {
    if (!saved) return;
    announceGalleryFiles({ added: [{ path: saved }] });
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

  // ---- full-screen plumbing ----------------------------------------------
  showFull(mode) {
    this.el.full.style.display = 'flex';
    this.el.results.style.display = 'none';
    this.el.compare.style.display = mode === 'Compare' ? 'flex' : 'none';
    this.el.stage.style.display = mode === 'Blend' ? 'flex' : 'none';
  }

  exitFull() {
    this.el.full.style.display = 'none';
    this.el.imgA.src = ''; this.el.imgB.src = '';
    const done = this.ladder && this.ladder.done;
    this.el.idle.style.display = 'flex';
    // Completion grammar (2026-12-17): a finished ladder never strands —
    // one strip, explicit next actions (→ Gallery / use the champion).
    if (done) {
      this.el.idle.querySelector('.ee-donebar')?.remove();
      const champ = this.ladder && this.ladder.champion;
      showDoneBar({
        host: this.el.idle,
        title: `Ladder complete${champ ? ` — champion: ${champ.name}` : ''}`,
        actions: [
          { label: '→ Gallery', primary: true,
            onClick: () => document.querySelector('#tabbar .tab[data-name="gallery"]')?.click() },
          { label: 'Use champion in Studio',
            onClick: () => this.useAsWorking(l => l.champion) },
        ],
      });
    }
  }

  bindFull() {
    const act = n => this.panel.querySelector(`[data-act="${n}"]`);
    act('exit').addEventListener('click', () => this.exitFull());
    act('keep-champion').addEventListener('click', () => this.pick('a'));
    act('keep-challenger').addEventListener('click', () => this.pick('b'));
    act('drop-a').addEventListener('click', () => this.dropFromLadder('a'));
    act('drop-b').addEventListener('click', () => this.dropFromLadder('b'));
    act('res-blend').addEventListener('click', () => this.startBlend());
    act('res-keep-exit').addEventListener('click', () => this.keepChampionExit());
    act('res-redo').addEventListener('click', () => this.redoRound());
    act('res-send-pending').addEventListener('click', () => this.sendRejectedToPending());
    // Explicit per-image verb (consolidation decision #5): Ladder never
    // auto-sets the working image — only these buttons do, and they leave
    // the ladder (selections, verdicts, results view) untouched.
    act('res-champ-working').addEventListener('click', () => this.useAsWorking(l => l.champion));
    act('res-runner-working').addEventListener('click', () => this.useAsWorking(l => l.runnerUp));
    // W-1 (UX audit 2026-12-17): duel keys — 1/← keeps the champion,
    // 2/→ keeps the challenger. Guarded: never fires while typing in an
    // input/select, and only while the duel half is actually visible.
    document.addEventListener('keydown', (e) => {
      const t = e.target;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      if (!this.ladder || this.ladder.done) return;
      const duel = this.panel.querySelector('.rv-duel');
      if (!duel || duel.classList.contains('hidden')) return;
      if (e.key === '1' || e.key === 'ArrowLeft') { e.preventDefault(); this.pick('a'); }
      else if (e.key === '2' || e.key === 'ArrowRight') { e.preventDefault(); this.pick('b'); }
    });
    act('mode-compare').addEventListener('click', () => {
      if (this.ladder) { this.showPair(); return; }
      this.toast('Select images in Gallery, then Ladder N', true);
    });
    act('mode-blend').addEventListener('click', () => {
      if (this.ladder && this.ladder.done) {
        this.startBlend();
        return;
      }
      if (this.ladder && !this.ladder.done) {
        // Mid-ladder: blend the current duel pair.
        const l = this.ladder;
        this.selected.set(l.champion.path, l.champion);
        this.selected.set(l.challenger.path, l.challenger);
        this.startBlend();
        return;
      }
      const [a, b] = [...this.selected.values()];
      if (a && b) { this.startBlend(); return; }
      this.toast('Select exactly 2 images to blend', true);
    });
    this.el.useMask.addEventListener('change', () => this.renderBlend());
    act('save').addEventListener('click', () => this.saveBlend());
  }
}

registerModule({
  name: 'ladder',  // internal name stays 'review' in backend routes/files
  label: 'Ladder',
  icon: '⚖️',
  order: 1,
  mount: (panel) => new Review(panel),
});
