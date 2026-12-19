// Settings panel (2026-12-19) — opened from the shell's top-right
// gear. v1 is tag management ONLY: list work tags with queue counts
// and rename a tag's text (append-only registry fold server-side;
// assignments follow). No general preferences empire — a setting
// earns its row here when it exists, not before.
//
// Rename onto an existing tag is a MERGE of the two queues: the
// first Save press arms ("Merge into X? ✓"), the second confirms,
// and the API independently refuses merge without merge=true (409).

import { fetchQueues, renameTagName, normalizeTagName,
         applyTagRenameLocal } from './work-tags.js';

// Pure rename decision for one row: validate + classify the target.
export function renamePlan(names, from, toRaw) {
  const v = normalizeTagName(toRaw);
  if (!v.ok) return { ok: false, error: v.error };
  if (v.name === from) return { ok: false, error: 'same name — nothing to rename' };
  const existing = (names || []).find(
    n => n !== from && n.toLowerCase() === v.name.toLowerCase());
  return { ok: true, to: existing || v.name, needsMerge: !!existing,
           caseOnly: v.name.toLowerCase() === String(from).toLowerCase() };
}

export function openSettingsPanel({ onRenamed } = {}) {
  const overlay = document.createElement('div');
  overlay.className = 'ee-settings-overlay';
  overlay.style.cssText = 'position:fixed;inset:0;z-index:400;background:rgba(8,8,16,0.7);' +
    'display:flex;align-items:flex-end;justify-content:center;';
  const sheet = document.createElement('div');
  sheet.setAttribute('role', 'dialog');
  sheet.setAttribute('aria-label', 'Settings');
  sheet.style.cssText = 'background:#2d2d44;border:1px solid #5a5a7a;' +
    'border-radius:16px 16px 0 0;padding:16px 16px calc(16px + env(safe-area-inset-bottom));' +
    'width:min(100vw,560px);max-height:85dvh;overflow-y:auto;box-sizing:border-box;' +
    'box-shadow:0 -10px 30px rgba(0,0,0,.6);';
  const title = document.createElement('div');
  title.textContent = '⚙ Settings';
  title.style.cssText = 'font-size:16px;font-weight:600;margin-bottom:4px;color:#e0e0f0;';
  const sub = document.createElement('div');
  sub.textContent = 'Work tags — rename a tag and its queue follows. ' +
    'Renaming onto an existing tag merges the two queues (asked first).';
  sub.style.cssText = 'font-size:12px;color:#8a8aaa;margin-bottom:12px;';
  const status = document.createElement('div');
  status.className = 'ee-settings-status';
  status.style.cssText = 'font-size:13px;color:#c8f0d4;margin-bottom:10px;min-height:18px;';
  const list = document.createElement('div');
  list.style.cssText = 'display:flex;flex-direction:column;gap:8px;';
  const closeBar = document.createElement('div');
  closeBar.style.cssText = 'display:flex;justify-content:flex-end;margin-top:14px;';
  const done = document.createElement('button');
  done.type = 'button';
  done.textContent = 'Done';
  done.className = 'ee-btn primary';
  done.style.cssText = 'min-height:48px;min-width:96px;';
  done.addEventListener('click', () => overlay.remove());
  closeBar.appendChild(done);
  sheet.append(title, sub, status, list, closeBar);
  overlay.appendChild(sheet);
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.addEventListener('keydown', e => { if (e.key === 'Escape') overlay.remove(); });
  document.body.appendChild(overlay);

  const say = (msg, isErr) => {
    status.textContent = msg;
    status.style.color = isErr ? '#ff9a9a' : '#c8f0d4';
  };

  async function refresh() {
    let queues;
    try {
      queues = (await fetchQueues()).queues;
    } catch (err) {
      say(`tags unavailable (${err.message})`, true);
      return;
    }
    const names = queues.map(q => q.tag);
    list.replaceChildren();
    for (const q of queues) {
      const row = document.createElement('div');
      row.className = 'ee-settings-tagrow';
      row.dataset.tag = q.tag;
      row.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;' +
        'background:#22223a;border:1px solid #4a4a6c;border-radius:10px;padding:8px;';
      const label = document.createElement('span');
      label.textContent = `🏷 ${q.tag} (${q.count})`;
      label.style.cssText = 'font-size:14px;color:#e0e0f0;flex:1 1 140px;min-width:0;' +
        'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
      const input = document.createElement('input');
      input.value = q.tag;
      input.maxLength = 40;
      input.setAttribute('aria-label', `Rename ${q.tag} to`);
      input.style.cssText = 'flex:1 1 140px;min-width:0;min-height:48px;font-size:16px;' +
        'background:#161628;color:#e0e0f0;border:1px solid #4a4a6c;' +
        'border-radius:10px;padding:8px 12px;box-sizing:border-box;';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ee-btn';
      btn.textContent = 'Rename';
      btn.style.cssText = 'min-height:48px;min-width:96px;flex:none;';
      let armedMergeTo = null;
      const disarm = () => { armedMergeTo = null; btn.textContent = 'Rename'; };
      input.addEventListener('input', disarm);
      btn.addEventListener('click', async () => {
        const plan = renamePlan(names, q.tag, input.value);
        if (!plan.ok) { say(plan.error, true); return; }
        if (plan.needsMerge && armedMergeTo !== plan.to) {
          armedMergeTo = plan.to;
          btn.textContent = `Merge into ${plan.to}? ✓`;
          say(`Renaming ${q.tag} onto ${plan.to} merges both queues ` +
              `(${q.count} item${q.count === 1 ? '' : 's'} move). ` +
              'Press again to merge.', true);
          return;
        }
        btn.disabled = true;
        try {
          const d = await renameTagName(q.tag, plan.to, plan.needsMerge);
          applyTagRenameLocal(d.from, d.to);
          window.dispatchEvent(new CustomEvent('ellieedit:worktags-renamed',
            { detail: { from: d.from, to: d.to, names: d.names } }));
          if (onRenamed) onRenamed(d);
          say(d.merged
            ? `🏷 ${d.from} merged into ${d.to}`
            : `🏷 ${d.from} → ${d.to}`);
          await refresh();
        } catch (err) {
          btn.disabled = false;
          disarm();
          say(`rename failed: ${err.message}`, true);
        }
      });
      input.addEventListener('keydown', e => {
        if (e.key === 'Enter') btn.click();
      });
      row.append(label, input, btn);
      list.appendChild(row);
    }
  }
  refresh();
  return overlay;
}
