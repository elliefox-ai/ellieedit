// Find-similar + manual linking (2026-12-12): pure badge/distance
// labels + DOM wiring pins (entry points, overlay, link acts).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { similarStateLabel, similarDistanceLabel, gridTapVerdict }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
// Overlay extracted to similar-overlay.js (2026-12-12, shared with
// Gallery/Library viewers) — overlay pins read that file now.
const overlay = readFileSync(new URL(
  '../../frontend/js/modules/similar-overlay.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};
const opin = (needle, label) => {
  test(label, () => assert.ok(overlay.includes(needle),
    `missing in similar-overlay.js: ${needle}`));
};

test('state labels: every badge state in plain words', () => {
  assert.match(similarStateLabel({ state: 'rejected' }), /pending delete/);
  assert.match(similarStateLabel({ state: 'odds-barred' }),
    /never pair again/);
  assert.match(similarStateLabel({ state: 'library' }), /Library/);
  assert.equal(similarStateLabel({
    state: 'in-family', family_id: 'fam-aaaaaaaaaaaa',
    family_state: 'resolved', verdict: 'kept' }),
    'in fam-aaaaaaaaaaaa · resolved · kept');
  assert.equal(similarStateLabel({ state: 'unclaimed' }), 'unclaimed');
  assert.match(similarStateLabel({ state: 'claimed' }), /retired/);
});

test('distance labels: channel + raw distance', () => {
  assert.equal(similarDistanceLabel({ channel: 'dhash', distance: 3 }),
    'dhash Δ3');
  assert.equal(similarDistanceLabel({ channel: 'phash63', distance: 7 }),
    'phash63 Δ7');
  assert.equal(similarDistanceLabel({ channel: 'style', distance: 0.93 }),
    'style r=0.93');
});

test('similar tap-action never marks a verdict', () => {
  assert.equal(gridTapVerdict(null, 'similar'), null);
  assert.equal(gridTapVerdict('kept', 'similar'), null);
});

test('entry points: ⋯ menu, grid tap-action, committed detail', () => {
  pin("mk('◎ Find similar', () => {", 'takeover menu entry');
  pin("['similar', '◎ Similar', 'tap finds nearest neighbors to link manually']",
    'grid tap-action');
  pin("if (gridAction === 'similar') {", 'grid tap branch');
  pin("simBtn.textContent = '◎ similar';", 'committed cell button');
  pin('openSimilar(m, current.id)', 'committed entry wiring');
});

test('overlay: ranked grid, badges, coverage note, multi-select', () => {
  opin("ov.id = 'ss-similar';", 'overlay id');
  opin('`/similar?path=${encodeURIComponent(queryPath)}` +',
    'search endpoint');
  opin("`&bank=${encodeURIComponent(bank)}`", 'gallery bank query');
  opin('similarDistanceLabel(r)', 'distance badge');
  opin('similarStateLabel(r)', 'state badge');
  opin('data.coverage.note', 'coverage limit stated');
  opin("cell.classList.toggle('sim-selected', sel.has(r.path));",
    'selection paint');
  opin('cannot link ${r.name}: ${r.link_block_reason}',
    'blocked reason surfaced');
});

test('link acts: add-to-current, new family, landing choice', () => {
  opin("addBtn.id = 'ss-similar-add';", 'add button');
  opin("newBtn.id = 'ss-similar-new';", 'new family button');
  opin("includeBox.id = 'ss-similar-include-query';", 'include query');
  opin("[['kept', 'Land kept'],", 'landing kept default');
  opin("['queue', 'Send to queue']]", 'landing queue option');
  opin("const d = await api('/manual-link', {", 'link endpoint');
  opin('anchor_path: queryStored, landing', 'anchor + landing sent');
  opin('data.query.stored_path', 'stored query form used');
  pin('renderDetail(d.family_id);', 'lands on the linked family');
});

test('dupe delegates to the shared overlay, no fork', () => {
  pin("import { openSimilarOverlay, SIMILAR_CSS } from './similar-overlay.js';",
    'shared overlay import');
  pin('mount: el.detail,', 'overlay mounts over detail');
  pin('contextFid,', 'add-to context passed');
  test('no overlay body left in dupe.js', () =>
    assert.ok(!dupe.includes("ov.id = 'ss-similar';")));
});

test('esc closes similar first; verdict keys inert behind it', () => {
  pin("const similar = el.detail.querySelector('#ss-similar');",
    'esc level');
  pin("if (el.detail.querySelector('#ss-similar')) return;",
    'key guard');
});
