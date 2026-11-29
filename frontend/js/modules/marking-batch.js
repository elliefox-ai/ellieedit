// Pure marking-batch planner for Gallery delete-marking mode (2026-10-08i).
// Marking taps stay local (visual only); on "Done marking" the net desired
// state per touched path is diffed against the live manifest set into ONE
// batched write. Pure so it can be unit-tested in node without a DOM.

// marks: iterable of [path, desiredOn] (e.g. a Map). pendingSet: Set of
// paths currently on the server manifest. Returns {toAdd, toRemove}.
export function planMarkBatch(pendingSet, marks) {
  const toAdd = [];
  const toRemove = [];
  for (const [path, on] of marks) {
    const cur = pendingSet.has(path);
    if (on && !cur) toAdd.push(path);
    else if (!on && cur) toRemove.push(path);
  }
  return { toAdd, toRemove };
}

// Toggle helper for the local visual state: returns the new on-value so the
// cell class flip and the touched-map update share one source of truth.
export function toggleMark(currentOn) {
  return !currentOn;
}

// Shift-click range for delete-marking mode (2026-11-29): the contiguous
// slice of the currently visible grid order between anchor and target,
// inclusive, in visible order. visibleKeys are the grid's image-cell keys
// as the user sees them — folder cards carry no key, so they never enter
// a range, and server-side filtering only ever changes which cells exist.
// Returns [] when either end is absent, so the caller falls back to a
// plain click (no anchor, or anchor no longer visible).
export function markRangeKeys(visibleKeys, anchorKey, targetKey) {
  const a = visibleKeys.indexOf(anchorKey);
  const b = visibleKeys.indexOf(targetKey);
  if (a < 0 || b < 0) return [];
  const [lo, hi] = [Math.min(a, b), Math.max(a, b)];
  return visibleKeys.slice(lo, hi + 1);
}
