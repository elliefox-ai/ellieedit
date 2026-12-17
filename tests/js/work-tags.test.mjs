// Work tags pure helpers (step 2 MVP). Run: node --test tests/js/work-tags.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { filterKeys, collectLineageTags, FALLBACK_NAMES } from '../../frontend/js/modules/work-tags.js';

test('filterKeys: empty active set passes everything through', () => {
  const keys = ['a.png', 'b.png'];
  assert.deepEqual(filterKeys(keys, [], new Map([['a.png', ['FaceCycle']]])), keys);
});

test('filterKeys: AND-semantics over multiple active chips', () => {
  const byKey = new Map([
    ['a.png', ['FaceCycle', 'Fix Hands']],
    ['b.png', ['FaceCycle']],
    ['c.png', []],
  ]);
  assert.deepEqual(filterKeys(['a.png', 'b.png', 'c.png'], ['FaceCycle'], byKey), ['a.png', 'b.png']);
  assert.deepEqual(filterKeys(['a.png', 'b.png', 'c.png'], ['FaceCycle', 'Fix Hands'], byKey), ['a.png']);
});

test('filterKeys: unknown keys never survive an active filter', () => {
  assert.deepEqual(filterKeys(['x.png'], ['Needs Regen'], new Map()), []);
});

test('collectLineageTags: empty lineage = empty result (zero-UI rule)', () => {
  assert.deepEqual(collectLineageTags(new Map([
    ['w.png', []], ['p.png', []],
  ])), []);
});

test('collectLineageTags: unions lineage tags, named-set order', () => {
  const out = collectLineageTags(new Map([
    ['w.png', ['Fix Hands']],
    ['p.png', ['Needs Cleanup', 'Fix Hands']],
    ['m.png', ['FaceCycle']],
  ]));
  // FALLBACK_NAMES order: FaceCycle, Needs Cleanup, Needs Regen, Fix Hands
  assert.deepEqual(out, ['FaceCycle', 'Needs Cleanup', 'Fix Hands']);
  // Absent tags sort before present ones (indexOf -1) — so restrict the
  // order check to tags actually in the union.
  const inUnion = FALLBACK_NAMES.filter(n => out.includes(n));
  assert.deepEqual(inUnion.slice().sort((a, b) => out.indexOf(a) - out.indexOf(b)), inUnion);
});

test('collectLineageTags: tolerates missing entries', () => {
  assert.deepEqual(collectLineageTags(new Map()), []);
});

// ── merge-on-write + throwing batch read (work-tag erasure fix) ──────────

test('fetchTagsBatch: maps results carrying unresolved marker', async () => {
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push(url);
    return { ok: true, json: async () => ({ results: [
      { path: 'a.png', tags: ['FaceCycle'] },
      { path: 'gone.png', tags: [], unresolved: true },
    ] }) };
  };
  const { fetchTagsBatch } = await import('../../frontend/js/modules/work-tags.js');
  const got = await fetchTagsBatch(['a.png', 'gone.png']);
  assert.deepEqual(got.get('a.png'), { tags: ['FaceCycle'], unresolved: false });
  assert.deepEqual(got.get('gone.png'), { tags: [], unresolved: true });
});

test('fetchTagsBatch: throws on HTTP failure (never reads as "no tags")', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 503 });
  const { fetchTagsBatch } = await import('../../frontend/js/modules/work-tags.js');
  await assert.rejects(() => fetchTagsBatch(['a.png']), /batch read failed: 503/);
});

test('setTags: merges with live single-get current tags before writing', async () => {
  const bodies = [];
  globalThis.fetch = async (url, opts) => {
    if (url.startsWith('/api/worktags?')) {
      return { ok: true, json: async () => ({ tags: ['FaceCycle', 'Fix Hands'] }) };
    }
    bodies.push(JSON.parse(opts.body));
    return { ok: true, json: async () => ({}) };
  };
  const { setTags } = await import('../../frontend/js/modules/work-tags.js');
  // Simulated stale client: believes only Needs Cleanup is present.
  await setTags('a.png', ['Needs Cleanup']);
  assert.deepEqual(bodies[0].tags, ['FaceCycle', 'Fix Hands', 'Needs Cleanup']);
  assert.equal(bodies[0].path, 'a.png');
});

test('setTags: unions without duplicates', async () => {
  const bodies = [];
  globalThis.fetch = async (url, opts) => {
    if (url.startsWith('/api/worktags?')) {
      return { ok: true, json: async () => ({ tags: ['FaceCycle'] }) };
    }
    bodies.push(JSON.parse(opts.body));
    return { ok: true, json: async () => ({}) };
  };
  const { setTags } = await import('../../frontend/js/modules/work-tags.js');
  await setTags('a.png', ['FaceCycle', 'Fix Hands']);
  assert.deepEqual(bodies[0].tags, ['FaceCycle', 'Fix Hands']);
});

