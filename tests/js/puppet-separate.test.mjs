// Puppet Theater figure separation (2026-12-19): separate entry state,
// send-to routing, and the Gallery/Library/Studio entry surfaces.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { makeSeparateState, normalizeState, normalizeSeparation,
  SEPARATE_SINGLE_FIGURE_NOTE } from '../../frontend/js/modules/puppet-core.js';
import { routeSend, receiptText, PUPPET_AS } from '../../frontend/js/send-to.js';

const read = p => readFileSync(new URL('../../' + p, import.meta.url), 'utf8');

test('makeSeparateState: canvas=image, bg=original, figure identity-placed', () => {
  const s = makeSeparateState({ name: 'hero.png', width: 800, height: 600,
    originalAsset: 'source-a.png', cutoutAsset: 'cutout-b.png',
    engine: 'u2net', figureFraction: 0.42 });
  assert.equal(s.name, 'hero — separated');
  assert.deepEqual(s.canvas, { width: 800, height: 600,
    background: { type: 'image', asset: 'source-a.png' } });
  assert.equal(s.layers.length, 1);
  const fig = s.layers[0];
  assert.deepEqual([fig.x, fig.y, fig.w, fig.h, fig.rotation], [0, 0, 800, 600, 0]);
  assert.equal(fig.source, 'source-a.png');
  assert.equal(fig.asset, 'source-a.png');
  assert.equal(fig.cutout, 'cutout-b.png');
  assert.equal(fig.mask, null);
  assert.equal(s.rendermask, null);
  assert.deepEqual(s.separation, { figure_id: 'figure-1',
    original_background: 'source-a.png', engine: 'u2net', figure_fraction: 0.42 });
  assert.match(SEPARATE_SINGLE_FIGURE_NOTE, /ONE merged figure layer/);
});

test('normalizeSeparation: junk collapses, traversal stripped, fraction clamped', () => {
  assert.equal(normalizeSeparation(null), null);
  assert.equal(normalizeSeparation('junk'), null);
  assert.equal(normalizeState({}).separation, null);
  const s = normalizeSeparation({ figure_id: 'figure-1',
    original_background: '../evil.png', engine: 'u2net', figure_fraction: 7 });
  assert.equal(s.original_background, null);
  assert.equal(s.figure_fraction, 1);
});

test('send-to: puppet as=separate routes and receipts', () => {
  assert.ok(PUPPET_AS.includes('separate'));
  const r = routeSend({ target: 'puppet', as: 'separate',
    urls: ['/api/gallery/file?path=a.png'], names: ['a.png'], source: 'Gallery' });
  assert.equal(r.as, 'separate');
  assert.equal(r.events[0].type, 'ellieedit:puppet-receive');
  assert.equal(r.events[0].detail.as, 'separate');
  assert.equal(receiptText(1, 'Gallery', 'separate'), '→ separate figure from Gallery');
});

