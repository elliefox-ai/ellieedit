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
    .ee-prompt .settings { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .label { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .ptext { white-space: pre-wrap; word-break: break-word; line-height: 1.45; }
    .ee-prompt .ptext.clamped { max-height: 4.5em; overflow: hidden; }
    .ee-prompt .negtext { white-space: pre-wrap; word-break: break-word; line-height: 1.45;
      font-size: 12px; color: #b9b9d9; }
    .ee-prompt .negtext.clamped { max-height: 3em; overflow: hidden; }
    .ee-prompt .actions { display: flex; gap: 10px; align-items: center; }
    .ee-prompt .status { color: #8a8ab0; font-size: 12px; }
    .ee-prompt .quiet { color: #8a8ab0; font-size: 12px; }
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

function settingsLine(d) {
  const parts = [];
  if (d.model) parts.push(d.model);
  if (Array.isArray(d.loras)) for (const l of d.loras) parts.push(`LoRA ${l}`);
  if (d.steps != null) parts.push(`${d.steps} steps`);
  if (d.cfg != null) parts.push(`cfg ${d.cfg}`);
  if (d.seed != null) parts.push(`seed ${d.seed}`);
  if (d.sampler) parts.push(d.sampler);
  if (d.scheduler) parts.push(d.scheduler);
  return parts.join(' · ');
}

function copyText(text, statusEl, textEl) {
  if (!text) return;
  if (typeof navigator !== 'undefined' && navigator.clipboard
      && typeof navigator.clipboard.writeText === 'function') {
    navigator.clipboard.writeText(text).then(
      () => { statusEl.textContent = 'copied to clipboard'; },
      () => { statusEl.textContent = 'copy failed — select the text manually'; });
    return;
  }
  // No Clipboard API on this connection (tailnet http is not a secure
  // context): select the prompt text so the user can copy it by hand.
  // Never a silent no-op.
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
  const settings = settingsLine(data);
  if (settings) {
    const s = document.createElement('div');
    s.className = 'settings';
    s.textContent = settings;
    root.appendChild(s);
  }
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
  }
  if (data.prompt) {
    const body = collapsible(root, data.prompt, 'ptext', 'Prompt');
    const actions = document.createElement('div');
    actions.className = 'actions';
    const copy = document.createElement('button');
    copy.className = 'ee-btn';
    copy.type = 'button';
    copy.textContent = '⧉ Copy prompt';
    const status = document.createElement('span');
    status.className = 'status';
    copy.addEventListener('click', () => copyText(data.prompt, status, body));
    actions.appendChild(copy);
    actions.appendChild(status);
    root.appendChild(actions);
    // The chain passed through a PromptPeek as well as resolving some
    // text: part of the prompt lives in another image — say so, rather
    // than showing a partial prompt as if it were whole.
    if (data.prompt_source_file) {
      const note = document.createElement('div');
      note.className = 'quiet';
      note.textContent = `Part of this prompt comes from image ${data.prompt_source_file}`;
      root.appendChild(note);
    }
  }
  if (data.negative) {
    collapsible(root, data.negative, 'negtext', 'Negative prompt');
  }
}
