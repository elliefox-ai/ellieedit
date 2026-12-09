// LoRA strength slider mapping (2026-12-09). Pure — no DOM — so node can
// test it. Modern LoRAs are tuned past strength 2, so the slider's travel
// is split: positions |p| ≤ 0.8 map linearly to [0, 2] (the familiar range
// keeps 80% of the travel), |p| > 0.8 compresses 2→5 into the remaining
// 20%, mirrored for the negative side. Monotonic, symmetric, exact at the
// breakpoints (0 → 0, ±0.8 → ±2, ±1 → ±5). The two functions are exact
// inverses: a numeric input sets the value, the thumb jumps to the mapped
// position.

const BREAK = 0.8;                 // position where the slope changes
const V_BREAK = 2;                 // value at the breakpoint
const V_MAX = 5;                   // value at full travel
const INNER_SLOPE = V_BREAK / BREAK;                   // 2.5 per unit pos
const OUTER_SLOPE = (V_MAX - V_BREAK) / (1 - BREAK);   // 15 per unit pos

export function sliderPosToValue(p) {
  p = Math.min(1, Math.max(-1, Number(p) || 0));
  if (p === 0) return 0;
  const a = Math.abs(p), s = p < 0 ? -1 : 1;
  if (a >= 1) return s * V_MAX;
  if (a <= BREAK) return s * INNER_SLOPE * a;
  return s * (V_BREAK + OUTER_SLOPE * (a - BREAK));
}

export function valueToSliderPos(v) {
  v = Math.min(V_MAX, Math.max(-V_MAX, Number.isFinite(v) ? v : 0));
  if (v === 0) return 0;
  const a = Math.abs(v), s = v < 0 ? -1 : 1;
  if (a >= V_MAX) return s * 1;
  if (a <= V_BREAK) return s * (a / INNER_SLOPE);
  return s * (BREAK + (a - V_BREAK) / OUTER_SLOPE);
}
