// Listing sync (2026-12-17): after a save/promote/replace/move, slide
// the result into the Gallery/Library listing IN MEMORY instead of
// forcing a refresh — when that listing is already loaded and the
// file belongs in the current view. Pure planners (unit-tested) +
// tiny announce helpers; the modules own their DOM.
//
// Entry shape: {path, bank?, name?, mtime?, width?, height?}
//   Gallery path = bank-relative rel; Library path = library rel.
// Detail shape: {added: [entry], updated: [entry], removed: [entry]}
// A planner answers {action:'insert', index} | {action:'update',
// index} | {action:'skip', reason}. Skips are honest: wrong folder/
// bank/filter, or beyond the loaded pages (it appears on scroll or
// Refresh — inserting would misplace it or duplicate on paging;
// both listings also dedupe on page append as a backstop).

export function dirOf(path) {
  const p = String(path || '');
  const i = p.lastIndexOf('/');
  return i < 0 ? '' : p.slice(0, i);
}

export function nameOf(path) {
  return String(path || '').split('/').pop();
}

function sortInsertIndex(items, entry, sort, cursor) {
  const name = (entry.name || nameOf(entry.path)).toLowerCase();
  if (sort === 'name' || sort === 'name_desc') {
    const desc = sort === 'name_desc';
    let idx = items.findIndex(i => {
      const n = (i.name || nameOf(i.path)).toLowerCase();
      return desc ? n < name : n > name;
    });
    if (idx === -1) idx = items.length;
    if (idx === items.length && cursor) return -1;   // beyond loaded pages
    return idx;
  }
  if (sort === 'old') {
    // A just-saved file is the newest: it lands at the END of an
    // oldest-first listing — only placeable when fully loaded.
    return cursor ? -1 : items.length;
  }
  // 'new' (default): newest first. A known-old mtime (a moved file)
  // older than everything loaded belongs on a later page.
  if (entry.mtime && items.length && cursor) {
    const lastMtime = items[items.length - 1].mtime || 0;
    if (lastMtime && entry.mtime < lastMtime) return -1;
  }
  if (entry.mtime && items.some(i => i.mtime)) {
    const idx = items.findIndex(i => (i.mtime || 0) < entry.mtime);
    return idx === -1 ? (cursor ? -1 : items.length) : idx;
  }
  return 0;
}

export function planGalleryInsert({ items, dir, bank, sort, viewFilter, cursor, entry }) {
  if (!entry?.path) return { action: 'skip', reason: 'no-path' };
  if (viewFilter === 'pending') return { action: 'skip', reason: 'pending-view' };
  if ((entry.bank || 'primary') !== (bank || 'primary'))
    return { action: 'skip', reason: 'other-bank' };
  if (dirOf(entry.path) !== (dir || ''))
    return { action: 'skip', reason: 'other-folder' };
  const existing = items.findIndex(i =>
    i.path === entry.path && (i.bank || 'primary') === (entry.bank || 'primary'));
  if (existing >= 0) return { action: 'update', index: existing };
  const idx = sortInsertIndex(items, entry, sort, cursor);
  if (idx < 0) return { action: 'skip', reason: 'beyond-loaded-pages' };
  return { action: 'insert', index: idx };
}

export function planLibraryInsert({ items, sort, cursor, tag, subject, shot, q,
                                    setViewMode, entry }) {
  if (!entry?.path) return { action: 'skip', reason: 'no-path' };
  if (setViewMode) return { action: 'skip', reason: 'set-view' };
  const existing = items.findIndex(i => i.path === entry.path);
  if (existing >= 0) return { action: 'update', index: existing };
  // Filter membership must be knowable: tag = first path segment;
  // subject/shot/search need metadata the entry may not carry.
  if (tag && dirOf(entry.path).split('/')[0] !== tag
      && !(entry.tags || []).includes(tag))
    return { action: 'skip', reason: 'filtered-tag' };
  if (subject && entry.meta?.subject !== subject)
    return { action: 'skip', reason: 'filtered-subject' };
  if (shot && entry.meta?.shot !== shot)
    return { action: 'skip', reason: 'filtered-shot' };
  if (q && !(entry.name || nameOf(entry.path)).toLowerCase()
        .includes(String(q).toLowerCase()))
    return { action: 'skip', reason: 'filtered-search' };
  const idx = sortInsertIndex(items, entry, sort, cursor);
  if (idx < 0) return { action: 'skip', reason: 'beyond-loaded-pages' };
  return { action: 'insert', index: idx };
}

function announce(name, detail) {
  if (typeof window === 'undefined' || !window.dispatchEvent) return;
  window.dispatchEvent(new CustomEvent(name, { detail }));
}

const asEntries = (list) => (list || [])
  .map(e => (typeof e === 'string' ? { path: e } : e))
  .filter(e => e && e.path);

export function announceGalleryFiles({ added, updated, removed } = {}) {
  const detail = { added: asEntries(added), updated: asEntries(updated),
                   removed: asEntries(removed) };
  if (detail.added.length || detail.updated.length || detail.removed.length)
    announce('ellieedit:gallery-files-changed', detail);
}

export function announceLibraryFiles({ added, updated, removed } = {}) {
  const detail = { added: asEntries(added), updated: asEntries(updated),
                   removed: asEntries(removed) };
  // Legacy `path` = first added, for older listeners.
  if (detail.added.length) detail.path = detail.added[0].path;
  if (detail.added.length || detail.updated.length || detail.removed.length)
    announce('ellieedit:library-changed', detail);
}
