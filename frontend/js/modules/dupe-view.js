// Pure zoom view-filter logic (2026-10-08j, re-scoped) — no DOM, node-tested.
//
// The zoom viewer's mode (all | accepted | rejected) selects which family
// members the cycle traverses, from the members' verdicts:
//   accepted = kept or melded;  rejected = rejected;  all = everything
// Filtering only changes the visited set — never verdicts or layout.
// No new verdict states are invented; undeclared members appear only in All.

// ── TWIN-CLEARING LOOP (2026-10-08m) ─────────────────────────────────
// Pure helpers for the twin-clearing zoom loop: similarity ordering,
// twin detection from family edges, and next-unhandled advance.
// No DOM — node-tested in tests/js/dupe-twin.test.mjs.
//
// Verified data facts (external review, hashes confirmed): members carry
// dhash/phash (16-hex strings) + size through _member_view; family edges
// have keys a, b, tier (exact, pixel-identical, near-identical, related,
// regional) plus graded distance/color_distance fields. A missing edge
// means the pair never met a threshold — it is NOT 'far', and no twin is
// ever invented for it.

// Hamming distance at or below this makes a pair a 'near' twin (tunable).
export const TWIN_NEAR = 4;

// Popcount(XOR) of two equal-length hex strings; Infinity when either is
// missing or the lengths disagree (never guessed).
export function dhashHamming(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' ||
      !a.length || a.length !== b.length) return Infinity;
  let x;
  try { x = BigInt('0x' + a) ^ BigInt('0x' + b); } catch (_) { return Infinity; }
  let n = 0;
  while (x) { x &= x - 1n; n++; }
  return n;
}

// Greedy nearest-neighbor chain on dhash Hamming distance: start at the
// first hashed member, repeatedly append its nearest remaining neighbor
// (first-index wins ties). Members without a usable dhash keep their
// original relative order, appended at the end. Never mutates the input.
export function orderBySimilarity(members) {
  const list = Array.isArray(members) ? members.slice() : [];
  const hashed = list.filter(m => m && typeof m.dhash === 'string' && m.dhash);
  if (hashed.length <= 1) return list;   // original order
  const rest = hashed.slice(1);
  const chain = [hashed[0]];
  while (rest.length) {
    const cur = chain[chain.length - 1];
    let bi = 0, bd = Infinity;
    for (let i = 0; i < rest.length; i++) {
      const d = dhashHamming(cur.dhash, rest[i].dhash);
      if (d < bd) { bd = d; bi = i; }
    }
    chain.push(rest.splice(bi, 1)[0]);
  }
  const bare = list.filter(m => !(m && typeof m.dhash === 'string' && m.dhash));
  return [...chain, ...bare];
}

// Twin map: member path -> {twin, kind, dist}. kind='exact' when the edge
// tier is exact/pixel-identical OR both hashes and the size agree;
// kind='near' when the (graded-or-computed) distance is <= TWIN_NEAR.
// The best edge wins: exact beats near, then smaller distance. Edge ends
// may be member paths or member indexes (both appear in real indexes).
export function twinInfo(members, edges) {
  const list = Array.isArray(members) ? members : [];
  const byPath = new Map(list.map(m => [m.path, m]));
  const resolve = v =>
    typeof v === 'number' ? (list[v] ? list[v].path : null)
      : (typeof v === 'string' && byPath.has(v) ? v : null);
  const rank = { exact: 0, near: 1 };
  const best = new Map();
  const consider = (path, twinPath, kind, dist) => {
    if (!path || !twinPath || path === twinPath) return;
    const prev = best.get(path);
    if (!prev || rank[kind] < rank[prev.kind] ||
        (rank[kind] === rank[prev.kind] && dist < prev.dist))
      best.set(path, { twin: twinPath, kind, dist });
  };
  // near twins come from the raw hashes themselves: any pair with
  // Hamming <= TWIN_NEAR; identical-hash pairs (same size + both hashes)
  // are exact even with no edge recorded. Edges then upgrade pairs to
  // exact by tier and may carry a graded distance.
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      const mi = list[i], mj = list[j];
      if (mi.size !== undefined && mi.size === mj.size &&
          !!mi.dhash && mi.dhash === mj.dhash &&
          !!mi.phash && mi.phash === mj.phash) {
        consider(mi.path, mj.path, 'exact', 0);
        consider(mj.path, mi.path, 'exact', 0);
        continue;
      }
      const d = dhashHamming(mi.dhash, mj.dhash);
      if (d <= TWIN_NEAR) {
        consider(mi.path, mj.path, 'near', d);
        consider(mj.path, mi.path, 'near', d);
      }
    }
  }
  for (const e of Array.isArray(edges) ? edges : []) {
    if (!e) continue;
    const pa = resolve(e.a), pb = resolve(e.b);
    const ma = byPath.get(pa), mb = byPath.get(pb);
    if (!ma || !mb) continue;
    const dist = typeof e.distance === 'number' && isFinite(e.distance)
      ? e.distance : dhashHamming(ma.dhash, mb.dhash);
    const exact = e.tier === 'exact' || e.tier === 'pixel-identical' ||
      (ma.size !== undefined && ma.size === mb.size &&
       !!ma.dhash && ma.dhash === mb.dhash && !!ma.phash && ma.phash === mb.phash);
    if (exact) {
      consider(pa, pb, 'exact', dist); consider(pb, pa, 'exact', dist);
    } else if (dist <= TWIN_NEAR) {
      consider(pa, pb, 'near', dist); consider(pb, pa, 'near', dist);
    }
  }
  return best;
}

