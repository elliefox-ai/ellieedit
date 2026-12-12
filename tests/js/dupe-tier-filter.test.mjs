// Tier filter + mass-view judgeable scope + source diagnostics
// (2026-12-11). Pure helpers node-tested; dupe.js wiring string-pinned
// (no browser in this VM).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { listQuery, listCacheKey, TIER_CHIPS, tierChipLabel }
  from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};

test('listQuery: tier/judgeable keys appear only when set', () => {
  assert.deepEqual(listQuery('unresolved'),
    { state: 'unresolved', source: '' });
  assert.deepEqual(listQuery('unresolved', { tier: 'style' }),
    { state: 'unresolved', source: '', tier: 'style' });
  assert.deepEqual(listQuery('folder', { tier: 'exact', judgeable: true }),
    { state: 'unresolved', source: 'cluster-engine-v2',
      tier: 'exact', judgeable: 1 });
  assert.deepEqual(listQuery('proposals', { tier: '' }),
    { state: 'unresolved', source: '', proposals: 1 });
});

test('TIER_CHIPS: strongest-tier partition categories', () => {
  assert.deepEqual(TIER_CHIPS.map(c => c.tier),
    ['', 'exact', 'near-identical', 'regional', 'style']);
});

test('tierChipLabel: counts from tier_counts, All sums every bucket', () => {
  const counts = { exact: 3, 'near-identical': 5, regional: 2,
                   style: 7, other: 1 };
  assert.equal(tierChipLabel(TIER_CHIPS[0], counts), 'All tiers (18)');
  assert.equal(tierChipLabel(TIER_CHIPS[4], counts), 'Style (7)');
  assert.equal(tierChipLabel(TIER_CHIPS[1], null), 'Exact');
  assert.equal(tierChipLabel(TIER_CHIPS[2], {}), 'Near-identical (0)');
});

test('listCacheKey: filter, tier, and judgeable scopes never collide', () => {
  const keys = new Set([
    listCacheKey('unresolved', '', false),
    listCacheKey('unresolved', 'style', false),
    listCacheKey('unresolved', '', true),
    listCacheKey('unresolved', 'style', true),
    listCacheKey('folder', '', true),
  ]);
  assert.equal(keys.size, 5);
});

test('tier chips render with strongest-tier semantics in the tooltip', () => {
  pin('id="dupe-tierseg"', 'tier seg container');
  pin('filter by strongest tier — each family in exactly one category',
    'semantics tooltip');
  pin('Style = style is the best evidence they belong together',
    'style meaning tooltip');
  pin('const tierChips = TIER_CHIPS.map(chip => {', 'chips generated');
  pin('b.textContent = tierChipLabel(chip, data && data.tier_counts);',
    'chip counts painted from payload');
});

test('tier change clears mass selection and refetches', () => {
  const fn = dupe.slice(dupe.indexOf('const tierChips = TIER_CHIPS.map'));
  const body = fn.slice(0, fn.indexOf('function paintTierChips'));
  assert.match(body, /tierFilter = chip\.tier;/);
  assert.match(body, /massSel\.clear\(\); massAnchor = null;/);
  assert.match(body, /renderList\(\);/);
});

test('listing URL threads tier + judgeable; cache keyed by scope', () => {
  pin("`&proposals=${q.proposals || 0}&tier=${q.tier || ''}`",
    'tier param in familiesUrl');
  pin("`&judgeable=${q.judgeable || 0}&verdict=${q.verdict || ''}`", 'judgeable+verdict params in familiesUrl');
  pin("massMode && filter !== 'resolved', verdictFilter);",
    'composite cache scope');
  pin('const cached = listCache.get(cacheScope());',
    'cache read by scope');
  pin('listCache.set(scope, cached);', 'cache write by scope');
  assert.ok(!dupe.includes('listCache.get(filter)'),
    'no filter-only cache reads remain');
  assert.ok(!dupe.includes('listCache.set(filter,'),
    'no filter-only cache writes remain');
});

test('mass mode hides ineligible server-side: enter/exit refetch', () => {
  const fn = dupe.slice(dupe.indexOf('function setMassMode(on)'));
  const body = fn.slice(0, fn.indexOf('function toggleMassCard'));
  assert.match(body, /judgeable=1/);
  assert.match(body, /if \(!current\) renderList\(\);/);
  assert.doesNotMatch(body, /renderCards\(shownItems/,
    'no client-side dimmed re-render on mode toggle');
});

test('advance stays inside the tier filter', () => {
  pin('`/families?state=unresolved&tier=${tierFilter}&cursor=',
    'advance fetch carries tier');
});

test('count line uses matched denominator when present', () => {
  pin('const target = data.matched != null ? data.matched',
    'matched denominator');
});

test('source button: twin provenance + backend reason, never silent', () => {
  pin("(matched twin in Gallery bank)", 'twin provenance in title');
  // 2026-12-12 redesign: unroutable hides the button; the backend
  // reason surfaces in the ⋯ menu instead of a disabled title.
  pin("sourceReason = (src && src.kind === 'library')",
    'unroutable reason captured for the menu');
  pin("n.id = 'ss-source-reason'", 'reason rendered in ⋯ menu');
  pin("sourceBtn.style.display = 'none';", 'hidden when unroutable');
});
