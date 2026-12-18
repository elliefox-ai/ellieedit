// Studio batch 2026-12-18 item 1: History tab with Candidates.
// Landed renders enter History (the stack) without promoting — the
// one-entry bug was push-on-promote-only while the candidate strip
// replaced itself every run. Pure stack behavior + source pins
// (no browser in this environment).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  createStack, pushRender, selectEntry, MAX_STACK_ENTRIES,
} from '../../frontend/js/modules/update-stack.js';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const studio = readFileSync(join(root, 'js/modules/studio.js'), 'utf8');

test('multi-round landed renders accumulate; source never moves', () => {
  let s = createStack({ url: 'u0', name: 'orig.png', path: 'orig.png' });
  // Three rounds, no promote: each landed render pushes, parent is
  // the run source (index 0), idx views the newest.
  for (const n of ['a.png', 'b.png', 'c.png']) {
    s = pushRender(s, { url: 'u' + n, name: n, path: n });
    assert.equal(s.sourceIdx, 0, 'next run still renders from the original');
  }
  assert.equal(s.entries.length, 4, 'history is multi-entry');
  assert.deepEqual(s.parents, [null, 0, 0, 0]);
  assert.equal(s.idx, 3);
  // Batch: parents stay the source, idx can land on the first of the batch.
  s = pushRender(s, { url: 'ud', name: 'd.png', path: 'd.png' });
  s = pushRender(s, { url: 'ue', name: 'e.png', path: 'e.png' });
  s = selectEntry(s, 4);
  assert.deepEqual(s.parents.slice(4), [0, 0]);
  assert.equal(s.idx, 4);
});

test('cap 50: oldest non-original falls off, original pinned', () => {
  let s = createStack({ url: 'u0', name: 'orig.png', path: 'orig.png' });
  for (let i = 1; i <= 60; i++) {
    s = pushRender(s, { url: 'u' + i, name: `r${i}.png`, path: `r${i}.png` });
  }
  assert.equal(s.entries.length, MAX_STACK_ENTRIES);
  assert.equal(MAX_STACK_ENTRIES, 50);
  assert.equal(s.entries[0].path, 'orig.png', 'original never dropped');
  assert.equal(s.entries[1].path, 'r12.png', 'oldest renders fell off');
  assert.equal(s.entries.at(-1).path, 'r60.png');
});

test('drawer tabs swap Candidates / History bodies', () => {
  assert.match(studio, /data-strip-tab="candidates"/);
  assert.match(studio, /data-strip-tab="history"/);
  assert.match(studio, /data-id="hist-strip"/);
  assert.match(studio, /\.st-strip\.st-tab-history \.st-cands \{ display: none; \}/);
  assert.match(studio, /\.st-strip:not\(\.st-tab-history\) \.st-histstrip \{ display: none; \}/);
  assert.match(studio, /function setStripTab\(tab, expand\)/);
  assert.match(studio, /el\.history\.addEventListener\('click', \(\) => setStripTab\('history', true\)\)/);
  assert.ok(!studio.includes('historyoverlay'), 'bottom-sheet history retired');
});

test('landed recording wired into generate + mask, dedupe by path', () => {
  assert.match(studio, /function recordLandedInHistory\(list\)/);
  assert.match(studio, /recordLandedInHistory\(collected\);/);
  assert.match(studio, /recordLandedInHistory\(\[cand\]\);/);
  assert.match(studio, /stack\.entries\.some\(en => en\.path === c\.path\)/);
  assert.match(studio, /WHY History held one/);
});

test('thumb click = stage takeover, cycle, Esc back, set as working', () => {
  assert.match(studio, /b\.addEventListener\('click', \(\) => openHistoryEntry\(row\.index\)\)/);
  assert.match(studio, /function openHistoryEntry\(index\)/);
  assert.match(studio, /function cycleHistory\(dir\)/);
  assert.match(studio, /data-id="hist-prev"[^>]*>‹</);
  assert.match(studio, /data-id="hist-next"[^>]*>›</);
  assert.match(studio, /⬇ Set as working image/);
  assert.match(studio, /el\['hist-set'\]\.addEventListener/);
  assert.match(studio, /e\.key === 'Escape'.*closeHistoryView\(true\)/s);
  assert.match(studio, /e\.key === 'ArrowLeft'.*cycleHistory\(-1\)/s);
  assert.match(studio, /e\.key === 'ArrowRight'.*cycleHistory\(1\)/s);
  // Takeover targets stay thumb-sized.
  assert.match(studio, /\.st-histview button \{ min-height: 44px; min-width: 44px; \}/);
  assert.match(studio, /\.st-histbar button \{ min-height: 44px; \}/);
});

test('vanished temp entries marked honestly, cycle skips them', () => {
  assert.match(studio, /⚠ temp file gone/);
  assert.match(studio, /b\.disabled = !!e\.missing;/);
  assert.match(studio, /if \(!stack\.entries\[i\]\.missing\) \{ openHistoryEntry\(i\); return; \}/);
  assert.match(studio, /im\.addEventListener\('error'/);
});
