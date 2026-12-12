// Odds verdict (2026-12-10, Q key) — pure checks + string pins.
// "not a duplicate — excluded from this family": the fifth verdict gives
// false groupings their own verb. dupe.js is DOM-bound, so wiring is
// pinned as source strings; gridTapVerdict/meldSaveCommitOwed are pure
// imports from dupe-view.js.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gridTapVerdict, meldSaveCommitOwed }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const view = readFileSync(new URL('../../frontend/js/modules/dupe-view.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

// ── server contract (mirrored client-side) ──
test('grid tap-action: odds toggles (2026-12-12 consolidation)', () => {
  assert.equal(gridTapVerdict(null, 'odds'), 'odds');
  assert.equal(gridTapVerdict('odds', 'odds'), null);
});

test('odds rail button: id, Q kbd, 44px, violet family styling, verdict rail', () => {
  pin("oddsBtn.id = 'ss-zoom-odds'", 'button id');
  pin("oddsBtn.dataset.kbd = 'Q'", 'Q keyboard binding');
  pin("oddsBtn.style.minHeight = '44px'", '44px height');
  pin("oddsBtn.className = 'ee-btn ss-odds'", 'own color family');
  pin("'◑ Odds'", 'idle label');
  pin("'◐ Not odds'", 'active label');
  pin('rail.append(railMeta, twinChip, pickBtn, rejBtn, oddsBtn, deferBtn,', 'in verdict rail');
});

test('odds tap routes through setVerdict with toggle semantics', () => {
  pin("setVerdict(m.path, 'odds');", 'sets odds');
  const onclick = dupe.match(/oddsBtn\.onclick = \(\) => \{([\s\S]*?)\};/);
  assert.ok(onclick, 'oddsBtn.onclick exists');
  assert.match(onclick[1], /setVerdict\(m\.path, null\)/, 'second tap clears');
  assert.match(onclick[1], /else if \(!v\)/, 'only sets when unmarked');
});

test('Q key wired in review, D untouched (spread retired 2026-12-12)', () => {
  pin("zoom.querySelector('#ss-zoom-odds')?.click();", 'review Q handler');
  pin("k === 'd') zoom.querySelector('#ss-zoom-defer')", 'review lowercase d');
  pin("k === 'q') zoom.querySelector('#ss-zoom-odds')", 'review lowercase q');
  pin("raw.length === 1 ? raw.toLowerCase() : raw", 'dispatch normalization');
  pin('if (isTypingTarget(e)) return;', 'typing guard intact');
  pin("'D'", 'D still present');
});

test('odds chip/dot paint via DRAFT_CLASSES + CSS classes', () => {
  pin("odds: 'odds'", 'DRAFT_CLASSES mapping');
  pin('.ss-dot.odds {', 'dot palette');
  pin('.ss-row .vtag.odds {', 'rows vtag');
  pin('.ss-cell.odds {', 'grid cell border');
});

test('legends surface Q wherever A/D/F appear', () => {
  pin("['Q', 'odds — never pair again'],", 'review legend');
  pin("['A / F / Q / D', 'keep / reject / odds / defer focused'],",
    'grid legend');
});

test('commit summary appends odds count when present', () => {
  pin("const odds = Object.values(handled).filter(v => v === 'odds').length;",
    'commit count');
  pin("(odds ? ` · ${odds} odds` : '');", 'summary suffix');
});

test('grid: Q odds on focused member handled', () => {
  pin("else if (k === 'q') gridMarkFocused('odds');", 'grid Q dispatch');
});

test('odds members are handled for commit gates (meldSaveCommitOwed)', () => {
  const f = { state: 'unresolved', members: [{ path: 'a.png' }, { path: 'b.png' }] };
  assert.equal(meldSaveCommitOwed({ ...f, verdicts: { 'a.png': 'kept', 'b.png': 'odds' } }),
    false, 'odds does not owe a commit');
  assert.equal(meldSaveCommitOwed({ ...f, verdicts: { 'a.png': 'odds', 'b.png': 'odds' } }),
    false, 'all-odds fully resolvable');
  assert.equal(meldSaveCommitOwed({ ...f, verdicts: { 'a.png': 'odds', 'b.png': 'rejected' } }),
    true, 'rejected still owes');
  assert.equal(meldSaveCommitOwed({ ...f, verdicts: { 'a.png': 'odds' } }),
    true, 'unmarked still owes');
});
