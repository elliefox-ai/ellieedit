// Studio capability controls — headless mount regression (Klein 9B v2, 2026-12-03).
//
// WHY THIS TEST EXISTS. No other test mounts Studio. shell.js mounts every
// module inside Promise.all(...).then(...).catch(...); a throw inside
// mountStudio lands in that .catch, which only writes the job bar and calls
// console.error — the process still exits 0 and every suite stays green.
// That is how a `curCaps()` call with no definition reached the live Studio
// and blanked it (2026-12-01). (Under the older stub DOM in
// load-path.test.mjs, buildTabs() itself throws, so mountAll() never runs.)
//
// WHAT IT DOES. Imports the REAL shell.js — which imports the real studio.js
// and runs its real mount against the real panelHTML — under a stub DOM and
// a stubbed fetch that answers /api/foxden/config with a caps payload.
// Nothing touches the network or ComfyUI. It then drives the capability
// controls the way the operator does (model toggle, Scale toggle, Reference 2
// upload, Generate) and asserts the request the backend will receive, plus
// the guards that stop a two-reference run before it starts.
//
// SCOPE. Studio is the subject. Sibling modules mount under the same stub
// right after it; a stub-related throw in one of theirs is reported on
// stderr but is not this test's failure. A throw inside studio.js IS.
//
// Run: node tests/js/studio-caps.test.mjs   (exit 0 = pass)
import assert from 'node:assert/strict';
import { setTimeout as sleep } from 'node:timers/promises';

// ── keep the process from lingering on UI timers (toasts, GCs) ──
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...a) => {
  const t = realSetTimeout(fn, ms, ...a);
  if (ms >= 1000) t.unref();
  return t;
};

// Poll until fn() is truthy (resolves false at the deadline). The test waits
// on real completion signals — never fixed sleeps — so it is fast when the
// machine is quick and still correct under load.
const waitFor = async (fn, ms = 10000, step = 25) => {
  for (const t0 = Date.now(); ; await sleep(step)) {
    let v = false;
    try { v = fn(); } catch { /* not ready yet */ }
    if (v) return v;
    if (Date.now() - t0 > ms) return false;
  }
};

// ── stub DOM ──────────────────────────────────────────────────────────────
// Enough of an element for the mount path: a class list kept in sync with
// `className`, child list, listeners, and selectors for the simple forms the
// modules use (tag / .class / #id / [attr] / [attr="v"] and compounds). An
// element whose innerHTML was assigned is NOT parsed into children, except
// that `[data-id="x"]` resolves to one stable element materialized from that
// control's start tag — and to null when the markup has no such control,
// exactly as in a browser. That is what makes a dropped or renamed control a
// loud TypeError here instead of a blank tab on the iPad.
const CAMEL = s => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());

function compileSel(sel) {
  const out = { tag: null, id: null, classes: [], attrs: [] };
  const re = /([.#]?)([\w-]+)|\[([^\]=\s]+)(?:="([^"]*)")?\]/g;
  let m, used = 0;
  while ((m = re.exec(sel))) {
    used += m[0].length;
    if (m[3] !== undefined) out.attrs.push([m[3], m[4]]);
    else if (m[1] === '.') out.classes.push(m[2]);
    else if (m[1] === '#') out.id = m[2];
    else out.tag = m[2].toUpperCase();
  }
  return used === sel.trim().length ? out : null;
}

function attrOf(el, k) {
  if (k.startsWith('data-')) {
    const key = CAMEL(k.slice(5));
    return key in el.dataset ? el.dataset[key] : undefined;
  }
  if (k === 'class') return el.className;
  if (k === 'id') return el.id;
  return el[k];
}

function matches(el, c) {
  if (!el || typeof el.matchesSel !== 'function') return false;
  if (c.tag && el.tagName !== c.tag) return false;
  if (c.id && el.id !== c.id) return false;
  if (c.classes.some(k => !el._classes.has(k))) return false;
  for (const [k, v] of c.attrs) {
    const val = attrOf(el, k);
    if (val === undefined || val === null) return false;
    if (v !== undefined && val !== v) return false;
  }
  return true;
}

function parseOptions(html) {
  const out = [];
  const re = /<option([^>]*)>([^<]*)<\/option>/g;
  let m;
  while ((m = re.exec(html))) {
    const v = /value="([^"]*)"/.exec(m[1]);
    out.push({ value: v ? v[1] : m[2].trim(), disabled: /\bdisabled\b/.test(m[1]), text: m[2] });
  }
  return out;
}

