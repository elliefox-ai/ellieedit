// LoRA library filtering (2026-12-22, Alexander): Klein search "people"
// read "_Flux2Klein, 1 loras" over "no LoRAs match" — header counted
// root+search, list then applied a stale sub-folder chip. Model-folder
// filtering is intended and kept; count/chips/list must never contradict,
// the row cap must expand, and nested subfolders must render/search/pin.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  LORA_PAGE, loraRootOf, loraSubOf, loraDirPart, loraBaseName,
  loraMatchesQuery, pageLoraList, planLoraFolder, loraClassLabel,
} from '../../frontend/js/modules/studio-loras.js';
import { createPins } from '../../frontend/js/modules/foxden-loras.js';

const K = '_Flux2Klein';
const all = [
  `${K}\\people_v2.safetensors`,
  `${K}\\Style\\ink.safetensors`,
  `${K}\\Style\\Deep\\nested_ink.safetensors`,
  `${K}\\People\\crowd.safetensors`,
  '_Krea2\\people_krea.safetensors',
  'loose.safetensors',
];

// ── the reported bug, reproduced as a plan ──────────────────────────────
// Sub chip "Style" left over from browsing, then search "people":
// the old code counted 2 in-folder and rendered 0 of them.
{
  const plan = planLoraFolder(all, K, 'people', 'Style', undefined);
  assert.equal(plan.inFolder.length, 2);          // model filter kept: no Krea2
  assert.equal(plan.sub, null);                   // stale chip dropped, not applied
  assert.equal(plan.list.length, 2);
  assert.equal(plan.headerLabel, '2 loras');      // count == list, always
  assert.ok(plan.visible.some(n => n.includes('people_v2')));
}
// Exact Alexander shape: one match, stale sub, header must say 1 AND show it.
{
  const plan = planLoraFolder([`${K}\\people.safetensors`, `${K}\\Style\\ink.safetensors`],
    K, 'people', 'Style', undefined);
  assert.equal(plan.headerLabel, '1 loras');
  assert.deepEqual(plan.visible, [`${K}\\people.safetensors`]);
}
// A live sub chip narrows list and header together, visibly.
{
  const plan = planLoraFolder(all, K, '', 'Style', undefined);
  assert.equal(plan.sub, 'Style');
  assert.equal(plan.list.length, 2);              // ink + nested under Style
  assert.equal(plan.headerLabel, '2 of 4 loras');
  assert.deepEqual(plan.subs, [{ name: 'People', count: 1 }, { name: 'Style', count: 2 }]);
}
// No match anywhere in folder: count and list agree at zero.
{
  const plan = planLoraFolder(all, K, 'zzz', 'Style', undefined);
  assert.equal(plan.headerLabel, '0 loras');
  assert.equal(plan.list.length, 0);
  assert.equal(plan.sub, null);
}
// Invariant sweep: list is empty iff inFolder is empty; header never
// claims more than the list holds.
for (const q of ['', 'people', 'style', 'deep', 'zzz']) {
  for (const sub of [null, 'Style', 'People', 'Gone']) {
    const plan = planLoraFolder(all, K, q, sub, undefined);
    assert.equal(plan.list.length === 0, plan.inFolder.length === 0, `${q}/${sub}`);
    assert.ok(plan.visible.length <= plan.list.length);
  }
}

// ── expandable cap ──────────────────────────────────────────────────────
{
  const many = Array.from({ length: 156 }, (_, i) => `${K}\\lora_${String(i).padStart(3, '0')}.safetensors`);
  let plan = planLoraFolder(many, K, '', null, undefined);
  assert.equal(plan.headerLabel, '156 loras');
  assert.equal(plan.visible.length, LORA_PAGE);
  assert.equal(plan.hidden, 156 - LORA_PAGE);
  plan = planLoraFolder(many, K, '', null, plan.nextShown);
  assert.equal(plan.visible.length, LORA_PAGE * 2);
  plan = planLoraFolder(many, K, '', null, plan.nextShown);
  assert.equal(plan.visible.length, 156);
  assert.equal(plan.hidden, 0);
  // Search results page the same way — no dead-end note.
  const hits = planLoraFolder(many, K, 'lora_1', null, undefined);
  assert.equal(hits.list.length, 56);
  assert.equal(hits.hidden, 0);
  assert.deepEqual(pageLoraList([1, 2, 3], undefined, 2),
    { visible: [1, 2], hidden: 1, nextShown: 3 });
  assert.equal(pageLoraList([1, 2, 3], 99, 2).hidden, 0);   // shown clamps
}

