// Studio reapply-last-mask decisions (studio-mask.js): what is kept, and
// when a re-apply is allowed — parity with Update's size-must-match rule.
import test from 'node:test';
import assert from 'node:assert/strict';
import { captureLast, lastMaskNote, planReapply, maskAlpha, maskRestoreOnStroke, MASK_ALPHA_FULL, MASK_ALPHA_SOFT } from '../../frontend/js/modules/studio-mask.js';
import { readFileSync } from 'node:fs';

test('captureLast keeps only a painted mask with real dimensions and data', () => {
  assert.deepEqual(captureLast(10, 640, 480, 'data:image/png;base64,AA'),
    { dataUrl: 'data:image/png;base64,AA', width: 640, height: 480 });
  assert.equal(captureLast(0, 640, 480, 'data:x'), null);        // blank mask
  assert.equal(captureLast(5, 0, 480, 'data:x'), null);          // no width
  assert.equal(captureLast(5, 640, 480, ''), null);              // no data
  assert.equal(captureLast(undefined, 640, 480, 'data:x'), null);
});

test('planReapply: nothing kept / no canvas / size mismatch / ok', () => {
  const last = { dataUrl: 'd', width: 1024, height: 576 };
  assert.equal(planReapply(null, { width: 1024, height: 576 }).reason, 'none');
  assert.equal(planReapply(last, null).reason, 'no-canvas');
  const bad = planReapply(last, { width: 576, height: 1024 });
  assert.equal(bad.ok, false);
  assert.equal(bad.reason, 'size');
  assert.match(bad.msg, /1024×576/);
  assert.match(bad.msg, /576×1024/);
  const ok = planReapply(last, { width: 1024, height: 576 });
  assert.equal(ok.ok, true);
});

test('lastMaskNote names the size, or says there is none yet', () => {
  assert.match(lastMaskNote({ width: 800, height: 600 }), /800×600/);
  assert.match(lastMaskNote(null), /No previous mask/);
});

test('mask opacity: soft on Generate, restore on stroke only (2026-12-19)', () => {
  assert.equal(maskAlpha(false), MASK_ALPHA_FULL);
  assert.equal(maskAlpha(true), MASK_ALPHA_SOFT);
  assert.ok(MASK_ALPHA_SOFT < MASK_ALPHA_FULL / 2, 'soft is clearly softer');
  // A proven stroke restores: one-pointer move while masking, or the
  // lift of a tap-stroke. Pinch (2 pointers / masking cancelled),
  // pan-drag (not masking), pointerdown, and Paint click never do.
  assert.equal(maskRestoreOnStroke({ phase: 'move', pointers: 1, masking: true }), true);
  assert.equal(maskRestoreOnStroke({ phase: 'up', pointers: 1, masking: true }), true);
  assert.equal(maskRestoreOnStroke({ phase: 'down', pointers: 1, masking: true }), false);
  assert.equal(maskRestoreOnStroke({ phase: 'move', pointers: 2, masking: true }), false);
  assert.equal(maskRestoreOnStroke({ phase: 'up', pointers: 2, masking: false }), false);
  assert.equal(maskRestoreOnStroke({ phase: 'move', pointers: 1, masking: false }), false);
  assert.equal(maskRestoreOnStroke({ phase: 'up', pointers: 1, masking: false }), false);
  const studio = readFileSync(new URL('../../frontend/js/modules/studio.js', import.meta.url), 'utf8');
  assert.match(studio, /src\.data\[i\] \* maskAlpha\(maskSoft\)/);
  assert.match(studio, /async function generate\(\) \{\s*setMaskSoft\(true\);/);
  assert.match(studio, /async function runMask\(\) \{\s*setMaskSoft\(true\);/);
  // Paint click alone no longer restores (supersedes 2026-12-18), and
  // pointerdown does not either — only the two stroke proofs above.
  assert.match(studio, /mask-paint'\]\.addEventListener\('click', \(\) => \{ maskMode = 'paint'; \}\)/);
  assert.doesNotMatch(studio, /begin draw = fuller strength/);
  assert.equal((studio.match(/setMaskSoft\(false\)/g) || []).length, 2,
    'exactly two restore sites: stroke move + tap-stroke lift');
});

test('mask motley: prompt source toggle gates runMask like generate (2026-12-24)', () => {
  const studio = readFileSync(new URL('../../frontend/js/modules/studio.js', import.meta.url), 'utf8');
  // Mask panel has its own motley controls (incl. the fdt facedetailer scope)
  for (const id of ['mpromptmode', 'mmotley-wrap', 'm-motley-mode', 'm-motley-genre',
    'm-motley-scope', 'm-motley-gender', 'm-motley-count', 'm-motley-seed',
    'm-motley-reroll', 'm-motley-preview']) {
    assert.ok(studio.includes(`data-id="${id}"`), `mask panel has ${id}`);
    assert.ok(new RegExp(`'${id}'`).test(studio), `${id} is wired via el lookup`);
  }
  // Scope select includes the fdt (facedetailer) option, and gender is fdt-gated
  assert.match(studio, /m-motley-scope[\s\S]{0,400}value="fdt"/);
  assert.match(studio, /el\['m-motley-gender-wrap'\]\.hidden = el\['m-motley-scope'\]\.value !== 'fdt'/);
  // runMask uses the roll text when on, refuses without a prompt, else typed text
  assert.match(studio, /if \(maskMotleyOn && !maskRoll\) maskMotleyRollNow\(false\);/);
  assert.match(studio, /const promptText = maskMotleyOn \? \(maskRoll \? maskRoll\.text : ''\) : el\.mprompt\.value\.trim\(\);/);
  assert.match(studio, /say\(maskMotleyOn \? 'roll a cast first' : 'type a prompt first', true\)/);
  assert.match(studio, /const body = \{ path: srcEntry\.path, prompt: promptText,/);
  // Roll logic untouched: the mask side reuses the same rollMotleyCast import
  assert.match(studio, /maskRoll = rollMotleyCast\(cfg\);/);
});
