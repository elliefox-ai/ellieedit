// Work tags + work queues (2026-12-16) — shared UI over /api/worktags.
//
// A tag is a workflow queue: tag images while clicking through a
// folder (picker bottom-sheet, sticky last-tag repeat), then work the
// queue from the Gallery header drawer — every image carrying the tag,
// across all folders/banks/roots, server-side. Opening a queue item in
// Studio/FaceCycle carries queue context (banner + next-in-queue);
// in Studio the save panel is taken over by the queue finish panel
// (2026-12-17): ALL work tags on the item as resolve/keep chips
// (default resolve-all, tap to keep queued), curated save+finish
// actions, Finish without saving (writes nothing — the old name
// implied a save). Finishing runs the chosen save first, then the
// destination choice (clear only / promote+tag / tag to set) on the
// saved file; any tag kept queued gates promote off (still needs
// work = no Library final). The context remembers the last file
// saved in it, so a deferred finish acts on that file, never back
// on the original. Saving without queue context has no queue
// effects. Names are human-entered only; new names are created on
// the fly into the writable registry.
//
// Pure helpers (node-testable): filterKeys, collectLineageTags,
// normalizeTagName, togglePlan, stickyPlan, queueContextApplies,
// planQueueCompletion, nextQueueItem, itemKey, defaultTagStates,
// toggleTagState, splitTagStates, canPromoteQueue, finishSavedRef.

import { inProgressKey } from './studio-session.js';

// INTERIM (Alexander, 2026-12-17): the resolve/keep tag-chip
// display needs adjustment and takes too much space, so chips are
// hidden everywhere (Studio rail, FaceCycle banner, destination
// prompt) and finishing resolves ALL tags on the item — no keeps,
// so promote/Library are never gated. Backend resolve/keep API is
// unchanged; flip this to false when the display returns.
export const TAG_CHIPS_HIDDEN = true;

export const FALLBACK_NAMES = ['FaceCycle', 'Needs Cleanup', 'Needs Regen', 'Fix Hands'];

const LAST_TAG_KEY = 'ellieedit.worktag.last';
const LAST_SET_KEY = 'ellieedit.worktag.lastSet';
const STICKY_KEY = 'ellieedit.worktag.sticky';
const CTX_KEY = 'ellieedit.workqueue.ctx';
const DEST_KEY = 'ellieedit.workqueue.destination';
const DEST_REMEMBERED_KEY = 'ellieedit.workqueue.destinationRemembered';
const PROMOTE_TAG_KEY = 'ellieedit.workqueue.promoteTag';
const LAST_FINISH_KEY = 'ellieedit.workqueue.lastFinish';

// Queue finishes in keyboard order (1/2/3/4). The header Save
// dropdown lists them all, last-used (primary) first.
export const QUEUE_FINISHES = ['over', 'new', 'library', 'finish'];
export function lastFinishKind(stored) {
  return QUEUE_FINISHES.includes(stored) ? stored : 'over';
}
export function finishOrder(last) {
  const primary = lastFinishKind(last);
  return [primary, ...QUEUE_FINISHES.filter(k => k !== primary)];
}
export function queueFinishForKey(key) {
  const i = ['1', '2', '3', '4'].indexOf(key);
  return i >= 0 ? QUEUE_FINISHES[i] : null;
}
// Keyboard finishes never fire while typing: inputs, textareas,
// selects and contentEditable own their keys.
export function queueKeyTyping(target) {
  if (!target) return false;
  const tag = String(target.tagName || '').toUpperCase();
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT'
    || !!target.isContentEditable;
}

function store(kind) {
  try {
    return kind === 'session'
      ? (typeof sessionStorage !== 'undefined' ? sessionStorage : null)
      : (typeof localStorage !== 'undefined' ? localStorage : null);
  } catch { return null; }
}

// ── pure helpers ────────────────────────────────────────────────────────

// Mirror of the server validation (media_io.registry.validate_name).
export function normalizeTagName(raw) {
  const name = String(raw || '').split(/\s+/).filter(Boolean).join(' ');
  if (!name) return { ok: false, error: 'tag name is empty' };
  if (name.length > 40) return { ok: false, error: 'tag name is longer than 40 characters' };
  if (!/^[^\W_][\w &'+-]*$/u.test(name)) {
    return { ok: false, error: "tag names start with a letter or digit and may contain letters, digits, spaces, - _ & ' +" };
  }
  return { ok: true, name };
}

// Picker toggle: tapping a carried tag removes it, tapping an
// uncarried tag adds it. No confirm either way (Alexander 2026-12-11).
export function togglePlan(current, name) {
  const have = [...(current || [])];
  return have.includes(name)
    ? { action: 'remove', next: have.filter(t => t !== name) }
    : { action: 'add', next: [...have, name] };
}

// Sticky repeat: apply the last-used tag to the current image without
// opening the picker. Already-carried is a no-op write ('already');
// advance happens only in sticky mode (apply-and-next succession).
export function stickyPlan({ lastTag, current, sticky }) {
  if (!lastTag) return { action: 'none', tag: null, advance: false };
  const already = (current || []).includes(lastTag);
  return { action: already ? 'already' : 'apply', tag: lastTag,
           advance: !!sticky };
}

// Optimistic tagging rollback (2026-12-19): the UI applies first and
// the server resolves async; on failure only THIS toggle is undone,
// and only if the state still shows the optimistic result — a later
// tap that already reversed it is the operator's newer intent and
// is never clobbered by an older failure landing late.
export function rollbackToggle(current, name, action) {
  const have = [...(current || [])];
  if (action === 'add') return have.filter(t => t !== name);
  if (action === 'remove' && !have.includes(name)) return [...have, name];
  return have;
}

// Quick tagging applies the last added tag SET (2026-12-19), not a
// single tag: the set is what one picker session added (taps
// accumulate within the sheet; a new sheet starts a new set;
// removing a just-added tag shrinks it). Applying the set never
// changes it. Partially-carried applies only the missing tags;
// fully-carried is a friendly no-op; no set opens the picker.
export function quickTagPlan({ lastTags, current, sticky }) {
  const tags = [...new Set((lastTags || []).filter(Boolean))];
  if (!tags.length) return { action: 'none', tags: [], missing: [], advance: false };
  const have = new Set(current || []);
  const missing = tags.filter(t => !have.has(t));
  return { action: missing.length ? 'apply' : 'already',
           tags, missing, advance: !!sticky };
}

export function getLastTagSet(storage = store('local')) {
  try {
    const raw = storage?.getItem(LAST_SET_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        const tags = [...new Set(parsed.filter(t => typeof t === 'string' && t))];
        if (tags.length) return tags;
      }
    }
  } catch { /* fall through to the legacy single tag */ }
  const single = getLastTag(storage);
  return single ? [single] : [];
}
export function setLastTagSet(tags, storage = store('local')) {
  const clean = [...new Set((tags || []).filter(Boolean))];
  try {
    if (clean.length) {
      storage?.setItem(LAST_SET_KEY, JSON.stringify(clean));
      storage?.setItem(LAST_TAG_KEY, clean[clean.length - 1]);
    } else {
      storage?.removeItem(LAST_SET_KEY);
      storage?.removeItem(LAST_TAG_KEY);
    }
  } catch { /* private mode */ }
  return clean;
}

export function getLastTag(storage = store('local')) {
  try { return storage?.getItem(LAST_TAG_KEY) || null; } catch { return null; }
}
export function setLastTag(name, storage = store('local')) {
  try {
    if (name) storage?.setItem(LAST_TAG_KEY, name);
    else storage?.removeItem(LAST_TAG_KEY);   // rollback to no-last
  } catch { /* private mode */ }
}
export function getSticky(storage = store('local')) {
  try { return storage?.getItem(STICKY_KEY) === '1'; } catch { return false; }
}
export function setSticky(on, storage = store('local')) {
  try { storage?.setItem(STICKY_KEY, on ? '1' : '0'); } catch { /* private mode */ }
}

// Queue item identity across roots/banks.
export function itemKey(item) {
  if (!item) return '';
  return `${item.root || 'gallery'}|${item.bank || ''}|${item.path || ''}`;
}
export function itemRef(item) {
  return { path: item.path, bank: item.bank || null, root: item.root || null };
}

// Clear arm-then-confirm (2026-12-18): first click arms, second click
// on the SAME item within the window clears; anything else re-arms.
// No popup confirm — same safety shape as viewer delete.
export const CLEAR_ARM_MS = 3000;
export function clearArmAction(armed, key, now) {
  return armed && armed.key === key && now - armed.at <= CLEAR_ARM_MS
    ? 'clear' : 'arm';
}

// Next-in-queue: first queue row that is not one of the context's
// current items (the just-finished item may still be listed if the
// caller fetched before clearing).
export function nextQueueItem(items, ctx) {
  const mine = new Set((ctx?.items || []).map(itemKey));
  return (items || []).find(it => it.exists !== false && !mine.has(itemKey(it))) || null;
}

// Does a stored queue context apply to what is on screen now?
// probe: { route, path, paths, origin } — Studio passes its working
// path + store origin ('workqueue' for queue opens, including the
// imported-copy route for non-primary roots); FaceCycle passes its
// source paths. A context for another route, or a working image the
// operator changed by hand, does NOT apply: no queue effects.
export function queueContextApplies(ctx, probe = {}) {
  if (!ctx || !ctx.tag || !Array.isArray(ctx.items) || !ctx.items.length) return false;
  if (probe.route && ctx.route !== probe.route) return false;
  if (probe.origin === 'workqueue') return true;
  const paths = [probe.path, ...(probe.paths || [])].filter(Boolean);
  return ctx.items.some(it => paths.includes(it.path));
}