// Index of the next member (searching forward from fromIdx, wrapping)
// with no verdict; -1 when every member is handled.
export function nextUnhandled(members, verdicts, fromIdx = -1) {
  const list = Array.isArray(members) ? members : [];
  const v = verdicts || {};
  const n = list.length;
  for (let s = 1; s <= n; s++) {
    const i = (((fromIdx + s) % n) + n) % n;
    if (!v[list[i].path]) return i;
  }
  return -1;
}

const ACCEPTED = new Set(["kept", "melded"]);

export function zoomModeMatches(mode, verdict) {
  if (mode === "all") return true;
  if (mode === "accepted") return ACCEPTED.has(verdict);
  if (mode === "rejected") return verdict === "rejected";
  return false;
}

// members: [{path,...}], verdicts: path -> verdict string | null
export function zoomMembers(members, verdicts, mode = "all") {
  return (members || []).filter(m =>
    zoomModeMatches(mode, (verdicts || {})[m.path] || null));
}

// Dupe list cache decision (2026-10-08n): pure cache-key logic so the
// client-side families-list cache is unit-testable. 'reuse' only when a
// cached key exists, the server key is known, and nothing dirtyied the
// cache since (a commit). Anything unknown refetches — fail open.
export function listCacheDecision(cachedKey, freshKey, dirty) {
  if (dirty) return "refetch";
  if (!cachedKey || !freshKey) return "refetch";
  return cachedKey === freshKey ? "reuse" : "refetch";
}

// Straggler import batch (2026-10-09g): pure listing-query logic for the
// 'Stragglers' pill and the provenance chip strings on a card. No DOM —
// node-tested in tests/js/dupe-straggler.test.mjs.

// filter -> {state, source} query params. The straggler pill browses the
// provenance-marked import batch over BOTH states; every other filter is
// the plain state query with no source narrowing. opts (2026-12-11):
// tier = strongest-tier category filter, judgeable = mass-view scope
// (unresolved, non-proposal only). Keys appear only when set, so plain
// calls keep their historical shape.
export function listQuery(filter, opts = {}) {
  let q;
  if (filter === "straggler") q = { state: "all", source: "straggler" };
  else if (filter === "folder") q = { state: "unresolved", source: "cluster-engine-v2" };
  else if (filter === "proposals") q = { state: "unresolved", source: "", proposals: 1 };
  else q = { state: filter, source: "" };
  if (opts.tier) q.tier = opts.tier;
  if (opts.judgeable) q.judgeable = 1;
  return q;
}

// Tier filter chips (2026-12-11): STRONGEST tier partitions the queue
// (exact > near-identical > regional > style; pixel-identical folds
// into exact) — each family in exactly one category, so "Style" is
// the pile where style is the best evidence they belong together.
export const TIER_CHIPS = [
  { tier: "", label: "All tiers" },
  { tier: "exact", label: "Exact" },
  { tier: "near-identical", label: "Near-identical" },
  { tier: "regional", label: "Regional" },
  { tier: "style", label: "Style" },
];

export function tierChipLabel(chip, tierCounts) {
  if (!tierCounts) return chip.label;
  const n = chip.tier
    ? (tierCounts[chip.tier] || 0)
    : Object.values(tierCounts).reduce((a, b) => a + b, 0);
  return `${chip.label} (${n})`;
}

// List-cache key (2026-12-11): the cached listing payload is scoped by
// pill filter AND tier filter AND mass-view judgeable scope — keying
// by filter alone would cross-contaminate payloads between scopes.
export function listCacheKey(filter, tier, judgeable) {
  return `${filter}|${tier || ""}|${judgeable ? 1 : 0}`;
}