test('entry surfaces: Gallery, Library, Studio, and Puppet itself', () => {
  assert.match(read('frontend/js/modules/gallery.js'),
    /Puppet Theater — separate figure', target: 'puppet', as: 'separate'/);
  assert.match(read('frontend/js/modules/library.js'),
    /Puppet Theater — separate figure', target: 'puppet', as: 'separate'/);
  const studio = read('frontend/js/modules/studio.js');
  assert.match(studio, /data-id="separate-figure"/);
  assert.match(studio, /target: 'puppet', as: 'separate'/);
  const puppet = read('frontend/js/modules/puppet.js');
  assert.match(puppet, /data-id="sepgo"/);
  assert.match(puppet, /jsonPost\('\/separate'/);
  assert.match(puppet, /as === 'separate'/);
});

import { deriveHoleMaskGray, dilateMaskGray, maskFraction, holeWarning,
  clampHoleDilate, HOLE_DILATE_DEFAULT } from '../../frontend/js/modules/puppet-core.js';

test('deriveHoleMaskGray: dilated figure footprint, white = regenerate', () => {
  const w = 20, h = 20;
  const cut = new Uint8Array(w * h);            // white = figure block 8..11
  for (let y = 8; y < 12; y++) for (let x = 8; x < 12; x++) cut[y * w + x] = 255;
  const hole = deriveHoleMaskGray(cut, w, h, 2);
  assert.equal(hole[10 * w + 10], 255);         // footprint regenerates
  assert.equal(hole[6 * w + 6], 255);           // dilated by 2
  assert.equal(hole[5 * w + 5], 0);             // beyond dilation
  assert.equal(hole[0], 0);                     // background locked, NOT inverted
  const bare = deriveHoleMaskGray(cut, w, h, 0);
  assert.equal(bare[10 * w + 10], 255);
  assert.equal(bare[0], 0);
  assert.equal(clampHoleDilate(999), 64);
  assert.equal(clampHoleDilate('junk'), HOLE_DILATE_DEFAULT);
  assert.ok(Math.abs(maskFraction(hole) - 64 / 400) < 1e-9);
  assert.deepEqual([...dilateMaskGray(cut, w, h, 0)], [...cut]);
});

test('holeWarning: honest past half the frame, silent below', () => {
  assert.equal(holeWarning(0.2), null);
  assert.equal(holeWarning(null), null);
  assert.match(holeWarning(0.6), /large hole: ~60%/);
  assert.match(holeWarning(0.6), /generation, not inpainting/);
});

test('hole inpaint UI: offered not gate, prompt+denoise+dilate, restore kept', () => {
  const puppet = read('frontend/js/modules/puppet.js');
  assert.match(puppet, /data-id="holego"/);
  assert.match(puppet, /Offered, not a gate/);
  assert.match(puppet, /data-id="holeprompt"/);
  assert.match(puppet, /data-id="holedenoise"/);
  assert.match(puppet, /\/hole-inpaint/);
  assert.match(puppet, /pvMode = 'hole'/);
  assert.match(puppet, /Restore original background/);
});

import { erodeMaskGray, featherMaskGray, polishMaskGray, maskOverlayRgba }
  from '../../frontend/js/modules/puppet-core.js';

const block = (w, h, x0, x1, y0, y1, v = 255) => {
  const g = new Uint8Array(w * h);
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) g[y * w + x] = v;
  return g;
};

test('erodeMaskGray shaves the edge by exactly the radius', () => {
  const g = block(20, 20, 5, 14, 5, 14);
  const e = erodeMaskGray(g, 20, 20, 2);
  assert.equal(e[10 * 20 + 10], 255);           // interior survives
  assert.equal(e[7 * 20 + 7], 255);             // 5+2: new corner
  assert.equal(e[6 * 20 + 10], 0);              // shaved band
  assert.equal(e[5 * 20 + 5], 0);
  assert.deepEqual([...erodeMaskGray(g, 20, 20, 0)], [...g]);
  assert.equal(g[5 * 20 + 5], 255);             // input untouched
});

test('featherMaskGray softens the edge, keeps interior and far field', () => {
  const g = block(20, 20, 5, 14, 5, 14);
  const f = featherMaskGray(g, 20, 20, 2);
  assert.equal(f[10 * 20 + 10], 255);
  assert.equal(f[0], 0);
  const edge = f[10 * 20 + 5];                  // on the old boundary
  assert.ok(edge > 0 && edge < 255, `edge gray ${edge}`);
  assert.ok(f[10 * 20 + 4] < edge && f[10 * 20 + 6] > edge);  // gradient
  assert.deepEqual([...featherMaskGray(g, 20, 20, 0)], [...g]);
  // edge-replicated: a full mask stays full, borders included
  const full = new Uint8Array(100).fill(255);
  assert.deepEqual([...featherMaskGray(full, 10, 10, 3)], [...full]);
});

test('polishMaskGray erodes then feathers', () => {
  const g = block(20, 20, 5, 14, 5, 14);
  const p = polishMaskGray(g, 20, 20, { erode: 2, feather: 1 });
  assert.equal(p[10 * 20 + 10], 255);
  assert.equal(p[5 * 20 + 10], 0);              // fringe gone, not blurred in
  assert.ok(p[7 * 20 + 10] > 0 && p[7 * 20 + 10] <= 255);
  assert.deepEqual([...polishMaskGray(g, 20, 20, {})], [...g]);
});

test('maskOverlayRgba: red tint, alpha follows mask strength', () => {
  const rgba = maskOverlayRgba(new Uint8Array([0, 128, 255]));
  assert.deepEqual([...rgba.slice(0, 4)], [255, 32, 32, 0]);
  assert.equal(rgba[7], Math.round(128 * 0.55));
  assert.equal(rgba[11], Math.round(255 * 0.55));
});

test('mask polish UI: erode/feather controls + red overlay toggle', () => {
  const puppet = read('frontend/js/modules/puppet.js');
  assert.match(puppet, /data-id="polerode"/);
  assert.match(puppet, /data-id="polfeather"/);
  assert.match(puppet, /data-id="polgo"/);
  assert.match(puppet, /data-id="maskovtoggle"/);
  assert.match(puppet, /data-id="maskov"/);
  assert.match(puppet, /polishMaskGray\(gray, w, h, \{ erode, feather \}\)/);
  assert.match(read('frontend/js/modules/puppet.css'), /\.pt-maskov/);
});