class ClassList {
  constructor(el) { this.el = el; }
  add(...c) { for (const x of c) this.el._classes.add(x); }
  remove(...c) { for (const x of c) this.el._classes.delete(x); }
  toggle(c, force) {
    const on = force === undefined ? !this.el._classes.has(c) : !!force;
    if (on) this.el._classes.add(c); else this.el._classes.delete(c);
    return on;
  }
  contains(c) { return this.el._classes.has(c); }
}

const PNG = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82]);

function fakeCtx() {
  const t = {};
  return new Proxy(t, {
    get(o, p) {
      if (p === 'createLinearGradient' || p === 'createRadialGradient') return () => ({ addColorStop() {} });
      if (p === 'measureText') return () => ({ width: 10 });
      if (p === 'getImageData') return (x, y, w, h) => ({ data: new Uint8ClampedArray(Math.max(1, w * h) * 4), width: w, height: h });
      if (!(p in o)) o[p] = () => {};
      return o[p];
    },
    set(o, p, v) { o[p] = v; return true; },
  });
}

class FakeStyle {
  constructor() { this._p = new Map(); }
  setProperty(k, v) {
    const s = v === undefined || v === null ? '' : String(v);
    if (s) this._p.set(k, s); else this._p.delete(k);
    this[k] = s;
  }
  getPropertyValue(k) { return this._p.get(k) ?? (typeof this[k] === 'string' ? this[k] : ''); }
  removeProperty(k) { this._p.delete(k); this[k] = ''; }
}

