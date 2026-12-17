// Shared "finished — what next" completion grammar (2026-12-17).
// Every view's finishing moment uses this one strip: ✓ <what finished>
// + explicit next-action buttons. Replaces ad-hoc toasts and dead-end
// screens (UX workflow audit, structural item).
//
//   showDoneBar({ host, title, actions, dismissMs })
//     host      element to append the strip into (usually the view's
//               empty/idle container)
//     title     what finished — rendered as "✓ <title>"
//     actions   [{ label, primary?, onClick }] — 44px .ee-btn buttons;
//               the strip removes itself when one is clicked
//     dismissMs auto-remove after N ms (0 = stay until an action)
//
// Returns a remove() function.

export function showDoneBar({ host, title, actions = [], dismissMs = 0 }) {
  const bar = document.createElement('div');
  bar.className = 'ee-donebar';
  bar.setAttribute('role', 'status');
  bar.style.cssText = 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;' +
    'background:var(--ee-raised, #1a1a2e);border:1px solid var(--ee-border-strong, #2a2a44);' +
    'border-radius:10px;padding:8px 12px;margin:8px 0;';
  const t = document.createElement('span');
  t.textContent = `✓ ${title}`;
  t.style.cssText = 'font-size:13px;color:var(--ee-text, #e0e0f0);font-weight:600;';
  bar.appendChild(t);
  const rm = () => bar.remove();
  for (const a of actions) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'ee-btn' + (a.primary ? ' primary' : '');
    b.textContent = a.label;
    b.style.cssText = 'min-height:44px;';
    b.addEventListener('click', () => { rm(); a.onClick?.(); });
    bar.appendChild(b);
  }
  host.appendChild(bar);
  if (dismissMs) setTimeout(rm, dismissMs);
  return rm;
}
