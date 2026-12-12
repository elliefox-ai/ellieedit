// Find-similar + manual linking (2026-12-12): pure badge/distance
// labels + DOM wiring pins (entry points, overlay, link acts).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { similarStateLabel, similarDistanceLabel, gridTapVerdict }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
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
  pin("ov.id = 'ss-similar';", 'overlay id');
  pin('`/similar?path=${encodeURIComponent(queryPath)}&limit=60`',
    'search endpoint');
  pin('similarDistanceLabel(r)', 'distance badge');
  pin('similarStateLabel(r)', 'state badge');
  pin('data.coverage.note', 'coverage limit stated');
  pin("cell.classList.toggle('sim-selected', sel.has(r.path));",
    'selection paint');
  pin('cannot link ${r.name}: ${r.link_block_reason}',
    'blocked reason surfaced');
});

test('link acts: add-to-current, new family, landing choice', () => {
  pin("addBtn.id = 'ss-similar-add';", 'add button');
  pin("newBtn.id = 'ss-similar-new';", 'new family button');
  pin("includeBox.id = 'ss-similar-include-query';", 'include query');
  pin("[['kept', 'Land kept'],", 'landing kept default');
  pin("['queue', 'Send to queue']]", 'landing queue option');
  pin("const d = await api('/manual-link', {", 'link endpoint');
  pin('anchor_path: queryPath, landing', 'anchor + landing sent');
  pin('renderDetail(d.family_id);', 'lands on the linked family');
});

test('esc closes similar first; verdict keys inert behind it', () => {
  pin("const similar = el.detail.querySelector('#ss-similar');",
    'esc level');
  pin("if (el.detail.querySelector('#ss-similar')) return;",
    'key guard');
});