// Completion request body, or null without queue context — the
// clear-on-save gate: no context, no call, no queue effects.
export function planQueueCompletion(ctx, savedRef, choice = {}) {
  if (!ctx || !ctx.tag || !Array.isArray(ctx.items) || !ctx.items.length) return null;
  const [source, ...rest] = ctx.items;
  // Resolve/keep: explicit choice wins (an explicit [] resolves
  // nothing — everything sent back); else the context's chip states;
  // else legacy single-tag (resolve the queue tag only, siblings
  // untouched).
  const fromStates = ctx.tagStates ? splitTagStates(ctx.tagStates) : null;
  // Interim hidden chips: every known tag resolves, whatever any
  // prior chip state or explicit keep said.
  const allResolve = TAG_CHIPS_HIDDEN ? [...new Set([
    ctx.tag, ...Object.keys(ctx.tagStates || {}),
    ...(choice.resolve_tags || []), ...(choice.keep_tags || []),
  ].filter(Boolean))] : null;
  return {
    tag: ctx.tag,
    source: itemRef(source),
    also_clear: rest.map(itemRef),
    saved: savedRef ? itemRef(savedRef) : null,
    destination: choice.destination || 'clear',
    promote_tag: choice.promote_tag || null,
    set_id: choice.set_id || null,
    set_name: choice.set_name || null,
    resolve_tags: allResolve || (choice.resolve_tags !== undefined
      ? [...choice.resolve_tags]
      : (fromStates ? fromStates.resolve : [ctx.tag])),
    keep_tags: TAG_CHIPS_HIDDEN ? [] : (choice.keep_tags !== undefined
      ? [...choice.keep_tags]
      : (fromStates ? fromStates.keep : [])),
  };
}

// ── resolve/keep chip states (2026-12-17 queue panel) ───────────────────

// Default: resolve ALL tags on the item (finishing means done with
// the image; tap a chip to keep that queue for remaining work). A
// prior explicit choice for a tag wins over the default. The current
// queue tag is always present even if a stale read omitted it.
export function defaultTagStates(tags, currentTag, prior = {}) {
  const all = [...new Set([...(tags || []), currentTag].filter(Boolean))];
  const states = {};
  for (const t of all) {
    states[t] = !TAG_CHIPS_HIDDEN && prior && prior[t] === 'keep'
      ? 'keep' : 'resolve';
  }
  return states;
}

export function toggleTagState(states, tag) {
  const next = { ...(states || {}) };
  next[tag] = next[tag] === 'keep' ? 'resolve' : 'keep';
  return next;
}

export function splitTagStates(states) {
  const resolve = [], keep = [];
  for (const [tag, state] of Object.entries(states || {})) {
    (state === 'keep' ? keep : resolve).push(tag);
  }
  return { resolve, keep };
}

// Still needs work (any tag kept queued) = no promote, anywhere:
// destination prompt, Save-to-Library action, and the server all
// enforce the same gate.
export function canPromoteQueue(states) {
  return splitTagStates(states).keep.length === 0;
}

// Which file a finish acts on: the just-saved file, else the last
// file saved inside this queue context (a Save New deferred with
// Not yet must not promote the ORIGINAL on the later finish — the
// 2026-12-17 wrong-file bug), else the queue item itself.
export function finishSavedRef(ctx, savedRef) {
  if (savedRef && savedRef.path) return itemRef(savedRef);
  if (ctx?.lastSavedRef?.path) return itemRef(ctx.lastSavedRef);
  if (ctx?.items?.[0]?.path) return itemRef(ctx.items[0]);
  return null;
}

// Pure: which listing keys survive an active-tag filter. A key survives
// when EVERY active tag is on it (AND — stated, not implied). Kept for
// callers/tests; the permanent chip-row filter itself is gone — the
// queue drawer is the universal view now.
export function filterKeys(keys, activeTags, tagsByKey) {
  const active = [...activeTags || []];
  if (!active.length) return keys;
  return keys.filter(k => {
    const have = new Set(tagsByKey.get(k) || []);
    return active.every(t => have.has(t));
  });
}

// Pure: Studio save-time check. Lineage paths -> unique tags in stable
// (named-set) order. Empty lineage = empty result = zero save-flow UI.
const NAME_ORDER = Object.fromEntries(FALLBACK_NAMES.map((n, i) => [n, i]));
export function collectLineageTags(tagsByPath) {
  const uniq = new Set();
  for (const tags of tagsByPath.values()) for (const t of tags || []) uniq.add(t);
  return [...uniq].sort((a, b) => (NAME_ORDER[a] ?? 99) - (NAME_ORDER[b] ?? 99) || a.localeCompare(b));
}

// ── API ─────────────────────────────────────────────────────────────────

export async function fetchNames() {
  try {
    const r = await fetch('/api/worktags/names');
    if (r.ok) {
      const d = await r.json();
      if (Array.isArray(d.names) && d.names.length) return d.names;
    }
  } catch { /* fall through */ }
  return [...FALLBACK_NAMES];
}

export async function addTagName(name) {
  const r = await fetch('/api/worktags/names', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `add tag failed: ${r.status}`);
  return r.json();   // {name, created, names}
}

// One round trip for a view or the Studio save check. `qual` is
// {bank, root} (or a bare bank string, legacy): the view's own
// bank/root, so a same-rel file in another root never answers for it
// (bank-blind batch bug). Missing/unresolvable paths come back with
// [] plus the server's `unresolved` marker. On HTTP failure this
// THROWS so callers can distinguish "no tags" from "read failed" — a
// failed read must never be silently treated as an empty tag list
// (work-tag erasure, 2026-12-12).
export async function fetchTagsBatch(paths, qual = null) {
  const { bank, root } = typeof qual === 'string'
    ? { bank: qual, root: null } : (qual || {});
  // .flat(): callers pass rest-args through resolveWorkTagCarry — a nested
  // lineage array once rode through as a non-string row and 422'd the save
  // (2026-12-13). Flatten one level so the wire body is always list[str].
  const list = [...new Set(paths.flat().filter(Boolean))];
  if (!list.length) return new Map();
  const r = await fetch('/api/worktags/batch', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paths: list, bank: bank || null, root: root || null }) });
  if (!r.ok) throw new Error(`batch read failed: ${r.status}`);
  const d = await r.json();
  return new Map((d.results || []).map(x => [x.path,
    { tags: x.tags || [], unresolved: !!x.unresolved }]));
}

export function tagsOfBatch(batchMap, path) {
  const v = batchMap.get(path);
  return v ? (Array.isArray(v) ? v : v.tags) : [];
}

export async function fetchTagsOne(path, bank, root) {
  const q = new URLSearchParams({ path });
  if (bank) q.set('bank', bank);
  if (root) q.set('root', root);
  const r = await fetch(`/api/worktags?${q}`);
  if (!r.ok) throw new Error(`tag read failed: ${r.status}`);
  return (await r.json()).tags || [];
}

// Merge-on-write (work-tag erasure fix, 2026-12-12): immediately before
// writing, re-fetch the path's current tags via the SINGLE get endpoint —
// never the batch cache — and union with the intended list client-side.
// A stale batch read can then never produce an erasing write, and the
// server ALSO unions (set default merge) as a second layer.
export async function setTags(path, tags, bank, root) {
  let intended = tags;
  try {
    const cur = await fetchTagsOne(path, bank, root);
    intended = [...new Set([...cur, ...tags])];
  } catch { /* server merge is the backstop */ }
  const r = await fetch('/api/worktags', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, tags: intended, bank: bank || null, root: root || null }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `set failed: ${r.status}`);
}

export async function removeTag(path, tag, bank, root) {
  const r = await fetch('/api/worktags', {
    method: 'DELETE', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path, tag, bank: bank || null, root: root || null }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `remove failed: ${r.status}`);
}

// Rename a tag (Settings, 2026-12-19). merge=true is the explicit
// opt-in for renaming onto an existing tag (the two queues merge);
// without it the server answers 409 and nothing changes.
export async function renameTagName(from, to, merge = false) {
  const r = await fetch('/api/worktags/names/rename', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from, to, merge }) });
  if (!r.ok) {
    const err = new Error(((await r.json().catch(() => ({}))).detail)
      || `rename failed: ${r.status}`);
    err.status = r.status;
    throw err;
  }
  return r.json();   // {from, to, merged, renamed, names, counts}
}

// Local state follows a rename: the last added set and any live
// queue context (tag + chip-state keys) remap in place, so quick
// tagging and an in-progress queue keep pointing at the same tag.
export function applyTagRenameLocal(from, to) {
  const set = getLastTagSet();
  if (set.includes(from)) {
    setLastTagSet(set.map(t => (t === from ? to : t)));
  }
  const ctx = getQueueContext();
  if (ctx && (ctx.tag === from
      || Object.prototype.hasOwnProperty.call(ctx.tagStates || {}, from))) {
    const tagStates = {};
    for (const [t, state] of Object.entries(ctx.tagStates || {})) {
      tagStates[t === from ? to : t] = state;
    }
    setQueueContext({ ...ctx, tag: ctx.tag === from ? to : ctx.tag, tagStates });
  }
}

export async function fetchQueues() {
  const r = await fetch('/api/worktags/queues');
  if (!r.ok) throw new Error(`queues failed: ${r.status}`);
  return r.json();   // {queues:[{tag,count}], total}
}

export async function fetchQueue(tag) {
  const r = await fetch(`/api/worktags/queue?tag=${encodeURIComponent(tag)}`);
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `queue failed: ${r.status}`);
  return r.json();   // {tag, count, items}
}

export async function clearQueueItem(tag, item) {
  const r = await fetch('/api/worktags/queue/clear', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tag, ...itemRef(item) }) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `clear failed: ${r.status}`);
  return r.json();
}

// ── queue context ───────────────────────────────────────────────────────

export function setQueueContext(ctx, storage = store('session')) {
  if (ctx && TAG_CHIPS_HIDDEN && ctx.tagStates) {
    ctx = { ...ctx, tagStates: defaultTagStates(
      Object.keys(ctx.tagStates), ctx.tag) };
  }
  try {
    if (ctx) storage?.setItem(CTX_KEY, JSON.stringify(ctx));
    else storage?.removeItem(CTX_KEY);
  } catch { /* private mode: context lives for this call only */ }
  return ctx;
}
export function getQueueContext(storage = store('session')) {
  try {
    const raw = storage?.getItem(CTX_KEY);
    let ctx = raw ? JSON.parse(raw) : null;
    if (ctx && TAG_CHIPS_HIDDEN && ctx.tagStates) {
      ctx = { ...ctx, tagStates: defaultTagStates(
        Object.keys(ctx.tagStates), ctx.tag) };
    }
    return (ctx && ctx.tag && Array.isArray(ctx.items)) ? ctx : null;
  } catch { return null; }
}
export function clearQueueContext(storage = store('session')) {
  setQueueContext(null, storage);
}