// Honest pill badges (2026-12-10): every count comes from the filter whose
// payload is loaded. data.counts narrows with the source filter (straggler
// / folder scans); data.total narrows with source or proposals. A pill
// outside the loaded scope renders its bare label — a number borrowed from
// another filter's data is a lie.
export function pillLabels(filter, data) {
  const q = listQuery(filter);
  const counts = (data && data.counts) || {};
  const total = data && data.total;
  const sourceScoped = !!q.source;
  const globalTotal = !sourceScoped && filter !== "proposals";
  return {
    unresolved: sourceScoped ? "Unresolved" : `Unresolved (${counts.unresolved})`,
    committed: sourceScoped ? "Committed" : `Committed (${counts.resolved})`,
    all: globalTotal ? `All (${total})` : "All",
    straggler: filter === "straggler" ? `Stragglers (${total})` : "Stragglers",
    proposals: filter === "proposals" ? `Proposals (${total})` : "Proposals",
  };
}

// Family row -> extra chip HTML for import-batch provenance. Reference
// only: a library counterpart is never a member and gets no thumb.
export function stragglerChips(f) {
  if (f && f.source === "cluster-engine-v2")
    return `<span class="ghost-chip" title="found by an in-gallery incremental folder scan, not the original index">folder scan</span>`;
  if (!f || f.source !== "straggler-scan") return "";
  let out = `<span class="ghost-chip straggler" title="import batch — found by the straggler scan, not the original index">straggler</span>`;
  const n = f.library_matches || 0;
  if (n > 0) out += `<span class="ghost-chip lib" title="a Library copy of this image exists (reference only, not a member)">✓ in Library ×${n}</span>`;
  return out;
}

// Scan progress line text from /scan-stragglers/status — null when idle.
export function stragglerProgressText(s) {
  if (!s || !s.running) return null;
  const p = s.progress;
  if (!p) return "straggler scan: starting…";
  return `straggler scan: ${p.phase} ${p.done}/${p.total}`;
}

// ── INC.3: membership proposals + Dates view (2026-10-22) ───────────────
// Pure, DOM-free, node-tested (tests/js/dupe-proposal.test.mjs).

const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// Card chip for a v2 membership proposal ('' for every other family).
export function proposalChip(f) {
  const pm = f && f.proposed_merge;
  if (!pm || !pm.family_id) return '';
  return `<span class="ghost-chip proposal" title="a near-duplicate of a member of an ` +
    `established family — rule on it in the detail view">` +
    `proposed merge → ${esc(pm.family_id)}</span>`;
}

// Verdict vocabulary for a proposal, in the existing controls' own words:
// melded = merge into the proposed family · kept = stays its own family ·
// rejected = the new file is a discard (no merge).
export const PROPOSAL_HINT =
  'Meld = merge into the family · Keep = stays separate · Reject = discard the new file';

// Click-label vocabulary (2026-12-10): one set of words for the verdict
// buttons across spread/zoom/sift/review. Label-only — the stored verdict
// keys and API payloads stay kept/rejected/melded/deferred.
export const VERDICT_CLICK_LABELS = {
  keep: 'Keep', reject: 'Reject', unkeep: 'Un-keep', unreject: 'Un-reject',
};

// Move option label for the accept flow (2026-12-09): checkbox on the
// proposal panel; when checked the verdict POST carries move_into_family
// and the server moves the staging file into the family folder.
export const PROPOSAL_MOVE_LABEL = 'move file into family folder';

// Post-verdict proposal feedback line (2026-12-09): pure text from the
// verdict response's `proposal` block — success vs failure are visibly
// distinct, and the merge line says exactly what happened to the file.
export function proposalResultText(p) {
  if (!p) return null;
  if (!p.success)
    return `proposal apply failed: ${p.error || 'unknown error'}`;
  if (p.action === 'merge') {
    const mv = (p.moved || []).length;
    return `Merged into ${p.merged_family} — ${p.member_count} members · ` +
      (mv ? `proposal file moved (${mv})` : 'proposal file left in staging');
  }
  if (p.action === 'separate')
    return `Separated into ${p.family} — now its own family ` +
      `(${p.member_count} members)`;
  return null;
}

