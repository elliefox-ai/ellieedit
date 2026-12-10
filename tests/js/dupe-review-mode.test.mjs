// Review mode (keyboard-first batch review, 2026-12-09) — pure checks.
// Pins the key bindings, hint strings, and focus stepping against the
// dupe-view helpers dupe.js consumes; dupe.js itself is DOM-bound.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { REVIEW_KEYMAP, REVIEW_HINT_TEXT, reviewAction, reviewStep,
         nextReviewFocus, reviewProgressText } from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const view = readFileSync(new URL('../../frontend/js/modules/dupe-view.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

const M = (n) => Array.from({ length: n }, (_, i) => ({ path: `m${i}.png` }));

test('reviewAction: g/b/u are keep/reject/unmark', () => {
  assert.equal(reviewAction('g'), 'keep');
  assert.equal(reviewAction('b'), 'reject');
  assert.equal(reviewAction('u'), 'unmark');
  assert.equal(reviewAction('G'), 'keep');
  assert.equal(reviewAction('B'), 'reject');
  assert.equal(reviewAction('U'), 'unmark');
});

test('reviewAction: j/k and arrows step, Enter and c commit, d defers', () => {
  assert.equal(reviewAction('j'), 'next');
  assert.equal(reviewAction('k'), 'prev');
  assert.equal(reviewAction('ArrowDown'), 'next');
  assert.equal(reviewAction('ArrowUp'), 'prev');
  assert.equal(reviewAction('Enter'), 'commit');
  assert.equal(reviewAction('c'), 'commit');
  assert.equal(reviewAction('d'), 'defer-skip');
});

test('reviewAction: unbound keys return null (q now odds, 2026-12-10)', () => {
  for (const k of ['x', 'Escape', 'Shift', ' ', '1']) {
    assert.equal(reviewAction(k), null, k);
  }
  assert.equal(reviewAction('q'), 'odds-member');   // case-insensitive q
});

test('reviewStep clamps at both ends, never wraps', () => {
  const m = M(4);
  assert.equal(reviewStep(m, 0, 1), 1);
  assert.equal(reviewStep(m, 3, 1), 3);
  assert.equal(reviewStep(m, 2, -1), 1);
  assert.equal(reviewStep(m, 0, -1), 0);
  assert.equal(reviewStep([], 0, 1), 0);
});

test('nextReviewFocus lands on the nearest unhandled below, wrapping once', () => {
  const m = M(5);
  assert.equal(nextReviewFocus(m, { 'm1.png': 'kept' }, 1), 2);
  assert.equal(nextReviewFocus(m, { 'm4.png': 'rejected' }, 4), 0);
  assert.equal(nextReviewFocus(m, { 'm0.png': 'kept', 'm1.png': 'kept' }, 1), 2);
  assert.equal(nextReviewFocus(m, { 'm0.png': 'kept' }, null), 1);
});

test('nextReviewFocus: all handled → stay clamped', () => {
  const m = M(2);
  const all = { 'm0.png': 'kept', 'm1.png': 'kept' };
  assert.equal(nextReviewFocus(m, all, 1), 1);
});

test('reviewProgressText shape: "12/57 resolved this session"', () => {
  assert.equal(reviewProgressText(12, 57), '12/57 resolved this session');
  assert.equal(reviewProgressText(0, 1), '0/1 resolved this session');
});

test('reviewAction: d is defer-skip, uppercase D defers the current member', () => {
  assert.equal(reviewAction('d'), 'defer-skip');
  assert.equal(reviewAction('D'), 'defer-member');
  assert.equal(reviewAction('x'), null);
});

test('keymap covers exactly the deliverable bindings', () => {
  const keys = REVIEW_KEYMAP.map(([k]) => k);
  for (const k of ['g', 'b', 'u', 'j/↓', 'k/↑', 'Enter/c', 'd', 'D', 'Esc']) {
    assert.ok(keys.includes(k), k);
  }
  assert.match(REVIEW_HINT_TEXT, /g keep/);
  assert.match(REVIEW_HINT_TEXT, /b reject/);
  assert.match(REVIEW_HINT_TEXT, /u unmark/);
  assert.match(REVIEW_HINT_TEXT, /D defer this member/);
});

// ── D-key defer additions (2026-12-10) — wiring pins in dupe.js ──────

test('reviewAction maps uppercase D to defer-member (lowercase d untouched)', () => {
  assert.ok(view.includes("case 'D': return 'defer-member';"), 'switch in dupe-view.js');
  assert.ok(!dupe.match(/case 'D': return 'defer-skip'/), 'old D→defer-skip removed');
});
pin("act === 'defer-member') reviewMark('defer');",
    'handleReviewKey routes defer-member through reviewMark');
pin("setVerdict(m.path, 'deferred');\n          reviewFocus = nextReviewFocus",
    'review defer sets deferred and advances like unmark');
pin("k === 'd') zoom.querySelector('#ss-zoom-defer')?.click();",
    'zoom defer clicks the existing defer button (case-insensitive d, 2026-12-10)');
pin("if (v === 'deferred') setVerdict(ch.path, null);",
    'spread D toggles the champion defer off');
pin("else if (!v) setVerdict(ch.path, 'deferred');",
    'spread D defers only an unhandled champion');
pin("['D', 'defer this member'],", 'zoom legend lists D');
pin("['D', 'defer the champion'],", 'spread legend lists D');
pin("deferBtn.dataset.kbd = 'D';", 'zoom defer button carries data-kbd=D');

test('existing bindings untouched: review d/u semantics and zoom letter keys', () => {
  assert.match(dupe, /k === 'c' \|\| k === 'C' \|\| k === 'Enter'/, 'zoom commit');
  assert.ok(dupe.includes("k === 'a' || k === 'A'"), 'zoom pick');
  assert.ok(dupe.includes("k === 'f' || k === 'F'"), 'zoom reject');
  assert.ok(dupe.includes("k === 'p' || k === 'P'"), 'zoom pin');
  assert.ok(dupe.includes("k === 'r' || k === 'R'"), 'zoom reset / review toggle');
  assert.ok(dupe.includes("if (isTypingTarget(e)) return"), 'typing guard intact');
  assert.equal(reviewAction('u'), 'unmark', 'u stays unmark-or-defer');
});

// ── string pins on dupe.js wiring ──
pin("reviewAction(k)", 'dupe.js routes review keys through reviewAction');
pin("if (reviewMode) { handleReviewKey(e); return; }",
    'review mode intercepts the key handler first');
pin("k === 'r' || k === 'R') { toggleReviewMode();",
    'r toggles review mode at the spread level');
pin("setVerdict(m.path, 'kept')", 'g maps to the kept verdict');
pin("setVerdict(m.path, 'rejected')", 'b maps to the rejected verdict');
pin("setVerdict(m.path, 'deferred')", 'u on unmarked maps to deferred');
pin("reviewDeferSkip", 'd defer-rest-and-skip path exists');
pin("sessionResolved++", 'commit path increments the session counter');
pin("sessionSeen.add(f.id)", 'opened families join the seen set');
pin("reviewProgressText(sessionResolved, sessionSeen.size)",
    'progress line reads the session counters');
pin("matchMedia('(hover: hover) and (pointer: fine)')",
    'hint/button gated on fine pointer (keyboard device), not a bare render');
pin("commitAndNext();", 'commit reuses the existing commit-and-advance path');
assert.match(view, /\['Esc', 'exit review mode'\]/, 'keymap pins Esc to exit review mode');
