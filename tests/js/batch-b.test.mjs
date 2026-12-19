// Batch B 2026-12-19 pins. Run: node --test tests/js/batch-b.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const gallery = readFileSync(new URL('../../frontend/js/modules/gallery.js', import.meta.url), 'utf8');
const workTags = readFileSync(new URL('../../frontend/js/modules/work-tags.js', import.meta.url), 'utf8');

test('queue mode is a fullscreen takeover, internal scroll only', () => {
  assert.match(gallery, /\.gal-queuedrawer \{ position: fixed; inset: 0; z-index: 150;/);
  assert.match(gallery, /overflow-y: auto; overscroll-behavior: contain;/);
  assert.doesNotMatch(gallery, /\.gal-queuedrawer \{[^}]*max-height: 60dvh/);
});

test('queue takeover closes back to Gallery (button + Escape)', () => {
  assert.match(workTags, /closeBtn\.textContent = '✕ Close'/);
  assert.match(gallery, /onClose: \(\) => this\.toggleQueues\(false\)/);
  assert.match(gallery, /e\.key === 'Escape'\) this\.toggleQueues\(false\)/);
});

import { pickTwoInputWorkflow } from '../../frontend/js/modules/studio-state.js';

const FAMS = {
  klein: { models: { '9b': { gen: 'klein', edit: 'klein-edit' }, '4b': { gen: 'klein-4b', edit: 'klein-4b-edit' } } },
  moss: { models: { turbo: { gen: 'moss', edit: 'moss-edit' } } },
};
const def = (id, refs, available = true) => ({ id, available, caps: { refs } });

test('pickTwo: current two-input workflow is kept', () => {
  const wfDefs = [def('klein-edit', 2)];
  assert.deepEqual(pickTwoInputWorkflow({ family: 'klein', model: '9b', edit: true, families: FAMS, wfDefs }),
    { family: 'klein', model: '9b', edit: true, keep: true });
});

test('pickTwo: same model other mode beats same family other model', () => {
  const wfDefs = [def('klein', 1), def('klein-edit', 2), def('klein-4b-edit', 2)];
  assert.deepEqual(pickTwoInputWorkflow({ family: 'klein', model: '9b', edit: false, families: FAMS, wfDefs }),
    { family: 'klein', model: '9b', edit: true, keep: false });
});

test('pickTwo: same family other model beats other family', () => {
  const wfDefs = [def('moss-edit', 2), def('klein-4b-edit', 2)];
  assert.deepEqual(pickTwoInputWorkflow({ family: 'klein', model: '9b', edit: false, families: FAMS, wfDefs }),
    { family: 'klein', model: '4b', edit: true, keep: false });
});

test('pickTwo: other families in config order; unavailable skipped', () => {
  const wfDefs = [def('moss-edit', 2, false), def('moss', 2)];
  assert.deepEqual(pickTwoInputWorkflow({ family: 'klein', model: '9b', edit: false, families: FAMS, wfDefs }),
    { family: 'moss', model: 'turbo', edit: false, keep: false });
});

test('pickTwo: no two-input workflow anywhere returns null', () => {
  assert.equal(pickTwoInputWorkflow({ family: 'klein', model: '9b', edit: false, families: FAMS,
    wfDefs: [def('klein', 1), def('moss', 1)] }), null);
});
