// Auto-advance on full resolution + case-insensitive verdict keys
// (2026-12-10). dupe.js is DOM-bound, so wiring is pinned as source
// strings.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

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
pin("else if (k === 'c' || k === 'Enter')", 'Enter/C is the commit-and-advance key');

// Member-level zoom auto-advance survives the revert (A/F/Q step within zoom).
pin('if (fresh && autoAdvanceOn()) advance();', 'zoom member auto-advance intact');

// ── case-insensitive verdict keys, harmonized (2026-12-12) ──
// One vocabulary everywhere: A keep · F reject · Q odds · D defer
// member. Dispatch normalizes single letters, so both cases bind the
// same action; the review-mode d defer-all-and-commit trap is gone.
pin("const k = raw.length === 1 ? raw.toLowerCase() : raw;",
  'dispatch normalizes single letters');
pin("else if (k === 'd') gridMarkFocused('deferred');",
  'grid d/D both defer the member');
test('no defer-all-and-commit path remains', () => {
  assert.ok(!dupe.includes('reviewDeferSkip'));
  assert.ok(!dupe.includes('defer-skip'));
});
