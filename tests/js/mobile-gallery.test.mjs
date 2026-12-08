// Mobile Gallery fixes (2026-12-08) — string pins for the 900px rules.
// No browser in this VM, so these pin the source: every rule must live
// under @media (max-width: 900px), and the desktop-untouched shapes
// (.gal-ctl display:contents, toggle hidden) must sit OUTSIDE any query.
// Each test fails on clean master and passes on the branch.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const src = (rel) => readFileSync(join(root, rel), 'utf8');
// The mobile block of a file: everything from its first 900px query on.
const mobile = (rel) => {
  const s = src(rel);
  const i = s.indexOf('@media (max-width: 900px)');
  assert.ok(i >= 0, `${rel} has a 900px media query`);
  return s.slice(i);
};
// Everything before the first 900px query: the desktop (ungated) rules.
const desktop = (rel) => {
  const s = src(rel);
  return s.slice(0, s.indexOf('@media (max-width: 900px)'));
};

const gallery = src('js/modules/gallery.js');
const prov = src('js/modules/provenance.js');
const shell = src('js/shell.js');
const index = src('index.html');

test('finding 1a: provenance results collapse behind a toggle on mobile', () => {
  assert.match(prov, /className = 'restoggle'/);
  assert.match(prov, /matchMedia\('\(max-width: 900px\)'\)\.matches/);
  assert.match(prov, /classList\.add\('collapsed'\)/);
  assert.match(prov, /Show results/);
  assert.match(prov, /Hide results/);
  assert.match(mobile('js/modules/provenance.js'),
    /\.ee-provsearch\.collapsed \.results \{ display: none; \}/);
  // The toggle itself is mobile-only: hidden above 900px.
  assert.match(desktop('js/modules/provenance.js'),
    /\.ee-provsearch \.restoggle \{ display: none;/);
});

test('finding 1b: grid floor under 900px', () => {
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-grid \{ min-height: 40vh; \}/);
});

test('finding 2: header controls collapse behind a toggle on mobile', () => {
  assert.match(gallery, /data-act="toggle-controls"/);
  assert.match(gallery, /<div class="gal-ctl">/);
  assert.match(gallery, /classList\.toggle\('show-ctl'\)/);
  // Desktop-untouched: the wrapper is display:contents OUTSIDE any query,
  // and the toggle is hidden OUTSIDE any query.
  assert.match(desktop('js/modules/gallery.js'),
    /\.gal-ctl \{ display: contents; \}/);
  assert.match(desktop('js/modules/gallery.js'),
    /\[data-act="toggle-controls"\] \{ display: none; \}/);
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-header\.show-ctl \.gal-ctl \{ display: flex;/);
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-header h1 \.subtitle \{ display: none; \}/);
});

test('finding 3: breadcrumb single-line, swipeable, ellipsis under 900px', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-crumbs \{ flex-wrap: nowrap; overflow-x: auto;/);
  assert.match(m, /\.gal-crumbs \.crumb \{ flex-shrink: 0; max-width: 42vw;/);
  assert.match(m, /text-overflow: ellipsis; white-space: nowrap; \}/);
});

test('finding 4: 44px touch targets under 900px, 16px inputs', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-header select, \.gal-header \.ee-btn, \.gal-crumbs \.crumb,/);
  assert.match(m, /min-height: 44px; \}/);
  assert.match(m, /\.gal-header select \{ font-size: 16px; \}/);
  assert.match(mobile('index.html'), /\.tab \{ min-height: 44px; \}/);
  const p = mobile('js/modules/provenance.js');
  assert.match(p, /\.ee-provsearch input \{ min-height: 44px; font-size: 16px; \}/);
  assert.match(p, /\.ee-provsearch \.refreshbtn \{ min-height: 44px; \}/);
  // The delete-mode label is the single ungated exception: invisible on desktop.
  assert.match(gallery, /aria-label="Mark for deletion"/);
});

test('finding 5: tab-bar fade under 900px; active tab scrolls into view', () => {
  const m = mobile('index.html');
  assert.match(m, /mask-image: linear-gradient\(to right, #000 92%, transparent 100%\);/);
  assert.match(shell, /window\.matchMedia\('\(max-width: 900px\)'\)\.matches/);
  assert.match(shell, /scrollIntoView\(\{ block: 'nearest', inline: 'nearest' \}\)/);
});

test('finding 6: result rows clamp to two lines, bank badge hidden under 900px', () => {
  const p = mobile('js/modules/provenance.js');
  assert.match(p, /-webkit-line-clamp: 2;/);
  assert.match(p, /\.ee-provsearch \.row \.bank \{ display: none; \}/);
});

test('finding 9: safe-area insets under 900px', () => {
  const m = mobile('index.html');
  assert.match(m, /padding-top: calc\(6px \+ env\(safe-area-inset-top\)\);/);
  assert.match(m, /padding-bottom: calc\(3px \+ env\(safe-area-inset-bottom\)\);/);
});