// Merge one field into the STORED context (chip toggles and saved-ref
// remembers must never resurrect a cleared context or clobber a
// newer one with a stale whole-object write). Applies only when the
// stored context is the same queue item; the passed object is
// mutated either way so the caller's copy stays current.
function updateStoredContext(ctx, patch, storage = store('session')) {
  if (!ctx) return ctx;
  Object.assign(ctx, patch);
  const stored = getQueueContext(storage);
  if (stored && stored.tag === ctx.tag
      && itemKey(stored.items[0]) === itemKey(ctx.items?.[0])) {
    setQueueContext({ ...stored, ...patch }, storage);
  }
  return ctx;
}

// Remember the last file saved inside this context, across Not-yet
// deferrals (session-persisted with the context). Updated on every
// save in context; Finish without saving then acts on this file.
export function rememberSavedRef(ctx, savedRef, storage = store('session')) {
  if (!ctx || !savedRef?.path) return ctx;
  return updateStoredContext(ctx, { lastSavedRef: itemRef(savedRef) }, storage);
}

export function persistTagStates(ctx, states, storage = store('session')) {
  if (!ctx) return ctx;
  return updateStoredContext(ctx, { tagStates: { ...states } }, storage);
}

// ALL work tags on the context item(s), unioned (FaceCycle family
// batches carry several items). A failed read degrades to the
// current queue tag only and says so (ok:false) — sibling tags are
// then untouched by the finish, never silently resolved.
export async function loadTagStates(ctx) {
  if (!ctx) return { tags: [], states: {}, ok: false };
  const found = [];
  let ok = true;
  const reads = await Promise.allSettled((ctx.items || []).map(it =>
    fetchTagsOne(it.path, it.bank, it.root)));
  for (const r of reads) {
    if (r.status === 'fulfilled') {
      for (const t of r.value) if (!found.includes(t)) found.push(t);
    } else ok = false;
  }
  // Current queue first (highlighted chip), siblings in read order.
  const tags = [ctx.tag, ...found.filter(t => t !== ctx.tag)];
  const states = defaultTagStates(tags, ctx.tag, ctx.tagStates || {});
  persistTagStates(ctx, states);
  return { tags, states, ok };
}

// Open one queue item in Studio or FaceCycle, carrying queue context.
// Studio: primary-gallery items open by path (lineage intact); other
// roots/banks open path-less (the receiver bounds a working copy via
// /api/filters/store) so a same-rel file in the primary root can
// never be edited by mistake. FaceCycle: the existing handoff, with
// provenance kind/bank so Replace-sources writes back to the right
// root. Returns the context.
export function openQueueItem(item, { tag, route }) {
  const ctx = { tag, route, items: [itemRef(item)],
                name: item.name || item.path.split('/').pop(),
                openedAt: Date.now(),
                // Seed chips from the queue row's known tags
                // (resolve-all default); the panel re-reads live.
                tagStates: defaultTagStates(item.tags || [], tag) };
  setQueueContext(ctx);
  if (route === 'facecycle') {
    window.dispatchEvent(new CustomEvent('ellieedit:activate',
      { detail: { name: 'facecycle' } }));
    window.dispatchEvent(new CustomEvent('ellieedit:facecycle-handoff', {
      detail: {
        urls: [item.file_url], names: [ctx.name], source: 'Work queue',
        queueContext: ctx,
        provenance: {
          kind: item.root === 'dupe' ? 'dupe'
            : item.root === 'library' ? 'library' : 'gallery',
          bank: item.bank || null, family: null, paths: [item.path],
        },
      } }));
  } else {
    window.dispatchEvent(new CustomEvent('ellieedit:activate',
      { detail: { name: 'studio' } }));
    const primary = item.root === 'gallery'
      && (!item.bank || item.bank === 'primary');
    window.dispatchEvent(new CustomEvent('ellieedit:studio-set-working', {
      detail: primary
        ? { path: item.path, name: ctx.name, source: 'WorkQueue' }
        : { url: item.file_url, name: ctx.name, source: 'WorkQueue' },
    }));
  }
  window.dispatchEvent(new CustomEvent('ellieedit:workqueue-context',
    { detail: { ctx } }));
  return ctx;
}

// Advance to the next item in the context's queue (same route), or
// clear the context when the queue is drained. Returns the next item
// or null.
export async function advanceQueue(ctx) {
  if (!ctx) return null;
  const { items } = await fetchQueue(ctx.tag);
  const next = nextQueueItem(items, ctx);
  if (!next) {
    clearQueueContext();
    window.dispatchEvent(new CustomEvent('ellieedit:workqueue-context',
      { detail: { ctx: null } }));
    return null;
  }
  openQueueItem(next, { tag: ctx.tag, route: ctx.route });
  return next;
}

// ── picker (bottom sheet) ───────────────────────────────────────────────

// Per-image picker: toggle chips (carried = filled ✓, tap toggles
// off, no confirm), last-used marked, type-to-create a new tag
// (registry + apply in one tap), sticky-mode switch. Bottom sheet on
// every viewport: thumb-reachable, no permanent sleeve height.
// Current tags are re-fetched fresh on open — a stale cache can never
// show the wrong toggle state. onChanged(tags) after each change;
// onNamesChanged(names) after a creation.
export async function openTagPicker({ path, bank, root, names, current,
                                      onChanged, onNamesChanged }) {
  let have = new Set(current || []);
  let nameList = [...(names || FALLBACK_NAMES)];
  const overlay = document.createElement('div');
  overlay.className = 'wt-picker-overlay';
  overlay.style.cssText = 'position:fixed;inset:0;z-index:400;background:rgba(8,8,16,0.7);' +
    'display:flex;align-items:flex-end;justify-content:center;';
  const sheet = document.createElement('div');
  sheet.setAttribute('role', 'dialog');
  sheet.setAttribute('aria-label', 'Work tags');
  sheet.style.cssText = 'background:#2d2d44;border:1px solid #5a5a7a;' +
    'border-radius:16px 16px 0 0;padding:16px 16px calc(16px + env(safe-area-inset-bottom));' +
    'width:min(100vw,560px);max-height:85dvh;overflow-y:auto;box-sizing:border-box;' +
    'box-shadow:0 -10px 30px rgba(0,0,0,.6);';
  const title = document.createElement('div');
  title.textContent = `🏷 Work tags — ${String(path).split('/').pop()}`;
  title.style.cssText = 'font-size:15px;font-weight:600;margin-bottom:4px;color:#e0e0f0;';
  const hint = document.createElement('div');
  const hintBase = 'Tap a tag to add it to its queue; tap again to remove. ' +
    'T applies the last added tag set without opening this sheet.';
  hint.textContent = hintBase;
  hint.style.cssText = 'font-size:12px;color:#8a8aaa;margin-bottom:12px;';
  const pickerRow = document.createElement('div');
  pickerRow.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;';
  // Optimistic UI (2026-12-19): taps render instantly, the server
  // resolves async, failures roll back visibly in the hint. `dirty`
  // stops the open-time fresh read from overwriting a tap that
  // landed before it answered.
  let dirty = false;
  // Last-set accumulation for THIS sheet (see quickTagPlan): adds
  // accumulate, removing a just-added tag shrinks the set, and an
  // emptied set restores whatever was last before the sheet opened.
  const prevLastSet = getLastTagSet();
  let sessionAdded = [];
  const syncLastSet = () => setLastTagSet(
    sessionAdded.length ? sessionAdded : prevLastSet);
  const showError = msg => {
    hint.textContent = `⚠ ${msg} — rolled back.`;
    hint.style.color = '#ff9a9a';
  };
  const clearError = () => { hint.textContent = hintBase; hint.style.color = '#8a8aaa'; };

  const render = () => {
    const lastSet = getLastTagSet();
    pickerRow.replaceChildren();
    for (const name of nameList) {
      const on = have.has(name);
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.tag = name;
      b.setAttribute('aria-pressed', String(on));
      // "Last" indicator (2026-12-19): a yellow highlight, NO text
      // change — the old last-suffix changed the button's width
      // and made the row jump whenever the last tag moved. Border
      // stays 1px and the ring is an inset shadow, so highlighting
      // is layout-neutral in both states.
      const isLast = lastSet.includes(name);
      b.dataset.last = isLast ? '1' : '';
      b.title = isLast ? `${name} — in the last added set (T applies the set)` : name;
      b.textContent = `${on ? '✓ ' : '+ '}${name}`;
      b.style.cssText = 'min-height:48px;min-width:48px;font-size:14px;cursor:pointer;' +
        'border-radius:10px;padding:8px 14px;' + (on
          ? 'background:#5b4a8a;border:1px solid #9a7adf;color:#fff;'
          : 'background:#22223a;border:1px solid #4a4a6c;color:#e0e0f0;')
        + (isLast ? 'border-color:#ffd23f;box-shadow:inset 0 0 0 2px #ffd23f;' : '');
      b.addEventListener('click', async () => {
        const plan = togglePlan([...have], name);
        // Instant UI first; the write resolves behind it.
        dirty = true;
        have = new Set(plan.next);
        if (plan.action === 'add') {
          if (!sessionAdded.includes(name)) sessionAdded.push(name);
        } else {
          sessionAdded = sessionAdded.filter(t => t !== name);
        }
        syncLastSet();
        render();
        if (onChanged) onChanged([...have]);
        try {
          if (plan.action === 'remove') {
            // No confirm (Alexander, 2026-12-11): removal is one tap.
            await removeTag(path, name, bank, root);
          } else {
            await setTags(path, plan.next, bank, root);
          }
          clearError();
        } catch (err) {
          have = new Set(rollbackToggle([...have], name, plan.action));
          if (plan.action === 'add') {
            sessionAdded = sessionAdded.filter(t => t !== name);
          } else if (have.has(name) && !sessionAdded.includes(name)) {
            sessionAdded.push(name);
          }
          syncLastSet();
          render();
          if (onChanged) onChanged([...have]);
          showError(`tag failed: ${err.message}`);
        }
      });
      pickerRow.appendChild(b);
    }
  };
  render();
  // Fresh toggle state, root/bank-qualified; a failed read keeps the
  // caller's state and says so in the hint rather than lying empty.
  fetchTagsOne(path, bank, root).then(tags => {
    if (dirty) return;   // a tap already landed; its state wins
    have = new Set(tags); render();
    if (onChanged) onChanged([...have]);
  }).catch(() => { if (!dirty) hint.textContent += ' (could not re-read current tags)'; });

  // Type-to-create: new name -> registry -> applied to this image.
  const createRow = document.createElement('div');
  createRow.style.cssText = 'display:flex;gap:8px;margin-top:14px;';
  const input = document.createElement('input');
  input.placeholder = 'New tag… (e.g. Faces)';
  input.maxLength = 40;
  input.style.cssText = 'flex:1;min-height:48px;font-size:16px;background:#22223a;' +
    'color:#e0e0f0;border:1px solid #4a4a6c;border-radius:10px;padding:8px 12px;box-sizing:border-box;';
  const addBtn = document.createElement('button');
  addBtn.type = 'button';
  addBtn.textContent = '＋ Create + tag';
  addBtn.className = 'ee-btn primary';
  addBtn.style.cssText = 'min-height:48px;';
  const create = async () => {
    const v = normalizeTagName(input.value);
    if (!v.ok) { alert(v.error); return; }
    // Optimistic: the chip appears + applies instantly under the
    // typed spelling; the registry's canonical spelling (case-
    // insensitive dedupe) swaps in when it answers. Rollback
    // removes the chip/assignment and restores the typed text.
    const existing = nameList.find(n => n.toLowerCase() === v.name.toLowerCase());
    const optimisticName = existing || v.name;
    const wasCarried = have.has(optimisticName);
    dirty = true;
    if (!existing) {
      nameList = [...nameList, v.name];
      if (onNamesChanged) onNamesChanged(nameList);
    }
    have.add(optimisticName);
    if (!sessionAdded.includes(optimisticName)) sessionAdded.push(optimisticName);
    syncLastSet();
    input.value = '';
    render();
    if (onChanged) onChanged([...have]);
    let createdNames = null;
    try {
      const d = await addTagName(v.name);
      createdNames = d.names;
      nameList = d.names;
      if (onNamesChanged) onNamesChanged(nameList);
      if (d.name !== optimisticName) {
        have.delete(optimisticName);
        have.add(d.name);
        sessionAdded = sessionAdded.map(t => (t === optimisticName ? d.name : t));
        syncLastSet();
      }
      if (!wasCarried) await setTags(path, [...have], bank, root);
      render();
      if (onChanged) onChanged([...have]);
      clearError();
    } catch (err) {
      // A name the registry did create stays listed; only the
      // assignment (and a never-created optimistic chip) rolls back.
      nameList = createdNames || nameList.filter(n => n !== v.name);
      if (onNamesChanged) onNamesChanged(nameList);
      if (!wasCarried) {
        have.delete(optimisticName);
        for (const n of [...have]) {
          if (n.toLowerCase() === v.name.toLowerCase()) have.delete(n);
        }
      }
      sessionAdded = sessionAdded.filter(
        t => t.toLowerCase() !== v.name.toLowerCase());
      syncLastSet();
      input.value = v.name;
      render();
      if (onChanged) onChanged([...have]);
      showError(`create tag failed: ${err.message}`);
    }
  };
  addBtn.addEventListener('click', create);
  input.addEventListener('keydown', e => { if (e.key === 'Enter') create(); });
  createRow.append(input, addBtn);

  // Sticky switch: while on, T / the viewer repeat button applies the
  // last added tag set AND advances to the next image (succession).
  const stickyRow = document.createElement('label');
  stickyRow.style.cssText = 'display:flex;align-items:center;gap:10px;min-height:48px;' +
    'font-size:13px;color:#e0e0f0;cursor:pointer;margin-top:6px;';
  const stickyBox = document.createElement('input');
  stickyBox.type = 'checkbox';
  stickyBox.checked = getSticky();
  stickyBox.style.cssText = 'width:22px;height:22px;';
  stickyBox.addEventListener('change', () => setSticky(stickyBox.checked));
  stickyRow.append(stickyBox,
    document.createTextNode('Sticky: T applies the last added tag set and advances to the next image'));

  const closeBar = document.createElement('div');
  closeBar.style.cssText = 'display:flex;justify-content:flex-end;margin-top:8px;';
  const done = document.createElement('button');
  done.type = 'button';
  done.textContent = 'Done';
  done.className = 'ee-btn primary';
  done.style.cssText = 'min-height:48px;min-width:96px;';
  done.addEventListener('click', () => overlay.remove());
  closeBar.appendChild(done);

  sheet.append(title, hint, pickerRow, createRow, stickyRow, closeBar);
  overlay.appendChild(sheet);
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });
  overlay.addEventListener('keydown', e => { if (e.key === 'Escape') overlay.remove(); });
  document.body.appendChild(overlay);
  return overlay;
}

