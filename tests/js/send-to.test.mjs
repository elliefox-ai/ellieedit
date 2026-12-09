// Cross-tab "send to" router — pure logic (work order v1.4).
// Run: node --test tests/js/send-to.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { routeSend, planSend, normalizeSend, nameFromUrl, receiptText, gate,
  cleanRecipe, SEND_TARGETS, FACECYCLE_MAX } from '../../frontend/js/send-to.js';
import { planFaceCycleHandoff } from '../../frontend/js/handoff.js';

const G = '/api/gallery/file?path=out%2Fa.png';

test('targets: the five tabs the matrix touches (Filters joined 2026-10-31)', () => {
  assert.deepEqual([...SEND_TARGETS].sort(), ['facecycle', 'filters', 'foxden', 'puppet', 'studio', 'update']);
});

test('refuses unknown targets and empty / junk payloads', () => {
  assert.match(routeSend({ target: 'nope', urls: [G] }).error, /Unknown send target/);
  assert.match(routeSend({ target: 'puppet', urls: [] }).error, /Nothing to send/);
  assert.match(routeSend({ target: 'puppet' }).error, /Nothing to send/);
  assert.match(routeSend(null).error, /Unknown send target/);
});

test('data rule: data/blob/javascript urls are never routed', () => {
  for (const bad of ['data:image/png;base64,AAAA', 'blob:http://x/1', 'javascript:alert(1)', '']) {
    assert.match(routeSend({ target: 'foxden', urls: [bad] }).error, /Nothing to send/);
  }
  // a junk entry beside a good one is dropped, the good one survives
  const r = routeSend({ target: 'foxden', urls: ['data:x', G], names: ['bad', 'a.png'] });
  assert.deepEqual(r.events[0].detail.urls, [G]);
  assert.deepEqual(r.events[0].detail.names, ['a.png']);
});

test('puppet: layer is the default, background is explicit, junk "as" falls back to layer', () => {
  let r = routeSend({ target: 'puppet', urls: [G], names: ['a.png'], source: 'Gallery' });
  assert.equal(r.events[0].type, 'ellieedit:puppet-receive');
  assert.equal(r.events[0].detail.as, 'layer');
  assert.equal(r.as, 'layer');
  r = routeSend({ target: 'puppet', as: 'background', urls: [G] });
  assert.equal(r.events[0].detail.as, 'background');
  r = routeSend({ target: 'puppet', as: 'weird', urls: [G] });
  assert.equal(r.events[0].detail.as, 'layer');
  assert.equal(r.events[0].detail.source, '');
});

test('foxden: forwards {urls,names,source} on its own receive event', () => {
  const r = routeSend({ target: 'foxden', urls: [G], names: ['a.png'], source: 'Puppet Theater' });
  assert.equal(r.events.length, 1);
  assert.equal(r.events[0].type, 'ellieedit:foxden-receive');
  assert.deepEqual(r.events[0].detail, { urls: [G], names: ['a.png'], source: 'Puppet Theater' });
});

test('BACK-COMPAT facecycle: maps onto the existing facecycle-handoff payload shape', () => {
  const plan = planFaceCycleHandoff([{ path: 'out/a.png', name: 'a.png' }]);
  const r = routeSend({ target: 'facecycle', urls: plan.urls, names: plan.names, provenance: plan.provenance });
  assert.equal(r.events[0].type, 'ellieedit:facecycle-handoff');
  const d = r.events[0].detail;
  assert.deepEqual(d.urls, plan.urls);
  assert.deepEqual(d.names, plan.names);
  assert.deepEqual(d.provenance, plan.provenance);   // Replace-sources provenance survives
  assert.equal(d.source, 'Gallery');                 // no source given → Gallery (old receipt)
  assert.equal(routeSend({ target: 'facecycle', urls: [G], source: 'FoxDen' }).events[0].detail.source, 'FoxDen');
  assert.ok(!('provenance' in routeSend({ target: 'facecycle', urls: [G] }).events[0].detail));
});

test('facecycle cap mirrors handoff.js; over-cap is a refusal, boundary is fine', () => {
  const many = n => Array.from({ length: n }, (_, i) => `/api/foxden/view?filename=${i}.png`);
  assert.equal(FACECYCLE_MAX, 8);
  assert.match(routeSend({ target: 'facecycle', urls: many(9) }).error, /at most 8 images \(got 9\)/);
  assert.equal(routeSend({ target: 'facecycle', urls: many(8) }).events[0].detail.urls.length, 8);
});

test('BACK-COMPAT update: single {url,name,path} on open-in-update', () => {
  const r = routeSend({ target: 'update', urls: [G, '/api/x'], names: ['a.png', 'b.png'],
    provenance: { kind: 'gallery', paths: ['out/a.png'] } });
  assert.equal(r.events[0].type, 'ellieedit:open-in-update');
  assert.deepEqual(r.events[0].detail, { url: G, name: 'a.png', path: 'out/a.png' });
  assert.deepEqual(routeSend({ target: 'update', urls: [G], names: ['a.png'] }).events[0].detail,
    { url: G, name: 'a.png' });
});

test('filters: first url wins, on its own receive event, with the gallery path', () => {
  const r = routeSend({ target: 'filters', urls: [G, '/api/x'], names: ['a.png', 'b.png'],
    provenance: { kind: 'gallery', paths: ['out/a.png'] }, source: 'Gallery' });
  assert.equal(r.events[0].type, 'ellieedit:filters-receive');
  assert.equal(r.events[0].detail.urls[0], G);
  assert.equal(r.events[0].detail.names[0], 'a.png');
  assert.equal(r.events[0].detail.path, 'out/a.png');
  assert.equal(r.events[0].detail.source, 'Gallery');
});

