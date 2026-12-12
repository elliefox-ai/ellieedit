// Grid/Rows mass-mark (2026-12-12 redesign) — survey + sift + review
// mode consolidated into one surface with harmonized keys A/F/Q/D.
// Pure helpers from dupe-view.js + wiring pins (dupe.js is DOM-bound).
// (Replaces dupe-review-mode.test.mjs: g/b/u and the d defer-all-and-
// commit trap are retired.)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { gridStep, nextGridFocus, sessionProgressText, gridTapVerdict }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const view = readFileSync(new URL('../../frontend/js/modules/dupe-view.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};
const absent = (needle, label) => {
  test(label, () => assert.ok(!dupe.includes(needle),
    `should be retired from dupe.js: ${needle}`));
};

const M = (n) => Array.from({ length: n }, (_, i) => ({ path: `m${i}.png` }));

test('gridTapVerdict: tap applies, tap again clears, different replaces', () => {
  assert.equal(gridTapVerdict(null, 'odds'), 'odds');
  assert.equal(gridTapVerdict('odds', 'odds'), null);
  assert.equal(gridTapVerdict('kept', 'odds'), 'odds');
  assert.equal(gridTapVerdict('rejected', 'kept'), 'kept');
  assert.equal(gridTapVerdict(null, 'inspect'), null);
  assert.equal(gridTapVerdict(null, 'meld'), null);
});

test('gridStep clamps at both ends, never wraps', () => {
  const m = M(4);
  assert.equal(gridStep(m, 0, 1), 1);
  assert.equal(gridStep(m, 3, 1), 3);
  assert.equal(gridStep(m, 2, -1), 1);
  assert.equal(gridStep(m, 0, -1), 0);
  assert.equal(gridStep(m, 1, 2), 3);
  assert.equal(gridStep([], 0, 1), 0);
});

test('nextGridFocus lands on the nearest unhandled below, wrapping once', () => {
  const m = M(5);
  assert.equal(nextGridFocus(m, { 'm1.png': 'kept' }, 1), 2);
  assert.equal(nextGridFocus(m, { 'm4.png': 'rejected' }, 4), 0);
  assert.equal(nextGridFocus(m, { 'm0.png': 'kept', 'm1.png': 'kept' }, 1), 2);
  assert.equal(nextGridFocus(m, { 'm0.png': 'kept' }, null), 1);
});

test('nextGridFocus: all handled → stay clamped', () => {
  const m = M(2);
  const all = { 'm0.png': 'kept', 'm1.png': 'kept' };
  assert.equal(nextGridFocus(m, all, 1), 1);
});

test('sessionProgressText shape: "12/57 resolved this session"', () => {
  assert.equal(sessionProgressText(12, 57), '12/57 resolved this session');
  assert.equal(sessionProgressText(0, 1), '0/1 resolved this session');
});

// ── retired surfaces/vocabulary ──
absent('function openSurvey', 'survey surface deleted');
absent('function openSift', 'sift surface deleted');
absent('function renderReviewMode', 'review-mode surface deleted');
absent('reviewDeferSkip', 'd defer-all-and-commit trap deleted');
absent('handleReviewKey', 'review key handler deleted');
test('dupe-view review keymap/action retired', () => {
  assert.ok(!view.includes('REVIEW_KEYMAP'));
  assert.ok(!view.includes('reviewAction'));
  assert.ok(!view.includes('defer-skip'));
});

// ── grid surface wiring ──
pin("ov.id = 'ss-grid';", 'grid overlay');
pin("gridBtn.id = 'ss-zoom-grid';", 'rail Grid toggle');
pin("['odds', '◑ Odds', 'tap toggles Odds — never pair again: barred from future scans (Q)']",
  'Odds tap-action mode');
pin("['meld', '⑂ Meld', 'multi-select 1–8 to blend in FaceCycle']",
  'meld-select mode in grid');
pin('densitySeg', 'Grid/Rows density toggle');
pin("body.className = gridDensity === 'rows' ? 'ss-grid-rows' : 'ss-grid-cells';",
  'rows density renders rows');
pin("'row-verdicts'", 'per-row verdict buttons (touchable rows)');
pin("sweep.textContent = 'Reject the rest';", 'sift sweep survives in grid footer');
pin('meldGo.textContent = `Meld these (${meldSel.size})`;',
  'meld handoff bar in grid');
pin('.ss-cell.dimmed img', 'rejected stay visible dimmed');
pin('if (e && e.shiftKey && gridAnchor !== null && gridAnchor !== i)',
  'shift-click range apply');

// ── harmonized keys ──
pin("if (k === 'a') gridMarkFocused('kept');", 'grid A keep');
pin("else if (k === 'f') gridMarkFocused('rejected');", 'grid F reject');
pin("else if (k === 'q') gridMarkFocused('odds');", 'grid Q odds');
pin("else if (k === 'd') gridMarkFocused('deferred');",
  'grid D defers the member only');
pin("else if (k === 'g' || k === 's') zoom.querySelector('#ss-zoom-grid')?.click();",
  'review G opens grid');
pin("k === 'd') zoom.querySelector('#ss-zoom-defer')?.click();",
  'review D defer (case-insensitive)');
pin("['D', 'defer this member'],", 'review legend lists D');
pin("deferBtn.dataset.kbd = 'D';", 'rail defer button carries data-kbd=D');
pin("['A / F / Q / D', 'keep / reject / odds / defer focused'],",
  'grid legend harmonized');
pin('sessionResolved++', 'commit path increments the session counter');
pin('sessionSeen.add(f.id)', 'opened families join the seen set');
pin('sessionProgressText(sessionResolved, sessionSeen.size)',
  'progress line reads the session counters');
pin('@media (hover:none), (pointer:coarse)',
  'keyboard affordances hidden on coarse pointers (CSS gate)');
pin('commitAndNext();', 'commit reuses the existing commit-and-advance path');

import { clampZoomScale, wheelZoomScale, zoomToward, doubleTapZoomScale }
  from '../../frontend/js/modules/dupe-view.js';

test('zoom math: clamp, wheel direction, toward-point, double-tap', () => {
  assert.equal(clampZoomScale(0.5), 1);
  assert.equal(clampZoomScale(9), 3);
  assert.equal(clampZoomScale(NaN), 1);
  assert.ok(wheelZoomScale(1, -100) > 1, 'scroll up zooms in');
  assert.ok(wheelZoomScale(2, 100) < 2, 'scroll down zooms out');
  assert.equal(wheelZoomScale(3, -10000), 3);
  // point under cursor stays put: u=(p-t)/s invariant
  const z = zoomToward(10, -5, 1, 2, 100, 50);
  assert.equal(z.scale, 2);
  assert.equal((100 - z.tx) / z.scale, (100 - 10) / 1);
  assert.equal((50 - z.ty) / z.scale, (50 - -5) / 1);
  assert.deepEqual(zoomToward(30, 30, 2, 1, 100, 50),
    { tx: 0, ty: 0, scale: 1 }, 'zoom to fit recenters');
  assert.equal(doubleTapZoomScale(1), 2);
  assert.equal(doubleTapZoomScale(2), 1);
  assert.equal(doubleTapZoomScale(1.5), 1);
});
