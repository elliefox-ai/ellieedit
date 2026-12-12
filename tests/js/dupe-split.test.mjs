// Split mode (2026-12-12) — break a large chained family into true
// families from the Grid: group assignment (A/B/C…), suggest groups
// (server components at the attachment bound), remainder stay/release,
// landing kept/queue. Pure helpers from dupe-view.js + wiring pins
// (dupe.js is DOM-bound).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  splitGroupLabel, splitGroupColor, splitAssign, splitRangeAssign,
  splitSuggestAssign, splitSummary, splitGroupsPayload,
  SPLIT_MAX_GROUPS,
} from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};

const M = (n) => Array.from({ length: n }, (_, i) => ({ path: `m${i}.png` }));

test('splitGroupLabel letters A..Z, ? beyond', () => {
  assert.equal(splitGroupLabel(0), 'A');
  assert.equal(splitGroupLabel(25), 'Z');
  assert.equal(splitGroupLabel(26), '?');
  assert.equal(SPLIT_MAX_GROUPS, 26);
});

test('splitGroupColor is stable per group and cycles', () => {
  assert.equal(splitGroupColor(0), splitGroupColor(12));
  assert.notEqual(splitGroupColor(0), splitGroupColor(1));
});

test('splitAssign: assign, tap again unassigns, other group moves', () => {
  let a = splitAssign({}, 'm0.png', 0);
  assert.deepEqual(a, { 'm0.png': 0 });
  a = splitAssign(a, 'm0.png', 0);
  assert.deepEqual(a, {});
  a = splitAssign(splitAssign({}, 'm0.png', 0), 'm0.png', 1);
  assert.deepEqual(a, { 'm0.png': 1 });
});

test('splitAssign never mutates the input map', () => {
  const before = { 'm0.png': 0 };
  splitAssign(before, 'm1.png', 1);
  assert.deepEqual(before, { 'm0.png': 0 });
});

test('splitRangeAssign assigns the whole range, either direction', () => {
  const members = M(6);
  assert.deepEqual(splitRangeAssign(members, {}, 1, 3, 0),
    { 'm1.png': 0, 'm2.png': 0, 'm3.png': 0 });
  assert.deepEqual(splitRangeAssign(members, {}, 3, 1, 1),
    { 'm1.png': 1, 'm2.png': 1, 'm3.png': 1 });
  // range assign overwrites other groups, never toggles off
  assert.deepEqual(
    splitRangeAssign(members, { 'm2.png': 1 }, 1, 3, 0)['m2.png'], 0);
});

test('splitSuggestAssign fills assignments from server groups', () => {
  const { assign, groupCount } = splitSuggestAssign(
    [['a.png', 'b.png'], ['c.png', 'd.png', 'e.png']]);
  assert.deepEqual(assign,
    { 'a.png': 0, 'b.png': 0, 'c.png': 1, 'd.png': 1, 'e.png': 1 });
  assert.equal(groupCount, 2);
  assert.deepEqual(splitSuggestAssign([]), { assign: {}, groupCount: 0 });
});

test('splitSummary counts valid/singleton/unassigned honestly', () => {
  const members = M(8);
  const assign = { 'm0.png': 0, 'm1.png': 0, 'm2.png': 1,
                   'm3.png': 2, 'm4.png': 2, 'm5.png': 2 };
  const s = splitSummary(members, assign, 3);
  assert.deepEqual(s.counts, [2, 1, 3]);
  assert.equal(s.valid, 2);
  assert.equal(s.singletons, 1);
  assert.equal(s.grouped, 5);
  assert.equal(s.unassigned, 3);       // singleton counts as unassigned
  assert.equal(s.canCommit, true);
});

test('splitSummary: one group covering everyone cannot commit', () => {
  const members = M(3);
  const assign = { 'm0.png': 0, 'm1.png': 0, 'm2.png': 0 };
  assert.equal(splitSummary(members, assign, 1).canCommit, false);
  assert.equal(splitSummary(members, {}, 2).canCommit, false);
});

test('splitGroupsPayload keeps group order, drops empty groups', () => {
  const members = M(5);
  const assign = { 'm4.png': 1, 'm1.png': 0, 'm0.png': 0, 'm3.png': 1 };
  assert.deepEqual(splitGroupsPayload(members, assign, 3),
    [['m0.png', 'm1.png'], ['m3.png', 'm4.png']]);
});

// ── wiring pins ─────────────────────────────────────────────────────
pin("splitBtn.id = 'ss-grid-split'", 'grid header has the Split toggle');
pin("'✂ Split family into groups'", 'rail ⋯ menu + committed split entry');
pin("suggestBtn.id = 'ss-split-suggest'", 'Suggest groups button');
pin('/split-suggest', 'suggest reads the server components');
pin("commitSplit.id = 'ss-split-commit'", 'Commit split button');
pin('`/families/${fid}/split`', 'commit posts to the split endpoint');
pin("addBtn.id = 'ss-split-add-group'", 'add-group control');
pin("remSeg.id = 'ss-split-remainder'", 'remainder stay/release choice');
pin("landSeg.id = 'ss-split-landing'", 'landing kept/queue choice');
pin('split-badge', 'group letter badge on assigned cells');
pin('Esc exits split mode without writing',
  'Esc exits split without writing');
pin('verdict letters must not mark',
  'verdict keys inert behind split mode');
pin('entering\n    // or leaving split mode preserves marks',
  'split preserves draft marks (stated choice)');
