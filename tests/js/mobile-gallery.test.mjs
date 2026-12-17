// Mobile Gallery fixes (2026-12-08) — string pins for the 900px rules.
// No browser in this VM, so these pin the source: every rule must live
// under @media (max-width: 900px), and the desktop-untouched shapes
// (.gal-ctl display:contents, toggle hidden) must sit OUTSIDE any query.
// Each test fails on clean master and passes on the branch.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const src = (rel) => readFileSync(join(root, rel), 'utf8');
// The mobile block of a file: everything from its first 900px query on.
const mobile = (rel) => {
  const s = src(rel);
  const i = s.indexOf('@media (max-width: 900px)');
  assert.ok(i >= 0, `${rel} has a 900px media query`);
  return s.slice(i);
};
// Everything before the first 900px query: the desktop (ungated) rules.
const desktop = (rel) => {
  const s = src(rel);
  return s.slice(0, s.indexOf('@media (max-width: 900px)'));
};

const gallery = src('js/modules/gallery.js');
const prov = src('js/modules/provenance.js');
const shell = src('js/shell.js');
const index = src('index.html');

test('finding 1a: provenance results collapse behind a toggle on mobile', () => {
  assert.match(prov, /className = 'restoggle'/);
  assert.match(prov, /matchMedia\('\(max-width: 900px\)'\)\.matches/);
  assert.match(prov, /classList\.add\('collapsed'\)/);
  assert.match(prov, /Show results/);
  assert.match(prov, /Hide results/);
  assert.match(mobile('js/modules/provenance.js'),
    /\.ee-provsearch\.collapsed \.results \{ display: none; \}/);
  // The toggle itself is mobile-only: hidden above 900px.
  assert.match(desktop('js/modules/provenance.js'),
    /\.ee-provsearch \.restoggle \{ display: none;/);
});

test('finding 1b: grid floor under 900px', () => {
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-grid \{ min-height: 40vh; \}/);
});

test('finding 2: header controls collapse behind a toggle on mobile', () => {
  // 2026-12-17 two-row header: row 2 (.gal-ctl) is a real flex row on
  // desktop, the collapsible drawer on mobile; toggle hidden on desktop.
  assert.match(gallery, /data-act="toggle-controls"/);
  assert.match(gallery, /<div class="gal-row gal-row2 gal-ctl">/);
  assert.match(gallery, /classList\.toggle\('show-ctl'\)/);
  assert.match(desktop('js/modules/gallery.js'),
    /\.gal-ctl \{ display: flex; \}/);
  assert.match(desktop('js/modules/gallery.js'),
    /\[data-act="toggle-controls"\] \{ display: none; \}/);
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-header\.show-ctl \.gal-ctl \{ display: flex;/);
  assert.match(mobile('js/modules/gallery.js'),
    /\.gal-header h1 \.subtitle \{ display: none; \}/);
});

test('finding 3: breadcrumb single-line, swipeable, ellipsis under 900px', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-crumbs \{ flex-wrap: nowrap; overflow-x: auto;/);
  assert.match(m, /\.gal-crumbs \.crumb \{ flex-shrink: 0; max-width: 42vw;/);
  assert.match(m, /text-overflow: ellipsis; white-space: nowrap; \}/);
});

test('finding 4: 44px touch targets under 900px, 16px inputs', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-header select, \.gal-header \.ee-btn, \.gal-crumbs \.crumb,/);
  // 2026-12-17: bookmark icon+caret join the 44px rule (min-width too).
  assert.match(m, /\.gal-bookmarks \.bmark-caret \{ min-height: 44px; min-width: 44px; \}/);
  assert.match(m, /\.gal-header select \{ font-size: 16px; \}/);
  assert.match(mobile('index.html'), /\.tab \{ min-height: 44px; \}/);
  const p = mobile('js/modules/provenance.js');
  assert.match(p, /\.ee-provsearch input \{ min-height: 44px; font-size: 16px; \}/);
  assert.match(p, /\.ee-provsearch \.refreshbtn \{ min-height: 44px; \}/);
  // The delete-mode label is the single ungated exception: invisible on desktop.
  assert.match(gallery, /aria-label="Mark for deletion"/);
});

