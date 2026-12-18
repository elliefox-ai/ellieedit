// Studio batch 2026-12-18 item 6: LoRAs + presets in Mask via the
// ONE shared component. LoRA stack is SHARED between verbs (one pins
// tray, one multiplier); presets are per-verb namespaces on the same
// backend. Source pins (no browser here).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const studio = readFileSync(join(root, 'js/modules/studio.js'), 'utf8');

test('one shared preset+LoRA block, shown for Generate and Mask', () => {
  assert.equal(studio.split('data-id="loraui"').length - 1, 1, 'one LoRA tray');
  assert.equal(studio.split('data-id="preset-pick"').length - 1, 1, 'one preset picker');
  assert.match(studio, /data-id="shared-lp"/);
  assert.match(studio, /el\['shared-lp'\]\.hidden = v === 'provenance';/);
  assert.match(studio, /LoRA stack is shared between Generate and Mask/);
  // Mobile canvas: shared block is controls-menu material.
  assert.match(studio, /\.st-root\.st-mode-canvas \.st-sharedlp \{ display: none; \}/);
});

test('Mask presets are their own namespace on the same backend', () => {
  assert.match(studio, /const presetNamespace = \(\) => \(verb === 'mask' \? 'mask' : 'generate'\);/);
  assert.match(studio, /api\('\/presets\?namespace=' \+ ns\)/);
  assert.match(studio, /namespace: presetNamespace\(\)/);
  assert.match(studio, /'\/presets\/' \+ encodeURIComponent\(name\) \+ '\?namespace=' \+ presetNamespace\(\)/);
  assert.match(studio, /Mask presets/);
  assert.match(studio, /function collectMaskState\(\)/);
  assert.match(studio, /function applyMaskState\(st\)/);
  assert.match(studio, /if \(verb === 'mask'\) applyMaskState\(p\.state\); else applyState\(p\.state\);/);
});

test('mask run sends the shared stack; folder follows mask engine', () => {
  assert.match(studio, /loras: pins\.payload\(loraMult\),\s*\n\s*mask_b64: maskUrl,/);
  assert.match(studio, /verb === 'mask'\s*\n?\s*\? \(\(el\.mmodel/);
  assert.match(studio, /startsWith\('krea'\) \? '_Krea2' : '_Flux2Klein'/);
});
