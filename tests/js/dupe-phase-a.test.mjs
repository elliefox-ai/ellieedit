// Phase A containment (2026-12-11) — string pins. dupe.js is DOM-bound;
// the zoom stage must clip its pinch-scaled image, Load more must hide
// in detail, and the on-stage reset chip must exist above the image.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

test('stage clips the zoomed image to its box', () => {
  const stage = dupe.match(/\.ss-focus \{([^}]*)\}/);
  assert.ok(stage, '.ss-focus rule exists');
  assert.match(stage[1], /overflow:hidden/, 'stage clips');
});

test('stage images get a definite box (fresh-open fit at scale 1)', () => {
  pin('.ss-focus > img { width:100%; height:100%; min-width:0; min-height:0;',
    'definite-box img fit');
});

test('pinImg is centered by the same definite box (flip does not jump)', () => {
  pin("pinImg.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;",
    'pinImg definite box');
});

test('Load more hides while detail is open (inline display beaten)', () => {
  pin('.fam-list.open ~ .dupe-more { display:none !important; }',
    'load-more sibling rule');
});

test('nav/dots sit above the clipped image; verdicts no longer float on it', () => {
  assert.ok(!dupe.includes('.ss-focus-tools'), 'floating tools row retired (rail)');
  assert.match(dupe, /\.ss-nav \{[^}]*z-index:6;/, 'nav z-index');
  assert.match(dupe, /\.ss-focus \.dots \{[^}]*z-index:6;/, 'dots z-index');
});

test('on-stage reset chip: shown only while zoomed, wired to resetView', () => {
  pin("resetChip.id = 'ss-zoom-reset-chip'", 'chip id');
  pin("resetChip.style.display = viewScale > 1.001 ? '' : 'none';",
    'chip visibility follows scale');
  pin("resetChip.addEventListener('click', resetView);", 'chip resets');
  assert.match(dupe, /\.ss-zoom-reset-chip \{[^}]*z-index:7;/, 'chip above tools');
});

test('pan clamp uses rendered (letterboxed) image dims', () => {
  pin('const fit = Math.min(sw / vis.naturalWidth, sh / vis.naturalHeight);',
    'rendered-dims fit');
  pin('const mx = Math.max(0, (rw * viewScale - sw) / 2);', 'x clamp from rendered width');
  pin('const my = Math.max(0, (rh * viewScale - sh) / 2);', 'y clamp from rendered height');
});

test('zoom top-bar info truncates instead of wrapping controls away', () => {
  assert.match(dupe, /#ss-zoom-pos \{[^}]*text-overflow:ellipsis;/,
    'info ellipsis');
});
