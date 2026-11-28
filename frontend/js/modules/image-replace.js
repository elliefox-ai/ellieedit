// Shared image Replace flow (2026-11-28) — ONE home for both viewers.
// The Gallery viewer and the Library lightbox are separate implementations
// serving different roots, but the Replace sheet and the targeted refresh
// are the same in both — they live here, and each viewer supplies only
// its own endpoint, URLs, and label updates. Do NOT duplicate the sheet
// or the refresh pattern into the viewers.
//
// Replace is the explicit "put the edited version back" path: the sheet
// NAMES the file being replaced, takes a paste or a file browse, and
// writes nothing before Confirm — no global keystroke triggers a
// replace. Studio paste (image-clipboard.js) is an import and
// deliberately never calls this.
//
// Known limitation (stated, not fixed here): if the replaced file is
// the current Studio working image, Studio keeps its old blob until
// the working image is re-opened — the Gallery/Library side cannot
// reach into Studio's stack.

let sheetOpen = false;

/** True while a Replace sheet is open — viewers check this in their
 *  key handlers so Esc/arrows close the sheet instead of the viewer. */
export function isReplaceSheetOpen() { return sheetOpen; }

function esc(s) {
  return String(s).replace(/[&<>\"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function ensureStyle() {
  if (document.getElementById('ee-replace-style')) return;
  const st = document.createElement('style');
  st.id = 'ee-replace-style';
  st.textContent = `
    .ee-replace-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.6);
      display: flex; align-items: center; justify-content: center; z-index: 300; }
    .ee-replace-sheet { background: #161628; border: 1px solid #2a2a44; border-radius: 10px;
      color: #e0e0f0; padding: 18px; width: min(480px, 92vw); max-height: 88vh;
      overflow: auto; display: flex; flex-direction: column; gap: 12px; }
    .ee-replace-sheet h2 { font-size: 15px; margin: 0; }
    .ee-replace-sheet .sub { color: #8a8ab0; font-size: 12px; }
    .ee-replace-paste { border: 1px dashed #4a4a6a; border-radius: 8px; padding: 14px;
      text-align: center; color: #8a8ab0; font-size: 13px; cursor: pointer; outline: none; }
    .ee-replace-paste:focus { border-color: #7a7ab0; color: #e0e0f0; }
    .ee-replace-preview { display: none; flex-direction: column; gap: 6px; }
    .ee-replace-preview img { max-width: 100%; max-height: 220px; object-fit: contain;
      border-radius: 6px; background: #0e0e1a; }
    .ee-replace-preview .fname { font-size: 12px; color: #8a8ab0; word-break: break-all; }
    .ee-replace-err { display: none; color: #ff9a9a; font-size: 13px; }
    .ee-replace-actions { display: flex; gap: 10px; justify-content: flex-end; }`;
  document.head.appendChild(st);
}

/**
 * Open the Replace sheet for a named file.
 *   name — the filename shown in the title (the file being replaced).
 *   onConfirm — async (file) => {} — the caller POSTs the file to its own
 *     replace endpoint and refreshes its own viewer. The sheet awaits it:
 *     success closes the sheet, failure shows the error and stays open.
 * Nothing is written before Confirm. Paste arrives via the paste event
 * while the sheet is open (no clipboard-read permission needed) or via
 * the Paste button when navigator.clipboard.read exists.
 */
export function openReplaceSheet({ name, onConfirm }) {
  if (sheetOpen) return;
  sheetOpen = true;
  ensureStyle();

  const overlay = document.createElement('div');
  overlay.className = 'ee-replace-overlay';
  overlay.innerHTML = `
    <div class="ee-replace-sheet" role="dialog" aria-label="Replace image">
      <h2>Replace ${esc(name)}?</h2>
      <div class="sub">The original bytes will be overwritten. Nothing is written until you confirm.</div>
      <div class="ee-replace-paste" tabindex="0">Click here, then paste with Ctrl/Cmd+V<br>(long-press → Paste on touch)</div>
      <div style="display:flex;gap:10px">
        <button class="ee-btn" data-act="paste-btn">Paste from clipboard</button>
        <button class="ee-btn" data-act="browse-btn">Browse…</button>
        <input type="file" accept="image/*" data-act="file-input" style="display:none">
      </div>
      <div class="ee-replace-preview"><img alt=""><div class="fname"></div></div>
      <div class="ee-replace-err"></div>
      <div class="ee-replace-actions">
        <button class="ee-btn" data-act="cancel-btn">Cancel</button>
        <button class="ee-btn primary" data-act="confirm-btn" disabled>Replace</button>
      </div>
    </div>`;
  document.body.appendChild(overlay);

  const q = s => overlay.querySelector(s);
  const pasteArea = q('.ee-replace-paste');
  const preview = q('.ee-replace-preview');
  const previewImg = preview.querySelector('img');
  const previewName = preview.querySelector('.fname');
  const errLine = q('.ee-replace-err');
  const confirmBtn = q('[data-act="confirm-btn"]');
  let incoming = null;
  let incomingUrl = null;
  let busy = false;

  function showError(msg) {
    errLine.textContent = msg;
    errLine.style.display = msg ? 'block' : 'none';
  }

  function setIncoming(file) {
    if (!file || typeof file.type !== 'string' || file.type.indexOf('image/') !== 0) {
      showError('that is not an image — paste or choose an image file');
      return;
    }
    showError('');
    if (incomingUrl) URL.revokeObjectURL(incomingUrl);
    incoming = file;
    incomingUrl = URL.createObjectURL(file);
    previewImg.src = incomingUrl;
    previewName.textContent = `${file.name || 'pasted image'} · ${(file.size / 1024).toFixed(0)} KB`;
    preview.style.display = 'flex';
    confirmBtn.disabled = false;
  }

  function close() {
    document.removeEventListener('paste', onPaste, true);
    document.removeEventListener('keydown', onKey, true);
    if (incomingUrl) URL.revokeObjectURL(incomingUrl);
    overlay.remove();
    sheetOpen = false;
  }

  function onPaste(e) {
    const dt = e.clipboardData;
    if (!dt) return;
    const files = [...dt.items]
      .filter(it => it.kind === 'file' && it.type.indexOf('image/') === 0)
      .map(it => it.getAsFile()).filter(Boolean);
    if (!files.length) return; // not an image paste — leave it alone
    e.preventDefault();
    e.stopPropagation();
    setIncoming(files[0]);
  }

  function onKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
  }

  // Capture-phase listeners, so the viewers' own document handlers
  // never see a sheet paste or its Escape: an image paste is
  // stopPropagation'd here (Studio's listener never sees it), and
  // Escape closes the sheet instead of the viewer. Other keys fall
  // through — the viewers guard those with isReplaceSheetOpen().
  document.addEventListener('paste', onPaste, true);
  document.addEventListener('keydown', onKey, true);

  pasteArea.addEventListener('click', () => pasteArea.focus());
  overlay.addEventListener('click', e => { if (e.target === overlay) close(); });
  q('[data-act="cancel-btn"]').addEventListener('click', close);

  q('[data-act="paste-btn"]').addEventListener('click', async () => {
    if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') {
      showError('clipboard read is unavailable here — click the paste area above, then press Ctrl/Cmd+V (long-press → Paste on touch)');
      pasteArea.focus();
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      for (const item of items || []) {
        const type = (item.types || []).find(t => t.indexOf('image/') === 0);
        if (!type) continue;
        setIncoming(await item.getType(type));
        return;
      }
      showError('no image on the clipboard — copy an image first');
    } catch (err) {
      showError(`clipboard read failed (${err.message}) — click the paste area above, then press Ctrl/Cmd+V`);
    }
  });

  const fileInput = q('[data-act="file-input"]');
  q('[data-act="browse-btn"]').addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', () => {
    if (fileInput.files && fileInput.files[0]) setIncoming(fileInput.files[0]);
    fileInput.value = '';
  });

  confirmBtn.addEventListener('click', async () => {
    if (!incoming || busy) return;
    busy = true;
    confirmBtn.disabled = true;
    confirmBtn.textContent = 'Replacing…';
    try {
      await onConfirm(incoming);
      close();
    } catch (err) {
      showError(err && err.message ? err.message : String(err));
      busy = false;
      confirmBtn.disabled = false;
      confirmBtn.textContent = 'Replace';
    }
  });
}