// ── queue panel (Gallery drawer) ────────────────────────────────────────

// Renders into host: queue list with counts; selecting a queue lists
// its items (thumb, name, root/bank, sibling tags) with per-item
// Studio / FaceCycle open buttons and a manual ✕ clear. Universal —
// the server fold, not the loaded grid. onChanged() fires after a
// clear so the host can refresh badges/caches.
export function renderQueuePanel(host, { onChanged, onClose } = {}) {
  let selected = null;
  host.innerHTML = '';
  const wrap = document.createElement('div');
  wrap.className = 'wt-queuepanel';
  wrap.style.cssText = 'padding:10px 14px;display:flex;flex-direction:column;gap:10px;';
  const head = document.createElement('div');
  head.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;';
  const title = document.createElement('b');
  title.textContent = '🏷 Work queues';
  title.style.cssText = 'font-size:14px;color:#e0e0f0;';
  const sub = document.createElement('span');
  sub.textContent = 'every tagged image, all folders & banks';
  sub.style.cssText = 'font-size:12px;color:#8a8aaa;';
  const refreshBtn = document.createElement('button');
  refreshBtn.type = 'button'; refreshBtn.className = 'ee-btn';
  refreshBtn.textContent = '↻ Refresh';
  refreshBtn.style.cssText = 'min-height:44px;margin-left:auto;';
  head.append(title, sub, refreshBtn);
  if (onClose) {
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button'; closeBtn.className = 'ee-btn';
    closeBtn.textContent = '✕ Close';
    closeBtn.title = 'Close queues — back to Gallery';
    closeBtn.style.cssText = 'min-height:44px;min-width:44px;';
    closeBtn.addEventListener('click', onClose);
    head.appendChild(closeBtn);
  }
  const chips = document.createElement('div');
  chips.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;';
  const list = document.createElement('div');
  // Square cards (2026-12-17): larger previews in a grid — tiny thumbs
  // in long rows made a 515-deep queue unscannable.
  list.className = 'wt-queuegrid';
  list.style.cssText = 'display:grid;gap:10px;'
    + 'grid-template-columns:repeat(auto-fill,minmax(190px,1fr));';
  wrap.append(head, chips, list);
  host.appendChild(wrap);

  let queuesData = null;

  function paintChips() {
    chips.replaceChildren();
    if (!queuesData) return;
    for (const q of queuesData.queues) {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.queue = q.tag;
      b.textContent = `${q.tag} (${q.count})`;
      const on = q.tag === selected;
      b.style.cssText = 'min-height:48px;font-size:14px;cursor:pointer;border-radius:10px;' +
        'padding:8px 14px;' + (on
          ? 'background:#5b4a8a;border:1px solid #9a7adf;color:#fff;'
          : 'background:#22223a;border:1px solid #4a4a6c;color:#e0e0f0;');
      // W-5 (UX audit 2026-12-17): chip taps repaint locally and refetch
      // only the selected queue's items — never the whole queues list.
      b.addEventListener('click', () => { selected = q.tag; paintChips(); renderItems(); });
      chips.appendChild(b);
    }
  }

  async function refresh() {
    try { queuesData = await fetchQueues(); }
    catch (err) {
      chips.replaceChildren();
      list.textContent = `queues unavailable (${err.message})`;
      return;
    }
    paintChips();
    if (!selected) {
      const first = queuesData.queues.find(q => q.count > 0) || queuesData.queues[0];
      selected = first ? first.tag : null;
      if (selected) paintChips();
    }
    await renderItems();
  }

  async function renderItems() {
    list.replaceChildren();
    if (!selected) return;
    let data;
    try { data = await fetchQueue(selected); }
    catch (err) { list.textContent = `queue unavailable (${err.message})`; return; }
    if (!data.items.length) {
      const empty = document.createElement('div');
      empty.textContent = `Nothing in the ${selected} queue — tag images with 🏷 Tag… while browsing.`;
      empty.style.cssText = 'font-size:13px;color:#8a8aaa;padding:6px 0;';
      list.appendChild(empty);
      return;
    }
    // In-progress pin (preserved): live queue context, else the
    // session snapshot's queue after a refresh. Pins first + badge.
    let progKey = inProgressKey(getQueueContext());
    if (!progKey) {
      try {
        const snap = await fetch('/api/foxden/session').then(r => r.ok ? r.json() : null);
        progKey = inProgressKey(snap && snap.queue);
      } catch { /* pin is best-effort */ }
    }
    const items = [...data.items].sort((a, b) =>
      (itemKey(b) === progKey) - (itemKey(a) === progKey));
    let openCard = null;   // one overlay open at a time
    let armed = null;      // {key, at, btn, timer} clear arm state
    const disarm = () => {
      if (!armed) return;
      clearTimeout(armed.timer);
      armed.btn.textContent = '✕ Clear';
      armed.btn.dataset.armed = '';
      armed = null;
    };
    for (const item of items) {
      // Thumbnail-only square card (2026-12-18): click reveals the
      // overlay ON the thumbnail — filename, tags, Studio/FaceCycle/
      // Info/Clear. Nothing else competes with the image.
      const card = document.createElement('div');
      card.className = 'wt-queueitem wt-queuecard';
      const inProg = itemKey(item) === progKey;
      card.style.cssText = 'position:relative;aspect-ratio:1;border-radius:10px;'
        + 'overflow:hidden;background:#1a1a2e;cursor:pointer;'
        + (inProg ? 'border:2px solid #4a8a5e;' : 'border:1px solid #2a2a44;');
      if (item.thumb_url && item.exists) {
        const im = document.createElement('img');
        im.src = item.thumb_url; im.alt = item.name; im.loading = 'lazy';
        im.style.cssText = 'width:100%;height:100%;object-fit:cover;display:block;';
        card.appendChild(im);
      } else {
        const miss = document.createElement('div');
        miss.textContent = item.exists ? item.name : '⚠ missing file';
        miss.style.cssText = 'padding:10px;font-size:12px;color:#c8a24a;word-break:break-all;';
        card.appendChild(miss);
      }
      if (inProg) {
        const badge = document.createElement('div');
        badge.className = 'wt-inprogress';
        badge.textContent = '▶ in progress in Studio';
        badge.style.cssText = 'position:absolute;top:6px;left:6px;z-index:2;'
          + 'background:rgba(20,50,30,.88);border:1px solid #4a8a5e;color:#c8f0d4;'
          + 'font-size:11px;border-radius:999px;padding:2px 8px;';
        card.appendChild(badge);
      }
      const overlay = document.createElement('div');
      overlay.className = 'wt-queueoverlay';
      overlay.hidden = true;
      overlay.style.cssText = 'position:absolute;inset:0;z-index:3;'
        + 'background:rgba(10,10,22,.86);display:none;flex-direction:column;'
        + 'gap:6px;padding:10px;overflow-y:auto;box-sizing:border-box;';
      const nm = document.createElement('div');
      nm.textContent = item.name + (item.exists ? '' : ' · missing file');
      nm.style.cssText = 'font-size:13px;font-weight:600;color:#fff;word-break:break-all;';
      const tagLine = document.createElement('div');
      tagLine.textContent = item.tags.map(t => `🏷 ${t}`).join('  ');
      tagLine.style.cssText = 'font-size:11px;color:#b8a8e0;word-break:break-all;';
      overlay.append(nm, tagLine);
      const info = document.createElement('div');
      info.className = 'wt-queueinfo';
      info.hidden = true;
      const rootLabel = item.root === 'gallery'
        ? (item.bank_label || 'Gallery') : item.root;
      const when = item.mtime
        ? new Date(item.mtime * 1000).toLocaleString() : 'unknown';
      info.style.cssText = 'font-size:11px;color:#c8c8e8;line-height:1.6;word-break:break-all;';
      const infoLines = [
        `Location: ${rootLabel} · ${item.path}`,
        `Modified: ${when}`,
        `Status: ${item.exists ? 'present' : 'missing file'}`
          + (item.writable ? ' · writable' : ' · read-only'),
      ];
      for (const line of infoLines) {
        const d = document.createElement('div'); d.textContent = line;
        info.appendChild(d);
      }
      if (item.root === 'gallery' || item.root === 'library') {
        const link = document.createElement('button');
        link.type = 'button'; link.className = 'ee-btn';
        link.textContent = item.root === 'gallery'
          ? '📁 Open in Gallery' : '📚 Open in Library';
        link.style.cssText = 'min-height:44px;margin-top:4px;';
        link.addEventListener('click', e => {
          e.stopPropagation();
          window.dispatchEvent(new CustomEvent('ellieedit:activate',
            { detail: { name: item.root } }));
          window.dispatchEvent(new CustomEvent(
            item.root === 'gallery' ? 'ellieedit:gallery-open' : 'ellieedit:library-open',
            { detail: { path: item.path, bank: item.bank || 'primary' } }));
        });
        info.appendChild(link);
      }
      const mkBtn = (label, titleText, fn, disabled) => {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'ee-btn'; b.textContent = label;
        b.title = titleText; b.disabled = !!disabled;
        b.style.cssText = 'min-height:44px;flex:1 1 44%;';
        b.addEventListener('click', e => { e.stopPropagation(); fn(b); });
        return b;
      };
      const acts = document.createElement('div');
      acts.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;margin-top:auto;';
      acts.append(
        mkBtn('🎨 Studio', 'Open in Studio with queue context',
          () => openQueueItem(item, { tag: selected, route: 'studio' }),
          !item.exists),
        mkBtn('→ FaceCycle', 'Open in FaceCycle with queue context',
          () => openQueueItem(item, { tag: selected, route: 'facecycle' }),
          !item.exists),
        mkBtn('ℹ Info', 'Metadata and location link',
          () => { info.hidden = !info.hidden; }),
        mkBtn('✕ Clear', `Remove from the ${selected} queue — click twice to confirm`,
          async (btn) => {
            if (clearArmAction(armed, itemKey(item), Date.now()) === 'arm') {
              disarm();
              btn.textContent = 'Really clear? ✓';
              btn.dataset.armed = '1';
              armed = { key: itemKey(item), at: Date.now(), btn,
                        timer: setTimeout(disarm, CLEAR_ARM_MS) };
              return;
            }
            disarm();
            try {
              await clearQueueItem(selected, item);
              if (onChanged) onChanged(selected, item);
              refresh();
            } catch (err) { alert(`clear failed: ${err.message}`); }
          }),
      );
      overlay.append(info, acts);
      card.appendChild(overlay);
      card.addEventListener('click', () => {
        const opening = overlay.hidden;
        if (openCard && openCard !== overlay) {
          openCard.hidden = true; openCard.style.display = 'none';
        }
        disarm();
        overlay.hidden = !opening;
        overlay.style.display = opening ? 'flex' : 'none';
        openCard = opening ? overlay : null;
      });
      list.appendChild(card);
    }
  }

  refreshBtn.addEventListener('click', refresh);
  refresh();
  return { refresh };
}

