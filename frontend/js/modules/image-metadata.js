// Shared image Prompt section (2026-11-28) — ONE home for both viewers.
// The Gallery viewer and the Library lightbox are separate implementations,
// but the Prompt display is the same in both: they fetch their own
// metadata endpoint lazily when the viewer opens and render it here.
// Do NOT duplicate the section into the viewers.
//
// The backend returns the small extracted summary (backend/image_metadata.py):
//   {has_metadata, prompt, negative, prompt_source ("text"|"image"),
//    prompt_source_file, model, loras, seed, steps, cfg, sampler,
//    scheduler, width, height}
// The prompt text is shown as written — never guessed from pixels. A file
// with no embedded prompt metadata says so plainly.

const _cache = new Map();

function ensureStyle() {
  if (document.getElementById('ee-prompt-style')) return;
  const st = document.createElement('style');
  st.id = 'ee-prompt-style';
  st.textContent = `
    .ee-prompt { border-top: 1px solid #2a2a44; margin-top: 6px; padding-top: 8px;
      display: flex; flex-direction: column; gap: 8px; font-size: 13px; color: #e0e0f0; }
    .ee-prompt .settings { color: #8a8ab0; font-size: 12px; overflow-wrap: anywhere; }
    .ee-prompt .label { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .ptext { white-space: pre-wrap; word-break: break-word; overflow-wrap: anywhere; line-height: 1.45; }
    .ee-prompt .ptext.clamped { max-height: 4.5em; overflow: hidden; }
    .ee-prompt .negtext { white-space: pre-wrap; word-break: break-word; overflow-wrap: anywhere; line-height: 1.45;
      font-size: 12px; color: #b9b9d9; }
    .ee-prompt .negtext.clamped { max-height: 3em; overflow: hidden; }
    .ee-prompt .actions { display: flex; gap: 10px; align-items: center; }
    .ee-prompt .status { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .quiet { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .phead { display: flex; gap: 10px; align-items: center; }
    .ee-prompt .psummary { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis;
      white-space: nowrap; color: #8a8ab0; font-size: 12px; }
    .ee-prompt .pbody { display: flex; flex-direction: column; gap: 8px; }
    .ee-prompt .linkbtn { background: none; border: none; color: #7a7ab0; cursor: pointer;
      font-size: 12px; padding: 0; text-decoration: underline; }`;
  document.head.appendChild(st);
}

/** Fetch metadata for one viewed image, cached per URL+mtime so
 *  navigating back does not refetch. `url` is the full metadata
 *  endpoint URL; `mtime` is the item's mtime (may be null). The
 *  returned promise resolves to the parsed JSON and rejects on a
 *  fetch/HTTP failure (callers show a quiet line, never a dialog). */
export function loadImageMetadata(url, mtime) {
  const key = `${url}|${mtime == null ? '' : mtime}`;
  const hit = _cache.get(key);
  if (hit) return hit;
  const p = fetch(url).then(r => {
    if (!r.ok) throw new Error(`metadata ${r.status}`);
    return r.json();
  });
  _cache.set(key, p);
  p.catch(() => _cache.delete(key)); // a failure is retryable
  return p;
}

/** Basename of a model/LoRA path: the part after the last `/` or `\`
 *  (ComfyUI graphs carry full Windows paths, e.g.
 *  `_Flux2Klein\Personal\FlatDeep_v1\flatdeep_v1_000002700.safetensors`).
 *  The extension is kept. A trailing separator falls back to the input. */
