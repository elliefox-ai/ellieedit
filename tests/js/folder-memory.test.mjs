// Folder bookmarks + last folder (components/folder-memory.js):
// normalization, toggle, cap, and the localStorage round-trip.
import test from 'node:test';
import assert from 'node:assert/strict';

import { FOLDER_BOOKMARKS_KEY, FOLDER_LAST_DIR_KEY,
  normalizeBookmarks, loadBookmarks, saveBookmarks, toggleBookmark,
  loadLastDir, saveLastDir }
  from '../../frontend/js/components/folder-memory.js';

const mem = () => {
  const d = new Map();
  return { getItem: k => (d.has(k) ? d.get(k) : null), setItem: (k, v) => d.set(k, String(v)) };
};

test('empty / corrupt storage yields empty bookmarks and root', () => {
  assert.deepEqual(loadBookmarks(mem()), []);
  assert.equal(loadLastDir(mem()), '');
  const s = mem(); s.setItem(FOLDER_BOOKMARKS_KEY, '{not json');
  assert.deepEqual(loadBookmarks(s), []);
  s.setItem(FOLDER_LAST_DIR_KEY, 42);
  assert.equal(loadLastDir(s), '42');
});

test('normalizeBookmarks: trims slashes, drops empties and dupes, caps at 8', () => {
  assert.deepEqual(
    normalizeBookmarks(['a/b', '', 'a/b', '/c/', null, 'd', 'e', 'f', 'g', 'h', 'i', 'j']),
    ['a/b', 'c', 'd', 'e', 'f', 'g', 'h', 'i']);
});

test('toggleBookmark: adds at the end, removes when present, never roots', () => {
  assert.deepEqual(toggleBookmark([], 'a/b'), ['a/b']);
  assert.deepEqual(toggleBookmark(['a/b'], 'a/b'), []);
  assert.deepEqual(toggleBookmark(['a'], ''), ['a']);
  assert.deepEqual(toggleBookmark(['a'], '/'), ['a']);
  assert.deepEqual(toggleBookmark(['a', 'b'], 'c'), ['a', 'b', 'c']);
});

test('bookmarks round-trip through storage', () => {
  const s = mem();
  saveBookmarks(['x', 'y/z'], s);
  assert.deepEqual(loadBookmarks(s), ['x', 'y/z']);
  assert.equal(JSON.parse(s.getItem(FOLDER_BOOKMARKS_KEY)).length, 2);
});

test('last dir round-trips, cleans slashes, empty means root', () => {
  const s = mem();
  saveLastDir('a/b/', s);
  assert.equal(loadLastDir(s), 'a/b');
  assert.equal(s.getItem(FOLDER_LAST_DIR_KEY), 'a/b');
  saveLastDir('', s);
  assert.equal(loadLastDir(s), '');
});
