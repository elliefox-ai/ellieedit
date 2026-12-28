// Gallery filename visibility (2026-12-27): the viewer bar's
// filename had flex:1 with no floor and the action buttons squeezed
// it to zero. Pins: guaranteed fname share + bar wrap + truncation
// with full-path tooltip, grid cell name tooltip, selection bar
// naming the latest pick. Source pins (no browser in VM).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const gallery = readFileSync(join(root, 'frontend/js/modules/gallery.js'), 'utf8');

test('viewer bar wraps; filename holds a glanceable floor width', () => {
  assert.match(gallery, /\.gal-viewer \.bar \{[^}]*flex-wrap: wrap;/);
  assert.match(gallery,
    /\.gal-viewer \.bar \.fname \{[^}]*flex: 1 1 240px; min-width: min\(240px, 70vw\);/);
  assert.match(gallery,
    /\.gal-viewer \.bar \.fname \{[^}]*text-overflow: ellipsis; white-space: nowrap;/);
  // The old crushable rule is gone.
  assert.doesNotMatch(gallery, /\.gal-viewer \.bar \.fname \{ color: #b0b0d0; font-size: 12px; flex: 1;/);
});

test('viewer filename: name first, full path in the tooltip', () => {
  assert.match(gallery, /this\.el\.viewerName\.textContent = `\$\{item\.name\} · \$\{meta\}`;/);
  assert.match(gallery, /this\.el\.viewerName\.title = `\$\{relOf\(item\)\} · \$\{meta\}`;/);
});

test('grid cell name carries its full label as tooltip', () => {
  assert.match(gallery, /name\.title = name\.textContent;/);
  assert.match(gallery, /\.gal-cell \.name \{[^}]*font-size: 10px;/);
});

test('selection bar names the latest pick, title lists all paths', () => {
  assert.match(gallery, /`1 selected · \$\{selItems\[0\]\.name\}`/);
  assert.match(gallery, /`\$\{n\} selected · \$\{selItems\[selItems\.length - 1\]\.name\}`/);
  assert.match(gallery, /this\.el\.selMsg\.title = selItems\.map\(i => relOf\(i\)\)\.join\('\\n'\);/);
  assert.match(gallery, /\.gal-bar \.msg \{[^}]*text-overflow: ellipsis;/);
});
