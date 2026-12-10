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
