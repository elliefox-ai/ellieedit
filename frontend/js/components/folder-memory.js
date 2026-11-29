// Folder bookmarks + last folder for the Gallery (2026-11-29). Pure —
// no DOM — so node can test it; `storage` is injectable and defaults
// to localStorage, the same pattern as components/tag-memory.js (per
// browser, durable across sessions). Bookmarks are plain gallery-root
// relative folder paths ('a', 'a/b', …); the root itself ('') is never
// a bookmark — the '/' crumb already is root. Bookmarks and the last
// folder are bank-agnostic: they name a folder path, and jumping
// applies it in the current bank.

export const FOLDER_BOOKMARKS_KEY = 'ellieedit.gallery.bookmarks';
export const FOLDER_LAST_DIR_KEY = 'ellieedit.gallery.lastDir';
const BOOKMARKS_MAX = 8;

function defStorage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

function cleanDir(d) {
  return String(d || '').trim().replace(/^\/+|\/+$/g, '');
}

export function normalizeBookmarks(list) {
  const out = [];
  for (const d of (Array.isArray(list) ? list : [])) {
    const s = cleanDir(d);
    if (s && !out.includes(s)) out.push(s);
  }
  return out.slice(0, BOOKMARKS_MAX);
}

export function loadBookmarks(storage = defStorage()) {
  try {
    return normalizeBookmarks(
      JSON.parse((storage && storage.getItem(FOLDER_BOOKMARKS_KEY)) || '[]'));
  } catch { return []; }
}

export function saveBookmarks(list, storage = defStorage()) {
  try {
    if (storage) storage.setItem(FOLDER_BOOKMARKS_KEY,
      JSON.stringify(normalizeBookmarks(list)));
  } catch { /* private mode */ }
}

// Toggle one folder in the list: add at the end, or remove if present.
// Root ('') never bookmarks; an over-long list drops the oldest.
export function toggleBookmark(list, dir) {
  const clean = cleanDir(dir);
  if (!clean) return normalizeBookmarks(list);
  const next = normalizeBookmarks(list);
  const i = next.indexOf(clean);
  if (i >= 0) next.splice(i, 1);
  else next.push(clean);
  return next.slice(0, BOOKMARKS_MAX);
}

export function loadLastDir(storage = defStorage()) {
  try {
    return cleanDir(storage && storage.getItem(FOLDER_LAST_DIR_KEY));
  } catch { return ''; }
}

export function saveLastDir(dir, storage = defStorage()) {
  try {
    if (storage) storage.setItem(FOLDER_LAST_DIR_KEY, cleanDir(dir));
  } catch { /* private mode */ }
}
