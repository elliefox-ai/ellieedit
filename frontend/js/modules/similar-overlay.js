// Find-similar overlay (2026-12-12) — ONE ranked nearest-neighbor
// surface shared by Dupe (rail ⋯ / grid tap-action / committed
// detail), Gallery viewer, and Library viewer. Alexander: "I can't
// find similar from just any old image. That's probably the more
// useful aspect, when I'm browsing gallery." Extracted from dupe.js
// verbatim in behavior; do not fork per-module copies.
//
// Nearest neighbors of one image across every fingerprinted image
// (Odds-barred included — his eye corrects mistakes), ranked by
// best-channel proximity with distance + state badges. Multi-select,
// then add to a context family (Dupe only) or form a new one;
// landing kept by default (his eye judged) or send to queue.
// Rejected/library results render for reference, unselectable, with
// the server's block reason as the tooltip. A Library image may be
// the QUERY but never a member: includeQuery=false there.
import { similarStateLabel, similarDistanceLabel } from './dupe-view.js';

const api = (p, opts) => fetch(`/api/dupe${p}`, opts).then(r => {
  if (!r.ok) return r.json().then(e => Promise.reject(new Error(e.detail || r.status)));
  return r.json();
});

// Only the server knows which results are jailed/missing (thumb=null
// there) — building thumb URLs client-side produced 400 console
// noise on bad members. (Same rule as dupe.js setImg.)
const setImg = (img, m) => {
  if (m && m.thumb) { img.src = m.thumb; }
  else { img.removeAttribute('src'); img.alt = 'unavailable';
         img.style.background = '#191926'; }
};

// Overlay CSS, interpolated into each host module's <style> so the
// surface renders identically in Dupe / Gallery / Library. ss-cell
// base lives here because the overlay's cells need it everywhere;
// Dupe's grid verdict tints stay in dupe.js on top of this base.
export const SIMILAR_CSS = `
      .ss-overlay { position:absolute; inset:0; z-index:40; background:#0c0c16;
                    display:flex; flex-direction:column; }
      .ss-similar-head { display:flex; gap:8px; align-items:center;
                   padding:6px 12px; border-bottom:1px solid #2a2a44;
                   flex-shrink:0; font-size:12px; color:#8a8aaa;
                   flex-wrap:wrap; }
      .ss-similar-head .ee-btn { min-height:40px; }
      .ss-grid-cells { flex:1; overflow:auto; padding:10px; display:grid;
                        grid-template-columns:repeat(auto-fill,minmax(120px,1fr));
                        gap:8px; align-content:start; }
      .ss-cell { background:#161628; border:2px solid #2a2a44; border-radius:8px;
                 overflow:hidden; cursor:pointer; position:relative; }
      .ss-cell img { width:100%; height:110px; object-fit:cover; background:#0f0f1a; display:block; }
      .ss-cell .nm { font-size:9px; color:#8a8aaa; padding:2px 4px; white-space:nowrap;
                     overflow:hidden; text-overflow:ellipsis; }
      /* Find-similar results (2026-12-12): ranked grid, distance +
         state badges, multi-select for manual linking */
      .ss-similar-bar { display:flex; gap:8px; align-items:center;
        flex-wrap:wrap; padding:8px 10px; border-top:1px solid #2a2a44; }
      .ss-similar-bar .note { font-size:11px; color:#8a8aaa; flex:1;
        min-width:160px; }
      .ss-similar-bar .ee-btn { min-height:44px; }
      .ss-similar-bar .seg { display:inline-flex; margin-left:6px;
        border:1px solid #2a2a44; border-radius:14px; overflow:hidden; }
      .ss-similar-bar .seg-btn { padding:3px 10px; font-size:12px;
        cursor:pointer; color:#8a8aaa; user-select:none;
        min-height:44px; display:inline-flex; align-items:center; }
      .ss-similar-bar .seg-btn.active { background:#2a2a44; color:#e8e8f4; }
      .ss-cell .sim-badge { display:block; font-size:10px;
        color:#b0b0d0; padding:1px 4px; overflow:hidden;
        text-overflow:ellipsis; white-space:nowrap; }
      .ss-cell .sim-badge.odds-barred { color:#b9a8e8; }
      .ss-cell .sim-badge.rejected { color:#e87a7a; }
      .ss-cell .sim-badge.library { color:#9fd0ae; }
      .ss-cell.sim-selected { border-color:#e8b84d;
        box-shadow:0 0 0 2px #e8b84d; }
      .ss-cell.sim-blocked { opacity:0.5; cursor:default; }
`;

