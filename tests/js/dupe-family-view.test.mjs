// Family view completion (2026-12-12): verdict chips, committed
// bulk select (Release Odds / Re-open), Odds "never pair again" copy.
// Pure helpers imported; DOM wiring pinned as source strings.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { listQuery, listCacheKey, VERDICT_CHIPS, verdictChipLabel }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};

test('listQuery: verdict key appears only when set', () => {
  assert.deepEqual(listQuery('resolved'),
    { state: 'resolved', source: '' });
  assert.deepEqual(listQuery('resolved', { verdict: 'odds' }),
    { state: 'resolved', source: '', verdict: 'odds' });
  assert.deepEqual(
    listQuery('resolved', { tier: 'exact', verdict: 'kept' }),
    { state: 'resolved', source: '', tier: 'exact', verdict: 'kept' });
});

test('verdictChipLabel: All reads scope size, never the bucket sum', () => {
  const counts = { kept: 2, rejected: 1, odds: 2, melded: 1, all: 3 };
  assert.equal(verdictChipLabel(VERDICT_CHIPS[0], counts), 'All (3)');
  assert.equal(verdictChipLabel(VERDICT_CHIPS[3], counts), 'Odds (2)');
  assert.equal(verdictChipLabel(VERDICT_CHIPS[1], null), 'Kept');
  assert.equal(verdictChipLabel(VERDICT_CHIPS[4], {}), 'Melded (0)');
});

test('listCacheKey: verdict scope never collides', () => {
  const keys = new Set([
    listCacheKey('resolved', '', false),
    listCacheKey('resolved', '', false, 'odds'),
    listCacheKey('resolved', 'exact', false, 'odds'),
    listCacheKey('resolved', '', false, 'kept'),
  ]);
  assert.equal(keys.size, 4);
});

test('verdict chips: committed-only seg, generated, counts painted', () => {
  pin('id="dupe-verdictseg"', 'verdict seg in chrome');
  pin('const verdictChips = VERDICT_CHIPS.map(chip => {', 'chips generated');
  pin("el.verdictSeg.style.display = filter === 'resolved' ? '' : 'none';",
    'committed-only visibility');
  pin('data && data.verdict_counts', 'counts from payload');
  pin("if (filter !== 'resolved') verdictFilter = '';",
    'leaving committed clears the scope');
});

test('committed select bar: Release/Re-open swap in, Odd/Approve out', () => {
  pin('id="dupe-mass-release"', 'release button');
  pin('id="dupe-mass-reopen"', 'reopen button');
  pin("el.massOdds.style.display = committedSelect() ? 'none' : '';",
    'mark-odd hidden in committed');
  pin("el.massRelease.style.display = committedSelect() ? '' : 'none';",
    'release shown in committed');
  pin("return massMode && f.state === 'resolved';",
    'committed card eligibility');
  pin("api(act === 'release' ? '/bulk-release'", 'bulk release endpoint');
  pin("body: JSON.stringify({ family_ids: ids }),", 'bulk body shape');
  pin('ineligible — ', 'ineligible reported, not skipped');
  pin('Release Odds in ${ids.length} ${noun}?', 'release count confirm');
});

test('odds copy says never pair again everywhere it is ruled', () => {
  pin('◑ Mark Odd — never pair again', 'mass bar label');
  pin("oddsBtn.title = 'odds — never pair again:", 'rail tooltip');
  pin("'◑ Odds — never pair again'", 'rail label');
  pin("'tap toggles Odds — never pair again:", 'grid tap-action title');
  pin("['Q', 'odds — never pair again']", 'legend');
  pin('Odds = never pair again. Odds-ruled images never ',
    'mass confirm warning');
});

test('single-family release in committed detail', () => {
  pin("releaseBtn.id = 'ss-release-odds';", 'button id');
  pin('Release Odds (${oddsN}) — allow re-pairing', 'count label');
  pin("api(`/families/${current.id}/release`", 'release endpoint');
  pin("releaseBtn.style.display = oddsN ? '' : 'none';",
    'only when odds present');
});

test('card verdict chips incl. odds count', () => {
  pin("['kept', 'rejected', 'odds', 'melded']", 'chip vocabulary');
  pin('f.verdict_counts[v]', 'counts from listing row');
  pin('.verdict-tag.odds {', 'odds chip palette');
});