class FakeEl {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.childNodes = []; this.parentNode = null;
    this.style = new FakeStyle(); this.dataset = {}; this._attrs = {}; this._classes = new Set();
    this._q = new Map(); this._l = {}; this._ctx = null;
    this.classList = new ClassList(this);
    this.hidden = false; this.disabled = false; this.value = ''; this.checked = false; this.id = '';
    this.clientWidth = 1024; this.clientHeight = 768; this.offsetWidth = 1024; this.offsetHeight = 768;
    this.naturalWidth = 0; this.naturalHeight = 0; this.width = 0; this.height = 0;
    this.scrollTop = 0; this.scrollLeft = 0; this.offsetTop = 0; this.offsetLeft = 0;
    this._text = ''; this._html = null;
  }
  get className() { return [...this._classes].join(' '); }
  set className(v) { this._classes = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get children() { return this.childNodes.filter(c => c instanceof FakeEl); }
  setAttribute(k, v) {
    v = String(v);
    this._attrs[k] = v;
    if (k === 'class') this.className = v;
    else if (k === 'id') this.id = v;
    else if (k === 'hidden') this.hidden = true;
    else if (k === 'disabled') this.disabled = true;
    else if (k === 'checked') this.checked = true;
    else if (k === 'value') this.value = v;
    else if (k === 'type') this.type = v;
    else if (k.startsWith('data-')) this.dataset[CAMEL(k.slice(5))] = v;
  }
  getAttribute(k) { return k in this._attrs ? this._attrs[k] : null; }
  hasAttribute(k) { return k in this._attrs; }
  removeAttribute(k) { delete this._attrs[k]; }
  appendChild(c) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.childNodes.push(c);
    return c;
  }
  prepend(c) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.childNodes.unshift(c);
    return c;
  }
  insertBefore(c, ref) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this;
    const i = ref ? this.childNodes.indexOf(ref) : -1;
    if (i < 0) this.childNodes.push(c); else this.childNodes.splice(i, 0, c);
    return c;
  }
  removeChild(c) {
    const i = this.childNodes.indexOf(c);
    if (i >= 0) this.childNodes.splice(i, 1);
    c.parentNode = null;
    return c;
  }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  _node(x) { return typeof x === 'string' || typeof x === 'number' ? document.createTextNode(String(x)) : x; }
  append(...nodes) { for (const n of nodes) this.appendChild(this._node(n)); }
  prepend(...nodes) { for (const n of nodes.reverse()) this.prepend(this._node(n)); }
  replaceChildren(...nodes) { for (const c of [...this.childNodes]) this.removeChild(c); this.append(...nodes); }
  _siblingSplice(side, nodes) {
    const p = this.parentNode; if (!p) return;
    let i = p.childNodes.indexOf(this) + (side === 'after' ? 1 : 0);
    for (const n of nodes) { const x = this._node(n); x.parentNode = null; p.childNodes.splice(i++, 0, x); x.parentNode = p; }
  }
  after(...nodes) { this._siblingSplice('after', nodes); }
  before(...nodes) { this._siblingSplice('before', nodes); }
  replaceWith(...nodes) { const p = this.parentNode; if (!p) return; this.after(...nodes); p.removeChild(this); }
  cloneNode(deep) {
    const c = new FakeEl(this.tagName);
    c.className = this.className; c._attrs = { ...this._attrs }; c.dataset = { ...this.dataset };
    c._html = this._html; c._text = this._text;
    if (deep) for (const ch of this.childNodes) c.appendChild(ch.cloneNode(true));
    return c;
  }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get nextElementSibling() { const s = this.parentNode ? this.parentNode.children : []; return s[s.indexOf(this) + 1] || null; }
  get previousElementSibling() { const s = this.parentNode ? this.parentNode.children : []; return s[s.indexOf(this) - 1] || null; }
  toggleAttribute(k, force) {
    const has = k in this._attrs; const on = force === undefined ? !has : !!force;
    if (on) this.setAttribute(k, ''); else this.removeAttribute(k);
    return on;
  }
  scrollIntoView() {} scrollTo() {} scrollBy() {}
  insertAdjacentHTML(_pos, html) { this._html = (this._html ?? '') + html; }
  contains(x) { for (const c of this.childNodes) { if (c === x || c.contains(x)) return true; } return false; }
  addEventListener(t, fn) { (this._l[t] ??= []).push(fn); }
  removeEventListener(t, fn) { this._l[t] = (this._l[t] || []).filter(f => f !== fn); }
  dispatch(type, extra = {}) {
    const ev = { type, target: this, currentTarget: this, defaultPrevented: false,
      stopPropagation() {}, stopImmediatePropagation() {}, preventDefault() {}, ...extra };
    for (const fn of [...(this._l[type] || [])]) fn(ev);
    return ev;
  }
  click() { return this.dispatch('click'); }
  focus() {} blur() {} select() {}
  setPointerCapture() {} releasePointerCapture() {}
  getBoundingClientRect() {
    return { x: 0, y: 0, left: 0, top: 0, right: 1024, bottom: 768, width: 1024, height: 768 };
  }
  getContext() { return (this._ctx ??= fakeCtx()); }
  toDataURL() { return 'data:image/png;base64,AAAA'; }
  get textContent() { return this._text + this.childNodes.map(c => c.textContent).join(''); }
  set textContent(v) { this._text = String(v); this.childNodes = []; this._html = null; }
  get innerHTML() { return this._html ?? ''; }
  set innerHTML(v) {
    this._html = String(v); this._text = ''; this.childNodes = []; this._q.clear();
    if (this.tagName === 'SELECT') {          // a browser resets a <select> to its first option
      this.options = parseOptions(this._html);
      this.value = this.options[0] ? this.options[0].value : '';
    }
  }
  matchesSel(sel) { const c = compileSel(sel); return !!c && matches(this, c); }
  matches(sel) { return this.matchesSel(sel); }
  closest(sel) {
    for (let e = this; e; e = e.parentNode) if (e.matchesSel(sel)) return e;
    return null;
  }
  querySelectorAll(sel) {
    const c = compileSel(sel);
    if (!c) return [];
    const out = [];
    const walk = el => { for (const ch of el.childNodes) { if (matches(ch, c)) out.push(ch); walk(ch); } };
    walk(this);
    return out;
  }
  _materialize(sel) {
    const m = /^\[data-id="([^"]+)"\]$/.exec(sel);
    if (!m) return new FakeEl('div');         // class/id/tag selector: permissive
    if (this._html === null) return new FakeEl('div');
    const at = this._html.indexOf(`data-id="${m[1]}"`);
    if (at < 0) return null;                  // not in the panel markup — as in a browser
    const start = this._html.lastIndexOf('<', at);
    const end = this._html.indexOf('>', at);
    const el = new FakeEl('div');
    const tag = /^<([a-zA-Z][\w-]*)([\s\S]*?)>$/.exec(this._html.slice(start, end + 1));
    if (tag) {
      el.tagName = tag[1].toUpperCase();
      const re = /([a-zA-Z_:-]+)(?:="([^"]*)")?/g;
      let a;
      while ((a = re.exec(tag[2]))) el.setAttribute(a[1], a[2] ?? '');
    }
    el.parentNode = this;
    return el;
  }
  querySelector(sel) {
    if (this._q.has(sel)) return this._q.get(sel);
    const hit = this.querySelectorAll(sel)[0];
    const el = hit || this._materialize(sel);
    this._q.set(sel, el);
    return el;
  }
}

