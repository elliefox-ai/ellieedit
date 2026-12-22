// Settings panel (2026-12-19) — opened from the shell's top-right
// gear. Tag management: list work tags with queue counts and rename
// a tag's text (append-only registry fold server-side; assignments
// follow). LoRA audit (2026-12-22): header-only architecture audit +
// Klein 4B/9B segregation plan, report-only until the operator arms
// and confirms the move. No general preferences empire — a setting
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

// Pure audit-report summary lines for the Settings section.
export function auditSummaryLines(report) {
  if (!report) return ['No audit yet — run one to classify the library.'];
  const byClass = Object.entries(report.by_class || {})
    .map(([c, n]) => `${c} ${n}`).join(' · ');
  const ready = (report.plan || []).filter(m => m.status === 'ready').length;
  const blocked = (report.plan || []).filter(m => m.status !== 'ready').length;
  return [
    `${report.total} LoRAs (${report.scanned} headers read, ` +
      `${report.reused} from cache)`,
    byClass || 'no classes',
    `${(report.mismatches || []).length} in the wrong model folder · ` +
      `${(report.unsegregated || []).length} Klein not in 4B/9B · ` +
      `${(report.unknowns || []).length} unknown/ambiguous`,
    `${ready} moves ready${blocked ? ` · ${blocked} blocked (collision/no root)` : ''}`,
  ];
}

export function readyMoves(report) {
  return ((report && report.plan) || []).filter(m => m.status === 'ready');
}