// Side-by-side strip: the new file(s) next to the matched member of the
// established family. `pm` is the detail payload's proposed_merge (with the
// server-built `matched` member view); `members` the family's own members.
export function proposalPanelHtml(pm, members) {
  if (!pm || !pm.family_id) return '';
  const mine = (Array.isArray(members) ? members : [])[0];
  const fig = (m, cap) => m && m.thumb
    ? `<figure><img src="${esc(m.thumb)}" alt="${esc(cap)}">` +
      `<figcaption>${esc(cap)}</figcaption></figure>`
    : `<figure><div class="ph">no preview</div><figcaption>${esc(cap)}</figcaption></figure>`;
  const extra = (members || []).length > 1 ? ` (+${members.length - 1} more)` : '';
  const d = typeof pm.distance === 'number' ? ` · distance ${pm.distance}` : '';
  return `<div class="ss-proposal-head">Proposed merge into ` +
    `<b>${esc(pm.family_id)}</b>${esc(d)}</div>` +
    `<div class="ss-proposal-pair">` +
    fig(mine, `new: ${(mine && mine.name) || ''}${extra}`) +
    fig(pm.matched, `in family: ${(pm.matched && pm.matched.name) || pm.matched_member || ''}`) +
    `</div><div class="ss-proposal-hint">${esc(PROPOSAL_HINT)}</div>` +
    `<label class="ss-proposal-move">` +
    `<input type="checkbox" id="ss-move-into-family"> ` +
    `${esc(PROPOSAL_MOVE_LABEL)}</label>`;
}

// ── FACECYCLE SEND (2026-12-09 stopgap ahead of step 3) ── pure state
// derivation for the per-family "→ FaceCycle" button. Accepted members
// (kept + melded draft verdicts) get the FaceCycle work tag so the family
// stays together when FaceCycle handles it later; unruled/rejected members
// are left behind.
export const FACECYCLE_TAG = 'FaceCycle';

export function acceptedMemberPaths(members, verdicts) {
  return (members || [])
    .filter(m => verdicts[m?.path] === 'kept' || verdicts[m?.path] === 'melded')
    .map(m => m.path);
}

// Button state from the current accepted set + a Set/array of already-
// tagged member paths. All accepted tagged → applied (toggle removes);
// none/no accepted → selection fallback (or disabled when neither exists).
export function facecycleButtonState(members, verdicts, taggedPaths, selection) {
  const tagged = new Set(taggedPaths || []);
  const acc = acceptedMemberPaths(members, verdicts);
  if (!acc.length) {
    // selection fallback (2026-12-09): no accepted verdicts — the current
    // multi-select becomes a valid send source instead of a dead button.
    const sel = (selection || []).filter(p => typeof p === 'string' && p);
    if (!sel.length)
      return { label: '→ FaceCycle', applied: false, disabled: true, accepted: 0 };
    const sn = sel.filter(p => tagged.has(p)).length;
    if (sn === sel.length)
      return { label: `✓ Sent to FaceCycle (sel:${sel.length})`, applied: true,
               disabled: false, accepted: 0, selected: sel.length };
    return { label: `→ FaceCycle (sel:${sel.length})`, applied: false, disabled: false,
             accepted: 0, selected: sel.length, tagged: sn };
  }
  const n = acc.filter(p => tagged.has(p)).length;
  if (n === acc.length)
    return { label: '✓ Sent to FaceCycle', applied: true, disabled: false, accepted: acc.length };
  return { label: `→ FaceCycle (${n}/${acc.length})`, applied: false, disabled: false,
           accepted: acc.length, tagged: n };
}

// Committed-view tag summary (2026-12-10): the send button hides on
// commit — the committed screen still reports FaceCycle tag state as
// read-only chrome. Accepted (kept/melded) members are the primary set;
// with no accepted verdicts, tagged selections still count (the meld
// multi-select was a valid send source).
export function facecycleTagSummary(members, verdicts, taggedPaths) {
  const tagged = new Set(taggedPaths || []);
  const acc = acceptedMemberPaths(members, verdicts);
  const n = acc.filter(p => tagged.has(p)).length;
  if (!acc.length) {
    const nAll = (members || []).filter(m => m && tagged.has(m.path)).length;
    return { accepted: 0, tagged: nAll, allTagged: false,
             label: nAll ? `${nAll} tagged` : "untagged" };
  }
  return {
    accepted: acc.length,
    tagged: n,
    allTagged: n === acc.length,
    label: n ? `${n}/${acc.length} tagged` : "untagged",
  };
}

