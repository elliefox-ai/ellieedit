// Cheap-wins batch (2026-12-11) — string pins for frontend fixes that
// have no pure-function surface. No browser in this VM, so these pin
// the code shape; live behavior is Alexander's check after deploy.
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');

test('backgroundRefresh defines q before using it (was undefined: refetch never ran)', () => {
  // 2026-12-11 tier/judgeable: URL building moved into familiesUrl,
  // which defines q (with tier + judgeable scope) before interpolating.
  const fn = dupe.slice(dupe.indexOf('function familiesUrl'));
  const body = fn.slice(0, fn.indexOf('\n    function cacheScope'));
  assert.match(body, /const q = listQuery\(filter, \{ tier: tierFilter, judgeable: massMode \}\);/);
  assert.ok(body.indexOf('const q = listQuery(') <
            body.indexOf('${q.state}'), 'q defined before use');
  const bg = dupe.slice(dupe.indexOf('async function backgroundRefresh'));
  const bgBody = bg.slice(0, bg.indexOf('\n    async function renderList'));
  assert.match(bgBody, /api\(familiesUrl\(''\)\)/);
  // race guards stay: stale-seq drop + freshness-key check + detail guard
  assert.match(bgBody, /if \(seq !== viewSeq\) return;/);
  assert.match(bgBody, /freshKey === listKey\) return;/);
  assert.match(bgBody, /!current && !detailPending/);
});

const workTags = readFileSync(new URL('../../frontend/js/modules/work-tags.js', import.meta.url), 'utf8');

test('work-tag removal has no confirm step (one tap, DELETE then re-render)', () => {
  assert.doesNotMatch(workTags, /confirm\(`Remove work tag/);
  assert.match(workTags, /await removeTag\(path, t, bank\);/);
});

const tagPicker = readFileSync(new URL('../../frontend/js/components/tag-picker.js', import.meta.url), 'utf8');

test('askTag modal is bigger/looser with a height cap; inline chips unchanged', () => {
  assert.match(tagPicker, /max-width:560px/);
  assert.match(tagPicker, /padding:24px/);
  assert.match(tagPicker, /max-height:90dvh;overflow-y:auto/);
  assert.match(tagPicker, /chipRow\(input, mode, mem, true\)/);
  assert.match(tagPicker, /font-size:12px;padding:4px 10px/); // inline size kept
});

const facecycle = readFileSync(new URL('../../frontend/js/modules/facecycle.js', import.meta.url), 'utf8');

test('FaceCycle media bar has a cycle-Base button sharing setBase with thumb clicks', () => {
  assert.match(facecycle, /data-act="cycle-base"/);
  assert.match(facecycle, /this\.setBase\(\(this\.state\.baseVariant \+ 1\) % this\.state\.images\.length\)/);
  assert.match(facecycle, /thumb\.addEventListener\('click', \(\) => this\.setBase\(idx\)\)/);
  assert.match(facecycle, /cycleBaseBtn\.disabled = n < 2/);
});

test('zoom thumbnail strip shows ALL members, outside stage, click jumps', () => {
  assert.match(dupe, /thumbStrip\.id = 'ss-zoom-thumbs'/);
  assert.match(dupe, /const thumbCells = current\.members\.map/);
  assert.match(dupe, /setImg\(tim, m\)/);
  assert.match(dupe, /stageCol\.append\(stage, thumbStrip\)/);
  assert.match(dupe, /ov\.append\(top, \.\.\.\(pStrip \? \[pStrip\] : \[\]\), main\)/);
  assert.match(dupe, /paintThumbStrip\(\);/);
});

const gallery = readFileSync(new URL('../../frontend/js/modules/gallery.js', import.meta.url), 'utf8');

test('rail source-folder button routes gallery members, hides others with reason in ⋯ menu', () => {
  assert.match(dupe, /sourceBtn\.id = 'ss-zoom-source'/);
  assert.match(dupe, /ellieedit:gallery-open/);
  assert.match(dupe, /src\.kind === 'gallery'/);
  assert.match(dupe, /src\.kind === 'library'/);
  assert.match(dupe, /rail\.append\(railMeta, twinChip, pickBtn, rejBtn, oddsBtn, deferBtn,/);
  assert.match(dupe, /sourceBtn\.style\.display = 'none';/);
  // Gallery side reuses the provenance-result navigation, no parallel path
  assert.match(gallery, /ellieedit:gallery-open/);
  assert.match(gallery, /this\.openProvenanceResult\(\{ bank: d\.bank \|\| 'primary', path: d\.path \}\)/);
});
