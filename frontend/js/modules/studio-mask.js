// Studio "reapply last mask" decisions (2026-11-27) — pure, no DOM, so node
// tests them. Mirrors Update's captureLastMask()/reapplyLastMask() contract:
// the last mask is ONE in-memory entry (global, not per source image; lost
// on reload), captured before a mask is dropped or when it is used for a
// run, and re-applied only when its pixel size equals the current mask
// canvas — on a mismatch the user is told and nothing is applied.

// Entry to keep, or null when there is nothing worth keeping (blank mask,
// no canvas, no encoded data).
export function captureLast(whiteCount, width, height, dataUrl) {
  if (!(whiteCount > 0) || !(width > 0) || !(height > 0) || !dataUrl) return null;
  return { dataUrl, width, height };
}

export function lastMaskNote(last) {
  return last ? `Re-apply the last used mask (${last.width}×${last.height}) to this image`
              : 'No previous mask yet — one is kept when you run a mask edit or move on';
}

// cur = { width, height } of the current mask canvas, or null if there is
// none (no working image / Mask verb never opened).
export function planReapply(last, cur) {
  if (!last) return { ok: false, reason: 'none', msg: 'no last mask kept yet' };
  if (!cur) return { ok: false, reason: 'no-canvas', msg: 'set a working image and open Mask first' };
  if (last.width !== cur.width || last.height !== cur.height) {
    return { ok: false, reason: 'size',
      msg: `last mask is ${last.width}×${last.height}, but this image is ` +
           `${cur.width}×${cur.height} — not applied. Paint a mask for this image instead.` };
  }
  return { ok: true, reason: 'ok', msg: 'last mask re-applied' };
}

// Mask overlay opacity (2026-12-18): fuller strength while painting
// (the shape must read), softer once Generate / Run mask edit is
// clicked so the landing result reads through the tint. Pure values
// so the two strengths are pinned, not vibes.
export const MASK_ALPHA_FULL = 0.6;
export const MASK_ALPHA_SOFT = 0.22;
export function maskAlpha(soft) {
  return soft ? MASK_ALPHA_SOFT : MASK_ALPHA_FULL;
}

// Restore-to-full is a STROKE act only (2026-12-19): a pointerdown is
// not yet a stroke — a second finger turns it into a pinch, and a
// one-finger drag outside Mask is a pan. Neither may restore, and
// neither may a Paint-button click alone (that only arms the brush;
// the prior Paint-click restore is deliberately superseded). The
// restore fires when the stroke proves itself: a one-pointer move
// while masking, or the lift of a one-pointer tap-stroke that never
// became a pinch (masking is cancelled the moment a pinch starts).
export function maskRestoreOnStroke({ phase, pointers, masking, converted }) {
  return !converted && !!masking && pointers === 1 &&
    (phase === 'move' || phase === 'up');
}

// Gesture tracker (2026-12-22, Alexander: pinch zoom was changing mask
// visibility). The stroke rule above was not enough: a pinch begins as
// ONE finger in the Mask verb, so the first finger armed masking,
// un-hid the overlay, and any move before the second finger landed
// restored full opacity — cancelling masking when the second finger
// arrived never undid the visibility change. So a gesture carries its
// pre-gesture visibility snapshot, conversion to pinch/pan LATCHES for
// the remainder of the gesture (including the 2→1 lift and the
// remaining finger's moves/lift, which read as one-pointer events), and
// conversion reverts visibility to the snapshot. Restore fires only
// for a genuine one-pointer stroke that never converted. Panning,
// pinch, and lifts change nothing; painting, the explicit Hide toggle,
// and the render dip (soften on Generate) are the only visibility acts.
//
// pointers = count AFTER adding on 'down', current on 'move'/'pan',
// BEFORE removing on 'up'. Actions: { restore } = show + full opacity;
// { revert: {soft, hidden} } = put visibility back to the snapshot.
export function startMaskGesture({ masking, soft, hidden }) {
  return { masking: !!masking, soft: !!soft, hidden: !!hidden,
           converted: false, restored: false };
}

export function maskGestureEvent(g, { phase, pointers, masking }) {
  if (!g) return {};
  if (phase === 'down' && pointers >= 2) return convertMaskGesture(g);
  if (phase === 'pan') return convertMaskGesture(g);
  if (maskRestoreOnStroke({ phase, pointers,
                            masking: masking ?? g.masking,
                            converted: g.converted })) {
    g.restored = true;
    return { restore: true };
  }
  return {};
}

