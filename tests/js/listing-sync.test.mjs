// Listing-sync planners (2026-12-17): in-memory insert/update/skip.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { planGalleryInsert, planLibraryInsert, dirOf }
  from '../../frontend/js/modules/listing-sync.js';

const items = [
  { path: 'sub/b.png', name: 'b.png', mtime: 200, bank: 'primary' },
  { path: 'sub/a.png', name: 'a.png', mtime: 100, bank: 'primary' },
];
const gal = (entry, over = {}) => planGalleryInsert({
  items, dir: 'sub', bank: 'primary', sort: 'new',
  viewFilter: 'active', cursor: null, entry, ...over });

test('gallery: new file in current folder inserts at top (new sort)', () => {
  assert.deepEqual(gal({ path: 'sub/c.png' }), { action: 'insert', index: 0 });
  assert.deepEqual(gal({ path: 'sub/c.png', mtime: 150 }),
    { action: 'insert', index: 1 });
});

test('gallery: existing path updates, never duplicates', () => {
  assert.deepEqual(gal({ path: 'sub/a.png' }), { action: 'update', index: 1 });
});

test('gallery: other folder/bank/pending view skip', () => {
  assert.equal(gal({ path: 'other/c.png' }).action, 'skip');
  assert.equal(gal({ path: 'c.png' }).reason, 'other-folder');
  assert.equal(gal({ path: 'sub/c.png', bank: 'home' }).reason, 'other-bank');
  assert.equal(gal({ path: 'sub/c.png' }, { viewFilter: 'pending' }).reason,
    'pending-view');
});

test('gallery: beyond loaded pages skips (old sort / old mtime / name tail)', () => {
  assert.equal(gal({ path: 'sub/c.png' }, { sort: 'old', cursor: 'x' }).action, 'skip');
  assert.deepEqual(gal({ path: 'sub/c.png' }, { sort: 'old' }),
    { action: 'insert', index: 2 });
  assert.equal(gal({ path: 'sub/c.png', mtime: 50 }, { cursor: 'x' }).action, 'skip');
  const byName = [...items].reverse();   // a, b — listing is in sort order
  assert.deepEqual(gal({ path: 'sub/aa.png' }, { sort: 'name', items: byName }),
    { action: 'insert', index: 1 });
  assert.equal(gal({ path: 'sub/z.png' },
    { sort: 'name', cursor: 'x', items: byName }).action, 'skip');
});

const libItems = [{ path: 'tag1/b.png', name: 'b.png', mtime: 200 }];
const lib = (entry, over = {}) => planLibraryInsert({
  items: libItems, sort: 'new', cursor: null, tag: '', subject: '',
  shot: '', q: '', setViewMode: false, entry, ...over });

test('library: insert/update/filter skips', () => {
  assert.deepEqual(lib({ path: 'tag1/c.png' }), { action: 'insert', index: 0 });
  assert.deepEqual(lib({ path: 'tag1/b.png' }), { action: 'update', index: 0 });
  assert.equal(lib({ path: 'tag2/c.png' }, { tag: 'tag1' }).action, 'skip');
  assert.deepEqual(lib({ path: 'tag1/c.png' }, { tag: 'tag1' }),
    { action: 'insert', index: 0 });
  assert.equal(lib({ path: 'tag1/c.png' }, { subject: 'fox' }).action, 'skip');
  assert.equal(lib({ path: 'tag1/c.png' }, { setViewMode: true }).action, 'skip');
  assert.equal(dirOf('a/b/c.png'), 'a/b');
});
