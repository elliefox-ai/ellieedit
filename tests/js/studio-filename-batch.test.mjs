// Studio batch 2026-12-18 item 5: current filename + resolution in
// ONE place — the header chip. Tab bar, queue header and Provenance
// panel duplicates removed. Source pins (no browser here).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const studio = readFileSync(join(root, 'js/modules/studio.js'), 'utf8');
const shell = readFileSync(join(root, 'js/shell.js'), 'utf8');
const wt = readFileSync(join(root, 'js/modules/work-tags.js'), 'utf8');

test('header chip: filename + resolution beside it, canvas-true', () => {
  assert.match(studio, /<b data-id="chip-name">—<\/b><span class="st-chipres" data-id="chip-res"><\/span>/);
  assert.match(studio, /function syncChipDisplay\(\)/);
  assert.match(studio, /previewed && previewed\.path/);
  assert.match(studio, /el\['chip-res'\]\.textContent = \(w && h\) \? `\$\{w\}×\$\{h\}` : '';/);
  assert.match(studio, /el\['img-b'\]\.addEventListener\('load', syncChipDisplay\);/);
  assert.ok(!studio.includes('chip-chain'), 'provenance chain left the chip');
});

test('duplicates removed: tab bar, queue header, provenance panel', () => {
  assert.match(shell, /chipLabel\.textContent = '📌 Working';/);
  assert.ok(!shell.includes('📌 ${d.name}'), 'tab chip carries no filename');
  assert.ok(!wt.includes('ctx.name || ctx.items[0].path}`'),
    'queue header carries no filename');
  assert.ok(!studio.includes("['Filename',"), 'no Filename row');
  assert.ok(!studio.includes("['Size', rec.width"), 'no Size row');
  assert.ok(!studio.includes('historyline'), 'session-history section retired');
  assert.match(studio, /isCur \? 'current' : esc\(nm\)/,
    'parent chain names ancestors only, current is the chip');
});