function convertMaskGesture(g) {
  if (g.converted) return {};
  g.converted = true;
  // Revert only if this gesture already changed visibility (a restore
  // fired before the second finger landed); otherwise the snapshot IS
  // the current state and there is nothing to put back.
  return g.restored ? { revert: { soft: g.soft, hidden: g.hidden } } : {};
}

// Stroke coordinate mapping (mask + reveal painting, PR #86 review):
// pointer client coords -> canvas pixels through the frame's
// getBoundingClientRect(). That rect is POST-transform — it already
// includes the zoom translate+scale (applyZoom transforms the frame,
// transform-origin center) — so the fraction across the rect is the
// fraction across the image at ANY zoom/pan, and no separate
// zoom-viewer inverse is needed. The one way to break this is
// mapping through clientWidth/clientHeight or an untransformed box;
// both strokes route through here so the invariant is pinned in one
// place. sx/sy are canvas px per screen px: brush lineWidth =
// brush * sx keeps the brush a constant SCREEN size, so zooming in
// paints finer detail. Returns null on a degenerate rect.
export function strokePoint(clientX, clientY, rect, canvasWidth, canvasHeight) {
  if (!rect || !rect.width || !rect.height) return null;
  const sx = canvasWidth / rect.width, sy = canvasHeight / rect.height;
  return { x: (clientX - rect.left) * sx,
           y: (clientY - rect.top) * sy, sx, sy };
}

// ── Reveal-original brush (2026-12-22, Alexander) ────────────────────
// Inpaint many spots and the result is partly better, partly worse:
// paint over the result to reveal the pre-run original through it,
// erase to bring the result back, commit flattens the painted mix
// INTO the current result — same candidate, same path, still B (the
// render generated off A); no new History entry and NO extra
// provenance record (provenance is written at save, as for any B).
// Scope is deliberately narrow: the bound result of the latest
// Generate/mask run only, never any candidate tapped later and never
// a History entry. Pure math/planning here; studio.js owns canvases.

export const REVEAL_OPACITY_DEFAULT = 1;      // slider default 100%
export const REVEAL_FEATHER_DEFAULT = 12;     // px at result resolution
export const REVEAL_FEATHER_MAX = 64;

export function clampRevealOpacity(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return REVEAL_OPACITY_DEFAULT;
  return Math.min(1, Math.max(0, n));
}

export function clampRevealFeather(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return REVEAL_FEATHER_DEFAULT;
  return Math.min(REVEAL_FEATHER_MAX, Math.max(0, Math.round(n)));
}

// How much of the original shows at one pixel: painted mask value
// (0..255, white = reveal) scaled by the opacity slider (0..1).
export function revealAlpha(maskValue, opacity) {
  const m = Math.min(255, Math.max(0, Number(maskValue) || 0)) / 255;
  return m * clampRevealOpacity(opacity);
}

// Composite RGBA buffers: out = result·(1−a) + source·a per pixel,
// a = revealAlpha(mask, opacity). All buffers same pixel count;
// source must already be aligned to the result's size (the caller
// scales it — see planReveal). Returns `out` (allocated when omitted).
export function compositeRevealPixels(result, source, mask, opacity, out) {
  const n = mask.length;
  if (result.length < n * 4 || source.length < n * 4) {
    throw new Error('reveal composite: buffer smaller than mask');
  }
  const dst = out || new Uint8ClampedArray(n * 4);
  const op = clampRevealOpacity(opacity);
  for (let p = 0; p < n; p++) {
    const a = (Math.min(255, Math.max(0, mask[p])) / 255) * op;
    const i = p * 4;
    if (a <= 0) {
      dst[i] = result[i]; dst[i + 1] = result[i + 1];
      dst[i + 2] = result[i + 2]; dst[i + 3] = result[i + 3];
    } else if (a >= 1) {
      dst[i] = source[i]; dst[i + 1] = source[i + 1];
      dst[i + 2] = source[i + 2]; dst[i + 3] = source[i + 3];
    } else {
      const b = 1 - a;
      dst[i] = result[i] * b + source[i] * a;
      dst[i + 1] = result[i + 1] * b + source[i + 1] * a;
      dst[i + 2] = result[i + 2] * b + source[i + 2] * a;
      dst[i + 3] = result[i + 3] * b + source[i + 3] * a;
    }
  }
  return dst;
}