function storage() {
  const m = new Map();
  return {
    get length() { return m.size; }, key: i => [...m.keys()][i] ?? null,
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => { m.set(String(k), String(v)); },
    removeItem: k => { m.delete(k); }, clear: () => m.clear(),
  };
}

const byId = new Map();
const document = {
  body: new FakeEl('body'), head: new FakeEl('head'), documentElement: new FakeEl('html'),
  hidden: false, readyState: 'complete', activeElement: null,
  createElement: tag => new FakeEl(tag),
  createElementNS: (_ns, tag) => new FakeEl(tag),
  createTextNode: t => { const e = new FakeEl('#text'); e._text = String(t); return e; },
  getElementById: id => byId.get(id) || null,
  querySelector: () => null, querySelectorAll: () => [],
  elementFromPoint: () => null,
  addEventListener() {}, removeEventListener() {},
};
const tabbar = new FakeEl('div'); tabbar.id = 'tabbar';
const host = new FakeEl('div'); host.id = 'module-host';
const jobbar = new FakeEl('div'); jobbar.id = 'jobbar';
for (const e of [tabbar, host, jobbar]) { byId.set(e.id, e); document.body.appendChild(e); }

const winListeners = {};
const window = {
  addEventListener(t, fn) { (winListeners[t] ??= []).push(fn); },
  removeEventListener() {},
  dispatchEvent(ev) { for (const fn of [...(winListeners[ev.type] || [])]) fn(ev); return true; },
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
  innerWidth: 1280, innerHeight: 800, outerWidth: 1280, outerHeight: 800, devicePixelRatio: 1,
  scrollX: 0, scrollY: 0, pageXOffset: 0, pageYOffset: 0,
  open: () => null, confirm: () => true, prompt: () => '', alert() {},
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  visualViewport: { addEventListener() {}, removeEventListener() {}, scale: 1, offsetLeft: 0, offsetTop: 0, width: 1280, height: 800 },
};
const define = (k, v) => Object.defineProperty(globalThis, k, { value: v, writable: true, configurable: true });
define('document', document); define('window', window);
define('sessionStorage', storage()); define('localStorage', storage());
define('CustomEvent', class { constructor(type, opts = {}) { this.type = type; this.detail = opts.detail; } });
define('Event', class { constructor(type, opts = {}) { this.type = type; this.detail = opts.detail; } });
define('location', { hash: '', href: 'http://localhost/', search: '', origin: 'http://localhost' });
define('requestAnimationFrame', fn => setTimeout(fn, 0));
define('cancelAnimationFrame', id => clearTimeout(id));
define('getComputedStyle', window.getComputedStyle);
define('prompt', () => ''); define('confirm', () => true); define('alert', () => {});
define('Image', class { constructor(w, h) { this.naturalWidth = w || 300; this.naturalHeight = h || 200; } });
define('ImageData', class { constructor(data, w, h) { this.data = data; this.width = w; this.height = h; } });
define('FileReader', class { readAsDataURL() { queueMicrotask(() => this.onload && this.onload()); } readAsArrayBuffer() { queueMicrotask(() => this.onload && this.onload()); } });
for (const n of ['IntersectionObserver', 'ResizeObserver', 'MutationObserver']) {
  define(n, class { observe() {} unobserve() {} disconnect() {} takeRecords() { return []; } });
}

