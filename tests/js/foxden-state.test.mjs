// Task 5 add.2 — form-state normalization, lock-seed semantics, debounce.
// Run: node tests/js/foxden-state.test.mjs
import assert from 'node:assert/strict';
import { normalizeState, presetState, debounce, cleanName, nextSeed, sizeFor, SIZES } from '../../frontend/js/modules/foxden-state.js';
import * as stateModule from '../../frontend/js/modules/foxden-state.js';

const full = { workflow: 'klein', prompt: 'a fox', aspect: 'portrait', seed: 42,
  loras: [{ name: 'a', strength_model: 0.5 }], suspended_loras: [{ name: 'b', strength_model: 1.25 }],
  steps: 6, denoise: 0.6, input_image: 'in.png', model: '4b', edit: true };

// every field round-trips (incl. suspended tray + input image ref)
assert.deepEqual(normalizeState(full), full);
assert.deepEqual(normalizeState(JSON.parse(JSON.stringify(full))), full);

// garbage in -> safe defaults out (old/corrupt stored states never crash apply)
assert.deepEqual(normalizeState(null),
  { workflow: '', prompt: '', aspect: 'landscape', seed: null, loras: [], suspended_loras: [], denoise: 1 });
// denoise is ALWAYS present: defaults to 1, clamps to 0..1, survives presets
assert.equal(normalizeState({ denoise: '0.45' }).denoise, 0.45);
assert.equal(normalizeState({ denoise: 7 }).denoise, 1);
assert.equal(normalizeState({ denoise: 'junk' }).denoise, 1);
assert.equal(presetState({ ...full, denoise: 0.3 }, false).denoise, 0.3);

// model/mode round-trip (studio wishlist §6a); garbage is dropped, never crashes
assert.equal(normalizeState({ model: '4b', edit: true }).model, '4b');
assert.equal(normalizeState({ model: '4b', edit: true }).edit, true);
assert.ok(!('model' in normalizeState({ model: 4 })));
assert.ok(!('model' in normalizeState({ model: '' })));
assert.ok(!('edit' in normalizeState({ edit: 'yes' })));
assert.ok(!('model' in normalizeState({})) && !('edit' in normalizeState({})));
assert.equal(presetState({ ...full, model: '9b', edit: false }, true).model, '9b');
assert.equal(presetState({ ...full, model: '9b', edit: false }, true).edit, false);
const g = normalizeState({ aspect: 'diagonal', seed: 'abc', loras: [null, {}, { name: 'x', strength_model: 'z' }], steps: 'n/a' });
assert.equal(g.aspect, 'landscape'); assert.equal(g.seed, null);
assert.deepEqual(g.loras, [{ name: 'x', strength_model: 1 }]); assert.ok(!('steps' in g));

// square aspect + stepped sizes (issue #3): step 1 is the old default for
// every aspect, ratios are exact, out-of-range / unknown inputs clamp safely
assert.equal(normalizeState({ aspect: 'square' }).aspect, 'square');
assert.deepEqual(sizeFor('landscape', 1), [1024, 576]);
assert.deepEqual(sizeFor('portrait', 1), [576, 1024]);
assert.deepEqual(sizeFor('square', 1), [1024, 1024]);
assert.deepEqual(sizeFor('square', 0), [768, 768]);
assert.deepEqual(sizeFor('square', 3), [1536, 1536]);
assert.deepEqual(sizeFor('square', 99), [1536, 1536]);
assert.deepEqual(sizeFor('square', -1), [768, 768]);
assert.deepEqual(sizeFor('diagonal', 1), [1024, 576]);
// 4:3 / 3:4 (2026-11-27): exact ratio, 16-aligned, same long sides as the rest
assert.deepEqual(sizeFor('4:3', 1), [1024, 768]);
assert.deepEqual(sizeFor('3:4', 1), [768, 1024]);
for (const a of ['4:3', '3:4']) {
  SIZES[a].forEach(([w, h], i) => {
    assert.equal(w % 16, 0); assert.equal(h % 16, 0);
    assert.equal(Math.max(w, h), Math.max(...SIZES.square[i]));
  });
}
assert.equal(SIZES['4:3'][0][0] * 3, SIZES['4:3'][0][1] * 4);
assert.equal(normalizeState({ aspect: '4:3' }).aspect, '4:3');
assert.equal(normalizeState({ aspect: '3:4' }).aspect, '3:4');
assert.equal(normalizeState({ size_idx: 3 }).size_idx, 3);
assert.equal(normalizeState({ size_idx: 99 }).size_idx, 3);
assert.equal(normalizeState({ size_idx: 'junk' }).size_idx, undefined);
assert.ok(!('size_idx' in normalizeState({})));
for (const [aspect, list] of Object.entries(SIZES)) {
  assert.equal(list.length, 4, aspect);
  assert.ok(list.every(([w, h]) => Number.isInteger(w) && Number.isInteger(h) && w % 16 === 0 && h % 16 === 0), aspect);
}

