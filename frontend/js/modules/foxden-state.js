// FoxDen form-state helpers (Task 5 addendum 2, 2026-10-14). Pure — no DOM —
// so node can test them. One shape serves both named presets and the
// auto-remembered `_last` composition.

// 'landscape' = 16:9, 'portrait' = 9:16 (names kept so saved presets and
// `_last` stay valid); '4:3' and '3:4' were added 2026-11-27.
const ASPECTS = ['landscape', 'portrait', 'square', '4:3', '3:4'];

// Stepped output sizes (issue #3, 2026-11-01). Each aspect keeps its ratio
// exactly across steps; step 1 is the pre-existing default size for every
// aspect, so old presets and the `_last` state keep their old dimensions.
// Steps are standard 16:9 / 4:3 / 1:1 sizes, smallest to largest; every
// aspect shares the same long sides (768/1024/1280/1536) and all dims are
// multiples of 16 (the backend snaps to 16).
export const SIZES = {
  landscape: [[768, 432], [1024, 576], [1280, 720], [1536, 864]],
  portrait: [[432, 768], [576, 1024], [720, 1280], [864, 1536]],
  square: [[768, 768], [1024, 1024], [1280, 1280], [1536, 1536]],
  '4:3': [[768, 576], [1024, 768], [1280, 960], [1536, 1152]],
  '3:4': [[576, 768], [768, 1024], [960, 1280], [1152, 1536]],
};

export function sizeFor(aspect, idx) {
  const list = SIZES[ASPECTS.includes(aspect) ? aspect : 'landscape'];
  const i = Number.isFinite(Number(idx)) ? Math.min(list.length - 1, Math.max(0, Math.trunc(Number(idx)))) : 1;
  return list[i];
}

// Optional fields (steps, input_image, size_idx) pass through untouched as
// soon as the form emits them — presets never need a
// migration when the form grows.
// Exact preset match for a recorded resolution: the (aspect, idx) whose
// dims EQUAL the record — restore must reproduce the render, not a lookalike.
// null when no preset matches (non-preset dims -> caller keeps a custom size).
export function matchSize(w, h) {
  for (const a of ASPECTS) {
    const list = SIZES[a];
    for (let i = 0; i < list.length; i++) {
      if (list[i][0] === w && list[i][1] === h) return { aspect: a, idx: i };
    }
  }
  return null;
}

// Nearest aspect for non-preset dims: the aspect whose preset ratio is
// closest to the record's (log distance, so 16:9 vs 9:16 don't alias).
export function nearestAspect(w, h) {
  const ratio = (Number(w) > 0 && Number(h) > 0) ? Number(w) / Number(h) : 1;
  let best = 'landscape', bestD = Infinity;
  for (const a of ASPECTS) {
    const [pw, ph] = SIZES[a][0];
    const d = Math.abs(Math.log(ratio / (pw / ph)));
    if (d < bestD) { bestD = d; best = a; }
  }
  return best;
}