// ── stubbed fetch: the only way out, and it goes nowhere ──────────────────
const CAPS = { refs: 2, scale_mode: true, always_reference: true };
const CONFIG = {
  workflows: [
    { id: 'klein', file: 'klein_gen_basic.json', available: true, edit: true, family: 'klein', caps: {} },
    { id: 'klein-4b', file: 'klein_4b_gen_basic.json', available: true, edit: true, family: 'klein', caps: {} },
    { id: 'klein_9b_v2', file: 'klein_9b_v2.json', available: true, edit: true, family: 'klein', caps: CAPS },
  ],
  families: { klein: { models: {
    '9b': { gen: 'klein', edit: 'klein' },
    '4b': { gen: 'klein-4b', edit: 'klein-4b' },
    '9b-v2': { gen: 'klein_9b_v2', edit: 'klein_9b_v2' } } } },
  default_workflow: 'klein', loras: [], loras_dir: '/x', comfy_url: 'http://x', comfy_reachable: false,
};
const calls = [], uploads = [], generates = [];
const reply = (status, data) => ({
  ok: status >= 200 && status < 300, status,
  json: async () => data, text: async () => JSON.stringify(data),
  blob: async () => new Blob([PNG], { type: 'image/png' }),
  arrayBuffer: async () => PNG.buffer,
});
define('fetch', async (url, opts = {}) => {
  const u = String(url), method = (opts.method || 'GET').toUpperCase();
  calls.push({ url: u, method });
  if (u === '/api/foxden/config') return reply(200, CONFIG);
  if (u === '/api/foxden/workflows/schema') return reply(200, { families: CONFIG.families });
  if (u === '/api/foxden/presets' && method === 'GET') return reply(200, { presets: [], last: null });
  if (u === '/api/foxden/upload') {
    const fd = opts.body;
    const f = fd && typeof fd.get === 'function' ? fd.get('image') : null;
    const name = (f && f.name) || 'upload.bin';
    uploads.push({ name, overwrite: fd && typeof fd.get === 'function' ? fd.get('overwrite') : null });
    return reply(200, { name, subfolder: '', type: 'input' });
  }
  if (u === '/api/foxden/generate') {
    generates.push(JSON.parse(opts.body));
    return reply(200, { prompt_id: 'pid-1', seed: 7, workflow: 'klein_9b_v2' });
  }
  if (u.startsWith('/api/foxden/status/')) {
    return reply(200, { state: 'done', outputs: ['/api/foxden/view?filename=foxden_00001_.png&subfolder=&type=output'] });
  }
  if (u.startsWith('/api/gallery/file?')) return opts.method === 'HEAD' ? { ok: true, status: 200 } : reply(200, {});
  if (u.startsWith('/api/foxden/provenance?')) return reply(404, { detail: 'no provenance record for this path' });
  return reply(200, {});
});

// every fetch must be one of ours: an absolute URL would leave the machine
{
  const guarded = globalThis.fetch;
  define('fetch', (url, opts) => {
    assert.ok(!/^[a-z]+:/i.test(String(url)), `fetch tried to leave the stub: ${url}`);
    return guarded(url, opts);
  });
}

// ── record what shell.js's .catch reports ─────────────────────────────────
const reported = [];
const realError = console.error;
console.error = (...a) => { reported.push(a.map(x => (x && x.stack) || String(x)).join(' ')); };

// ── import the real modules: the shell imports + mounts them in registry ──
// order (sorted by `order`). Studio (order 0) is second, right after gallery
// (order -1), so ONLY a throw inside gallery's mount can keep Studio from
// mounting; every later sibling mounts after it and cannot.
await import('../../frontend/js/shell.js');

// Studio never mounting has exactly one cause here — it is SECOND in the
// registry loop (gallery, order -1, is first), so only a stub gap in
// gallery's mount can keep it from its turn. Name that in the failure.
const panel = await waitFor(() => host.children.find(c => c.id === 'module-studio'));
const siblings = reported.filter(e => !/modules\/studio\.js/.test(e));
assert.ok(panel, 'Studio never mounted. A sibling that mounts BEFORE it threw under the stub DOM — '
  + 'extend the stub in this file. Job bar: ' + jobbar.innerHTML.slice(0, 300) + '\n  '
  + siblings.map(e => e.split('\n')[0]).join('\n  '));
const studioErrors = reported.filter(e => /modules\/studio\.js/.test(e));
assert.deepEqual(studioErrors, [], 'mountStudio threw');
for (const e of siblings) realError(`(not this test's subject) sibling module: ${e.split('\n')[0]}`);
const q = id => panel.querySelector(`[data-id="${id}"]`);
const byClass = (root, cls) => {
  const out = [];
  const walk = el => { for (const c of el.childNodes) { if (c._classes.has(cls)) out.push(c); walk(c); } };
  walk(root);
  return out;
};
const clickModel = key => {
  const btn = q('seg-model').children.find(c => c.dataset.m === key);
  assert.ok(btn, `model button ${key}`);
  q('seg-model').dispatch('click', { target: btn });
};

