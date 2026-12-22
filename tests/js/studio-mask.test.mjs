// Studio reapply-last-mask decisions (studio-mask.js): what is kept, and
// when a re-apply is allowed — parity with Update's size-must-match rule.
import test from 'node:test';
import assert from 'node:assert/strict';
import { captureLast, lastMaskNote, planReapply, maskAlpha, maskRestoreOnStroke, startMaskGesture, maskGestureEvent, MASK_ALPHA_FULL, MASK_ALPHA_SOFT } from '../../frontend/js/modules/studio-mask.js';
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
  assert.equal((studio.match(/setMaskSoft\(false\)/g) || []).length, 1,
    'exactly one restore site: the gesture tracker apply');
  // Pointerdown itself changes no visibility: showMask is called only
  // from the tracker restore and transfer-to-source.
  assert.equal((studio.match(/showMask\(\);/g) || []).length, 2,
    'showMask only on proven stroke + transfer-to-source');
});

test('mask gesture sequences: pinch/pan never change visibility (2026-12-22)', () => {
  // Harness mirroring studio.js applyMaskGesture over a visibility state.
  const run = (init, events) => {
    const vis = { soft: init.soft, hidden: init.hidden };
    const g = startMaskGesture({ masking: init.masking, ...vis });
    for (const ev of events) {
      const act = maskGestureEvent(g, ev);
      if (act.restore) { vis.hidden = false; vis.soft = false; }
      if (act.revert) { vis.soft = act.revert.soft; vis.hidden = act.revert.hidden; }
    }
    return vis;
  };
  const soft = { masking: true, soft: true, hidden: false };
  // Genuine stroke: move restores.
  assert.deepEqual(run(soft, [{ phase: 'move', pointers: 1, masking: true }]),
    { soft: false, hidden: false });
  // Tap-stroke: lift restores, and un-hides.
  assert.deepEqual(run({ masking: true, soft: true, hidden: true },
    [{ phase: 'up', pointers: 1, masking: true }]),
    { soft: false, hidden: false });
  // Pinch with no pre-move: second finger, lifts — nothing changes.
  assert.deepEqual(run(soft, [
    { phase: 'down', pointers: 2 },
    { phase: 'move', pointers: 2, masking: false },
    { phase: 'up', pointers: 2, masking: false },
    { phase: 'up', pointers: 1, masking: false }]),
    { soft: true, hidden: false });
  // The bug: first finger moves (restores) BEFORE the second lands.
  // Conversion reverts to the pre-gesture snapshot.
  assert.deepEqual(run({ masking: true, soft: true, hidden: true }, [
    { phase: 'move', pointers: 1, masking: true },
    { phase: 'down', pointers: 2 },
    { phase: 'move', pointers: 2, masking: false },
    { phase: 'up', pointers: 2, masking: false },
    { phase: 'up', pointers: 1, masking: false }]),
    { soft: true, hidden: true });
  // Pinch-then-lift-one, remaining finger moves (pan) and lifts:
  // one-pointer events after conversion never restore.
  assert.deepEqual(run(soft, [
    { phase: 'down', pointers: 2 },
    { phase: 'up', pointers: 2, masking: false },
    { phase: 'pan' },
    { phase: 'move', pointers: 1, masking: true },
    { phase: 'up', pointers: 1, masking: true }]),
    { soft: true, hidden: false });
  // Pan (not masking): moves and lift change nothing, and latch.
  assert.deepEqual(run({ masking: false, soft: true, hidden: false }, [
    { phase: 'pan' },
    { phase: 'move', pointers: 1, masking: true },
    { phase: 'up', pointers: 1, masking: true }]),
    { soft: true, hidden: false });
  // Converted flag alone bars the stroke rule.
  assert.equal(maskRestoreOnStroke(
    { phase: 'move', pointers: 1, masking: true, converted: true }), false);
});
