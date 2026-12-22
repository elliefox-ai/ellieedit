// FoxDen LoRA pin state (Task 5 addendum item 6, 2026-10-14). Pure — no DOM —
// so node can test it. Active pins are what /generate submits; suspended pins
// are parked with their strength so a render can be A/B'd with and without a
// LoRA without losing the value. The filter box only ever narrows the pick
// list; pins and the suspended tray are never filtered.

// Overall LoRA strength multiplier (2026-12-16, Alexander): ratios of
// listed strengths stay, the whole stack scales. 1 = normal, 0.5 halves
// every listed strength, 2 doubles. Listed values are never rewritten;
// effective = listed × multiplier, clamped to the backend-accepted
// ±5 range (foxden.py rejects strength_model outside -5..5).
export const LORA_MULT_MIN = 0, LORA_MULT_MAX = 2, LORA_MULT_STEP = 0.05;
export function clampMultiplier(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return 1;
  return Math.min(LORA_MULT_MAX, Math.max(LORA_MULT_MIN,
    Math.round(n / LORA_MULT_STEP) * LORA_MULT_STEP));
}
export function effectiveStrength(listed, mult) {
  const m = clampMultiplier(mult);
  const v = (Number.isFinite(Number(listed)) ? Number(listed) : 1) * m;
  return Math.min(5, Math.max(-5, v));
}
// "×0.80" normally; "×0.80 → 0.40" when the multiplier bites, so the
// submitted value is never hidden behind the listed one.
export function formatStrength(listed, mult) {
  const m = clampMultiplier(mult);
  const base = '×' + Number(listed).toFixed(2);
  return m === 1 ? base : `${base} → ${effectiveStrength(listed, m).toFixed(2)}`;
}

export function createPins() {
  const active = new Map();      // name -> strength (submitted)
  const suspended = new Map();   // name -> strength (parked)
  const clamp = v => Math.min(5, Math.max(-5, Number.isFinite(v) ? v : 1));
  return {
    active, suspended,
    pin(name, strength = 1) {
      suspended.delete(name);
      active.set(name, clamp(strength));
    },
    setStrength(name, strength) {
      if (active.has(name)) active.set(name, clamp(strength));
      else if (suspended.has(name)) suspended.set(name, clamp(strength));
    },
    suspend(name) {
      if (!active.has(name)) return;
      suspended.set(name, active.get(name));
      active.delete(name);
    },
    restore(name) {
      if (!suspended.has(name)) return;
      active.set(name, suspended.get(name));
      suspended.delete(name);
    },
    remove(name) { active.delete(name); suspended.delete(name); },
    // Segregation move (2026-12-22): rename pinned names in place,
    // preserving order and strength. A rename onto an already-pinned
    // name keeps the existing pin and drops the moved duplicate —
    // never two pins for one file. Returns how many pins renamed.
    renameAll(map) {
      let renamed = 0;
      for (const tray of [active, suspended]) {
        const entries = [...tray];
        tray.clear();
        for (const [name, v] of entries) {
          const next = map[name] || name;
          if (next !== name) renamed += 1;
          if (!tray.has(next)) tray.set(next, v);
        }
      }
      return renamed;
    },
    clear() { active.clear(); suspended.clear(); },
    // Submitted to the server: ACTIVE only, at effective strength
    // (listed × overall multiplier, clamped ±5). Default mult 1 keeps
    // the old shape exactly.
    payload(mult = 1) {
      return [...active].map(([name, v]) => ({ name, strength_model: effectiveStrength(v, mult) }));
    },
    // Recorded alongside so "Reuse settings" can restore the parked tray too.
    suspendedPayload() { return [...suspended].map(([name, strength_model]) => ({ name, strength_model })); },
    // Faithful restore from a recent entry (older entries have no suspended list).
    restoreFrom(loras, suspendedLoras) {
      active.clear(); suspended.clear();
      for (const l of loras || []) active.set(l.name, clamp(l.strength_model));
      for (const l of suspendedLoras || []) if (!active.has(l.name)) suspended.set(l.name, clamp(l.strength_model));
    },
    // Pick list: filter narrows it; anything already pinned/parked is shown
    // above, so it is not repeated here.
    pickList(all, query) {
      const q = (query || '').trim().toLowerCase();
      return all.filter(n => !active.has(n) && !suspended.has(n) && (!q || n.toLowerCase().includes(q)));
    },
    count() { return active.size; },
  };
}
