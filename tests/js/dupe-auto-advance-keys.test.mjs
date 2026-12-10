// Auto-advance on full resolution + case-insensitive verdict keys
// (2026-12-10). dupe.js is DOM-bound, so wiring is pinned as source
// strings; reviewAction is a pure import from dupe-view.js.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { reviewAction } from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

// ── auto-advance on full resolution ──
pin('function familyFullyHandled()', 'fully-handled predicate exists');
pin('current.members.every(m => draft.verdicts[m.path])',
  'ALL members must have a verdict (incl. odds) — partial never advances');
pin('function maybeAutoAdvance()', 'auto-advance helper exists');
pin('if (committed || !familyFullyHandled()) return;',
  'already-committed and partial families never advance');
pin('commitAndNext();', 'reuses commitAndNext (commitFamily + flash + advance)');

// setVerdict choke point: mark (not unmark) triggers the check.
const sv = dupe.match(/function setVerdict\(path, verdict\) \{([\s\S]*?)\n    \}/);
assert.ok(sv, 'setVerdict body found');
test('setVerdict fires maybeAutoAdvance only on a truthy mark', () => {
  assert.match(sv[1], /if \(verdict\) maybeAutoAdvance\(\);/,
    'unmarks (verdict null) never trigger');
});

// Same commit path as Commit & next: commitFamily inside commitAndNext,
// so odds exclusions + send-pending for rejects fire naturally.
pin('const ok = await commitFamily();', 'commitAndNext goes through commitFamily');
pin("'✓ committed — family cleared'", 'same commit-advance flash');

// ── case-insensitive verdict keys ──
test('reviewAction: a/d/q/f verdict keys case coverage', () => {
  // review-mode verdict keys: g/b/u keep/reject/unmark already both-case;
  // q/Q odds now both-case; d (defer-skip) and D (defer-member) stay
  // DISTINCT actions — both cases bind a defer action, semantics unchanged.
  assert.equal(reviewAction('d'), 'defer-skip');
  assert.equal(reviewAction('D'), 'defer-member');
  assert.equal(reviewAction('q'), 'odds-member');
  assert.equal(reviewAction('Q'), 'odds-member');
});

test('review dispatch keeps the RAW key (d/D distinction preserved)', () => {
  assert.match(dupe, /const k = e\.key;\s+\/\/ raw: d vs D stay DISTINCT/,
    'handleReviewKey uses e.key');
  assert.match(dupe, /if \(reviewMode\) \{ handleReviewKey\(e\); return; \}/,
    'review gets the event, not the normalized key');
});