// Dates view: representative time of a family = MEDIAN member mtime (epoch
// seconds) over the members the listing carries; null when none has one.
// ── MELD-SAVE COMMIT DETECTION (2026-12-10) ─────────────────────────
// A saved meld is final only when it fully resolved the family. In the
// send-and-go flow the meld context is a FaceCycle work session — the
// family can still carry rejects/unhandled members, so a real commit
// (rejects → Pending) is still owed. Detection: the server family state.
// 'resolved' ⇒ the meld (or a prior commit) settled everything; anything
// else ⇒ the uncommitted working view must stay so Commit & next fires.
export function meldSaveCommitOwed(f) {
  if (!f) return false;
  if (f.state === 'resolved') return false;
  const vs = f.verdicts || {};
  const members = f.members || [];
  return members.length === 0 || members.some(m => {
    const v = vs[m.path];
    return !v || v === 'rejected';
  });
}

export function familyMtime(f) {
  const ts = ((f && f.members) || []).map(m => m && m.mtime)
    .filter(t => typeof t === 'number' && isFinite(t) && t > 0).sort((a, b) => a - b);
  if (!ts.length) return null;
  const mid = Math.floor(ts.length / 2);
  return ts.length % 2 ? ts[mid] : (ts[mid - 1] + ts[mid]) / 2;
}

export function dayKey(epochSec) {
  const d = new Date(epochSec * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

// Group family rows into day buckets: newest day first, newest family first
// inside a day, undated families last. Pure regrouping — never mutates rows,
// never drops one, casts no verdicts.
export function groupByDate(items) {
  const rows = (Array.isArray(items) ? items : []).map(f => ({ f, t: familyMtime(f) }));
  const days = new Map();
  const undated = [];
  for (const r of rows) {
    if (r.t == null) { undated.push(r); continue; }
    const k = dayKey(r.t);
    if (!days.has(k)) days.set(k, []);
    days.get(k).push(r);
  }
  const out = [...days.keys()].sort().reverse().map(k => ({
    day: k, items: days.get(k).sort((a, b) => b.t - a.t).map(r => r.f) }));
  if (undated.length) out.push({ day: null, items: undated.map(r => r.f) });
  return out;
}

// ── Review mode (keyboard-first batch review, 2026-12-09) ──────────────
// Pure helpers for the dupe tab's review mode: keymap, focus stepping,
// and the session progress line. No DOM, no verdict mutation — dupe.js
// owns the state and the actual setVerdict/commitAndNext calls.
export const REVIEW_KEYMAP = [
  ['g', 'keep (marked member advances)'],
  ['b', 'reject (marked member advances)'],
  ['u', 'unmark — or defer if unmarked'],
  ['j/↓', 'next member'],
  ['k/↑', 'previous member'],
  ['Enter/c', 'commit & next family'],
  ['d', 'defer the rest, commit, skip'],
  ['D', 'defer this member'],
  ['q/Q', 'odds — not a duplicate'],
  ['Esc', 'exit review mode'],
];

export const REVIEW_HINT_TEXT = REVIEW_KEYMAP
  .map(([k, v]) => `${k} ${v}`)
  .join(' · ');

// Key → review action. Lowercase single letters; Enter and 'c' both
// commit. Returns null for anything unbound (mode ignores it).
export function reviewAction(key) {
  switch (key) {
    case 'g': case 'G': return 'keep';
    case 'b': case 'B': return 'reject';
    case 'u': case 'U': return 'unmark';
    case 'j': case 'J': case 'ArrowDown': return 'next';
    case 'k': case 'K': case 'ArrowUp': return 'prev';
    case 'Enter': case 'c': case 'C': return 'commit';
    case 'd': return 'defer-skip';
    case 'D': return 'defer-member';
    case 'q': case 'Q': return 'odds-member';   // q case-insensitive (2026-12-10)
    default: return null;
  }
}

// Move the review focus within [0, members.length-1]; never wraps (a
// long stack should stop at its ends, not teleport).
export function reviewStep(members, idx, dir) {
  const n = Array.isArray(members) ? members.length : 0;
  if (!n) return 0;
  return Math.max(0, Math.min(n - 1, (idx || 0) + (dir >= 0 ? 1 : -1)));
}

// After a g/b/u mark, land on the next unhandled member (nearest below
// the marked index, wrapping once; -1 input tolerated → first unhandled).
export function nextReviewFocus(members, verdicts, fromIdx) {
  const n = Array.isArray(members) ? members.length : 0;
  if (!n) return 0;
  const start = fromIdx == null ? -1 : fromIdx;
  for (let s = 1; s <= n; s++) {
    const i = ((start + s) % n + n) % n;
    if (!verdicts[members[i].path]) return i;
  }
  // everything handled → stay put (clamped)
  return Math.max(0, Math.min(n - 1, start));
}

// "12/57 resolved this session" — kept/rejected/melded commits count;
// seen counts distinct families opened this session.
export function reviewProgressText(resolved, seen) {
  return `${resolved}/${seen} resolved this session`;
}