// ── queue banner + finish panel (Studio / FaceCycle) ────────────────────

// Resolve/keep chips for ALL work tags on the item. Current queue
// highlighted; ✓ resolve (clears at finish) vs ↩ keep queued (sent
// back for remaining work). Tap toggles; state persists in the
// context so every finish path (panel, banner, destination prompt,
// FaceCycle Replace) reads the same choice. Compact (2026-12-17
// screenshot: the current-queue chip overflowed the rail and clipped):
// chips wrap, shrink and ellipsis inside their host — never wider
// than it — with the full tag + state in the title. The current
// queue is a compact "current" marker, not a parenthetical. Phone
// widths bump targets back to 44px in the host modules' media
// queries (Studio/FaceCycle); the prompt sheet keeps 40px chips.
function renderTagChips(host, ctx, states, onChange) {
  host.innerHTML = ''; if (Array.isArray(host.children)) host.children.length = 0;
  host.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;'
    + 'min-width:0;max-width:100%;box-sizing:border-box;';
  for (const [tag, state] of Object.entries(states)) {
    const keep = state === 'keep';
    const current = tag === ctx.tag;
    const b = document.createElement('button');
    b.type = 'button';
    b.dataset.queueTag = tag;
    b.dataset.state = state;
    b.setAttribute('aria-pressed', String(keep));
    b.title = (current ? `${tag} (current queue)` : tag) + (keep
      ? ': kept queued — still needs work, sent back at finish. Tap to resolve instead.'
      : ': resolved at finish — cleared from its queue. Tap to keep it queued.');
    const chipLabel = document.createElement('span');
    chipLabel.className = 'wt-chiplabel';
    chipLabel.textContent = `${keep ? '↩' : '✓'} ${tag} · ${keep ? 'keep queued' : 'resolve'}`;
    chipLabel.style.cssText = 'min-width:0;overflow:hidden;'
      + 'text-overflow:ellipsis;white-space:nowrap;';
    b.appendChild(chipLabel);
    if (current) {
      const marker = document.createElement('span');
      marker.className = 'wt-chipcurrent';
      marker.textContent = 'current';
      marker.style.cssText = 'flex:none;font-size:9.5px;letter-spacing:.06em;'
        + 'text-transform:uppercase;border:1px solid #9a7adf;'
        + 'border-radius:999px;padding:1px 6px;color:#e6dbff;';
      b.appendChild(marker);
    }
    b.style.cssText = 'display:inline-flex;align-items:center;gap:6px;'
      + 'min-height:40px;max-width:100%;min-width:0;box-sizing:border-box;'
      + 'font-size:12.5px;cursor:pointer;'
      + 'border-radius:999px;padding:6px 10px;'
      + (keep
        ? 'background:#3a2f1e;border:1px solid #c8a24a;color:#ffe2a8;'
        : 'background:#24382a;border:1px solid #4a8a5e;color:#c8f0d4;')
      + (current ? 'box-shadow:0 0 0 2px #9a7adf inset;font-weight:700;' : '');
    b.addEventListener('click', () => {
      const next = toggleTagState(states, tag);
      persistTagStates(ctx, next);
      renderTagChips(host, ctx, next, onChange);
      if (onChange) onChange(next);
    });
    host.appendChild(b);
  }
}

function queueNavButtons({ report, refresh }) {
  const nextBtn = document.createElement('button');
  nextBtn.type = 'button'; nextBtn.className = 'ee-btn';
  nextBtn.textContent = 'Next ▸';
  nextBtn.title = 'Next in queue — skip this item, it stays queued';
  nextBtn.ariaLabel = 'Next in queue';
  nextBtn.style.cssText = 'min-height:36px;padding:4px 10px;flex:none;';
  nextBtn.addEventListener('click', async () => {
    const ctx = getQueueContext();
    if (!ctx) return;
    try {
      const next = await advanceQueue(ctx);
      if (!next && report) report(`${ctx.tag} queue drained 🎉`);
      if (refresh) refresh();
    } catch (err) { if (report) report(`next failed: ${err.message}`, true); }
  });
  const exitBtn = document.createElement('button');
  exitBtn.type = 'button'; exitBtn.className = 'ee-btn';
  exitBtn.textContent = '✕ Exit';
  exitBtn.title = 'Exit queue — drop queue context, saves stop clearing queue tags';
  exitBtn.ariaLabel = 'Exit queue';
  exitBtn.style.cssText = 'min-height:36px;padding:4px 10px;flex:none;';
  exitBtn.addEventListener('click', () => {
    clearQueueContext();
    window.dispatchEvent(new CustomEvent('ellieedit:workqueue-context',
      { detail: { ctx: null } }));
    if (refresh) refresh();
  });
  return { nextBtn, exitBtn };
}

