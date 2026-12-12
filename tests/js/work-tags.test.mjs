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
