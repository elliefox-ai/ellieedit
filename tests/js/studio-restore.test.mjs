// Restore-resolution + restore-report regression (2026-12-09).
// Pure-module tests: recorded width×height mapping (matchSize/nearestAspect),
// normalizeState pass-through, restoreReport one-line builder.
import assert from 'node:assert/strict';
import { matchSize, nearestAspect, normalizeState, sizeFor } from '../../frontend/js/modules/foxden-state.js';
import { restoreReport } from '../../frontend/js/modules/studio-state.js';

let fails = 0;
function eq(actual, expected, msg) {
  try { assert.deepEqual(actual, expected); console.log(`  ok: ${msg}`); }
  catch (e) { fails++; console.error(`  FAIL: ${msg}\n    ${e.message}`); }
}

// ── matchSize: exact preset dims -> (aspect, idx) ──
eq(matchSize(1024, 576), { aspect: 'landscape', idx: 1 }, 'preset dims landscape idx1');
eq(matchSize(1536, 864), { aspect: 'landscape', idx: 3 }, 'preset dims landscape idx3');
eq(matchSize(576, 1024), { aspect: 'portrait', idx: 1 }, 'preset dims portrait idx1');
eq(matchSize(1024, 1024), { aspect: 'square', idx: 1 }, 'preset dims square idx1');
eq(matchSize(1024, 768), { aspect: '4:3', idx: 1 }, 'preset dims 4:3 idx1');
eq(matchSize(1216, 832), null, 'non-preset dims -> null (custom path)');
eq(matchSize(0, 576), null, 'zero width -> null');

// every (aspect, idx) preset round-trips through matchSize
{
  const ASPECTS = ['landscape', 'portrait', 'square', '4:3', '3:4'];
  let all = true;
  for (const a of ASPECTS) {
    for (let i = 0; i < 4; i++) {
      const [w, h] = sizeFor(a, i);
      const m = matchSize(w, h);
      if (!m || m.aspect !== a || m.idx !== i) { all = false; console.error(`    miss ${a}#${i} ${w}x${h} -> ${JSON.stringify(m)}`); }
    }
  }
  eq(all, true, 'all 20 presets round-trip');
}

// ── nearestAspect: closest preset ratio for non-preset dims ──
eq(nearestAspect(1216, 832), '4:3', '3:2-ish dims -> nearest is 4:3');
eq(nearestAspect(1344, 576), 'landscape', 'wide dims -> landscape');
eq(nearestAspect(576, 1344), 'portrait', 'tall dims -> portrait');
eq(nearestAspect(1000, 1000), 'square', '1:1 dims -> square');

// ── normalizeState width/height pass-through ──
{
  const st = normalizeState({ width: 1216, height: 832 });
  eq([st.width, st.height], [1216, 832], 'recorded dims pass through');
  eq('width' in normalizeState({}), false, 'no dims -> absent (backwards compat shape)');
  eq('width' in normalizeState({ width: 'junk', height: 832 }), false,
    'partial junk dims -> both absent (never half-applied)');
  const st2 = normalizeState({ width: 1000.7, height: 832.2 });
  eq([st2.width, st2.height], [1000, 832], 'fractional dims truncate');
}

// ── restoreReport ──
eq(restoreReport({ prompt: 'a cat', seed: 1234, loras: [] }, []),
  'Restored: prompt, seed 1234', 'success line with seed');
eq(restoreReport({ prompt: '', seed: null, loras: [] }, []),
  'Restored: seed: random (not recorded)', 'null seed -> random (not recorded), still success');
eq(restoreReport({ prompt: 'x', seed: 5, loras: [{ name: 'a' }, { name: 'b' }, { name: 'c' }, { name: 'd' }] }, []),
  'Restored: prompt, seed 5, 4 LoRAs', 'LoRA count pluralized');
eq(restoreReport({ prompt: 'x', seed: 5, loras: [{ name: 'a' }] }, []),
  'Restored: prompt, seed 5, 1 LoRA', 'single LoRA singular');
eq(restoreReport({ prompt: 'x', seed: 5, loras: [] }, ['input image (file missing)']),
  "Restored: prompt, seed 5 · couldn't apply: input image (file missing)",
  'failure appended after ·');
eq(restoreReport({ prompt: '', seed: null, loras: [] }, ['input image (file missing)']),
  "Restored: seed: random (not recorded) · couldn't apply: input image (file missing)",
  'failure after not-recorded seed');
eq(restoreReport({ prompt: 'x', seed: 5, width: 1216, height: 832, loras: [] }, []),
  'Restored: prompt, seed 5, 1216×832', 'recorded dims listed when present');
eq(restoreReport({ prompt: '', seed: 3, loras: [] }, []),
  'Restored: seed 3', 'no failures -> no failure clause');
eq(restoreReport({ prompt: '', seed: null, loras: [], workflow: 'klein-4b', steps: 20 }, []),
  'Restored: seed: random (not recorded)', 'fields without a report rule stay unlisted');

if (fails) {
  console.error(`${fails} failure(s)`);
  process.exit(1);
}
console.log('ALL PASS');
