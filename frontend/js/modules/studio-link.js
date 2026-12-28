// Studio Generate↔Mask link toggles (2026-12-27, Alexander).
// Pure — no DOM — so node can test it.
//
// Until now the LoRA stack was ONE shared stack between verbs
// (2026-12-18) while the prompts were always separate. Alexander
// asked for small link toggles, default OFF: each verb keeps its
// own LoRA stack (pins + paused tray + overall multiplier) and its
// own prompt; with a link ON, switching verbs copies the verb you
// are leaving onto the verb you enter, so the two stay consistent
// in both directions. Turning a link ON syncs immediately from
// the current verb. OFF = full isolation, no behavior change from
// separate stacks/prompts. Toggle states persist in localStorage
// (per browser, the candidates-drawer pattern).

export const LINK_LORAS_KEY = 'ellieedit.studio.linkLoras';
export const LINK_PROMPT_KEY = 'ellieedit.studio.linkPrompt';

function defStorage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

export function loadLink(key, storage = defStorage()) {
  try { return !!storage && storage.getItem(key) === '1'; } catch { return false; }
}

export function saveLink(key, on, storage = defStorage()) {
  try { if (storage) storage.setItem(key, on ? '1' : '0'); } catch { /* private mode */ }
}

// Copy one pins tray onto another: active (listed strengths, order
// preserved) + suspended. Payload at multiplier 1 carries the
// LISTED values — the multiplier itself syncs separately.
export function copyPins(src, dst) {
  dst.restoreFrom(src.payload(), src.suspendedPayload());
}

const isLinkVerb = v => v === 'generate' || v === 'mask';

// The sync at a verb switch (or at toggle-on, from === current
// verb, to === the other). State shape, owned by studio.js:
//   { pins: {generate, mask}, mult: {generate, mask},
//     prompt: {generate, mask}, linkLoras, linkPrompt }
// Mutates the destination side only; returns what synced so the
// caller knows whether to repaint / write the prompt field back.
// Provenance is not a link verb: switching to/from it syncs
// nothing (the stacks/prompts it would copy are untouched there).
export function syncOnSwitch(state, from, to) {
  const done = { loras: false, prompt: false };
  if (!isLinkVerb(from) || !isLinkVerb(to) || from === to) return done;
  if (state.linkLoras) {
    copyPins(state.pins[from], state.pins[to]);
    state.mult[to] = state.mult[from];
    done.loras = true;
  }
  if (state.linkPrompt) {
    state.prompt[to] = state.prompt[from];
    done.prompt = true;
  }
  return done;
}
