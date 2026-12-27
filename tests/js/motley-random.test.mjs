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

// --- Face scope (2026-12-24) -------------------------------------------
// Default scope is 'character' and changes nothing about existing rolls.
assert.equal(a.scope, 'character');
const legacy = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 42, scope: 'character' });
assert.deepEqual(legacy, a);

// Determinism: same {mode, genre, castSize, scope, seed} -> byte-identical
// cast; scope change with the same seed -> fresh-but-stable (differs
// from character scope, but identical on re-roll).
const f1 = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 42, scope: 'face' });
const f2 = rollMotleyCast({ mode: 'serious', genre: 'modern', castSize: 5, seed: 42, scope: 'face' });
assert.deepEqual(f1, f2);
assert.notDeepEqual(f1.text, a.text);
assert.equal(f1.scope, 'face');
// Sub-seeds include the scope: slot streams differ per scope, per slot.
assert.ok(f1.slots.every(s => s.seed !== a.slots[s.slot - 1].seed), 'face slot seeds differ from character scope');

// Anchored face sentences: subject noun first, face vocabulary present,
// no outfit/blocking banks in the sentence.
const OUTFIT_WORDS = ['wearing', 'vest', 'cardigan', 'jacket', 'trousers', 'sweater', 'flannel'];
for (const s of f1.slots) {
  assert.ok(s.face, 'face fields present');
  assert.ok(s.sentence.startsWith(`A ${s.subject} with `), `face anchored on subject noun: ${s.sentence}`);
  assert.ok(s.sentence.includes(`is ${s.verb}`), `expression anchored as "is + phrase": ${s.sentence}`);
  assert.ok(s.sentence.includes(s.face.mark), 'signature mark present');
  for (const w of OUTFIT_WORDS) assert.ok(!s.sentence.includes(w), `no outfit vocabulary in face scope: "${w}" in ${s.sentence}`);
}

// No-repeat on the drawn face banks (16-entry banks cover cast 8).
const f8 = rollMotleyCast({ mode: 'serious', castSize: 8, seed: 9, scope: 'face' });
assert.ok(uniq(f8.slots.map(s => s.face.structure)), 'structures unique at 8');
assert.ok(uniq(f8.slots.map(s => s.face.eyes)), 'eyes unique at 8');
assert.ok(uniq(f8.slots.map(s => s.face.brows)), 'brows unique at 8');
assert.ok(uniq(f8.slots.map(s => s.face.hairStyle)), 'hair styles unique at 8');
assert.ok(uniq(f8.slots.map(s => s.face.mark)), 'signature marks unique at 8');
assert.ok(uniq(f8.slots.map(s => s.verb)), 'expressions unique at 8');
// Skin is a documented FREE bank (may repeat within a cast).
assert.ok(f8.slots.every(s => s.face.skin && s.face.hairColour), 'skin + hair colour present');

// Mode bundles still steer face scope: babe appends flirty expressions,
// satire appends persona expressions — visible in bank usage across seeds.
const FLIRTY = ['smiling slow', 'smouldering', 'the look that starts arguments', 'winking'];
const PERSONA_EXPR = ['politician', 'holding court', 'mugging', 'turning on the charm'];
const seenBabe = new Set();
const seenSatire = new Set();
for (let seed = 1; seed <= 12; seed++) {
  for (const s of rollMotleyCast({ mode: 'babe', castSize: 5, seed, scope: 'face' }).slots) {
    for (const phrase of FLIRTY) if (s.verb.includes(phrase)) seenBabe.add(phrase);
  }
  for (const s of rollMotleyCast({ mode: 'satire', castSize: 5, seed, scope: 'face' }).slots) {
    for (const phrase of PERSONA_EXPR) if (s.verb.includes(phrase)) seenSatire.add(phrase);
  }
}
assert.ok(seenBabe.size >= 2, 'babe flirty expressions appear in face verbs');
assert.ok(seenSatire.size >= 2, 'satire persona expressions appear in face verbs');

// Unknown scope falls back to character.
assert.equal(rollMotleyCast({ scope: 'nope', seed: 42 }).scope, 'character');

