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

import { normalizeTagName, togglePlan, stickyPlan, quickTagPlan, rollbackToggle,
         getLastTag, setLastTag, getLastTagSet, setLastTagSet,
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

test('rollbackToggle undoes only the failed toggle, never a later tap', () => {
  assert.deepEqual(rollbackToggle(['Faces', 'Fix Hands'], 'Faces', 'add'), ['Fix Hands']);
  assert.deepEqual(rollbackToggle(['Fix Hands'], 'Faces', 'remove'), ['Fix Hands', 'Faces']);
  // Later tap already reversed the optimistic add: failure is a no-op.
  assert.deepEqual(rollbackToggle(['Fix Hands'], 'Faces', 'add'), ['Fix Hands']);
  // Later tap re-added after an optimistic remove: failure is a no-op.
  assert.deepEqual(rollbackToggle(['Faces'], 'Faces', 'remove'), ['Faces']);
});

test('quickTagPlan: last added SET applies, partial adds missing only', () => {
  assert.deepEqual(quickTagPlan({ lastTags: [], current: [], sticky: true }),
    { action: 'none', tags: [], missing: [], advance: false });
  assert.deepEqual(quickTagPlan({ lastTags: ['Faces', 'Fix Hands'], current: [], sticky: true }),
    { action: 'apply', tags: ['Faces', 'Fix Hands'],
      missing: ['Faces', 'Fix Hands'], advance: true });
  assert.deepEqual(quickTagPlan({ lastTags: ['Faces', 'Fix Hands'], current: ['Faces'], sticky: false }),
    { action: 'apply', tags: ['Faces', 'Fix Hands'], missing: ['Fix Hands'], advance: false });
  assert.equal(quickTagPlan({ lastTags: ['Faces'], current: ['Faces'], sticky: true }).action,
    'already');
});

test('last tag set persists; legacy single tag reads as a set of one', () => {
  const m = new Map();
  const storage = { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v),
                    removeItem: k => m.delete(k) };
  assert.deepEqual(getLastTagSet(storage), []);
  setLastTag('Faces', storage);               // pre-set storage shape
  assert.deepEqual(getLastTagSet(storage), ['Faces']);
  setLastTagSet(['Faces', 'Fix Hands', 'Faces'], storage);
  assert.deepEqual(getLastTagSet(storage), ['Faces', 'Fix Hands']);
  assert.equal(getLastTag(storage), 'Fix Hands', 'single-tag key tracks the set tail');
  setLastTagSet([], storage);
  assert.deepEqual(getLastTagSet(storage), []);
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

test('optimistic tagging: UI first, async resolve, visible rollback (2026-12-19)', () => {
  const wt = src('work-tags.js');
  const toggle = wt.slice(wt.indexOf("b.addEventListener('click', async () => {"));
  assert.ok(toggle.indexOf('have = new Set(plan.next);') < toggle.indexOf('await removeTag'),
    'picker renders before the write is awaited');
  assert.match(wt, /showError\(`tag failed: \$\{err\.message\}`\)/);
  assert.match(wt, /if \(dirty\) return;   \/\/ a tap already landed/);
  for (const f of ['gallery.js', 'library.js']) {
    const g = src(f);
    assert.match(g, /tag failed — rolled back:/, `${f} rolls back visibly`);
    assert.doesNotMatch(g, /await fetchTagsOne/, `${f} quick-tag has no pre-read wait`);
    const apply = g.slice(g.indexOf('async applyTagToItem'));
    assert.ok(apply.indexOf('this.wtByPath.set(') < apply.indexOf('await setTags'),
      `${f} cache updates before the write resolves`);
    assert.ok(apply.indexOf('plan.advance') < apply.indexOf('await setTags'),
      `${f} sticky advance does not wait on the server`);
  }
});

test('picker session accumulates the last set; quick-tag applies it whole', () => {
  const wt = src('work-tags.js');
  assert.match(wt, /let sessionAdded = \[\];/);
  assert.match(wt, /sessionAdded = sessionAdded\.filter\(t => t !== name\);/);
  assert.match(wt, /const isLast = lastSet\.includes\(name\);/,
    'every set member gets the yellow highlight');
  for (const f of ['gallery.js', 'library.js']) {
    const g = src(f);
    assert.match(g, /quickTagPlan\(\{ lastTags: getLastTagSet\(\)/);
    assert.match(g, /plan\.tags\.join\(' \+ '\)/);
  }
});

test('last indicator: yellow highlight, no text change (2026-12-19)', () => {
  const wt = src('work-tags.js');
  assert.doesNotMatch(wt, /' · last'/, 'no width-changing suffix');
  assert.match(wt, /b\.textContent = `\$\{on \? '✓ ' : '\+ '\}\$\{name\}`;/);
  assert.match(wt, /border-color:#ffd23f;box-shadow:inset 0 0 0 2px #ffd23f;/,
    'yellow ring is inset shadow + same-width border: layout-neutral');
  assert.match(wt, /b\.dataset\.last = isLast \? '1' : '';/);
});

test('sticky T + picker keys in both viewers', () => {
  for (const f of ['gallery.js', 'library.js']) {
    assert.match(src(f), /applyLastTag\(\)/);
    assert.match(src(f), /e\.shiftKey/);
  }
});

test('Studio/FaceCycle: header/banner + completion only via maybeCompleteQueue', () => {
  // Studio: header consolidation, no banner. FaceCycle: banner.
  assert.doesNotMatch(src('studio.js'), /createQueueBanner/);
  assert.match(src('studio.js'), /createQueueSavePanel\(\{/);
  assert.match(src('facecycle.js'), /createQueueBanner\(\{/);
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

test('defaultTagStates: interim hidden chips — prior keep ignored, all resolve', () => {
  assert.deepEqual(
    defaultTagStates(['Fix Hands', 'FaceCycle'], 'Fix Hands'),
    { 'Fix Hands': 'resolve', FaceCycle: 'resolve' });
  // Interim (2026-12-17): chips hidden, finish resolves all —
  // a prior keep no longer wins until the display returns.
  assert.deepEqual(
    defaultTagStates(['FaceCycle'], 'Fix Hands', { FaceCycle: 'keep' }),
    { FaceCycle: 'resolve', 'Fix Hands': 'resolve' });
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
  // Interim hidden chips: explicit keeps / prior chip keeps are
  // overridden — every known tag resolves, keep_tags empty, so
  // promote/Library can never gate.
  const body = planQueueCompletion(CTX, { path: 's.png', root: 'gallery' },
    { destination: 'promote', resolve_tags: [], keep_tags: ['Faces'] });
  assert.deepEqual(body.resolve_tags, ['Faces']);
  assert.deepEqual(body.keep_tags, []);
  const withStates = { ...CTX, tagStates: { Faces: 'keep', Hands: 'resolve' } };
  const b2 = planQueueCompletion(withStates, null, {});
  assert.deepEqual([...b2.resolve_tags].sort(), ['Faces', 'Hands']);
  assert.deepEqual(b2.keep_tags, []);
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
  // Interim hidden chips: stored keeps normalize to resolve.
  assert.deepEqual(stored.tagStates, { Faces: 'resolve' });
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

test('Studio header pins: queue header piece + Save All hides/inert', () => {
  const studio = src('studio.js');
  assert.match(studio, /createQueueSavePanel\(\{/);
  assert.match(studio, /data-id="queue-savepanel"/);
  assert.ok(!studio.includes('data-id="queue-banner"'), 'no banner row');
  assert.ok(!studio.includes('<div class="row st-savebar">'), 'no rail savebar');
  assert.match(studio, /data-id="queue-head"/);
  assert.match(studio, /queueSavePanel\.headerEl/);
  assert.match(studio, /\.st-root\.st-queue-mode \.st-savedrop \{ display: none; \}/);
  assert.match(studio, /data-id="push-canvas"/);
  assert.match(studio, /data-id="save-toggle"/);
  // Header row order: candidates toggle, queue info, ⬇, Save, Save all.
  const order = ['data-id="cand-toggle"', 'data-id="queue-head"',
    'data-id="push-canvas"', 'data-id="save-toggle"', 'data-id="saveall"']
    .map(x => studio.indexOf(x));
  assert.ok(order.every((v, i) => v > 0 && (i === 0 || v > order[i - 1])),
    `header order ${order}`);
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
                       'is off until every tag resolves',
                       'Destination acts on']) {
    assert.ok(wt.includes(label), label);
  }
  // Compact chips (2026-12-17 screenshot): wrap/shrink/ellipsis
  // inside the host, never overflow it.
  assert.match(wt, /display:flex;gap:6px;flex-wrap:wrap/);
  assert.match(wt, /max-width:100%;min-width:0;box-sizing:border-box/);
  assert.match(wt, /wt-chiplabel/);
  assert.match(wt, /text-overflow:ellipsis;white-space:nowrap/);
  assert.match(wt, /marker\.textContent = 'current'/); // compact marker
  assert.doesNotMatch(wt, /\(current queue\)' : ''/);   // no parenthetical chip
  // Header piece: label ellipsizes, compact nav labels.
  assert.match(wt, /wt-queuehead-label/);
  assert.match(wt, /nextBtn\.textContent = 'Next ▸'/);
  assert.match(wt, /exitBtn\.textContent = '✕ Exit'/);
  // Phone restores 44px targets in both host modules.
  assert.match(src('studio.js'), /\.wt-queuehead button,/);
  assert.match(src('facecycle.js'), /\.wt-queuebanner button \{ min-height: 44px; \}/);
  // Pared explainer: one short line.
  assert.ok(wt.includes('Tap a tag to keep it queued; ✓ clears at finish.'));
});

test('FaceCycle pins: banner chips + finish, Export never completes', () => {
  const fc = src('facecycle.js');
  assert.match(fc, /showChips: false/);  // interim hidden chips
  assert.match(fc, /onFinishWithoutSaving/);
  const exportFn = fc.slice(fc.indexOf('exportComposite()'));
  assert.doesNotMatch(exportFn.slice(0, 600), /queueComplete|maybeComplete/);
});

test('interim hidden chips pins: flag on, hosts unappended, prompt chipless', () => {
  const wt = src('work-tags.js');
  assert.match(wt, /export const TAG_CHIPS_HIDDEN = true;/);
  assert.match(wt, /if \(!TAG_CHIPS_HIDDEN\) \{\s*el\.appendChild\(hint\)/);
  assert.match(wt, /el\.style\.display = TAG_CHIPS_HIDDEN \? 'none' : 'flex'/);
  assert.match(wt, /if \(!TAG_CHIPS_HIDDEN\) sheet\.appendChild\(chipsHost\)/);
  assert.match(wt, /All queue tags on this item clear at finish\./);
  // Keyboard finishes key off the header piece now the rail
  // glance renders nothing.
  assert.match(wt, /if \(headerEl\.style\.display === 'none'\) return;/);
});

// ── header Save dropdown (2026-12-17 consolidation) ─────────────────

import { QUEUE_FINISHES, lastFinishKind, finishOrder, queueFinishForKey,
         queueKeyTyping } from '../../frontend/js/modules/work-tags.js';

test('lastFinishKind: remembered finish wins, junk/absent = Save over', () => {
  assert.deepEqual(QUEUE_FINISHES, ['over', 'new', 'library', 'finish']);
  assert.equal(lastFinishKind('new'), 'new');
  assert.equal(lastFinishKind('finish'), 'finish');
  assert.equal(lastFinishKind(null), 'over');
  assert.equal(lastFinishKind('junk'), 'over');
});

test('queueFinishForKey: 1/2/3/4 map in order, others null', () => {
  assert.equal(queueFinishForKey('1'), 'over');
  assert.equal(queueFinishForKey('2'), 'new');
  assert.equal(queueFinishForKey('3'), 'library');
  assert.equal(queueFinishForKey('4'), 'finish');
  assert.equal(queueFinishForKey('5'), null);
  assert.equal(queueFinishForKey('n'), null);
});

test('queueKeyTyping: fields own their keys', () => {
  assert.equal(queueKeyTyping({ tagName: 'INPUT' }), true);
  assert.equal(queueKeyTyping({ tagName: 'TEXTAREA' }), true);
  assert.equal(queueKeyTyping({ tagName: 'SELECT' }), true);
  assert.equal(queueKeyTyping({ tagName: 'DIV', isContentEditable: true }), true);
  assert.equal(queueKeyTyping({ tagName: 'DIV' }), false);
  assert.equal(queueKeyTyping({ tagName: 'BUTTON' }), false);
  assert.equal(queueKeyTyping(null), false);
});

test('finishOrder: last-used primary first, rest in keyboard order', () => {
  assert.deepEqual(finishOrder('over'), ['over', 'new', 'library', 'finish']);
  assert.deepEqual(finishOrder('library'), ['library', 'over', 'new', 'finish']);
  assert.deepEqual(finishOrder('junk'), ['over', 'new', 'library', 'finish']);
});

test('header dropdown pins: Save menu, destination inside, gating', () => {
  const wt = src('work-tags.js');
  const studio = src('studio.js');
  assert.match(wt, /wt-queuehead/);
  assert.match(wt, /wt-queuesavemenu/);
  assert.match(wt, /saveBtn\.textContent = 'Save ▾'/);
  assert.match(wt, /bottom:calc\(100% \+ 6px\)/);
  assert.match(wt, /for \(const kind of finishOrder\(lastFinish\)\)/);
  assert.match(wt, /ellieedit\.workqueue\.lastFinish/);
  assert.match(wt, /Not yet — stay queued/);
  assert.match(wt, /wt-queuedetail/);
  assert.match(wt, /destination: \$\{destSummary\(\)\}/);
  assert.match(wt, /Ask each time/);
  assert.match(wt, /Set tagging picks its set in the finish prompt/);
  assert.match(wt, /queueKeyTyping\(e\.target\)/);
  assert.match(wt, /e\.ctrlKey \|\| e\.metaKey \|\| e\.altKey/);
  assert.match(wt, /function setGenerating\(running\)/);
  assert.ok(!wt.includes('setGenerating(running, landed)'), 'no landed-expand parameter');
  assert.ok(!studio.includes('openOverlayInImmersive'), 'immersive overlay never auto-opens on landing');
  assert.match(studio, /queueSavePanel\.setGenerating\(false\);/);
  assert.ok(!/setGenerating\(false,/.test(studio), 'landing passes no expand flag');
  assert.match(studio, /closeSaveDrop\(\);     \/\/ Save\/Finish menus close/);
  assert.match(wt, /if \(running\) closeMenu\(\);/);
  assert.match(studio, /queueSavePanel\.setGenerating\(true\)/);
  assert.match(wt, /kind === 'library' && keep\.length > 0/);
  assert.match(studio, /appendChild\(queueSavePanel\.headerEl\)/);
});

test('queue cards + listing minimize pins (2026-12-18)', async () => {
  const { clearArmAction, CLEAR_ARM_MS } = await import(
    '../../frontend/js/modules/work-tags.js');
  assert.equal(clearArmAction(null, 'a', 1000), 'arm');
  assert.equal(clearArmAction({ key: 'a', at: 1000 }, 'a', 1000 + CLEAR_ARM_MS), 'clear');
  assert.equal(clearArmAction({ key: 'a', at: 1000 }, 'b', 1500), 'arm');
  assert.equal(clearArmAction({ key: 'a', at: 1000 }, 'a', 1000 + CLEAR_ARM_MS + 1), 'arm');
  const wt = src('work-tags.js');
  assert.match(wt, /wt-queuecard/);
  assert.match(wt, /aspect-ratio:1/);
  assert.match(wt, /wt-queueoverlay/);
  assert.match(wt, /ℹ Info/);
  assert.match(wt, /Open in Gallery/);
  assert.match(wt, /ellieedit:library-open/);
  assert.match(wt, /Really clear\? ✓/);
  assert.match(wt, /wt-inprogress/);
  assert.match(wt, /minmax\(190px,1fr\)/);
  const gal = src('gallery.js');
  assert.match(gal, /toggle-folders/);
  assert.match(gal, /ellieedit\.gallery\.foldersMin/);
  assert.match(gal, /gal-folders-min/);
  const lib = src('library.js');
  assert.match(lib, /lib-toggle-tags/);
  assert.match(lib, /ellieedit\.library\.tagsMin/);
  assert.match(lib, /ellieedit:library-open/);
});