// "🏷 from Fix Hands queue · N left" + Next ▸ + ✕ exit. FaceCycle
// only (2026-12-17 header consolidation): Studio's queue info/nav
// rides the Candidates header and its finishes the header Save
// dropdown, so Studio mounts no banner row at all. FaceCycle has
// no candidates header, so its banner carries chips + Finish
// without saving — one finish surface per route, never two
// competing ones. Renders only while a context applies.
export function createQueueBanner({ route, probe, report,
                                    onFinishWithoutSaving,
                                    showChips = false } = {}) {
  const el = document.createElement('div');
  el.className = 'wt-queuebanner';
  // Slim one-line banner (2026-12-17): label ellipsizes, nav stays
  // put — no dead height. FaceCycle's chips row is the only second
  // line, and only there.
  el.style.cssText = 'display:none;flex-direction:column;gap:6px;'
    + 'background:#2a2438;border:1px solid #7a6aaa;border-radius:8px;'
    + 'padding:4px 6px 4px 10px;font-size:13px;color:#e8e0ff;'
    + 'min-width:0;box-sizing:border-box;';
  const topRow = document.createElement('div');
  topRow.style.cssText = 'display:flex;align-items:center;gap:6px;'
    + 'flex-wrap:nowrap;min-width:0;';
  const label = document.createElement('span');
  label.style.cssText = 'flex:1;min-width:0;overflow:hidden;'
    + 'text-overflow:ellipsis;white-space:nowrap;';
  const finishBtn = document.createElement('button');
  finishBtn.type = 'button'; finishBtn.className = 'ee-btn';
  finishBtn.textContent = '✓ Finish without saving';
  finishBtn.title = 'Write nothing; choose a destination for the '
    + 'last-saved (or original) file and clear the resolved queue tags';
  finishBtn.style.cssText = 'min-height:36px;padding:4px 10px;flex:none;';
  finishBtn.style.display = onFinishWithoutSaving ? '' : 'none';
  const chipsHost = document.createElement('div');
  chipsHost.className = 'wt-queuechips';
  // Interim: chips hidden even where the host asked for them.
  chipsHost.style.display = (showChips && !TAG_CHIPS_HIDDEN) ? '' : 'none';
  let chipKey = null;
  const { nextBtn, exitBtn } = queueNavButtons({ report, refresh });
  topRow.appendChild(label);   topRow.appendChild(finishBtn);   topRow.appendChild(nextBtn);   topRow.appendChild(exitBtn);
  el.appendChild(topRow);   el.appendChild(chipsHost);

  async function refresh() {
    const ctx = getQueueContext();
    const p = typeof probe === 'function' ? probe() : (probe || {});
    if (!queueContextApplies(ctx, { route, ...p })) {
      el.style.display = 'none';
      chipKey = null;
      return null;
    }
    el.style.display = 'flex';
    label.textContent = `🏷 from ${ctx.tag} queue`;
    if (showChips && !TAG_CHIPS_HIDDEN) {
      const key = `${ctx.tag}|${ctx.items.map(itemKey).join(',')}`;
      if (key !== chipKey) {
        chipKey = key;
        const { states, ok } = await loadTagStates(ctx);
        // Context may have moved on while reading.
        if (chipKey === key) {
          renderTagChips(chipsHost, ctx, states, null);
          if (!ok && report) {
            report('could not read sibling work tags — only the '
              + 'current queue tag will resolve', true);
          }
        }
      }
    }
    try {
      const q = await fetchQueue(ctx.tag);
      label.textContent = `🏷 from ${ctx.tag} queue · ${q.count} left`;
    } catch { /* label without count beats no banner */ }
    return ctx;
  }
  finishBtn.addEventListener('click', async () => {
    if (!onFinishWithoutSaving) return;
    try { await onFinishWithoutSaving(); } catch (err) {
      if (report) report(`finish failed: ${err.message}`, true);
    }
    refresh();
  });
  window.addEventListener('ellieedit:workqueue-context', refresh);
  refresh();
  return { el, refresh };
}

// Studio queue-mode consolidation (2026-12-17 annotated screenshot):
// the banner row and the rail finish stack are gone. Two pieces:
//   el       — the rail glance: resolve/keep chips + gate note only.
//   headerEl — rides the Candidates header row: queue info
//              (🏷 tag queue · N left), Next/Exit, and the Save ▾
//              dropdown holding every finish (key-numbered,
//              last-used primary first), Not yet, and the
//              destination defaults. The menu opens upward from
//              the header so it never clips under the strip.
// Semantics unchanged: chips default resolve-all, any keep gates
// Library/promote, finish acts on the saved/last-saved file,
// keyboard 1/2/3/4 + N. While a generation runs the dropdown
// closes (setGenerating); a landed candidate leaves it closed —
// the header count/minis carry the news.
export function createQueueSavePanel({ probe, report, onSave,
                                       onFinishWithoutSaving,
                                       canSave } = {}) {
  const el = document.createElement('div');
  el.className = 'wt-queuesavepanel';
  el.style.cssText = 'display:none;flex-direction:column;gap:6px;'
    + 'background:#2a2438;border:1px solid #7a6aaa;border-radius:10px;'
    + 'padding:8px 10px;font-size:13px;color:#e8e0ff;'
    + 'min-width:0;box-sizing:border-box;';
  // Interim hidden chips: no hint, no chips, no gate note — the
  // rail glance renders nothing and takes no space. (Elements kept
  // unappended so the display's return is a small change.)
  const hint = document.createElement('div');
  hint.textContent = 'Tap a tag to keep it queued; ✓ clears at finish.';
  hint.style.cssText = 'font-size:11.5px;color:#b8aee0;';
  const chipsHost = document.createElement('div');
  chipsHost.className = 'wt-queuechips';
  const gateNote = document.createElement('div');
  gateNote.className = 'wt-queuegate';
  gateNote.style.cssText = 'font-size:11.5px;color:#ffe2a8;display:none;';
  if (!TAG_CHIPS_HIDDEN) {
    el.appendChild(hint); el.appendChild(chipsHost);
    el.appendChild(gateNote);
  }

  // ── header piece: queue info + nav + Save dropdown ──
  const headerEl = document.createElement('span');
  headerEl.className = 'wt-queuehead';
  headerEl.style.cssText = 'display:none;align-items:center;gap:6px;'
    + 'flex:1 1 auto;min-width:0;';
  const headLabel = document.createElement('span');
  headLabel.className = 'wt-queuehead-label';
  headLabel.style.cssText = 'flex:1;min-width:0;overflow:hidden;'
    + 'text-overflow:ellipsis;white-space:nowrap;font-size:12.5px;'
    + 'color:#e8e0ff;';
  headerEl.appendChild(headLabel);

  // ── finishes ──
  let lastFinish = lastFinishKind((() => {
    try { return store('local')?.getItem(LAST_FINISH_KEY); }
    catch { return null; }
  })());
  const FINISH_DEFS = {
    over: ['Save over + finish',
      'Overwrite the original file, then choose its destination (key 1)',
      () => onSave('over')],
    new: ['Save new + finish',
      'Save as a new file, then choose its destination (key 2)',
      () => onSave('new')],
    library: ['📚 Save to Library + finish',
      'Save into the Library (promote), then finish the queue item (key 3)',
      () => onSave('library')],
    finish: ['✓ Finish without saving',
      'Write nothing; choose a destination for the last-saved '
      + '(or original) file and clear the resolved queue tags (key 4)',
      () => onFinishWithoutSaving()],
  };
  async function runFinish(kind) {
    closeMenu();
    lastFinish = kind;
    try { store('local')?.setItem(LAST_FINISH_KEY, kind); } catch { /* best-effort */ }
    try { await FINISH_DEFS[kind][2](); } catch (err) {
      if (report) report(`finish failed: ${err.message}`, true);
    }
    refresh();
  }

  // Save ▾ dropdown: upward-opening menu, primary finish first.
  const dropWrap = document.createElement('span');
  dropWrap.className = 'wt-queuesavedrop';
  dropWrap.style.cssText = 'position:relative;flex:none;';
  const saveBtn = document.createElement('button');
  saveBtn.type = 'button'; saveBtn.className = 'ee-btn primary';
  saveBtn.dataset.queueSaveToggle = '';
  saveBtn.textContent = 'Save ▾';
  saveBtn.style.cssText = 'min-height:36px;padding:4px 12px;'
    + 'font-size:12.5px;white-space:nowrap;';
  saveBtn.ariaExpanded = 'false';
  saveBtn.ariaHaspopup = 'menu';
  const menu = document.createElement('div');
  menu.className = 'wt-queuesavemenu';
  menu.setAttribute('role', 'menu');
  menu.style.cssText = 'display:none;position:absolute;right:0;'
    + 'bottom:calc(100% + 6px);z-index:60;flex-direction:column;gap:6px;'
    + 'min-width:280px;max-width:min(340px,92vw);max-height:70dvh;'
    + 'overflow-y:auto;background:#2a2438;border:1px solid #7a6aaa;'
    + 'border-radius:10px;padding:8px;box-shadow:0 8px 30px rgba(0,0,0,.6);'
    + 'box-sizing:border-box;';
  let menuOpen = false;
  function closeMenu() {
    if (!menuOpen) return;
    menuOpen = false;
    menu.style.display = 'none';
    saveBtn.ariaExpanded = 'false';
    document.removeEventListener('pointerdown', onOutside, true);
    document.removeEventListener('keydown', onMenuKey, true);
  }
  function onOutside(e) {
    if (!dropWrap.contains(e.target)) closeMenu();
  }
  function onMenuKey(e) { if (e.key === 'Escape') closeMenu(); }
  saveBtn.addEventListener('click', () => {
    if (menuOpen) { closeMenu(); return; }
    menuOpen = true;
    menu.style.display = 'flex';
    saveBtn.ariaExpanded = 'true';
    document.addEventListener('pointerdown', onOutside, true);
    document.addEventListener('keydown', onMenuKey, true);
  });
  dropWrap.appendChild(saveBtn); dropWrap.appendChild(menu);

  const actionBtns = {};
  QUEUE_FINISHES.forEach((kind, i) => {
    const [label, titleText] = FINISH_DEFS[kind];
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'ee-btn';
    b.textContent = `${i + 1} · ${label}`;
    b.title = titleText;
    b.dataset.queueSave = kind;
    b.setAttribute('role', 'menuitem');
    b.style.cssText = 'min-height:44px;min-width:0;padding:6px 8px;'
      + 'font-size:12.5px;line-height:1.15;text-align:left;flex:none;';
    b.addEventListener('click', () => runFinish(kind));
    actionBtns[kind] = b;
  });
  const notYetBtn = document.createElement('button');
  notYetBtn.type = 'button'; notYetBtn.className = 'ee-btn';
  notYetBtn.textContent = 'Not yet — stay queued';
  notYetBtn.title = 'Stay on this item, still queued — nothing written, nothing cleared';
  notYetBtn.style.cssText = 'min-height:44px;padding:4px 8px;'
    + 'font-size:12.5px;text-align:left;flex:none;';
  notYetBtn.addEventListener('click', () => {
    closeMenu();
    if (report) report('still in queue — finish when ready');
  });

  // Destination defaults inside the dropdown: same storage/semantics
  // as the finish prompt (W-2 remembered destination); 'set' still
  // picks its set in the prompt.
  const detailLayer = document.createElement('div');
  detailLayer.className = 'wt-queuedetail';
  detailLayer.style.cssText = 'display:flex;flex-direction:column;gap:6px;'
    + 'border-top:1px solid #4a3a6a;padding-top:8px;flex:none;';
  const destLabel = document.createElement('div');
  destLabel.textContent = TAG_CHIPS_HIDDEN
    ? 'Destination at finish (applies without asking):'
    : 'Destination at finish (applies without asking; '
      + 'kept tags always reopen the prompt):';
  destLabel.style.cssText = 'font-size:11.5px;color:#b8aee0;';
  detailLayer.appendChild(destLabel);
  const destRow = document.createElement('div');
  destRow.style.cssText = 'display:flex;gap:6px;flex-wrap:wrap;';
  const DEST_DEFS = [
    ['clear', '✓ Clear only'],
    ['promote', '⬆ Promote + tag'],
    ['set', '🗂 Tag toward a set'],
    ['ask', 'Ask each time'],
  ];
  const destBtns = {};
  for (const [key, label] of DEST_DEFS) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'ee-btn'; b.textContent = label;
    b.dataset.queueDest = key;
    b.style.cssText = 'min-height:44px;padding:4px 10px;font-size:12px;';
    b.addEventListener('click', () => {
      try {
        if (key === 'ask') {
          store('local')?.removeItem(DEST_REMEMBERED_KEY);
        } else {
          store('local')?.setItem(DEST_KEY, key);
          store('local')?.setItem(DEST_REMEMBERED_KEY, '1');
        }
      } catch { /* best-effort */ }
      paintLayers();
    });
    destBtns[key] = b;
    destRow.appendChild(b);
  }
  detailLayer.appendChild(destRow);
  const setNote = document.createElement('div');
  setNote.textContent = 'Set tagging picks its set in the finish prompt.';
  setNote.style.cssText = 'font-size:11.5px;color:#b8aee0;';
  detailLayer.appendChild(setNote);

  let chipKey = null;
  let states = {};
  let queueCount = null;
  const { nextBtn, exitBtn } = queueNavButtons({ report, refresh });
  headerEl.appendChild(nextBtn); headerEl.appendChild(exitBtn);
  headerEl.appendChild(dropWrap);

  function destSummary() {
    try {
      if (store('local')?.getItem(DEST_REMEMBERED_KEY) !== '1') {
        return 'ask each time';
      }
      const d = store('local')?.getItem(DEST_KEY) || 'clear';
      return { clear: 'clear only', promote: 'promote + tag',
               set: 'tag toward a set' }[d] || 'clear only';
    } catch { return 'ask each time'; }
  }
  function paintLayers() {
    // Dropdown order: last-used primary first, then keyboard order;
    // Not yet + destination detail always trail.
    for (const kind of finishOrder(lastFinish)) {
      menu.appendChild(actionBtns[kind]);
    }
    menu.appendChild(notYetBtn);
    menu.appendChild(detailLayer);
    saveBtn.title = `Save / finish — last-used first: `
      + `${FINISH_DEFS[lastFinish][0]} · destination: ${destSummary()}`;
    const remembered = (() => {
      try { return store('local')?.getItem(DEST_REMEMBERED_KEY) === '1'; }
      catch { return false; }
    })();
    const dest = (() => {
      try { return store('local')?.getItem(DEST_KEY) || 'clear'; }
      catch { return 'clear'; }
    })();
    for (const [key, b] of Object.entries(destBtns)) {
      const on = key === 'ask' ? !remembered : (remembered && dest === key);
      b.ariaPressed = String(on);
      b.style.background = on ? '#5b4a8a' : '';
      b.style.color = on ? '#fff' : '';
    }
  }

  function paint(ctx) {
    const { keep } = splitTagStates(states);
    const saveable = canSave ? !!canSave() : true;
    for (const kind of QUEUE_FINISHES) {
      actionBtns[kind].disabled = kind === 'finish' ? false
        : !saveable || (kind === 'library' && keep.length > 0);
      actionBtns[kind].style.fontWeight =
        kind === lastFinish ? '700' : '';
    }
    gateNote.style.display = keep.length ? '' : 'none';
    gateNote.textContent = keep.length
      ? `Kept: ${keep.join(', ')} — Library/promote off until all resolve.`
      : '';
    // No filename here: it lives in the Studio header chip only.
    headLabel.textContent = `🏷 ${ctx.tag} queue`
      + (queueCount != null ? ` · ${queueCount} left` : '');
    headLabel.title = headLabel.textContent;
    paintLayers();
  }

  // Generation: the dropdown closes while a run is in flight so it
  // never covers the landing candidate, and a landed candidate
  // NEVER reopens it (2026-12-18: no Finish menu popup after
  // generating — multi-round is the norm, finishing is explicit).
  // There is deliberately no landed/expand parameter to pass.
  function setGenerating(running) {
    if (running) closeMenu();
  }

  // Keyboard finishes (desktop): 1/2/3/4, N next. Panel visible =
  // queue context applies; typing fields and modified keys exempt.
  window.addEventListener('keydown', e => {
    if (headerEl.style.display === 'none') return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (queueKeyTyping(e.target)) return;
    const kind = queueFinishForKey(e.key);
    if (kind) {
      if (actionBtns[kind].disabled) return;
      e.preventDefault();
      runFinish(kind);
    } else if (e.key === 'n' || e.key === 'N') {
      e.preventDefault();
      nextBtn.click();
    }
  });

  async function refresh() {
    const ctx = getQueueContext();
    const p = typeof probe === 'function' ? probe() : (probe || {});
    if (!queueContextApplies(ctx, { route: 'studio', ...p })) {
      el.style.display = 'none';
      headerEl.style.display = 'none';
      closeMenu();
      chipKey = null;
      queueCount = null;
      return null;
    }
    el.style.display = TAG_CHIPS_HIDDEN ? 'none' : 'flex';
    headerEl.style.display = 'flex';
    states = ctx.tagStates || defaultTagStates([], ctx.tag);
    paint(ctx);
    const key = `${ctx.tag}|${ctx.items.map(itemKey).join(',')}`;
    if (key !== chipKey) {
      chipKey = key;
      fetchQueue(ctx.tag).then(q => {
        if (chipKey === key) { queueCount = q.count; paint(ctx); }
      }).catch(() => { /* header without count beats no header */ });
      const loaded = await loadTagStates(ctx);
      if (chipKey !== key) return ctx;
      states = loaded.states;
      if (!loaded.ok && report) {
        report('could not read sibling work tags — only the '
          + 'current queue tag will resolve', true);
      }
    }
    if (!TAG_CHIPS_HIDDEN) {
      renderTagChips(chipsHost, ctx, states, next => {
        states = next;
        paint(ctx);
      });
    }
    paint(ctx);
    return ctx;
  }
  window.addEventListener('ellieedit:workqueue-context', refresh);
  refresh();
  return { el, headerEl, refresh, setGenerating };
}