console.log('PASS motley-random face-scope');

// --- fdt scope (facedetailer, 2026-12-24) -------------------------------
// Determinism: same {scope, gender, castSize, seed} -> byte-identical.
const d1 = rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 5, seed: 42 });
const d2 = rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 5, seed: 42 });
assert.deepEqual(d1, d2);
assert.notDeepEqual(
  rollMotleyCast({ scope: 'fdt', gender: 'female', seed: 42 }).text,
  d1.text,
  'female differs from male at same seed');
assert.equal(d1.scope, 'fdt');
assert.ok(d1.brief.includes('· facedetailer'), 'brief shows facedetailer');
assert.ok(d1.text.includes('portrait framing'), 'fdt keeps the portrait framing line');

// Weight passthrough: anchored slots carry (:1.2) male / (:1.3) female;
// (expressively:1.1) is literal and always present; the optional nose
// clause carries (:1.3) when it fires.
assert.ok(d1.slots.some(s => !s.anchorless), 'seed 42 has anchored slots');
assert.ok(d1.slots.filter(s => !s.anchorless).every(s => /:1\.2\)/.test(s.fdt)), 'male anchor weight (:1.2)');
const dF = rollMotleyCast({ scope: 'fdt', gender: 'female', castSize: 5, seed: 42 });
assert.ok(dF.slots.filter(s => !s.anchorless).every(s => /:1\.3\)/.test(s.fdt)), 'female anchor weight (:1.3)');
let noseSeen = false;
for (let seed = 1; seed <= 40; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'mixed', castSize: 8, seed }).slots) {
    assert.ok(s.fdt.includes('(expressively:1.1)'), 'expression weight always present');
    const nose = /\(([a-z ]+) nose:1\.3\),/.exec(s.fdt);
    if (nose) { noseSeen = true; assert.ok(!/[A-Z]/.test(nose[1]), 'nose weight is the passthrough'); }
  }
}
assert.ok(noseSeen, 'nose (:1.3) clause fires across seeds');

// Chance groups both emit and skip across seeds: facial hair is a
// 1-in-4 group on the male head; scars are honest 1-in-40 marks.
let fh = 0, total = 0, scars = 0;
for (let seed = 1; seed <= 40; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 5, seed }).slots) {
    total++;
    if (s.fdt.includes('facial hair')) fh++;
    if (/scar|nose break/i.test(s.fdt)) scars++;
  }
}
assert.ok(total === 200, '200 male rolls sampled');
// Nominal 1-in-4; at n=200 binomial noise (σ≈3%) makes a hard 25%
// floor flake ~30% of the time, so the floor is 15%.
assert.ok(fh / total >= 0.15 && fh / total <= 0.75, `facial hair 25-75% (got ${(100 * fh / total).toFixed(1)}%)`);
// Honest rare rates: scars fire occasionally (1-in-40 per mark).
let scarTotal = 0;
for (let seed = 1; seed <= 100; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 5, seed }).slots) {
    scarTotal++;
    if (/scar|nose break/i.test(s.fdt)) scars++;
  }
}
assert.ok(scarTotal === 500, '500 rolls sampled for scars');
assert.ok(scars > 0, `scars occasionally fire (got ${scars}/500)`);
assert.ok(scars / scarTotal <= 0.25, `scars stay occasional (got ${(100 * scars / scarTotal).toFixed(1)}%)`);

// Heritage: {4::|...} fires ~25% (15-35% window over 200 rolls).
let heritage = 0;
for (let seed = 1; seed <= 40; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'mixed', castSize: 5, seed }).slots) {
    if (s.fdt.includes('facial structure')) heritage++;
  }
}
assert.ok(heritage / 200 >= 0.15 && heritage / 200 <= 0.35, `heritage 15-35% (got ${(100 * heritage / 200).toFixed(1)}%)`);

