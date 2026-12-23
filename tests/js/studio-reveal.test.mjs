// Reveal-original brush (2026-12-22, Alexander): pure composite math,
// availability/commit planning, gesture latch, and studio wiring pins.
// Paint over the latest result to reveal the pre-run original; commit
// flattens into that same result — no History entry, no provenance.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
  REVEAL_OPACITY_DEFAULT, REVEAL_FEATHER_DEFAULT,
  clampRevealOpacity, clampRevealFeather, revealAlpha,
  compositeRevealPixels, blurMaskValues, planReveal, planRevealCommit,
  startMaskGesture, maskGestureEvent,
} from '../../frontend/js/modules/studio-mask.js';
import { createCandidates } from '../../frontend/js/modules/studio-candidates.js';

const studio = readFileSync(
  new URL('../../frontend/js/modules/studio.js', import.meta.url), 'utf8');

test('reveal defaults: opacity 100%, feather pinned, clamps honest', () => {
  assert.equal(REVEAL_OPACITY_DEFAULT, 1);
  assert.equal(REVEAL_FEATHER_DEFAULT, 12);
  assert.equal(clampRevealOpacity(2), 1);
  assert.equal(clampRevealOpacity(-1), 0);
  assert.equal(clampRevealOpacity('junk'), 1);
  assert.equal(clampRevealFeather(999), 64);
  assert.equal(clampRevealFeather(-3), 0);
  assert.equal(revealAlpha(255, 1), 1);
  assert.equal(revealAlpha(0, 1), 0);
  assert.equal(revealAlpha(255, 0.5), 0.5);
  assert.ok(Math.abs(revealAlpha(128, 1) - 128 / 255) < 1e-9);
});

test('composite math: result / original / partial mixes are exact', () => {
  const result = new Uint8ClampedArray([200, 0, 0, 255, 200, 0, 0, 255,
                                        200, 0, 0, 255, 200, 0, 0, 255]);
  const source = new Uint8ClampedArray([0, 0, 100, 255, 0, 0, 100, 255,
                                        0, 0, 100, 255, 0, 0, 100, 255]);
  // mask: none, full, half, full-but-opacity-half
  const out = compositeRevealPixels(result, source, [0, 255, 128, 255], 1);
  assert.deepEqual([...out.slice(0, 4)], [200, 0, 0, 255]);       // result stands
  assert.deepEqual([...out.slice(4, 8)], [0, 0, 100, 255]);       // original revealed
  assert.deepEqual([...out.slice(8, 12)], [100, 0, 50, 255]);     // feathered middle
  const half = compositeRevealPixels(result, source, [255, 255, 255, 255], 0.5);
  assert.deepEqual([...half.slice(0, 4)], [100, 0, 50, 255]);     // opacity slider
  const zero = compositeRevealPixels(result, source, [255, 255, 255, 255], 0);
  assert.deepEqual([...zero.slice(0, 4)], [200, 0, 0, 255]);      // opacity 0 = result
  assert.throws(() => compositeRevealPixels(result, source, [0, 0, 0, 0, 0], 1),
    /smaller than mask/);
});

test('feather blur: radius 0 exact, uniform stable, impulse spreads, no edge rim', () => {
  assert.deepEqual([...blurMaskValues([0, 128, 255], 3, 1, 0)], [0, 128, 255]);
  const uni = blurMaskValues(new Array(25).fill(255), 5, 5, 3);
  assert.ok([...uni].every(v => v === 255), 'all-white stays white (edge clamp)');
  const imp = blurMaskValues([0, 0, 255, 0, 0], 5, 1, 1);
  // Two box passes r=1 on a 1-row strip = kernel [1,2,3,2,1]/9.
  const want = [255 / 9, 510 / 9, 765 / 9, 510 / 9, 255 / 9];
  imp.forEach((v, i) => assert.ok(Math.abs(v - want[i]) < 0.01, `${i}: ${v} vs ${want[i]}`));
});

test('planReveal: bound result only — never any candidate / History', () => {
  const src = { width: 1024, height: 576 }, res = { width: 1024, height: 576 };
  assert.equal(planReveal({}).reason, 'none');
  assert.match(planReveal({ noneMsg: 'no input' }).msg, /no input/);
  const other = planReveal({ boundPath: 'b.png', previewedPath: 'c2.png', source: src, result: res });
  assert.equal(other.ok, false);
  assert.equal(other.reason, 'not-current');
  assert.match(other.msg, /History entries are not revealable/);
  assert.equal(planReveal({ boundPath: 'b.png', previewedPath: 'b.png' }).reason, 'loading');
  const ok = planReveal({ boundPath: 'b.png', previewedPath: 'b.png', source: src, result: res });
  assert.equal(ok.ok, true);
  assert.equal(ok.scaled, false);
});

