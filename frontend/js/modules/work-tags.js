// Work tags (design note Part 1, step 2 MVP) — shared UI over
// /api/worktags. Named tags only (config-level set, never freeform);
// persistence lives entirely in backend/media_io/tags.py.
//
// Pure helpers (node-testable): filterKeys, collectLineageTags.
// UI: createTagFilterRow (view chip row) and openTagPicker (per-image
// picker: named tags as add buttons, current tags as removable chips —
// all targets ≥44px for the tablet fat-finger rule). Click-only, no
// hotkeys.

export const FALLBACK_NAMES = ['FaceCycle', 'Needs Cleanup', 'Needs Regen', 'Fix Hands'];

export async function fetchNames() {
  try {
    const r = await fetch('/api/worktags/names');
    if (r.ok) {
      const d = await r.json();
      if (Array.isArray(d.names) && d.names.length) return d.names;
    }
  } catch { /* fall through */ }
  return [...FALLBACK_NAMES];
}

// One round trip for a view/filter or the Studio save check. Missing or
// unresolvable paths come back with [] plus the server's `unresolved`
// marker (carried on the map value as {tags, unresolved} — callers that
// only need tags can read .tags). On HTTP failure this THROWS so callers
// can distinguish "no tags" from "read failed" — a failed read must never
// be silently treated as an empty tag list (work-tag erasure, 2026-12-12).
export async function fetchTagsBatch(paths) {
  // .flat(): callers pass rest-args through resolveWorkTagCarry — a nested
  // lineage array once rode through as a non-string row and 422'd the save
  // (2026-12-13). Flatten one level so the wire body is always list[str].
  const list = [...new Set(paths.flat().filter(Boolean))];
  if (!list.length) return new Map();
  const r = await fetch('/api/worktags/batch', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paths: list }) });
  if (!r.ok) throw new Error(`batch read failed: ${r.status}`);
  const d = await r.json();
  return new Map((d.results || []).map(x => [x.path,
    { tags: x.tags || [], unresolved: !!x.unresolved }]));
}

// Read-failed-safe map helper for callers that just want path -> tags[].
// Unresolved or unreadable paths map to [] — never for writes.
export function tagsOfBatch(batchMap, path) {
  const v = batchMap.get(path);
  return v ? (Array.isArray(v) ? v : v.tags) : [];
}

// Merge-on-write (work-tag erasure fix, 2026-12-12): immediately before
// writing, re-fetch the path's current tags via the SINGLE get endpoint —
// never the batch cache — and union with the intended list client-side.
// A stale batch read can then never produce an erasing write, and the
// server ALSO unions (set default merge) as a second layer.
export async function setTags(path, tags, bank) {
  let intended = tags;
  try {
    const q = bank ? `&bank=${encodeURIComponent(bank)}` : '';
    const r = await fetch(`/api/worktags?path=${encodeURIComponent(path)}${q}`);
    if (r.ok) {
      const cur = (await r.json()).tags || [];
      intended = [...new Set([...cur, ...tags])];
    }
    // A failed pre-read does NOT abort the write: the server-side merge
    // still protects existing tags.
  } catch { /* server merge is the backstop */ }
  const r = await fetch('/api/worktags', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, tags: intended, bank: bank || null }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `set failed: ${r.status}`);
}

export async function removeTag(path, tag, bank) {
  const r = await fetch('/api/worktags', {
    method: 'DELETE', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, tag, bank: bank || null }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `remove failed: ${r.status}`);
}

// Pure: which listing keys survive an active-tag filter. A key survives
// when EVERY active tag is on it (AND — the chips narrow the view).
export function filterKeys(keys, activeTags, tagsByKey) {
  const active = [...activeTags || []];
  if (!active.length) return keys;
  return keys.filter(k => {
    const have = new Set(tagsByKey.get(k) || []);
    return active.every(t => have.has(t));
  });
}

// Pure: Studio save-time check. Lineage paths -> unique tags in stable
// (named-set) order. Empty lineage = empty result = zero save-flow UI.
const NAME_ORDER = Object.fromEntries(FALLBACK_NAMES.map((n, i) => [n, i]));
export function collectLineageTags(tagsByPath) {
  const uniq = new Set();
  for (const tags of tagsByPath.values()) for (const t of tags || []) uniq.add(t);
  return [...uniq].sort((a, b) => (NAME_ORDER[a] ?? 99) - (NAME_ORDER[b] ?? 99) || a.localeCompare(b));
}

