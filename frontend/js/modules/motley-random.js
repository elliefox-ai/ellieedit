// Motley randomizer — Studio proof (2026-11-28).
//
// Pure roll logic: a master seed in, a cast of Goonies one-sentence
// characters out. No DOM, no fetch — the Studio panel in studio.js is
// the only caller. Ports the shape of SceneGen's Cast Bus + Character
// Roller (see ~/workspace/image_templates/motley-cast-schema.md §5):
//   - one colour, one fit, one signature item, one verb per character
//   - every character clause is an anchored full sentence, not a
//     fragment: "A woman wearing a teal vest ..., a pencil tucked in
//     a messy bun, is tasting a strawberry, eyes closed." The subject
//     noun is the anchor — text encoders do better with at least
//     basic semantic context (Alexander, 2026-11-28). The verb
//     renders as present-continuous/stative "is + verb phrase"
//     ("is tasting", "is hunched over a sandwich", "is slumped").
//   - distribution enforced at cast level: body type, persona, wardrobe
//     fit and signature item are drawn with NO repeats in a cast
//   - blocking assigned per slot: a pair interacting, the rest solo,
//     one detached watching (cast of 3+)
//   - deterministic: the same {mode, genre, castSize, seed} rolls the
//     same cast, every time, on every machine (sub-seeds are hashed
//     from "seed:slot", mirroring the Bus's blake2b split).
//
// Modes are data, not code (schema §1): serious / satire / babe /
// random, each a bundle of the Roller dials. Genre is single only in
// this proof (mix / nexus later). Cast size 1–8, default 5 — the
// ceiling is still an open decision (Alexander has not picked), so it
// is NOT hard-coded to 4 anywhere here.
//
// Deliberately left out of this proof: genre mix, profiles, the
// style-manager drawer, and per-slot reroll (Reroll re-rolls the
// whole cast with a fresh seed).

export const MOTLEY_MODES = ['serious', 'satire', 'babe', 'random'];
export const MOTLEY_GENRES = [
  'modern', 'fantasy', 'sci_fi', 'western', 'noir',
  'cyberpunk', 'historical', 'post_apocalyptic', 'mythology', 'steampunk',
];
export const MOTLEY_MAX_CAST = 8;
export const MOTLEY_DEFAULT_CAST = 5;

// Mode bundles (schema §1). register/heat/consistency are carried so a
// future Comfy port can read them off the roll; the Studio proof uses
// them only to steer the banks (ordinary vs. daring fits, persona
// weighting for satire).
export const MOTLEY_MODE_BUNDLES = {
  serious: { register: 'authentic', heat: 'off', consistency: 0.9, personaWeights: {} },
  satire: { register: 'pulp', heat: 'off', consistency: 0.6, personaWeights: { charmer: 2, leader: 2, gala: 2 } },
  babe: { register: 'pulp', heat: 'flirty', consistency: 0.6, personaWeights: {} },
  random: { register: 'roll', heat: 'roll', consistency: 'roll', personaWeights: {} },
};

const COLOURS = [
  'mustard', 'teal', 'crimson', 'olive', 'lilac', 'rust',
  'navy', 'plum', 'forest green', 'ochre', 'dusty pink', 'charcoal',
];

// Ordinary everyday fits — concrete garments, no designer labels, no
// runway, no glamour (the Goonies rule).
const FITS = [
  'sweater over a button-up with plaid trousers',
  'Hawaiian shirt open over a tank with a denim skirt',
  'vest over a striped long-sleeve with grey sweatpants',
  'long open cardigan with wide-leg trousers',
  'cropped sweater with a pleated plaid skirt',
  'denim jacket over a striped tee with cargo pants',
  'flannel shirt with rolled sleeves and high-waisted jeans',
  'linen shirt with wide-leg trousers',
  'plaid shirt with overalls',
  'leather jacket over a floral dress',
  'zip-up tracksuit with white trainers',
  'tweed jacket with a plaid skirt',
  'hi-vis vest over a flannel shirt with work trousers',
  'scrubs under a denim jacket',
  'tie-dye hoodie with cargo pants and headphones',
  'sequin dress with a cropped jacket',
];

// Daring fits — babe mode only. Concrete garments, never the word
// "revealing": attitude + garment, at mainstream beer-ad level.
const DARING_FITS = [
  'cropped top with visible midriff and high-waisted shorts',
  'off-shoulder top with a slit skirt',
  'fitted tank with denim shorts',
  'halter top with wide-leg trousers',
  'knotted tie-dye top with a star-spangled yellow blaster',
  'majorette bodysuit with a cropped bolero jacket',
];

