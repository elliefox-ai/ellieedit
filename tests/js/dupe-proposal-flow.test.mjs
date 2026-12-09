// Proposal-flow UI strings (2026-12-09): move option label, post-verdict
// feedback lines, proposals queue filter query. Pure tests.
// Run: node --test tests/js/dupe-proposal-flow.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { proposalPanelHtml, proposalResultText, PROPOSAL_MOVE_LABEL,
         listQuery } from '../../frontend/js/modules/dupe-view.js';

const pm = { family_id: 'fam-1', distance: 2, matched_member: 'F1.png',
  matched: { name: 'F1.png', thumb: '/t/f1' } };

test('proposal panel carries the move-into-family checkbox', () => {
  const h = proposalPanelHtml(pm, [{ name: 'new.png', thumb: '/t/new' }]);
  assert.match(h, /id="ss-move-into-family"/);
  assert.ok(h.includes(PROPOSAL_MOVE_LABEL));
  assert.equal(PROPOSAL_MOVE_LABEL, 'move file into family folder');
  // never on a non-proposal family
  assert.equal(proposalPanelHtml(null, []), '');
});

test('merge success feedback: merged family + file disposition', () => {
  const moved = proposalResultText({ success: true, action: 'merge',
    merged_family: 'fam-abcdef123456', member_count: 3, materialized: true,
    moved: [{ from: 'staging/new.png', to: 'new.png' }] });
  assert.match(moved, /Merged into fam-abcdef123456/);
  assert.match(moved, /3 members/);
  assert.match(moved, /proposal file moved \(1\)/);
  const left = proposalResultText({ success: true, action: 'merge',
    merged_family: 'fam-abcdef123456', member_count: 3, materialized: true,
    moved: [] });
  assert.match(left, /proposal file left in staging/);
});

test('separate success feedback names the new own-family', () => {
  const t = proposalResultText({ success: true, action: 'separate',
    family: 'fam-9876543210ab', member_count: 1, materialized: true });
  assert.match(t, /Separated into fam-9876543210ab/);
  assert.match(t, /its own family/);
});

test('failure feedback is distinct and carries the error detail', () => {
  assert.match(proposalResultText({ success: false,
    error: 'merge not materialized — skipped' }),
    /^proposal apply failed: merge not materialized/);
  assert.match(proposalResultText({ success: false }), /unknown error/);
  assert.equal(proposalResultText(null), null);
});

test('proposals filter maps to the proposals=1 listing query', () => {
  assert.deepEqual(listQuery('proposals'),
    { state: 'unresolved', source: '', proposals: 1 });
  assert.deepEqual(listQuery('straggler').proposals, undefined);
});