test('setTags: failed pre-read still writes (server merge is the backstop)', async () => {
  const bodies = [];
  globalThis.fetch = async (url, opts) => {
    if (url.startsWith('/api/worktags?')) throw new TypeError('network down');
    bodies.push(JSON.parse(opts.body));
    return { ok: true, json: async () => ({}) };
  };
  const { setTags } = await import('../../frontend/js/modules/work-tags.js');
  await setTags('a.png', ['Needs Cleanup']);
  assert.deepEqual(bodies[0].tags, ['Needs Cleanup']);
  await assert.doesNotReject(() => setTags('a.png', ['Needs Cleanup']));
});

test('setTags: propagates write failure', async () => {
  globalThis.fetch = async (url) => {
    if (url.startsWith('/api/worktags?')) {
      return { ok: true, json: async () => ({ tags: [] }) };
    }
    return { ok: false, status: 400, json: async () => ({ detail: 'unknown work tag(s): nope' }) };
  };
  const { setTags } = await import('../../frontend/js/modules/work-tags.js');
  await assert.rejects(() => setTags('a.png', ['nope']), /unknown work tag/);
});

// ── work queues (2026-12-16): sticky, toggle, context, completion ──────

import { normalizeTagName, togglePlan, stickyPlan, getLastTag, setLastTag,
         queueContextApplies, planQueueCompletion, nextQueueItem,
         itemKey } from '../../frontend/js/modules/work-tags.js';

test('normalizeTagName mirrors server validation', () => {
  assert.deepEqual(normalizeTagName('  Needs   Love '), { ok: true, name: 'Needs Love' });
  assert.equal(normalizeTagName('Faces').ok, true);
  assert.equal(normalizeTagName('').ok, false);
  assert.equal(normalizeTagName('x'.repeat(41)).ok, false);
  assert.equal(normalizeTagName('../escape').ok, false);
  assert.equal(normalizeTagName('-leading').ok, false);
});

test('togglePlan: picker tap adds, tap again removes (no confirm)', () => {
  assert.deepEqual(togglePlan([], 'Faces'), { action: 'add', next: ['Faces'] });
  assert.deepEqual(togglePlan(['Faces', 'Fix Hands'], 'Faces'),
    { action: 'remove', next: ['Fix Hands'] });
});

test('stickyPlan: last tag applies, already is a no-op, sticky advances', () => {
  assert.deepEqual(stickyPlan({ lastTag: null, current: [], sticky: true }),
    { action: 'none', tag: null, advance: false });
  assert.deepEqual(stickyPlan({ lastTag: 'Faces', current: [], sticky: false }),
    { action: 'apply', tag: 'Faces', advance: false });
  assert.deepEqual(stickyPlan({ lastTag: 'Faces', current: [], sticky: true }),
    { action: 'apply', tag: 'Faces', advance: true });
  assert.deepEqual(stickyPlan({ lastTag: 'Faces', current: ['Faces'], sticky: true }),
    { action: 'already', tag: 'Faces', advance: true });
});

