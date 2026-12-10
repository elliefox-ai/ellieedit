// FaceCycle send button (2026-12-09 stopgap) — pure state derivation.
// Run: node --test tests/js/dupe-facecycle.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { FACECYCLE_TAG, acceptedMemberPaths, facecycleButtonState, meldSaveCommitOwed }
  from '../../frontend/js/modules/dupe-view.js';

const members = [{ path: 'a.png' }, { path: 'b.png' }, { path: 'c.png' }, { path: 'd.png' }];
// a,b accepted (kept/melded) · c rejected · d unruled
const verdicts = { 'a.png': 'kept', 'b.png': 'melded', 'c.png': 'rejected' };

test('FACECYCLE_TAG is the configured FaceCycle work tag name', () => {
  assert.equal(FACECYCLE_TAG, 'FaceCycle');
});

test('acceptedMemberPaths = kept + melded only, in member order', () => {
  assert.deepEqual(acceptedMemberPaths(members, verdicts), ['a.png', 'b.png']);
});

test('rejected and unruled members never enter the send set', () => {
  assert.deepEqual(
    acceptedMemberPaths(members, { ...verdicts, 'b.png': 'rejected' }), ['a.png']);
  assert.deepEqual(acceptedMemberPaths(members, {}), []);
});

test('facecycleButtonState: applied when every accepted member is tagged', () => {
  const st = facecycleButtonState(members, verdicts, ['a.png', 'b.png']);
  assert.equal(st.applied, true);
  assert.equal(st.disabled, false);
  assert.equal(st.label, '✓ Sent to FaceCycle');
});

test('facecycleButtonState: ready (not applied) when the set is untagged', () => {
  const st = facecycleButtonState(members, verdicts, []);
  assert.equal(st.applied, false);
  assert.equal(st.disabled, false);
  assert.equal(st.accepted, 2);
});

test('facecycleButtonState: partial tagging shows n/accepted progress', () => {
  const st = facecycleButtonState(members, verdicts, ['a.png']);
  assert.equal(st.applied, false);
  assert.equal(st.label, '→ FaceCycle (1/2)');
});

test('facecycleButtonState: no accepted members → disabled', () => {
  const st = facecycleButtonState(members, { 'c.png': 'rejected' }, ['a.png']);
  assert.equal(st.disabled, true);
  assert.equal(st.applied, false);
  assert.equal(st.accepted, 0);
});

test('facecycleButtonState: accepts a Set of tagged paths too', () => {
  assert.equal(facecycleButtonState(members, verdicts, new Set(['a.png', 'b.png'])).applied, true);
});

// selection fallback (2026-12-09): a multi-select alone enables the send.
test('facecycleButtonState: selection-only enable with sel:N label', () => {
  const st = facecycleButtonState(members, { 'c.png': 'rejected' }, [], ['a.png', 'd.png']);
  assert.equal(st.disabled, false);
  assert.equal(st.applied, false);
  assert.equal(st.selected, 2);
  assert.equal(st.label, '→ FaceCycle (sel:2)');
});

test('facecycleButtonState: selection applied when every selected path is tagged', () => {
  const st = facecycleButtonState(members, { 'c.png': 'rejected' }, ['b.png'], ['b.png', 'd.png'])
  assert.equal(st.applied, false);   // one of two selected tagged — not applied
  const st2 = facecycleButtonState(members, { 'c.png': 'rejected' }, ['b.png', 'd.png'], ['b.png', 'd.png']);
  assert.equal(st2.applied, true);
  assert.equal(st2.disabled, false);
  assert.equal(st2.label, '✓ Sent to FaceCycle (sel:2)');
});

test('facecycleButtonState: accepted verdicts take priority over selection', () => {
  // accepted exist AND selection exists → accepted branch wins, no sel label
  const st = facecycleButtonState(members, verdicts, [], ['a.png', 'b.png']);
  assert.equal(st.accepted, 2);
  assert.equal(st.selected, undefined);
  assert.equal(st.label, '→ FaceCycle (0/2)');
});

test('facecycleButtonState: neither accepted nor selection → disabled as before', () => {
  const st = facecycleButtonState(members, { 'c.png': 'rejected' }, [], []);
  assert.equal(st.disabled, true);
  assert.equal(st.applied, false);
  assert.equal(st.label, '→ FaceCycle');
  const st2 = facecycleButtonState(members, { 'c.png': 'rejected' }, [], undefined);
  assert.equal(st2.disabled, true);
});

