// FaceCycle work queue (design note step 4) — pure, DOM-free, node-tested.
// The queue lists every image carrying the FaceCycle work tag (backend
// /api/facecycle/queue), grouped by dupe family when the tagged paths belong
// to one. Family grouping is READ-ONLY presentation: one image at a time
// still enters FaceCycle through the existing handoff path.

export const FACECYCLE_TAG = 'FaceCycle';

// Per-root jailed URLs — same routes the dupe/gallery views already use.
export function thumbUrl(item) {
  if (!item || !item.root || !item.path) return null;
  const p = encodeURIComponent(item.path);
  if (item.root === 'dupe') return `/api/dupe/thumb?path=${p}`;
  if (item.root === 'library') return `/api/library/thumb?path=${p}`;
  return `/api/gallery/thumb?path=${p}`;
}

export function fileUrl(item) {
  if (!item || !item.root || !item.path) return null;
  const p = encodeURIComponent(item.path);
  if (item.root === 'dupe') return `/api/dupe/file?path=${p}`;
  if (item.root === 'library') return `/api/library/file?path=${p}`;
  return `/api/gallery/file?path=${p}`;
}

// Queue payload -> render model. Validates shape, keeps the server's ordering
// (newest first, family members visually together), counts every item.
export function groupModel(data) {
  const groups = Array.isArray(data && data.groups) ? data.groups : [];
  const out = [];
  let count = 0;
  for (const g of groups) {
    const items = (Array.isArray(g && g.items) ? g.items : [])
      .filter(it => it && typeof it.path === 'string' && it.path);
    if (!items.length) continue;
    count += items.length;
    out.push({
      family: typeof g.family === 'string' ? g.family : null,
      items,
    });
  }
  return { count: typeof (data && data.count) === 'number' ? data.count : count, groups: out };
}

// Queue click -> the EXISTING multi-image handoff event payload (one image).
// provenance.paths lets Replace-sources know where to write and what to
// retire; family rides along for dupe kind. The queue item IS the candidate;
// the existing picker still picks the base within the flow.
export function handoffDetail(item) {
  if (!item || !item.path) return null;
  return {
    urls: [fileUrl(item)],
    names: [item.name || item.path.split('/').pop()],
    provenance: {
      kind: item.root === 'dupe' ? 'dupe'
        : item.root === 'library' ? 'library' : 'gallery',
      bank: item.bank || null,
      family: item.family || null,
      paths: [item.path],
    },
  };
}

// Group activation (2026-12-10 send-and-go): a WHOLE queue group enters
// FaceCycle together through the same handoff event the single item uses —
// the multi-image payload the gallery planner and the dupe meld handoff
// (dupe.js doMeldHandoff) already produce. Family groups carry
// meld = { family, members } so FaceCycle sets meldCtx (the default diff
// affordances: meld bar with Save back/Cancel + Pre-seed Δ divergence
// mask) exactly like the old survey-meld handoff. Lone items pass
// meld = null — today's single-item activation, unchanged.
export function groupHandoffDetail(group) {
  const items = (group && Array.isArray(group.items) ? group.items : [])
    .filter(it => it && typeof it.path === 'string' && it.path);
  if (!items.length) return null;
  const allDupe = items.every(it => it.root === 'dupe');
  const paths = items.map(it => it.path);
  return {
    urls: items.map(fileUrl),
    names: items.map(it => it.name || it.path.split('/').pop()),
    meld: group.family ? { family: group.family, members: paths } : null,
    provenance: {
      kind: allDupe ? 'dupe' : 'gallery',
      family: group.family || null,
      paths,
    },
  };
}

// Header badge text: bare label when empty (never a lying 0 pill).
export function badgeText(data) {
  const m = groupModel(data);
  return m.count ? `📥 Queue (${m.count})` : '📥 Queue';
}

// Empty-state line (spec wording).
export const EMPTY_TEXT = 'nothing queued — send families from the Dupe review.';

// After a successful replace-sources: report line from the response.
export function clearedMessage(j) {
  if (!j || !(j.queue_cleared > 0)) return null;
  return j.queue_message || `FaceCycle complete — ${j.queue_cleared} queue tag${j.queue_cleared !== 1 ? 's' : ''} cleared.`;
}