test('planReveal size mismatch: same aspect scales, different aspect refuses', () => {
  const scaled = planReveal({ boundPath: 'b.png', previewedPath: 'b.png',
    source: { width: 2048, height: 1152 }, result: { width: 1024, height: 576 } });
  assert.equal(scaled.ok, true);
  assert.equal(scaled.scaled, true);
  assert.match(scaled.msg, /scaled 2048×1152 → 1024×576/);
  const bad = planReveal({ boundPath: 'b.png', previewedPath: 'b.png',
    source: { width: 1024, height: 1024 }, result: { width: 1024, height: 576 } });
  assert.equal(bad.ok, false);
  assert.equal(bad.reason, 'aspect');
  assert.match(bad.msg, /1024×1024/);
  assert.match(bad.msg, /1024×576/);
});

test('planRevealCommit: blank and off-bound commits refuse', () => {
  assert.equal(planRevealCommit({ boundPath: 'b.png', previewedPath: 'b.png', painted: false }).reason, 'blank');
  assert.equal(planRevealCommit({ boundPath: 'b.png', previewedPath: 'x.png', painted: true }).reason, 'not-current');
  assert.equal(planRevealCommit({ boundPath: 'b.png', previewedPath: 'b.png', painted: true }).ok, true);
});

test('gesture latch in reveal mode: pinch/pan never restore visibility', () => {
  // Tracker armed masking=false in reveal mode (studio pin below):
  // every sequence — stroke moves, pinch, pan, 2→1 lifts — is inert.
  const seqs = [
    [{ phase: 'move', pointers: 1, masking: false }, { phase: 'up', pointers: 1, masking: false }],
    [{ phase: 'move', pointers: 1, masking: false }, { phase: 'down', pointers: 2 },
     { phase: 'up', pointers: 2, masking: false }, { phase: 'move', pointers: 1, masking: false },
     { phase: 'up', pointers: 1, masking: false }],
    [{ phase: 'pan' }, { phase: 'move', pointers: 1, masking: false },
     { phase: 'up', pointers: 1, masking: false }],
  ];
  for (const seq of seqs) {
    const g = startMaskGesture({ masking: false, soft: true, hidden: true });
    for (const ev of seq) assert.deepEqual(maskGestureEvent(g, ev), {});
  }
});

test('candidate updateUrl: commit keeps identity, path and order', () => {
  const c = createCandidates();
  c.startRun([{ path: 'a.png', url: 'u1' }, { path: 'b.png', url: 'u2' }]);
  assert.equal(c.updateUrl('b.png', 'data:image/png;base64,XX'), true);
  assert.deepEqual(c.get(), [{ path: 'a.png', url: 'u1' },
                             { path: 'b.png', url: 'data:image/png;base64,XX' }]);
  assert.equal(c.updateUrl('gone.png', 'x'), false);
  assert.equal(c.count(), 2, 'no new candidate minted by commit');
});

test('studio wiring: mode row, sliders, snapshot/bind, commit/discard', () => {
  // Mode row inside the Mask section, shared brush, feather + opacity.
  assert.match(studio, /data-id="mask-panel-paint"[^>]*>🎭 Paint mask</);
  assert.match(studio, /data-id="mask-panel-reveal"[^>]*>↩ Reveal original</);
  assert.match(studio, /data-id="reveal-opacity" min="0" max="100" step="1" value="100"/);
  assert.match(studio, /data-id="reveal-feather" min="0" max="64"/);
  assert.match(studio, /data-id="revealview"/);
  // Snapshot at run time, bound on landing — both run paths.
  assert.match(studio, /const revealSnapshot = useInput \? captureRevealSnapshot\(/);
  assert.match(studio, /const revealSnapshot = captureRevealSnapshot\(srcEntry\);/);
  assert.equal((studio.match(/bindRevealContext\(revealSnapshot, /g) || []).length, 2);
  // Gesture: tracker armed paint-mode only; pinch rolls stroke back.
  assert.match(studio, /masking: verb === 'mask' && !!maskCanvas && maskPanelMode === 'paint'/);
  assert.match(studio, /revealPainting = false; _revealLastPt = null;\n      rollbackRevealGesture\(\);/);
  assert.match(studio, /function rollbackRevealGesture\(\)/);
  // Uncommitted painting blocks save/promote/new runs.
  for (const a of ["revealBlocks('saving')", "revealBlocks('promoting')",
                   "revealBlocks('generating again')",
                   "revealBlocks('running another mask edit')"]) {
    assert.ok(studio.includes(a), a);
  }
  // Commit: in-place endpoint, identity updates, NO History/provenance.
  const commit = studio.slice(studio.indexOf("el['reveal-commit'].addEventListener"),
                              studio.indexOf('// ── rail verb'));
  assert.match(commit, /\/api\/update\/reveal-commit/);
  assert.match(commit, /cands\.updateUrl\(path, dataUrl\)/);
  assert.doesNotMatch(commit, /pushRender\(|recordLandedInHistory\(|append_record/);
  // Discard: local only, no fetch.
  const discard = studio.slice(studio.indexOf("el['reveal-discard'].addEventListener"),
                               studio.indexOf("el['reveal-commit'].addEventListener"));
  assert.doesNotMatch(discard, /fetch\(/);
  assert.match(discard, /result untouched/);
});