export function normalizeState(raw) {
  const r = raw && typeof raw === 'object' ? raw : {};
  const num = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v));
  const lora = l => ({ name: String(l.name), strength_model: Number.isFinite(Number(l.strength_model)) ? Number(l.strength_model) : 1 });
  const out = {
    workflow: typeof r.workflow === 'string' ? r.workflow : '',
    prompt: typeof r.prompt === 'string' ? r.prompt : '',
    aspect: ASPECTS.includes(r.aspect) ? r.aspect : 'landscape',
    seed: num(r.seed),
    loras: Array.isArray(r.loras) ? r.loras.filter(l => l && l.name).map(lora) : [],
    suspended_loras: Array.isArray(r.suspended_loras) ? r.suspended_loras.filter(l => l && l.name).map(lora) : [],
    // ALWAYS present (interface law): default 1.0 = plain txt2img behavior.
    denoise: num(r.denoise) === null ? 1 : Math.min(1, Math.max(0, num(r.denoise))),
  };
  if (num(r.steps) !== null) out.steps = num(r.steps);
  if (num(r.size_idx) !== null) out.size_idx = Math.min(3, Math.max(0, Math.trunc(num(r.size_idx))));
  // Recorded resolution (2026-12-09 restore-resolution): provenance records
  // carry the render's actual width×height. Optional pass-through — states
  // without them (old presets, _last) keep the exact old shape.
  if (num(r.width) !== null && num(r.height) !== null) {
    out.width = Math.trunc(num(r.width));
    out.height = Math.trunc(num(r.height));
  }
  if (typeof r.input_image === 'string' && r.input_image) out.input_image = r.input_image;
  // Second reference + Scale toggle (2026-12-03): optional pass-through.
  // input_image2 is reference 2's ComfyUI input name (a recipe field);
  // scale_mode is the Scale segmented control ('rescale' | 'resize').
  // Present only when saved and valid — old presets and `_last` need no
  // migration, and the form's default (rescale) applies wherever absent.
  if (typeof r.input_image2 === 'string' && r.input_image2) out.input_image2 = r.input_image2;
  if (r.scale_mode === 'rescale' || r.scale_mode === 'resize') out.scale_mode = r.scale_mode;
  // Model/mode (studio wishlist §6a): the toggles a family was last used
  // with, so _last and presets restore them instead of resetting to the
  // first model / generate. Absent when never saved (old states).
  // Overall LoRA multiplier (2026-12-16): optional pass-through, clamped
  // 0..2; absent (old presets/_last, provenance reuse) means 1.0. Stored
  // only when ≠1 by collectState, so old shapes round-trip unchanged.
  if (num(r.lora_multiplier) !== null) {
    out.lora_multiplier = Math.min(2, Math.max(0, num(r.lora_multiplier)));
  }
  if (typeof r.model === 'string' && r.model) out.model = r.model;
  if (typeof r.edit === 'boolean') out.edit = r.edit;
  return out;
}

// A named preset saves the seed only when "lock seed" is ticked; otherwise the
// seed is left random (null) so applying the preset never pins an old seed.
export function presetState(state, lockSeed) {
  const s = normalizeState(state);
  if (!lockSeed) s.seed = null;
  return s;
}

// Seed-roll for Generate (2026-10-26, workorder fx-send-seed item 2).
// The lock checkbox beside the seed field governs generates:
//   locked   -> keep the typed seed across generates;
//   unlocked (default) -> a fresh random seed on EVERY generate.
// A locked-but-empty field rolls once — after that the field holds a
// value, so subsequent generates keep it. Non-numeric input never pins:
// it rolls, exactly as an empty field does. Range matches the dice
// button (0 .. 2^31), so locked and rolled seeds behave identically
// downstream.
export function nextSeed({ locked, current }) {
  const n = Number(current);
  if (locked && current !== '' && current !== null && current !== undefined
      && Number.isFinite(n)) return Math.trunc(n);
  return Math.floor(Math.random() * 2 ** 31);
}

// Trailing debounce with an immediate flush (used on tab-hide / page-hide so a
// sleeping tablet doesn't lose the last edit).
// 2026-10-17: wrap setTimeout/clearTimeout in arrow functions — storing them
// bare in the timers object unbinds them from Window, and calling
// timers.set(...) later throws "Can only call Window.setTimeout on instances
// of Window" (Safari) / "Illegal invocation" (Chrome).
export function debounce(fn, ms, timers = {
  set: (f, d) => setTimeout(f, d),
  clear: (t) => clearTimeout(t),
}) {
  let t = null;
  const run = (...a) => { if (t) timers.clear(t); t = timers.set(() => { t = null; fn(...a); }, ms); };
  run.flush = (...a) => { if (t) { timers.clear(t); t = null; } fn(...a); };
  run.pending = () => t !== null;
  return run;
}

// Rebuild the workflow <select> while preserving the user's current choice.
// The previous value MUST be captured BEFORE innerHTML is replaced:
// assigning innerHTML resets a <select> to its first option, and the
// Chunk A fix (2026-11-11) read prevWf AFTER the rebuild, so it always
// "preserved" klein — the exact snap-back it was meant to kill.
// wf is select-like: { value, innerHTML, options: [{value, disabled}] },
// so node tests can simulate the rebuild with a plain object.
export function rebuildSelectPreserving(wf, html, defaultWf) {
  const prev = wf.value;                       // capture BEFORE the rebuild
  wf.innerHTML = html;                         // resets value to first option
  const opts = [...wf.options];
  const stillValid = prev && opts.some(o => o.value === prev && !o.disabled);
  wf.value = stillValid ? prev : defaultWf;
  return wf.value;
}

export function cleanName(n) { return String(n || '').split(/\s+/).filter(Boolean).join(' ').slice(0, 60); }