const SIGNATURE_ITEMS = [
  'a pencil tucked in a messy bun',
  'a hard hat under one arm',
  'a coffee cup in both hands',
  'a newspaper folded under one arm',
  'headphones around the neck',
  'a worn leather satchel',
  'a red bandana knotted at the neck',
  'chunky high-tops, laces undone',
  'knee socks with Mary Janes',
  'a tool belt with a tape measure',
  'a tote bag of apples',
  'jukebox tokens in one fist',
  'fuzzy slippers',
  'a stethoscope around the neck',
  'a fishing hat with lures',
  'a wristwatch checked twice',
];

const VERBS = [
  'perched on a dryer, sorting laundry',
  'leaning against the wall, reading the paper',
  'slumped on the bench, feet kicked out',
  'peering down the street, impatient',
  'hunched over a sandwich',
  'calling out to someone out of view',
  'laughing with the vendor over the counter',
  'tasting a strawberry, eyes closed',
  'haggling over tomatoes',
  'lacing a shoe, mid-laugh',
  'mid-release, following through on the lane',
  'asleep in the booth, coffee going cold',
  'on the phone by the jukebox',
  'staring out the window',
  'carrying a crate of apples',
  'gesturing with a tablet',
];

const BODY_TYPES = [
  'tall and lean', 'short and sturdy', 'broad-shouldered', 'petite',
  'lanky', 'stocky', 'curvy', 'wiry',
];

const PERSONAS = [
  'warrior', 'worker', 'scholar', 'healer', 'leader',
  'drifter', 'athlete', 'caregiver', 'charmer', 'gala',
];

const HAIR_COLOURS = [
  'black', 'brown', 'blonde', 'auburn', 'red', 'grey', 'platinum', 'dark brown',
];

const HAIR_LENGTHS = ['cropped', 'short', 'shoulder-length', 'long', 'tied back'];

// --- deterministic RNG -------------------------------------------------
// mulberry32 over a cyrb53 hash: same seed string -> same stream, on
// every machine (no Math.random anywhere in the roll path).

