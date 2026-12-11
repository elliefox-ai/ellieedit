// Shared Provenance section + provenance search (issue #14, A2).
// ONE home for both viewers, mirroring image-metadata.js: the Gallery
// viewer and the Library lightbox are separate implementations, but the
// Provenance display and the search UI are the same in both.
//
// The backend returns, per file (/api/gallery/provenance,
// /api/library/provenance):
//   {has_record, source ("embedded"|"log"|"none"), record, sha256}
// `record` is the A1 record: {version, path, source_module, prompt,
// workflow, seed, steps, width, height, loras, denoise, input_image,
// parent_image, sha256, ts, ...extra}. The prompt itself lives in the
// Prompt section (image-metadata.js); this section shows the recorded
// recipe around it — seed, steps, size, LoRAs, parent, source, time.
// A file with no record says so plainly; nothing is ever invented.
//
// Search (/api/provenance/search) is global across gallery banks and
// the library. Results carry bank + path so the host viewer can open
// them; `onOpen` is the host's opener, and the default opens the file
// URL in a new tab.

const _cache = new Map();

function ensureStyle() {
  if (document.getElementById('ee-prov-style')) return;
  const st = document.createElement('style');
  st.id = 'ee-prov-style';
  st.textContent = `
    .ee-prov { border-top: 1px solid #2a2a44; margin-top: 6px; padding-top: 8px;
      display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: #e0e0f0; }
    .ee-prov .settings { color: #8a8ab0; font-size: 12px; }
    .ee-prov .label { color: #8a8ab0; font-size: 12px; }
    .ee-prov .ptext { white-space: pre-wrap; word-break: break-word; line-height: 1.45; }
    .ee-prov .ptext.clamped { max-height: 4.5em; overflow: hidden; }
    .ee-prov .quiet { color: #8a8ab0; font-size: 12px; }
    .ee-prov .linkbtn { background: none; border: none; color: #7a7ab0; cursor: pointer;
      font-size: 12px; padding: 0; text-decoration: underline; }
    .ee-provsearch { display: flex; flex-direction: column; gap: 6px;
      padding: 8px 16px; background: #12121f; border-bottom: 1px solid #2a2a44; }
    .ee-provsearch input { background: #22223a; color: #d4d4e0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 6px 10px; font-size: 13px; width: 100%; box-sizing: border-box; }
    .ee-provsearch .status { color: #8a8ab0; font-size: 11px; }
    .ee-provsearch .refreshbtn { background: #22223a; color: #d4d4e0; border: 1px solid #4a4a6c;
      border-radius: 4px; padding: 4px 10px; font-size: 12px; cursor: pointer; align-self: flex-start; }
    .ee-provsearch .refreshbtn:disabled { opacity: 0.5; cursor: default; }
    .ee-provsearch .results { display: flex; flex-direction: column; gap: 4px; max-height: 260px; overflow-y: auto; }
    .ee-provsearch .row { display: flex; gap: 8px; align-items: center; cursor: pointer;
      background: #1a1a2e; border: 1px solid #2a2a44; border-radius: 6px; padding: 4px 8px; }
    .ee-provsearch .row:hover { border-color: #7a7aff; }
    .ee-provsearch .row img { width: 48px; height: 48px; object-fit: contain; background: #10101f; border-radius: 4px; flex: none; }
    .ee-provsearch .row .txt { min-width: 0; flex: 1; }
    .ee-provsearch .row .prompt { font-size: 12px; color: #e0e0f0; white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis; }
    .ee-provsearch .row .meta { font-size: 11px; color: #8a8ab0; white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis; }
    .ee-provsearch .row .bank { font-size: 10px; color: #6c6c8e; border: 1px solid #4a4a6c;
      border-radius: 8px; padding: 1px 6px; flex: none; }
    /* Mobile (2026-12-08): the results toggle is mobile-only — hidden
       above 900px, so desktop never sees it and never collapses. */
    .ee-provsearch .restoggle { display: none; background: #22223a; color: #d4d4e0;
      border: 1px solid #4a4a6c; border-radius: 4px; padding: 4px 10px;
      font-size: 12px; cursor: pointer; align-self: flex-start; }
    @media (max-width: 900px) {
      .ee-provsearch .restoggle { display: block; min-height: 44px; }
      .ee-provsearch.collapsed .results { display: none; }
      .ee-provsearch input { min-height: 44px; font-size: 16px; }
      .ee-provsearch .refreshbtn { min-height: 44px; }
      .ee-provsearch .row .prompt, .ee-provsearch .row .meta {
        white-space: normal; display: -webkit-box; -webkit-line-clamp: 2;
        -webkit-box-orient: vertical; overflow: hidden; }
      .ee-provsearch .row .bank { display: none; }
    }`;
  document.head.appendChild(st);
}

