// Studio Generate↔Mask link toggles (2026-12-27): per-verb LoRA
// stacks + prompts, link sync in BOTH directions on switch,
// off = isolation, toggle persistence, studio.js wiring pins.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createPins } from '../../frontend/js/modules/foxden-loras.js';
import { LINK_LORAS_KEY, LINK_PROMPT_KEY, loadLink, saveLink,
  copyPins, syncOnSwitch } from '../../frontend/js/modules/studio-link.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const studio = readFileSync(join(root, 'frontend/js/modules/studio.js'), 'utf8');

const mem = () => {
  const d = new Map();
  return { getItem: k => (d.has(k) ? d.get(k) : null),
           setItem: (k, v) => d.set(k, String(v)) };
};

function freshState(over = {}) {
  const gen = createPins(); gen.pin('a.safetensors', 0.8); gen.pin('b.safetensors', 1.2);
  gen.suspend('b.safetensors');
  const mask = createPins(); mask.pin('c.safetensors', 0.5);
  return { pins: { generate: gen, mask },
           mult: { generate: 1.5, mask: 0.5 },
           prompt: { generate: 'gen prompt', mask: 'mask prompt' },
           linkLoras: false, linkPrompt: false, ...over };
}

test('link off: switching syncs nothing, stacks/prompts isolated', () => {
  const st = freshState();
  assert.deepEqual(syncOnSwitch(st, 'generate', 'mask'),
    { loras: false, prompt: false });
  assert.deepEqual(st.pins.mask.payload(), [{ name: 'c.safetensors', strength_model: 0.5 }]);
  assert.equal(st.mult.mask, 0.5);
  assert.equal(st.prompt.mask, 'mask prompt');
  assert.deepEqual(syncOnSwitch(st, 'mask', 'generate'),
    { loras: false, prompt: false });
  assert.equal(st.prompt.generate, 'gen prompt');
});

test('link loras on: generate→mask copies pins, paused tray, multiplier', () => {
  const st = freshState({ linkLoras: true });
  assert.deepEqual(syncOnSwitch(st, 'generate', 'mask'),
    { loras: true, prompt: false });
  assert.deepEqual(st.pins.mask.payload(),
    [{ name: 'a.safetensors', strength_model: 0.8 }]);
  assert.deepEqual(st.pins.mask.suspendedPayload(),
    [{ name: 'b.safetensors', strength_model: 1.2 }]);
  assert.equal(st.mult.mask, 1.5);
  assert.equal(st.prompt.mask, 'mask prompt');   // prompt link still off
  // Source untouched, and the copy is independent afterwards.
  st.pins.mask.pin('d.safetensors', 1);
  assert.equal(st.pins.generate.active.has('d.safetensors'), false);
});

test('link loras on: mask→generate copies back (both directions)', () => {
  const st = freshState({ linkLoras: true });
  syncOnSwitch(st, 'generate', 'mask');
  st.pins.mask.setStrength('a.safetensors', 0.3);   // edit in Mask
  st.mult.mask = 2;
  syncOnSwitch(st, 'mask', 'generate');
  assert.deepEqual(st.pins.generate.payload(),
    [{ name: 'a.safetensors', strength_model: 0.3 }]);
  assert.deepEqual(st.pins.generate.suspendedPayload(),
    [{ name: 'b.safetensors', strength_model: 1.2 }]);
  assert.equal(st.mult.generate, 2);
});

test('link prompt on: syncs both directions, loras untouched', () => {
  const st = freshState({ linkPrompt: true });
  assert.deepEqual(syncOnSwitch(st, 'generate', 'mask'),
    { loras: false, prompt: true });
  assert.equal(st.prompt.mask, 'gen prompt');
  assert.deepEqual(st.pins.mask.payload(),
    [{ name: 'c.safetensors', strength_model: 0.5 }]);
  st.prompt.mask = 'edited in mask';
  syncOnSwitch(st, 'mask', 'generate');
  assert.equal(st.prompt.generate, 'edited in mask');
});

test('provenance / same-verb switches sync nothing', () => {
  const st = freshState({ linkLoras: true, linkPrompt: true });
  for (const [f, t] of [['generate', 'provenance'], ['provenance', 'mask'],
                        ['generate', 'generate'], ['mask', 'mask']]) {
    assert.deepEqual(syncOnSwitch(st, f, t), { loras: false, prompt: false }, `${f}->${t}`);
  }
  assert.equal(st.prompt.mask, 'mask prompt');
});

test('copyPins preserves order and listed strengths', () => {
  const src = createPins();
  src.pin('x', 0.1); src.pin('y', -0.4); src.pin('z', 2); src.suspend('y');
  const dst = createPins(); dst.pin('old', 1);
  copyPins(src, dst);
  assert.deepEqual(dst.payload(), [
    { name: 'x', strength_model: 0.1 }, { name: 'z', strength_model: 2 }]);
  assert.deepEqual(dst.suspendedPayload(), [{ name: 'y', strength_model: -0.4 }]);
});

test('toggle persistence: default off, round-trips per key', () => {
  const s = mem();
  assert.equal(loadLink(LINK_LORAS_KEY, s), false);
  assert.equal(loadLink(LINK_PROMPT_KEY, s), false);
  saveLink(LINK_LORAS_KEY, true, s);
  assert.equal(loadLink(LINK_LORAS_KEY, s), true);
  assert.equal(loadLink(LINK_PROMPT_KEY, s), false);   // independent
  saveLink(LINK_LORAS_KEY, false, s);
  assert.equal(loadLink(LINK_LORAS_KEY, s), false);
});

test('wiring: toggles beside LoRA + both prompt headers, default off', () => {
  assert.match(studio, /data-id="link-loras" aria-pressed="false"/);
  assert.match(studio, /data-id="link-prompt" aria-pressed="false"/);
  assert.match(studio, /data-id="link-prompt-mask" aria-pressed="false"/);
  assert.match(studio, /let linkLoras = loadLink\(LINK_LORAS_KEY\);/);
  assert.match(studio, /let linkPrompt = loadLink\(LINK_PROMPT_KEY\);/);
  // LoRA toggle lives in the LoRA head row.
  const head = studio.indexOf('st-lorahead');
  assert.ok(studio.indexOf('data-id="link-loras"', head) > head);
});

test('wiring: per-verb stacks, sync on switch + toggle-on, explicit payloads', () => {
  assert.match(studio, /const pinsByVerb = \{ generate: createPins\(\), mask: createPins\(\) \};/);
  assert.match(studio, /applyLinkSync\(lastLinkVerb, v\);/);
  assert.match(studio, /applyLinkSync\(verb, verb === 'mask' \? 'generate' : 'mask'\);/);
  assert.match(studio, /loras: pinsByVerb\.generate\.payload\(multByVerb\.generate\)/);
  assert.match(studio, /loras: pinsByVerb\.mask\.payload\(multByVerb\.mask\)/);
  // collectState/collectMaskState carry their own verb's stack.
  assert.match(studio, /loras: pinsByVerb\.mask\.payload\(\), suspended_loras: pinsByVerb\.mask\.suspendedPayload\(\)/);
  assert.match(studio, /loras: pinsByVerb\.generate\.payload\(\), suspended_loras: pinsByVerb\.generate\.suspendedPayload\(\)/);
  // Segregation rename hits both stacks.
  assert.match(studio, /pinsByVerb\.generate\.renameAll\(map\);\s*\n\s*pinsByVerb\.mask\.renameAll\(map\);/);
  // Pre-split restore seeds Mask from the formerly shared stack.
  assert.match(studio, /copyPins\(pinsByVerb\.generate, pinsByVerb\.mask\);/);
});
