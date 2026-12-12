// Queue snapshot advance (2026-12-12): Commit & next goes to the next
// family AFTER the opened card's position in the listing scope —
// skip-ahead friendly — instead of refetching unresolved from the
// top. Pure helpers node-tested; dupe.js wiring string-pinned.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { queueOrder, captureQueueSnapshot, nextQueueIndex,
         extendQueueSnapshot, queuePositionText, restoreQueueFid }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};
const rows = (...ids) => ids.map(id => ({ id }));

test('capture: position is the opened card, skip-ahead included', () => {
  const snap = captureQueueSnapshot(rows('a', 'b', 'c', 'd'), 'c',
    { scope: 'unresolved||0|families', cursor: 'd', matched: 215 });
  assert.deepEqual(snap.ids, ['a', 'b', 'c', 'd']);
  assert.equal(snap.pos, 2);
  assert.equal(snap.cursor, 'd');
  assert.equal(snap.matched, 215);
});

test('capture: family not in loaded rows -> null (fallback advance)', () => {
  assert.equal(captureQueueSnapshot(rows('a', 'b'), 'zzz'), null);
  assert.equal(captureQueueSnapshot(null, 'a'), null);
});

test('next: the family after the position, not the top of the list', () => {
  const snap = captureQueueSnapshot(rows('a', 'b', 'c', 'd'), 'c');
  assert.equal(snap.ids[nextQueueIndex(snap, new Set())], 'd');
});

test('next: deferred/committed ids are skipped forward', () => {
  const snap = captureQueueSnapshot(rows('a', 'b', 'c', 'd', 'e'), 'b');
  assert.equal(snap.ids[nextQueueIndex(snap, new Set(['c', 'd']))], 'e');
  assert.equal(nextQueueIndex(snap, ['c', 'd', 'e']), -1);
});

test('next: end of snapshot is -1, never a wrap to the beginning', () => {
  const snap = captureQueueSnapshot(rows('a', 'b'), 'b');
  assert.equal(nextQueueIndex(snap, new Set()), -1);
  assert.equal(nextQueueIndex(null, new Set()), -1);
});

test('extend: next page appends new ids only, cursor advances', () => {
  let snap = captureQueueSnapshot(rows('a', 'b'), 'b', { cursor: 'b' });
  snap = extendQueueSnapshot(snap, rows('b', 'c', 'd'), 'd');
  assert.deepEqual(snap.ids, ['a', 'b', 'c', 'd']);
  assert.equal(snap.cursor, 'd');
  assert.equal(snap.ids[nextQueueIndex(snap, new Set())], 'c');
  snap = extendQueueSnapshot(snap, rows('e'), '');
  assert.equal(snap.cursor, '');
});

test('position text: N of scope total, honest when partially loaded', () => {
  const snap = captureQueueSnapshot(rows('a', 'b', 'c'), 'b',
    { matched: 215 });
  assert.equal(queuePositionText(snap), 'family 2 of 215 in this list');
  assert.equal(queuePositionText(null), '');
  const noMatched = captureQueueSnapshot(rows('a', 'b'), 'a');
  assert.equal(queuePositionText(noMatched), 'family 1 of 2 in this list');
});

test('restore: own card, else nearest surviving at/after, else before', () => {
  const snap = captureQueueSnapshot(rows('a', 'b', 'c', 'd'), 'c');
  assert.equal(restoreQueueFid(snap, ['a', 'b', 'c', 'd']), 'c');
  assert.equal(restoreQueueFid(snap, ['a', 'b', 'd']), 'd');  // c resolved
  assert.equal(restoreQueueFid(snap, ['a', 'b']), 'b');
  assert.equal(restoreQueueFid(snap, []), null);
  assert.equal(restoreQueueFid(null, ['a']), null);
});

test('queueOrder: families order as-is; dates regroups visually', () => {
  const items = [
    { id: 'old', members: [{ mtime: 1000 }] },
    { id: 'new', members: [{ mtime: 2000000000 }] },
  ];
  assert.deepEqual(queueOrder(items, 'families').map(f => f.id),
    ['old', 'new']);
  assert.deepEqual(queueOrder(items, 'dates').map(f => f.id),
    ['new', 'old']);
});

pin('captureQueue(f.id);', 'card click captures the queue snapshot');
pin('pendingScrollFid = f.id;', 'card click anchors scroll restore');
pin('queueSnap.scope === queueScope()',
  'advance validates snapshot scope before trusting it');
pin("f.state === 'unresolved'",
  'advance skips ids no longer unresolved');
pin('extendQueueSnapshot(', 'end of snapshot extends from next page');
pin('end of this list — no more families after this one',
  'exhaustion says so instead of wrapping silently');
pin('renderDetail(cand, f)', 'advance reuses the prefetched detail');
pin('queueSnap = null;', 'filter/tier/mode changes invalidate snapshot');
pin('dupe-queue-pos', 'queue position indicator in the bottom bar');
pin('restoreQueueFid(queueSnap, rendered)',
  'listing return restores scroll to nearest surviving card');
