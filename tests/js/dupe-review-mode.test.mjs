// Retired 2026-12-12: review mode was consolidated into the Grid/Rows
// surface (dupe-grid.test.mjs) in the Dupe interface redesign.
// This file remains only because the snapshot push route cannot delete
// files; it is safe to remove outright.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

test('review mode surface is retired', () => {
  const src = readFileSync(new URL('../../frontend/js/modules/dupe.js', import.meta.url), 'utf8');
  assert.ok(!src.includes('REVIEW_KEYMAP'), 'REVIEW_KEYMAP should be gone');
});