// Feather: separable box blur over mask values (0..255), radius in
// result pixels, edges clamped (a stroke at the frame edge feathers
// inward only — no dark rim from outside the image). Radius 0 is an
// exact copy. Two passes read as a soft gaussian-ish edge; the live
// canvas preview approximates this with ctx.filter blur, the commit
// flatten uses this exact math.
export function blurMaskValues(values, width, height, radius) {
  const r = clampRevealFeather(radius);
  let cur = Float32Array.from(values, v => Math.min(255, Math.max(0, v)));
  if (!r || width <= 0 || height <= 0) return cur;
  const pass = (src, horizontal) => {
    const dst = new Float32Array(src.length);
    const span = horizontal ? width : height;
    const lines = horizontal ? height : width;
    for (let line = 0; line < lines; line++) {
      let sum = 0;
      const at = k => horizontal ? src[line * width + k] : src[k * width + line];
      for (let k = -r; k <= r; k++) sum += at(Math.min(span - 1, Math.max(0, k)));
      for (let k = 0; k < span; k++) {
        const idx = horizontal ? line * width + k : k * width + line;
        dst[idx] = sum / (2 * r + 1);
        sum -= at(Math.min(span - 1, Math.max(0, k - r)));
        sum += at(Math.min(span - 1, Math.max(0, k + r + 1)));
      }
    }
    return dst;
  };
  for (let i = 0; i < 2; i++) cur = pass(pass(cur, true), false);
  return cur;
}

// Availability + size-mismatch decision, in one pure place.
//   boundPath     — the latest run's result path (null: no run yet,
//                   or the run had no input image to reveal)
//   previewedPath — what the canvas is showing now
//   source/result — {width, height} or null while still decoding
// Size rule (principled, documented in ARCHITECTURE.md): the result
// is often resized vs the source (size picker / detail crop), so a
// same-aspect source is scaled to the result frame — feature-aligned,
// exactly how the compare layers already stretch. A different aspect
// cannot align feature-to-feature, so reveal refuses with the sizes
// named rather than painting a misregistered original.
export function planReveal({ boundPath, previewedPath, source, result, noneMsg } = {}) {
  if (!boundPath) {
    return { ok: false, reason: 'none',
      msg: noneMsg || 'Reveal needs a fresh result — run Generate (with the working image as input) or a mask edit first; the original it reveals is the pre-run working image.' };
  }
  if (!previewedPath || previewedPath !== boundPath) {
    return { ok: false, reason: 'not-current',
      msg: 'Reveal only paints the latest run’s result — view that result again to reveal its original. Other candidates and History entries are not revealable.' };
  }
  if (!source || !result || !source.width || !result.width) {
    return { ok: false, reason: 'loading', msg: 'loading the original and result…' };
  }
  const sAspect = source.width / source.height;
  const rAspect = result.width / result.height;
  if (Math.abs(sAspect - rAspect) / rAspect > 0.005) {
    return { ok: false, reason: 'aspect',
      msg: `original is ${source.width}×${source.height} but the result is ` +
           `${result.width}×${result.height} — different shapes cannot align, so reveal is off for this result.` };
  }
  const scaled = source.width !== result.width || source.height !== result.height;
  return { ok: true, reason: 'ok', scaled,
    msg: scaled
      ? `Paint to reveal the original (scaled ${source.width}×${source.height} → ${result.width}×${result.height}); erase brings the result back. Commit flattens the mix into this result.`
      : 'Paint to reveal the original; erase brings the result back. Commit flattens the mix into this result.' };
}

// Commit gate: only a painted reveal on the bound, currently-viewed
// result may flatten. Discard needs no gate — it abandons the reveal
// mask and touches nothing (pinned by the studio wiring tests).
export function planRevealCommit({ boundPath, previewedPath, painted } = {}) {
  if (!boundPath || previewedPath !== boundPath) {
    return { ok: false, reason: 'not-current',
      msg: 'nothing to commit — the latest run’s result is not on the canvas' };
  }
  if (!painted) {
    return { ok: false, reason: 'blank',
      msg: 'paint the original back somewhere first — a blank reveal would commit the result unchanged' };
  }
  return { ok: true, reason: 'ok', msg: 'commit flattens the mix into this result' };
}
