import assert from 'node:assert/strict';
import {
  rollMotleyCast, clampCastSize, resolveMode,
  MOTLEY_MODES, MOTLEY_GENRES, MOTLEY_MAX_CAST, MOTLEY_DEFAULT_CAST,
} from '../../frontend/js/modules/motley-random.js';

// Constants: ceiling is 1–8, default 5 — the ceiling decision is still
// open, so it must NOT be hard-coded to 4 anywhere.
assert.equal(MOTLEY_MAX_CAST, 8);
assert.equal(MOTLEY_DEFAULT_CAST, 5);
assert.deepEqual(MOTLEY_MODES, ['serious', 'satire', 'babe', 'random']);
assert.ok(MOTLEY_GENRES.includes('modern'));

// clampCastSize: bounds + garbage safety
assert.equal(clampCastSize(5), 5);
assert.equal(clampCastSize(1), 1);
assert.equal(clampCastSize(8), 8);
assert.equal(clampCastSize(0), 1);
assert.equal(clampCastSize(99), 8);
assert.equal(clampCastSize(NaN), 5);
assert.equal(clampCastSize('3'), 3);

// Determinism: same inputs -> byte-identical cast (deep equal); a
// different seed -> a different cast.
const a = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 42 });
const b = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 42 });
assert.deepEqual(a, b);
const c = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 43 });
assert.notDeepEqual(a.text, c.text);

// Shape: slots carry the schema §5 Goonies fields; brief is one line.
assert.equal(a.castSize, 5);
assert.equal(a.slots.length, 5);
assert.equal(a.mode, 'serious');
assert.equal(a.genre, 'modern');
assert.equal(a.seed, 42);
assert.ok(!a.brief.includes('\n'));
assert.ok(a.brief.includes('5 characters'));
assert.ok(a.brief.includes('modern'));
assert.ok(a.brief.includes('serious'));
assert.ok(a.brief.includes('seed 42'));
assert.ok(a.text.length > a.brief.length);
for (const s of a.slots) {
  assert.ok(s.colour && s.silhouette && s.signatureItem && s.verb, 'Goonies sentence parts present');
  assert.ok(s.bodyType && s.persona && s.hair && s.hair.colour && s.hair.length);
  assert.ok(s.sentence.includes(s.signatureItem));
  assert.ok(s.sentence.includes(s.verb));
  assert.ok(['pair_with_1', 'pair_with_2', 'solo', 'detached'].includes(s.blocking));
}

// Anchored sentences (2026-11-28, Alexander): every character clause
// is a full sentence with a subject noun first — "A woman wearing a
// teal vest ..., a pencil tucked in a messy bun, is tasting a
// strawberry, eyes closed" — never a bare fragment. The verb renders
// as "is + verb phrase": the bank's stative entries take "is +
// participle" ("is perched", "is slumped", "is hunched", "is asleep"),
// which is the same present-continuous family as "is tasting".
assert.equal(a.subject, 'woman');
for (const s of a.slots) {
  assert.equal(s.subject, 'woman');
  assert.ok(s.sentence.startsWith('A woman wearing '), `anchored subject: ${s.sentence}`);
  assert.ok(s.sentence.includes('wearing'), 'wearing present');
  assert.ok(s.sentence.includes(`is ${s.verb}`), `verb anchored as "is + verb": ${s.sentence}`);
}
// Subject noun: "man" rolls "A man ...", anything else falls back to
// the v1 default "woman".
const men = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 3, seed: 42, subject: 'man' });
assert.equal(men.subject, 'man');
assert.ok(men.slots.every(s => s.sentence.startsWith('A man wearing ')), 'man subject anchors');
assert.ok(men.slots.every(s => s.sentence.includes(`is ${s.verb}`)), 'man verbs anchored');
assert.equal(rollMotleyCast({ subject: 'robot', seed: 1 }).subject, 'woman');

// Distribution: no repeats in a cast — body type, persona, fit,
// signature item, colour, hair colour are all unique per cast.
const uniq = arr => new Set(arr).size === arr.length;
assert.ok(uniq(a.slots.map(s => s.bodyType)), 'body types unique');
assert.ok(uniq(a.slots.map(s => s.persona)), 'personas unique');
assert.ok(uniq(a.slots.map(s => s.silhouette)), 'fits unique');
assert.ok(uniq(a.slots.map(s => s.signatureItem)), 'signature items unique');
assert.ok(uniq(a.slots.map(s => s.colour)), 'colours unique');
assert.ok(uniq(a.slots.map(s => s.verb)), 'verbs unique');

// Satire weights the lead persona but must not duplicate one: the
// weighted lead swaps into slot 1, so no-repeat still holds.
const sat = rollMotleyCast({ mode: 'satire', castSize: 8, seed: 7 });
assert.ok(uniq(sat.slots.map(s => s.persona)), 'personas unique under satire weighting');
assert.ok(uniq(sat.slots.map(s => s.verb)), 'verbs unique at 8');

// Blocking: slots 1–2 pair, exactly one detached at cast 5, rest solo.
assert.equal(a.slots[0].blocking, 'pair_with_2');
assert.equal(a.slots[1].blocking, 'pair_with_1');
assert.equal(a.slots.filter(s => s.blocking === 'detached').length, 1);
assert.ok(a.slots.slice(2).every(s => s.blocking === 'solo' || s.blocking === 'detached'));

// Edge casts: 1 is solo, 2 is a pair with no detached, 8 fills.
const one = rollMotleyCast({ castSize: 1, seed: 7 });
assert.equal(one.slots.length, 1);
assert.equal(one.slots[0].blocking, 'solo');
const two = rollMotleyCast({ castSize: 2, seed: 7 });
assert.deepEqual(two.slots.map(s => s.blocking), ['pair_with_2', 'pair_with_1']);
const eight = rollMotleyCast({ castSize: 8, seed: 7 });
assert.equal(eight.slots.length, 8);
assert.ok(uniq(eight.slots.map(s => s.bodyType)), 'body types unique at 8');
assert.ok(uniq(eight.slots.map(s => s.persona)), 'personas unique at 8');

// Modes: satire and babe resolve as named; random resolves to one of
// the three real modes (never 'random' itself); unknown mode falls
// back to serious; unknown genre falls back to modern.
assert.equal(rollMotleyCast({ mode: 'satire', seed: 1 }).mode, 'satire');
assert.equal(rollMotleyCast({ mode: 'babe', seed: 1 }).mode, 'babe');
assert.ok(['serious', 'satire', 'babe'].includes(rollMotleyCast({ mode: 'random', seed: 1 }).mode));
assert.equal(rollMotleyCast({ mode: 'nope', seed: 1 }).mode, 'serious');
assert.equal(rollMotleyCast({ genre: 'nope', seed: 1 }).genre, 'modern');
assert.equal(rollMotleyCast({ genre: 'fantasy', seed: 1 }).genre, 'fantasy');

// resolveMode is the same rule, exposed for the panel.
assert.ok(['serious', 'satire', 'babe'].includes(resolveMode('random', () => 0.5)));
assert.equal(resolveMode('serious', () => 0.5), 'serious');

console.log('PASS motley-random');