// ── save-completion prompt ──────────────────────────────────────────────

// Destination choice at finish time, from queue context only.
// Resolves {destination, promote_tag, set_id, set_name, next,
// resolve_tags, keep_tags} or null when the operator picks "Not yet"
// (item stays queued; the saved file is already remembered in the
// context). Chips reappear here as the final check; any tag kept
// queued disables promote/set with the reason inline. Last
// destination is remembered and preselected.
export function askQueueCompletion(ctx, { savedLabel } = {}) {
  const lastDest = (() => {
    try { return store('local')?.getItem(DEST_KEY) || 'clear'; }
    catch { return 'clear'; }
  })();
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.style.cssText = 'position:fixed;inset:0;z-index:410;background:rgba(8,8,16,0.7);' +
      'display:flex;align-items:flex-end;justify-content:center;';
    const sheet = document.createElement('div');
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-label', 'Queue completion');
    sheet.style.cssText = 'background:#2d2d44;border:1px solid #5a5a7a;' +
      'border-radius:16px 16px 0 0;padding:16px 16px calc(16px + env(safe-area-inset-bottom));' +
      'width:min(100vw,560px);max-height:88dvh;overflow-y:auto;box-sizing:border-box;';
    const title = document.createElement('div');
    title.textContent = `🏷 ${ctx.tag} queue — finish ${ctx.name || 'this image'}?`;
    title.style.cssText = 'font-size:15px;font-weight:600;color:#e0e0f0;margin-bottom:4px;';
    const sub = document.createElement('div');
    const actsOn = savedLabel || finishSavedRef(ctx, null)?.path;
    sub.textContent = (actsOn ? `Destination acts on ${actsOn}. ` : '') +
      (TAG_CHIPS_HIDDEN
        ? 'All queue tags on this item clear at finish.'
        : 'Resolved tags clear; kept tags stay queued on that file.');
    sub.style.cssText = 'font-size:12px;color:#8a8aaa;margin-bottom:12px;';
    sheet.appendChild(title);     sheet.appendChild(sub);
    let states = defaultTagStates(Object.keys(ctx.tagStates || {}), ctx.tag, ctx.tagStates || {});
    const chipsHost = document.createElement('div');
    chipsHost.className = 'wt-queuechips';
    chipsHost.style.marginBottom = '12px';
    if (!TAG_CHIPS_HIDDEN) sheet.appendChild(chipsHost);
    const gateNote = document.createElement('div');
    gateNote.className = 'wt-queuegate';
    gateNote.style.cssText = 'font-size:12px;color:#ffe2a8;margin:0 0 12px;display:none;';
    sheet.appendChild(gateNote);

    let destination = ['clear', 'promote', 'set'].includes(lastDest)
      ? lastDest : 'clear';
    const destRow = document.createElement('div');
    destRow.style.cssText = 'display:flex;flex-direction:column;gap:8px;';
    const destBtns = new Map();
    const paintDest = () => {
      const { keep } = splitTagStates(states);
      // Promote gate: still needs work = no Library final. A gated
      // remembered/preselected destination falls back to clear-only.
      if (keep.length && destination !== 'clear') destination = 'clear';
      for (const [key, b] of destBtns) {
        const on = key === destination;
        const gated = keep.length > 0 && key !== 'clear';
        b.disabled = gated;
        b.setAttribute('aria-pressed', String(on));
        b.style.cssText = 'min-height:52px;font-size:14px;text-align:left;' +
          `cursor:${gated ? 'not-allowed' : 'pointer'};opacity:${gated ? '.45' : '1'};` +
          'border-radius:10px;padding:10px 14px;' + (on
            ? 'background:#5b4a8a;border:1px solid #9a7adf;color:#fff;'
            : 'background:#22223a;border:1px solid #4a4a6c;color:#e0e0f0;');
      }
      gateNote.style.display = keep.length ? '' : 'none';
      gateNote.textContent = keep.length
        ? `Still needs work: ${keep.join(', ')} kept queued — promote `
          + 'is off until every tag resolves. Clear only sends it back '
          + 'for the remaining work.'
        : '';
      if (nextLabel) {
        nextLabel.textContent = `Open the next ${ctx.tag} queue item after this`
          + (keep.includes(ctx.tag) ? ' (this one stays queued)' : '');
      }
      promoteRow.style.display = destination === 'clear' ? 'none' : 'flex';
      setRow.style.display = destination === 'set' ? 'flex' : 'none';
    };
    for (const [key, label] of [
      ['clear', '✓ Clear resolved only — leave the file where it is'],
      ['promote', '⬆ Promote to Library + tag'],
      ['set', '🗂 Tag toward a set (promotes first if needed)'],
    ]) {
      const b = document.createElement('button');
      b.type = 'button'; b.dataset.destination = key; b.textContent = label;
      b.addEventListener('click', () => { destination = key; paintDest(); });
      destBtns.set(key, b);
      destRow.appendChild(b);
    }
    sheet.appendChild(destRow);

    const promoteRow = document.createElement('div');
    promoteRow.style.cssText = 'display:none;gap:8px;margin-top:12px;align-items:center;';
    const promoteLabel = document.createElement('span');
    promoteLabel.textContent = 'Library tag:';
    promoteLabel.style.cssText = 'font-size:13px;color:#e0e0f0;flex:none;';
    const promoteInput = document.createElement('input');
    promoteInput.placeholder = 'tag/project (blank = derive)';
    promoteInput.value = (() => {
      try { return store('local')?.getItem(PROMOTE_TAG_KEY) || ''; }
      catch { return ''; }
    })();
    promoteInput.style.cssText = 'flex:1;min-height:48px;font-size:16px;background:#22223a;' +
      'color:#e0e0f0;border:1px solid #4a4a6c;border-radius:10px;padding:8px 12px;box-sizing:border-box;';
    promoteRow.appendChild(promoteLabel);     promoteRow.appendChild(promoteInput);
    sheet.appendChild(promoteRow);

    const setRow = document.createElement('div');
    setRow.style.cssText = 'display:none;gap:8px;margin-top:12px;flex-wrap:wrap;';
    const setSel = document.createElement('select');
    setSel.style.cssText = 'flex:1;min-height:48px;font-size:15px;background:#22223a;' +
      'color:#e0e0f0;border:1px solid #4a4a6c;border-radius:10px;padding:8px;';
    const noneOpt = document.createElement('option');
    noneOpt.value = ''; noneOpt.textContent = '— pick a set —';
    setSel.appendChild(noneOpt);
    fetch('/api/library/sets').then(r => r.json()).then(d => {
      for (const s of d.sets || []) {
        const o = document.createElement('option');
        o.value = s.id;
        o.textContent = `${s.name} (${s.member_count ?? (s.members || []).length})`;
        setSel.appendChild(o);
      }
    }).catch(() => { /* new-set name still works */ });
    const setName = document.createElement('input');
    setName.placeholder = 'or new set name…';
    setName.style.cssText = 'flex:1;min-height:48px;font-size:16px;background:#22223a;' +
      'color:#e0e0f0;border:1px solid #4a4a6c;border-radius:10px;padding:8px 12px;box-sizing:border-box;';
    setRow.appendChild(setSel);     setRow.appendChild(setName);
    sheet.appendChild(setRow);

    const nextRow = document.createElement('label');
    nextRow.style.cssText = 'display:flex;align-items:center;gap:10px;min-height:48px;' +
      'font-size:13px;color:#e0e0f0;cursor:pointer;';
    const nextBox = document.createElement('input');
    nextBox.type = 'checkbox'; nextBox.checked = true;
    nextBox.style.cssText = 'width:22px;height:22px;';
    const nextLabel = document.createElement('span');
    nextRow.appendChild(nextBox);     nextRow.appendChild(nextLabel);
    sheet.appendChild(nextRow);

    const bar = document.createElement('div');
    bar.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;margin-top:8px;';
    const notYet = document.createElement('button');
    notYet.type = 'button'; notYet.className = 'ee-btn';
    notYet.textContent = 'Not yet — stay queued';
    notYet.style.cssText = 'min-height:48px;';
    const done = document.createElement('button');
    done.type = 'button'; done.className = 'ee-btn primary';
    done.textContent = 'Finish';
    done.style.cssText = 'min-height:48px;min-width:96px;';
    notYet.addEventListener('click', () => { overlay.remove(); resolve(null); });
    done.addEventListener('click', () => {
      if (destination === 'set' && !setSel.value && !setName.value.trim()) {
        alert('Pick a set or type a new set name.');
        return;
      }
      try {
        store('local')?.setItem(DEST_KEY, destination);
        // W-2 (UX audit 2026-12-17): once a destination has been chosen
        // explicitly, future saves from queue context apply it directly
        // (modal skipped) — 'set' still opens the modal, it needs a set
        // picked by hand.
        store('local')?.setItem(DEST_REMEMBERED_KEY, '1');
        if (promoteInput.value.trim()) {
          store('local')?.setItem(PROMOTE_TAG_KEY, promoteInput.value.trim());
        }
      } catch { /* remembered choice is best-effort */ }
      overlay.remove();
      const { resolve: resolveTags, keep: keepTags } = splitTagStates(states);
      resolve({
        destination,
        promote_tag: promoteInput.value.trim() || null,
        set_id: setSel.value || null,
        set_name: setName.value.trim() || null,
        next: nextBox.checked,
        resolve_tags: resolveTags,
        keep_tags: keepTags,
      });
    });
    bar.appendChild(notYet);     bar.appendChild(done);
    sheet.appendChild(bar);
    if (!TAG_CHIPS_HIDDEN) {
      renderTagChips(chipsHost, ctx, states, next => {
        states = next;
        paintDest();
      });
    }
    paintDest();
    overlay.appendChild(sheet);
    document.body.appendChild(overlay);
  });
}

