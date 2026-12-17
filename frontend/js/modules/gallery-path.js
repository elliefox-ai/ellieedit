// Pure breadcrumb-path helpers for Gallery folder navigation (2026-10-09e).
// Kept framework-free so tests/js can exercise them in plain node.
// `dir` is a gallery-root-relative POSIX path ('' = root, 'a', 'a/b', …).

export function segmentsOf(dir) {
  return (dir || '').split('/').filter(Boolean);
}

// crumbsFor('a/b') -> [{name:'/', dir:''}, {name:'a', dir:'a'}, {name:'b', dir:'a/b'}]
export function crumbsFor(dir) {
  const crumbs = [{ name: '/', dir: '' }];
  let acc = '';
  for (const seg of segmentsOf(dir)) {
    acc = acc ? `${acc}/${seg}` : seg;
    crumbs.push({ name: seg, dir: acc });
  }
  return crumbs;
}

export function parentOf(dir) {
  const segs = segmentsOf(dir);
  segs.pop();
  return segs.join('/');
}

export function joinDir(dir, name) {
  return dir ? `${dir}/${name}` : name;
}

// True when the folder should be visible in listings. ellieedit_tmp/ holds
// repaint intermediates — never gallery content.
export function isBrowsableDir(name) {
  return !!name && !name.startsWith('.') && name !== 'ellieedit_tmp';
}

// New-folder name validation (2026-12-17), mirrored server-side in
// POST /api/gallery/mkdir: ONE path segment — no separators, no
// traversal, no leading dot (dot-dirs are hidden from listings, so
// creating one would make an invisible folder), no reserved tmp dir.
// Returns {ok:true, name} (trimmed) or {ok:false, error}.
export function validateFolderName(raw) {
  const name = String(raw ?? '').trim();
  if (!name) return { ok: false, error: 'Folder name is empty' };
  if (name.length > 255) return { ok: false, error: 'Folder name is too long (255 max)' };
  if (/[/\\]/.test(name)) return { ok: false, error: 'Folder name cannot contain / or \\' };
  if (name === '.' || name === '..') return { ok: false, error: 'Folder name cannot be . or ..' };
  if (name.startsWith('.')) return { ok: false, error: 'Folder names cannot start with a dot (hidden from listings)' };
  if (name === 'ellieedit_tmp') return { ok: false, error: 'ellieedit_tmp is reserved' };
  if (/[\u0000-\u001f\u007f]/.test(name)) return { ok: false, error: 'Folder name contains control characters' };
  return { ok: true, name };
}
