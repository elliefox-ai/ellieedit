// Gallery edit batch 2026-12-17: two-row header (refresh first in
// row 2), bookmark icon+dropdown, New Folder, navigable move picker.
// String pins (no browser in VM) + pure validation helper.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateFolderName } from '../../frontend/js/modules/gallery-path.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const gallery = readFileSync(join(root, 'frontend/js/modules/gallery.js'), 'utf8');

test('header: two explicit rows, refresh icon first in row 2', () => {
  const row1 = gallery.indexOf('gal-row gal-row1');
  const row2 = gallery.indexOf('gal-row gal-row2 gal-ctl');
  assert.ok(row1 > 0 && row2 > row1);
  const afterRow2 = gallery.slice(row2, row2 + 400);
  // First control in row 2 is the refresh icon, icon-only.
  assert.match(afterRow2, /gal-ctl">\s*\n\s*<button class="ee-btn gal-btn gal-refresh" data-act="refresh"[^>]*>⟳<\/button>/);
  assert.doesNotMatch(gallery, /⟳ Refresh/);
  // Bookmarks + crumbs in row 1 (mobile-reachable, outside the drawer).
  const row1Html = gallery.slice(row1, row2);
  assert.match(row1Html, /data-id="crumbs"/);
  assert.match(row1Html, /data-id="bookmarks"/);
  assert.match(row1Html, /data-act="bank"/);
});

test('bookmarks: icon-only star toggle + caret dropdown', () => {
  assert.match(gallery, /t\.textContent = on \? '★' : '☆';/);
  assert.doesNotMatch(gallery, /Bookmark this folder';\s*\n\s*t\.title/);
  assert.doesNotMatch(gallery, /'★ Bookmarked'|'☆ Bookmark this folder'/);
  assert.match(gallery, /caret\.className = 'bmark-caret';/);
  assert.match(gallery, /aria-haspopup', 'menu'/);
  assert.match(gallery, /menu\.className = 'bmark-menu';/);
  assert.match(gallery, /No bookmarks yet/);
  // Dropdown item navigates; star disabled at root.
  assert.match(gallery, /this\._bmarkOpen = false;\s*\n\s*this\.setDir\(d\);/);
  assert.match(gallery, /t\.disabled = !this\.dir;/);
});

test('new folder: button, prompt, validation, endpoint, in-place card', () => {
  assert.match(gallery, /data-act="new-folder"/);
  assert.match(gallery, /window\.prompt\(`New folder in/);
  assert.match(gallery, /validateFolderName\(raw\)/);
  assert.match(gallery, /fetch\('\/api\/gallery\/mkdir'/);
  assert.match(gallery, /this\.addFolderCell\(v\.name\)/);
});

test('validateFolderName: single segment only', () => {
  assert.deepEqual(validateFolderName(' ok '), { ok: true, name: 'ok' });
  for (const bad of ['', 'a/b', 'a\\b', '..', '.', '.hidden', 'ellieedit_tmp'])
    assert.equal(validateFolderName(bad).ok, false, bad);
});

test('move picker: navigable tree, breadcrumb, move-here', () => {
  assert.match(gallery, /async browseMoveDir\(dir, opts = \{\}\)/);
  assert.match(gallery, /dirs_only: '1'/);
  assert.match(gallery, /⬆ Up one level/);
  assert.match(gallery, /data-act="move-here"/);
  assert.match(gallery, /moveSelected\(this\.moveBrowseDir\)/);
  assert.match(gallery, /Already here/);
  // Old grid-children choice list is gone (mobile strip bug).
  assert.doesNotMatch(gallery, /moveDirChoices/);
});
