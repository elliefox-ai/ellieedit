// FaceCycle send button (2026-12-09 stopgap) — pure state derivation.
// Run: node --test tests/js/dupe-facecycle.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { FACECYCLE_TAG, acceptedMemberPaths, facecycleButtonState }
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
