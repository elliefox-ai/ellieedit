// Odds verdict (2026-12-10, Q key) — pure checks + string pins.
// "not a duplicate — excluded from this family": the fifth verdict gives
// false groupings their own verb. dupe.js is DOM-bound, so wiring is
// pinned as source strings; reviewAction/meldSaveCommitOwed are pure
// imports from dupe-view.js.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { reviewAction, meldSaveCommitOwed,
         REVIEW_KEYMAP, REVIEW_HINT_TEXT } from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const view = readFileSync(new URL('../../frontend/js/modules/dupe-view.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

// ── server contract (mirrored client-side) ──
test('reviewAction: q/Q both toggle odds (case-insensitive, 2026-12-10)', () => {
  assert.equal(reviewAction('Q'), 'odds-member');
  assert.equal(reviewAction('q'), 'odds-member');
});

test('odds zoom button: id, Q kbd, 44px, violet family styling, tools row', () => {
  pin("oddsBtn.id = 'ss-zoom-odds'", 'button id');
  pin("oddsBtn.dataset.kbd = 'Q'", 'Q keyboard binding');
  pin("oddsBtn.style.minHeight = '44px'", '44px height');
  pin("oddsBtn.className = 'ee-btn ss-odds'", 'own color family');
  pin("'◑ Odds'", 'idle label');
  pin("'◐ Not odds'", 'active label');
  pin('tools.append(pinBtn, pickBtn, rejBtn, deferBtn, oddsBtn, sourceBtn)', 'in tools row');
});

test('odds tap routes through setVerdict with toggle semantics', () => {
  pin("setVerdict(m.path, 'odds');", 'sets odds');
  const onclick = dupe.match(/oddsBtn\.onclick = \(\) => \{([\s\S]*?)\};/);
  assert.ok(onclick, 'oddsBtn.onclick exists');
  assert.match(onclick[1], /setVerdict\(m\.path, null\)/, 'second tap clears');
  assert.match(onclick[1], /else if \(!v\)/, 'only sets when unmarked');
});

test('Q key wired in zoom and spread, D untouched', () => {
  pin("zoom.querySelector('#ss-zoom-odds')?.click();", 'zoom Q handler');
  pin("setVerdict(ch.path, 'odds');", 'spread Q handler');
  pin("k === 'd') zoom.querySelector('#ss-zoom-defer')", 'zoom lowercase d');
  pin("k === 'q') zoom.querySelector('#ss-zoom-odds')", 'zoom lowercase q');
  pin("k === 'd') {                       // defer the champion", 'spread lowercase d');
  pin("k === 'q') {                       // odds the champion", 'spread lowercase q');
  pin("raw.length === 1 ? raw.toLowerCase() : raw", 'dispatch normalization');
  pin('if (isTypingTarget(e)) return;', 'typing guard intact');
  pin("'D'", 'D still present');
});

test('odds chip/dot paint via DRAFT_CLASSES + CSS classes', () => {
  pin("odds: 'odds'", 'DRAFT_CLASSES mapping');
  pin('.ss-dot.odds {', 'dot palette');
  pin('.vtag.odds {', 'review-row vtag');
  pin('.ss-cell.odds {', 'grid cell border');
});

test('legends surface Q wherever A/D/F appear', () => {
  assert.ok(REVIEW_KEYMAP.some(([k, v]) => k === 'q/Q' && v.includes('not a duplicate')),
    'review keymap');
  assert.ok(REVIEW_HINT_TEXT.includes('q/Q odds'), 'review hint text');
  pin("['q/Q', 'odds — not a duplicate'],", 'zoom legend');
  pin("['q/Q', 'odds the champion — not a duplicate'],", 'spread legend');
});

test('commit summary appends odds count when present', () => {
  pin("const odds = Object.values(handled).filter(v => v === 'odds').length;",
    'commit count');
  pin("(odds ? ` · ${odds} odds` : '');", 'summary suffix');
});

test('review mode: odds-member action handled', () => {
  pin("else if (act === 'odds-member') reviewMark('odds');", 'dispatch');
  pin("setVerdict(m.path, 'odds');", 'reviewMark sets odds');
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