// ── Send-and-go (2026-12-10): two dupe-view buttons share one state ──
// Source-level pins (the buttons live inside the dupe module closure; the
// state derivation above is the shared state, these pin the wiring).

import { readFileSync } from 'node:fs';

test('send-and-go: both buttons exist in the dupe bottom bar, labeled (no tooltip-only)', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /id="dupe-facecycle"/);
  assert.match(src, /id="dupe-facecycle-go"/);
  assert.match(src, /Send-and-go/);            // visible label, tablet-safe
});

test('send-and-go: go button paints from the SAME facecycleState and mirrors disabled', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /paintGoFacecycle\(st\)/);
  assert.match(src, /facecycleGo\.disabled = st\.disabled/);
});

test('send-and-go: go click uses the SAME send path, navigate only on fresh tag', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /facecycleGo\.addEventListener\('click', \(\) => sendFacecycle\(true\)\)/);
  assert.match(src, /if \(go && on\)/);        // untag toggle never navigates
  // survey-meld handoff shape: activate tab first, then the same event
  assert.match(src, /detail: \{ name: 'facecycle' \}/);
  assert.match(src, /meld: \{ family: familyId, members: paths \}/);
  assert.match(src, /'ellieedit:facecycle-handoff'/);
});

// ── meld-save commit detection (2026-12-10) ──────────────────────────
// Send-and-go → FaceCycle → meld-save must NOT force the committed view
// when the family still carries rejects/unhandled members — Commit & next
// has to stay live so rejects reach Pending. Only a fully-resolved family
// (state === 'resolved') lands committed.
test('meldSaveCommitOwed: unresolved family with outstanding rejects → commit owed', () => {
  const f = {
    state: 'unresolved',
    members: members.map(p => ({ path: p })),
    verdicts: { 'a.png': 'kept', 'b.png': 'melded', 'c.png': 'rejected' },
  };
  assert.equal(meldSaveCommitOwed(f), true);
});

test('meldSaveCommitOwed: unhandled members also owe a commit', () => {
  const f = {
    state: 'unresolved',
    members: members.map(p => ({ path: p })),
    verdicts: { 'a.png': 'kept', 'b.png': 'melded' },   // d unruled
  };
  assert.equal(meldSaveCommitOwed(f), true);
});

test('meldSaveCommitOwed: resolved family → no commit owed (committed view)', () => {
  const f = {
    state: 'resolved',
    members: members.map(p => ({ path: p })),
    verdicts: { 'a.png': 'kept', 'b.png': 'melded', 'c.png': 'rejected' },
  };
  assert.equal(meldSaveCommitOwed(f), false);
});

test('meldSaveCommitOwed: null family → defensive false', () => {
  assert.equal(meldSaveCommitOwed(null), false);
});

test('dupe.js meld-saved handler: forces committed only when fully resolved', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /meldSaveCommitOwed\(current\)/);
  assert.match(src, /rejects still need Commit & next/);
});

test('dupe.js commitAndNext: silent-return guards now report', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /nothing to commit — no family open/);
  assert.match(src, /family already committed — open the next one/);
});

// ── meld-save auto-advance (2026-12-10) ─────────────────────────────
test('dupe.js meld-saved fully-resolved path auto-advances like Commit & next', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /function advanceToNextFamily\(fid\)/);
  // Fully-resolved branch: committed flash (~800ms) then the shared helper.
  assert.match(src, /advanceToNextFamily\(sfid\)/);
  assert.match(src, /✓ committed — family cleared/);
});

test('dupe.js commitAndNext delegates its advance to the shared helper', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /await advanceToNextFamily\(fid\)/);
});

test('dupe.js advance helper skips the committed family + session-deferred ones', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /it\.id !== fid && !deferredFamilies\.has\(it\.id\)/);
  assert.match(src, /no more unresolved families/);
});

test('dupe.js advance helper staleness guard: navigated away → safe no-op', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.match(src, /if \(!current \|\| current\.id !== fid\) return;/);
});

test('dupe.js meld-saved commit-owed branch stays on the working view (no auto-advance)', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  // The commit-owed job line must appear, and the auto-advance call must
  // live only in the fully-resolved branch (guard: sfid helper call site).
  assert.match(src, /meld saved — rejects still need Commit & next/);
  const autoSites = [...src.matchAll(/advanceToNextFamily\(sfid\)/g)].length;
  assert.equal(autoSites, 1);
});