// openSimilarOverlay({
//   mount,            // element the overlay covers (positioned ancestor)
//   name,             // query image display name
//   queryPath,        // path /similar resolves (stored form, or
//                     // bank-relative with bank=, or lib:<rel>)
//   bank,             // optional gallery bank id for a relative queryPath
//   contextFid,       // optional family to offer Add-to (Dupe only)
//   includeQuery,     // false when the query may not become a member
//                     // (Library finals: searchable, never linkable)
//   report,           // (msg, cls) status sink — dupe job() / toast()
//   onLinked,         // optional (response) after a successful link;
//                     // overlay already removed + summary reported
// }) -> Promise<boolean> opened
export async function openSimilarOverlay(opts) {
  const { mount, name, queryPath, bank = '', contextFid = '',
          includeQuery = true, report, onLinked } = opts;
  report(`finding similar to ${name}…`);
  let data;
  try {
    data = await api(
      `/similar?path=${encodeURIComponent(queryPath)}` +
      (bank ? `&bank=${encodeURIComponent(bank)}` : '') + `&limit=60`);
  } catch (e) { report(`find similar: ${e.message}`, 'err'); return false; }
  report('');
  // Stored member-path form of the query (dupe-relative inside the
  // dupe root, absolute elsewhere) — what include-query and the edge
  // anchor must carry so manual-link jails and bars it correctly,
  // whatever form the host module handed us.
  const queryStored = (data.query && data.query.stored_path) || queryPath;
  mount.querySelector('#ss-similar')?.remove();
  const ov = document.createElement('div');
  ov.className = 'ss-overlay';
  ov.id = 'ss-similar';
  const close = () => {
    document.removeEventListener('keydown', onKey, true);
    ov.remove();
  };
  // Esc closes the overlay only — capture + stopPropagation so the
  // host viewer underneath (Gallery/Library lightbox, Dupe takeover)
  // keeps its state: folder, scroll, and open image untouched.
  const onKey = (e) => {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.stopPropagation();
    close();
  };
  document.addEventListener('keydown', onKey, true);
  const top = document.createElement('div');
  top.className = 'ss-similar-head';
  const back = document.createElement('button');
  back.className = 'ee-btn';
  back.id = 'ss-similar-back';
  back.textContent = '‹ back';
  back.title = 'back (Esc)';
  back.addEventListener('click', close);
  const info = document.createElement('span');
  info.id = 'ss-similar-info';
  info.textContent = `◎ Similar to ${name} — ` +
    `${data.results.length} nearest of ` +
    `${data.coverage.indexed} fingerprinted`;
  top.append(back, info);
  const body = document.createElement('div');
  body.className = 'ss-grid-cells';
  body.id = 'ss-similar-body';
  const sel = new Set();
  const bar = document.createElement('div');
  bar.className = 'ss-similar-bar';
  bar.id = 'ss-similar-bar';
  const note = document.createElement('span');
  note.className = 'note';
  note.textContent = data.coverage.note +
    (data.coverage.unresolvable_cache_rows
      ? ` · ${data.coverage.unresolvable_cache_rows} cache rows ` +
        'have no resolvable path and are not searchable'
      : '') +
    (data.coverage.dropped_missing
      ? ` · ${data.coverage.dropped_missing} missing files skipped`
      : '') +
    (includeQuery ? ''
      : ' · this Library image can be searched from, but never ' +
        'linked into a family');
  const includeQ = document.createElement('label');
  includeQ.title = 'include the query image itself in a new family';
  const includeBox = document.createElement('input');
  includeBox.type = 'checkbox';
  includeBox.id = 'ss-similar-include-query';
  includeBox.checked = includeQuery;
  includeBox.disabled = !includeQuery;
  includeQ.append(includeBox,
    document.createTextNode(' include this image'));
  const landingSeg = document.createElement('span');
  landingSeg.className = 'seg';
  landingSeg.id = 'ss-similar-landing';
  landingSeg.title = 'landing state: Kept = resolved by your eye; ' +
    'Queue = unresolved, judge it in the normal flow';
  let landing = 'kept';
  for (const [val, label] of [['kept', 'Land kept'],
                              ['queue', 'Send to queue']]) {
    const b = document.createElement('span');
    b.className = 'seg-btn' + (val === landing ? ' active' : '');
    b.dataset.val = val;
    b.textContent = label;
    b.addEventListener('click', () => {
      landing = val;
      landingSeg.querySelectorAll('.seg-btn').forEach(x =>
        x.classList.toggle('active', x.dataset.val === landing));
    });
    landingSeg.appendChild(b);
  }
  const addBtn = document.createElement('button');
  addBtn.className = 'ee-btn primary';
  addBtn.id = 'ss-similar-add';
  addBtn.textContent = 'Add selected to this family';
  addBtn.style.display = contextFid ? '' : 'none';
  const newBtn = document.createElement('button');
  // No context family (Gallery/Library): forming a new family is
  // the primary act, so it carries the primary styling there.
  newBtn.className = 'ee-btn' + (contextFid ? '' : ' primary');
  newBtn.id = 'ss-similar-new';
  newBtn.textContent = 'Form new family from selection';
  const paintBar = () => {
    addBtn.disabled = !sel.size;
    addBtn.textContent =
      `Add selected (${sel.size}) to this family`;
    const n = sel.size + (includeBox.checked ? 1 : 0);
    newBtn.disabled = n < 2;
    newBtn.textContent =
      `Form new family from selection (${n})`;
  };
  includeBox.addEventListener('change', paintBar);
  const submitLink = async (familyId) => {
    const paths = familyId
      ? [...sel]
      : [...(includeBox.checked ? [queryStored] : []), ...sel];
    if (!paths.length) return;
    const noun = paths.length === 1 ? 'image' : 'images';
    if (!confirm(familyId
        ? `Add ${paths.length} ${noun} to this family?`
        : `Form a new family from ${paths.length} ${noun}?` +
          `\n\nLanding: ${landing === 'kept'
            ? 'kept (resolved by your eye)'
            : 'unresolved queue'}.`)) return;
    try {
      const d = await api('/manual-link', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths, family_id: familyId || '',
          anchor_path: queryStored, landing }),
      });
      close();
      report(`linked ${d.size} images into ${d.family_id}` +
        (d.released_odds.length
          ? ` · released Odds on ${d.released_odds.length}` : '') +
        (d.source_families.some(s => s.dissolved)
          ? ' · a source family dissolved' : ''), 'ok');
      if (onLinked) onLinked(d);
    } catch (e) { report(`manual link: ${e.message}`, 'err'); }
  };
  addBtn.addEventListener('click', () => submitLink(contextFid));
  newBtn.addEventListener('click', () => submitLink(''));
  bar.append(note, includeQ, landingSeg, addBtn, newBtn);
  for (const r of data.results) {
    const cell = document.createElement('div');
    cell.className = 'ss-cell' +
      (r.linkable ? '' : ' sim-blocked');
    cell.dataset.path = r.path;
    if (!r.linkable) cell.title = r.link_block_reason || '';
    const img = document.createElement('img');
    img.loading = 'lazy';
    setImg(img, r);
    const nm = document.createElement('div');
    nm.className = 'nm';
    nm.textContent = r.name;
    const dist = document.createElement('span');
    dist.className = 'sim-badge';
    dist.textContent = similarDistanceLabel(r);
    const state = document.createElement('span');
    state.className = `sim-badge ${r.state}`;
    state.textContent = similarStateLabel(r);
    cell.append(img, nm, dist, state);
    cell.addEventListener('click', () => {
      if (!r.linkable) {
        report(`cannot link ${r.name}: ${r.link_block_reason}`, 'err');
        return;
      }
      if (sel.has(r.path)) sel.delete(r.path);
      else sel.add(r.path);
      cell.classList.toggle('sim-selected', sel.has(r.path));
      paintBar();
    });
    body.appendChild(cell);
  }
  if (!data.results.length) {
    const empty = document.createElement('div');
    empty.className = 'note';
    empty.textContent = 'no fingerprinted neighbors found';
    body.appendChild(empty);
  }
  ov.append(top, body, bar);
  mount.appendChild(ov);
  paintBar();
  return true;
}
