// Shared mobile overflow menu (MOBILE-TRIAGE-PLAN 2026-12-17): one
// "⋯ More" button per module header tucks non-core functions into a
// popover matching dupe.js's .ss-more-menu exactly (#1d1d33 fill,
// #4a4a6c border, 250px min-width, 44px stacked .ee-btn items, Esc and
// outside-tap close, ≤8 items). Form-like content belongs in drawers,
// not here.
//
//   const more = createMoreButton({ items: () => [...] | [...], align })
//   items: [{ label, onClick, danger?, note? }]
//
// Returns { el, open, close, refresh } — el is the ⋯ button, hidden by
// default (callers show it in their mobile media query or on demand).

export function createMoreButton({ items = [], align = 'right' } = {}) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'ee-btn ee-more-btn';
  btn.textContent = '⋯ More';
  btn.setAttribute('aria-label', 'More actions');
  btn.setAttribute('aria-expanded', 'false');
  btn.style.cssText = 'min-height:44px;display:none;';

  let menu = null;
  const getItems = () => (typeof items === 'function' ? items() : items);

  function close() {
    if (menu) { menu.remove(); menu = null; }
    btn.setAttribute('aria-expanded', 'false');
    document.removeEventListener('pointerdown', onOutside, true);
    document.removeEventListener('keydown', onKey, true);
  }
  function onOutside(e) { if (menu && !menu.contains(e.target) && e.target !== btn) close(); }
  function onKey(e) { if (e.key === 'Escape') close(); }

  function open() {
    if (menu) return close();
    const list = getItems().slice(0, 8);
    menu = document.createElement('div');
    menu.className = 'ee-more-menu';
    menu.setAttribute('role', 'menu');
    menu.style.cssText = 'position:fixed;' +
      (align === 'left' ? 'left:8px;' : 'right:8px;') +
      'top:52px;z-index:420;background:var(--ee-input, #1d1d33);' +
      'border:1px solid var(--ee-border, #4a4a6c);border-radius:10px;padding:6px;' +
      'display:flex;flex-direction:column;gap:4px;min-width:250px;' +
      'max-width:min(320px, 92vw);box-shadow:0 8px 30px rgba(0,0,0,0.6);';
    for (const it of list) {
      if (it.note) {
        const n = document.createElement('div');
        n.className = 'menu-note';
        n.textContent = it.note;
        n.style.cssText = 'font-size:11px;color:var(--ee-muted, #8a8aaa);padding:4px 8px;';
        menu.appendChild(n);
        continue;
      }
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ee-btn';
      b.textContent = it.label;
      b.setAttribute('role', 'menuitem');
      if (it.danger) b.style.color = 'var(--ee-red, #e87a7a)';
      b.style.cssText += 'min-height:44px;text-align:left;';
      b.addEventListener('click', () => { close(); it.onClick?.(); });
      menu.appendChild(b);
    }
    document.body.appendChild(menu);
    btn.setAttribute('aria-expanded', 'true');
    document.addEventListener('pointerdown', onOutside, true);
    document.addEventListener('keydown', onKey, true);
  }

  btn.addEventListener('click', open);
  return { el: btn, open, close, refresh: () => { if (menu) { close(); open(); } } };
}