test('names fall back to the url (filename= query, path= query, last segment)', () => {
  assert.equal(nameFromUrl('/api/foxden/view?type=output&filename=r%201.png&subfolder='), 'r 1.png');
  assert.equal(nameFromUrl('/api/gallery/file?path=out%2Fsub%2Fx.png'), 'x.png');
  assert.equal(nameFromUrl('/api/puppet/projects/p1/export.png'), 'export.png');
  assert.equal(normalizeSend({ target: 'foxden', urls: [G] }).names[0], 'a.png');
});

test('receipt text names the source and the mode', () => {
  assert.equal(receiptText(1, 'Gallery'), '→ 1 image from Gallery');
  assert.equal(receiptText(3, 'FoxDen'), '→ 3 images from FoxDen');
  assert.equal(receiptText(1, 'Gallery', 'background'), '→ background from Gallery');
  assert.equal(receiptText(1, ''), '→ 1 image from another tab');
});

test('gate: a busy reason rejects, none accepts', () => {
  assert.deepEqual(gate(''), { ok: true });
  assert.deepEqual(gate('mid-render'), { ok: false, reason: 'mid-render' });
});

test('issue #14 A1: a recipe travels with the image to every target', () => {
  const recipe = { prompt: 'a lantern', workflow: 'klein', seed: 7, steps: 20,
    width: 1024, height: 576, loras: [{ name: 'a.safetensors', strength_model: 0.8 }],
    denoise: 1, input_image: 'in.png', path: 'foxden_00001_.png' };
  for (const target of SEND_TARGETS) {
    const r = routeSend({ target, urls: [G], names: ['a.png'], source: 'FoxDen', recipe });
    assert.ok(!r.error, `${target}: ${r.error}`);
    assert.deepEqual(r.events[0].detail.recipe, recipe, `${target} carries the recipe`);
  }
  // absent recipe stays absent — old senders keep their exact old shapes
  assert.ok(!('recipe' in routeSend({ target: 'foxden', urls: [G] }).events[0].detail));
  assert.ok(!('recipe' in routeSend({ target: 'update', urls: [G] }).events[0].detail));
});

test('issue #14 A1: cleanRecipe keeps only known A1 fields, drops the rest', () => {
  assert.equal(cleanRecipe(null), null);
  assert.equal(cleanRecipe('nope'), null);
  assert.equal(cleanRecipe({}), null);
  assert.deepEqual(cleanRecipe({ prompt: 'x', secret: 'no', seed: '7', steps: 20,
    loras: 'not-a-list', denoise: NaN }),
    { prompt: 'x', seed: 7, steps: 20 });
});

test('planSend: unknown tab, validation errors and gate refusals all stay on the source tab', () => {
  const available = ['gallery', 'puppet', 'foxden', 'facecycle', 'update'];
  const ok = { target: 'puppet', urls: [G] };
  assert.equal(planSend(ok, { available }).route.target, 'puppet');          // no gate registered → accepted
  assert.match(planSend(ok, { available: ['gallery'] }).error, /isn't available/);
  assert.match(planSend({ target: 'puppet', urls: [] }, { available }).error, /Nothing to send/);
  const receivers = new Map([['puppet', { canAccept: () => ({ ok: false, reason: 'Puppet is mid-render.' }) }]]);
  const r = planSend(ok, { available, receivers });
  assert.equal(r.error, 'Puppet is mid-render.');
  assert.ok(!r.route);                                                        // nothing to activate or dispatch
  // a gate with no reason still refuses, with a generic message
  const r2 = planSend(ok, { available, receivers: new Map([['puppet', { canAccept: () => ({ ok: false }) }]]) });
  assert.match(r2.error, /cannot accept right now/);
  // another target's gate does not affect this one; an accepting gate passes
  assert.ok(planSend({ target: 'foxden', urls: [G] }, { available, receivers }).route);
  const seen = [];
  const rx2 = new Map([['foxden', { canAccept: route => { seen.push(route.target); return { ok: true }; } }]]);
  assert.ok(planSend({ target: 'foxden', urls: [G] }, { available, receivers: rx2 }).route);
  assert.deepEqual(seen, ['foxden']);
});

test('L12 (2026-12-09): library source never carries a gallery path to Studio', () => {
  // Library files live under LIBRARY_ROOT; their provenance path must NOT
  // become the store path (Studio loads store paths via /api/gallery/file
  // and would report "file not found"). Instead the payload arrives
  // path-less, so Studio binds the bytes via /api/filters/store.
  const lib = planSend({
    target: 'studio', source: 'Library',
    urls: ['/api/library/file?path=tag%2Fshot.png'],
    names: ['shot.png'],
    provenance: { kind: 'library', paths: ['tag/shot.png'] },
  }, { available: ['gallery', 'studio'] });
  assert.equal(lib.route.target, 'studio');
  assert.equal(lib.route.events[0].detail.path, undefined);
  assert.equal(lib.route.events[0].detail.source, 'Library');
  // Gallery sends keep their jailed rel path (unchanged behavior).
  const gal = planSend({
    target: 'studio', source: 'Gallery',
    urls: ['/api/gallery/file?path=sub%2Fa.png'],
    names: ['a.png'],
    provenance: { kind: 'gallery', paths: ['sub/a.png'] },
  }, { available: ['gallery', 'studio'] });
  assert.equal(gal.route.events[0].detail.path, 'sub/a.png');
});
