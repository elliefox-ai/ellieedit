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