test('last tag persists through injected storage', () => {
  const m = new Map();
  const storage = { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
  assert.equal(getLastTag(storage), null);
  setLastTag('Faces', storage);
  assert.equal(getLastTag(storage), 'Faces');
});

const CTX = { tag: 'Faces', route: 'studio',
              items: [{ root: 'gallery', bank: null, path: 'a.png' }] };

test('queueContextApplies: route + identity gate', () => {
  assert.equal(queueContextApplies(CTX, { route: 'studio', path: 'a.png' }), true);
  assert.equal(queueContextApplies(CTX, { route: 'facecycle', path: 'a.png' }), false);
  assert.equal(queueContextApplies(CTX, { route: 'studio', path: 'other.png' }), false);
  // imported-copy route: store origin proves the queue open
  assert.equal(queueContextApplies(CTX, { route: 'studio', path: 'copy.png', origin: 'workqueue' }), true);
  assert.equal(queueContextApplies(null, { route: 'studio', path: 'a.png' }), false);
});

test('planQueueCompletion: null without context (no queue effects)', () => {
  assert.equal(planQueueCompletion(null, { path: 'x.png' }, {}), null);
  assert.equal(planQueueCompletion({ tag: 'Faces', items: [] }, null, {}), null);
  const body = planQueueCompletion(CTX,
    { root: 'gallery', bank: null, path: 'saved.png' },
    { destination: 'set', promote_tag: 'heroes', set_name: 'A' });
  assert.equal(body.tag, 'Faces');
  assert.deepEqual(body.source, { path: 'a.png', bank: null, root: 'gallery' });
  assert.deepEqual(body.saved, { path: 'saved.png', bank: null, root: 'gallery' });
  assert.equal(body.destination, 'set');
});

test('nextQueueItem skips current + missing, null when drained', () => {
  const items = [
    { root: 'gallery', bank: null, path: 'a.png', exists: true },
    { root: 'library', bank: null, path: 'gone.png', exists: false },
    { root: 'dupe', bank: null, path: 'd.png', exists: true },
  ];
  assert.equal(nextQueueItem(items, CTX).path, 'd.png');
  assert.equal(nextQueueItem(items.slice(0, 2), CTX), null);
  assert.notEqual(itemKey(items[0]),
    itemKey({ root: 'library', bank: null, path: 'a.png' }));
});

test('fetchTagsBatch sends bank+root qualification', async () => {
  let body = null;
  globalThis.fetch = async (url, opts) => {
    body = JSON.parse(opts.body);
    return { ok: true, json: async () => ({ results: [] }) };
  };
  const { fetchTagsBatch } = await import('../../frontend/js/modules/work-tags.js');
  await fetchTagsBatch(['a.png'], { bank: 'bankroot', root: 'gallery' });
  assert.deepEqual(body, { paths: ['a.png'], bank: 'bankroot', root: 'gallery' });
});

// ── wiring pins (no browser in VM: code shape, live check post-deploy) ──
import { readFileSync } from 'node:fs';
const src = f => readFileSync(new URL(`../../frontend/js/modules/${f}`, import.meta.url), 'utf8');

test('sleeve gone: no permanent chip row in Gallery/Library', () => {
  assert.doesNotMatch(src('gallery.js'), /worktag-bar|createTagFilterRow/);
  assert.doesNotMatch(src('library.js'), /lib-worktag-bar|createTagFilterRow/);
  assert.match(src('gallery.js'), /data-act="toggle-queues"/);
  assert.match(src('gallery.js'), /renderQueuePanel/);
});

test('sticky T + picker keys in both viewers', () => {
  for (const f of ['gallery.js', 'library.js']) {
    assert.match(src(f), /applyLastTag\(\)/);
    assert.match(src(f), /e\.shiftKey/);
  }
});

test('Studio/FaceCycle: banner + completion only via maybeCompleteQueue', () => {
  assert.match(src('studio.js'), /createQueueBanner\(\{\s*\n?\s*route: 'studio'/);
  assert.match(src('studio.js'), /queueCompleteAfterSave\(\s*\n?\s*\{ path: d\.overwritten, root: 'gallery' \}/);
  assert.match(src('studio.js'), /queueCompleteAfterSave\(\s*\n?\s*\{ path: d\.final, root: 'library' \}/);
  assert.match(src('facecycle.js'), /route: 'facecycle'/);
  assert.match(src('facecycle.js'), /queueCompleteAfterSave\(savedRef, j\.saved_as\)/);
  // carry prompt fully suppressed in queue mode: chips own all tags
  assert.match(src('studio.js'), /Queue context owns ALL work tags/);
  assert.doesNotMatch(src('studio.js'), /found = found\.filter/);
});

// ── queue finish panel (2026-12-17): resolve/keep + last saved ─────────

import { defaultTagStates, toggleTagState, splitTagStates,
         canPromoteQueue, finishSavedRef, rememberSavedRef,
         persistTagStates, setQueueContext, getQueueContext }
  from '../../frontend/js/modules/work-tags.js';

test('defaultTagStates: resolve-all default, prior keep wins, current always present', () => {
  assert.deepEqual(
    defaultTagStates(['Fix Hands', 'FaceCycle'], 'Fix Hands'),
    { 'Fix Hands': 'resolve', FaceCycle: 'resolve' });
  assert.deepEqual(
    defaultTagStates(['FaceCycle'], 'Fix Hands', { FaceCycle: 'keep' }),
    { FaceCycle: 'keep', 'Fix Hands': 'resolve' });
});

test('toggle/split/canPromote: any keep gates promote', () => {
  let states = defaultTagStates(['Fix Hands', 'FaceCycle'], 'Fix Hands');
  assert.equal(canPromoteQueue(states), true);
  states = toggleTagState(states, 'FaceCycle');
  assert.deepEqual(splitTagStates(states),
    { resolve: ['Fix Hands'], keep: ['FaceCycle'] });
  assert.equal(canPromoteQueue(states), false);
  states = toggleTagState(states, 'FaceCycle');
  assert.equal(canPromoteQueue(states), true);
});

test('planQueueCompletion: explicit resolve/keep, states fallback, legacy fallback', () => {
  const body = planQueueCompletion(CTX, { path: 's.png', root: 'gallery' },
    { destination: 'clear', resolve_tags: [], keep_tags: ['Faces'] });
  assert.deepEqual(body.resolve_tags, []);   // explicit [] = send back
  assert.deepEqual(body.keep_tags, ['Faces']);
  const withStates = { ...CTX, tagStates: { Faces: 'keep', Hands: 'resolve' } };
  const b2 = planQueueCompletion(withStates, null, {});
  assert.deepEqual(b2.resolve_tags, ['Hands']);
  assert.deepEqual(b2.keep_tags, ['Faces']);
  const b3 = planQueueCompletion(CTX, null, {});
  assert.deepEqual(b3.resolve_tags, ['Faces']);
  assert.deepEqual(b3.keep_tags, []);
});

test('finishSavedRef: just-saved > last-saved-in-context > original', () => {
  const ctx = { ...CTX, lastSavedRef: { path: 'new.png', root: 'gallery', bank: null } };
  assert.equal(finishSavedRef(ctx, { path: 'newer.png', root: 'gallery' }).path, 'newer.png');
  // The wrong-file bug: Save New, Not yet, then finish — the NEW
  // file is the subject, never the original a.png.
  assert.equal(finishSavedRef(ctx, null).path, 'new.png');
  assert.equal(finishSavedRef(CTX, null).path, 'a.png');
  assert.equal(finishSavedRef(null, null), null);
});

test('rememberSavedRef/persistTagStates merge into stored context only', () => {
  const m = new Map();
  const storage = {
    getItem: k => m.get(k) ?? null,
    setItem: (k, v) => m.set(k, v),
    removeItem: k => m.delete(k),
  };
  const ctx = { tag: 'Faces', route: 'studio', openedAt: 1,
                items: [{ root: 'gallery', bank: null, path: 'a.png' }] };
  setQueueContext(ctx, storage);
  rememberSavedRef(ctx, { path: 'new.png', root: 'gallery' }, storage);
  persistTagStates(ctx, { Faces: 'keep' }, storage);
  const stored = getQueueContext(storage);
  assert.equal(stored.lastSavedRef.path, 'new.png');
  assert.deepEqual(stored.tagStates, { Faces: 'keep' });
  // A different item's context is never clobbered/resurrected.
  const other = { tag: 'Faces', route: 'studio', openedAt: 2,
                  items: [{ root: 'gallery', bank: null, path: 'b.png' }] };
  rememberSavedRef(other, { path: 'x.png', root: 'gallery' }, storage);
  assert.equal(getQueueContext(storage).items[0].path, 'a.png');
  assert.equal(getQueueContext(storage).lastSavedRef.path, 'new.png');
});

test('rename pin: no "Mark done" string remains in UI modules', () => {
  for (const f of ['work-tags.js', 'studio.js', 'facecycle.js',
                   'gallery.js', 'library.js']) {
    assert.doesNotMatch(src(f), /mark done|markDone|onMarkDone/i, f);
  }
  assert.match(src('work-tags.js'), /Finish without saving/);
});

test('Studio takeover pins: panel replaces save bar + Save All hides/inert', () => {
  const studio = src('studio.js');
  assert.match(studio, /createQueueSavePanel\(\{/);
  assert.match(studio, /data-id="queue-savepanel"/);
  assert.match(studio, /\.st-railactions\.st-queue-mode > \.st-savebar/);
  assert.match(studio, /\.st-railactions\.st-queue-mode > \.st-saveall-toggle \{ display: none; \}/);
  assert.match(studio, /el\['save-all'\]\.checked && !queueActive/);
  // Save to Library gate + overlay relabel
  assert.match(studio, /Save to Library is off until every tag resolves/);
  assert.match(studio, /Save over \+ finish/);
  assert.match(studio, /Save to Library \+ finish/);
  // mobile thumb reach (two-mode 2026-12-17): the finish panel sits
  // in the canvas-mode rail actions pinned under the verb tabs —
  // in flow, never scrolled away; no sticky needed any more
  assert.match(studio, /\.st-root\.st-mode-canvas \.st-railactions \{ padding: 8px 12px; \}/);
});

test('panel + prompt pins: curated actions, chips, promote gate note', () => {
  const wt = src('work-tags.js');
  for (const label of ['Save over + finish', 'Save new + finish',
                       'Save to Library + finish',
                       'Finish without saving', 'Not yet',
                       'Next in queue', 'Exit queue',
                       'keep queued', 'current queue',
                       'promote) is off until every tag resolves',
                       'Destination acts on']) {
    assert.ok(wt.includes(label), label);
  }
  assert.match(wt, /min-height:48px;flex:1 1 140px/);   // panel actions
  assert.match(wt, /display:flex;gap:8px;flex-wrap:wrap/); // chips wrap
});

test('FaceCycle pins: banner chips + finish, Export never completes', () => {
  const fc = src('facecycle.js');
  assert.match(fc, /showChips: true/);
  assert.match(fc, /onFinishWithoutSaving/);
  const exportFn = fc.slice(fc.indexOf('exportComposite()'));
  assert.doesNotMatch(exportFn.slice(0, 600), /queueComplete|maybeComplete/);
});
