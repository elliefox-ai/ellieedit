// Find-similar from any image (2026-12-12): Gallery + Library
// viewer entry points onto the ONE shared overlay
// (similar-overlay.js) — Alexander browsing Gallery is the primary
// case; Dupe keeps its context-family Add-to.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (name) => readFileSync(
  new URL(`../../frontend/js/modules/${name}`, import.meta.url), 'utf8');
const gallery = read('gallery.js');
const library = read('library.js');
const overlay = read('similar-overlay.js');

const pinIn = (src, file) => (needle, label) => {
  test(label, () => assert.ok(src.includes(needle),
    `missing in ${file}: ${needle}`));
};
const gpin = pinIn(gallery, 'gallery.js');
const lpin = pinIn(library, 'library.js');
const opin = pinIn(overlay, 'similar-overlay.js');

test('gallery viewer: ◎ Similar action in the bar', () => {
  gpin('data-act="viewer-similar"', 'viewer button');
  gpin('◎ Similar</button>', 'button label');
  gpin("act('viewer-similar').addEventListener('click'",
    'click wiring');
});

test('gallery query: bank-relative path + bank id', () => {
  gpin('queryPath: relOf(item),', 'bank-relative query');
  gpin("bank: item.bank || 'primary',", 'bank id sent');
  gpin('mount: this.el.viewer,', 'overlay covers viewer');
});

test('gallery: shared overlay + CSS, no fork', () => {
  gpin("import { openSimilarOverlay, SIMILAR_CSS } from './similar-overlay.js';",
    'shared import');
  gpin('${SIMILAR_CSS}', 'shared CSS interpolated');
  test('no overlay body forked into gallery.js', () =>
    assert.ok(!gallery.includes("ov.id = 'ss-similar';")));
});

test('gallery state preserved: overlay owns Esc + keys', () => {
  gpin("if (this.el.viewer.querySelector('#ss-similar')) return;",
    'viewer keys inert behind overlay');
  opin("document.addEventListener('keydown', onKey, true);",
    'capture Esc handler');
  opin('e.stopPropagation();', 'Esc never reaches host viewer');
});

test('gallery mobile: viewer bar wraps, overlay scrolls', () => {
  gpin('.gal-viewer .bar { flex-wrap: wrap;', 'bar wraps ≤900px');
  gpin('.gal-viewer .ss-grid-cells { touch-action: pan-y; }',
    'overlay grid touch-scrolls');
});

test('library viewer: ◎ Similar, query-only final', () => {
  lpin('id="libv-similar"', 'viewer button');
  lpin('queryPath: `lib:${item.path}`,', 'lib cache-key query');
  lpin('includeQuery: false,', 'final never becomes a member');
  lpin("import { openSimilarOverlay, SIMILAR_CSS } from './similar-overlay.js';",
    'shared import');
  lpin("if (this.el.viewer.querySelector('#ss-similar')) return;",
    'viewer keys inert behind overlay');
  test('no overlay body forked into library.js', () =>
    assert.ok(!library.includes("ov.id = 'ss-similar';")));
});

test('overlay: no-context form-new is primary, include gated', () => {
  opin("newBtn.className = 'ee-btn' + (contextFid ? '' : ' primary');",
    'form-new primary without context family');
  opin("addBtn.style.display = contextFid ? '' : 'none';",
    'add-to only with context family');
  opin('includeBox.disabled = !includeQuery;',
    'include-query disabled for library query');
  opin('never \' +', 'library query-only note');
});
