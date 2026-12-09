// Studio LoRA slider nonlinear mapping (2026-12-09): piecewise-linear
// position↔value, ±5 range with the familiar ±2 range in 80% of travel.
// Run: node tests/js/lora-slider-map.test.mjs
import assert from 'node:assert/strict';
import { sliderPosToValue, valueToSliderPos } from '../../frontend/js/modules/lora-slider-map.js';

// Breakpoint exactness
assert.equal(sliderPosToValue(0), 0);
assert.equal(sliderPosToValue(0.8), 2);
assert.equal(sliderPosToValue(1), 5);
assert.equal(sliderPosToValue(-0.8), -2);
assert.equal(sliderPosToValue(-1), -5);
assert.equal(valueToSliderPos(0), 0);
assert.equal(valueToSliderPos(2), 0.8);
assert.equal(valueToSliderPos(5), 1);
assert.equal(valueToSliderPos(-2), -0.8);
assert.equal(valueToSliderPos(-5), -1);

// Inner region linear at 2.5 per unit position (familiar range keeps 80% of travel)
assert.equal(sliderPosToValue(0.4), 1);
assert.equal(sliderPosToValue(-0.4), -1);

// Symmetry
for (const p of [0.1, 0.5, 0.8, 0.9, 1]) {
  assert.equal(sliderPosToValue(p), -sliderPosToValue(-p));
}

// Monotonicity across the whole travel
let prev = -Infinity;
for (let i = 0; i <= 100; i++) {
  const v = sliderPosToValue(-1 + i / 50);
  assert.ok(v > prev, `monotonic at p=${-1 + i / 50}`);
  prev = v;
}

// Round-trip inverse: value → pos → value at representative points
for (const v of [0, 1, 2, 3.7, 5, -5, -1.35]) {
  const back = sliderPosToValue(valueToSliderPos(v));
  assert.ok(Math.abs(back - v) < 1e-9, `round-trip ${v}: got ${back}`);
}

// Round-trip inverse: pos → value → pos
for (const p of [0, 0.4, 0.8, 0.9133, 1, -1, -0.8]) {
  const back = valueToSliderPos(sliderPosToValue(p));
  assert.ok(Math.abs(back - p) < 1e-9, `round-trip pos ${p}: got ${back}`);
}

// Out-of-range inputs clamp, never explode
assert.equal(sliderPosToValue(7), 5);
assert.equal(sliderPosToValue(-7), -5);
assert.equal(valueToSliderPos(99), 1);
assert.equal(valueToSliderPos(-99), -1);
assert.equal(valueToSliderPos(NaN), 0);

console.log('PASS lora-slider-map: breakpoint exactness, symmetry, monotonicity, round-trips hold');
