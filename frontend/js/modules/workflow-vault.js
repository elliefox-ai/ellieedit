// Workflow tab (2026-12-19, Alexander): the vault of rescued Comfy
// workflows. Each card is the PAIR — the image the workflow produced
// beside its exportable JSON — because a workflow without its result
// is a recipe without a photo of the dish. Not Library: these images
// are still being worked on; the point is not losing the workflow.

import { registerModule, toast } from '../shell.js';

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

// Arm-then-confirm delete, same shape as queue Clear / viewer delete:
// first click arms, second within 3s deletes, timeout disarms.
export function deleteArmAction(armedId, id, now, armedAt) {
  if (armedId === id && now - armedAt <= 3000) return 'delete';
  return 'arm';
}

class WorkflowVault {
  constructor(panel) {
    this.panel = panel;
    this.armed = null;
    this.armedAt = 0;
    panel.innerHTML = `
      <style>
        .wv-root { padding: 12px; overflow-y: auto; height: 100%; box-sizing: border-box; }
        .wv-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
        .wv-head h1 { font-size: 18px; margin: 0; }
        .wv-sub { color: #8a8ab0; font-size: 13px; }
        .wv-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 12px; }
        .wv-card { background: #1d1d33; border: 1px solid #4a4a6c; border-radius: 10px; overflow: hidden; }
        .wv-card img { width: 100%; aspect-ratio: 1; object-fit: cover; display: block; cursor: pointer; }
        .wv-meta { padding: 8px 10px; font-size: 12px; color: #c8c8e8; }
        .wv-name { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .wv-src { color: #8a8ab0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .wv-acts { display: flex; gap: 6px; flex-wrap: wrap; padding: 0 10px 10px; }
        .wv-acts .ee-btn, .wv-acts a.ee-btn { min-height: 44px; display: inline-flex; align-items: center; text-decoration: none; }
        .wv-empty { color: #8a8ab0; padding: 24px 4px; font-size: 14px; }
        @media (max-width: 900px) {
          .wv-grid { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
        }
      </style>
      <div class="wv-root">
        <div class="wv-head">
          <h1>🧩 Workflow</h1>
          <span class="wv-sub">Rescued Comfy workflows, kept with the image they produced.</span>
          <span style="flex:1"></span>
          <button class="ee-btn" data-id="wv-refresh" style="min-height:44px">⟳ Refresh</button>
        </div>
        <div class="wv-grid" data-id="wv-grid"></div>
        <div class="wv-empty" data-id="wv-empty" hidden>
          Nothing vaulted yet. Open a good image in Gallery, Library or Studio
          and tap 🧩 Save workflow — its embedded Comfy workflow lands here
          with the image, before anything happens to it.
        </div>
      </div>`;
    this.grid = panel.querySelector('[data-id="wv-grid"]');
    this.empty = panel.querySelector('[data-id="wv-empty"]');
    panel.querySelector('[data-id="wv-refresh"]')
      .addEventListener('click', () => this.load());
    window.addEventListener('ellieedit:tab-activated', e => {
      if (e.detail?.name === 'workflow') this.load();
    });
    window.addEventListener('ellieedit:workflow-vault-changed', () => this.load());
    this.load();
  }

  async load() {
    try {
      const r = await fetch('/api/workflow-vault/list');
      const j = await r.json();
      this.render(j.entries || []);
    } catch (err) {
      toast(`Workflow vault failed to load: ${err.message}`, true);
    }
  }

  render(entries) {
    this.empty.hidden = entries.length > 0;
    this.grid.innerHTML = '';
    for (const e of entries) {
      const card = document.createElement('div');
      card.className = 'wv-card';
      const when = e.created_at ? new Date(e.created_at).toLocaleString() : '';
      card.innerHTML = `
        <img src="${esc(e.thumb_url)}" alt="${esc(e.name)}" title="Open image">
        <div class="wv-meta">
          <div class="wv-name" title="${esc(e.name)}">${esc(e.name)}</div>
          <div class="wv-src" title="${esc(e.source_path)}">${esc(e.source_root)} · ${esc(e.source_path)}</div>
          <div class="wv-src">${esc(when)} · ${esc(e.workflow_kind)} · ${e.node_count} nodes</div>
        </div>
        <div class="wv-acts">
          <a class="ee-btn" href="${esc(e.export_url)}" download title="Download the workflow JSON for ComfyUI">⬇ Export JSON</a>
          <button class="ee-btn" data-act="open">Open image</button>
          <button class="ee-btn danger" data-act="delete">✕ Delete</button>
        </div>`;
      const open = () => window.open(e.image_url, '_blank');
      card.querySelector('img').addEventListener('click', open);
      card.querySelector('[data-act="open"]').addEventListener('click', open);
      const del = card.querySelector('[data-act="delete"]');
      del.addEventListener('click', async () => {
        const action = deleteArmAction(this.armed, e.id, Date.now(), this.armedAt);
        if (action === 'arm') {
          this.armed = e.id;
          this.armedAt = Date.now();
          del.textContent = 'Really delete? ✓';
          setTimeout(() => {
            if (this.armed === e.id) {
              this.armed = null;
              del.textContent = '✕ Delete';
            }
          }, 3100);
          return;
        }
        this.armed = null;
        try {
          const r = await fetch(`/api/workflow-vault/${e.id}`, { method: 'DELETE' });
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
          toast(`Deleted vault entry ${e.name}`);
          this.load();
        } catch (err) {
          toast(`Delete failed: ${err.message}`, true);
        }
      });
      this.grid.appendChild(card);
    }
  }
}

registerModule({
  name: 'workflow',
  label: 'Workflow',
  icon: '🧩',
  order: 45,  // after Library — its own tab, not a Library section
  mount(panel) { new WorkflowVault(panel); },
});
