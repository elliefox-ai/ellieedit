// Visible Defer button (2026-12-10) — pure checks + string pins.
// Tablet can't reach the member menu (long-press = Safari context menu)
// or review-mode keys; the zoom member view now carries a visible Defer
// button beside Keep/Reject. dupe.js is DOM-bound, so wiring is pinned
// as source strings; the toggle logic mirrors Keep/Reject exactly.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const dupe = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
const pin = (needle, label) => {
  test(label, () => assert.ok(dupe.includes(needle), `missing in dupe.js: ${needle}`));
};

test('rail defer button is created ≥44px beside Keep/Reject verdicts', () => {
  assert.ok(dupe.includes("deferBtn.id = 'ss-zoom-defer'"), 'id');
  assert.ok(/deferBtn\.style\.minHeight = '44px'/.test(dupe), '44px height');
  assert.ok(dupe.includes('rail.append(railMeta, twinChip, pickBtn, rejBtn, oddsBtn, deferBtn,'),
    'appended to the verdict rail');
});

test('label is visible on the button (no hover-dependent title only)', () => {
  assert.ok(dupe.includes("'⏸ Defer'"), 'idle label text');
  assert.ok(dupe.includes("'… Un-defer'"), 'active label text');
});

test('tap sets deferred via setVerdict; second tap clears (null)', () => {
  assert.ok(dupe.includes("setVerdict(m.path, 'deferred');"),
    'defer tap routes through setVerdict');
  const onclick = dupe.match(/deferBtn\.onclick = \(\) => \{([\s\S]*?)\};/);
  assert.ok(onclick, 'deferBtn.onclick exists');
  assert.match(onclick[1], /setVerdict\(m\.path, null\)/, 'second tap clears');
  assert.match(onclick[1], /else if \(!v\)/, 'only sets when unmarked');
});

test('deferred members render the gold dot (ss-dot defer via DRAFT_CLASSES)', () => {
  assert.ok(dupe.includes("deferred: 'defer'"), 'DRAFT_CLASSES mapping');
  assert.ok(dupe.includes('.ss-dot.defer {'), 'gold dot CSS');
});

pin("deferBtn.disabled = !!v && v !== 'deferred'",
    'a decided member disables Defer, like Keep/Reject');
pin('pickBtn.disabled = rejBtn.disabled = deferBtn.disabled = oddsBtn.disabled = true;',
  'empty-state disables Defer with the others');
pin('zoom defer idx=', 'tap traces like pick/reject');
pin('deferral is not a resolution — never auto-advance',
    'Defer never triggers auto-advance');

test('stored verdict keys / API payload unchanged', () => {
  // commit still posts draft.verdicts wholesale; 'deferred' remains a
  // pre-existing verdict (backend VERDICTS set) — nothing new on the wire.
  assert.ok(dupe.includes('members: draft.verdicts,'), 'payload shape');
  assert.ok(!/setVerdict\([^)]*'(?:postpone|later|skip)'\)/.test(dupe),
    'no new verdict key invented');
});

test('FaceCycle accepted-set is picks-based; deferred members never enter it', () => {
  // setVerdict removes non-kept paths from draft.picks; zoomMembers
  // "accepted" mode matches kept/melded only (dupe-view.test.mjs).
  assert.match(dupe, /if \(verdict !== 'kept'\) draft\.picks = draft\.picks\.filter/,
    'non-kept verdicts leave the picks list');
});