/** Fetch provenance for one viewed image, cached per URL+mtime so
 *  navigating back does not refetch. Rejects on a fetch/HTTP failure
 *  (callers show a quiet line, never a dialog). */
export function loadProvenance(url, mtime) {
  const key = `${url}|${mtime == null ? '' : mtime}`;
  const hit = _cache.get(key);
  if (hit) return hit;
  const p = fetch(url).then(r => {
    if (!r.ok) throw new Error(`provenance ${r.status}`);
    return r.json();
  });
  _cache.set(key, p);
  p.catch(() => _cache.delete(key)); // a failure is retryable
  return p;
}

function settingsLine(rec) {
  const parts = [];
  if (rec.workflow) parts.push(rec.workflow);
  if (rec.seed != null) parts.push(`seed ${rec.seed}`);
  if (rec.steps != null) parts.push(`${rec.steps} steps`);
  if (rec.width != null && rec.height != null) parts.push(`${rec.width}×${rec.height}`);
  if (rec.denoise != null) parts.push(`denoise ${rec.denoise}`);
  if (Array.isArray(rec.loras)) {
    for (const lo of rec.loras) {
      if (lo && lo.name) parts.push(`LoRA ${lo.name}`);
    }
  }
  return parts.join(' · ');
}

function collapsible(container, text, label) {
  const wrap = document.createElement('div');
  const body = document.createElement('div');
  body.className = 'ptext';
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
}

/**
 * Render a provenance record into a container element (the viewer's
 * Provenance section, next to the Prompt section). `data` is the
 * endpoint JSON, or null when the fetch failed. A fetch failure shows
 * a quiet line and never blocks the viewer. The container is fully
 * rebuilt on every call.
 */
export function renderProvenanceSection(container, data) {
  ensureStyle();
  container.innerHTML = '';
  const root = document.createElement('div');
  root.className = 'ee-prov';
  container.appendChild(root);
  if (!data) {
    const line = document.createElement('div');
    line.className = 'quiet';
    line.textContent = "couldn't read provenance";
    root.appendChild(line);
    return;
  }
  if (!data.has_record || !data.record) {
    const line = document.createElement('div');
    line.className = 'quiet';
    line.textContent = 'No provenance record for this image.';
    root.appendChild(line);
    const note = document.createElement('div');
    note.className = 'quiet';
    note.textContent = 'New generations embed their recipe in the file.';
    root.appendChild(note);
    return;
  }
  const rec = data.record;
  // Collapsed by default (2026-12-04, matching the Prompt section's
  // 2026-11-28 pattern): the image comes first and provenance takes
  // one line until expanded. A tap sticks for this viewer open only.
  let expanded = false;
  const body = document.createElement('div');
  const src = document.createElement('div');
  src.className = 'settings';
  src.textContent = data.source === 'embedded'
    ? 'Recipe embedded in this file'
    : 'Recipe from the provenance log — the file itself carries no embedded record.';
  body.appendChild(src);
  const settings = settingsLine(rec);
  if (settings) {
    const s = document.createElement('div');
    s.className = 'settings';
    s.textContent = settings;
    body.appendChild(s);
  }
  if (rec.prompt) collapsible(body, rec.prompt, 'Prompt (as recorded)');
  if (rec.parent_image) {
    const line = document.createElement('div');
    line.className = 'settings';
    line.textContent = `Made from ${rec.parent_image}`;
    body.appendChild(line);
  }
  const meta = [];
  if (rec.source_module) meta.push(rec.source_module);
  if (rec.ts) meta.push(rec.ts);
  if (data.sha256) meta.push(`sha256 ${String(data.sha256).slice(0, 12)}…`);
  if (meta.length) {
    const m = document.createElement('div');
    m.className = 'quiet';
    m.textContent = meta.join(' · ');
    body.appendChild(m);
  }
  const head = document.createElement('div');
  head.className = 'phead';
  const lab = document.createElement('span');
  lab.className = 'label';
  lab.textContent = 'Provenance';
  head.appendChild(lab);
  const summary = settings || (data.source === 'embedded' ? 'embedded in file' : 'from the log');
  if (summary) {
    const sum = document.createElement('span');
    sum.className = 'psummary';
    sum.textContent = summary;
    sum.title = summary;
    head.appendChild(sum);
  }
  const toggle = document.createElement('button');
  toggle.className = 'linkbtn';
  toggle.type = 'button';
  const syncToggle = () => {
    toggle.textContent = expanded ? '▴' : '▾';
    toggle.title = expanded ? 'Hide provenance' : 'Show provenance';
    body.style.display = expanded ? '' : 'none';
  };
  toggle.addEventListener('click', () => {
    expanded = !expanded;
    syncToggle();
  });
  head.appendChild(toggle);
  syncToggle();
  root.appendChild(head);
  root.appendChild(body);
}

