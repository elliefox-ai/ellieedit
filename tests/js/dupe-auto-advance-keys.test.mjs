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

// ── family-level auto-commit REVERTED (2026-12-10, Alexander) ──
// A mark completing the family must NOT commit it — Enter/C (commit-and-
// advance) stays the deliberate gate so there's a moment to correct
// anything before finalizing. Pins below keep the revert honest.
test('setVerdict never triggers a family-level commit', () => {
  const sv = dupe.match(/function setVerdict\(path, verdict\) \{([\s\S]*?)\n    \}/);
  assert.ok(sv, 'setVerdict body found');
  assert.doesNotMatch(sv[1], /maybeAutoAdvance|commitAndNext/,
    'no commit/advance from the verdict choke point');
});
pin('function commitAndNext(', 'commit-and-advance helper exists (the only family gate)');
pin("if (k === 'c' || k === 'C' || k === 'Enter')", 'Enter/C is the commit-and-advance key');

// Member-level zoom auto-advance survives the revert (A/F/Q step within zoom).
pin('if (fresh && autoAdvanceOn()) advance();', 'zoom member auto-advance intact');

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
