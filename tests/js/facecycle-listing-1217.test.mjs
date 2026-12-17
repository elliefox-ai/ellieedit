// FaceCycle info pill + listing-sync wiring (2026-12-17) — string pins.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const read = (rel) => readFileSync(join(root, rel), 'utf8');
const fc = read('frontend/js/modules/facecycle.js');
const gal = read('frontend/js/modules/gallery.js');
const lib = read('frontend/js/modules/library.js');

test('facecycle status pill docked in-flow, not over canvas', () => {
  const css = fc.slice(fc.indexOf('.fc-status {'), fc.indexOf('.fc-status.fc-dim'));
  assert.doesNotMatch(css, /position: absolute/);
  assert.doesNotMatch(css, /bottom: 64px/);
  assert.doesNotMatch(css, /pointer-events: none/);
  assert.match(css, /flex: 1/);
  // Pill lives in the Media row, after Base, below the canvas wrap.
  const canvas = fc.indexOf('data-id="canvas-container"');
  const pill = fc.indexOf('data-id="status-bar"');
  assert.ok(pill > canvas);
  assert.match(fc.slice(pill - 400, pill), /data-act="cycle-base"/);
});

test('gallery/library apply listing-sync in memory, dedupe on append', () => {
  assert.match(gal, /ellieedit:gallery-files-changed/);
  assert.match(gal, /applyGalleryFilesChanged\(detail = \{\}\)/);
  assert.match(gal, /if \(!this\.listingLoaded\) return;/);
  assert.match(gal, /knownKeys/);
  assert.match(lib, /applyLibraryFilesChanged/);
  assert.match(lib, /insertLibraryItems\(fetchPaths\)/);
  assert.match(lib, /this\.items\.some\(i => i\.path === item\.path\)\) continue;/);
});

test('save paths announce listing changes', () => {
  const studio = read('frontend/js/modules/studio.js');
  assert.match(studio, /announceGalleryFiles\(\{ updated:/);
  assert.match(studio, /announceGalleryFiles\(\{ added: \[\{ path: d\.new_path \}\]/);
  assert.match(studio, /announceLibraryFiles\(\{ added: \[\{ path: d\.final \}/);
  assert.match(studio, /announceGalleryFiles\(\{ added: \(j\.saved/);
  assert.match(fc, /announceGalleryFiles\(\{ added: \[\{ path: j\.saved_as/);
  assert.match(read('frontend/js/modules/filters.js'), /announceLibraryFiles/);
  assert.match(read('frontend/js/modules/image-clipboard.js'), /announceGalleryFiles/);
});
