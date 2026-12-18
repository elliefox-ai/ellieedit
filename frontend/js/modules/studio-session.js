// Studio last-session snapshot (2026-12-17) — pure shape helpers, no DOM.
// Alexander: browser refreshed on inactivity, working state lost, render
// recovered from temp by hand. Rule: save the LAST snapshot only (single
// server slot, replace semantics), history kept while its temp reference
// exists. Blob URLs never persist — entries carry server paths (+ a
// non-blob view URL when they have one) and rebuild their URL on resume.

export const SESSION_VERSION = 1;

const str = v => (typeof v === 'string' && v ? v : null);

export function snapshotEntry(e) {
  if (!e || !str(e.path)) return null;
  return {
    path: e.path,
    name: str(e.name) || e.path.split('/').pop(),
    ...(str(e.recipe) ? { recipe: e.recipe } : {}),
    ...(e.masked ? { masked: true } : {}),
    ...(str(e.url) && !e.url.startsWith('blob:') ? { url: e.url } : {}),
  };
}

// Build the snapshot from live Studio state. Returns null when there is
// nothing worth resuming (no working image) — caller clears the slot.
export function buildSnapshot({ stack, candidates, queueCtx, settings,
                                working, now = Date.now() } = {}) {
  const entries = stack && Array.isArray(stack.entries)
    ? stack.entries.map(snapshotEntry).filter(Boolean) : [];
  if (!entries.length) return null;
  const clamp = i => Math.max(0, Math.min(entries.length - 1,
    Number.isInteger(i) ? i : 0));
  return {
    version: SESSION_VERSION,
    saved_at: now,
    working: working && str(working.path)
      ? { path: working.path, name: str(working.name), origin: str(working.origin) }
      : { path: entries[0].path, name: entries[0].name, origin: null },
    stack: {
      entries,
      parents: Array.isArray(stack.parents)
        ? stack.parents.slice(0, entries.length) : entries.map((_, i) => (i ? i - 1 : null)),
      idx: clamp(stack.idx),
      sourceIdx: clamp(stack.sourceIdx),
    },
    candidates: (Array.isArray(candidates) ? candidates : [])
      .map(snapshotEntry).filter(Boolean),
    queue: queueCtx && str(queueCtx.tag) ? queueCtx : null,
    settings: settings && typeof settings === 'object' ? settings : null,
  };
}

export function validSnapshot(s) {
  return !!(s && s.version === SESSION_VERSION && s.stack
    && Array.isArray(s.stack.entries) && s.stack.entries.length
    && s.stack.entries.every(e => e && str(e.path)));
}

// Does the snapshot differ from a fresh Studio (nothing loaded, or only
// the auto-restored working image with no history/candidates/queue)?
// Only then is the resume banner worth showing.
export function snapshotDiffers(s, freshPath = null) {
  if (!validSnapshot(s)) return false;
  if (s.stack.entries.length > 1) return true;
  if (Array.isArray(s.candidates) && s.candidates.length) return true;
  if (s.queue) return true;
  return s.working.path !== freshPath;
}

// Mark entries/candidates whose referenced file vanished (temp swept).
// Honest degradation: entries stay, flagged missing; candidates drop
// (a candidate with no file can neither preview nor promote). Returns
// {snapshot, missing:[paths]} — input never mutated.
export function markMissing(s, exists) {
  if (!validSnapshot(s)) return { snapshot: s, missing: [] };
  const missing = [];
  const entries = s.stack.entries.map(e => {
    if (exists(e)) return { ...e };
    missing.push(e.path);
    return { ...e, missing: true };
  });
  const candidates = (s.candidates || []).filter(c => {
    if (exists(c)) return true;
    missing.push(c.path);
    return false;
  });
  return { snapshot: { ...s, stack: { ...s.stack, entries }, candidates },
           missing };
}

// In-progress identity for the queue drawer: the item the snapshot (or
// live context) says is open in Studio, as an itemKey-shaped string.
export function inProgressKey(ctx) {
  const item = ctx && Array.isArray(ctx.items) ? ctx.items[0] : null;
  if (!item) return null;
  return `${item.root || 'gallery'}|${item.bank || ''}|${item.path}`;
}
