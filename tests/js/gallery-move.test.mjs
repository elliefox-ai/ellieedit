// Move-picker folder cache + last-accessed folder (2026-12-27):
// cache hit/stale invalidation, incremental mkdir, per-bank
// localStorage last folder, reopen planning, and gallery.js wiring
// pins (no browser in VM).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { MoveFolderCache, MOVE_LAST_DIR_KEY, loadMoveLastDir,
  saveMoveLastDir, clearMoveLastDir, planMoveOpenDir }
  from '../../frontend/js/modules/gallery-move.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const gallery = readFileSync(join(root, 'frontend/js/modules/gallery.js'), 'utf8');

const mem = () => {
  const d = new Map();
  return { getItem: k => (d.has(k) ? d.get(k) : null),
           setItem: (k, v) => d.set(k, String(v)) };
};

test('cache: miss, hit is a copy, per bank+dir', () => {
  const c = new MoveFolderCache();
  assert.equal(c.get('primary', 'a'), null);
  c.set('primary', 'a', ['x', 'y']);
  const hit = c.get('primary', 'a');
  assert.deepEqual(hit, { subdirs: ['x', 'y'], stale: false });
  hit.subdirs.push('mutant');
  assert.deepEqual(c.get('primary', 'a').subdirs, ['x', 'y']);
  assert.equal(c.get('other-bank', 'a'), null);
  assert.equal(c.get('primary', 'a/b'), null);
  assert.deepEqual(c.get('primary', ''), null);
  c.set('primary', '', ['a']);
  assert.deepEqual(c.get('primary', '').subdirs, ['a']);
});

test('cache invalidation: level, bank, all — stale, not dropped', () => {
  const c = new MoveFolderCache();
  c.set('primary', 'a', ['x']);
  c.set('primary', 'b', ['y']);
  c.set('extra', 'a', ['z']);
  c.invalidate('primary', 'a');
  assert.equal(c.get('primary', 'a').stale, true);
  assert.deepEqual(c.get('primary', 'a').subdirs, ['x']); // still renders
  assert.equal(c.get('primary', 'b').stale, false);
  assert.equal(c.get('extra', 'a').stale, false);
  c.invalidate('primary');           // whole bank
  assert.equal(c.get('primary', 'b').stale, true);
  assert.equal(c.get('extra', 'a').stale, false);
  c.set('primary', 'a', ['x2']);     // revalidation clears stale
  assert.deepEqual(c.get('primary', 'a'), { subdirs: ['x2'], stale: false });
  c.invalidate();                    // everything (Refresh)
  assert.equal(c.get('extra', 'a').stale, true);
});

test('cache: mkdir updates the cached parent incrementally, sorted', () => {
  const c = new MoveFolderCache();
  assert.equal(c.addFolder('primary', 'a', 'new'), false); // uncached: no-op
  c.set('primary', 'a', ['b', 'd']);
  assert.equal(c.addFolder('primary', 'a', 'c'), true);
  assert.deepEqual(c.get('primary', 'a'),
    { subdirs: ['b', 'c', 'd'], stale: false });           // stays fresh
  assert.equal(c.addFolder('primary', 'a', 'c'), false);   // no dupe
});

test('cache: bounded, oldest level evicted', () => {
  const c = new MoveFolderCache(2);
  c.set('primary', 'a', []); c.set('primary', 'b', []); c.set('primary', 'c', []);
  assert.equal(c.size, 2);
  assert.equal(c.get('primary', 'a'), null);
});

test('cache: delete drops one level (gone-folder fallback)', () => {
  const c = new MoveFolderCache();
  c.set('primary', 'gone', ['x']); c.set('primary', 'kept', ['y']);
  c.delete('primary', 'gone');
  assert.equal(c.get('primary', 'gone'), null);
  assert.deepEqual(c.get('primary', 'kept').subdirs, ['y']);
});

test('last move folder: per bank, root is a value, corrupt is null', () => {
  const s = mem();
  assert.equal(loadMoveLastDir('primary', s), null);
  saveMoveLastDir('primary', 'dest/deep/', s);
  saveMoveLastDir('extra', '', s);
  assert.equal(loadMoveLastDir('primary', s), 'dest/deep');
  assert.equal(loadMoveLastDir('extra', s), '');        // root, not null
  assert.equal(loadMoveLastDir('never', s), null);
  clearMoveLastDir('primary', s);
  assert.equal(loadMoveLastDir('primary', s), null);
  assert.equal(loadMoveLastDir('extra', s), '');        // other bank kept
  s.setItem(MOVE_LAST_DIR_KEY, '{not json');
  assert.equal(loadMoveLastDir('primary', s), null);
});

test('planMoveOpenDir: saved wins (root included), else current', () => {
  assert.equal(planMoveOpenDir('dest', 'src'), 'dest');
  assert.equal(planMoveOpenDir('', 'src'), '');
  assert.equal(planMoveOpenDir(null, 'src'), 'src');
  assert.equal(planMoveOpenDir(null, ''), '');
});

test('wiring: cache render, stale revalidate, invalidation points', () => {
  assert.match(gallery, /this\.moveCache = new MoveFolderCache\(\)/);
  assert.match(gallery, /const cached = this\.moveCache\.get\(this\.bank, dir\)/);
  assert.match(gallery, /this\.renderMoveDirs\(dir, cached\.subdirs\)/);
  assert.match(gallery, /if \(cached\.stale\)/);
  // Seeded from the listing the user already loaded.
  assert.match(gallery, /this\.moveCache\.set\(this\.bank, dir,/);
  // mkdir incremental; move completion + Refresh invalidate.
  assert.match(gallery, /this\.moveCache\.addFolder\(this\.bank, this\.dir, v\.name\)/);
  assert.match(gallery, /this\.moveCache\.invalidate\(this\.bank, destDir\)/);
  assert.match(gallery, /this\.moveCache\.invalidate\(i\.bank \|\| 'primary', parentOf\(relOf\(i\)\)\)/);
  assert.match(gallery, /this\.moveCache\.invalidate\(\);.*Refresh/);
});

test('wiring: reopen at last folder, save on browse, gone-folder fallback', () => {
  assert.match(gallery, /const saved = loadMoveLastDir\(this\.bank\)/);
  assert.match(gallery, /planMoveOpenDir\(saved, this\.dir\)/);
  assert.match(gallery, /saveMoveLastDir\(this\.bank, dir\);.*last-accessed/);
  assert.match(gallery, /clearMoveLastDir\(this\.bank\)/);
  assert.match(gallery, /is gone — opened here instead/);
});