// mount ran to its last line: the candidate strip was rendered (4 empty
// slots + the source group)
assert.equal(q('cands').children.length, 5, 'candidate strip rendered at mount');
for (const id of ['scalerow', 'seg-scale', 'denoise', 'dval', 'prompt', 'cands', 'ovcands', 'genfab']) {
  assert.ok(q(id), `control [data-id="${id}"] exists in panelHTML`);
}

// ── default workflow (klein 9b, caps {}): neither control shows ──────────
assert.ok(await waitFor(() => q('wf').value === 'klein'), 'config loaded: workflow select populated');
assert.equal(q('wf').value, 'klein');
assert.equal(q('scalerow').hidden, true, 'Scale row hidden without the scale_mode cap');
assert.equal(byClass(q('cands'), 'st-ref2').length, 0, 'no Reference 2 slot without the refs cap');
assert.equal(byClass(q('ovcands'), 'st-ref2').length, 0);

// ── 9B v2: both controls follow the composed workflow ─────────────────────
clickModel('9b-v2');
assert.equal(q('scalerow').hidden, false, 'Scale row shown for a scale_mode workflow');
for (const strip of ['cands', 'ovcands']) {
  const slots = byClass(q(strip), 'st-ref2');
  assert.equal(slots.length, 1, `one Reference 2 slot in ${strip}`);
  assert.ok(slots[0]._classes.has('st-src'), 'it is a source slot');
  assert.ok(!slots[0]._classes.has('has'), 'empty until an image is picked');
  const label = byClass(slots[0], 'st-srclab');
  assert.equal(label.length, 1, 'slot carries a caption');
  assert.equal(label[0].textContent, 'Reference 2');
}
assert.equal(byClass(panel, 'st-refswap').length, 0, 'no swap control');

// Scale toggle: default Rescale, a click selects Resize (no greying logic)
q('seg-scale').dispatch('click', { target: { closest: () => ({ dataset: { s: 'resize' } }) } });
assert.match(jobbar.innerHTML, /scale: resize/, 'Scale toggle responded');

// ── the guard: Reference 1 required; Reference 2 optional (2026-12-19) ───
q('prompt').value = 'a fox wearing a bright red scarf';
q('genfab').dispatch('click');
await sleep(40);                      // the guards are synchronous; this only lets an unexpected request out
assert.match(jobbar.innerHTML, /working image as Reference 1/, 'no working image -> refused');
assert.equal(generates.length, 0, 'nothing was sent');

const { studioState } = await import('../../frontend/js/modules/studio-state.js');
studioState().set('studio/ref1.png', 'test', { name: 'ref1.png' });
assert.ok(await waitFor(() => byClass(q('cands'), 'st-src').some(e => e._classes.has('has'))),
  'working image set and shown in the source slot');
// No second input bypasses silently: the run goes out single-reference,
// no warning, no input_image2 on the wire.
q('genfab').dispatch('click');
assert.ok(await waitFor(() => generates.length >= 1 && /done —/.test(jobbar.innerHTML)),
  'no Reference 2 -> single-reference run, not a refusal');
assert.equal(generates.length, 1);
assert.equal(generates[0].input_image, 'ref1.png');
assert.ok(!('input_image2' in generates[0]), 'no second input sent');
assert.doesNotMatch(jobbar.innerHTML, /Reference 2/, 'no warning about the missing slot');

// Reference 2 upload: the slot's ＋ opens its own picker; the picked file
// lands in the slot (never the working-image store)
assert.equal(studioState().get().path, 'studio/ref1.png');
const slot = () => byClass(q('cands'), 'st-ref2')[0];
byClass(slot(), 'st-src-up')[0].dispatch('click');
const picker = panel.children.find(c => c.tagName === 'INPUT' && c.type === 'file');
assert.ok(picker, 'Reference 2 has its own file picker');
picker.files = [new File([PNG], 'style ref..png', { type: 'image/png' })];
picker.dispatch('change');
assert.ok(slot()._classes.has('has'), 'slot filled');
assert.ok(slot().children.some(c => c.tagName === 'IMG' && String(c.src).startsWith('blob:')), 'slot shows the picked file');
assert.equal(studioState().get().path, 'studio/ref1.png', 'picking Reference 2 never touched the working image');