function fileUrl(r) {
  return r.bank === 'library'
    ? `/api/library/file?path=${encodeURIComponent(r.path)}`
    : `/api/gallery/file?path=${encodeURIComponent(r.path)}`
      + (r.bank && r.bank !== 'primary' ? `&bank=${encodeURIComponent(r.bank)}` : '');
}

function thumbUrl(r) {
  return r.bank === 'library'
    ? `/api/library/thumb?path=${encodeURIComponent(r.path)}`
    : `/api/gallery/thumb?path=${encodeURIComponent(r.path)}`
      + (r.bank && r.bank !== 'primary' ? `&bank=${encodeURIComponent(r.bank)}` : '');
}

/**
 * Render the provenance search box + results into a container.
 * `opts.onOpen(result)` opens a clicked result (the host viewer's
 * opener); without it, the file opens in a new tab. Empty query
 * browses the most recent records. All result text is set via
 * textContent — prompt text is user data and is never innerHTML.
 */
export function renderProvenanceSearch(container, opts = {}) {
  ensureStyle();
  container.innerHTML = '';
  const root = document.createElement('div');
  root.className = 'ee-provsearch';
  container.appendChild(root);
  const input = document.createElement('input');
  input.type = 'search';
  input.placeholder = 'Search provenance — prompt, LoRA, workflow, seed…';
  input.setAttribute('aria-label', 'Search provenance records');
  root.appendChild(input);
  const status = document.createElement('div');
  status.className = 'status';
  root.appendChild(status);
  // Refresh control (2026-12-05): a rescan over ~99k files takes
  // 60s+ cold, so POST /api/provenance/refresh starts a background
  // job and returns at once — this button polls the job and reports
  // running / done (with the summary) / error, then re-runs the
  // current search so new records show up. No page reload.
  const refreshBtn = document.createElement('button');
  refreshBtn.className = 'refreshbtn';
  refreshBtn.type = 'button';
  refreshBtn.textContent = '↻ Refresh index';
  refreshBtn.title = 'Rescan the library for new provenance records';
  root.appendChild(refreshBtn);
  // Mobile results toggle (2026-12-08): on narrow screens the results
  // list (~260px) crushes the gallery grid to a sliver, so it starts
  // collapsed and expands on demand. The search still runs on mount in
  // the background, so expanding shows loaded results. Desktop never
  // sees the toggle (display:none above 900px) and never collapses.
  const resToggle = document.createElement('button');
  resToggle.className = 'restoggle';
  resToggle.type = 'button';
  resToggle.setAttribute('aria-expanded', 'true');
  root.appendChild(resToggle);
  let resultCount = 0;
  function syncToggle() {
    const collapsed = root.classList.contains('collapsed');
    resToggle.textContent = collapsed
      ? `Show results${resultCount ? ` (${resultCount})` : ''}`
      : 'Hide results';
    resToggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
  }
  resToggle.addEventListener('click', () => {
    root.classList.toggle('collapsed');
    syncToggle();
  });
  if (window.matchMedia('(max-width: 900px)').matches) {
    root.classList.add('collapsed');
  }
  syncToggle();
  const results = document.createElement('div');
  results.className = 'results';
  root.appendChild(results);
  let token = 0;
  let timer = null;
  let refreshToken = 0;
  let refreshTimer = null;

  async function run(q) {
    const t = ++token;
    status.textContent = 'Searching…';
    const url = `/api/provenance/search?limit=50`
      + (q ? `&q=${encodeURIComponent(q)}` : '');
    try {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`search ${r.status}`);
      const data = await r.json();
      if (t !== token) return;
      results.innerHTML = '';
      if (data.warming) {
        status.textContent = 'Index is warming up — first build after a restart takes a minute. Try again shortly.';
        resultCount = 0;
        syncToggle();
        return;
      }
      const rows = Array.isArray(data.results) ? data.results : [];
      status.textContent = rows.length
        ? `${data.count} result${data.count === 1 ? '' : 's'} · ${data.indexed} indexed`
        : (q ? 'No matches.' : 'No provenance records indexed yet.');
      resultCount = rows.length;
      syncToggle();
      for (const res of rows) {
        const row = document.createElement('div');
        row.className = 'row';
        row.tabIndex = 0;
        const img = document.createElement('img');
        img.alt = '';
        img.loading = 'lazy';
        img.src = thumbUrl(res);
        row.appendChild(img);
        const txt = document.createElement('div');
        txt.className = 'txt';
        const pr = document.createElement('div');
        pr.className = 'prompt';
        pr.textContent = res.prompt || '(no prompt recorded)';
        txt.appendChild(pr);
        const mt = document.createElement('div');
        mt.className = 'meta';
        const bits = [];
        if (res.seed != null) bits.push(`seed ${res.seed}`);
        if (res.workflow) bits.push(res.workflow);
        if (Array.isArray(res.loras)) {
          for (const lo of res.loras) if (lo && lo.name) bits.push(lo.name);
        }
        if (res.ts) bits.push(String(res.ts).slice(0, 10));
        mt.textContent = bits.join(' · ');
        txt.appendChild(mt);
        row.appendChild(txt);
        const badge = document.createElement('span');
        badge.className = 'bank';
        badge.textContent = res.bank === 'library' ? 'Library' : (res.bank || 'Gallery');
        row.appendChild(badge);
        const open = () => {
          if (typeof opts.onOpen === 'function') opts.onOpen(res);
          else window.open(fileUrl(res), '_blank');
        };
        row.addEventListener('click', open);
        row.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') open();
        });
        results.appendChild(row);
      }
    } catch {
      if (t !== token) return;
      status.textContent = "couldn't search provenance";
    }
  }

  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => run(input.value.trim()), 250);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      clearTimeout(timer);
      run(input.value.trim());
    }
  });

  async function pollRefresh(jobId, t) {
    try {
      const r = await fetch(`/api/provenance/refresh/${encodeURIComponent(jobId)}`);
      if (!r.ok) throw new Error(`refresh ${r.status}`);
      const job = await r.json();
      if (t !== refreshToken) return; // superseded
      if (job.status === 'done') {
        const res = job.result || {};
        status.textContent = `Index refreshed — ${res.files ?? '?'} files, `
          + `${res.indexed ?? '?'} records in ${res.seconds ?? '?'}s.`;
        refreshBtn.disabled = false;
        run(input.value.trim());
        return;
      }
      if (job.status === 'error') {
        status.textContent = `Index refresh failed: ${job.error || 'unknown error'}`;
        refreshBtn.disabled = false;
        return;
      }
      status.textContent = 'Refreshing index…';
      refreshTimer = setTimeout(() => pollRefresh(jobId, t), 1000);
    } catch {
      if (t !== refreshToken) return;
      status.textContent = "couldn't check refresh status";
      refreshBtn.disabled = false;
    }
  }

  refreshBtn.addEventListener('click', async () => {
    const t = ++refreshToken;
    clearTimeout(refreshTimer);
    refreshBtn.disabled = true;
    status.textContent = 'Starting index refresh…';
    try {
      const r = await fetch('/api/provenance/refresh', { method: 'POST' });
      if (!r.ok) throw new Error(`refresh ${r.status}`);
      const job = await r.json();
      if (t !== refreshToken) return;
      if (!job.job_id) throw new Error('no job id');
      status.textContent = 'Refreshing index…';
      refreshTimer = setTimeout(() => pollRefresh(job.job_id, t), 1000);
    } catch {
      if (t !== refreshToken) return;
      status.textContent = "couldn't start index refresh";
      refreshBtn.disabled = false;
    }
  });
  run('');
}