// Anchorless slots: ~1-in-4 emit no anchor line (15-35% over 200 rolls).
let anchorless = 0;
for (let seed = 1; seed <= 40; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'mixed', castSize: 5, seed }).slots) {
    if (s.anchorless) {
      anchorless++;
      assert.ok(!/\(.*:1\.[23]\)/.test(s.fdt.split('\n')[0]), 'anchorless slot has no anchor line');
      assert.equal(s.anchor, null, 'anchorless slot anchor is null');
    }
  }
}
assert.ok(anchorless / 200 >= 0.15 && anchorless / 200 <= 0.35, `anchorless 15-35% (got ${(100 * anchorless / 200).toFixed(1)}%)`);

// Gender honored: female rolls carry the female line, never the male
// one; mixed shows both genders over 40 rolls.
const mixedGenders = new Set();
for (let seed = 1; seed <= 8; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'female', castSize: 5, seed }).slots) {
    assert.ok(s.fdt.includes('female, feminine'), 'female line present');
    assert.ok(!s.fdt.includes('male, masculine'), 'no male line on female roll');
  }
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 5, seed }).slots) {
    assert.ok(s.fdt.includes('male, masculine'), 'male line present');
  }
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'mixed', castSize: 5, seed }).slots) {
    mixedGenders.add(s.gender);
  }
}
assert.ok(mixedGenders.has('male') && mixedGenders.has('female'), 'mixed shows both genders over 40 rolls');

// Well-formed output: no unexpanded braces; clean whitespace; no
// word-jam adjacency between expanded groups (spacing normalization).
for (let seed = 1; seed <= 40; seed++) {
  for (const s of rollMotleyCast({ scope: 'fdt', gender: 'mixed', castSize: 8, seed }).slots) {
    assert.ok(!s.fdt.includes('{') && !s.fdt.includes('}'), 'no unexpanded group braces');
    assert.ok(!/ {2}/.test(s.fdt), 'no double spaces');
    assert.ok(!s.fdt.includes(' ,') && !s.fdt.includes(' .'), 'no space before , or .');
    assert.ok(!/,\s*\./.test(s.fdt), 'no comma before full stop');
    assert.ok(!/,,/.test(s.fdt), 'no doubled commas');
    // No lowercase-jammed-into-uppercase across feature lines (skip
    // line 1: anchor names legitimately contain e.g. "McPhee").
    for (const line of s.fdt.split('\n').slice(1)) {
      assert.ok(!/[a-z][A-Z]/.test(line), `no word-jam adjacency: ${line.slice(0, 60)}`);
    }
  }
}

// Banks: nose entries all distinct; eye bank >= 16 distinct entries
// (checked against the module source, which owns the template text).
{
  const fs = await import('node:fs');
  const src = fs.readFileSync(new URL('../../frontend/js/modules/motley-random.js', import.meta.url), 'utf8');
  const nose = /\{1::\|4::\(\{([^}]*)\} nose/.exec(src);
  assert.ok(nose, 'nose bank found in template');
  const noseAlts = nose[1].split('|');
  assert.ok(new Set(noseAlts).size === noseAlts.length, `nose bank all distinct (${noseAlts.length})`);
  const eyes = /\{wide-set\|narrow\|large\|upturned\|downturned\}\} \{([^}]*)\} eyes/.exec(src);
  assert.ok(eyes, 'eye bank found in template');
  const eyeAlts = eyes[1].split('|');
  assert.ok(eyeAlts.length >= 16, `eye bank >= 16 (got ${eyeAlts.length})`);
  assert.ok(new Set(eyeAlts).size === eyeAlts.length, `eye bank all distinct (${eyeAlts.length})`);
}

// Anchors: no-repeat within a cast per gender list at cast 8.
const uniqA = arr => new Set(arr).size === arr.length;
const m8 = rollMotleyCast({ scope: 'fdt', gender: 'male', castSize: 8, seed: 9 });
const fm8 = rollMotleyCast({ scope: 'fdt', gender: 'female', castSize: 8, seed: 9 });
assert.ok(uniqA(m8.slots.map(s => s.anchor).filter(a => a !== null)), 'male anchors unique at 8');
assert.ok(uniqA(fm8.slots.map(s => s.anchor).filter(a => a !== null)), 'female anchors unique at 8');

console.log('PASS motley-random fdt-scope');
