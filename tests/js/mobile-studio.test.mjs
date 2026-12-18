// Mobile Studio two-mode (2026-12-17) — string pins for the ≤900px
// canvas/controls arrangement. No browser in this VM, so these pin
// the source: mode rules must live under @media (max-width: 900px),
// desktop CSS must carry no mode selectors, and the toggle must be
// a class switch with no DOM moves (mount-once wiring).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'frontend');
const studio = readFileSync(join(root, 'js/modules/studio.js'), 'utf8');
const css = studio.split('<style>')[1].split('</style>')[0];
const mqAt = css.indexOf('@media (max-width: 900px)');
assert.ok(mqAt >= 0, 'studio has a 900px media query');
const desktopCss = css.slice(0, mqAt).replace(/\/\*[\s\S]*?\*\//g, ''); // selectors, not comments
const mq = css.slice(mqAt);

test('toggle: mode bar markup, labels, class switch, no reparenting', () => {
  assert.match(studio, /class="st-root st-mode-canvas"/); // canvas is the phone default
  assert.match(studio, /<div class="st-modebar">/);
  assert.match(studio, /data-id="mode-toggle" aria-pressed="false"[^>]*>🎛 Controls</);
  assert.match(studio, /data-id="mode-prompt"[^>]*>✎ Prompt</);
  assert.match(studio, /data-id="mode-history"[^>]*>🕘 History</);
  assert.match(studio, /el\['mode-toggle'\]\.textContent = controls \? '🖼 Canvas' : '🎛 Controls'/);
  assert.match(studio, /root\.classList\.toggle\('st-mode-controls', controls\)/);
  assert.match(studio, /root\.classList\.toggle\('st-mode-canvas', !controls\)/);
  // State preservation is structural: the toggle moves no nodes.
  const fn = studio.split('function setMobileMode')[1].split("el['mode-toggle'].addEventListener")[0];
  assert.doesNotMatch(fn, /appendChild|insertBefore|replaceChildren|innerHTML|remove\(\)/);
  // Companions dispatch to the existing mounted controls.
  assert.match(studio, /el\['mode-prompt'\]\.addEventListener\('click', \(\) => el\.promptfab\.click\(\)\)/);
  assert.match(studio, /el\['mode-history'\]\.addEventListener\('click', \(\) => el\.history\.click\(\)\)/);
  // Thumb-reachable bar in both modes, ≥44px targets.
  assert.match(mq, /\.st-modebar \{ display: flex;/);
  assert.match(mq, /\.st-modebar button \{ min-height: 48px;/);
  assert.match(mq, /\.st-root\.st-mode-controls \[data-id=mode-prompt\] \{ display: none; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \[data-id=mode-history\] \{ display: none; \}/);
});

test('canvas mode contents: loop only, pinned actions, slim strip, drawer overlay', () => {
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-stagecol \{ order: 1; flex: 1 1 auto; min-height: 0; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-frame \{ max-width: 100%; max-height: 100%; \}/);
  // Generate verb trimmed to the input select rows.
  assert.match(mq, /\.st-root\.st-mode-canvas \[data-panel="generate"\] > \* \{ display: none; \}/);
  assert.match(mq, /\[data-panel="generate"\] > select\[data-id=wf\] \{\s+display: block; min-height: 40px; flex: 1 1 150px; width: auto; \}/);
  assert.match(mq, /\[data-id=segrow\]:not\(\[hidden\]\)/);
  assert.match(mq, /\[data-id=promptmode-row\] \{\s+display: flex; margin: 0; flex: 0 1 auto; \}/);
  // Compact save row pinned in rail actions; Save All is controls-only.
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-railactions \{ padding: 8px 12px; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-saveall-toggle \{ display: none; \}/);
  assert.doesNotMatch(mq, /st-mode-controls \.st-saveall-toggle \{ display: none/);
  // Header consolidation: no banner row in Studio; queue header
  // piece + chips glance reachable in both modes, header wraps.
  assert.ok(!studio.includes('data-id="queue-banner"'), 'no banner row');
  assert.doesNotMatch(mq, /wt-queuesavepanel[^{]*\{[^}]*display: none/);
  assert.doesNotMatch(mq, /wt-queuehead[^{]*\{[^}]*display: none/);
  assert.match(mq, /\.st-striphead \{ flex-wrap: wrap; \}/);
  assert.match(mq, /\.wt-queuehead button,\s+\.st-pushbtn,/);
  // Slim strip; tap-preview / ⬇-promote handlers untouched.
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-cand img \{ height: 52px; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-cands \{ min-height: 64px; padding-right: 88px; \}/);
  assert.match(studio, /tap ⬇ in the Candidates header to use it/);
  // Prompt drawer: fixed overlay in canvas, slides, never resizes image.
  assert.match(mq, /\.st-root\.st-mode-canvas:not\(\.st-immersive\) \.st-promptdrawer \{/);
  assert.match(mq, /visibility: hidden; transform: translateY\(calc\(100% \+ 84px\)\)/);
  assert.match(mq, /\.st-promptdrawer\.open \{\s+visibility: visible; transform: translateY\(0\); pointer-events: auto; \}/);
  // Generate hitbox (2026-12-18): no floating fab over the pinned
  // Generate in canvas mode — immersive only.
  assert.doesNotMatch(mq, /^\s*\.st-genfab \{ display: grid; \}/m);
  assert.doesNotMatch(mq, /bottom: calc\(76px/);
  assert.match(studio, /\.st-root\.st-immersive \.st-genfab \{ display: grid; \}/);
  assert.match(mq, /\.st-root\.st-mode-controls:not\(\.st-immersive\) \.st-genfab \{ display: none; \}/);
  // Invisible layers never intercept: closed sheet, toasts, drawer.
  assert.match(studio, /\.st-loraoverlay\.open \{ transform: translateY\(0\); pointer-events: auto; \}/);
  assert.match(studio, /pointer-events: none; \}\s*\.st-toast\.show/);
});

test('controls mode contents: full menu scroll, stage hidden, save panel pinned', () => {
  // Header consolidation: controls keeps the candidates header row
  // (Save ▾ / ⬇ / queue info reachable), canvas + slots hidden.
  assert.match(mq, /\.st-root\.st-mode-controls:not\(\.st-immersive\) \.st-stagecol \{\s+display: flex; flex: 0 0 auto; order: 2; \}/);
  assert.match(mq, /st-mode-controls:not\(\.st-immersive\) \.st-canvasarea,/);
  assert.match(mq, /\.st-root\.st-mode-controls \.st-rail \{ flex: 1; min-height: 0;/);
  assert.match(mq, /\.st-root\.st-mode-controls \.st-railbody \{ flex: 1; overflow-y: auto;/);
  // No nested-scroll trap: LoRA sections uncap in controls.
  assert.match(mq, /\.st-root\.st-mode-controls \.st-lsec-b \{ max-height: none; overflow-y: visible; \}/);
  // Nothing in the menu is display:none'd by controls mode.
  assert.doesNotMatch(mq, /st-mode-controls \[data-panel/);
  // Full save panel incl. Save All toggle stays (only queue mode hides it).
  assert.match(studio, /\.st-railactions\.st-queue-mode > \.st-saveall-toggle \{ display: none; \}/);
});

test('verb tabs both modes; mask brush kit + provenance in canvas', () => {
  assert.doesNotMatch(mq, /st-verbswitch[^{]*\{[^}]*display: none/);
  assert.match(mq, /\.st-root\.st-mode-canvas \[data-panel="mask"\] > \* \{ display: none; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \[data-panel="mask"\] > \[data-id=mask\] \{ display: block; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \[data-id=brush\] \{ min-height: 44px; \}/);
  assert.match(mq, /st-railbody:has\(\[data-panel="provenance"\]:not\(\[hidden\]\)\) \{\s+padding-bottom: 12px; \}/);
});

test('desktop unchanged: no mode selectors above the breakpoint', () => {
  assert.doesNotMatch(desktopCss, /st-mode-(canvas|controls)/);
  assert.match(desktopCss, /\.st-modebar \{ display: none; \}/);
  assert.match(desktopCss, /\.st-rail \{ flex: 0 0 330px;/);
  assert.match(desktopCss, /\.st-stagecol \{ flex: 1; display: flex; flex-direction: column;/);
  assert.match(desktopCss, /\.st-frame img \{ display: block; max-width: min\(100%, 1100px\); max-height: 60vh;/);
  // fitFrame: real canvas box in canvas mode, no fit while controls hides stage.
  // CSS data-id selectors stay unquoted (fake-DOM materializer trap).
  assert.doesNotMatch(css, /\[data-id="/);
  assert.match(studio, /if \(!immersive && colMode && root\.classList\.contains\('st-mode-controls'\)\) return;/);
  assert.doesNotMatch(studio, /window\.innerHeight \* 0\.26/);
});

test('candidates drawer: header always, slots collapse, state remembered/shared', () => {
  // Markup: toggle + mini thumbs + Save all in the header (Save all
  // reachable collapsed and expanded alike).
  assert.match(studio, /data-id="cand-toggle" class="st-candtoggle" aria-expanded="false"/);
  assert.match(studio, /data-id="cand-minis"/);
  assert.match(studio, /\.st-strip\.st-cand-collapsed \.st-cands,\s*\n\s*\.st-strip\.st-cand-collapsed \.st-histstrip \{ display: none; \}/);
  assert.match(studio, /\.st-strip:not\(\.st-cand-collapsed\) \.st-candminis,\s*\n\s*\.st-strip\.st-tab-history \.st-candminis \{ display: none; \}/);
  // Remembered explicit choice; run arrival expands only without one.
  assert.match(studio, /ellieedit\.studio\.candidatesDrawer/);
  assert.match(studio, /candDrawerOpen\(candDrawerStored, 0\)/);
  assert.match(studio, /noteCandidatesArrived\(\);\s*\n\s*renderCandidates\(\);/);
  // Mostly collapsed: a landed run never auto-expands the drawer.
  assert.doesNotMatch(studio, /noteCandidatesArrived\(\) \{[^}]*candDrawerIsOpen = true/);
  // Mini thumbs preview only — same handler as slot taps; ⬇ promotes.
  assert.match(studio, /b\.addEventListener\('click', \(\) => previewCandidate\(c\)\)/);
  assert.match(studio, /d\.addEventListener\('click', \(\) => previewCandidate\(c\)\)/);
  // Canvas composes: header targets back to 44px, slim strip expanded.
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-candtoggle,/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-cand img \{ height: 52px; \}/);
  // WORKFLOW first label no longer clips under the railbody edge.
  assert.match(studio, /\.st-verbpanel > label:first-child \{ margin-top: 2px; \}/);
});

test('canvas image-first budget: stage before rail, no page scroll (2026-12-17 screenshot)', () => {
  // Order: stage first, rail after — the rail-above-stage stack
  // that buried the image cannot return.
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-stagecol \{ order: 1;/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-rail \{ order: 2; flex: 0 1 auto; max-height: 44dvh;/);
  assert.doesNotMatch(mq, /st-mode-canvas \.st-rail \{[^}]*max-height: none/);
  // No-scroll chain: root clips, main min-height 0, rail body and
  // actions scroll internally instead of pushing the stage out.
  assert.match(mq, /\.st-root\.st-mode-canvas \{ overflow: hidden; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-main \{ min-height: 0; overflow: hidden; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-railbody \{ padding: 0 12px; flex: 1 1 auto;\s+min-height: 0; overflow-y: auto; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-railactions \{ flex: 0 1 auto; overflow-y: auto; \}/);
  // Image shrinks to its box; mode bar pinned; header slim.
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-frame img \{ max-height: 100%; object-fit: contain; \}/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-modebar \{ position: sticky; bottom: 0;/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-head h1 \{ display: none; \}/);
  // Compact inline control rows, not four stacked rows.
  assert.match(mq, /\[data-panel="generate"\]:not\(\[hidden\]\) \{\s+display: flex; flex-wrap: wrap;/);
  assert.match(mq, /\[data-panel="generate"\] > label:first-child \{ display: none; \}/);
  // Queue header piece + candidates header stay reachable in canvas.
  assert.doesNotMatch(mq, /wt-queuehead[^{]*\{[^}]*display: none/);
  assert.match(mq, /\.st-root\.st-mode-canvas \.st-strip \{ flex: 0 0 auto; \}/);
  // Controls mode untouched by the budget.
  assert.match(mq, /\.st-root\.st-mode-controls \.st-rail \{ flex: 1; min-height: 0; max-height: none; \}/);
});
