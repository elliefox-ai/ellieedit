import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildSnapshot, validSnapshot, snapshotDiffers, markMissing,
         inProgressKey } from '../../frontend/js/modules/studio-session.js';

const stack = { entries: [
  { path: 'a/orig.png', name: 'orig.png', url: 'blob:x' },
  { path: 'ellieedit_tmp/update/r1.png', name: 'r1.png', recipe: 'klein', url: 'blob:y' },
], parents: [null, 0], idx: 1, sourceIdx: 1 };

test('snapshot round-trip: blob urls dropped, shape valid', () => {
  const s = buildSnapshot({ stack, candidates: [{ path: 'out/c.png', url: '/api/foxden/view?filename=c.png' }],
    queueCtx: { tag: 'Needs Cleanup', items: [{ path: 'a/orig.png', root: 'gallery' }] },
    settings: { prompt: 'hi' }, working: { path: 'a/orig.png', origin: 'workqueue' }, now: 42 });
  assert.equal(validSnapshot(s), true);
  assert.equal(s.saved_at, 42);
  assert.equal(s.stack.entries[0].url, undefined);
  assert.equal(s.candidates[0].url, '/api/foxden/view?filename=c.png');
  assert.deepEqual(JSON.parse(JSON.stringify(s)), s);
});

test('no working image -> no snapshot', () => {
  assert.equal(buildSnapshot({ stack: null }), null);
  assert.equal(buildSnapshot({ stack: { entries: [{ url: 'blob:z' }] } }), null);
});

test('differs: history/candidates/queue banner-worthy, fresh same image not', () => {
  const base = buildSnapshot({ stack: { entries: [stack.entries[0]], idx: 0, sourceIdx: 0 } });
  assert.equal(snapshotDiffers(base, 'a/orig.png'), false);
  assert.equal(snapshotDiffers(base, null), true);
  assert.equal(snapshotDiffers(buildSnapshot({ stack }), 'a/orig.png'), true);
  const q = buildSnapshot({ stack: { entries: [stack.entries[0]] },
    queueCtx: { tag: 'T', items: [{ path: 'a/orig.png' }] } });
  assert.equal(snapshotDiffers(q, 'a/orig.png'), true);
});

test('missing temp: entries flagged kept, candidates dropped, input intact', () => {
  const s = buildSnapshot({ stack, candidates: [{ path: 'out/gone.png', url: '/v' }] });
  const { snapshot, missing } = markMissing(s, e => e.path === 'a/orig.png');
  assert.deepEqual(missing.sort(), ['ellieedit_tmp/update/r1.png', 'out/gone.png']);
  assert.equal(snapshot.stack.entries[1].missing, true);
  assert.equal(snapshot.candidates.length, 0);
  assert.equal(s.stack.entries[1].missing, undefined);
});

test('in-progress key matches itemKey shape', () => {
  assert.equal(inProgressKey({ items: [{ path: 'a.png', root: 'gallery', bank: 'b1' }] }),
    'gallery|b1|a.png');
  assert.equal(inProgressKey(null), null);
});
