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
