// Studio batch 2026-12-18 item 6: LoRAs + presets in Mask via the
// ONE shared component. Presets are per-verb namespaces on the same
// backend. (2026-12-27: the one shared LoRA stack became per-verb
// stacks with a link toggle — studio-link.test.mjs owns those pins.)
// Source pins (no browser here).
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
  assert.match(studio, /LoRA stacks are per-verb; 🔗 Link keeps Generate and Mask in sync/);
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
  assert.match(studio, /function applyMaskState\(st, opts = {}\)/);
  assert.match(studio, /if \(verb === 'mask'\) applyMaskState\(p\.state, \{ syncLink: true \}\); else applyState\(p\.state, \{ syncLink: true \}\);/);
});

test('mask run sends the mask stack; folder follows mask engine', () => {
  assert.match(studio, /loras: pinsByVerb\.mask\.payload\(multByVerb\.mask\),\s*\n\s*mask_b64: maskUrl,/);
  assert.match(studio, /verb === 'mask'\s*\n?\s*\? \(\(el\.mmodel/);
  assert.match(studio, /startsWith\('krea'\) \? '_Krea2' : '_Flux2Klein'/);
});
