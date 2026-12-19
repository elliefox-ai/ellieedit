// Workflow vault pins (2026-12-19): tab registration, save surfaces,
// arm-then-confirm delete, export affordance.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = p => readFileSync(new URL(`../../${p}`, import.meta.url), 'utf8');

test('workflow tab registered after Library, imported by shell', () => {
  const vault = read('frontend/js/modules/workflow-vault.js');
  assert.match(vault, /name: 'workflow'/);
  assert.match(vault, /label: 'Workflow'/);
  assert.match(vault, /order: 45/);
  assert.match(read('frontend/js/shell.js'), /workflow-vault\.js/);
});

test('save workflow reachable from Gallery, Library, Studio', () => {
  assert.match(read('frontend/js/modules/gallery.js'), /viewer-workflow-save/);
  assert.match(read('frontend/js/modules/gallery.js'), /root: 'gallery'/);
  assert.match(read('frontend/js/modules/library.js'), /libv-workflow-save/);
  assert.match(read('frontend/js/modules/library.js'), /root: 'library'/);
  assert.match(read('frontend/js/modules/studio.js'), /data-id="workflow-save"/);
  assert.match(read('frontend/js/modules/studio.js'), /root: 'studio'/);
  const helper = read('frontend/js/modules/workflow-save.js');
  assert.match(helper, /\/api\/workflow-vault\/save/);
  assert.match(helper, /already in the vault/);
});

test('vault cards export, open, arm-delete; mobile grid composes', () => {
  const vault = read('frontend/js/modules/workflow-vault.js');
  assert.match(vault, /Export JSON/);
  assert.match(vault, /download/);
  assert.match(vault, /Open image/);
  assert.match(vault, /Really delete\?/);
  assert.match(vault, /deleteArmAction/);
  assert.match(vault, /max-width: 900px/);
  assert.match(vault, /min-height: 44px/);
});
