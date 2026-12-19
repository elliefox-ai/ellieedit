// Settings panel (2026-12-19): gear placement + tag-rename decisions.
// v1 is tag management only — rename with merge arm-then-confirm.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { renamePlan } from '../../frontend/js/modules/settings.js';

const src = f => readFileSync(new URL(`../../frontend/js/${f}`, import.meta.url), 'utf8');

test('renamePlan: plain, case-only, merge, and invalid targets', () => {
  const names = ['FaceCycle', 'Fix Hands'];
  assert.deepEqual(renamePlan(names, 'Fix Hands', 'Hands'),
    { ok: true, to: 'Hands', needsMerge: false, caseOnly: false });
  assert.deepEqual(renamePlan(names, 'FaceCycle', 'facecycle'),
    { ok: true, to: 'facecycle', needsMerge: false, caseOnly: true });
  // Onto an existing tag (any case) = merge, target canonicalized.
  assert.deepEqual(renamePlan(names, 'Fix Hands', 'facecycle'),
    { ok: true, to: 'FaceCycle', needsMerge: true, caseOnly: false });
  assert.equal(renamePlan(names, 'Fix Hands', 'Fix Hands').ok, false);
  assert.equal(renamePlan(names, 'Fix Hands', '../escape').ok, false);
  assert.equal(renamePlan(names, 'Fix Hands', '  ').ok, false);
  assert.equal(renamePlan(names, 'Fix Hands', 'x'.repeat(41)).ok, false);
});

test('gear is fixed top-right; marker + working chip shift left of it', () => {
  const shell = src('shell.js');
  assert.match(shell, /gear\.id = 'settings-gear';/);
  assert.match(shell, /gear\.setAttribute\('aria-label', 'Settings'\);/);
  assert.match(shell, /openSettingsPanel\(\)/);
  // Marker and chip are appended to the tabbar before the gear exists.
  assert.ok(shell.indexOf('tabbar.appendChild(marker)')
    < shell.indexOf("gear.id = 'settings-gear'"));
  assert.ok(shell.indexOf('tabbar.appendChild(chip)')
    < shell.indexOf("gear.id = 'settings-gear'"));
  const index = readFileSync(new URL('../../frontend/index.html', import.meta.url), 'utf8');
  assert.match(index, /#settings-gear \{[^}]*position: fixed;/s);
  assert.match(index, /#settings-gear \{[^}]*right: calc\(6px/s);
  assert.match(index, /padding: 6px 58px 0 10px;/, 'tabbar reserves gear room');
  assert.match(index, /@media \(max-width: 900px\) \{\s*#settings-gear \{ height: 44px; min-height: 44px; \}/,
    'phone gear target is 44px');
});

test('panel is tag management only, merge arms before it confirms', () => {
  const settings = src('modules/settings.js');
  assert.match(settings, /fetchQueues\(\)/, 'list carries queue counts');
  assert.match(settings, /Merge into \$\{plan\.to\}\? ✓/, 'arm-then-confirm merge');
  assert.match(settings, /renameTagName\(q\.tag, plan\.to, plan\.needsMerge\)/);
  assert.match(settings, /min-height:48px/, 'rows compose at phone targets');
  assert.doesNotMatch(settings, /localStorage\.setItem/,
    'no general prefs storage in v1');
  const wt = src('modules/work-tags.js');
  assert.match(wt, /\/api\/worktags\/names\/rename/);
  assert.match(wt, /export function applyTagRenameLocal/);
  for (const f of ['modules/gallery.js', 'modules/library.js']) {
    assert.match(src(f), /ellieedit:worktags-renamed/,
      `${f} drops stale caches on rename`);
  }
});
