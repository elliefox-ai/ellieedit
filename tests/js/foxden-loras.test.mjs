// Task 5 add.6 — LoRA pin state: pin / suspend / restore / remove, strengths,
// filter-never-hides-pins, faithful Reuse restore. Run: node tests/js/foxden-loras.test.mjs
import assert from 'node:assert/strict';
import { createPins } from '../../frontend/js/modules/foxden-loras.js';

const all = ['a.safetensors', 'b.safetensors', 'style_x.safetensors'];
const p = createPins();

p.pin('a.safetensors', 0.8); p.pin('b.safetensors');
assert.deepEqual(p.payload(), [
  { name: 'a.safetensors', strength_model: 0.8 }, { name: 'b.safetensors', strength_model: 1 }]);

// suspend parks WITH its strength, removes it from the submitted payload
p.suspend('a.safetensors');
assert.deepEqual(p.payload(), [{ name: 'b.safetensors', strength_model: 1 }]);
assert.deepEqual(p.suspendedPayload(), [{ name: 'a.safetensors', strength_model: 0.8 }]);
// strength edits work while parked; restore brings the (edited) value back
p.setStrength('a.safetensors', 1.4);
p.restore('a.safetensors');
assert.equal(p.active.get('a.safetensors'), 1.4);
assert.equal(p.suspended.size, 0);

// filter narrows the pick list only; pins never filtered, never duplicated in it
p.suspend('b.safetensors');
assert.deepEqual(p.pickList(all, ''), ['style_x.safetensors']);          // a active, b parked
assert.deepEqual(p.pickList(all, 'STYLE'), ['style_x.safetensors']);
assert.deepEqual(p.pickList(all, 'zzz'), []);
assert.equal(p.payload().length, 1);                                      // pin survives any filter

// pinning a parked LoRA un-parks it (no dupes)
p.pin('b.safetensors', 0.3);
assert.equal(p.suspended.size, 0); assert.equal(p.active.get('b.safetensors'), 0.3);

// remove clears from either place
p.suspend('b.safetensors'); p.remove('b.safetensors'); p.remove('a.safetensors');
assert.equal(p.count(), 0); assert.equal(p.suspended.size, 0);

// strengths clamp to the slider range (±5 since the nonlinear slider, 2026-12-09)
p.pin('a.safetensors', 9); assert.equal(p.active.get('a.safetensors'), 5);
p.pin('a.safetensors', -9); assert.equal(p.active.get('a.safetensors'), -5);

// Reuse settings: faithful restore of pins + suspended; old entries have no tray
const q = createPins();
q.restoreFrom([{ name: 'a.safetensors', strength_model: 0.5 }],
              [{ name: 'b.safetensors', strength_model: 1.25 }]);
assert.deepEqual(q.payload(), [{ name: 'a.safetensors', strength_model: 0.5 }]);
assert.deepEqual(q.suspendedPayload(), [{ name: 'b.safetensors', strength_model: 1.25 }]);
q.restoreFrom([{ name: 'a.safetensors', strength_model: 1 }], undefined);
assert.equal(q.suspended.size, 0);
// a name in both lists resolves to active (never submitted AND parked)
q.restoreFrom([{ name: 'a.safetensors', strength_model: 1 }], [{ name: 'a.safetensors', strength_model: 0.1 }]);
assert.equal(q.suspended.size, 0);

// segregation renameAll: order + strength preserved, dupes collapse
const r = createPins();
r.pin('_Flux2Klein\\a.safetensors', 0.8);
r.pin('_Flux2Klein\\b.safetensors', 0.5);
r.suspend('_Flux2Klein\\b.safetensors');
r.pin('_Flux2Klein\\9B\\a.safetensors', 0.3);   // already at destination name
assert.equal(r.renameAll({
  '_Flux2Klein\\a.safetensors': '_Flux2Klein\\9B\\a.safetensors',
  '_Flux2Klein\\b.safetensors': '_Flux2Klein\\4B\\b.safetensors',
}), 2);
assert.deepEqual(r.payload(), [
  { name: '_Flux2Klein\\9B\\a.safetensors', strength_model: 0.8 }]);
assert.deepEqual(r.suspendedPayload(), [
  { name: '_Flux2Klein\\4B\\b.safetensors', strength_model: 0.5 }]);

console.log('foxden-loras: all pin-state contracts hold');