/**
 * Targeted refresh after an in-place overwrite (the PR #38 pattern,
 * shared by the ↻ Refresh button and the Replace flows): re-fetch the
 * file with cache:'reload' — a fresh network fetch that also stores the
 * fresh response back into the HTTP cache — swap the viewer img to a
 * blob of the fresh bytes, then reload-fetch the thumbnail the same way
 * and swap the grid thumbnail. Only the img srcs change, so zoom/pan
 * state on the viewer img is preserved; reset() is never called.
 * The viewer swap happens FIRST, so a thumbnail failure never undoes
 * it. Failures only report via `report` and return false; they never
 * throw. onLoaded({width, height, mtime}) fires once the fresh image
 * loads, so the caller can update its own name line — the caller
 * guards it to the still-open item.
 */
export async function refreshReplacedImage({ fileUrl, thumbUrl, imgEl, gridImgEl, onLoaded, report }) {
  let r;
  try {
    r = await fetch(fileUrl, { cache: 'reload' });
    if (!r.ok) throw new Error(`image refresh failed: ${r.status}`);
  } catch (err) {
    if (report) report(`refresh failed: ${err.message}`);
    return false;
  }
  const blob = await r.blob();
  const old = imgEl.src;
  imgEl.src = URL.createObjectURL(blob);
  if (old.startsWith('blob:')) URL.revokeObjectURL(old);
  imgEl.addEventListener('load', () => {
    const w = imgEl.naturalWidth, h = imgEl.naturalHeight;
    if (!w || !h) return;
    let mtime = null;
    const lm = r.headers.get('Last-Modified');
    if (lm) { const t = Date.parse(lm); if (Number.isFinite(t)) mtime = Math.floor(t / 1000); }
    if (onLoaded) onLoaded({ width: w, height: h, mtime });
  }, { once: true });
  // Thumbnail refresh, on its own: the grid thumb goes fresh too (its
  // src swaps to a blob of the re-fetched bytes), but a failure here
  // only reports.
  try {
    const tr = await fetch(thumbUrl, { cache: 'reload' });
    if (!tr.ok) {
      if (report) report(`thumbnail refresh failed: ${tr.status}`);
    } else if (gridImgEl) {
      const tb = await tr.blob();
      const gold = gridImgEl.src;
      gridImgEl.src = URL.createObjectURL(tb);
      if (gold.startsWith('blob:')) URL.revokeObjectURL(gold);
      if (gridImgEl.dataset) delete gridImgEl.dataset.src;
    }
  } catch (err) {
    if (report) report(`thumbnail refresh failed: ${err.message}`);
  }
  return true;
}
