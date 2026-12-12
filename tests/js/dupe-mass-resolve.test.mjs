// Mass-resolve mode (2026-12-11) — string pins. Listing-level bulk
// triage: select whole families on the overview, one confirmed submit
// as all Odd or Approve via POST /bulk-resolve.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

test('mode toggle on the listing chrome', () => {
  pin('id="dupe-mass-toggle"', 'toggle id');
  pin('☑ Mass resolve', 'toggle label');
  pin("el.massToggle.addEventListener('click', () => setMassMode(!massMode));",
    'toggle wiring');
  pin("el.massToggle.setAttribute('aria-pressed', massMode ? 'true' : 'false');",
    'aria-pressed sync');
});

test('action bar: count, Mark Odd, Approve, Clear, Exit', () => {
  pin('id="dupe-mass-bar"', 'bar id');
  pin('id="dupe-mass-count"', 'count id');
  pin('◑ Mark Odd', 'odds button');
  pin('✓ Approve', 'approve button');
  pin('Clear selection', 'clear button');
  pin('Exit mode', 'exit button');
  pin("el.massCount.textContent = `${massSel.size} selected`;", 'count text');
  pin('const dis = !massSel.size || massBusy;', 'disabled at zero/busy');
});

test('cards select in mode instead of opening; selection is unmistakable', () => {
  pin("if (massMode) { toggleMassCard(f, e); return; }", 'click routes to selection');
  pin('card.dataset.fid = f.id;', 'card carries family id');
  pin("check.className = 'fam-check';", 'check badge');
  assert.match(dupe, /\.fam-card\.mass-selected \{[^}]*box-shadow:0 0 0 2px #e8c37a;/,
    'selected outline');
  assert.match(dupe, /\.fam-card\.mass-selected \.fam-check \{ display:flex; \}/,
    'check badge shows when selected');
});

test('shift-click range select in visual order', () => {
  pin('if (e.shiftKey && massAnchor && massAnchor !== f.id) {', 'shift range');
  pin('groupByDate(shownItems).flatMap(g => g.items)', 'dates visual order');
});

test('all thumbnails on the card, honest +N beyond the preview cap', () => {
  pin('const extra = (f.size || 0) - (f.members || []).length;', 'extra count');
  pin('more.textContent = `+${extra} more`;', '+N more indicator');
  assert.match(dupe, /\.fam-list\.mass-mode \.fam-strip \{ flex-wrap:wrap; \}/,
    'strip wraps in mode');
});

test('guardrails: mass-resolve unresolved non-proposal only; select mode also runs in Committed (2026-12-12)', () => {
  pin("return filter !== 'resolved' && filter !== 'proposals';",
    'mode disabled in committed/proposals');
  pin("return massMode && f.state === 'unresolved' && !f.proposed_merge;",
    'card eligibility');
  pin('if (!selectFilterEligible()) massMode = false;', 'filter change exits mode');
});

test('submit confirms with a count, one bulk POST, stays in mode', () => {
  pin('`Mark ${ids.length} ${noun} Odd?`', 'odds confirm text');
  pin('`Approve ${ids.length} ${noun}?`', 'approve confirm text');
  pin('Odds = never pair again. Odds-ruled images never ', 'odds warning says never pair again');
  pin("const data = await api('/bulk-resolve', {", 'bulk endpoint');
  pin('body: JSON.stringify({ family_ids: ids, verdict }),', 'bulk body shape');
  pin('massSel = new Set(failed.map(x => x.id));',
    'failures stay selected');
  pin('listDirty = true;', 'listing refetches after submit');
});