// Run a chosen completion: POST, then advance or drop the context.
// Returns the server result; throws on failure (item stays queued,
// context kept so the operator can retry from the panel/banner).
// When the current queue tag is kept, the item remains in that
// queue: advancing goes to the next DISTINCT item, and with nowhere
// to advance (or next unchecked) the context is kept on this item
// instead of being dropped — result.stayed says so.
export async function executeQueueCompletion(ctx, savedRef, choice) {
  const body = planQueueCompletion(ctx, savedRef, choice);
  if (!body) return null;
  const r = await fetch('/api/worktags/queue/complete', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body) });
  if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).detail) || `complete failed: ${r.status}`);
  const result = await r.json();
  // stayIfKept=false (FaceCycle Replace/Meld): the working set is
  // consumed by the save, so a kept current tag is sent back on the
  // saved file and the context advances/clears instead of stranding
  // the operator on retired sources.
  const currentKept = choice.stayIfKept !== false
    && (result.kept_tags || []).includes(ctx.tag);
  const stay = () => {
    setQueueContext(ctx);
    window.dispatchEvent(new CustomEvent('ellieedit:workqueue-context',
      { detail: { ctx } }));
    result.stayed = true;
  };
  if (choice.next) {
    try {
      const next = await advanceQueue(ctx);
      if (!next && currentKept) stay();
    } catch (err) { result.advance_error = err.message; }
  } else if (currentKept) {
    stay();
  } else {
    clearQueueContext();
    window.dispatchEvent(new CustomEvent('ellieedit:workqueue-context',
      { detail: { ctx: null } }));
  }
  return result;
}

// W-2 (UX audit 2026-12-17): the remembered choice, when it can be
// applied without hand-picking. 'set' needs a set chosen by hand, so it
// never auto-applies; anything remembered applies with next=true (the
// modal's own default). Returns null when nothing is remembered yet —
// the operator has never completed a queue save — or the choice is
// 'set'.
function rememberedCompletionChoice() {
  try {
    if (store('local')?.getItem(DEST_REMEMBERED_KEY) !== '1') return null;
    const dest = store('local')?.getItem(DEST_KEY) || 'clear';
    if (dest === 'set') return null;
    return { destination: dest,
             promote_tag: store('local')?.getItem(PROMOTE_TAG_KEY) || null,
             set_id: null, set_name: null, next: true };
  } catch { return null; }
}

// Finish hook shared by Studio/FaceCycle: if (and only if) queue
// context applies, run the destination choice and completion.
// savedRef is the just-saved file, or null for Finish without
// saving — then the context's last-saved file (else the original)
// is the destination's subject, named in the prompt. A just-saved
// file is remembered BEFORE the prompt, so Not yet defers the
// finish, not the file. Returns 'none' (no context — zero queue
// effects), 'stayed' (Not yet), or the completion result. W-2: a
// remembered destination applies directly — no modal — once the
// operator has completed one queue finish by hand; any tag kept
// queued always reopens the modal so the promote gate is seen.
export async function maybeCompleteQueue({ route, probe, savedRef, savedLabel,
                                           stayIfKept }) {
  const ctx = getQueueContext();
  if (!queueContextApplies(ctx, { route, ...(probe || {}) })) return 'none';
  if (savedRef?.path) rememberSavedRef(ctx, savedRef);
  const effectiveRef = finishSavedRef(ctx, savedRef);
  const { states } = await loadTagStates(ctx);
  const { resolve: resolveTags, keep: keepTags } = splitTagStates(states);
  const remembered = keepTags.length ? null : rememberedCompletionChoice();
  const choice = remembered || await askQueueCompletion(ctx, {
    savedLabel: savedLabel || effectiveRef?.path,
  });
  if (!choice) return 'stayed';
  return executeQueueCompletion(ctx, effectiveRef, {
    resolve_tags: resolveTags, keep_tags: keepTags, ...choice,
    stayIfKept,
  });
}
