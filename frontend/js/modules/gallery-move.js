// Move-picker folder cache + last-accessed folder (2026-12-27).
// Pure — no DOM — so node can test it.
//
// Why: the move modal fetched every level on every open (dirs_only
// listing = scandir of a potentially huge folder + pending manifest),
// so reopening it and walking the same tree lagged every time. Now
// each browsed level is cached per bank; the gallery listing seeds
// the level it already knows. Invalidation marks an entry STALE, it
// does not drop it: a stale level renders instantly from cache and
// revalidates in the background (stale-while-revalidate), so the
// invalidation on move completion / Refresh never reintroduces the
// wait on the reopen-at-destination path. Folder creation updates
// the cached parent incrementally instead of invalidating it.

export const MOVE_LAST_DIR_KEY = 'ellieedit.gallery.moveLastDir';
const CACHE_MAX = 256;

const keyOf = (bank, dir) => `${bank || 'primary'}\n${dir || ''}`;

export class MoveFolderCache {
  constructor(max = CACHE_MAX) {
    this.max = max;
    this.map = new Map();   // key -> {subdirs: [...], stale: bool}
  }

  // -> {subdirs, stale} | null. Returns a copy: callers render from
  // it and must not mutate the cached list.
  get(bank, dir) {
    const e = this.map.get(keyOf(bank, dir));
    return e ? { subdirs: [...e.subdirs], stale: e.stale } : null;
  }

  set(bank, dir, subdirs) {
    const k = keyOf(bank, dir);
    this.map.delete(k);   // refresh LRU position
    this.map.set(k, { subdirs: [...(subdirs || [])], stale: false });
    while (this.map.size > this.max) this.map.delete(this.map.keys().next().value);
  }

  // Incremental folder creation: if the parent level is cached, the
  // new folder joins it in sorted position and the entry stays
  // fresh — no refetch. Uncached parent: nothing to update.
  addFolder(bank, parentDir, name) {
    const e = this.map.get(keyOf(bank, parentDir));
    if (!e || e.subdirs.includes(name)) return false;
    e.subdirs = [...e.subdirs, name].sort();
    return true;
  }

  // Mark one level (bank+dir), one bank (dir omitted), or everything
  // (bank omitted) stale. Stale entries still render instantly; the
  // next browse of that level revalidates in the background.
  invalidate(bank, dir) {
    for (const [k, e] of this.map) {
      if (bank != null && dir != null && k !== keyOf(bank, dir)) continue;
      if (bank != null && dir == null && !k.startsWith(`${bank}\n`)) continue;
      e.stale = true;
    }
  }

  delete(bank, dir) { this.map.delete(keyOf(bank, dir)); }
  clear() { this.map.clear(); }
  get size() { return this.map.size; }
}

// Last-accessed move folder, per bank, in localStorage (the same
// per-browser pattern as folder-memory.js bookmarks/lastDir). The
// modal reopens where it was last browsed — successive moves to the
// same destination are one tap. '' (bank root) is a real saved
// value; null means nothing saved for that bank yet.
function defStorage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

function cleanDir(d) {
  return String(d ?? '').trim().replace(/^\/+|\/+$/g, '');
}

function loadMap(storage) {
  try {
    const raw = storage && storage.getItem(MOVE_LAST_DIR_KEY);
    const obj = raw ? JSON.parse(raw) : null;
    return (obj && typeof obj === 'object' && !Array.isArray(obj)) ? obj : {};
  } catch { return {}; }
}

export function loadMoveLastDir(bank, storage = defStorage()) {
  const map = loadMap(storage);
  const v = map[bank || 'primary'];
  return typeof v === 'string' ? cleanDir(v) : null;
}

export function saveMoveLastDir(bank, dir, storage = defStorage()) {
  try {
    if (!storage) return;
    const map = loadMap(storage);
    map[bank || 'primary'] = cleanDir(dir);
    storage.setItem(MOVE_LAST_DIR_KEY, JSON.stringify(map));
  } catch { /* private mode */ }
}

export function clearMoveLastDir(bank, storage = defStorage()) {
  try {
    if (!storage) return;
    const map = loadMap(storage);
    delete map[bank || 'primary'];
    storage.setItem(MOVE_LAST_DIR_KEY, JSON.stringify(map));
  } catch { /* private mode */ }
}

// Where the modal opens: the saved last-accessed folder for this
// bank when there is one (root '' included), else the folder the
// selection lives in (the pre-2026-12-27 behavior).
export function planMoveOpenDir(saved, currentDir) {
  return saved == null ? (currentDir || '') : saved;
}
