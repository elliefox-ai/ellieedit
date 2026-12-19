// Save-workflow action (2026-12-19): one helper for every viewer
// surface (Gallery / Library / Studio). The server verifies the
// embedded Comfy workflow parses and stores image+JSON in the vault;
// absent/invalid is reported honestly, never a silent no-op.

export async function saveWorkflow(ref, report) {
  if (!ref || !ref.path) {
    if (report) report('No image open to save a workflow from.', true);
    return null;
  }
  try {
    const r = await fetch('/api/workflow-vault/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ref),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
    if (report) {
      report(j.deduped
        ? `Workflow already in the vault: ${j.entry.name}`
        : `🧩 Workflow saved to the Workflow tab: ${j.entry.name} (${j.entry.node_count} nodes)`);
    }
    window.dispatchEvent(new CustomEvent('ellieedit:workflow-vault-changed'));
    return j.entry;
  } catch (err) {
    if (report) report(`Save workflow failed: ${err.message}`, true);
    return null;
  }
}

export function workflowSaveButton(getRef, report, className = 'ee-btn') {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = className;
  btn.textContent = '🧩 Save workflow';
  btn.title = 'Save this image + its embedded Comfy workflow to the Workflow tab, before anything happens to it';
  btn.addEventListener('click', () => saveWorkflow(getRef(), report));
  return btn;
}