// View chip row: one toggle chip per named tag. Callers own persistence of
// the active Set and the re-filter; this only renders + reports toggles.
export function createTagFilterRow({ names, active, onToggle }) {
  const row = document.createElement('div');
  row.className = 'wt-filterrow';
  row.style.cssText = 'display:none;align-items:center;gap:8px;flex-wrap:wrap;padding:4px 10px;';
  const label = document.createElement('span');
  label.textContent = 'Work tags:';
  label.style.cssText = 'font-size:12px;color:#6c6c8e;';
  row.appendChild(label);
  for (const name of names) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'ee-btn wt-filterchip';
    chip.textContent = name;
    chip.dataset.tag = name;
    // ≥44px tall targets (tablet fat-finger rule).
    chip.style.cssText = 'min-height:44px;min-width:44px;font-size:13px;';
    if (active.has(name)) chip.classList.add('toggled');
    chip.addEventListener('click', () => {
      if (active.has(name)) active.delete(name); else active.add(name);
      chip.classList.toggle('toggled', active.has(name));
      onToggle(name, active.has(name));
    });
    row.appendChild(chip);
  }
  row.style.display = 'flex';
  return row;
}

// Per-image picker sheet. Existing tags render as removable chips (click =
// remove, no confirm — Alexander 2026-12-11);
// the named set renders as add buttons (already-carried tags disabled).
// Click-only; Escape or ✕ closes. onChanged(tags) fires after each change.
export async function openTagPicker({ path, bank, names, current, onChanged }) {
  const have = new Set(current || []);
  const overlay = document.createElement('div');
  overlay.style.cssText = 'position:fixed;inset:0;z-index:400;background:rgba(0,0,0,.55);' +
    'display:flex;align-items:center;justify-content:center;';
  const sheet = document.createElement('div');
  sheet.setAttribute('role', 'dialog');
  sheet.style.cssText = 'background:#2d2d44;border:1px solid #5a5a7a;border-radius:12px;' +
    'padding:16px;max-width:420px;width:min(92vw,420px);box-shadow:0 10px 30px rgba(0,0,0,.6);';
  const title = document.createElement('div');
  title.textContent = `Work tags — ${String(path).split('/').pop()}`;
  title.style.cssText = 'font-size:14px;font-weight:600;margin-bottom:10px;color:#e8e8f4;';
  sheet.appendChild(title);

  const chipsRow = document.createElement('div');
  chipsRow.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;min-height:10px;';
  const pickerRow = document.createElement('div');
  pickerRow.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;';

  const render = () => {
    chipsRow.replaceChildren();
    for (const t of have) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.textContent = `✕ ${t}`;
      chip.title = 'Remove this tag';
      chip.style.cssText = 'min-height:44px;min-width:44px;font-size:13px;background:#4a3a4a;' +
        'border:1px solid #7a5a7a;border-radius:8px;color:#f0d8f0;cursor:pointer;';
      chip.addEventListener('click', async () => {
        // No confirm (Alexander, 2026-12-11): removal is one tap.
        // Flow otherwise unchanged — DELETE, then re-render on success.
        try {
          await removeTag(path, t, bank);
          have.delete(t);
          render();
          if (onChanged) onChanged([...have]);
        } catch (err) { alert(`remove failed: ${err.message}`); }
      });
      chipsRow.appendChild(chip);
    }
    pickerRow.replaceChildren();
    for (const name of names) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = `+ ${name}`;
      b.disabled = have.has(name);
      b.style.cssText = 'min-height:44px;min-width:44px;font-size:13px;cursor:pointer;';
      b.addEventListener('click', async () => {
        try {
          await setTags(path, [...have, name], bank);
          have.add(name);
          render();
          if (onChanged) onChanged([...have]);
        } catch (err) { alert(`tag failed: ${err.message}`); }
      });
      pickerRow.appendChild(b);
    }
  };
  render();

  const closeBar = document.createElement('div');
  closeBar.style.cssText = 'display:flex;justify-content:flex-end;margin-top:12px;';
  const done = document.createElement('button');
  done.type = 'button';
  done.textContent = 'Done';
  done.className = 'ee-btn primary';
  done.style.cssText = 'min-height:44px;min-width:88px;';
  done.addEventListener('click', () => overlay.remove());
  closeBar.appendChild(done);

  sheet.append(chipsRow, pickerRow, closeBar);
  overlay.appendChild(sheet);
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.addEventListener('keydown', e => { if (e.key === 'Escape') overlay.remove(); });
  document.body.appendChild(overlay);
  return overlay;
}