// ── Generate: what the backend receives ───────────────────────────────────
q('genfab').dispatch('click');
assert.ok(await waitFor(() => generates.length >= 2), 'a generate request went out');
assert.ok(await waitFor(() => /done —/.test(jobbar.innerHTML)), `run finished (job bar: ${jobbar.innerHTML.slice(0, 200)}`);
assert.equal(generates.length, 2, 'one more generate request');
const body = generates[1];
assert.equal(body.workflow, 'klein_9b_v2');
assert.equal(body.prompt, 'a fox wearing a bright red scarf');
assert.equal(body.scale_mode, 'resize');
assert.equal(body.reference, true, 'references ride in Generate mode too');
assert.equal(body.denoise, 1);
assert.deepEqual([body.width, body.height], [1024, 576], 'size preset');
assert.equal(body.input_image, 'ref1.png', 'reference 1 = the working image');
assert.equal(body.parent_image, 'studio/ref1.png');
assert.equal(body.input_image2, 'ee_ref2_style_ref.png', 'reference 2 = the slot file, prefixed + cleaned');
assert.deepEqual(uploads.map(u => u.name), ['ref1.png', 'ee_ref2_style_ref.png'], 'two separate ComfyUI inputs');
assert.ok(uploads.every(u => u.overwrite === 'true'), 'overwrite sent, as for the working image');

// the next run reuses both prepared inputs (no re-upload)
q('genfab').dispatch('click');
assert.ok(await waitFor(() => generates.length >= 3 && /done —/.test(jobbar.innerHTML)), 'second two-reference run finished');
assert.equal(uploads.length, 2, 'prepared inputs cached per image');
assert.equal(generates[2].input_image2, 'ee_ref2_style_ref.png');

// ── blur-and-fire (2026-12-19): prompt focused, ONE press on Generate
// fires exactly once — pointerdown blurs + captures, pointerup fires,
// the trailing click is suppressed (no double run).
{
  let blurred = false;
  q('prompt').blur = () => { blurred = true; document.activeElement = null; };
  document.activeElement = q('prompt');
  q('runbtn').dispatch('pointerdown', { pointerId: 7, clientX: 10, clientY: 10 });
  assert.equal(blurred, true, 'pointerdown blurred the prompt itself');
  q('runbtn').dispatch('pointerup', { pointerId: 7, clientX: 10, clientY: 10 });
  q('runbtn').dispatch('click');   // trailing click: must be suppressed
  assert.ok(await waitFor(() => generates.length >= 4 && /done —/.test(jobbar.innerHTML)),
    'one press, one run');
  await sleep(40);
  assert.equal(generates.length, 4, 'trailing click did not double-fire');
  // Drag off the button before release: no fire, click still suppressed.
  document.activeElement = q('prompt');
  q('runbtn').dispatch('pointerdown', { pointerId: 8, clientX: 10, clientY: 10 });
  q('runbtn').dispatch('pointerup', { pointerId: 8, clientX: 5000, clientY: 10 });
  q('runbtn').dispatch('click');
  await sleep(40);
  assert.equal(generates.length, 4, 'drag-off release never fires');
  document.activeElement = null;
}

// clearing Reference 2 returns to the silent single-reference bypass
byClass(slot(), 'st-src-x')[0].dispatch('click');
assert.ok(!slot()._classes.has('has'));
q('genfab').dispatch('click');
assert.ok(await waitFor(() => generates.length >= 5 && /done —/.test(jobbar.innerHTML)),
  'cleared Reference 2 -> single-reference run again');
assert.ok(!('input_image2' in generates[4]), 'no second input after clearing');
assert.doesNotMatch(jobbar.innerHTML, /needs Reference 2/);

// ── back on 9B: both controls disappear again ─────────────────────────────
clickModel('9b');
assert.equal(q('scalerow').hidden, true);
assert.equal(byClass(q('cands'), 'st-ref2').length, 0);

assert.deepEqual(reported.filter(e => /modules\/studio\.js/.test(e)), [], 'no studio.js error during the run');
console.log('PASS studio-caps (Studio mounts; capability controls follow the composed workflow; '
  + 'guard + optional-Reference-2 requests)');
