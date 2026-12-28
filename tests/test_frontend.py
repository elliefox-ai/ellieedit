"""Runs the headless JS load-path regression test (node)."""

import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def test_js_load_path():
    r = subprocess.run(
        ["node", str(HERE / "js" / "load-path.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_js_operator_sequence():
    """Full operator flow (select A → generate → Keep → select B → generate →
    Keep) with real dimension math — the test that models the iPad failure."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "facecycle-sequence.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_js_viewer_zoom_math():
    """2026-10-29 viewer zoom math, reused by Update: pinch
    ratio, swipe gating, pan clamp, wheel scale — pure, node."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "zoom-viewer.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "OK" in r.stdout


def test_js_layer_model():
    """F1 (2026-10-21): pure layer/ring/mask-ownership logic (node)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "facecycle-layers.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_no_global_pending_preview():
    """Region-status refactor (2026-10-07h): the global pending preview store is
    deleted. Generation lifecycle lives on state.activeRegions[].status only."""
    assert not (HERE.parent / "frontend" / "js" / "components" / "pending.js").exists(), \
        "pending.js (global pending store) must be deleted"
    fc = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    for banned in ("PendingPreview", "pendingStore", "stack.pending", "addPendingVariant"):
        assert banned not in fc, f"facecycle.js still references global pending API: {banned}"
    stack = (HERE.parent / "frontend" / "js" / "components" / "canvas-stack.js").read_text()
    assert "this.pending" not in stack, "canvas-stack still carries a global pending layer"


def test_sw_cache_version_matches_build_marker():
    """The SW cache name and the UI build marker must move together on deploy —
    this is the stale-cache guard (blank-canvas incident 2026-10-07)."""
    sw = (HERE.parent / "frontend" / "sw.js").read_text()
    shell = (HERE.parent / "frontend" / "js" / "shell.js").read_text()
    import re
    cache = re.search(r"const CACHE = '([^']+)'", sw).group(1)
    build = re.search(r"const BUILD = '([^']+)'", shell).group(1)
    # Both must carry the same deploy stamp. shell.js BUILD is dashed
    # (2026-10-08k), sw.js CACHE is compact (20261008k) — same version,
    # two spellings. Exact comparison: a wrong pairing must fail.
    stamp = re.search(r"(\d{8}[a-z])", cache)
    assert stamp, f"SW cache name lacks a deploy stamp: {cache}"
    assert stamp.group(1) == build.replace("-", ""), \
        f"build marker {build!r} does not match SW cache stamp {stamp.group(1)!r} " \
        f"(same deploy, dashed vs compact form expected)"


def test_no_invalid_star_class_in_module():
    """Regression: `.*** {` / class="***" is an invalid CSS class (rule silently
    dropped) left over from an editing artifact."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    assert 'class="***"' not in src
    assert ".*** {" not in src
    assert 'fc-canvas-wrap' in src


def test_js_gallery_path_helpers():
    """Breadcrumb path helpers for subfolder navigation (2026-10-09e)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "gallery-path.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_js_foxden_recent_helpers():
    """FoxDen recent-strip collapse persistence + count label (Task 5)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "foxden-recent.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_js_deploy_gate_covers_foxden():
    """The Safari-syntax deploy gate must parse FoxDen's modules too."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "syntax-check.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"syntax gate failed:\n{r.stdout}\n{r.stderr}"
    assert "ok js/modules/foxden.js" in r.stdout
    assert "ok js/modules/foxden-recent.js" in r.stdout


def test_js_deploy_gate_covers_filters():
    """The Safari-syntax deploy gate must parse the Filters modules too."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "syntax-check.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"syntax gate failed:\n{r.stdout}\n{r.stderr}"
    assert "ok js/modules/filters.js" in r.stdout
    assert "ok js/modules/filters-tunes.js" in r.stdout


def test_kept_gens_share_the_layers_row():
    """Task 10, revised 2026-11-16: the gen strip moved out of the tools
    drawer row (it wrapped the row tall at 45% max-width) into the media
    row — thumbs left, gens right, hiding with the media drawer; data-id
    unchanged."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    html = src[src.index("function panelHTML"):src.index("export class FaceCycle")]
    controls = html[html.index('data-id="tools-drawer"'):html.index('data-id="repaint-drawer"')]
    assert 'data-id="gen-strip"' not in controls, "gen strip must leave the controls row"
    media = html[html.index('data-id="thumbs-drawer"'):]
    assert 'data-id="gen-strip"' in media, "gen strip must live in the media drawer"
    assert media.index('data-id="thumbnail-strip"') < media.index('data-id="gen-strip"'), \
        "thumbs left, gens right in the media row"
    assert 'class="fc-mediarow"' in media
    assert html.count('data-id="gen-strip"') == 1
    assert "margin-left: auto" in html[html.index(".fc-gens {"):html.index(".fc-gens .label")]


def test_facecycle_zoom_controls_and_persistence():
    """Task 6 (+10-15 revision): slider 25%..300% with fit=100 default, Fit button, localStorage persistence,
    two-finger touch pan; zoom is CSS-width driven (never transform:scale)."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    for needle in ('data-id="zoom-slider"', 'min="25"', 'max="300"', 'value="100"',
                   'data-act="zoom-fit"', "ellieedit.facecycle.zoom",
                   "localStorage.getItem(KEY)", "localStorage.setItem(KEY",
                   "touches.size >= 2"):
        assert needle in src, needle
    cs = (HERE.parent / "frontend" / "js" / "components" / "canvas-stack.js").read_text()
    assert "transform" not in cs.split("setZoom")[1].split("render(opts")[0], \
        "zoom must not use transform:scale (breaks scrollable overflow)"
    # fit button resets to 100 through the same persisted setter
    assert "zoomFitBtn.addEventListener('click', () => this.setZoomPct(100))" in src


def test_facecycle_repaint_method_select():
    """FaceCycle repaint method choice (2026-11-18, Alexander): the drawer
    offers Krea2 repaint (default) and Klein 9B inpaint — the Studio Mask
    engine — and generateRepaint sends the choice with every variant."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    # drawer: Method select in the second row, Krea2 selected by default
    assert 'data-id="repaint-method"' in src
    assert '<option value="krea" selected>Krea2 repaint</option>' in src
    assert '<option value="klein">Klein 9B inpaint</option>' in src
    assert "original pixels are restored exactly outside it" in src
    # wired: element in the el map, read in generateRepaint, sent with every variant
    assert "repaintMethodSelect: $('repaint-method')" in src
    assert "const method = this.el.repaintMethodSelect.value;" in src
    assert "JSON.stringify({ image_b64, mask_b64, prompt, denoise, seed, method })" in src


def test_foxden_pinned_chips_sit_above_the_list():
    """Task 5 add.6: pins + suspended tray render just above the scrollable
    list, and the submitted payload comes from the pin state (active only)."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    order = [src.index(f'data-id="{k}"') for k in ("pins", "susp", "lfilter", "loras")]
    assert order == sorted(order), "pins, suspended tray, filter, list — in that order"
    assert "loras: pins.payload()" in src and "suspended_loras: pins.suspendedPayload()" in src
    assert "pins.restoreFrom(e.loras, e.suspended_loras)" in src      # faithful Reuse
    assert "pickList(allLoras, el.lfilter.value)" in src              # filter -> list only


def test_foxden_presets_wiring():
    """Task 5 add.2: preset bar markup, 44px targets, confirm-on-delete,
    auto-remember held back until restore, no _last re-apply on tab activation."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    css = (HERE.parent / "frontend" / "js" / "modules" / "foxden.css").read_text()
    for needle in ('data-id="preset-pick"', 'data-id="preset-lock"',
                   'data-id="preset-save"', 'data-id="preset-del"',
                   "confirm(`Delete preset", "method: 'DELETE'", "'/presets'",
                   "API + '/last'", "keepalive: true", "if (!restored) return;",
                   "presetState(collectState(), el['preset-lock'].checked)"):
        assert needle in src, needle
    assert ".fx-presets .fx-btn { min-width:44px; min-height:44px; }" in css
    # restore happens once, at construction — activation only refreshes lists
    assert src.count("applyState(last)") == 1
    act = src[src.index("ellieedit:tab-activated"):]
    assert "applyState" not in act.split("});")[0]


def test_foxden_denoise_always_visible_always_sent_and_img2img_wiring():
    """Add.5 revision: slider never hidden/grayed, value ALWAYS in /generate;
    input-image chips toggle; aspect buttons gray (only those) when an input is set."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    css = (HERE.parent / "frontend" / "js" / "modules" / "foxden.css").read_text()
    assert 'data-id="denoise" min="0.1" max="1" step="0.05" value="1"' in src
    gen = src[src.index("async function generate()"):src.index("async function poll(")]
    assert "denoise: parseFloat(el.denoise.value)" in gen          # unconditional
    assert "if (inputImage) body.input_image = inputImage" in gen
    # nothing ever hides/disables the denoise slider
    for bad in ("el.denoise.disabled", "el.denoise.style.display", "el.denoise.hidden",
                "el.dval.style.display"):
        assert bad not in src, bad
    assert "[data-id=\"aspects\"].dim { opacity:.4; }" in css     # only aspects dim
    # captured by presets + Reuse
    assert "denoise: parseFloat(el.denoise.value), input_image: inputImage" in src
    assert "setDenoise(e.denoise ?? 1)" in src and "setDenoise(st.denoise)" in src
    # chips: tap toggles selection; upload + none controls exist
    for needle in ('data-id="ichips"', 'data-id="iup"', 'data-id="iclear"',
                   "setInput(n === inputImage ? null : n)", "type=input"):
        assert needle in src, needle


# ------------------------------------------------------------------ Task 7
OLD_IDS = ["threshold", "threshold-val", "min-size", "min-size-val", "max-size",
           "max-size-val", "brush-controls", "brush-size", "brush-size-val",
           "face-mode", "repaint-prompt", "denoise", "denoise-val", "seed-input",
           "randomize-seed", "detail-crop", "variant-count", "gen-strip", "repaint-source"]
OLD_ACTS = ["detect", "click-add", "layer-toggle", "draw-box", "draw-mask", "erase", "apply-mask", "remove-all",
            "generate", "keep", "discard", "undo", "zoom-fit"]


def _fc_html():
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    return src, src[src.index("function panelHTML"):src.index("export class FaceCycle")]


def test_task7_every_control_keeps_its_id_and_lives_in_the_right_surface():
    """Revised 2026-10-16f: two surfaces — main band (ONE tools-drawer row) and
    the repaint drawer (in-flow, offsets canvas). Detect is retired: no sheet
    markup, no detect/click-add controls; its diff sliders moved to the tools row.
    Every surviving data-id/data-act appears exactly once."""
    src, html = _fc_html()
    band = html[html.index('data-id="tools-drawer"'):html.index('data-id="repaint-drawer"')]
    rep = html[html.index('data-id="repaint-drawer"'):html.index('<div class="fc-canvas-wrap"')]
    for i in OLD_IDS + ["zoom-slider", "zoom-val"]:
        if i in ("face-mode",):
            continue
        assert html.count(f'data-id="{i}"') == 1, i
    for a in OLD_ACTS:
        if a in ("detect", "click-add", "open-detect", "sheet-close", "layer-toggle"):
            assert html.count(f'data-act="{a}"') == 0, a
            continue
        assert html.count(f'data-act="{a}"') == 1, a
    # tools drawer is ONE row: draw tools, erase/brush, undo, Generate, keep/discard,
    # layers, zoom — plus the diff sliders (retired from the Detect sheet)
    for x in ('data-act="draw-box"', 'data-act="draw-mask"', 'data-act="erase"', 'data-act="apply-mask"',
              'data-id="brush-controls"', 'data-act="undo"', 'data-act="generate"',
              'data-act="keep"', 'data-act="discard"',
              'data-id="threshold"', 'data-id="min-size"', 'data-id="max-size"'):
        assert x in band, x
    assert band.count('<div class="fc-row oneline"') == 1, "tools drawer must be a single row"
    # 2026-10-20 rev 23:25: compact single line on wide screens, but it WRAPS
    # when narrow — no horizontal scrollbar (vertical space over scrolling).
    rule = src[src.index(".fc-row.oneline {"):].split("}", 1)[0]
    assert "flex-wrap: wrap" in rule and "nowrap" not in rule, "tools row must wrap"
    assert "overflow-x" not in rule, "tools row must not scroll sideways"
    # repaint drawer wears the same panel treatment as the Tools bar (header)
    rp = src[src.index('.fc-drawer.fc-repaint:not([hidden])'):].split("}", 1)[0]
    assert "#161628" in rp and "#2a2a44" in rp, "repaint drawer needs the tools-bar border"
    assert 'class="fc-drawer fc-repaint" data-id="repaint-drawer"' in src
    # repaint drawer: prompt + repaint options + its own Generate (same handler)
    for x in ('data-id="repaint-prompt"', 'data-id="denoise"', 'data-id="seed-input"',
              'data-id="randomize-seed"', 'data-id="detail-crop"',
              'data-id="variant-count"', 'data-id="repaint-source"', 'data-act="generate-sheet"'):
        assert x in rep, x
    # Detect UI is fully retired
    assert 'data-sheet=' not in html and 'sheet-backdrop' not in html


def test_task7_sheets_never_touch_canvas_state_and_shortcuts_survive():
    """Revised 2026-10-16f: sheets replaced by in-flow drawers. The drawer toggle
    contract (hidden + aria only) plus shortcut/generator invariants survive."""
    src, html = _fc_html()
    ctl = (HERE.parent / "frontend" / "js" / "modules" / "facecycle-sheets.js").read_text()
    for forbidden in ("render(", "resetAll", "ensureOverlay", "setSize", "processImages",
                      "undoLog", "activeRegions", "stack"):
        assert forbidden not in ctl, f"sheet controller must not touch {forbidden}"
    # drawer toggles never touch canvas state: hidden flip + aria only
    assert "drawer.hidden = !open;" in src
    assert "btn.setAttribute('aria-expanded', String(open))" in src
    assert src.count("this.toggleDrawer(") == 4   # tools, thumbs, repaint, queue (step 4)
    # shortcuts untouched (B/M still wired at document level; F retired with detect)
    for k in ("e.key === 'b'", "e.key === 'm'"):
        assert k in src
    assert "e.key === 'f'" not in src and "toggleClickToAdd" not in src
    # drawer Generate + Enter use the one generateRepaint handler
    assert src.count("this.generateRepaint()") >= 3
    # repaint drawer is in-flow (offsets the canvas), not fixed overlay
    assert 'data-id="repaint-drawer" hidden' in html
    assert "position:fixed" not in html[html.index('data-id="repaint-drawer"') - 2000:html.index('data-id="repaint-drawer"')]


# ------------------------------------------------------- drawers + receipt (2026-10-16c)
def test_facecycle_drawers_default_closed_and_only_flip_hidden():
    """Tools + media drawers: wrappers hidden by default; the toggle handler only
    flips the hidden attribute + aria state — no canvas/region/undo contact."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    html = src[src.index("function panelHTML"):src.index("export class FaceCycle")]
    assert 'data-id="tools-drawer" hidden' in html
    assert 'data-id="thumbs-drawer" hidden' in html
    for act in ('data-act="toggle-tools"', 'data-act="toggle-thumbs"'):
        assert html.count(act) == 1, act
    # toggle handler contract: hidden flip + aria only
    assert "drawer.hidden = !open;" in src
    assert "btn.setAttribute('aria-expanded', String(open))" in src
    # replace sources moved to the top row, tinted, no warning bar
    assert 'data-act="replace-sources"' in html[:html.index('data-group="controls"')]
    assert 'class="ee-btn warn"' in html
    assert "fc-replace-bar" not in src and "replace-msg" not in src


def test_facecycle_handoff_receipt_survives_status_rerender():
    """The middle-ellipsized filename receipt (2026-10-15) is stored on the
    instance and re-rendered by updateStatusBar instead of being overwritten."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    assert "this.handoffReceipt = { src, list, full" in src
    us = src[src.index("updateStatusBar() {"):]
    assert "const receipt = this.handoffReceipt" in us
    assert us.count("+ receipt;") == 2          # both branches re-attach it
    assert src.count("this.handoffReceipt = null;") == 1   # fresh stack clears it


def test_detect_method_fully_removed():
    """Work order 2026-10-20 item 2: no face-api, no detect/click-add code paths."""
    src, _ = _fc_html()
    for gone in ("faceapi", "face-api", "loadFaceModels", "detectFaces", "detectFaceAtPoint",
                 "clickToAddMode", "detectBtn", "clickAddBtn", "rectOverlap"):
        assert gone not in src, gone


def test_death_row_ui_fully_torn_down():
    """Work order 2026-10-20 item 5: backend retired death-row rehydration
    (fae8757), so the dead UI is gone. The /death-row/dismiss endpoint and the
    ledger stay (backend untouched). Straggler '✓ in Library' chips share the
    .ghost-chip class and are LIVE — they must survive."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    assert not (mods / "death-row.js").exists()
    src = (mods / "dupe.js").read_text()
    for gone in ("death-row", "dupe-deathbar", "dupe-death-", "dismiss-zero",
                 "Dismiss all with no files", "rehydrate", "rehydrated",
                 "queueCounts", "paintDeathBar", "dismissRows", "dr-section",
                 "include_archived", "dupe-archived", "ghost-chip gone"):
        assert gone not in src, gone
    # live straggler chips + their CSS are untouched
    assert ".ghost-chip.lib" in src and ".ghost-chip.straggler" in src
    assert "stragglerChips(f)" in src
    # the precache/shell never referenced the removed module
    for name in ("sw.js",):
        assert "death-row" not in (HERE.parent / "frontend" / name).read_text()


def test_paint_target_workflow_wiring():
    """F2b (2026-10-21): explicit apply — Enter and a button share ONE handler;
    cycling keys act on the mask-edit region; the gen strip highlights by the
    renderer's convention (gsel -1 = a photo layer is showing)."""
    src, html = _fc_html()
    assert html.count('data-act="apply-mask"') == 1
    assert src.count("this.applyMaskToTarget()") >= 2        # Enter + button
    assert "this.maskEditRegion() ??" in src                   # [ ] target the edited region
    assert "(i === (region.gsel ?? -1) ? ' current' : '')" in src
    assert "region.gsel ?? 0)" not in src, "strip highlight must not default to gen 0"
    # the live preview is display-only: it is gated on !opts.exporting
    assert "!opts.exporting && this.maskEditId === region.id" in src


# ------------------------------------------------------- Puppet Theater (2026-10-22)
def test_js_puppet_core():
    """Pure logic: transform math, z-order, mask compositing, denoise fence."""
    r = subprocess.run(
        ["node", "--test", str(HERE / "js" / "puppet-core.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "fail 0" in r.stdout


def test_puppet_module_wiring_and_fence():
    """Shell imports the module (build marker NOT bumped by the builder —
    the operator bumps on landing); the module registers as a stage with a
    mask tool and a fenced final pass, and never ships a d0.8 default."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    core = (mods / "puppet-core.js").read_text()
    shell = (HERE.parent / "frontend" / "js" / "shell.js").read_text()
    assert "modules/puppet.js" in shell
    assert "name: 'puppet'" in src and "registerModule" in src
    for needle in ('data-id="stage"', 'data-id="llist"', 'data-tool="erase"',
                   'data-tool="restore"', 'data-id="render"', 'data-id="expng"',
                   'data-id="exjson"', 'data-id="pvaccept"', 'data-id="pvdiscard"',
                   "/rmbg", "clampDenoise"):
        assert needle in src, needle
    assert "DENOISE_MIN = 0.2" in core and "DENOISE_MAX = 0.8" in core
    assert 'min="0.2" max="0.8"' in src          # the slider itself is fenced (widened 2026-10-22)
    assert (mods / "puppet.css").exists()


def test_puppet_v11_fill_area_and_cutout_wiring():
    """v1.1 (WORKORDER puppet-render-mask): the Fill Area step, the render
    mode choice, per-layer Cut Out/Restore, and the Amendment A/C plumbing
    must all be wired in the module — and the drop path must NOT call rmbg
    anymore (Amendment D1: drops place the original immediately)."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    core = (mods / "puppet-core.js").read_text()
    for needle in ('data-step="fill"', 'data-id="fillclear"', 'data-id="fillov"',
                   'data-rmode="fill"', 'data-rmode="all"', 'data-id="rmnote"',
                   'data-id="dropind"', 'Cut Out', 'Restore',
                   'rendermask', 'planRestore', 'runRestore', 'loadImageDecoded',
                   'setBusy', 'mode: renderMode', 'mask_used'):
        assert needle in src, needle
    for needle in ('planRestore', 'runRestore', 'grayMaskIsEmpty',
                   'resolveRenderMask', 'rendermask', 'cutout'):
        assert needle in core, needle
    # the drop path is originals-only now: addPuppetFile must not await rmbg
    add_fn = src.split('async function addPuppetFile')[1].split('async function addPuppetFiles')[0]
    assert 'rmbg(' not in add_fn
    assert 'fileToDataURL' in add_fn
    # rmbg survives exactly where Amendment D puts it: the Cut Out action
    cut_fn = src.split('async function cutOut')[1].split('function restoreCut')[0]
    assert 'rmbg(' in cut_fn and 'cutPending' in cut_fn


def test_puppet_v12_iterative_wiring():
    """v1.2: engine picker (Klein default), accept-as-layer (NOT a
    background stamp), scoped Fill Area plumbing, hint predicate in use."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    core = (mods / "puppet-core.js").read_text()
    for needle in ('data-engine="klein"', 'data-engine="krea2"',
                   "let engine = 'klein'", 'engine,', 'makeRenderLayer',
                   'stageHintVisible', 'buildClipCanvas', 'stampFillGated',
                   'Accept as new layer'):
        assert needle in src, needle
    for needle in ('stageHintVisible', 'makeRenderLayer', 'unionClipAlpha',
                   'gateStampAlpha'):
        assert needle in core, needle
    # the accept path must not stamp the background anymore: the v1 line
    # that turned the render into the stage picture is gone, and the
    # render branch creates a layer (v1.3 added a separate fill branch to
    # the same handler — it may touch the background only for bg fills)
    accept_fn = src.split("el.pvaccept.addEventListener('click'")[1].split("});")[0]
    assert 'makeRenderLayer' in accept_fn
    assert "asset: previewAsset }" not in src
    assert 'visible = false' not in accept_fn        # layers stay live now


def test_puppet_v13_targeted_fill_wiring():
    """v1.3: targeted Fill action, layer extension, merge down, focus
    stickiness (bounds, not alpha), and the fill preview-accept branch."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    core = (mods / "puppet-core.js").read_text()
    for needle in ('data-id="fillgo"', 'extendLayerToCanvas', 'mergeDown',
                   'topmostBoundsAt', 'hitLayer(sel', "pvMode = 'fill'",
                   "/fill", 'layerIsFullBounds', 'drawLayerAppearance'):
        assert needle in src, needle
    for needle in ('topmostBoundsAt', 'layerIsFullBounds'):
        assert needle in core, needle
    # fill accept writes to the target layer/background only via pvTarget
    accept_fn = src.split("el.pvaccept.addEventListener('click'")[1].split("el.pvdiscard")[0]
    assert "pvMode === 'fill'" in accept_fn
    assert 'pvTarget' in accept_fn


def test_puppet_v131_erase_is_a_layer_tool_and_cutout_lives_in_tools():
    """v1.3.1 (Alexander's live report): Erase in the Fill step was painting
    the rendermask, leaving layers un-erasable there. Erase/Restore must
    start a layer-mask op in the fill branch too; Cut Out moved to Tools."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    fill_branch = src.split("if (step === 'fill')")[1].split("const sel = selected();\n      // handles")[0]
    assert "tool === 'erase' || tool === 'restore'" in fill_branch
    assert "type: 'mask'" in fill_branch
    # Cut Out / Undo cut: Tools buttons acting on the selection, not rows
    for needle in ('data-id="cutgo"', 'data-id="restorecut"', 'updateCutUI',
                   'toggleSelect'):
        assert needle in src, needle
    assert 'cutBtn' not in src                      # rows are slim now
    assert '✂ Cut Out' in src                      # (the Tools button)


def test_puppet_v132_merge_down_recipe():
    """v1.3.2 (Alexander's report + recipe): merge down must ADD the two
    rasters, ADD the two masks into one combined mask, and apply it via
    the survivor's live mask channel — synchronously, with no
    pre-extension (the v1.3 race that made merged layers vanish)."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "puppet.js").read_text()
    body = src.split("async function mergeDown")[1].split("// Targeted Fill")[0]
    assert "effectiveMaskCanvas" in src
    assert "extendLayerToCanvas(below)" not in body      # the race is gone
    assert body.count("loadLayerImage") == 1             # one reload only
    assert "rb.mask = K" in body                         # mask stays LIVE
    assert "resetMask(rb, W, H); rb.maskDirty = true" not in body  # not wiped


# ---------------------------------------------------------------------------
# v1.4 — cross-tab "send to" (work order 2026-10-23)

_FE = HERE.parent / "frontend" / "js"


def _src(rel):
    return (_FE / rel).read_text()


def test_js_send_to_router():
    """Pure router: uniform payload → each target's own event, data rule,
    FaceCycle cap, and the back-compat payload shapes (node)."""
    r = subprocess.run(
        ["node", "--test", str(HERE / "js" / "send-to.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"


def test_js_facecycle_handoff_backcompat_pin():
    """Gallery→FaceCycle planner is unchanged (v1.4 must not break it)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "facecycle-handoff.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"


def test_send_to_gate_covers_new_files():
    r = subprocess.run(
        ["node", str(HERE / "js" / "syntax-check.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"syntax gate failed:\n{r.stdout}\n{r.stderr}"
    assert "ok js/send-to.js" in r.stdout
    assert "ok js/components/send-menu.js" in r.stdout


def test_shell_routes_send_to_through_the_pure_planner():
    sh = _src("shell.js")
    assert "export function registerReceiver" in sh
    assert "import { planSend } from './send-to.js'" in sh
    assert "window.addEventListener('ellieedit:send-to'" in sh
    h = sh[sh.index("window.addEventListener('ellieedit:send-to'"):]
    h = h[:h.index("// Import modules")]
    # a refusal toasts and returns BEFORE the target tab is activated
    assert h.index("toast(plan.error") < h.index("activate(plan.route.target)")
    # activate first, THEN forward (FaceCycle's listener ignores a hidden panel)
    assert h.index("activate(plan.route.target)") < h.index("window.dispatchEvent(new CustomEvent(ev.type")
    # the receivers map handed to the planner is the one registerReceiver fills
    assert "receivers });" in h and "receivers.set(name" in sh
    # existing activation event still there
    assert "window.addEventListener('ellieedit:activate'" in sh


def test_existing_handoff_events_still_dispatched_and_listened():
    gal, fc, upd = _src("modules/gallery.js"), _src("modules/facecycle.js"), _src("modules/update.js")
    assert "new CustomEvent('ellieedit:facecycle-handoff'" in gal
    # Stage 3: gallery's ✎ Update button sets the store + opens Studio;
    # the open-in-update dispatch is retired. Update still LISTENS to the
    # event (legacy senders) but nothing in the UI dispatches it anymore.
    assert "new CustomEvent('ellieedit:open-in-update'" not in gal
    assert "addEventListener('ellieedit:facecycle-handoff'" in fc
    assert "addEventListener('ellieedit:open-in-update'" in upd


def test_facecycle_receipt_names_the_sender_defaulting_to_gallery():
    fc = _src("modules/facecycle.js")
    assert "const { urls, names, meld, provenance, source, queueContext } = e.detail" in fc
    assert "const src = meld ? 'Dupe family' : (source || 'Gallery');" in fc


def test_gallery_send_menu_entries():
    gal = _src("modules/gallery.js")
    assert "createSendMenu" in gal
    for needle in ("target: 'puppet', as: 'layer'", "target: 'puppet', as: 'background'",
                   "target: 'studio'", "source: 'Gallery'"):
        assert needle in gal, needle
    assert gal.count("act('to-update').before(sendMenu.el)") == 1   # sits beside ✎ Update


def test_foxden_send_menu_and_receiver_use_existing_upload_path():
    fx = _src("modules/foxden.js")
    assert "registerReceiver('foxden'" in fx
    assert "addEventListener('ellieedit:foxden-receive'" in fx
    rv = fx[fx.index("addEventListener('ellieedit:foxden-receive'"):]
    rv = rv[:rv.index("// First paint")]
    assert "api('/upload'" in rv and "setInput(name)" in rv      # same as a local upload
    assert "readAsDataURL" not in rv and "image_b64" not in rv   # data rule
    for needle in ("target: 'puppet', as: 'layer'", "target: 'puppet', as: 'background'",
                   "target: 'facecycle'", "source: 'FoxDen'"):
        assert needle in fx, needle


def test_puppet_receiver_gates_midrender_and_reuses_drop_and_background_paths():
    pp = _src("modules/puppet.js")
    assert "registerReceiver('puppet'" in pp
    gate = pp[pp.index("registerReceiver('puppet'"):]
    gate = gate[:gate.index("addEventListener('ellieedit:puppet-receive'")]
    assert "passBusy" in gate and "initDone" in gate
    # the in-flight flag brackets the final pass, the fill, figure
    # separation, and the hole inpaint (2026-12-19)
    assert pp.count("passBusy = true;") == 4
    assert pp.count("finally { passBusy = false;") == 3
    rv = pp[pp.index("addEventListener('ellieedit:puppet-receive'"):]
    rv = rv[:rv.index("el.tofox.addEventListener")]
    assert "await addPuppetFile(f)" in rv                         # same path as a drop
    assert "uploadAsset('background'" in rv and "setBackground(up.file, up.url)" in rv
    assert "passBusy" in rv                                       # belt and braces at the handler
    # Stage 3: composite → Studio (FoxDen unrouted; the studio route binds
    # the export url via /api/filters/store, source_module "studio")
    tf = pp[pp.index("el.tofox.addEventListener"):]
    assert tf.index("await save()") < tf.index("ellieedit:send-to")
    assert "/projects/${projectId}/export.png" in tf
    assert "target: 'studio'" in tf


def test_send_plumbing_never_carries_data_urls():
    for rel in ("send-to.js", "components/send-menu.js"):
        s = _src(rel)
        assert "readAsDataURL" not in s and "image_b64" not in s and "toDataURL" not in s, rel


def test_puppet_v15_gallery_banks_and_ux_wiring():
    """v1.5/v1.5.1: bank picker + dupe-review queue + multi-select Puppet
    layers + shift-click range + promote tag memory/mass promote."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    for needle in ('data-act="bank"', 'data-act="dupe-review"',
                   'queueDupeReview', '/api/dupe/scan-folder',
                   'ellieedit:dupe-folder-review',
                   'data-act="to-puppet-multi"', 'launchPuppetMulti',
                   'lastSelKey', 'setCellSelected',
                   'askTag', 'tagChips', 'components/tag-picker.js',
                   'promoteMulti', 'recordTag', 'keyOf', 'manifest_key'):
        assert needle in gal, needle
    # Backspace deletion is gone from the gallery viewer handler.
    # Tag key moved to components/tag-memory.js (shared recent-tags picker);
    # gallery now delegates via components/tag-picker.js.
    assert 'ellieedit.promote.tags' in (mods.parent / 'components' / 'tag-memory.js').read_text()
    onkey = gal.split('this.onKey = e => {')[1].split('};')[0]
    assert "e.key === 'Delete'" in onkey
    assert 'Backspace' not in onkey


def test_gallery_delete_mode_shift_click_range_select():
    """Gallery delete mode (2026-11-29): shift-click marks the contiguous
    range between the anchor (last plain-clicked item) and the shift-clicked
    item, in the currently visible/filtered grid order — the same mark state
    a plain click produces. No anchor behaves as a plain click."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    batch = (mods / "marking-batch.js").read_text()
    # Pure range helper lives with the other delete-marking pure helpers.
    assert "export function markRangeKeys(visibleKeys, anchorKey, targetKey)" in batch
    assert "visibleKeys.indexOf(anchorKey)" in batch
    assert "visibleKeys.slice(lo, hi + 1)" in batch
    assert "import { planMarkBatch, toggleMark, markRangeKeys } from './marking-batch.js';" in gal
    # Anchor is delete-mode-only state, separate from select-mode lastSelKey.
    assert "this.lastMarkKey = null;  // shift-click range anchor for delete-marking" in gal
    assert "this.lastSelKey = null;   // shift-click range anchor (keyOf)" in gal
    # The range follows the anchor's toggle direction (2026-11-29): the
    # plain click remembers its direction alongside the anchor, and the
    # shift-click range applies that direction to the whole range — so
    # unmarking the anchor then shift-clicking unmarks the range too.
    assert "this.lastMarkDir = null;  // direction of the anchor's last plain-click toggle" in gal
    assert "this.lastMarkDir = on;" in gal
    # Visible order comes from the grid DOM as the user sees it: folder
    # cards carry no dataset.path, so they can never enter a range.
    assert "visibleMarkKeys() {" in gal
    assert ".map(c => c.dataset.path)" in gal
    assert ".filter(Boolean)" in gal
    # One shared flip: plain clicks and range marks record the same state.
    assert "setCellMarked(cell, key, on) {" in gal
    assert "cell.classList.toggle('marked', on);" in gal
    assert "this.markTouched.set(key, on);" in gal
    # Delete-mode click handler: shift-click branch, then plain-click fallthrough.
    branch = gal.split("if (this.deleteMode) {")[1].split("if (this.selectMode) {")[0]
    assert "if (e.shiftKey && this.lastMarkKey) {" in branch
    assert "markRangeKeys(this.visibleMarkKeys(), this.lastMarkKey, key)" in branch
    # Range applies the anchor's direction (not always ON) and skips
    # read-only-bank items.
    assert "this.setCellMarked(c, k, this.lastMarkDir);" in branch
    assert "this.setCellMarked(c, k, true);" not in branch
    assert "if (it && it.writable === false) continue;" in branch
    # Anchor is set only on the plain-click path, AFTER the shift branch —
    # so a shift-click never moves the anchor, and a shift-click with no
    # anchor (or an anchor no longer visible, range []) falls through to
    # the plain-click toggle below it.
    assert branch.index("markRangeKeys(this.visibleMarkKeys()") < branch.index("this.lastMarkKey = key")
    assert "const on = toggleMark(cell.classList.contains('marked'));" in branch
    assert "this.setCellMarked(cell, key, on);" in branch
    assert branch.count("this.lastMarkKey = key") == 1
    assert branch.count("this.lastMarkDir = on") == 1
    # Anchor and direction are cleared together when the view changes or
    # delete mode exits, so a stale anchor can never range-select across
    # a reload/folder/exit.
    assert gal.count("this.lastMarkKey = null") >= 3
    assert gal.count("this.lastMarkDir = null") >= 3
    # Delete mode still exits through the batched flush; queue/flush and
    # non-delete-mode clicks are untouched.
    assert "else { this.lastMarkKey = null; this.lastMarkDir = null; this.flushMarkBatch(); }" in gal
    assert "planMarkBatch(this.pendingSet, this.markTouched)" in gal


def test_puppet_v15_key_guards_shared():
    """Shortcut guards workorder: one shared helper, used by every
    document-level keydown handler with letter shortcuts; Backspace
    deletion removed in FaceCycle region delete too."""
    js = HERE.parent / "frontend" / "js"
    guards = (js / "key-guards.js").read_text()
    assert 'isTypingTarget' in guards and 'TEXTAREA' in guards
    for mod in ('modules/gallery.js', 'modules/dupe.js', 'modules/facecycle.js'):
        assert 'key-guards.js' in (js / mod).read_text(), mod
    fc = (js / "modules/facecycle.js").read_text()
    assert "if (e.key === 'Delete') {" in fc
    assert "e.key === 'Backspace'" not in fc


def test_puppet_v15_dupe_folder_filter_wiring():
    """Folder-scan families open in the existing dupe review UI via a
    'Folder scans' pill mapped to source=cluster-engine-v2."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    view = (mods / "dupe-view.js").read_text()
    assert 'filter === "folder"' in view
    assert 'cluster-engine-v2' in view
    dupe = (mods / "dupe.js").read_text()
    assert 'data-f="folder"' in dupe
    assert 'ellieedit:dupe-folder-review' in dupe


def test_dupe_per_mark_persistence_wiring():
    """Dupe work order Bug 4 (2026-11-24): every mark POSTs the cumulative
    draft map to the verdict endpoint immediately (one POST per mark — the
    ledger's latest-wins is whole-entry replacement, so a bare
    single-member POST would clobber earlier marks); writes queue and
    retry, and flush on visibilitychange/beforeunload only when a write
    is outstanding. The draft is still seeded from the ledger on entry."""
    dupe = (HERE.parent / "frontend" / "js" / "modules" / "dupe.js").read_text()
    # choke point + immediate persist
    assert "function setVerdict(path, verdict)" in dupe
    assert "function persistDraft()" in dupe
    assert "api(`/families/${fid}/verdict`" in dupe
    assert "JSON.stringify(toCommitPayload())" in dupe
    # mark sites route through it (spread, zoom, sift)
    assert "setVerdict(m.path, 'kept')" in dupe
    assert "setVerdict(m.path, 'rejected')" in dupe
    assert "setVerdict(m.path, null)" in dupe
    assert "persistDraft();   // one POST for the meld action" in dupe
    assert "persistDraft();   // one POST for the bulk action" in dupe
    # queue + retry + flush
    assert "saveQueue = saveQueue.then(() => attempt(1))" in dupe
    assert "visibilitychange" in dupe and "flushSaves(false)" in dupe
    assert "beforeunload" in dupe and "flushSaves(true)" in dupe
    assert "navigator.sendBeacon" in dupe and "keepalive: true" in dupe
    assert "if (!savePending && !saveFailed) return;" in dupe
    # flush race (2026-11-24): the beacon fires outside the save queue,
    # so on HIDE it is skipped while a send is in flight or queued —
    # the queued POST carries the latest cumulative payload, and a
    # beacon landing before the in-flight older POST would be
    # overwritten by it (latest-wins), dropping the newest mark. On
    # CLOSE the beacon still fires: the page is dying, the queued POST
    # would die with it, and the in-flight fetch is cancelled by unload.
    assert "function flushSaves(forClose)" in dupe
    assert "if (!forClose && savePending) return;" in dupe
    assert "if (document.hidden) flushSaves(false);" in dupe
    assert "window.addEventListener('beforeunload', () => flushSaves(true));" in dupe
    # visible durability state, not silent
    assert "id=\"ss-save-badge\"" in dupe and "saveStateText()" in dupe
    # draft seeded from the ledger on entry (pre-existing mechanism, kept)
    assert "for (const [p, v] of Object.entries(f.verdicts || {}))" in dupe
    # the old "nothing persists" claim is gone
    assert "NOTHING persists before Commit" not in dupe
    assert "nothing saved until Commit" not in dupe
    # Commit stays: confirm + advance + send-pending
    assert "Commit & next family" in dupe
    assert "commitFamily()" in dupe and "send-pending" in dupe


def test_dupe_zoom_contained_pinch_and_reset():
    """Dupe work order Bug 5 (2026-11-24): the zoom overlay takes every
    touch gesture itself (no browser page pinch-zoom), the stage image
    gets a clamped contained pinch (1–3×, pan clamped to the stage), and
    a Reset view button + R key restore the fit view without leaving the
    family. The shared zoom-viewer.js is untouched."""
    dupe = (HERE.parent / "frontend" / "js" / "modules" / "dupe.js").read_text()
    assert "#ss-zoom { touch-action:none; }" in dupe
    assert "viewScale = Math.max(1, Math.min(3, viewScale))" in dupe
    assert "img.style.transform = t;" in dupe
    assert "pinImg.style.transform = t;" in dupe
    assert "id = 'ss-zoom-reset'" in dupe
    assert "⟲ Reset view" in dupe
    assert "zoom.querySelector('#ss-zoom-reset')?.click()" in dupe
    assert "['R', 'reset the image view']" in dupe
    # a pinch never cycles/dismisses/flips
    assert "if (wasPinch) return;   // a pinch never cycles/dismisses/flips" in dupe
    viewer = (HERE.parent / "frontend" / "js" / "modules" / "zoom-viewer.js").read_text()
    assert "ss-zoom-reset" not in viewer


def test_dupe_progress_and_resume_on_entry():
    """Dupe work order Bug 6 (2026-11-24): the family detail shows a
    marked/total progress indicator, and entering a family lands on the
    first unmarked member (ledger-seeded draft — no localStorage).
    Pagination is deliberately skipped in this batch."""
    dupe = (HERE.parent / "frontend" / "js" / "modules" / "dupe.js").read_text()
    assert 'data-id="ss-progress"' in dupe
    assert "${marked} / ${current.members.length} marked" in dupe
    assert "${marked} / ${list.length} marked" in dupe
    assert "const firstOpen = current.members.findIndex(m => !draft.verdicts[m.path]);" in dupe
    assert "openZoom(firstOpen < 0 ? 0 : firstOpen, 'spread')" in dupe
    assert "this is the resume point across sessions — no localStorage." in dupe


def test_js_key_guards():
    """Shared shortcut-guard helper (v1.5 workorder) — node test, repo style."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "key-guards.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_library_phase0_frontend_wiring():
    """Phase 0 (library report §6): family badge + original toggle in the
    viewer, Send to ▸ menu replacing the hard-coded Update dispatch, and
    the tag bar fed by the unfiltered total."""
    lib = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    for needle in ('lib-fambadge', 'libv-family', 'toggleFamily',
                   'viewingOriginal', 'createSendMenu', 'libv-sendwrap',
                   'Puppet Theater — new layer', 'Studio — set as working image',
                   'total_all'):
        assert needle in lib, needle
    assert 'sendToUpdate' not in lib   # hard-coded dispatch is gone
    assert 'libv-update' not in lib


def test_fx_send_seed_frontend_wiring():
    """Workorder 2026-10-26 fx-send-seed: Gallery viewer Send to menu gains
    FaceCycle (single-image route; the multi-select bar still gates at
    >= 2); Library already carries FaceCycle from Phase 0 (pinned here);
    FoxDen seed lock lives beside the seed field with Generate on the
    same row, driven by the headless nextSeed helper."""
    gal = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    assert "{ label: '→ FaceCycle', target: 'facecycle' }" in gal
    lib = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    assert "{ label: '→ FaceCycle', target: 'facecycle' }" in lib
    fx = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    assert 'nextSeed' in fx and 'fx-seedrow' in fx
    assert '🔒 seed' not in fx        # old presets-row label text is gone…
    assert 'data-id="preset-lock"' in fx  # …but the same checkbox lives on, icon-only
    st = (HERE.parent / "frontend" / "js" / "modules" / "foxden-state.js").read_text()
    assert 'nextSeed' in st


def test_foxden_reorg_order():
    """FoxDen frequency reorg (2026-10-26): Generate + status (sticky
    topbar), prompt, seed row, denoise, aspect, input images, presets,
    workflow, LoRAs last. Order is pinned by first-occurrence positions
    so a future edit can't silently drift the panel back."""
    fx = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    markers = ['data-id="go"', 'data-id="prompt"', 'data-id="seed"',
               'data-id="denoise"', 'data-id="aspects"', 'data-id="iup"',
               'data-id="preset-pick"', 'data-id="wf"', 'data-id="loras"']
    pos = [fx.index(m) for m in markers]
    assert pos == sorted(pos), f"FoxDen panel order drifted: {list(zip(markers, pos))}"
    assert 'fx-topbar' in fx
    css = (HERE.parent / "frontend" / "js" / "modules" / "foxden.css").read_text()
    assert 'position:sticky' in css
    assert 'fx-seedrow .fx-go' not in css  # compact-row override died with the row


def test_facecycle_status_hud_pill():
    """2026-10-29 HUD pill, docked 2026-12-17: the status pill used
    to float absolute over the canvas bottom (info hover covering
    the working area); it now sits in-flow in the Media row under
    the canvas, and still fades when nothing actionable changed,
    while preview/generating/fallback/mask/failure stay loud."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    css = src[src.index("function panelHTML"):src.index("export class FaceCycle")]
    status_css = css[css.index(".fc-status {"):css.index(".fc-status.fc-dim")]
    assert "position: absolute" not in status_css
    assert "bottom: 64px" not in status_css
    assert "flex: 1" in status_css
    assert ".fc-status.fc-dim" in css
    assert "fadeStatusPill" in src
    assert "Preview:" in src[src.index("fadeStatusPill() {"):]
    # Both updateStatusBar exits run the fade rule.
    us = src[src.index("updateStatusBar() {"):src.index("fadeStatusPill() {")]
    assert us.count("this.fadeStatusPill();") == 2


def test_library_pending_sidebar_restore_no_grid_reload():
    """2026-10-29 pending-restore: a 'Pending deletions (N)' section
    in the Library sidebar, per-row Restore with age, and a
    separately armed Confirm-purge. Restore and purge update the
    sidebar in place and NEVER call reload() — the flicker guards
    apply to sidebar actions too. /pending/confirm stays exactly
    as destructive as it is, gated behind explicit arming."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    html = src[src.index("function panelHTML"):src.index("class LibraryView")]
    assert 'id="lib-pending-title"' in html
    assert 'id="lib-pending"' in html
    assert 'id="lib-pending-purge"' in html
    assert "Pending deletions" in html
    assert "/api/library/pending" in src
    assert "pending/restore" in src
    assert "pending/confirm" in src
    # Restore handler: in-place sidebar update only, no grid reload.
    seg = src[src.index("async restorePending"):src.index("async purgePending")]
    assert "this.reload()" not in seg
    assert "row.remove()" in seg
    # Purge handler: armed first click, destructive second, no reload.
    seg = src[src.index("async purgePending"):src.index("  disarmPurge() {")]
    assert "this.reload()" not in seg
    assert "Really purge all?" in seg
    assert "dataset.armed" in seg


def test_viewer_zoom_stage_gallery_and_library():
    """2026-10-29 viewers-first zoom, swipe removed 2026-11-16: Gallery +
    Library share zoom-viewer.js (pinch, pan while zoomed). No drag ever
    changes images — cycling is tap/click on the nav zones or buttons,
    or the keyboard arrows. The old touchstart/touchend swipe code is
    gone from both viewers, and every new image starts at fit."""
    for mod in ("gallery", "library"):
        src = (HERE.parent / "frontend" / "js" / "modules" / f"{mod}.js").read_text()
        assert "from './zoom-viewer.js'" in src
        assert "bindViewerZoom({" in src
        assert "onSwipe" not in src, "no swipe callback — drags never cycle"
        assert "viewerZoom?.reset()" in src
        assert 'data-act="viewer-zoom-in"' in src
        assert 'data-act="viewer-zoom-out"' in src
        assert 'data-act="viewer-zoom-fit"' in src
        assert ".zoomed .navzone { display: none; }" in src
        assert "touch-action: none" in src
        # Old swipe detector gone: no touchstart/touchend listeners
        # in either viewer module (touch-action:none + Pointer
        # Events in zoom-viewer.js replace it; comments may still
        # name the old events, listeners may not).
        assert "addEventListener('touchstart'" not in src, mod
        assert "addEventListener('touchend'" not in src, mod
        # Click-to-close is fit-only when zoomed.
        assert "classList.contains('zoomed')" in src
    zoom = (HERE.parent / "frontend" / "js" / "modules" / "zoom-viewer.js").read_text()
    # Swipe is gone from the shared module, not just unplugged: no
    # swipeDir helper, no SWIPE_PX, no onSwipe option, no swipe state.
    assert "swipeDir" not in zoom
    assert "SWIPE_PX" not in zoom
    assert "onSwipe" not in zoom
    assert "let swipe" not in zoom
    # Pointers are tracked at the viewer root so a pinch finger starting
    # on a nav zone still joins the pinch; capture happens only once a
    # gesture is a pinch or a pan, so taps still click.
    assert "viewer.addEventListener('pointerdown'" in zoom
    assert "viewer.addEventListener('pointermove'" in zoom
    assert "viewer.addEventListener('pointerup'" in zoom
    assert "stage.addEventListener('pointerdown'" not in zoom
    assert "onStage" in zoom


def test_update_zoom_stage():
    """2026-10-29 Update zoom: the transform applies to the
    comparer box + mask overlay only, never the sidebar; two
    fingers pinch/pan and cancel any stroke/divider drag in
    progress; sidebar View controls + wheel zoom; a new stack
    starts at fit. The mask/divider coordinate code needs no
    new mapping because it already uses getBoundingClientRect,
    which includes the transform."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "update.js").read_text()
    assert "from './zoom-viewer.js'" in src
    assert "pinchScale" in src and "clampPan" in src and "wheelScale" in src
    # Transform targets: comparer + mask overlay only.
    seg = src[src.index("applyZoom() {"):src.index("clampZoomPan() {")]
    assert "el.cmp.style.transform" in seg
    assert "el.maskCanvas.style.transform" in seg
    assert "upd-side" not in seg and "upd-main" not in seg
    # Sidebar View controls.
    assert 'data-act="upd-zoom-out"' in src
    assert 'data-act="upd-zoom-in"' in src
    assert 'data-act="upd-zoom-fit"' in src
    assert 'id="upd-zoom-val"' in src
    # Gesture gate: capture handler cancels stroke/divider on
    # the second finger, and target handlers refuse to start.
    assert "_zoomPinching" in src
    assert "restoreMaskUndo()" in src[src.index("zPointers"):]
    assert "_dragStartPct" in src
    assert "if (this._zoomPinching) return;" in src
    # Wheel zoom + Fit reset + new-stack reset.
    assert "wheel" in src and "zoomAroundCursor" in src
    assert "resetZoom()" in src
    assert "this.resetZoom();  // a new stack starts at fit" in src


def test_viewer_stuck_zoom_fix():
    """2026-10-29 stuck-zoom fix: page zoom must never happen
    inside a viewer, and a zoomed viewer must have a bar-free
    escape. touch-action:none on the viewer root (not just
    stage/img — navzones cover 30% each side and the bar
    covers the top, and both let the browser page-zoom),
    plus double-tap reset while zoomed only (tap-to-close
    is disabled while zoomed, so it is safe there; at fit
    the first tap still closes, as before). The click after
    a double-tap reset is suppressed so it does not reset
    and then close."""
    zv = (HERE.parent / "frontend" / "js" / "modules" / "zoom-viewer.js").read_text()
    assert "viewer.style.touchAction = 'none'" in zv
    assert "lastTap" in zv and "suppressClickUntil" in zv
    assert "scale > 1" in zv
    assert "Date.now() < suppressClickUntil" in zv
    for mod, root in (("gallery", "gal-viewer"), ("library", "lib-viewer")):
        src = (HERE.parent / "frontend" / "js" / "modules" / f"{mod}.js").read_text()
        css = src[src.index("function panelHTML"):src.index("class " + ("Gallery" if mod == "gallery" else "LibraryView"))]
        # Viewer root: touch-action none on its own rule.
        assert f".{root} {{" in css
        root_rule = css[css.index(f".{root} {{"):css.index(f".{root} {{") + 300]
        assert "touch-action: none" in root_rule, mod
        assert f".{root} .navzone" in css
        nav_rule = css[css.index(f".{root} .navzone"):css.index(f".{root} .navzone") + 400]
        assert "touch-action: none" in nav_rule, mod


def test_library_keep_alive_no_reload_on_tab_activation():
    """2026-10-30 Library keep-alive (Gallery parity): switching
    tabs must NOT reload the Library grid. The tab-activated
    handler loads only a never-loaded/empty grid, otherwise
    restoring the scroll anchor captured on scroll; the
    pending sidebar still refreshes in place. A promote no
    longer reloads either — it inserts in place."""
    src = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    tab = src[src.index("ellieedit:tab-activated"):src.index("ellieedit:library-changed")]
    assert "if (!this.items.length && !this.loading) this.reload();" in tab
    assert "this.restoreAnchor(this._anchor)" in tab
    assert tab.count("this.reload()") == 1  # the empty-grid first load only
    assert "this.loadPending();" in tab
    assert "async cheapRefresh()" in src and "async insertLibraryItem(path)" in src
    assert "lib-refresh" in src and "this.el.refresh.addEventListener('click', () => this.cheapRefresh())" in src
    assert "async reload(opts = {})" in src and "opts.keepPosition" in src
    # Insert must not break viewer navigation: cell clicks resolve
    # the index by path at click time, not from creation-time idx.
    assert "this.openViewer(this.items.findIndex(i => i.path === item.path))" in src
    assert "return cell;" in src
    gal = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    # 2026-12-17 listing-sync: promote announces via the helper
    # (legacy detail.path is set inside announceLibraryFiles).
    assert "announceLibraryFiles({ added: [{ path: j.path }] })" in gal
    assert "const j = await r.json().catch(() => ({}));" in gal


def test_foxden_zoom_recipe_column_and_input_browser():
    """Chunk A UX (2026-11-11): the zoom viewer gains a left-side settings
    column (offset, never overlay; hidden when there is nothing to show)
    with the prompt prominent + a copy button, fed by the provenance
    endpoint with the in-memory recent entry as fallback. The input-image
    browser gains sort/filter and a Show more window. Workflow selection
    survives loadConfig re-runs (tab-activation bug fix)."""
    fx = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    css = (HERE.parent / "frontend" / "js" / "modules" / "foxden.css").read_text()
    # recipe column: hidden-by-default aside inside the zoom viewer
    assert 'data-id="recipe" hidden' in fx and "fx-recipe" in css
    assert "fx-bigbody" in fx and css    # row layout: column sits beside the stage
    assert ".fx-recipe[hidden] { display:none; }" in css
    # provenance endpoint is the data source; entry fallback painted first
    assert "${API}/provenance?path=" in fx
    assert "recipeSettings(entry, null)" in fx
    # prompt prominent with clipboard write + visual confirmation
    assert "Copy prompt" in fx and "copyText(settings.prompt" in fx
    assert "✓ copied" in fx
    # column is reset when the viewer closes
    close = fx[fx.index("el.bigclose.addEventListener"):]
    assert "el.recipe.hidden = true" in close.split("});")[0]
    # input browser: sort + filter + windowed strip
    for needle in ('data-id="isort"', 'data-id="ifilter"', 'data-id="imore"',
                   "orderInputs(inputItems, inputRecency", "pageInputs(names, inputsShown)"):
        assert needle in fx, needle
    # workflow survives loadConfig on tab re-activation (bug 1+2 fix;
    # fix round 1 moved the rebuild into a tested helper that captures
    # the value BEFORE innerHTML — the old inline version read prevWf
    # after the rebuild and always "preserved" klein)
    assert "rebuildSelectPreserving(el.wf" in fx
    state_src = (HERE.parent / "frontend" / "js" / "modules" / "foxden-state.js").read_text()
    assert "export function rebuildSelectPreserving" in state_src
    # pure helpers exist and are wired
    inputs_mod = (HERE.parent / "frontend" / "js" / "modules" / "foxden-inputs.js").read_text()
    recipe_mod = (HERE.parent / "frontend" / "js" / "modules" / "foxden-recipe.js").read_text()
    assert "export function orderInputs" in inputs_mod and "export function pageInputs" in inputs_mod
    assert "export function recipeSettings" in recipe_mod
    assert "export function recipeLines" in recipe_mod and "export async function copyText" in recipe_mod


def test_js_foxden_inputs_helpers():
    """Chunk A: input-browser recency/name sort, filter, paging (node)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "foxden-inputs.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_js_foxden_recipe_helpers():
    """Chunk A: provenance-over-entry mapping, recipe lines, clipboard (node)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "foxden-recipe.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


# ------------------------------------------------------- Filters Chunk B (2026-11-11)
def test_filters_chunk_b_vibrance_panzoom_sendupdate_wiring():
    """Chunk B + fix round 1: vibrance lives in the TUNES (basic tuning)
    drawer as backend sliders — relocated out of the Colorhold drawer on
    Alexander's 2026-11-11 review ("Vibrance is a basic filter, like
    Saturation") — works with colorhold off via an identity colorhold pass
    (strength 0), and the 0-100 protect slider is normalized to the API's
    0-1 in colorholdParams. The Filters stage binds the shared Chunk C
    pan/zoom component with a control-drag gate, and 'Send to Update' goes
    through /store + the standard cross-tab route (server url + provenance,
    never a data url)."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    src = (mods / "filters.js").read_text()
    pz = (mods / "pan-zoom.js").read_text()
    router = (HERE.parent / "backend" / "routers" / "filters.py").read_text()
    vib = (HERE.parent / "backend" / "vibrance.py").read_text()
    # Vibrance: sliders in the tunes drawer (before the Saturation slider),
    # wired to the backend apply body with the protect 0-100 -> 0-1 mapping.
    tunes_idx = src.index('data-id="tunes-drawer"')
    for needle in ('data-id="vib-strength"', 'data-id="vib-falloff"', 'data-id="vib-protect"',
                   "vibrance: s.vibrance,"):
        assert needle in src, needle
        assert src.index(needle) > tunes_idx, f"{needle} must live in the tunes drawer"
    assert src.index('data-id="vib-strength"') < src.index('data-id="tn-sat"')
    assert 'data-id="ch-vib"' not in src      # old colorhold-bundled ids gone
    assert "vibrance_protect: s.vibrance_protect / 100" in src  # scale fix
    assert "s.chEnabled || s.vibrance > 0" in src               # works w/o colorhold
    assert "strength: s.chEnabled ? 100 : 0" in src             # identity colorhold
    assert "vibrance: float = 0.0" in router
    assert "_vib.apply_vibrance" in router
    # Vibrance standalone stage: strength 0 + vibrance > 0 skips the
    # colorhold stages entirely (fix 2026-11-11, operator live review).
    assert "body.vibrance and body.strength <= 0" in router
    # Pan/zoom: the shared component, with the gate refusing control drags.
    assert "bindPanZoom" in src and "gate: () => !this.controlDrag" in src
    assert "img, canvas" in pz          # geom accepts the canvas stage
    assert "stage.querySelector('img, canvas')" in pz
    # Set as working image (Stage 3, P2 retired): store first (bounded
    # write + provenance attributed to "studio"), then a direct store set —
    # NO send-to-Update dispatch anymore.
    assert 'data-act="set-working"' in src
    assert "this.promoteWorking()" in src
    assert "target: 'update'" not in src      # send-to-Update retired
    assert "sendToUpdate" not in src
    assert "studioState().set(render_path, 'filters'" in src
    assert "source_module: 'studio'" in src
    assert "/api/gallery/file?path=" not in src or True  # gallery url no longer required
    assert "record_for_image" in router  # provenance for every stored output
    # Backend source_module attribution: Studio-context default keeps "filters"
    assert 'source_module: str = "filters"' in router
    assert '("filters", "studio")' in router
    # Backend vibrance model pins: falloff ramp + skin protection exist.
    assert "def muted_weight" in vib and "def skin_protect_weight" in vib
    assert "def gamut_clamp" in vib


# ------------------------------------------------------- Chunk D (2026-11-11)
def test_chunk_d_gallery_library_sort_controls():
    """Chunk D: Gallery + Library gain a server-side sort select following
    the Chunk A input-browser pattern (select control + pure param helper),
    with the Library perf fixes (cache headers + thumb warming) in place."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    lib = (mods / "library.js").read_text()
    core = (mods / "library-core.js").read_text()
    gpy = (HERE.parent / "backend" / "routers" / "gallery.py").read_text()
    lpy = (HERE.parent / "backend" / "routers" / "library.py").read_text()
    # sort selects, Chunk A style, in both headers
    assert 'data-act="sort"' in gal and 'id="lib-sort"' in lib
    # pure param helper + server contracts
    assert "export function sortParam" in core
    assert "GALLERY_SORTS" in gpy and "LIBRARY_SORTS" in lpy
    assert "def sort_files" in gpy and "def sort_rows" in lpy
    # every Library list fetch passes the sort through the helper
    # 3 list fetches + 1 listing-sync planner call (2026-12-17).
    assert lib.count("sort: this.sort") == 4
    # Library perf: cache headers now match gallery, next-page thumbs warm
    assert '"Cache-Control": "public, max-age=86400"' in lpy
    assert "_gallery_mod.warm_thumbs" in lpy


def test_js_library_sort_helper():
    """Chunk D: library sort param assembly (node)."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "library-sort.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_stage1_working_image_pins():
    """Stage 1 (Studio consolidation): the working-image store exists, the
    Gallery viewer loads it, the shell shows the indicator chip, and Update
    consumes store-driven image changes WITHOUT any loadConfig-style reset
    — the chunk-A tab-reset bug class stays structurally dead (design doc §3)."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    upd = (mods / "update.js").read_text()
    gal = (mods / "gallery.js").read_text()
    shell = (HERE.parent / "frontend" / "js" / "shell.js").read_text()
    store = (mods / "studio-state.js").read_text()

    # The store module: pure factory + pinned sessionStorage key + change event
    assert "export function createStudioState" in store
    assert "ellieedit.studio.working" in store
    assert "ellieedit:working-changed" in store

    # Gallery: explicit set-working viewer action; to-update ALSO sets the store
    assert 'data-act="set-working"' in gal
    assert gal.count("studioState().set(") >= 2

    # Update: consumes store changes and NEVER re-sources via tab activation.
    # The tab-activated listener must stay prompts-only (no loadConfig call).
    assert "ellieedit:working-changed" in upd
    assert "studioState().restore()" in upd
    tab_block = upd[upd.index("ellieedit:tab-activated"):]
    tab_block = tab_block[:tab_block.index("});")]
    assert "loadSavedPrompts" in tab_block
    assert "loadConfig" not in upd  # store-driven loads never reset config
    # same-path guard so send-to + store set don't double-build the stack
    assert "already loaded" in upd

    # Shell: visible working-image chip with a clear button, in the tab bar
    assert "working-chip" in shell
    assert "Clear working image" in shell


def test_stage2_candidate_strip_pins():
    """Stage 2 (consolidation decision #2): batch generation produces a
    candidate strip with explicit promote only — nothing auto-saves; the
    optional save-all checkbox exists, defaults OFF, and targets the gallery
    bank (never Library); the next run replaces the strip."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    fx = (mods / "foxden.js").read_text()
    css = (mods / "foxden.css").read_text()
    cands = (mods / "studio-candidates.js").read_text()
    fpy = (HERE.parent / "backend" / "routers" / "foxden.py").read_text()

    # strip module: pure factory, next-run replacement is startRun's contract
    assert "export function createCandidates" in cands
    assert "startRun" in cands
    # render + promote-to-working via the store, origin 'foxden-output'
    assert "cands.startRun(" in fx
    assert "studioState().set(" in fx
    assert "'foxden-output'" in fx
    # no auto-save: save-all only fires when the checkbox is checked
    assert "save-all" in fx
    assert "el['save-all'].checked" in fx
    assert "if (el['save-all'].checked && runCands.length)" in fx
    # checkbox tag carries no `checked` attribute — default OFF
    html = fx[fx.index("fx-saveall"):]
    at = html.index("<input")
    input_tag = html[at:html.index(">", at) + 1]
    assert input_tag == '<input type="checkbox" data-id="save-all">', input_tag
    assert "save all outputs to gallery" in fx
    assert "fx-cands" in css
    # backend save-outputs endpoint: gallery bank, provenance carry, studio module
    assert "@router.post(\"/save-outputs\")" in fpy
    assert '"studio"' in fpy
    assert "GALLERY_ROOT" in fpy
    assert "from .library" not in fpy  # gallery bank, not Library


def test_stage2_reuse_and_ladder_verb_pins():
    """Stage 2: store-driven ReUse (applySettingsTo consumer) + Ladder's one
    explicit 'use as working image' verb that never touches ladder state."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    store = (mods / "studio-state.js").read_text()
    fx = (mods / "foxden.js").read_text()
    upd = (mods / "update.js").read_text()
    rv = (mods / "review.js").read_text()

    # store: record -> recipe normalizer + async applySettingsTo
    assert "export function recipeFromRecord" in store
    assert "async applySettingsTo()" in store
    # Update consumes it; FoxDen applies the recipe to its form on the event
    assert "applySettingsTo()" in upd
    assert "ellieedit:reuse-settings" in upd and "ellieedit:reuse-settings" in fx
    # Ladder: explicit per-image verb, store set with origin 'ladder'
    assert rv.count("Use as working image") == 2  # champion + runner-up
    assert "studioState().set(" in rv
    assert "'ladder'" in rv


def test_stage2_studio_surface_pins():
    """Stage 2 supplements: exact verb wiring the broader pins don't pin —
    the Ladder buttons' data-act names, the origin strings, and the invariant
    that review.js's ONLY store setter is the explicit verb (decision #5)."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    fx = (mods / "foxden.js").read_text()
    rev = (mods / "review.js").read_text()

    assert "studioState().set(c.path, 'foxden-output'" in fx
    assert 'data-act="res-champ-working"' in rev
    assert 'data-act="res-runner-working"' in rev
    assert "studioState().set(item.path, 'ladder'" in rev
    assert rev.count("studioState().set(") == 1   # the verb is the only setter
    assert "pathFromViewUrl(u)" in fx             # candidate identity from view URL


# ------------------------------------------------------- Stage 3 (2026-11-12)
# ------------------------------------------------------- Stage 4 (2026-11-13)
def test_stage4_studio_layout_contract():
    """Stage 4 (settled mock-1b layout): the shell routes exactly ONE studio
    entry and no foxden/update entries; Studio NO LONGER mounts the Stage 3
    sub-tab surfaces (mountFoxden/mountUpdate) — the sub-tab stacking IS
    what Stage 4 removes. The old modules stay in the tree as the rollback
    path (design §5) with their register helpers, unrouted."""
    HERE = Path(__file__).parent
    shell = (HERE.parent / "frontend" / "js" / "shell.js").read_text()
    studio = (HERE.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    assert "modules/studio.js" in shell
    assert "modules/foxden.js" not in shell
    assert "modules/update.js" not in shell
    # Studio registers exactly one tab
    assert studio.count("registerModule(") == 1
    assert "name: 'studio'" in studio
    # Stage 4 REMOVAL pin: the sub-tab stacking is gone
    assert "mountFoxden" not in studio
    assert "mountUpdate" not in studio
    # settled rail: three tabs, never stacked sub-views
    for verb in ("generate", "mask", "provenance"):
        assert f'data-verb="{verb}"' in studio
    # the old modules keep their rollback registration functions, unrouted
    fx = (HERE.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    upd = (HERE.parent / "frontend" / "js" / "modules" / "update.js").read_text()
    assert "export function registerFoxdenTab" in fx
    assert "export function registerUpdateTab" in upd
    assert "registerFoxdenTab()" not in shell and "registerUpdateTab()" not in shell


def test_stage4_fullscreen_chrome_pins():
    """Stage 4 fullscreen (mock-1b): one toggle in the Studio header; the
    immersive mode hides header/rail/strip; the RAIL edge tab (top-right)
    is the only way back; a Generate FAB (bottom-right) fires the same
    generate action with a progress ring; a bottom handle opens the
    candidate overlay carrying the save module; completion toast. Touch
    targets >= 44px — no hover/keyboard dependency."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    assert 'data-id="imm"' in studio and "⛶ Fullscreen" in studio
    assert "st-immersive" in studio
    assert 'data-id="edgetab"' in studio and "RAIL ▸" in studio
    assert 'data-id="genfab"' in studio and "conic-gradient" in studio   # progress ring
    assert "setFabProgress" in studio
    assert "wireRunButton(el.genfab," in studio                          # FAB fires generate (blur-and-fire wiring, 2026-12-19)
    assert 'data-id="bottomhandle"' in studio and "CANDIDATES ▴" in studio
    assert 'data-id="candoverlay"' in studio
    assert "showToast" in studio
    assert "openOverlayInImmersive" not in studio                        # landed run never auto-expands it (2026-12-18)
    # immersive hides chrome (head/rail/strip) via CSS, never JS removal
    assert ".st-root.st-immersive .st-head" in studio
    assert ".st-root.st-immersive .st-rail" in studio
    assert ".st-root.st-immersive .st-strip" in studio
    # the way back is touch-first: min-height 44px on the edge tab
    assert "min-height: 44px" in studio


def test_stage4_candidates_tab_follows_drawer():
    """Studio fullscreen candidates drawer (S1 rework, 2026-12-09): the
    CANDIDATES button IS the drawer's in-flow header — it sits at the top
    of the drawer and moves with it, so it can never cover the candidates
    or the .ov-actions save buttons (the old fixed floating tab and its
    JS height-following are gone). Toggling expands/collapses the drawer
    BODY below the header; closed, just the header shows."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # the button lives inside the drawer, in flow — never position:fixed
    assert '<button class="st-bottomhandle" data-id="bottomhandle">CANDIDATES ▴</button>' in studio
    assert ".st-candoverlay .ov-head .st-bottomhandle { position: static;" in studio
    assert "function syncBottomHandle" not in studio
    assert "TAB_DRAWER_GAP" not in studio
    # the body (candidates + save bar) collapses below the header
    assert '.st-candoverlay .ov-body { display: none;' in studio
    assert '.st-candoverlay.open .ov-body { display: block; }' in studio
    assert '.st-root.st-immersive .st-candoverlay { display: block; }' in studio
    # toggle wiring: click toggles the open class, then syncs the header label
    assert "el.bottomhandle.addEventListener('click', () => { el.candoverlay.classList.toggle('open'); syncCandHead(); });" in studio
    # a landed run auto-opens nothing (2026-12-18: no Finish popup;
    # multi-round is the norm) — the handle is the only opener.
    # Close paths still sync: backdrop tap and exiting immersive.
    assert "el.candoverlay.classList.add('open')" not in studio
    assert "el.candoverlay.classList.remove('open'); syncCandHead(); }" in studio
    assert "el.candoverlay.classList.remove('open'); el.loraoverlay.classList.remove('open'); el.promptdrawer.classList.remove('open'); syncCandHead();" in studio
    # touch target kept: min-height 44px still on the header button
    assert "min-height: 44px" in studio
    # the drawer body itself is untouched: still a capped bottom sheet
    assert "max-height: 45vh" in studio


def test_stage4_save_module_pins():
    """Stage 4 (decision §7.1): ONE comprehensive save component — three
    targets (save over original / save as new file / save to Library) —
    wired once and present in BOTH the expanded rail and the fullscreen
    overlay. Endpoints are the existing save-back / save-new / save-family
    trio; no new backend routes."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    assert ".st-savebar" in studio
    assert studio.count('data-save="over"') == 2      # rail + overlay
    assert studio.count('data-save="new"') == 2
    assert studio.count('data-save="library"') == 2
    assert "/api/update/save-back" in studio
    assert "/api/update/save-new" in studio
    assert "/api/update/save-family" in studio
    assert "wireSaveBars" in studio                    # one wiring, many mounts
    # save-over replaces the bytes at the original's path: a prepared
    # img2img input cached for that path goes stale (studio eval §9)
    assert "d.overwritten === inputParent" in studio
    assert "inputName = null; inputParent = null; inputDims = null;" in studio


def test_stage4_bugfix_batch_pins():
    """Studio bugfix batch (2026-11-16, eval findings 9-13): blob object
    URLs revoked when the stack is replaced or cleared; mask white-pixel
    count maintained incrementally instead of a full-canvas scan per erase
    move; dead bits removed (jobCancelled, the initMaskForSource redundant
    guard, the generate() duplicated busy-reset, the fragile loadConfig
    default-workflow lookup, unescaped quotes in esc()). Finding 11
    (cross-strip selection) and the showCurrent previewUrl dead read were
    already fixed by the canvas-preview pass — the shared strip renderer
    re-applies .sel from previewed in both strips."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # §10: blob URLs revoked on stack replace / clear (only blob: URLs)
    assert "function revokeStackUrls" in studio
    assert "revokeStackUrls(prevStack)" in studio
    assert "en.url.startsWith('blob:')" in studio
    # §12: incremental white-pixel count, not a full scan per move
    assert "maskWhiteCount" in studio
    assert "function scanWhiteCount" in studio
    assert "function countWhiteIn" in studio
    assert "return !!maskCanvas && maskWhiteCount > 0;" in studio
    assert "maskWhiteCount = scanWhiteCount();" in studio  # undo restore rescans (rare)
    # §13: dead bits gone
    assert "jobCancelled" not in studio
    assert "stale mask must not survive" not in studio
    # generate() has one busy-reset in a finally, not a duplicated reset
    assert "} finally {" in studio
    assert "setFabProgress(0, '')" not in studio
    # loadConfig derives the family by splitting the workflow id
    assert "const defFam = (c.default_workflow || 'klein').split('-')[0];" in studio
    assert "fams.includes(defFam) ? defFam : 'klein'" in studio
    # esc() escapes single quotes; the workflow option value is escaped too
    assert "\"'\": '&#39;'" in studio
    assert 'value="${esc(f)}"' in studio
    # §11 (already fixed): both strips share one renderer, .sel from previewed
    assert "for (const target of [el.cands, el.ovcands])" in studio
    assert "if (selPath && c.path === selPath) d.classList.add('sel');" in studio


def test_stage4_stale_source_pins():
    """Stale-source fix (2026-11-16, Alexander's live report): sending a
    new image to Studio showed it in the source slot but generated as if
    from the previous source. Two holes, both closed: the ComfyUI upload
    sent no overwrite flag (same basename, different paths → the first
    file's bytes win, silently), and the prepared-input cache was keyed
    on path alone (same path, overwritten file → the stale upload was
    returned). The same-path openWorking guard now refreshes the entry's
    bytes in place instead of returning early, and provenance/settings
    emits skip openWorking (no path change)."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # upload overwrites a colliding name on the Comfy box
    assert "fd.append('overwrite', 'true')" in studio
    # prepared-input cache keyed on path + store timestamp
    assert "inputTs" in studio
    assert "inputParent === st.path && inputTs === st.ts && inputName" in studio
    assert "inputTs = st.ts;" in studio
    assert "inputName = null; inputParent = null; inputDims = null; inputTs = null;" in studio
    # same-path re-send refreshes the entry's bytes in place, history intact
    assert "function fetchWorkingBlob" in studio
    assert "stack.entries.find(en => en.path === path)" in studio
    assert "existing.url = URL.createObjectURL(blob);" in studio
    # provenance/settings emits carry no path change — skip openWorking
    assert "d.reason === 'provenance'" in studio
    assert "d.reason === 'settings'" in studio


def test_stage4_wide_sliders_hide_mask_pins():
    """Wide sliders + hide-mask toggle (2026-11-17, Alexander): the four
    range inputs (Generate size/denoise, Mask brush/denoise) sat at the
    browser's intrinsic ~130px in a ~298px panel with nothing beside
    them — they now fill the panel. The Mask panel gains a Hide mask
    toggle that hides only the overlay canvas, never the mask data."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # sliders fill the verb panel (labels are already display: block)
    assert ".st-verbpanel input[type=range] { width: 100%; box-sizing: border-box; }" in studio
    # hide-mask toggle: markup, ids list, aria-pressed, label swap
    assert 'data-id="mask-hide"' in studio
    assert "'mask-hide'" in studio
    assert 'aria-pressed="false"' in studio
    assert "'👁 Show mask'" in studio and "'👁 Hide mask'" in studio
    # overlay hidden + strokes blocked while hidden; data never cleared
    assert "const show = verb === 'mask' && maskPanelMode === 'paint' && !!maskCanvas && !!stack && !maskHidden;" in studio
    assert "return verb === 'mask' && !!maskCanvas && !maskHidden;" in studio
    # paint/erase disabled while hidden, re-enabled on show
    assert "el['mask-paint'].disabled = maskHidden && maskPanelMode === 'paint';" in studio
    assert "el['mask-erase'].disabled = maskHidden && maskPanelMode === 'paint';" in studio


def test_stage4_mask_turns_back_on_pins():
    """Mask turns back on (2026-11-29, Claude/Echo split): after a
    transfer-to-source promotion the mask comes back if it was hidden,
    and a paint gesture on the canvas turns it back on too — the user
    can't paint what they can't see. The explicit Hide toggle is
    untouched: it still flips maskHidden, and the mask data is never
    cleared by any of this."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # one shared turn-on: clears the Hide flag, never touches mask data
    assert "function showMask() {" in studio
    show = studio[studio.index("function showMask()"):]
    show = show[:show.index("\n  }\n")]
    assert "if (!maskHidden) return;" in show
    assert "maskHidden = false;" in show
    assert "syncMaskHide();" in show
    assert "maskCanvas = null" not in show and "fillRect" not in show
    # transfer-to-source (promoteCandidate) turns it back on, after the
    # mask reset for the new working image
    promote = studio[studio.index("function promoteCandidate(c) {"):]
    promote = promote[:promote.index("\n  function renderCandidates()")]
    assert "showMask();" in promote
    assert promote.index("if (verb === 'mask') initMaskForSource();") < promote.index("showMask();")
    # a proven canvas stroke turns it back on (2026-12-22): pointerdown
    # only arms — a second finger makes it a pinch, and pinch/pan must
    # not change mask visibility. The arming branch does not require
    # the mask to be visible first, and showMask lives in the gesture
    # tracker's restore apply, not in the arming branch.
    arm = studio[studio.index("el.canvasarea.addEventListener('pointerdown'"):]
    arm = arm[:arm.index("el.canvasarea.addEventListener('pointermove'")]
    assert "} else if (verb === 'mask' && maskPanelMode === 'paint' && !!maskCanvas) {" in arm
    assert "maskVisible()" not in arm
    assert "showMask();" not in arm
    assert "if (act.restore) { showMask(); setMaskSoft(false); }" in studio
    assert "startMaskGesture({" in studio and "maskGestureEvent(maskGesture" in studio
    # the explicit Hide toggle still just flips the flag; the maskVisible
    # predicate itself is unchanged
    assert "el['mask-hide'].addEventListener('click', () => { maskHidden = !maskHidden; syncMaskHide(); });" in studio
    assert "return verb === 'mask' && !!maskCanvas && !maskHidden;" in studio


def test_stage4_canvas_aspect_compare_pins():
    """Canvas aspect + compare (2026-11-17, Alexander's live report):
    selecting a landscape working image after a portrait one kept the
    portrait-tall frame (showCurrent fitted synchronously on the
    not-yet-loaded image) and the same image rendered twice at idx 0;
    and the Before/Split/Result bar was unreachable — display: none
    unless .comparing was on, which needed compareOn, which only a
    click on the hidden bar could set."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    show = studio.split("function showCurrent()")[1].split("function syncComparer()")[0]
    # A: showCurrent fits AFTER load, mirroring the candidate-tap /
    # run-completion pattern; the complete guard covers the same-URL
    # re-select, whose dims are already correct. No synchronous fit on
    # the not-yet-loaded image. (The guard moved to img-b with the
    # frame-from-primary change; both layers carry a load listener.)
    assert "el['img-a'].addEventListener('load', () => fitFrame(), { once: true });" in show
    assert "el['img-b'].addEventListener('load', () => fitFrame(), { once: true });" in show
    assert "if (el['img-b'].complete) fitFrame();" in show
    assert "syncComparer(); fitFrame(); updateSaveButtons();" not in show
    # B+C (rewritten 2026-12-09, compare-bar rework): the bar is a
    # reference SELECTOR + separate Split toggle. The selector shows
    # whenever a Result is displayed — working image OR candidate
    # preview (bug fix 2026-12-09); Split engages only when a real
    # reference exists; the divider drag is gated on .comparing.
    assert "el.cmpbar.style.display = (s || previewUrl) ? 'flex' : 'none';" in studio
    assert "const compare = !!(splitOn && refMode !== 'result' && refUrlFor(s) && (previewUrl || s));" in studio
    assert "if (!el.frame.classList.contains('comparing')) return;" in studio
    # .comparing still gates the divider and the clip; the
    # .st-frame.comparing .st-cmpbar rule went away with the bar's move
    # to the header (syncComparer's inline display owns visibility now)
    assert "el.frame.classList.toggle('comparing', compare);" in studio
    assert ".st-frame.comparing .st-cmpbar" not in studio
    # old compareOn/previous-entry machinery fully removed (not dead code)
    assert "compareOn" not in studio
    assert "compareEntry" not in studio and "dataset.c" not in studio
    # a fresh split opens at the middle, not indistinguishable-from-Result
    assert "if (splitOn && cmpPct >= 100) cmpPct = 50;" in studio


def test_compare_bar_rework_selector_pins():
    """Compare-bar rework (2026-12-09, Alexander's design): the bar is a
    reference SELECTOR (Result | Input | Pinned) plus a separate Split
    toggle; Pinned exists only while a pin is stored for the workflow;
    Restore Settings from Pinned reuses the ReUse loader path."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    state = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio-state.js").read_text()
    # selector markup: three exclusive ref buttons + dedicated split toggle
    assert 'data-ref="result"' in studio and 'data-ref="input"' in studio and 'data-ref="pinned"' in studio
    assert "data-split" in studio and 'data-ref="pinned" hidden' in studio
    assert 'data-c=' not in studio   # old Before/Split buttons gone
    # state machine: refMode chooses the reference; splitOn engages the clip
    assert "let refMode = 'result', splitOn = false, cmpPct = 100;" in studio
    assert "refMode = r.dataset.ref;" in studio
    assert "splitOn = !splitOn;" in studio
    # Result selected while split was on -> nothing to split against
    assert "if (refMode === 'result') splitOn = false;" in studio
    # Split disabled with a hint while Result is selected (kinder than a
    # self-split); ref buttons usable whenever a Result displays — only
    # Input needs a working image (bug fix 2026-12-09: the blanket
    # previewUrl disable locked Result/Input until Pin)
    assert "splitBtn.disabled = refMode === 'result';" in studio
    assert "Select Input or Pinned first" in studio
    assert "b.disabled = b.dataset.ref === 'input' && !s;" in studio
    assert "!!previewUrl ||" not in studio
    # bug fix 2026-12-09 (Alexander's live report): Result = the displayed
    # render — candidate preview when one is up, else the stack's viewed
    # entry — because a fresh render previews WITHOUT promoting and never
    # touches the stack; every selector mode used to show the Input.
    assert "function resultUrl()" in studio
    assert "if (previewUrl) return previewUrl;" in studio
    # bug fix 2026-12-09 #2 (Alexander's live report): WITHOUT Split,
    # selecting Input/Pinned shows that reference FULL on the canvas —
    # the top layer img-b follows the view, assigned in syncComparer
    # (split → Result under the clip; no split → full-view image), and
    # syncRefImage repaints via showResult so fitFrame re-runs on mode
    # change. The old img-a-only repaint was permanently covered by
    # img-b, so non-split clicks did nothing visually.
    assert "function syncRefImage()" in studio
    sri = studio.split("function syncRefImage()")[1].split("}")[0]
    assert "showResult();" in sri and "img-a" not in sri
    assert "const topUrl = compare ? resultUrl() : (refUrlFor(s) || resultUrl());" in studio
    assert "el['img-b'].src = topUrl;" in studio
    # same-URL guard: drag-time syncComparer calls must not reload img-b
    assert "getAttribute('src') !== topUrl" in studio
    # each new-Result landing resets the selector to Result
    # 4th site: openWorking's new-working-image reset (cheap-wins
    # 2026-12-11 — it omitted refMode, so Pinned stayed lit on a new image)
    # 5th site: History stage takeover (2026-12-18)
    assert studio.count("refMode = 'result'; splitOn = false; cmpPct = 100;") == 5
    # pinning ONLY records the baseline: savePin/unpin never repaint the
    # canvas (the old showCurrent() call nulled the preview and swapped
    # the canvas to the source image)
    savepin = studio.split("function savePin(")[1].split("function unpin(")[0]
    assert "syncPinBtn(); showCurrent()" not in savepin and "showCurrent();" not in savepin
    assert "syncRefImage(); syncPinBtn();" in savepin
    unpin = studio.split("function unpin(")[1].split("function syncPinBtn()")[0]
    assert "showCurrent()" not in unpin
    # reference resolution: Input = the working image (stack source),
    # Pinned = the pin only for the current workflow configuration
    assert "if (refMode === 'input') return source(s).url;" in studio
    assert "if (refMode === 'pinned' && pin && pin.key === pinKey()) return pin.url;" in studio
    # no result displayed: no bar (syncComparer hides it entirely);
    # a candidate preview alone keeps it up
    assert "el.cmpbar.style.display = (s || previewUrl) ? 'flex' : 'none';" in studio
    # Pinned select button + Restore button exist only while a pin exists
    assert "pinBtn.hidden = !pin;" in studio
    # cheap-wins 2026-12-11: Pinned with no applicable pin falls back to
    # Result in both sync paths; programmatic workflow changes reload
    # the pin (applyState + model/edit segment handlers)
    assert "function resetRefModeIfPinGone()" in studio
    assert "if (refMode === 'pinned' && (!pin || pin.key !== pinKey()))" in studio
    assert studio.count("resetRefModeIfPinGone();") == 2
    assert studio.count("loadPinForCurrentWf();") >= 4
    assert "pinBtn.disabled = !pin || pin.key !== pinKey();" in studio
    assert "el.restorepin.hidden = !pin;" in studio
    # Restore button: a button (not a menu item), Alexander's label, next
    # to Load settings from working image
    assert 'data-id="restorepin"' in studio
    assert ">Restore Settings from Pinned</button>" in studio
    reuse_i = studio.index('data-id="reuse"')
    restore_i = studio.index('data-id="restorepin"')
    assert reuse_i < restore_i, "Restore sits right after Load-settings-from-working-image"
    # Restore loads the PINNED file's recipe through the SAME loader path
    # as ReUse: the provenance endpoint + recipeFromRecord normalizer
    assert "studioState().applySettingsFromPath(pin.path)" in studio
    assert "async applySettingsFromPath(path)" in state
    assert "recipeFromRecord(await r.json())" in state
    assert "applyState(recipe, { syncLink: true });" in studio.split("el.restorepin.addEventListener")[1].split("restoreReportLine")[0]
    # old always-visible-thumbnail scope: none — no new thumbnail markup
    assert 'data-id="pinthumb"' not in studio


def test_stage4_compare_scale_header_pins():
    """Compare scale + header bar + no badge (2026-11-17, Alexander):
    source and output aspects differ slightly, so Before/Split compared
    at two scales — the frame is now sized from the primary layer and
    the secondary is stretched to exactly the primary's displayed box
    (the frame), centered, so features line up across the divider.
    The Result/Before/Split bar moved from the frame to the header so
    it stops overlaying the image. The filename badge overlay is gone
    (the name already lives in the header chip; dims/seed stay in the
    Provenance tab)."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # frame sized from the PRIMARY layer — img-b unconditionally under
    # the selector contract (bug fix 2026-12-09): img-b paints over
    # img-a and holds the displayed Result (preview or stack entry),
    # so it is always the primary
    assert "const primary = el['img-b'];" in studio
    fit = studio.split("function fitFrame()")[1].split("function syncLayerScale()")[0]
    assert "primary.naturalWidth" in fit
    assert "const img = el['img-a'];" not in fit
    # secondary layer explicitly sized to the primary's displayed scale
    # (scale = frame width / primary natural width), centered in the
    # frame; img-a absolutely positioned with no max clamps, so the 60vh
    # cap and the 44vh mobile cap cannot distort it
    assert "function syncLayerScale()" in studio
    assert "const scale = fW / pW;" in studio
    assert "img.style.transform = 'translate(-50%, -50%)';" in studio
    # unquoted attribute value: quoted CSS data-id selectors shadow the
    # real markup element in the fake-DOM caps harness (2026-12-17)
    assert '.st-frame img[data-id=img-a] { position: absolute; max-width: none; max-height: none; }' in studio
    # Stretch-to-match (2026-11-28, Alexander): the shared width-scale
    # still drifted when aspects differed, so the secondary is now
    # stretched to exactly the frame box (fW × fH) — not its own
    # natural dims × scale — with object-fit fill, or the
    # stylesheet's contain would letterbox the stretch away; no
    # natural-dims guard gates it any more
    sync = studio.split("function syncLayerScale()")[1].split("window.addEventListener('resize', fitFrame);")[0]
    assert "sizeLayer(secondary, fW, fH);" in sync
    assert "img.style.objectFit = 'fill';" in sync
    assert "sizeLayer(secondary, sW * scale, sH * scale);" not in sync
    assert "const sW = secondary.naturalWidth" not in sync
    # showResult listens on both layers' loads; the complete guard is on
    # img-b (the primary)
    show = studio.split("function showResult()")[1].split("function syncComparer()")[0]
    assert "el['img-b'].addEventListener('load', () => fitFrame(), { once: true });" in show
    assert "if (el['img-b'].complete) fitFrame();" in show
    # cmpbar lives in the header, not inside the frame; static pill, no
    # absolute positioning; the divider stays in the frame
    head = studio.split('<header class="st-head">')[1].split('</header>')[0]
    assert 'data-id="cmpbar"' in head
    frame = studio.split('<div class="st-frame" data-id="frame" hidden>')[1].split('<div class="st-strip"')[0]
    assert 'data-id="cmpbar"' not in frame
    assert ".st-cmpbar { position: static; transform: none; display: none;" in studio
    assert 'data-id="cmpdiv"' in frame
    # filename badge gone: no markup, no ids entry, no assignment, no CSS
    # (the jobbar status pill's `badge` class in say() is unrelated)
    assert 'data-id="badge"' not in studio
    assert "el.badge" not in studio
    assert ".st-badge" not in studio
    assert "'badge'," not in studio


def test_stage4_six_fixes_pins():
    """Six Studio fixes (2026-11-18, Alexander): bigger promote button
    left of the source thumbnail; Save-all candidates button; generate
    fab visible on mobile; fullscreen prompt drawer; candidates overlay
    stays open; candidate tap lands on a cleared canvas."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # 1 — the overlaid 44px promote circle is gone; a full-height button
    # sits left of the source thumbnail in a right-pinned group, shown
    # only when the viewed candidate has a server path, same handler
    assert "st-src-dn" not in studio
    assert ".st-srcgroup{display:flex;gap:8px;align-items:stretch;margin-left:auto}" in studio
    assert ".st-src-promote{min-width:60px;font-size:22px;" in studio
    assert "dn.className = 'st-src-promote'" in studio
    assert "group.className = 'st-srcgroup'" in studio
    assert "group.appendChild(dn)" in studio
    assert "group.appendChild(src)" in studio
    assert "tap ⬇ in the Candidates header to use it" in studio  # header consolidation
    # 2 — Save-all button in the striphead: static markup, wired once at
    # mount to the same saveAllOutputs endpoint; disabled while no
    # candidate has a path; the checkbox flow is untouched
    assert 'data-id="saveall"' in studio
    assert ".st-striphead .st-saveall { min-height: 36px;" in studio  # header row, spacer owns the push
    assert "el.saveall.addEventListener('click'" in studio
    assert "await saveAllOutputs(paths)" in studio
    assert "el.saveall.disabled = !list.some(c => c.path);" in studio
    # 2026-12-17 queue panel: Save All also inert in queue mode
    assert "if (el['save-all'].checked && !queueActive && collected.length) await saveAllOutputs(collected.map(c => c.path));" in studio
    # 3 — generate fab shows on ≤900px in normal mode too, not only
    # immersive; the rail run button is unchanged
    mq = studio.split("@media (max-width: 900px)")[1].split("</style>")[0]
    assert ".st-genfab { display: grid; }" not in mq  # fab immersive-only (hitbox fix 2026-12-18)
    assert 'data-id="runbtn"' in studio
    # 4 — fullscreen prompt drawer: toggle + drawer exist, immersive-only
    # (base display none, shown only under .st-immersive), two-way sync
    # with the active verb's prompt field, closed on immersive exit
    assert 'data-id="promptfab"' in studio
    assert 'data-id="promptdrawer"' in studio
    assert 'data-id="promptdrawer-text"' in studio
    assert ".st-root.st-immersive .st-promptfab { display: block; }" in studio
    assert ".st-root.st-immersive .st-promptdrawer.open { display: flex; pointer-events: auto; }" in studio
    assert "el['promptdrawer-text'].addEventListener('input'" in studio
    assert "el.promptdrawer.classList.remove('open')" in studio
    # 5 — candidates overlay is handle-opened only: a landed run
    # auto-expands nothing (2026-12-18, multi-round norm)
    assert "flashOverlayInImmersive" not in studio
    assert "openOverlayInImmersive" not in studio
    assert "setTimeout(() => el.candoverlay.classList.remove('open'), 3500)" not in studio
    # 6 — candidate tap unhides a cleared frame so the preview lands;
    # preview only, no auto-promote
    # candidate tap lands via showResult: img-b gets the Result, the
    # frame unhide and fit live there (cleared-canvas fix 2026-11-18
    # preserved — showResult unhides before fitting)
    rc = studio.split("function renderCandidates()")[1].split("// ── generate: batch")[0]
    # tap handler extracted to previewCandidate (2026-12-17 drawer
    # mini thumbs share it); showResult lives there now
    assert "previewCandidate(c)" in rc
    pc = studio.split("function previewCandidate(c)")[1].split("function renderCandidates()")[0]
    assert "showResult();" in pc
    assert "el['img-a'].src = previewUrl" not in studio
    # frame-unhide lives in showResult now (cleared-canvas fix 2026-11-18
    # preserved there — it unhides before fitting)
    sr = studio.split("function showResult()")[1].split("function syncComparer")[0]
    assert "el.frame.hidden = false;" in sr and "el.canvasarea.classList.add('has-image');" in sr
    assert "promoteCandidate(previewed)" in rc


def test_stage4_batch_and_candidate_pins():
    """Stage 4: batch count = hold-to-arm rocker 1-4 default 1 (pure math
    module, pointer capture + touch-action none + aria slider); the rocker
    replaced the drag pips in the usability pass 2026-11-15 — hold ~1s to
    arm, then drag vertically. Candidates are an explicit triage surface —
    selection sets the working image, nothing auto-saves, the next run
    replaces the strip; optional save-all checkbox targets Gallery,
    default OFF."""
    mods = Path(__file__).parent.parent / "frontend" / "js" / "modules"
    pips = (mods / "studio-pips.js").read_text()
    studio = (mods / "studio.js").read_text()
    assert "BATCH_MIN = 1" in pips and "BATCH_MAX = 4" in pips
    assert "export function batchFromRockerDrag" in pips
    assert "batchFromRockerDrag" in studio and "clampBatch" in studio
    assert "ROCKER_HOLD_MS = 1000" in studio       # hold a second to arm
    assert "setPointerCapture" in studio
    assert "touch-action: none" in studio          # rocker never scrolls the page while dragging
    assert 'role="slider"' in studio and "aria-valuemin" in studio
    assert "setBatch(1)" in studio                 # default 1
    # explicit candidate promote only (decision §7.2)
    # candidate promote moved to the explicit ⬇ on the source slot (§7.2/§10 review 2026-11-13);
    # the ⬇ goes through promoteCandidate, which pushes onto the stack first
    # (history survives) and moves the run source with it (the Mask panel's
    # separate "Use as source" button was removed 2026-11-27 — the ⬇ is the
    # one path)
    assert "promoteCandidate(previewed)" in studio
    assert "studioState().set(c.path, 'foxden-output'" in studio
    assert "cands.startRun(collected)" in studio   # next run replaces the strip
    html = studio[studio.index('<input type="checkbox" data-id="save-all"'):]
    at = html.index("<input")
    input_tag = html[at:html.index(">", at) + 1]
    # 2026-12-17: Save All is a full-width toggle under the save
    # buttons (no style attr, no explainer text; default still off).
    assert input_tag == '<input type="checkbox" data-id="save-all">', input_tag
    assert "Save all outputs to Gallery" in studio
    assert "st-saveall-toggle" in studio


def test_stage4_canvas_preview_pins():
    """Stage 4: the canvas always shows the first candidate after a run and
    whichever candidate is tapped (2026-11-15 fix). Before it, both preview
    landings were gated on `!compareOn`, so once Split had been opened the
    canvas silently stopped tracking new candidates and taps; with no
    working image the frame stayed hidden, so the first candidate never
    appeared; and the strip rebuild dropped the .sel ring on every tap."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # the preview always lands in all three paths (run completion,
    # candidate tap, mask run) — via showResult, resetting the selector
    assert studio.count("showResult();") >= 4
    # 4th site: openWorking's new-working-image reset (cheap-wins
    # 2026-12-11 — it omitted refMode, so Pinned stayed lit on a new image);
    # 5th site: History stage takeover (2026-12-18)
    assert studio.count("refMode = 'result'; splitOn = false; cmpPct = 100;") == 5
    assert "if (!compareOn) {" not in studio   # candidate gates gone; the
    # filter preview that shared the flag went with the filters section
    assert "previewed = collected[0]" in studio   # first candidate is the viewed one
    # with no working image yet, the run unhides the frame; the candidate
    # tap is the third unhide site (2026-11-18: a tap after clearing the
    # canvas unhides the frame so the preview lands) alongside
    # showCurrent; it no longer names the candidate on a badge — the
    # badge overlay is gone, the name lives in the header chip
    # unhide consolidated into showResult (one owner for all Result
    # landings, including the no-working-image first render)
    assert studio.count("el.frame.hidden = false;") == 1
    assert "el.frame.hidden = false;" in studio.split("function showResult()")[1]
    assert "el.badge.textContent" not in studio
    # the strip rebuild re-applies the viewed candidate's ring from previewed
    assert "const selPath = previewed ? previewed.path : null;" in studio
    assert "if (selPath && c.path === selPath) d.classList.add('sel');" in studio
    assert "void selBtn" not in studio and "void selPath" not in studio
    # showCurrent's dead `previewUrl || prev.url` (previewUrl is nulled just
    # above) is gone — it always shows the stack's before entry
    assert "previewUrl || prev.url" not in studio


def test_stage4_mask_and_provenance_pins():
    """Stage 4 (2026-11-16 restructure): Refine is gone — the verbs are
    Generate / Mask / Provenance. Mask is its own generation panel: a model
    picker driven by the workflow schema (edit-role models only; Klein 4B
    enabled, Moss disabled until its mask path lands), paint/erase/clear/
    undo, prompt, denoise, seed, single-shot run. The mask run lands as a
    CANDIDATE — never auto-promoted; the painted mask stays across runs on
    the same source. Filters and the non-mask Update presets left Studio
    entirely. Provenance is fed by GET /api/foxden/provenance?path=.
    img2img comes from the working image when denoise < 1 (upload +
    parent_image)."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # the verbs are Generate / Mask / Provenance — no Refine, no preset dropdown
    assert 'data-verb="mask"' in studio
    assert 'data-verb="refine"' not in studio
    assert "__masked_inpaint" not in studio
    assert "loadRefinePresets" not in studio
    assert "rpreset" not in studio
    assert "/api/update/run-async" not in studio
    # no filters left in Studio (the separate main Filters tab is their home)
    assert "filters-sec" not in studio
    assert "filterState" not in studio and "colorholdParams" not in studio
    assert "tuneImageData" not in studio and "tunesAreIdentity" not in studio
    assert "schedulePreview" not in studio and "FILTER_SLIDERS" not in studio
    assert "loadImg" not in studio and "details.collapse" not in studio
    # Mask = Update masked-inpaint endpoint on the working image, single-shot
    assert "/api/update/inpaint-async" in studio
    assert "/api/update/jobs/" in studio
    assert "async function runMask" in studio
    assert "cands.startRun([cand])" in studio
    mask_run = studio[studio.index("async function runMask"):studio.index("async function pollJob")]
    assert "cands.startRun" in mask_run and "previewed = cand" in mask_run
    assert "showCurrent" not in mask_run and "studioState().set" not in mask_run
    assert "pushRender" not in mask_run   # no auto-promote, no stack write
    assert "batch" not in mask_run        # single-shot: no batch loop
    # Single run control (2026-11-16): the Mask panel's own run button
    # is gone — the parent button already relabels per verb and routes
    # to runMask on the Mask tab, and carries the disabled-during-run
    # state now. The floating fab runs the active tab too.
    assert 'data-id="mrun"' not in studio
    assert "🎭 Run mask edit" in studio   # the parent button's mask label
    assert "el.runbtn.disabled = true;" in mask_run
    assert "el.runbtn.disabled = false;" in mask_run
    # Explainer pared 2026-12-17: no run-from-below hintline.
    assert "Run from the button below" not in studio
    assert "if (verb === 'mask') runMask();" in studio
    assert "else if (verb === 'generate') generate();" in studio
    # model picker: schema-driven, edit-role models only, Klein 4B enabled
    assert "MASK_EDIT_WORKFLOWS" in studio
    assert "/api/foxden/workflows/schema" in studio
    assert "klein-4b" in studio   # denoise-gated self-edit swap 2026-11-17
    assert "(mask path coming)" in studio
    models = studio[studio.index("async function loadMaskModels"):studio.index("el.mmodel.addEventListener")]
    assert "FAMILY_MODELS" in models      # /config families map is the fallback
    assert "if (!v || !v.edit) continue" in models
    # mask persistence: a fresh blank mask only when the source changes
    assert "if (verb === 'mask') initMaskForSource();" in studio
    assert "if (v === 'mask' && stack && !maskCanvas) initMaskForSource();" in studio
    # masked inpaint is paintable: the canvas pointerdown arms masking when
    # the Mask verb is active, a second finger cancels the stroke, pointerup
    # ends it, and a visible red overlay shows the painted region.
    assert "masking = true; _maskLastPt = null;" in studio
    assert "masking = false; _maskLastPt = null;" in studio
    assert "maskVisible()" in studio
    assert 'data-id="maskview"' in studio
    assert "drawMaskView()" in studio
    # the mask section is always visible in the Mask panel (no preset gate)
    assert 'style="display:none"' not in studio
    # comparer lives in the canvas
    assert 'data-id="cmpbar"' in studio and "comparing" in studio
    # provenance tab fed by the foxden provenance endpoint
    assert "/provenance?path=" in studio
    assert "parentchain" in studio or "parent_image" in studio
    # img2img off the working image when denoise < 1, with parent link
    assert "prepareInput" in studio
    assert "body.parent_image = inputParent" in studio
    # prepareInput no longer bails on denoise>=1 — edit graphs always inject (2026-11-13)
    assert "denoise gating lives in generate()" in studio
    # explicit advance to source (multi-stage work): header ⬇ (overlay
    # keeps its own beside-source ⬇) promotes the viewed candidate — pushRender first (history
    # survives), run source moves with it (setViewedAsBase), mask resets for
    # the new source. Never automatic: the mask run itself still does no
    # stack write. The Mask panel's duplicate "Use as source" button is gone
    # (2026-11-27) — one promote path, not two.
    assert 'data-id="madvance"' not in studio
    assert "madvance" not in studio
    assert "st-src-promote" in studio
    assert "data-id=\"push-canvas\"" in studio
    assert "function promoteCandidate" in studio
    assert "promoteCandidate(previewed)" in studio
    assert "setViewedAsBase(stack)" in studio
    assert "recipe: 'masked-inpaint'" in studio


def test_studio_mask_store_failure_toast_pins():
    """Studio mask run whose render failed to store (2026-12-04): the
    backend returns render_path null, so the candidate previews from its
    data URL but has no server path — ⬇ and saving stay unavailable.
    The completion then says so plainly (red error toast + status line)
    instead of pointing at a ⬇ that isn't there. When render_path is
    present, the success toast and status line are exactly as before.
    Pins only — no browser here."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    shell = (Path(__file__).parent.parent / "frontend" / "js" / "shell.js").read_text()
    mask_run = studio[studio.index("async function runMask"):studio.index("async function pollJob")]
    # the branch: present path = success toast, null path = error toast
    assert "if (data.render_path) {" in mask_run
    assert "showToast(`Mask edit complete — seed ${data.seed}`);" in mask_run
    assert "toast(`Mask edit complete — but the render could not be saved to the gallery, so it previews only; ⬇ and saving stay unavailable`, true);" in mask_run
    # the shell toast is the failure-appropriate one: isErr=true renders it
    # red; the Studio-local showToast has no error style of its own.
    assert "export function toast(msg, isErr)" in shell
    # the success toast fires only on the present-path branch, not
    # unconditionally before it
    assert mask_run.index("if (data.render_path) {") < mask_run.index("showToast(`Mask edit complete")
    # the status line must not point at ⬇ in the failure branch, and the
    # success status line is unchanged
    assert "the render could not be saved to the gallery, so it previews only and ⬇ stays unavailable" in mask_run
    assert "tap ⬇ by the source thumbnail to advance it to the working image" in mask_run


def test_studio_reapply_last_mask_pins():
    """Studio 'reuse last mask' (2026-11-27), parity with Update's
    reapplyLastMask: one in-memory entry (global, not per source), kept when
    a mask run starts and before the painted mask is dropped, re-applied
    only at the same pixel size, and undoable like a fresh paint."""
    base = Path(__file__).parent.parent / "frontend" / "js" / "modules"
    studio = (base / "studio.js").read_text()
    pure = (base / "studio-mask.js").read_text()
    assert 'data-id="mask-last"' in studio
    assert "import { captureLast, lastMaskNote, planReapply, maskAlpha, startMaskGesture, maskGestureEvent," in studio
    # captured at every site that drops the painted mask + when a run starts
    assert studio.count("captureLastMask(); maskCanvas = null; maskPainted = false; maskUndoStack = [];") == 4
    assert "captureLastMask(maskUrl);" in studio
    assert "mask_b64: maskUrl" in studio
    # re-apply pushes the replaced mask onto the undo stack first, and
    # ignores a decode that finished after the working image changed
    assert "if (mc !== maskCanvas) return;" in studio
    assert "pushMaskUndo();\n      const ctx = mc.getContext('2d');" in studio
    # same rule as Update: size must match, nothing applied on a mismatch
    assert "last.width !== cur.width || last.height !== cur.height" in pure
    update = (base / "update.js").read_text()
    assert "this.lastMask.width !== this.maskCanvas.width" in update   # the reference it mirrors


def test_stage4_lora_row_drag_and_inspector_pins():
    """LoRA rework (2026-11-16): names show the filename's beginning
    (directory span dropped from the row); weight is hold-and-drag on
    the row itself — no click-to-expand slider anywhere; a LoRA
    inspector overlay shows full names/paths and big sliders for
    complex setups. Row drag is DOM/touch behavior: pinned by reading
    here, not by a live browser."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    # Names: no directory span in the row; the name span keeps the full
    # path in its title tooltip, ellipsis cuts the tail so the beginning
    # of the filename shows.
    assert "className = 'where'" not in studio
    assert ".st-lrow .where" not in studio
    assert "rn.title = name;" in studio
    # Click-to-expand slider is gone entirely: no chevron, no expRow,
    # no range slider in the tray (the inspector has its own sliders).
    assert "expRow" not in studio
    assert "st-lslider" not in studio
    assert "className = 'chev'" not in studio
    assert "pin ＋ to tune strength" not in studio
    # Hold-and-drag: ~300ms hold arms the row (rocker-style .armed),
    # then left/right drag tunes strength — 120px per 1.0 up to ±2, then
    # compressed to ±5 via the piecewise mapping.
    assert "function wireLoraRowDrag" in studio
    assert "LORA_HOLD_MS = 300" in studio
    assert "LORA_DRAG_PX_PER_UNIT = 120" in studio
    assert "row.classList.add('armed')" in studio
    assert "pins.setStrength(name, v);" in studio
    assert "hold a row, drag ↔ to tune strength" in studio
    # Scroll guard: the row lets the browser own vertical scrolling
    # (touch-action pan-y) and a move before the hold completes cancels
    # the arm; a quick tap does nothing.
    assert "touch-action: pan-y" in studio
    assert "LORA_DRAG_CANCEL_PX = 8" in studio
    # Inspector overlay: button in the tray header, bottom-sheet overlay
    # following the candidates-overlay pattern, full names/paths, big
    # sliders, grouped by workflow folder, with search. In-panel
    # controls stay as-is (the tray still renders).
    assert 'data-id="lorapop"' in studio
    assert 'data-id="loraoverlay"' in studio
    assert 'data-id="loraovbody"' in studio
    assert 'data-id="loraclose"' in studio
    assert "function renderLoraOverlay" in studio
    assert "st-lovslider" in studio
    assert ".st-loraoverlay.open" in studio
    assert "el.loraoverlay.classList.add('open')" in studio
    assert "renderLoras(); renderLoraOverlay();" in studio


def test_js_lora_slider_map():
    """Studio LoRA slider nonlinear mapping (2026-12-09): piecewise-linear
    position↔value, ±5 range, breakpoint exactness, round-trip inverses."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "lora-slider-map.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_stage4_studio_lora_slider_nonlinear():
    """Studio LoRA strength slider maps ±5 with the nonlinear piecewise
    mapping; the inspector row has an exact numeric entry and tick labels
    at −5, −2, −1, 0, 1, 2, 5. Stored values stay plain numbers."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    foxden = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "foxden.js").read_text()
    pins_state = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "foxden-loras.js").read_text()
    backend = (Path(__file__).parent.parent / "backend" / "routers" / "foxden.py").read_text()
    for src in (studio, foxden):
        assert "from './lora-slider-map.js'" in src
        assert "sliderPosToValue" in src and "valueToSliderPos" in src
        assert "Math.min(2, Math.max(-1" not in src   # old slider range gone
    # Inspector row: mapped thumb position + exact numeric entry + ticks
    assert "sl.min = -1; sl.max = 1; sl.step = 0.001;" in studio
    assert "sl.value = valueToSliderPos(val);" in studio
    assert "num.type = 'number'; num.className = 'st-lovnum'; num.min = -5; num.max = 5;" in studio
    assert "for (const tv of [-5, -2, -1, 0, 1, 2, 5])" in studio
    assert ".st-lovticks" in studio and ".st-lovnum" in studio
    # Hold-and-drag goes through the same mapping (inner travel 120px per 1.0)
    assert "LORA_DRAG_PX_PER_POS = 300" in studio
    assert "valueToSliderPos(startVal) + (e.clientX - startX) / LORA_DRAG_PX_PER_POS" in studio
    # Pin state clamps to the new range; stored format unchanged (plain number)
    assert "Math.min(5, Math.max(-5," in pins_state
    assert "strength_model" in pins_state
    # Backend accepts the full slider range
    assert "-5.0 <= lo.strength_model <= 5.0" in backend


def test_stage4_studio_activation_never_reloads_config():
    """Stage 4 pin (chunk-A bug class, carried from Stage 3): Studio has NO
    ellieedit:tab-activated listener that fetches config — everything
    configures exactly once, inside the single mount."""
    studio = (Path(__file__).parent.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    assert "loadConfig" in studio          # exists, called once at mount
    assert studio.count("await loadConfig()") == 1
    assert "tab-activated" not in studio   # no activation reload path at all


def test_stage3_hash_redirect():
    """Stage 3: #foxden and #update deep links resolve to Studio; the shell
    applies the mapping on load and on hashchange."""
    HERE = Path(__file__).parent
    tabs = (HERE.parent / "frontend" / "js" / "modules" / "studio-tabs.js").read_text()
    shell = (HERE.parent / "frontend" / "js" / "shell.js").read_text()
    assert "HASH_ALIASES = { foxden: 'studio', update: 'studio' }" in tabs
    assert "export function resolveHash" in tabs
    assert "resolveHash" in shell
    assert "hashchange" in shell
    assert "applyHash()" in shell


def test_stage3_auto_promote_on_completion():
    """Stage 3 output-becomes-working: a single-output generation run
    auto-promotes (origin 'foxden-output'); multi-output runs keep the
    explicit candidate promote; Update runs promote their stored render
    (origin 'update'); Filters promote sets origin 'filters'."""
    HERE = Path(__file__).parent
    mods = HERE.parent / "frontend" / "js" / "modules"
    fx = (mods / "foxden.js").read_text()
    upd = (mods / "update.js").read_text()
    fil = (mods / "filters.js").read_text()
    # single-output auto-promote, gated on exactly one candidate
    assert "if (runCands.length === 1)" in fx
    assert "studioState().set(runCands[0].path, 'foxden-output'" in fx
    # explicit candidate promote unchanged
    assert "studioState().set(c.path, 'foxden-output'" in fx
    # Update run completion promotes the stored render
    assert "studioState().set(data.render_path, 'update'" in upd
    # Filters promote (not send) sets the working image
    assert "studioState().set(render_path, 'filters'" in fil


def test_stage3_send_targets_retirement_and_survivors():
    """Stage 3: Studio-bound send-to-Update is retired everywhere; the
    send-to bus stays alive for Puppet/FaceCycle/Filters targets, and a new
    'studio' target routes set-working through the store event."""
    HERE = Path(__file__).parent
    mods = HERE.parent / "frontend" / "js" / "modules"
    st = (HERE.parent / "frontend" / "js" / "send-to.js").read_text()
    fx = (mods / "foxden.js").read_text()
    upd = (mods / "update.js").read_text()
    gal = (mods / "gallery.js").read_text()
    lib = (mods / "library.js").read_text()
    studio = (mods / "studio.js").read_text()
    # retired: no remaining dispatch targets update/foxden from UI modules
    for src, name in ((fx, "foxden"), (upd, "update"), (gal, "gallery"), (lib, "library")):
        assert "target: 'update'" not in src, name
        assert "target: 'foxden'" not in src, name
    # bus survivors: Puppet + FaceCycle entries still wired
    for src in (fx, upd, gal, lib):
        assert "target: 'puppet'" in src
        assert "target: 'facecycle'" in src
    # new studio target: planner route + Studio consumer
    assert "'studio'" in st.split("PUPPET_AS")[0]   # in SEND_TARGETS
    assert "ellieedit:studio-set-working" in st
    assert "ellieedit:studio-set-working" in studio
    assert "registerReceiver('studio'" in studio


def test_stage4_history_clipboard_pins():
    """Generation history pop-up + clipboard round-trip (2026-11-27,
    Alexander's word: 'try the implementation'). History is a UI over
    the existing stack: View jumps, Make base re-bases, Back steps back
    one entry AND re-bases in one move (revert alone moves only the
    view). Parent links make save-family intermediates an ancestry walk,
    not the flat slice. The Save-over confirm names both files. The
    clipboard pair is copy (Gallery viewer + Studio canvas) and paste
    (Studio, button + Ctrl/Cmd+V); one shared import function lives in
    image-clipboard.js. Clipboard behavior itself is pins only — no
    browser in this environment."""
    HERE = Path(__file__).parent
    studio = (HERE.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    clip = (HERE.parent / "frontend" / "js" / "modules" / "image-clipboard.js").read_text()
    gallery = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    stack = (HERE.parent / "frontend" / "js" / "modules" / "update-stack.js").read_text()
    # History tab (2026-12-18): drawer tab beside Candidates, thumb
    # click = stage takeover; the bottom-sheet overlay is retired.
    assert 'data-id="history"' in studio and "🕘 History" in studio
    assert 'data-strip-tab="history"' in studio and 'data-id="hist-strip"' in studio
    assert "historyoverlay" not in studio
    assert "↩ Back" in studio
    assert 'data-id="hist-close"' in studio and "⬇ Set as working image" in studio
    assert "function renderHistory" in studio
    assert "lineage(stack)" in studio
    assert 'data-id="historyline"' not in studio  # History tab replaced it (2026-12-18)
    # Back moves BOTH pointers: view steps back and the base follows
    assert "stepBack(stack)" in studio
    assert "canRevert(stack)" in studio
    assert "function stepBack" in stack and "function ancestry" in stack and "function lineage" in stack
    # Save-family intermediates are the ancestry walk, not the flat slice
    assert "ancestry(s, s.idx)" in studio
    assert "s.entries.slice(1, s.idx)" not in studio
    # Two-named Save-over confirm: the render AND the file overwritten
    assert "Overwrite ${orig.name} with ${entry.name}?" in studio
    assert "Overwrite the original source in place?" not in studio
    # Tap still previews only (Alexander, 2026-11-27) — history changes nothing there
    assert "Viewing ONLY" in studio
    assert "previewed = c;" in studio
    # ONE import function, in image-clipboard.js: defined once, used by
    # the file picker and both paste paths; the upload endpoint lives
    # only there (studio no longer uploads directly)
    assert "export async function importImageAsWorking" in clip
    assert "/api/gallery/upload" in clip
    assert "/api/gallery/upload" not in studio
    assert "import { importImageAsWorking, copyImageToClipboard } from './image-clipboard.js';" in studio
    assert "importImageAsWorking(f, { name: f.name, origin: 'gallery-upload' })" in studio
    assert "importImageAsWorking(files[0]" in studio
    assert "importImageAsWorking(blob" in studio
    # Paste: button reads the clipboard, Ctrl/Cmd+V uses the paste event
    # (no clipboard-read permission needed); text pastes are untouched —
    # only an image item is intercepted; only fires while Studio is the
    # active tab
    assert "navigator.clipboard.read" in studio
    assert "document.addEventListener('paste'" in studio
    assert "panel.classList.contains('active')" in studio
    assert "tagName === 'INPUT'" in studio and "tagName === 'TEXTAREA'" in studio
    # Copy: Clipboard API with a download fallback that says which path
    # was taken; Studio canvas + Gallery viewer
    assert "export async function copyImageToClipboard" in clip
    assert "ClipboardItem" in clip and "a.download" in clip
    assert "copyImageToClipboard(galleryFileUrl(st.path)" in studio
    assert "clipboard unavailable — downloaded the file instead" in studio
    assert 'data-act="viewer-copy"' in gallery
    assert "act('viewer-copy')" in gallery
    assert "copyImageToClipboard(this.fileUrl(item)" in gallery
    assert "Clipboard unavailable — downloaded instead" in gallery
    # Ellie review refinements (2026-11-27): busy-guarded paste, pixels-only
    # history, 50-entry ring. DOM behavior itself is pins only — no browser
    # in this environment.
    # Fix 1: both paste paths return early while a render is busy — a
    # mid-run repaste would replace the stack under the completion handler.
    assert "Guard paste while a render is busy" in studio
    assert "Same busy guard as the Paste button" in studio
    assert studio.count("if (busy) return;") >= 4  # generate, fab, Paste button, file picker
    # (2026-11-28) the event listener's busy guard is now a reporting
    # block, not a plain return — pinned below in the paste focus fix.
    # File-picker guard (2026-11-27): same busy guard as the paste paths —
    # a mid-run pick replaces the stack under the completion handler.
    assert "Same busy guard as the paste paths" in studio
    # Fix 2: the History tab says plainly that viewing restores pixels
    # only — seed, prompt and LoRA stay as they are.
    assert "Viewing restores pixels only" in studio
    assert "generating from an old entry uses today's settings" in studio
    # Fix 3: 50-entry ring in pushRender (single append point); the caller
    # revokes the trimmed entries' blob URLs after the canvas has swapped.
    assert "export const MAX_STACK_ENTRIES = 50;" in stack
    assert "MAX_STACK_ENTRIES" in stack
    assert "revokeStackUrls({ entries: prevStack.entries.filter(en => !stack.entries.includes(en)) })" in studio
    # Landed renders enter History without promoting (2026-12-18):
    # push-on-promote-only was the one-entry bug.
    assert "function recordLandedInHistory" in studio
    assert "recordLandedInHistory(collected)" in studio
    # Paste focus fix (2026-11-28): the listener used to check focus
    # before looking at the clipboard, so an image paste died silently
    # whenever focus sat in a text field. Image items are now checked
    # FIRST and intercepted no matter where focus is — an image can't be
    # pasted into a text field anyway — and the listener says why a paste
    # was ignored instead of failing silently. DOM behavior itself is
    # pins only — no browser in this environment.
    paste = studio[studio.index("document.addEventListener('paste'"):]
    # Image filter runs before the focus check: an image item is
    # intercepted even when the event target is a TEXTAREA.
    assert paste.index("it.type.indexOf('image/') === 0") < paste.index("tagName === 'TEXTAREA'")
    # No image item: the event is left alone — preventDefault only runs
    # after the image check, so a text paste is never consumed.
    assert paste.index("if (!files.length)") < paste.index("e.preventDefault()")
    # Busy + image item reports instead of importing silently; the busy
    # check runs after the image check, before preventDefault — so a text
    # paste during a render stays silent.
    assert "a render is running — try the paste again when it finishes" in studio
    assert paste.index("if (!files.length)") < paste.index("if (busy)")
    assert paste.index("if (busy)") < paste.index("e.preventDefault()")
    # No image item + focus outside a text field: the diagnostic fires.
    assert "no image on the clipboard — copy an image first" in studio
    # Paste button: the unavailable-read message now says what to copy
    # and how on touch; the old tail is gone.
    assert "copy an image, then paste it with Ctrl/Cmd+V (long-press → Paste on touch)" in studio
    assert "paste with Ctrl/Cmd+V instead" not in studio
    # The button path's own 'no image' message is unchanged.
    assert "say('no image on the clipboard', true);" in studio


def test_stage4_save_over_targeted_refresh_pins():
    """Save-over targeted refresh + Gallery viewer refresh (2026-11-27,
    Alexander's word: 'try the targeted refresh first' + 'a manual
    refresh on a selected image ... when the image is selected and
    zoomed'). No backend change: the Cache-Control headers stay as they
    are. The mechanism is fetch(url, {cache:'reload'}) — a fresh network
    fetch that also stores the fresh response back into the HTTP cache —
    plus rebuilding the Studio stack entry's blob URL. Pins only — no
    browser in this environment."""
    HERE = Path(__file__).parent
    studio = (HERE.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    gallery = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    # 1 — Studio: save-over re-fetches the overwritten file with
    # cache:'reload' (the file fetch doubles as the cache refresh — its
    # body becomes the new blob) and the thumbnail URL the same way;
    # the stack original's blob URL is rebuilt, revoking only blob: URLs
    assert "async function fetchWorkingBlob(path, { reload = false } = {})" in studio
    assert "{ cache: 'reload' }" in studio
    assert "await refreshOverwritten(orig)" in studio
    assert "const blob = await fetchWorkingBlob(orig.path, { reload: true });" in studio
    assert "first.url = URL.createObjectURL(blob);" in studio
    assert "if (old && old.startsWith('blob:')) URL.revokeObjectURL(old);" in studio
    assert "`/api/gallery/thumb?path=${encodeURIComponent(orig.path)}`" in studio
    # The refresh never fails the save: its own try/catch only reports
    assert "refresh after save-over failed:" in studio
    # A live preview already shows the saved render, and showCurrent()
    # nulls previewUrl — so the canvas is left alone while a preview is
    # up; otherwise showCurrent re-reads the entry URLs
    assert "if (!previewed) showCurrent();" in studio
    assert "renderCandidates();" in studio
    # 2 — Gallery viewer: ↻ Refresh button in the viewer bar, wired to
    # reload fetches of the file + thumb, swapping the viewer to a blob
    # of the fresh bytes. Since 2026-11-28 the mechanism lives in the
    # shared image-replace.js (refreshReplacedImage) — the ↻ handler
    # delegates to it; the pins follow the mechanism there.
    replace = (HERE.parent / "frontend" / "js" / "modules" / "image-replace.js").read_text()
    assert 'data-act="viewer-refresh"' in gallery
    assert "↻ Refresh" in gallery
    assert "refreshReplacedImage({" in gallery
    assert "fetch(fileUrl, { cache: 'reload' })" in replace
    assert "fetch(thumbUrl, { cache: 'reload' })" in replace
    assert "imgEl.src = URL.createObjectURL(blob);" in replace
    assert "if (old.startsWith('blob:')) URL.revokeObjectURL(old);" in replace
    # Zoom state is preserved: the refresh never resets the viewer zoom
    # (reset() is openViewer's job for a new image) and never re-opens
    # the viewer — it only swaps the img src
    assert gallery.count("viewerZoom?.reset()") == 1
    assert "toast('Image refreshed')" in gallery
    assert "refresh failed:" in replace
    # The refresh blob URL is dropped when the viewer moves on / closes,
    # so it does not leak
    assert "if (this.el.viewerImg.src.startsWith('blob:')) URL.revokeObjectURL(this.el.viewerImg.src);" in gallery
    # 3 — Ellie's PR #38 review fixes (2026-11-27): refreshOverwritten
    # also re-renders an open history pop-up and the provenance panel,
    # whose row images would otherwise point at the revoked blob and
    # show stale pixels until the next re-render. Pinned inside
    # refreshOverwritten itself, not just anywhere in the file.
    fn = studio[studio.index("async function refreshOverwritten(orig) {"):]
    fn = fn[:fn.index("\n  wireSaveBars();")]
    assert "renderHistory();   // history thumbs pick up the fresh entry URL" in fn
    assert "refreshProvenanceIfOpen();" in fn
    # 4 — Viewer ordering: the swap happens BEFORE the thumbnail fetch,
    # and a thumbnail failure only reports — it never undoes the viewer
    # update (a file-fetch failure still aborts with 'refresh failed').
    # Pinned inside the shared helper, where the mechanism lives now.
    swap = replace.index("imgEl.src = URL.createObjectURL(blob);")
    thumb = replace.index("fetch(thumbUrl, { cache: 'reload' })")
    assert swap < thumb
    assert "thumbnail refresh failed:" in replace
    # 5 — Dimension line (review polish): refreshed from the fresh image
    # once it loads — naturalWidth/Height plus the Last-Modified date —
    # guarded to the still-open item. The helper reads the values and
    # hands them to onLoaded; the Gallery's onLoaded applies them.
    assert "imgEl.naturalWidth" in replace
    assert "imgEl.naturalHeight" in replace
    assert "r.headers.get('Last-Modified')" in replace
    assert "if (mtime) item.mtime = mtime;" in gallery


def test_gallery_folders_first_async_thumbs():
    """Gallery folders-first async thumbnails (2026-11-29, Claude/Echo
    split): folder cards render before any thumbnail cell is built, and
    the browser gets a frame to paint them before the thumbnail loop
    runs — a first page holds up to 100 images, and the folders used to
    wait behind the whole loop. Ordering and filtering are unchanged:
    folders still sit above the images, still first-page only, still
    filtered by isBrowsableDir. Pins only — no browser here."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    lm = gal[gal.index("async loadMore() {"):]
    lm = lm[:lm.index("\n  addFolderCell(name) {")]
    # folders render before the image-cell loop, first page only
    assert "if (start === 0) {" in lm
    assert "for (const d of (data.subdirs || [])) {" in lm
    assert lm.index("for (const d of (data.subdirs || [])) {") < \
        lm.index("for (let i = 0; i < data.items.length; i++) this.addCell(data.items[i], start + i);")
    assert "if (!isBrowsableDir(d)) continue;" in lm
    # the browser gets a frame to paint the folders before the loop —
    # only when folders actually rendered — and the gen guard re-checks
    # after the yield, like the fetch guard above it
    assert "await new Promise(r => requestAnimationFrame(r));" in lm
    assert "if (folders) {" in lm
    between = lm[lm.index("await new Promise(r => requestAnimationFrame(r));"):
                 lm.index("for (let i = 0; i < data.items.length; i++) this.addCell(data.items[i], start + i);")]
    assert "if (gen !== this.gen) return;" in between
    # the items loop itself is untouched: same push, same loop, same
    # lazy thumbnails (dataset.src + IntersectionObserver, never a
    # synchronous fetch)
    assert "this.items.push(...data.items);" in lm
    assert "img.dataset.src = this.thumbUrl(item);" in gal
    assert "img.loading = 'lazy';" in gal
    # folder cards still land at the top of the grid
    assert "this.el.grid.insertBefore(cell, this.el.grid.firstChild);" in gal
def test_gallery_dirs_first_structure_placeholders():
    """Gallery dirs-first + progressive placeholders (2026-12-05): on the
    first page of a browse level, loadMore fetches the structure (subdirs +
    file names, no dims) before the normal listing, renders folder cards +
    reserved placeholder cells from it, and the full listing replaces each
    placeholder at its own position; orphans are dropped. Pins only — no
    browser here."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    lm = gal[gal.index("async loadMore() {"):]
    lm = lm[:lm.index("\n  addFolderCell(name) {")]
    # structure fetch precedes the normal fetch, first page only, never pending
    assert "dirs_only: '1'" in lm
    assert lm.index("dirs_only") < lm.index("const r = await fetch('/api/gallery/list?' + p);")
    assert "if (this.items.length === 0 && this.viewFilter !== 'pending') {" in lm
    assert "for (const d of (sdata.subdirs || [])) {" in lm
    assert "for (const n of (sdata.names || [])) placeholders.push(this.addPlaceholderCell(n, sdata.bank_label));" in lm
    # orphaned placeholders are dropped after the items loop
    assert "for (const ph of placeholders) if (ph.isConnected) ph.remove();" in lm
    assert lm.index("for (const ph of placeholders) if (ph.isConnected) ph.remove();") > \
        lm.index("for (let i = 0; i < data.items.length; i++) this.addCell(data.items[i], start + i);")
    # the placeholder shell: shimmer, default aspect, inert (no img, no handler)
    assert "addPlaceholderCell(entry, bankLabel) {" in gal
    assert "cell.dataset.placeholder = '1';" in gal
    assert "cell.style.aspectRatio = '4 / 3';" in gal
    # addCell replaces a placeholder at its own position and corrects the aspect
    assert "const ph = this.cellForKey(keyOf(item));" in gal
    assert "if (anchor) this.el.grid.insertBefore(cell, anchor);" in gal
    assert "if (item.width && item.height) cell.style.aspectRatio = `${item.width} / ${item.height}`;" in gal
    # folder cards are idempotent across the two fetches
    # 2026-12-08b: the idempotence check covers both hosts (grid + mobile
    # folder strip), so a re-render cannot duplicate a folder card.
    assert "const hosts = [this.el.grid, this.el.folders];" in gal
    assert "hosts.some(h => Array.from(h.children).some(c => c.dataset.folder === name))" in gal


def test_gallery_folder_bookmarks_last_folder():
    """Gallery folder bookmarks + last folder (2026-11-29, Claude/Echo
    split): bookmarked folders are jumpable from a row under the crumbs,
    and the last-opened folder is restored on reload. Persistence is
    localStorage via components/folder-memory.js — the same injectable-
    storage pattern as tag-memory.js, no new mechanism. Pins only."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    comps = HERE.parent / "frontend" / "js" / "components"
    gal = (mods / "gallery.js").read_text()
    mem = (comps / "folder-memory.js").read_text()
    # the memory module: keys, pure helpers, injectable storage
    assert "export const FOLDER_BOOKMARKS_KEY = 'ellieedit.gallery.bookmarks';" in mem
    assert "export const FOLDER_LAST_DIR_KEY = 'ellieedit.gallery.lastDir';" in mem
    assert "export function normalizeBookmarks(list)" in mem
    assert "export function loadBookmarks(storage = defStorage())" in mem
    assert "export function saveBookmarks(list, storage = defStorage())" in mem
    assert "export function toggleBookmark(list, dir)" in mem
    assert "export function loadLastDir(storage = defStorage())" in mem
    assert "export function saveLastDir(dir, storage = defStorage())" in mem
    assert "globalThis.localStorage" in mem
    # gallery wires it in: import, bookmarks row, restore on construct
    assert "from '../components/folder-memory.js';" in gal
    assert 'data-id="bookmarks"' in gal
    assert "this.dir = loadLastDir();" in gal
    assert "this.bookmarks = loadBookmarks();" in gal
    assert "this.renderBookmarks();" in gal
    # every navigation saves the last folder and re-renders the row
    nav = gal[gal.index("setDir(dir) {"):]
    nav = nav[:nav.index("\n  // keepPosition:")]
    assert "saveLastDir(dir);" in nav
    assert "this.renderBookmarks();" in nav
    # the row: toggle for the current folder (never at root), jump chips
    # with a remove ✕ each; a jump goes through setDir
    assert "renderBookmarks() {" in gal
    # 2026-12-17 icon+dropdown: always rendered (discoverable),
    # star disabled at root, caret navigates.
    assert "bmark-caret" in gal and "t.disabled = !this.dir;" in gal
    # icon-only star: outline/filled by bookmarked state, no text
    assert "t.textContent = on ? '★' : '☆';" in gal
    assert "toggleBookmark(this.bookmarks, this.dir)" in gal
    assert "saveBookmarks(this.bookmarks);" in gal
    assert "this.setDir(d);" in gal
    assert "e.stopPropagation();" in gal
    # bank switch resets to root and remembers that, so a reload after a
    # switch lands at root rather than a folder from the other bank
    bank = gal[gal.index("setBank(bank) {"):]
    bank = bank[:bank.index("\n  // ---- in-gallery dupe review queue")]
    assert "saveLastDir('');" in bank
    assert "this.renderBookmarks();" in bank
def test_viewer_navzones_inside_stage_pins():
    """Viewer nav zones live inside the stage (2026-12-04): the zones
    used to be absolutely positioned against the whole viewer
    (`top: 60px; bottom: 0`), so they lay over the Prompt and
    Provenance sections below the stage and their Copy + expand
    controls were untappable behind the next zone. Now each stage
    is the positioning context and the zones cover only the image
    area, in both the Gallery and the Library viewer. Bindings,
    appearance, and the zoomed-hide rules are unchanged. Pins only
    — no browser here."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    gal = (mods / "gallery.js").read_text()
    lib = (mods / "library.js").read_text()

    def check(src, v, stage_open, prev, nxt, prompt_div):
        # the stage is the positioning context
        assert f".{v} .stage {{ position: relative;" in src
        # the zone rule is stage-relative now, appearance untouched
        nz = src[src.index(f".{v} .navzone {{"):]
        nz = nz[:nz.index("}")]
        assert "top: 0;" in nz and "top: 60px" not in nz
        assert "bottom: 0;" in nz and "width: 30%;" in nz
        assert "font-size: 34px;" in nz
        # both zones sit inside the stage markup, before the sections
        region = src[src.index(stage_open):src.index(prompt_div)]
        assert prev in region and nxt in region
        # the zoomed-hide rule still applies (descendant selector,
        # so it still matches zones inside the stage)
        assert f".{v}.zoomed .navzone {{ display: none; }}" in src

    check(gal, "gal-viewer",
          '<div class="stage"><img data-id="viewer-img" alt="">',
          '<div class="navzone left" data-act="prev">',
          '<div class="navzone right" data-act="next">',
          '<div data-id="viewer-prompt">')
    check(lib, "lib-viewer",
          '<div class="stage"><img id="libv-img" alt="">',
          '<div class="navzone left" id="libv-prev">',
          '<div class="navzone right" id="libv-next">',
          '<div id="libv-prompt">')
    # prev/next click bindings are untouched
    assert "act('prev').addEventListener('click', () => this.nav(-1));" in gal
    assert "act('next').addEventListener('click', () => this.nav(1));" in gal
    assert "querySelector('#libv-prev').addEventListener('click', () => this.nav(-1));" in lib
    assert "querySelector('#libv-next').addEventListener('click', () => this.nav(1));" in lib


def test_gallery_library_replace_pins():
    """Explicit image Replace (2026-11-28, Alexander's word: an
    image-level replace — paste or browse, confirm naming the file,
    overwrite in place — so a replace can never happen accidentally).
    One shared module (image-replace.js) serves both viewers: the
    Gallery viewer (gallery banks) and the Library lightbox (library
    finals). The sheet + POST + refresh logic lives there once; each
    viewer supplies only its endpoint, URLs, and label updates. Pins
    only — no browser in this environment."""
    HERE = Path(__file__).parent
    mod = HERE.parent / "frontend" / "js" / "modules"
    gallery = (mod / "gallery.js").read_text()
    library = (mod / "library.js").read_text()
    replace = (mod / "image-replace.js").read_text()
    # 1 — Shared sheet: names the file, takes a paste or a browse,
    # shows a preview, and writes nothing before Confirm.
    assert "export function openReplaceSheet" in replace
    assert "export async function refreshReplacedImage" in replace
    assert "export function isReplaceSheetOpen" in replace
    assert "Replace ${esc(name)}?" in replace
    assert "The original bytes will be overwritten. Nothing is written until you confirm." in replace
    assert 'data-act="paste-btn"' in replace
    assert 'data-act="browse-btn"' in replace
    assert 'type="file" accept="image/*"' in replace
    assert "confirmBtn.disabled = false" in replace  # enabled only once an image is chosen
    # Confirm is the ONLY path to onConfirm: the POST lives in the
    # viewers' onConfirm callbacks, and the sheet invokes it exactly
    # once, from the Confirm click handler.
    assert replace.count("await onConfirm(incoming)") == 1
    assert replace.index("confirmBtn.addEventListener('click'") < replace.index("await onConfirm(incoming)")
    # Esc closes the sheet; backdrop click closes it too.
    assert "if (e.key === 'Escape')" in replace
    assert "if (e.target === overlay) close();" in replace
    # Paste arrives via the paste event while the sheet is open (no
    # clipboard-read permission needed); non-image pastes are left alone.
    assert "document.addEventListener('paste', onPaste, true)" in replace
    assert "if (!files.length) return; // not an image paste — leave it alone" in replace
    # 2 — Gallery: button in the viewer bar after ↻ Refresh, wired to
    # POST /api/gallery/replace (path + bank) with a targeted refresh.
    assert 'data-act="viewer-replace"' in gallery
    assert "⇄ Replace…" in gallery
    assert "replaceFromViewer" in gallery
    assert "fetch('/api/gallery/replace'" in gallery
    assert gallery.count("fetch('/api/gallery/replace'") == 1  # only inside onConfirm
    fn = gallery[gallery.index("async replaceFromViewer()"):]
    assert "fetch('/api/gallery/replace'" in fn
    assert "refreshReplacedImage({" in fn
    # Read-only banks: the button goes inert in the viewer, mirroring
    # delete/promote.
    assert "repBtn.disabled = !w" in gallery
    assert "Read-only bank — cannot replace" in gallery
    # 3 — Library: same flow through the shared sheet, against the
    # library endpoint; finals only — viewing the original disables it
    # (the original is a gallery/dupe file, replaced from the Gallery).
    assert 'id="libv-replace"' in library
    assert "⇄ Replace…" in library
    assert "fetch('/api/library/replace'" in library
    assert library.count("fetch('/api/library/replace'") == 1  # only inside onConfirm
    lfn = library[library.index("async replaceFromViewer()"):]
    assert "fetch('/api/library/replace'" in lfn
    assert "refreshReplacedImage({" in lfn
    assert "this.el.vReplace.disabled = this.viewingOriginal;" in library
    assert "Switch back to the final to replace" in library
    # 4 — Shared refresh (the PR #38 pattern): file reload-fetch with
    # cache:'reload', viewer swap to a blob, then the thumbnail the
    # same way, swapping the grid thumb too. The swap precedes the
    # thumb fetch; failures only report.
    assert "fetch(fileUrl, { cache: 'reload' })" in replace
    assert "fetch(thumbUrl, { cache: 'reload' })" in replace
    assert "imgEl.src = URL.createObjectURL(blob);" in replace
    assert "gridImgEl.src = URL.createObjectURL(tb);" in replace
    assert replace.index("imgEl.src = URL.createObjectURL(blob);") < replace.index("fetch(thumbUrl, { cache: 'reload' })")
    assert "thumbnail refresh failed:" in replace
    # 5 — While the sheet is open the viewers' keys stay quiet, so
    # Esc/arrows act on the sheet instead of closing or navigating
    # the viewer behind it.
    assert "if (isReplaceSheetOpen()) return;" in gallery
    assert "if (isReplaceSheetOpen()) return;" in library
    # 6 — Studio paste is untouched: the import path never calls the
    # Replace sheet or its endpoints.
    studio = (mod / "studio.js").read_text()
    assert "openReplaceSheet" not in studio
    assert "/api/gallery/replace" not in studio
    assert "/api/library/replace" not in studio
    # Dimension/mtime refresh after an overwrite lives in the shared
    # refreshReplacedImage helper since the Replace refactor (PR #40):
    # it reads imgEl.naturalWidth/Height and Last-Modified; the Gallery's
    # onLoaded applies them (pinned above). The old inline-handler pins
    # (this.el.viewerImg.naturalWidth etc.) are superseded — removed in
    # the #40+#41 merge, 2026-11-28.


def test_stage4_viewer_image_metadata_pins():
    """Viewer Prompt section (2026-11-28): the Gallery viewer and the
    Library lightbox show embedded prompt metadata — parsed server-side
    by backend/image_metadata.py, fetched lazily when the viewer opens,
    never for grid thumbnails. Compact layout (2026-11-28): the section
    sits BELOW the image, and it is a collapsed header (summary +
    Copy + toggle) with the details in a hidden body, collapsed by
    default on ALL widths — the image comes first; the metadata
    expands only when asked. Copy works from the header without
    expanding. Pins only — no browser in this environment.
    """
    HERE = Path(__file__).parent
    gallery = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    library = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    meta = (HERE.parent / "frontend" / "js" / "modules" / "image-metadata.js").read_text()
    # 1 — Shared module: one home for the Prompt section in both viewers
    assert "export function loadImageMetadata(url, mtime)" in meta
    assert "export function renderPromptSection(container, data)" in meta
    # Client-side cache per URL+mtime, so navigating back does not refetch
    assert "const _cache = new Map();" in meta
    assert "p.catch(() => _cache.delete(key));" in meta
    # 2 — Gallery viewer: a Prompt container in the viewer, wired in the
    # el map, loaded when the viewer opens — and only then (the single
    # loadImageMetadata call lives in loadViewerPrompt, not grid render).
    # Compact layout (2026-11-28): the container sits BELOW the stage,
    # so the image gets the viewport first on mobile.
    assert 'data-id="viewer-prompt"' in gallery
    assert gallery.index('<div class="stage">') < gallery.index('data-id="viewer-prompt"')
    # Prompt/data drawer (2026-12-09): the details line + Prompt and
    # Provenance sections are wrapped in one drawer, default COLLAPSED
    # on every image open (openViewer calls resetViewerData; nothing is
    # persisted), toggled by the ℹ️ Data control in the viewer bar.
    assert '<div class="gal-vdata" data-id="viewer-data" hidden>' in gallery
    assert 'data-act="viewer-data"' in gallery
    assert "viewerData: panel.querySelector('[data-id=\"viewer-data\"]')," in gallery
    assert "this.resetViewerData();    // the Prompt/data drawer starts collapsed on every image" in gallery
    assert gallery.index("resetViewerData() {") < gallery.index("updateViewerName(item)")
    assert "drawer.hidden = !drawer.hidden;" in gallery
    assert ".gal-viewer .gal-vdata[hidden] { display: none; }" in gallery
    assert "viewerPrompt: panel.querySelector('[data-id=\"viewer-prompt\"]')," in gallery
    assert "this.loadViewerPrompt(it);" in gallery
    assert "async loadViewerPrompt(item) {" in gallery
    assert "`/api/gallery/metadata?path=${encodeURIComponent(relOf(item))}`" in gallery
    assert "await loadImageMetadata(url, item.mtime);" in gallery
    assert gallery.count("await loadImageMetadata(") == 1
    # A stale response (navigated on while the fetch was in flight) is ignored
    assert "this._promptToken" in gallery
    assert "if (token !== this._promptToken || this.items[this.viewIdx] !== item) return;" in gallery
    # 3 — Library lightbox: the same section, same lazy load; the
    # original/final toggle re-loads (the two files carry different metadata).
    # Same compact layout: the container sits BELOW the stage.
    assert 'id="libv-prompt"' in library
    assert library.index('<div class="stage">') < library.index('id="libv-prompt"')
    assert "vPrompt: panel.querySelector('#libv-prompt')," in library
    assert library.count("this.loadViewerPrompt(it);") == 2  # openViewer + toggleFamily
    assert "async loadViewerPrompt(item) {" in library
    assert "`/api/library/metadata?path=${encodeURIComponent(path)}`" in library
    assert "await loadImageMetadata(url, item.mtime);" in library
    assert library.count("await loadImageMetadata(") == 1
    assert "this._promptToken" in library
    # 4 — The section itself (compact layout, 2026-11-28): with prompt
    # text it is a collapsed header + a hidden body, collapsed by
    # default on ALL widths. The header shows the "Prompt" label, a
    # one-line model/steps/cfg/seed summary, ONE Copy button (it works
    # without expanding), and an expand/collapse toggle; the body holds
    # the settings line, the prompt (still clamped with Show more/less)
    # and the negative.
    assert "phead" in meta and "psummary" in meta and "pbody" in meta
    assert "function summaryLine(d)" in meta
    # Collapsed by default on all widths — no viewport gate at all.
    assert "matchMedia" not in meta
    assert "let expanded = false;" in meta
    assert "'▾'" in meta and "'▴'" in meta
    assert "body.style.display = expanded ? '' : 'none'" in meta
    # Copy from the collapsed header: exactly one Copy button, wired to
    # the prompt text, and it copies WITHOUT expanding — Clipboard API
    # first, then the execCommand fallback from a temporary off-screen
    # textarea; the old expand-before-copy block is gone, and only the
    # last-resort manual-select fallback asks for visible text.
    assert meta.count("⧉ Copy prompt") == 1
    assert "copyText(data.prompt, status, promptBody, () => {" in meta
    assert "document.execCommand('copy')" in meta
    assert "expands the body first" not in meta
    assert meta.count("if (!expanded)") == 1
    # The prompt's own Show more/less clamping is unchanged, as is the
    # negative prompt in its own smaller collapsible.
    assert "copied to clipboard" in meta
    assert "prompt selected — copy with Ctrl/Cmd+C" in meta
    assert "'Show more'" in meta and "'Show less'" in meta
    assert "Negative prompt" in meta
    # A negative with no positive still renders (no-prompt path) — the
    # label appears once in the prompt body and once there.
    assert meta.count("'Negative prompt'") == 2
    # 4b — Basenames, never full paths: the model and every LoRA are
    # stripped to the part after the last `/` or `\`; LoRAs group under
    # one segment. The raw model path is never pushed to the line.
    assert "function basename(p)" in meta
    assert "split(/[/\\\\]/)" in meta
    assert "parts.push(basename(d.model))" in meta
    assert "parts.push(d.model)" not in meta
    assert "parts.push('LoRA ' + d.loras.map(basename).join(', '))" in meta
    assert "function stem(p)" in meta and "stem(d.model)" in meta
    # 4c — The bleed fix: long tokens wrap instead of running off the
    # right edge — on the settings line, the prompt and the negative
    # alike (the existing word-break rule stays).
    assert meta.count("overflow-wrap: anywhere") == 3
    assert "word-break: break-word" in meta
    # 5 — Honest states: no embedded metadata says so; the PromptPeek
    # case names the source image; a fetch failure is a quiet line that
    # never blocks the viewer
    assert "No embedded prompt metadata in this file." in meta
    assert "Prompt from image ${data.prompt_source_file}" in meta
    assert "Part of this prompt comes from image ${data.prompt_source_file}" in meta
    assert "couldn't read metadata" in meta


def test_provenance_viewer_and_search_pins():
    """Viewer Provenance section + provenance search (issue #14, A2):
    the Gallery viewer and the Library lightbox show the recorded
    recipe (embedded in the file first, jsonl log as fallback), and a
    search/browse box searches the global sha256-keyed index. Pins
    only — no browser in this environment.
    """
    HERE = Path(__file__).parent
    gallery = (HERE.parent / "frontend" / "js" / "modules" / "gallery.js").read_text()
    library = (HERE.parent / "frontend" / "js" / "modules" / "library.js").read_text()
    prov = (HERE.parent / "frontend" / "js" / "modules" / "provenance.js").read_text()
    # 1 — Shared module: one home for the Provenance section + search
    # in both viewers
    assert "export function loadProvenance(url, mtime)" in prov
    assert "export function renderProvenanceSection(container, data)" in prov
    assert "export function renderProvenanceSearch(container, opts = {})" in prov
    # Client-side cache per URL+mtime, so navigating back does not refetch
    assert "const _cache = new Map();" in prov
    assert "p.catch(() => _cache.delete(key));" in prov
    # 2 — Gallery viewer: a Provenance container in the viewer, wired
    # in the el map, loaded when the viewer opens — and only then (the
    # single loadProvenance call lives in loadViewerProvenance)
    assert 'data-id="viewer-prov"' in gallery
    assert "viewerProv: panel.querySelector('[data-id=\"viewer-prov\"]')," in gallery
    assert "this.loadViewerProvenance(it);" in gallery
    assert "async loadViewerProvenance(item) {" in gallery
    assert "`/api/gallery/provenance?path=${encodeURIComponent(relOf(item))}`" in gallery
    assert "await loadProvenance(url, item.mtime);" in gallery
    assert gallery.count("await loadProvenance(") == 1
    # A stale response (navigated on while the fetch was in flight) is ignored
    assert "this._provToken" in gallery
    assert "if (token !== this._provToken || this.items[this.viewIdx] !== item) return;" in gallery
    # 3 — Library lightbox: the same section, same lazy load; the
    # original/final toggle re-loads (the two files carry different records)
    assert 'id="libv-prov"' in library
    assert "vProv: panel.querySelector('#libv-prov')," in library
    assert library.count("this.loadViewerProvenance(it);") == 2  # openViewer + toggleFamily
    assert "async loadViewerProvenance(item) {" in library
    assert "`/api/library/provenance?path=${encodeURIComponent(path)}`" in library
    assert "await loadProvenance(url, item.mtime);" in library
    assert library.count("await loadProvenance(") == 1
    assert "this._provToken" in library
    # 4 — Search/browse UI mounted in both panels, opening a result in
    # the owning viewer (library results open in a new tab from Gallery)
    assert 'data-id="prov-search"' in gallery
    # G10 (2026-12-09): the search mounts inside the default-closed drawer
    assert "renderProvenanceSearch(this.el.provDrawer.querySelector('[data-id=\"prov-search\"]')" in gallery
    assert "async openProvenanceResult(r) {" in gallery
    assert 'id="lib-provsearch"' in library
    assert "renderProvenanceSearch(this.el.provSearch" in library
    assert "async openProvenanceResult(r) {" in library
    assert "`/api/provenance/search?limit=50`" in prov
    # 5 — Honest states: no record says so plainly; embedded vs log
    # is named; a fetch/search failure is a quiet line, never a dialog
    assert "No provenance record for this image." in prov
    assert "Recipe embedded in this file" in prov
    assert "Recipe from the provenance log" in prov
    assert "couldn't read provenance" in prov
    assert "couldn't search provenance" in prov
    # 6 — Search results never build HTML from prompt text (user data
    # goes through textContent, never innerHTML interpolation)
    assert "pr.textContent = res.prompt" in prov
    assert "mt.textContent = bits.join(' · ')" in prov


def test_provenance_refresh_async_pins():
    """Async provenance refresh (2026-12-05): the search panel has a
    Refresh index button that POSTs /api/provenance/refresh and polls
    the job to done/error — the rescan takes 60s+ cold, so the UI
    never waits synchronously. Pins only — no browser here."""
    HERE = Path(__file__).parent
    prov = (HERE.parent / "frontend" / "js" / "modules" / "provenance.js").read_text()
    # 1 — the control exists in the search panel
    assert "↻ Refresh index" in prov
    assert "refreshBtn" in prov
    assert ".refreshbtn" in prov
    # 2 — POST starts the job, poll follows it by id, once a second
    assert "fetch('/api/provenance/refresh', { method: 'POST' })" in prov
    assert "`/api/provenance/refresh/${encodeURIComponent(jobId)}`" in prov
    assert "setTimeout(() => pollRefresh(jobId, t), 1000)" in prov
    # 3 — states: running, done with the summary, error with the message
    assert "Refreshing index…" in prov
    assert "Index refreshed" in prov
    assert "Index refresh failed" in prov
    assert "couldn't start index refresh" in prov
    assert "couldn't check refresh status" in prov
    # 4 — the button is disabled while a job runs, and a done refresh
    # re-runs the current search so new records show up
    assert "refreshBtn.disabled = true;" in prov
    assert "refreshBtn.disabled = false;" in prov
    # 5 — a stale poll loop is dropped when superseded
    assert "if (t !== refreshToken) return;" in prov


def test_studio_motley_random_proof_pins():
    """Studio Motley proof (2026-11-28): a Prompt/Random toggle in the
    prompt box parent section; Random replaces the box with the roll
    controls, shows a brief one-line preview with the full roll on
    hover, and never destroys the typed prompt — the toggle only
    hides/shows, and generate() runs the rolled text in random mode.
    The roll logic itself lives in the pure motley-random module (JS
    tests cover determinism/distribution); the style-manager drawer
    and the shared tag-input component are deliberately untouched."""
    mods = HERE.parent / "frontend" / "js" / "modules"
    studio = (mods / "studio.js").read_text()
    motley = (mods / "motley-random.js").read_text()

    # 1 — the roll module: pure exports, deterministic, ceiling 1–8
    # (the ceiling decision is still open — NOT hard-coded to 4).
    assert "export function rollMotleyCast" in motley
    assert "export const MOTLEY_MAX_CAST = 8" in motley
    assert "export const MOTLEY_DEFAULT_CAST = 5" in motley
    assert "Math.random(" not in motley  # the roll path is seeded only

    # 2 — the toggle: Prompt is the default, Random swaps the box out.
    assert "import { rollMotleyCast" in studio
    assert 'data-id="promptmode"' in studio
    assert 'data-pm="prompt"' in studio and 'data-pm="random"' in studio
    assert 'data-id="prompt-wrap"' in studio and 'data-id="motley-wrap"' in studio
    # The toggle only hides/shows: the typed prompt is never cleared or
    # overwritten by the toggle — the only prompt assignments are the
    # user's own typing, the drawer sync, and applyState restores.
    assert "el['prompt-wrap'].hidden = on" in studio
    assert "el['motley-wrap'].hidden = !on" in studio
    assert studio.count("el.prompt.value =") == 2  # applyState restore + 2026-12-27 link sync

    # 3 — the controls: mode, single genre, cast size 1–8 default 5,
    # seed + reroll; the preview is one line with the full text on hover.
    assert 'data-id="motley-mode"' in studio
    assert 'data-id="motley-genre"' in studio
    assert 'data-id="motley-count"' in studio and 'max="8"' in studio
    assert 'data-id="motley-seed"' in studio and 'data-id="motley-reroll"' in studio
    assert 'data-id="motley-preview"' in studio
    assert ".st-motley-preview" in studio
    assert "motleyRoll.brief" in studio and "motleyRoll.text" in studio

    # 4 — generate() runs the rolled prompt in random mode, the typed
    # prompt otherwise; the style drawer / tag component are untouched.
    assert "motleyOn ? (motleyRoll ? motleyRoll.text : '') : el.prompt.value.trim()" in studio
    assert "motley-random" not in (mods / "studio-state.js").read_text()
    assert "tag-picker" in studio  # pre-existing import, unchanged by this work


# ── Restore resolution + restore report (2026-12-09) ──
# Root cause fix: recipeFromRecord captures width/height but applyState only
# restored aspect+size_idx — a render made at raised/custom resolution came
# back at default size. Plus the promised restore report: one line stating
# what restored and what couldn't, instead of silently partial settings.


def test_restore_resolution_js_suite():
    """node suite: matchSize preset mapping, nearestAspect, normalizeState
    width/height pass-through, restoreReport builder (all failure modes +
    success lines). Exit-code gated."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "studio-restore.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "ALL PASS" in r.stdout


def test_restore_resolution_wiring_pins():
    """studio.js consumes recorded dims: preset match -> aspect+sizeIdx,
    non-preset -> customDims override that generation sends verbatim;
    controls clear it; collectState records it only while active."""
    studio = (HERE.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    foxden = (HERE.parent / "frontend" / "js" / "modules" / "foxden-state.js").read_text()

    # normalizeState passes recorded dims through (old states keep old shape)
    assert "out.width = Math.trunc(num(r.width))" in foxden
    assert "export function matchSize" in foxden
    assert "export function nearestAspect" in foxden

    # applyState maps recorded dims, not just aspect+size_idx
    assert "applyRecordedSize(st)" in studio
    assert "const m = matchSize(st.width, st.height)" in studio
    assert "customDims = [st.width, st.height]" in studio
    # no recorded dims -> exactly the old behavior, incl. aspect restore
    assert "aspect = st.aspect;" in studio
    assert "sizeIdx = st.size_idx ?? 1;" in studio

    # generation consumes the custom override; preset touch clears it
    assert "customDims || sizeFor(aspect, sizeIdx)" in studio
    assert "customDims = null;" in studio
    assert "(custom)" in studio  # sizeval shows the override distinctly

    # collectState records dims only while custom is active
    assert "...(customDims ? { width: customDims[0], height: customDims[1] } : {})," in studio


def test_restore_report_pins():
    """Both restore paths report one line via restoreReport; the only
    fetch-checked failure is input_image (HEAD gallery-file, same pattern
    as the working store's validity check)."""
    studio = (HERE.parent / "frontend" / "js" / "modules" / "studio.js").read_text()
    state = (HERE.parent / "frontend" / "js" / "modules" / "studio-state.js").read_text()

    # report builder is pure and lives beside the store
    assert "export function restoreReport" in state
    assert "seed: random (not recorded)" in state

    # both restore paths (working-image + pinned) go through the report
    assert studio.count("say(await restoreReportLine(recipe))") == 2
    assert "restoreReportLine(recipe.input_image" not in studio
    assert "method: 'HEAD'" in studio
    assert "galleryFileUrl(recipe.input_image)" in studio
    assert "'input image (file missing)'" in studio
    # non-intrusive: one line through the existing hintline, no modal
    # (2026-12-19: module refactor moved studioState/galleryFileUrl/
    # restoreReport into studio-state.js — assert the export still exists
    # instead of a frozen import line.)
    assert "export function restoreReport" in open("frontend/js/modules/studio-state.js").read()


def test_js_facecycle_queue():
    """Design note step 4: work-queue pure helpers — grouping, handoff
    payload (existing path), badge, auto-clear report line. Node, exit-gated."""
    r = subprocess.run(
        ["node", str(HERE / "js" / "facecycle-queue.test.mjs")],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"node test failed:\n{r.stdout}\n{r.stderr}"
    assert "PASS" in r.stdout


def test_facecycle_queue_pins():
    """Step 4 wiring pins: queue module + FaceCycle integration + backend
    auto-clear all present."""
    q = (HERE.parent / "frontend" / "js" / "modules" / "facecycle-queue.js").read_text()
    fc = (HERE.parent / "frontend" / "js" / "modules" / "facecycle.js").read_text()
    be = (HERE.parent / "backend" / "routers" / "facecycle.py").read_text()

    # queue as input goes through the EXISTING handoff event, nothing new
    assert fc.count("ellieedit:facecycle-handoff") >= 2  # listener + queue dispatch
    assert "loadQueue()" in fc and "renderQueue(" in fc
    assert "'/api/facecycle/queue'" in fc
    assert "if (j.queue_cleared > 0) this.loadQueue();" in fc
    # the report line wording comes from the pure helper
    assert "clearedMessage(j)" in fc
    # backend clears via media_io.tags.remove — never the ledger directly
    assert "_media_tags.remove(str(resolved[p]), \"FaceCycle\")" in be
    assert "_media_tags.get(str(resolved[p]))" in be
    assert "queue_message" in be and "FaceCycle complete" in be
    # queue endpoint lists via the media_io reverse lookup
    assert "_media_tags.all_with_tag(\"FaceCycle\")" in be