function hash53(str, seed = 0) {
  let h1 = 0xdeadbeef ^ seed, h2 = 0x41c6ce57 ^ seed;
  for (let i = 0; i < str.length; i++) {
    const ch = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return [h2 >>> 0, h1 >>> 0];
}

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Shuffled copy of an array under a seeded rng (Fisher–Yates).
function shuffled(arr, rng) {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function pick(arr, rng) {
  return arr[Math.floor(rng() * arr.length)];
}

// Weighted pick: entries [value, weight]; satire weights charmer /
// leader / gala 2× (schema §1) — a weighting, never a lock.
function weightedPick(entries, rng) {
  let total = 0;
  for (const [, w] of entries) total += w;
  let r = rng() * total;
  for (const [v, w] of entries) {
    r -= w;
    if (r <= 0) return v;
  }
  return entries[entries.length - 1][0];
}

export function clampCastSize(n) {
  const v = Number.isFinite(Number(n)) ? Math.floor(Number(n)) : MOTLEY_DEFAULT_CAST;
  return Math.min(MOTLEY_MAX_CAST, Math.max(1, v));
}

export function resolveMode(mode, rng) {
  if (mode === 'random') return pick(['serious', 'satire', 'babe'], rng);
  return MOTLEY_MODES.includes(mode) ? mode : 'serious';
}

// Roll one cast. Returns { mode, genre, castSize, seed, subject, brief,
// text, slots }. `text` is the full rolled context prompt; `brief` is
// the one-line summary shown in the panel (no newlines).
// `subject` is the cast's subject noun ("woman" default — v1 motley
// casts are women unless the mode/genre says otherwise; "man" is the
// only other accepted value, anything else falls back to "woman").
// Every slot composes to an anchored sentence:
//   "A {subject} wearing {a|an} {colour} {silhouette}, {signature item}, is {verb}"
export function rollMotleyCast({ mode = 'serious', genre = 'modern', castSize = 5, seed = 0, subject = 'woman' } = {}) {
  const n = clampCastSize(castSize);
  const subjectNoun = subject === 'man' ? 'man' : 'woman';
  const masterSeed = Number.isFinite(Number(seed)) ? Math.floor(Number(seed)) >>> 0 : 0;
  const modeRng = mulberry32(hash53(`motley:${masterSeed}:mode`)[0]);
  const resolved = resolveMode(mode, modeRng);
  const bundle = MOTLEY_MODE_BUNDLES[resolved];
  const genreId = MOTLEY_GENRES.includes(genre) ? genre : 'modern';

  // Distribution: shuffle each axis once, deal in slot order — no
  // repeats in a cast, and a reroll of one slot (later) cannot move
  // the others because each slot's stream is keyed by its own index.
  const slotRng = i => mulberry32(hash53(`motley:${masterSeed}:${i}`)[0]);
  const colours = shuffled(COLOURS, mulberry32(hash53(`motley:${masterSeed}:colours`)[0]));
  const bodies = shuffled(BODY_TYPES, mulberry32(hash53(`motley:${masterSeed}:bodies`)[0]));
  const items = shuffled(SIGNATURE_ITEMS, mulberry32(hash53(`motley:${masterSeed}:items`)[0]));
  const hairs = shuffled(HAIR_COLOURS, mulberry32(hash53(`motley:${masterSeed}:hair`)[0]));
  const fitBank = resolved === 'babe' ? [...FITS, ...DARING_FITS] : FITS;
  const fits = shuffled(fitBank, mulberry32(hash53(`motley:${masterSeed}:fits`)[0]));
  // Verbs are dealt from a shuffled bank too — the same verb twice in
  // one cast reads as a copy error, and the bank (16) covers cast 8.
  const verbs = shuffled(VERBS, mulberry32(hash53(`motley:${masterSeed}:verbs`)[0]));

  // Personas: satire weights charmer/leader/gala, otherwise a plain
  // shuffle — no repeats either way while the cast fits in the bank.
  // The weighted lead is swapped into slot 1, never overwritten in,
  // so the shuffle's no-repeat still holds.
  const personaPool = shuffled(PERSONAS, mulberry32(hash53(`motley:${masterSeed}:personas`)[0]));
  if (resolved === 'satire') {
    const weighted = PERSONAS.map(p => [p, bundle.personaWeights[p] || 1]);
    const lead = weightedPick(weighted, mulberry32(hash53(`motley:${masterSeed}:lead`)[0]));
    const at = personaPool.indexOf(lead);
    [personaPool[0], personaPool[at]] = [personaPool[at], personaPool[0]];
  }

  // Blocking: slots 1–2 interact as a pair; one slot (of 3+) is
  // detached, watching; the rest are solo, absorbed in their own thing.
  const detachedSlot = n >= 3
    ? 2 + Math.floor(mulberry32(hash53(`motley:${masterSeed}:detached`)[0])() * (n - 2))
    : -1;

  const slots = [];
  for (let i = 0; i < n; i++) {
    const rng = slotRng(i);
    const blocking = n === 1 ? 'solo'
      : i < 2 ? (i === 0 ? 'pair_with_2' : 'pair_with_1')
      : i === detachedSlot ? 'detached' : 'solo';
    const slot = {
      slot: i + 1,
      seed: hash53(`motley:${masterSeed}:${i}`)[0],
      blocking,
      genre: genreId,
      subject: subjectNoun,
      colour: colours[i % colours.length],
      silhouette: fits[i % fits.length],
      fitQuirk: fits[i % fits.length],
      signatureItem: items[i % items.length],
      verb: verbs[i % verbs.length],
      bodyType: bodies[i % bodies.length],
      persona: personaPool[i % personaPool.length],
      hair: {
        length: pick(HAIR_LENGTHS, rng),
        colour: hairs[i % hairs.length],
      },
    };
    // Anchored sentence (2026-11-28): a subject noun first, then the
    // fit, then the signature item, then the verb as "is + verb
    // phrase" — never a bare fragment. The "is" governs the whole
    // verb phrase, stative entries included ("is perched", "is
    // slumped", "is hunched", "is asleep", "is mid-release").
    const article = /^[aeiou]/i.test(slot.colour) ? 'an' : 'a';
    slot.sentence = `A ${slot.subject} wearing ${article} ${slot.colour} ${slot.silhouette}, ${slot.signatureItem}, is ${slot.verb}`;
    slots.push(slot);
  }

  const sentences = slots.map(s => s.sentence).join('; ');
  const text = `A motley cast of ${n} in ${genreId}, ${resolved} mode: ${sentences}. `
    + `Two interact directly, one does their own thing, one stands apart — full body, candid, caught mid-moment, vibrant saturated colour, clean normalized light.`;
  const brief = `${n} characters · ${genreId} · ${resolved} · seed ${masterSeed}`;
  return { mode: resolved, genre: genreId, castSize: n, seed: masterSeed, subject: subjectNoun, brief, text, slots };
}
