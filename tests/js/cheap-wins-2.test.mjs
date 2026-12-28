// Cheap wins 2 (2026-12-16) — Library provenance drawer pins.
// No browser in this VM; pin the source shapes. Each fails on the
// pre-batch master.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const src = (rel) => readFileSync(join(root, rel), 'utf8');
const library = src('js/modules/library.js');

test('library provenance search lives in a default-closed drawer', () => {
  assert.match(library, /<div class="lib-provdrawer" id="lib-provdrawer" hidden>/);
  assert.match(library, /\.lib-provdrawer\[hidden\] \{ display: none; \}/);
  // search mount is inside the drawer, not a bare inline band
  const drawerAt = library.indexOf('id="lib-provdrawer"');
  const searchAt = library.indexOf('id="lib-provsearch"');
  assert.ok(drawerAt >= 0 && searchAt > drawerAt);
});

test('library provenance toggle + count badge mirror Gallery', () => {
  assert.match(library, /id="lib-prov-toggle"/);
  assert.match(library, /🔎 Provenance search/);
  assert.match(library, /id="lib-prov-count" hidden/);
  assert.match(library, /this\.el\.provDrawer\.hidden = !open/);
  assert.match(library, /classList\.toggle\('toggled', open\)/);
});

const studio = src('js/modules/studio.js');

test('inspector numeric entry syncs panel on change', () => {
  assert.match(studio, /num\.addEventListener\('change', \(\) => \{ renderLoras\(\); renderLoraOverlay\(\); \}\)/);
});

test('inspector close re-renders tray both paths', () => {
  assert.match(studio, /const closeLoraOverlay = \(\) => \{ el\.loraoverlay\.classList\.remove\('open'\); renderLoras\(\); \}/);
  assert.match(studio, /el\.loraclose\.addEventListener\('click', closeLoraOverlay\)/);
  assert.match(studio, /if \(e\.target === el\.loraoverlay\) closeLoraOverlay\(\)/);
});

import { createPins, clampMultiplier, effectiveStrength, formatStrength }
  from '../../frontend/js/modules/foxden-loras.js';
import { normalizeState, presetState } from '../../frontend/js/modules/foxden-state.js';

test('multiplier math: halves, doubles, ratios preserved, listed untouched', () => {
  assert.equal(effectiveStrength(0.8, 0.5), 0.4);
  assert.equal(effectiveStrength(0.8, 2), 1.6);
  assert.equal(effectiveStrength(0.8, 1), 0.8);
  assert.equal(effectiveStrength(-0.6, 0.5), -0.3);
  const p = createPins();
  p.pin('a', 0.8); p.pin('b', 0.4); p.suspend('b');
  assert.deepEqual(p.payload(0.5), [{ name: 'a', strength_model: 0.4 }]);
  assert.deepEqual(p.payload(), [{ name: 'a', strength_model: 0.8 }]);
  assert.equal(p.active.get('a'), 0.8); // listed never rewritten
  // suspended payload stays listed (restore + multiplier must not double)
  assert.deepEqual(p.suspendedPayload(), [{ name: 'b', strength_model: 0.4 }]);
});

test('multiplier clamps: range 0..2 step .05, effective clamped to backend ±5', () => {
  assert.equal(clampMultiplier(3), 2);
  assert.equal(clampMultiplier(-1), 0);
  assert.equal(clampMultiplier('junk'), 1);
  assert.equal(clampMultiplier(0.53), 0.55);
  assert.equal(effectiveStrength(4, 2), 5);
  assert.equal(effectiveStrength(-4, 2), -5);
  assert.equal(effectiveStrength(0.8, 0), 0);
});

test('effective value shown when multiplier bites, plain otherwise', () => {
  assert.equal(formatStrength(0.8, 1), '×0.80');
  assert.equal(formatStrength(0.8, 0.5), '×0.80 → 0.40');
});

test('multiplier persists in preset/_last state, absent means 1', () => {
  const st = normalizeState({ loras: [], lora_multiplier: 0.5 });
  assert.equal(st.lora_multiplier, 0.5);
  assert.equal(presetState(st, false).lora_multiplier, 0.5);
  assert.equal(normalizeState({ loras: [] }).lora_multiplier, undefined);
  assert.equal(normalizeState({ lora_multiplier: 9 }).lora_multiplier, 2);
});

test('multiplier control wired: slider, numeric, reset, submit effective', () => {
  assert.match(studio, /data-id="loramult" min="0" max="2" step="0\.05"/);
  assert.match(studio, /data-id="loramultreset"/);
  assert.match(studio, /loras: pinsByVerb\.generate\.payload\(multByVerb\.generate\)/);
  assert.match(studio, /multByVerb\.generate !== 1 \? \{ lora_multiplier: multByVerb\.generate \}/);
  assert.match(studio, /setLoraMult\(st\.lora_multiplier \?\? 1, false, 'generate'\)/);
});

test('preset Save/Refresh/Delete are square icon buttons with titles', () => {
  assert.match(studio, /class="st-iconbtn" data-id="preset-save" title="Save preset/);
  assert.match(studio, /class="st-iconbtn" data-id="preset-refresh" title="Refresh presets/);
  assert.match(studio, /class="st-iconbtn" data-id="preset-del" title="Delete preset/);
  assert.match(studio, /\.st-iconbtn \{ flex: 0 0 44px; width: 44px; min-height: 44px;/);
  assert.match(studio, /el\['preset-refresh'\]\.addEventListener\('click', async \(\) => \{\s+await loadPresets\(\);/);
  assert.doesNotMatch(studio, /💾 Save preset<\/button>/);
});
