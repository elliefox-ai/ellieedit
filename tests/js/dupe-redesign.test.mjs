// Dupe interface redesign (2026-12-12): panel takeover review, verdict
// rail, spread retirement, Grid/Rows consolidation, harmonized keys,
// wheel/double-tap zoom. Pure helpers + source pins (dupe.js is DOM-bound).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { strongestTierFromEdges } from '../../frontend/js/modules/dupe-view.js';

const dupe = readFileSync(
  new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle),
    `missing in dupe.js: ${needle}`));
};
const absent = (needle, label) => {
  test(label, () => assert.ok(!dupe.includes(needle),
    `should be retired from dupe.js: ${needle}`));
};

// ── takeover shell ──
pin('.dupe-wrap.takeover .dupe-top,', 'takeover hides listing pills');
pin('.dupe-wrap.takeover .dupe-bottom,', 'takeover hides bottom bar');
pin("el.wrap.classList.add('takeover');", 'detail entry enters takeover');
pin("el.wrap.classList.remove('takeover');", 'listing return leaves takeover');
pin("queuePos.id = 'ss-review-queue';", 'header queue position');
pin('queuePos.textContent = queuePositionText(queueSnap);',
  'header shows N of M from the snapshot');
pin("tierChip.id = 'ss-review-tier';", 'header tier chip');
pin("back.textContent = origin === 'grid' ? '‹ back to grid' : '← Families';",
  'one back to the listing');

// ── verdict rail ──
pin("rail.id = 'ss-rail';", 'rail exists');
pin('rail.append(railMeta, twinChip, pickBtn, rejBtn, oddsBtn, deferBtn,',
  'verdicts in rail order Keep/Reject/Odds/Defer');
pin('pinBtn, flipBtn, gridBtn, sourceBtn, noteBtn, noteRow,',
  'rail carries Pin/Flip/Grid-toggle/📁/note');
pin('...(pm ? [rulingBox] : []), commitWrap);',
  'proposal ruling above commit wrap; commit last in rail');
pin("commitNext.className = 'ee-btn primary rail-commit';",
  'commit button in rail');
pin('.ss-rail .rail-commit-wrap { position:sticky; bottom:-10px; z-index:5;',
  'commit sticky at rail bottom, options scroll under it');
pin('commitWrap.append(count, commitNext);',
  'marked count rides with sticky commit');
pin('.ss-rail .rail-commit-wrap { position:static; order:99;',
  'narrow fold: commit wrap last row of bottom bar');
pin('stage.append(img, pinImg, curBadge, pinBadge, prev, next, dots,',
  'stage holds image/badges/nav/dots only');
absent('.ss-focus-tools', 'no floating tools on the picture');
pin("flipBtn.textContent = pinned ? `⇄ Flip (#${pinnedIdx + 1})` : '⇄ Flip';",
  'visible Flip button in rail');

// ── ⋯ menu demotions ──
pin("moreBtn.id = 'ss-review-more';", '⋯ button in header');
pin('menu.append(row, autoBtn, zoomInBtn, zoomOutBtn, resetBtn,',
  'cycle filter/auto-advance/reset/FaceCycle demoted to ⋯');
pin("mk('Defer family (mark unhandled → deferred)', doDeferFamily, false),",
  'family sweeps in ⋯');
pin("n.id = 'ss-source-reason';", '📁 unroutable reason in ⋯');
pin("sourceBtn.style.display = 'none';", '📁 hidden when unroutable');
pin("noteRow.appendChild(el.note);", 'note input moved into rail toggle');

// ── proposal ruling in rail ──
pin("rulingBox.id = 'ss-proposal-ruling';", 'ruling box in rail');
pin("b.id = `ss-ruling-${verdict}`;", 'Meld/Keep/Reject ruling buttons');
pin("['kept', multi ? '✓ Keep together' : '✓ Keep separate',",
  'Keep-together copy for multi-member staging');
pin('const pStrip = proposalStrip();', 'proposal banner + target thumb stay');

// ── pure: strongest tier from edges ──
test('strongestTierFromEdges mirrors backend partition', () => {
  assert.equal(strongestTierFromEdges([{ tier: 'style' }, { tier: 'regional' }]),
    'regional');
  assert.equal(strongestTierFromEdges([{ tier: 'pixel-identical' }]), 'exact');
  assert.equal(strongestTierFromEdges([{ tier: 'related' }]), null);
  assert.equal(strongestTierFromEdges([]), null);
  assert.equal(strongestTierFromEdges(null), null);
  assert.equal(strongestTierFromEdges([{ tier: 'near-identical' }, { tier: 'exact' }]),
    'exact');
});

// ── spread retirement ──
absent('function renderSpread', 'spread surface deleted');
absent('championMember', 'champion/fan model deleted');
absent('bindChampionGestures', 'champion gestures deleted');
absent('renderStripOnly', 'picks strip deleted');
absent('.ss-fan', 'fan CSS deleted');
absent('.ss-champ', 'champion CSS deleted');
absent('.ss-discard', 'discard row CSS deleted');
pin("openZoom(firstOpen < 0 ? 0 : firstOpen, 'review');",
  'family opens straight into review');
pin('function rerenderReview()', 'bulk actions refresh review surface');
absent('back to spread', 'no back-to-spread anywhere');
absent('Back to stack', 'no back-to-stack anywhere');

// ── zoom: wheel / double-tap / pan / keys ──
pin("stage.addEventListener('wheel'", 'wheel zoom on stage');
pin('const next = wheelZoomScale(viewScale, e.deltaY);', 'wheel scale math');
pin('const next = doubleTapZoomScale(viewScale);', 'double-tap toggle');
pin('down.panned = true;', 'drag pans while zoomed');
pin("else if (k === '+' || k === '=')", '+ zoom key');
pin("else if (k === 'r' || k === '0')", '0 resets zoom');
pin("else if (k === '?') zoom.querySelector('.ss-legend-btn')?.click();",
  '? legend in review');
pin("else if (k === '?') grid.querySelector('.ss-legend-btn')?.click();",
  '? legend in grid');
pin('resetChip.textContent = `⟲ ${Math.round(viewScale * 100)}%`;',
  'reset chip shows zoom %');
