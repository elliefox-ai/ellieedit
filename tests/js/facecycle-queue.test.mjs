// FaceCycle work queue (design note step 4) — pure helpers, node-tested.
// Run: node tests/js/facecycle-queue.test.mjs  (exit code gates in pytest)
import assert from 'node:assert';
import {
  FACECYCLE_TAG, thumbUrl, fileUrl, groupModel, handoffDetail,
  badgeText, EMPTY_TEXT, clearedMessage,
} from '../../frontend/js/modules/facecycle-queue.js';

let n = 0;
const ok = (name) => { n++; console.log(`ok ${n} - ${name}`); };

// Tag name matches the dupe-view send button's tag exactly.
assert.equal(FACECYCLE_TAG, 'FaceCycle'); ok('tag name');

// Per-root jailed URLs.
assert.equal(thumbUrl({ root: 'dupe', path: 'x.png' }), '/api/dupe/thumb?path=x.png');
assert.equal(thumbUrl({ root: 'gallery', path: 'a/b.png' }), '/api/gallery/thumb?path=a%2Fb.png');
assert.equal(fileUrl({ root: 'dupe', path: 'sub/y.png' }), '/api/dupe/file?path=sub%2Fy.png');
assert.equal(fileUrl({ root: 'library', path: 'b.png' }), '/api/library/file?path=b.png');
assert.equal(thumbUrl(null), null);
assert.equal(thumbUrl({ path: 'x.png' }), null);
ok('thumb/file urls per root');

// groupModel: keeps server order, validates rows, counts.
const data = {
  count: 3,
  groups: [
    { family: 'fam-aaaaaaaaaaaa', items: [
      { root: 'dupe', path: 'x.png', name: 'x.png', mtime: 20 },
      { root: 'dupe', path: 'sub/y.png', name: 'y.png', mtime: 10 } ] },
    { family: null, items: [ { root: 'gallery', path: 'solo.png', name: 'solo.png', mtime: 30 } ] },
    { family: 'fam-empty', items: [] },   // dropped: no rows
    { family: 'fam-bad', items: [null, { path: 'ok.png', root: 'dupe' }] }, // null row dropped
  ],
};
const m = groupModel(data);
assert.equal(m.count, 3);
assert.equal(m.groups.length, 3);
assert.equal(m.groups[0].family, 'fam-aaaaaaaaaaaa');
assert.equal(m.groups[0].items.length, 2);
assert.equal(m.groups[1].family, null);
assert.equal(m.groups[2].items[0].path, 'ok.png');
assert.deepEqual(groupModel(null), { count: 0, groups: [] });
assert.deepEqual(groupModel({}), { count: 0, groups: [] });
ok('groupModel validates + counts');

// handoffDetail: feeds the EXISTING handoff event (one image), provenance intact.
const d = handoffDetail({ root: 'dupe', path: 'x.png', name: 'x.png', family: 'fam-aaaaaaaaaaaa' });
assert.deepEqual(d.urls, ['/api/dupe/file?path=x.png']);
assert.deepEqual(d.names, ['x.png']);
assert.equal(d.provenance.kind, 'dupe');
assert.equal(d.provenance.family, 'fam-aaaaaaaaaaaa');
assert.deepEqual(d.provenance.paths, ['x.png']);
const g = handoffDetail({ root: 'gallery', path: 'solo.png', name: 'solo.png' });
assert.equal(g.provenance.kind, 'gallery');
assert.equal(g.provenance.family, null);
assert.equal(handoffDetail(null), null);
assert.equal(handoffDetail({}), null);
ok('handoffDetail builds existing-path payload');

// badge: honest count, bare label when empty.
assert.equal(badgeText(data), '📥 Queue (3)');
assert.equal(badgeText({ count: 0, groups: [] }), '📥 Queue');
ok('badge text');

assert.equal(EMPTY_TEXT, 'nothing queued — send families from the Dupe review.');
ok('empty state wording');

// clearedMessage: only fires on actual clears.
assert.equal(clearedMessage({ queue_cleared: 1, queue_message: 'FaceCycle complete — queue tag cleared.' }),
  'FaceCycle complete — queue tag cleared.');
assert.equal(clearedMessage({ queue_cleared: 2, queue_message: null }), 'FaceCycle complete — 2 queue tags cleared.');
assert.equal(clearedMessage({ queue_cleared: 0 }), null);
assert.equal(clearedMessage(null), null);
ok('cleared message');

console.log('PASS');