function basename(p) {
  if (typeof p !== 'string' || !p) return p;
  const parts = p.split(/[/\\]/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : p;
}

/** Basename without its extension, for the one-line header summary
 *  (e.g. `flux-2-klein-4b` rather than the full filename). */
function stem(p) {
  const base = basename(p);
  if (typeof base !== 'string') return base;
  const dot = base.lastIndexOf('.');
  return dot > 0 ? base.slice(0, dot) : base;
}

function settingsLine(d) {
  const parts = [];
  if (d.model) parts.push(basename(d.model));
  if (Array.isArray(d.loras) && d.loras.length) {
    parts.push('LoRA ' + d.loras.map(basename).join(', '));
  }
  if (d.steps != null) parts.push(`${d.steps} steps`);
  if (d.cfg != null) parts.push(`cfg ${d.cfg}`);
  if (d.seed != null) parts.push(`seed ${d.seed}`);
  if (d.sampler) parts.push(d.sampler);
  if (d.scheduler) parts.push(d.scheduler);
  return parts.join(' · ');
}

/** The collapsed header's one-line summary: model stem, then steps /
 *  cfg / seed when present — basenames only, never a full path. */
function summaryLine(d) {
  const parts = [];
  if (d.model) parts.push(stem(d.model));
  if (d.steps != null) parts.push(`${d.steps} steps`);
  if (d.cfg != null) parts.push(`cfg ${d.cfg}`);
  if (d.seed != null) parts.push(`seed ${d.seed}`);
  return parts.join(' · ');
}

/** Copy text to the clipboard, in order, without expanding the
 *  section: (a) the Clipboard API when available; (b) the legacy
 *  `document.execCommand('copy')` from a temporary off-screen
 *  textarea (the tailnet http connection is not a secure context,
 *  so the API is absent there); (c) only if both fail, the manual
 *  select-for-copy fallback — which needs visible text, so it asks
 *  for it through `onNeedVisible` first. Never a silent no-op. */
function copyText(text, statusEl, textEl, onNeedVisible) {
  if (!text) return;
  if (typeof navigator !== 'undefined' && navigator.clipboard
      && typeof navigator.clipboard.writeText === 'function') {
    navigator.clipboard.writeText(text).then(
      () => { statusEl.textContent = 'copied to clipboard'; },
      () => { statusEl.textContent = 'copy failed — select the text manually'; });
    return;
  }
  // No Clipboard API: try the legacy copy from a temporary textarea,
  // positioned off-screen (never display:none — it must stay
  // selectable), inside this user gesture. Removed immediately after,
  // so there is no expansion and no visual flash.
  if (typeof document !== 'undefined'
      && typeof document.execCommand === 'function') {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    ta.style.top = '0';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    if (ok) {
      statusEl.textContent = 'copied to clipboard';
      return;
    }
    // else fall through to the manual-select fallback below
  }
  // Last resort: select the prompt text so the user can copy it by
  // hand. The text must be visible to select, so the caller expands
  // the section first (via onNeedVisible).
  if (typeof onNeedVisible === 'function') onNeedVisible();
  const sel = window.getSelection && window.getSelection();
  if (sel && textEl) {
    const range = document.createRange();
    range.selectNodeContents(textEl);
    sel.removeAllRanges();
    sel.addRange(range);
    statusEl.textContent = 'prompt selected — copy with Ctrl/Cmd+C';
  } else {
    statusEl.textContent = 'clipboard unavailable here';
  }
}

function collapsible(container, text, cls, label) {
  const wrap = document.createElement('div');
  const body = document.createElement('div');
  body.className = cls;
  body.textContent = text;
  const toggle = document.createElement('button');
  toggle.className = 'linkbtn';
  toggle.type = 'button';
  const LONG = text.length > 400;
  if (LONG) body.classList.add('clamped');
  toggle.textContent = LONG ? 'Show more' : 'Show less';
  toggle.style.display = LONG ? '' : 'none';
  toggle.addEventListener('click', () => {
    const clamped = body.classList.toggle('clamped');
    toggle.textContent = clamped ? 'Show more' : 'Show less';
  });
  if (label) {
    const lab = document.createElement('div');
    lab.className = 'label';
    lab.textContent = label;
    wrap.appendChild(lab);
  }
  wrap.appendChild(body);
  wrap.appendChild(toggle);
  container.appendChild(wrap);
  return body;
}

/**
 * Render a metadata summary into a container element (the viewer's
 * Prompt section). `data` is the endpoint JSON, or null when the
 * fetch failed. A fetch failure shows a quiet line and never blocks
 * the viewer. The container is fully rebuilt on every call.
 */
export function renderPromptSection(container, data) {
  ensureStyle();
  container.innerHTML = '';
  const root = document.createElement('div');
  root.className = 'ee-prompt';
  container.appendChild(root);
  if (!data) {
    const line = document.createElement('div');
    line.className = 'quiet';
    line.textContent = "couldn't read metadata";
    root.appendChild(line);
    return;
  }
  if (!data.has_metadata) {
    const line = document.createElement('div');
    line.className = 'quiet';
    line.textContent = 'No embedded prompt metadata in this file.';
    root.appendChild(line);
    return;
  }
  // With prompt text: a collapsed header + a body. The header is one
  // line — "Prompt", the model/steps/cfg/seed summary, a Copy button
  // that works WITHOUT expanding, and an expand/collapse toggle. The
  // body holds the settings line, the full prompt (with its own Show
  // more/less clamping) and the negative prompt. Collapsed by default
  // on all widths — the image comes first; the metadata expands only
  // when asked. A tap sticks for this viewer open only — nothing
  // is persisted.
  if (data.prompt) {
    // Collapsed by default on all widths (2026-11-28): the image
    // comes first and the section takes one line until expanded.
    let expanded = false;
    const body = document.createElement('div');
    body.className = 'pbody';
    const settings = settingsLine(data);
    if (settings) {
      const s = document.createElement('div');
      s.className = 'settings';
      s.textContent = settings;
      body.appendChild(s);
    }
    const promptBody = collapsible(body, data.prompt, 'ptext', 'Prompt');
    // The chain passed through a PromptPeek as well as resolving some
    // text: part of the prompt lives in another image — say so, rather
    // than showing a partial prompt as if it were whole.
    if (data.prompt_source_file) {
      const note = document.createElement('div');
      note.className = 'quiet';
      note.textContent = `Part of this prompt comes from image ${data.prompt_source_file}`;
      body.appendChild(note);
    }
    if (data.negative) {
      collapsible(body, data.negative, 'negtext', 'Negative prompt');
    }
    const head = document.createElement('div');
    head.className = 'phead';
    const lab = document.createElement('span');
    lab.className = 'label';
    lab.textContent = 'Prompt';
    head.appendChild(lab);
    const summary = summaryLine(data);
    if (summary) {
      const sum = document.createElement('span');
      sum.className = 'psummary';
      sum.textContent = summary;
      sum.title = summary;
      head.appendChild(sum);
    }
    const status = document.createElement('span');
    status.className = 'status';
    const copy = document.createElement('button');
    copy.className = 'ee-btn';
    copy.type = 'button';
    copy.textContent = '⧉ Copy prompt';
    const toggle = document.createElement('button');
    toggle.className = 'linkbtn';
    toggle.type = 'button';
    const syncToggle = () => {
      toggle.textContent = expanded ? '▴' : '▾';
      toggle.title = expanded ? 'Hide prompt details' : 'Show prompt details';
      body.style.display = expanded ? '' : 'none';
    };
    toggle.addEventListener('click', () => {
      expanded = !expanded;
      syncToggle();
    });
    copy.addEventListener('click', () => {
      // Copy without expanding: the Clipboard API and the
      // execCommand fallback both copy with the body hidden. Only
      // the last-resort manual-select fallback needs visible text,
      // and copyText asks for it (via the callback) when that path
      // is reached.
      copyText(data.prompt, status, promptBody, () => {
        if (!expanded) {
          expanded = true;
          syncToggle();
        }
      });
    });
    head.appendChild(copy);
    head.appendChild(status);
    head.appendChild(toggle);
    syncToggle();
    root.appendChild(head);
    root.appendChild(body);
    return;
  }
  // No prompt text. The PromptPeek line and the bare-settings case
  // are already one-liners — render them directly, no header, no
  // collapse.
  if (data.prompt_source === 'image') {
    const line = document.createElement('div');
    line.textContent = data.prompt_source_file
      ? `Prompt from image ${data.prompt_source_file}`
      : 'Prompt from another image';
    root.appendChild(line);
    const note = document.createElement('div');
    note.className = 'quiet';
    note.textContent = 'The prompt text lives in that image file, not in this one.';
    root.appendChild(note);
    return;
  }
  const settings = settingsLine(data);
  if (settings) {
    const s = document.createElement('div');
    s.className = 'settings';
    s.textContent = settings;
    root.appendChild(s);
  }
  // A negative prompt with no positive (rare, but the A1111 parser can
  // produce it): show it on its own rather than dropping it — the
  // pre-compact code rendered the negative unconditionally.
  if (data.negative) {
    collapsible(root, data.negative, 'negtext', 'Negative prompt');
  }
}