// lock seed: saved only when ticked; otherwise random (null)
assert.equal(presetState(full, true).seed, 42);
assert.equal(presetState(full, false).seed, null);
assert.equal(presetState(full, false).prompt, 'a fox');          // nothing else dropped

// debounce: trailing, collapses bursts, flush is immediate and clears pending
const q = []; let id = 0; const timers = { set: (fn) => { q.push(fn); return ++id; }, clear: () => { q.length = 0; } };
let calls = 0; const d = debounce(() => { calls++; }, 800, timers);
d(); d(); d();
assert.equal(calls, 0); assert.equal(d.pending(), true); assert.equal(q.length, 1);
q[0](); assert.equal(calls, 1); assert.equal(d.pending(), false);
d(); d.flush(); assert.equal(calls, 2); assert.equal(d.pending(), false);

assert.equal(cleanName('  couch   fox  '), 'couch fox');
assert.equal(cleanName(null), '');
assert.equal(cleanName('x'.repeat(80)).length, 60);

// Second reference + Scale toggle (Klein 9B v2, 2026-12-03): optional
// pass-through. Kept when saved and valid, dropped when garbage, absent when
// never saved — old presets and `_last` need no migration, and the form's
// default (rescale) applies wherever it is absent.
const twoRef = { input_image2: 'ee_ref2_style.png', scale_mode: 'resize' };
const bare = { workflow: '', prompt: '', aspect: 'landscape', seed: null, loras: [], suspended_loras: [], denoise: 1 };
assert.deepEqual(normalizeState(twoRef), { ...bare, ...twoRef });
assert.deepEqual(normalizeState({ ...full, ...twoRef }), { ...full, ...twoRef });
assert.equal(normalizeState({ scale_mode: 'rescale' }).scale_mode, 'rescale');
for (const bad of ['Rescale', 'stretch', 'resize ', 1, true, null]) {
  assert.ok(!('scale_mode' in normalizeState({ scale_mode: bad })), `scale_mode ${String(bad)} dropped`);
}
for (const bad of ['', 7, {}, null, ['x.png']]) {
  assert.ok(!('input_image2' in normalizeState({ input_image2: bad })), `input_image2 ${JSON.stringify(bad)} dropped`);
}
// names pass through UNTOUCHED, exactly like input_image — whitespace
// included: the backend validates names (a blank one is a 400), the form
// state never edits them. Pinned so the two fields cannot drift apart.
assert.equal(normalizeState({ input_image2: ' a b.png ' }).input_image2, ' a b.png ');
assert.equal(normalizeState({ input_image: ' a b.png ' }).input_image, ' a b.png ');
assert.ok(!('scale_mode' in normalizeState({})) && !('input_image2' in normalizeState({})));
assert.ok(!('scale_mode' in normalizeState(null)));
// both ride a preset untouched
const preset = presetState({ ...full, ...twoRef }, true);
assert.equal(preset.input_image2, 'ee_ref2_style.png');
assert.equal(preset.scale_mode, 'resize');
// Reference order is selection order — there is no swap helper to export
assert.ok(!('exchangedRefs' in stateModule), 'no reference-swap helper in the state module');

console.log('foxden-state: all contracts hold');

// seed-roll for Generate (2026-10-26, fx-send-seed item 2): lock keeps the
// typed seed, unlocked rolls fresh every time, locked-but-empty rolls once.
const realRandom = Math.random;
Math.random = () => 0.5;
const half = Math.floor(0.5 * 2 ** 31);
assert.equal(nextSeed({ locked: false, current: 42 }), half);   // unlocked ignores the field
assert.equal(nextSeed({ locked: true, current: '' }), half);    // locked-but-empty rolls once
assert.equal(nextSeed({ locked: true, current: 'junk' }), half); // garbage never pins
Math.random = realRandom;
assert.equal(nextSeed({ locked: true, current: 42 }), 42);
assert.equal(nextSeed({ locked: true, current: '7' }), 7);       // string field value pins as int
// three unlocked rolls are three different seeds, all in dice range
let i = 0; const seq = [0.1, 0.5, 0.9];
Math.random = () => seq[i++ % seq.length];
const rolled = [nextSeed({ locked: false }), nextSeed({ locked: false }), nextSeed({ locked: false })];
assert.equal(new Set(rolled).size, 3);
assert.ok(rolled.every(x => Number.isInteger(x) && x >= 0 && x < 2 ** 31));
Math.random = realRandom;
console.log('PASS foxden-state (incl. nextSeed)');