async function auditApi(path, opts) {
  const r = await fetch('/api/foxden' + path, opts);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
  return d;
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
    'Renaming onto an existing tag merges the two queues (asked first). ' +
    'LoRA audit classifies by file header only and moves nothing ' +
    'until you approve the plan.';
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
  const auditBox = buildLoraAuditSection(say0 => say(say0, false),
                                         msg => say(msg, true));
  sheet.append(title, sub, status, list, auditBox, closeBar);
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

// LoRA architecture audit section (2026-12-22). Opening Settings
// shows the last report from the server cache (no scan); Run starts
// the background job and polls progress. The move plan lists ready
// moves with checkboxes (all on); moving is arm-then-confirm, the
// server re-derives the plan and refuses anything not in it, and
// collisions are skipped + reported, never overwritten.
function buildLoraAuditSection(sayOk, sayErr) {
  const box = document.createElement('div');
  box.className = 'ee-settings-lora-audit';
  box.style.cssText = 'margin-top:16px;background:#22223a;' +
    'border:1px solid #4a4a6c;border-radius:10px;padding:10px;';
  const head = document.createElement('div');
  head.textContent = '🧬 LoRA architecture audit';
  head.style.cssText = 'font-size:14px;font-weight:600;color:#e0e0f0;';
  const lines = document.createElement('div');
  lines.style.cssText = 'font-size:12px;color:#a8a8c8;margin:6px 0;' +
    'white-space:pre-line;';
  const detail = document.createElement('div');
  detail.style.cssText = 'font-size:12px;color:#8a8aaa;max-height:220px;' +
    'overflow-y:auto;white-space:pre-line;word-break:break-all;';
  const planBox = document.createElement('div');
  planBox.style.cssText = 'display:flex;flex-direction:column;gap:4px;' +
    'max-height:260px;overflow-y:auto;margin-top:6px;';
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;';
  const runBtn = document.createElement('button');
  runBtn.type = 'button'; runBtn.className = 'ee-btn';
  runBtn.textContent = 'Run audit';
  runBtn.style.cssText = 'min-height:48px;min-width:110px;';
  const moveBtn = document.createElement('button');
  moveBtn.type = 'button'; moveBtn.className = 'ee-btn primary';
  moveBtn.style.cssText = 'min-height:48px;min-width:150px;';
  moveBtn.hidden = true;
  row.append(runBtn, moveBtn);
  box.append(head, lines, detail, planBox, row);

  let report = null;
  let armed = false;
  const disarm = () => {
    armed = false;
    const n = selected().length;
    moveBtn.textContent = `Move ${n} file${n === 1 ? '' : 's'}…`;
    moveBtn.hidden = !readyMoves(report).length;
  };
  const selected = () => [...planBox.querySelectorAll(
    'input[type=checkbox]:checked')].map(cb => cb.value);

  function render() {
    lines.textContent = auditSummaryLines(report).join('\n');
    planBox.replaceChildren();
    if (!report) { detail.textContent = ''; disarm(); return; }
    const cap = (items, fmt) => items.slice(0, 60).map(fmt).join('\n') +
      (items.length > 60 ? `\n… +${items.length - 60} more` : '');
    const bits = [];
    if (report.mismatches.length) bits.push('Wrong folder:\n' + cap(
      report.mismatches, m => `  ${m.path} (${m.class})`));
    if (report.unsegregated.length) bits.push('Klein unsegregated:\n' + cap(
      report.unsegregated, m => `  ${m.path} (${m.class})`));
    if (report.unknowns.length) bits.push('Unknown/ambiguous:\n' + cap(
      report.unknowns, m => `  ${m.path} (${m.class}` +
        `${m.candidates.length ? ': ' + m.candidates.join('/') : ''})`));
    detail.textContent = bits.join('\n');
    for (const m of report.plan || []) {
      const label = document.createElement('label');
      label.style.cssText = 'display:flex;gap:8px;align-items:flex-start;' +
        'font-size:12px;color:#c8c8e0;word-break:break-all;';
      const cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = m.from;
      cb.checked = m.status === 'ready';
      cb.disabled = m.status !== 'ready';
      cb.style.cssText = 'width:22px;height:22px;flex:none;';
      cb.addEventListener('change', disarm);
      const text = document.createElement('span');
      text.textContent = m.to
        ? `${m.from} → ${m.to} (${m.class})` +
          (m.status !== 'ready' ? ` [${m.status}]` : '')
        : `${m.from} (${m.class}) [${m.status}]`;
      label.append(cb, text);
      planBox.appendChild(label);
    }
    disarm();
  }

  async function poll(jobId) {
    for (;;) {
      const job = await auditApi(`/lora-audit/${jobId}`);
      if (job.state === 'running') {
        lines.textContent = `Auditing… ${job.done}/${job.total || '?'}`;
        await new Promise(r => setTimeout(r, 500));
        continue;
      }
      if (job.state === 'error') throw new Error(job.error || 'audit failed');
      return job.report;
    }
  }

  runBtn.addEventListener('click', async () => {
    runBtn.disabled = true;
    try {
      const { job_id } = await auditApi('/lora-audit/start',
                                        { method: 'POST' });
      report = await poll(job_id);
      render();
      sayOk(`audit done: ${report.total} LoRAs, ` +
            `${readyMoves(report).length} moves ready`);
    } catch (err) {
      sayErr(`audit failed: ${err.message}`);
      render();
    } finally {
      runBtn.disabled = false;
    }
  });

  moveBtn.addEventListener('click', async () => {
    const froms = selected();
    if (!froms.length) { sayErr('no moves selected'); return; }
    if (!armed) {
      armed = true;
      moveBtn.textContent = `Really move ${froms.length}? ✓`;
      sayErr(`Moving ${froms.length} LoRA file(s) into model folders. ` +
             'Pins/presets/session follow; nothing is overwritten. ' +
             'Press again to move.');
      return;
    }
    moveBtn.disabled = true;
    try {
      const d = await auditApi('/lora-audit/move', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ froms }),
      });
      const skipped = d.results.filter(r => r.status !== 'moved');
      window.dispatchEvent(new CustomEvent('ellieedit:loras-moved',
        { detail: { renamed: d.renamed } }));
      sayOk(`moved ${d.moved} file(s)` +
        (skipped.length
          ? `; ${skipped.length} skipped/refused: ` +
            skipped.map(r => `${r.from} (${r.error || r.status})`).join('; ')
          : ''));
      const fresh = await auditApi('/lora-audit/report');
      report = fresh.report;
      render();
    } catch (err) {
      sayErr(`move failed: ${err.message}`);
    } finally {
      moveBtn.disabled = false;
      disarm();
    }
  });

  // Last report from cache on open — no scan is triggered here.
  auditApi('/lora-audit/report')
    .then(d => { report = d.report; render(); })
    .catch(() => render());
  return box;
}
