// Studio edit batch 2026-12-17: Save All toggle under the save
// buttons; explainer text pared (warnings/status/non-obvious kept).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const studio = readFileSync(join(root, 'frontend/js/modules/studio.js'), 'utf8');

test('Save All: obvious toggle in rail actions (saves in header dropdown)', () => {
  // Header consolidation (2026-12-17): no rail save bar; the toggle
  // sits under Generate + the queue chips glance.
  assert.ok(!studio.includes('<div class="row st-savebar">'), 'no rail savebar');
  const panel = studio.indexOf('data-id="queue-savepanel"');
  const toggle = studio.indexOf('<label class="st-saveall-toggle"');
  assert.ok(panel > 0 && toggle > panel, 'toggle after queue panel host');
  assert.match(studio, /<input type="checkbox" data-id="save-all"> Save all outputs to Gallery/);
  assert.match(studio, /data-id="save-all-state">OFF</);
  assert.match(studio, /\.st-saveall-toggle:has\(input:checked\)/);
  // Only one save-all checkbox (moved, not duplicated).
  assert.equal(studio.match(/data-id="save-all"/g).length, 1);
});

test('explainer text removed (save panel + general audit)', () => {
  for (const gone of [
    'explicit save only — candidates die',
    'nothing auto-saves',
    'Default off. When on, finished outputs are copied',
    'Hover the line above for the full rolled prompt',
    "The mask uses this model's inpaint version",
    'Run from the button below',
    'Full names, full paths, big sliders',
    'The stack, oldest first',
    'Never automatic — make as many attempts',
  ]) assert.ok(!studio.includes(gone), `removed: ${gone}`);
});

test('non-obvious/status text kept', () => {
  for (const kept of [
    '&lt;1 uses the working image as the img2img input',
    'White = regenerate; everything else stays pixel-exact.',
    'hold 1s, drag ↕',
    'hold a row, drag ↔ to tune strength',
    'Viewing restores pixels only',
    'promotes a result to the next mask edit',
    'No working image yet.',
  ]) assert.ok(studio.includes(kept), `kept: ${kept}`);
});