// ── nested subfolders (depth > 2) ───────────────────────────────────────
{
  const deep = `${K}\\Style\\Deep\\Deeper\\nested_people.safetensors`;
  assert.equal(loraRootOf(deep), K);
  assert.equal(loraSubOf(deep), 'Style');                  // groups under first sub
  assert.equal(loraDirPart(deep), 'Style/Deep/Deeper');    // row shows the rest
  assert.equal(loraBaseName(deep), 'nested_people');
  assert.equal(loraDirPart(`${K}\\Style\\ink.safetensors`), 'Style');
  assert.equal(loraDirPart(`${K}\\top.safetensors`), '');
  assert.equal(loraRootOf('loose.safetensors'), '(root)');
  assert.equal(loraSubOf(`${K}\\top.safetensors`), null);
  // Findable by any segment, either separator typed.
  assert.ok(loraMatchesQuery(deep, 'deeper'));
  assert.ok(loraMatchesQuery(deep, 'Style\\Deep'));
  assert.ok(loraMatchesQuery(deep, 'NESTED_PEOPLE'));
  assert.ok(!loraMatchesQuery(deep, 'krea'));
  // Forward-slash names plan identically.
  const plan = planLoraFolder([deep.replace(/\\/g, '/')], K, 'people', 'Style', undefined);
  assert.equal(plan.list.length, 1);
  // Pinning carries the full deep name through to the payload untouched.
  const pins = createPins();
  pins.pin(deep, 0.8);
  assert.deepEqual(pins.payload(), [{ name: deep, strength_model: 0.8 }]);
}

// ── audit class filter + badge labels (2026-12-22) ─────────────────────
{
  const names = [`${K}\\a9.safetensors`, `${K}\\b4.safetensors`,
                 `${K}\\c9.safetensors`, `${K}\\d.safetensors`];
  const classes = { [names[0]]: 'klein-9b', [names[1]]: 'klein-4b',
                    [names[2]]: 'klein-9b' };
  const plan = planLoraFolder(names, K, '', null, undefined,
                              { classes, classFilter: 'klein-9b' });
  assert.deepEqual(plan.classes, [{ name: 'klein-4b', count: 1 },
                                  { name: 'klein-9b', count: 2 }]);
  assert.equal(plan.list.length, 2);
  assert.equal(plan.headerLabel, '2 of 4 loras');
  // Stale class filter drops instead of zeroing the list.
  const stale = planLoraFolder(names, K, '', null, undefined,
                               { classes, classFilter: 'sdxl' });
  assert.equal(stale.classFilter, null);
  assert.equal(stale.list.length, 4);
  assert.equal(loraClassLabel('klein-4b'), '4B');
  assert.equal(loraClassLabel('klein-9b'), '9B');
  assert.equal(loraClassLabel('unknown'), null);
}

// ── studio.js wiring pins ───────────────────────────────────────────────
{
  const studio = readFileSync(new URL('../../frontend/js/modules/studio.js', import.meta.url), 'utf8');
  // Typing a search clears the sub chip + paging (the other half of the fix).
  assert.match(studio, /loraUI\.q = q\.value;[\s\S]{0,400}loraUI\.sub = null;/);
  assert.match(studio, /planLoraFolder\(allLoras, f, loraUI\.q, loraUI\.sub, loraUI\.shown\[f\],/);
  assert.match(studio, /show more \(\+\$\{plan\.hidden\} more\)/);
  assert.match(studio, /show more \(\+\$\{page\.hidden\} more\)/);   // overlay too
  assert.doesNotMatch(studio, /more — use search/);                  // dead end gone
  assert.doesNotMatch(studio, /list\.slice\(0, 60\)/);
  // Active sub chip is visible and clearable.
  assert.match(studio, /clear sub-folder filter/);
  // Audit badges/filter + segregation rename wiring.
  assert.match(studio, /loraClasses = c\.lora_classes \|\| \{\};/);
  assert.match(studio, /ellieedit:loras-moved/);
  assert.match(studio, /pinsByVerb\.generate\.renameAll\(map\);\s*\n\s*pinsByVerb\.mask\.renameAll\(map\)/);
}
console.log('studio-loras: ok');
