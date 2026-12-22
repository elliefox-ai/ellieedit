// Studio LoRA library planning (2026-12-22). Pure — no DOM — so node can
// test it. The tray's folder accordion is planned here in ONE place so the
// header count, the sub-folder chips, and the rendered list can never
// disagree: previously the header counted root+search, the list then
// applied a possibly-stale sub-folder chip on top, and a search could
// read "_Flux2Klein, 1 loras" over "no LoRAs match" (Alexander,
// 2026-12-22). Model-folder filtering itself is deliberate and kept —
// search narrows WITHIN the focused folder, never across models.
//
// Names arrive ComfyUI-style, backslash-joined at any depth
// (_Flux2Klein\Style\Deep\file.safetensors); every helper normalizes
// separators first. Nesting deeper than root/sub groups under its first
// sub-folder chip, and the row's directory line carries the rest of the
// path (sub/deep) so same-named files stay distinguishable.
export const LORA_PAGE = 60;          // tray rows per folder before show-more
export const LORA_OVERLAY_PAGE = 100; // inspector rows per folder ditto

const partsOf = n => String(n).replace(/\\/g, '/').split('/').filter(Boolean);

export function loraRootOf(n) {
  const p = partsOf(n);
  return p.length > 1 ? p[0] : '(root)';
}
export function loraSubOf(n) {
  const p = partsOf(n);
  return p.length > 2 ? p[1] : null;
}
// Everything between root and filename: "Style/Deep" for a nested file,
// "Style" for root/sub/file, "" at root or root/file level.
export function loraDirPart(n) {
  return partsOf(n).slice(1, -1).join('/');
}
export function loraBaseName(n) {
  return partsOf(n).pop().replace(/\.safetensors$/i, '');
}
// Search matches the whole normalized path, so a nested file is findable
// by any segment — folder names included — whatever separator was typed.
export function loraMatchesQuery(n, q) {
  const query = String(q || '').trim().toLowerCase().replace(/\\/g, '/');
  if (!query) return true;
  return String(n).replace(/\\/g, '/').toLowerCase().includes(query);
}

// One page of a list: visible rows, how many remain hidden, and the
// shown-count a show-more click should move to. Shown never drops below
// one page and never exceeds the list.
export function pageLoraList(list, shown, page = LORA_PAGE) {
  const cap = Math.max(page, Math.floor(Number(shown)) || page);
  const visible = list.slice(0, cap);
  return {
    visible,
    hidden: list.length - visible.length,
    nextShown: Math.min(list.length, cap + page),
  };
}

// Short badge label for a cached audit class (2026-12-22). Unknown
// classes get no badge — the tray never guesses an architecture.
export const LORA_CLASS_LABELS = {
  'klein-4b': '4B', 'klein-9b': '9B', flux1: 'Flux1',
  'flux2-dev': 'Flux2', sdxl: 'SDXL', sd15: 'SD1.5',
  ambiguous: '?',
};
export function loraClassLabel(cls) {
  return LORA_CLASS_LABELS[cls] || null;
}

// Plan one folder section of the tray.
//   all   — every LoRA name from /config
//   root  — the focused model folder (filtering by model is intended)
//   q     — search text, applied within the folder
//   sub   — selected sub-folder chip, possibly stale
//   shown — rows currently revealed (show-more state)
//   opts  — { classes: {name: auditClass}, classFilter } (optional;
//           classes come from the audit cache via /config, never from
//           reading files at load). A stale class filter drops the
//           same way a stale sub chip does.
// A sub chip that no longer exists among the search results is dropped
// (effective sub = null) instead of silently zeroing the list; a live
// sub narrows the list AND the header count together ("3 of 156 loras").
export function planLoraFolder(all, root, q, sub, shown, opts = {}) {
  const classes = opts.classes || {};
  const inRoot = all.filter(n => loraRootOf(n) === root && loraMatchesQuery(n, q));
  const classCounts = new Map();
  for (const n of inRoot) {
    const c = classes[n];
    if (c) classCounts.set(c, (classCounts.get(c) || 0) + 1);
  }
  const classList = [...classCounts]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([name, count]) => ({ name, count }));
  const effectiveClass = opts.classFilter && classCounts.has(opts.classFilter)
    ? opts.classFilter : null;
  const inFolder = effectiveClass
    ? inRoot.filter(n => classes[n] === effectiveClass)
    : inRoot;
  const counts = new Map();
  for (const n of inFolder) {
    const s = loraSubOf(n);
    if (s) counts.set(s, (counts.get(s) || 0) + 1);
  }
  const subs = [...counts].sort((a, b) => a[0].localeCompare(b[0]))
    .map(([name, count]) => ({ name, count }));
  const effectiveSub = sub && counts.has(sub) ? sub : null;
  const list = effectiveSub
    ? inFolder.filter(n => loraSubOf(n) === effectiveSub)
    : inFolder;
  const { visible, hidden, nextShown } = pageLoraList(list, shown);
  return {
    inFolder,
    subs,
    sub: effectiveSub,
    classes: classList,
    classFilter: effectiveClass,
    list,
    visible,
    hidden,
    nextShown,
    headerLabel: list.length === inRoot.length
      ? `${list.length} loras`
      : `${list.length} of ${inRoot.length} loras`,
  };
}