test('finding 5: tab-bar fade under 900px; active tab scrolls into view', () => {
  const m = mobile('index.html');
  assert.match(m, /mask-image: linear-gradient\(to right, #000 92%, transparent 100%\);/);
  assert.match(shell, /window\.matchMedia\('\(max-width: 900px\)'\)\.matches/);
  assert.match(shell, /scrollIntoView\(\{ block: 'nearest', inline: 'nearest' \}\)/);
});

test('finding 6: result rows clamp to two lines, bank badge hidden under 900px', () => {
  const p = mobile('js/modules/provenance.js');
  assert.match(p, /-webkit-line-clamp: 2;/);
  assert.match(p, /\.ee-provsearch \.row \.bank \{ display: none; \}/);
});

test('finding 9: safe-area insets under 900px', () => {
  const m = mobile('index.html');
  assert.match(m, /padding-top: calc\(6px \+ env\(safe-area-inset-top\)\);/);
  assert.match(m, /padding-bottom: calc\(3px \+ env\(safe-area-inset-bottom\)\);/);
});

test('finding 10 (2026-12-17): bookmarks live in header row 1, mobile-reachable', () => {
  // Supersedes 2026-12-08b (bookmarks in the controls drawer): the
  // icon+dropdown sits in row 1 beside the crumbs, outside .gal-ctl,
  // so it is reachable on mobile without opening the drawer.
  const row1 = gallery.slice(gallery.indexOf('gal-row gal-row1'),
                             gallery.indexOf('gal-row gal-row2'));
  assert.match(row1, /<div class="gal-bookmarks" data-id="bookmarks"><\/div>/);
});

test('finding 11 (2026-12-08b): folder strip under 900px; cells move out of the grid', () => {
  // Strip host exists before the grid, hidden by default (desktop never shows it).
  assert.match(gallery, /<div class="gal-folders" data-id="folders"><\/div>\s*\n\s*<div class="gal-queuedrawer" data-id="queue-drawer" hidden><\/div>\s*\n\s*<div class="gal-grid" data-id="grid"><\/div>/);
  // 2026-12-16 work queues: the permanent worktag sleeve is gone.
  assert.doesNotMatch(gallery, /worktag-bar/);
  assert.match(gallery, /\.gal-folders \{ display: none;/);
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-folders \{ display: none; gap: 8px; overflow-x: auto;/);
  assert.match(m, /\.gal-folders \.gal-cell\.folder \{ flex-direction: row; min-width: 110px; height: 44px;/);
  // Cells actually move: sync exists, is called from addFolderCell, and the
  // idempotence check covers both hosts so a re-render cannot duplicate.
  assert.match(gallery, /syncFolderStrip\(\) \{/);
  assert.match(gallery, /this\.el\.grid\.insertBefore\(cell, this\.el\.grid\.firstChild\);\s*\n\s*this\.syncFolderStrip\(\);/);
  assert.match(gallery, /hosts\.some\(h => Array\.from\(h\.children\)\.some\(c => c\.dataset\.folder === name\)\)/);
  // Breakpoint flip re-syncs, and the reload clears the strip with the grid.
  assert.match(gallery, /matchMedia\('\(max-width: 900px\)'\)\.addEventListener\('change',\s*\n\s*\(\) => this\.syncFolderStrip\(\)\)/);
  assert.match(gallery, /this\.el\.folders\.innerHTML = '';/);
});

test('finding 12 (2026-12-08b): mobile header tightens gap + padding under 900px', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-header \{ gap: 4px; padding: 8px 12px; \}/);
});

test('finding 13 (2026-12-09 G10): provenance search is a drawer, default CLOSED on both breakpoints', () => {
  // Supersedes the 2026-12-08b mobile-only placement (syncProvHost is gone).
  assert.doesNotMatch(gallery, /syncProvHost/);
  // The drawer host sits under the grid, hidden by default, on every breakpoint.
  assert.match(gallery, /<div class="gal-provdrawer" data-id="prov-drawer" hidden>/);
  assert.match(gallery, /\.gal-provdrawer\[hidden\] \{ display: none; \}/);
  // Opened only via the labeled control; toggle class + drawer flip together.
  assert.match(gallery, /data-act="toggle-provsearch"/);
  assert.match(gallery, /🔎 Provenance search/);
  assert.match(gallery, /this\.el\.provDrawer\.hidden = !open;/);
  // A cheap count badge on the control, fed from the search status line.
  assert.match(gallery, /data-id="prov-count" hidden/);
  // The mobile results toggle stays intact inside the drawer.
  assert.match(prov, /className = 'restoggle'/);
});

test('finding 14 (2026-12-08c): back-chip nav replaces the crumb trail on mobile', () => {
  assert.match(gallery, /if \(window\.matchMedia\('\(max-width: 900px\)'\)\.matches\) \{\s*\n\s*if \(this\.dir\) \{\s*\n\s*const parent =/);
  assert.match(gallery, /up\.className = 'crumb-up';/);
  assert.match(gallery, /cur\.className = 'crumb-cur';/);
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.crumb-up \{ background: #22223a; border: 1px solid #4a4a6c; color: #d4d4e0;/);
  assert.match(m, /\.crumb-cur \{ color: #e0e0f0; font-weight: 600; font-size: 14px;/);
});

test('finding 15 (2026-12-08c): viewer provenance compact; placeholder lines hidden under 900px', () => {
  const m = mobile('js/modules/gallery.js');
  assert.match(m, /\.gal-viewer \[data-id="viewer-prov"\] \.ee-prov \{ border-top: none; margin: 0; padding: 2px 16px 4px; \}/);
  assert.match(m, /\.gal-viewer \[data-id="viewer-prov"\] \.ee-prov > \.quiet \{ display: none; \}/);
  assert.match(m, /\.gal-viewer \[data-id="viewer-prov"\] \.psummary \{ display: none; \}/);
});
