// Puppet handle hit-zone padding (2026-12-17).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { handleHitRadius, nearestHandle }
  from '../../frontend/js/modules/puppet-core.js';

test('hit radius: >=44 screen px, ~12px padding past visual', () => {
  // fitScale 1: visual 16px, padded target 44px -> radius 22 stage.
  assert.equal(handleHitRadius(1), 22);
  // fitScale 0.5: visual 8 screen px, floor 44 -> radius 44 stage.
  assert.equal(handleHitRadius(0.5), 44);
  assert.equal(handleHitRadius(0.5) * 0.5 * 2, 44);
  // fitScale 2: visual 32 + 24 padding = 56 screen -> radius 14 stage.
  assert.equal(handleHitRadius(2), 14);
  assert.equal(handleHitRadius(0), 22);   // degenerate scale guard
});

test('nearest handle wins where padding overlaps; outside misses', () => {
  const hp = { nw: { x: 0, y: 0 }, ne: { x: 30, y: 0 },
               se: { x: 30, y: 30 }, sw: { x: 0, y: 30 },
               rot: { x: 15, y: -28 } };
  // Small layer: point nearer ne than nw inside both pads.
  assert.equal(nearestHandle(hp, { x: 24, y: 2 }, 1), 'ne');
  assert.equal(nearestHandle(hp, { x: 4, y: 26 }, 1), 'sw');
  assert.equal(nearestHandle(hp, { x: 15, y: -20 }, 1), 'rot');
  // 23px from the nearest centre at scale 1: outside the pad.
  assert.equal(nearestHandle(hp, { x: -23, y: 0 }, 1), null);
  assert.equal(nearestHandle(hp, { x: 200, y: 200 }, 1), null);
  assert.equal(nearestHandle({}, { x: 0, y: 0 }, 1), null);
});
