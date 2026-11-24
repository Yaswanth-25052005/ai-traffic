/**
 * Evidence Page Controller
 * Fetches evidence metadata, verifies physical file existence via safe endpoint,
 * and displays preview or fallback notice.
 */

let evidenceList = [];

document.addEventListener('DOMContentLoaded', () => {
  loadEvidence();

  const refreshBtn = document.getElementById('btn-refresh-evidence');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => {
      loadEvidence();
      showToast('Evidence records refreshed', 'info');
    });
  }
});

async function loadEvidence() {
  const tbody = document.getElementById('evidence-table-body');
  if (!tbody) return;

  try {
    const res = await fetch('/api/evidence');
    if (!res.ok) throw new Error('Failed to load evidence');
    const json = await res.json();
    evidenceList = json.data || [];

    const badge = document.getElementById('evidence-count-badge');
    if (badge) badge.textContent = `${evidenceList.length} File Reference(s)`;

    if (evidenceList.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="6" class="empty-state">
            <div class="empty-state-title">No evidence records registered</div>
            <div style="font-size: 12px; color: var(--text-muted);">
              When automated infractions are recorded in future phases, evidence will appear here.
            </div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = evidenceList
      .map((ev) => {
        const cleanFile = escapeHtml(ev.file_path || '');
        const relPath = cleanFile.replace(/^evidence\/violations\//, '');
        const safeServeUrl = `/evidence/file/${encodeURIComponent(relPath)}`;

        return `
          <tr>
            <td><strong>#${escapeHtml(ev.id)}</strong></td>
            <td>
              ${ev.violation_id ? `<a href="/violations" class="badge badge-primary">Violation #${escapeHtml(ev.violation_id)}</a>` : '<span style="color: var(--text-muted);">None</span>'}
            </td>
            <td><span class="badge badge-secondary">${escapeHtml(ev.media_type || 'image')}</span></td>
            <td><code style="font-size: 12px;">${cleanFile}</code></td>
            <td style="font-size: 12.5px; color: var(--text-muted);">${formatDateTime(ev.captured_at)}</td>
            <td>
              <button class="btn btn-secondary btn-sm" onclick="previewEvidence(${ev.id})">
                Inspect
              </button>
            </td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Evidence error:', err);
    tbody.innerHTML = `<tr><td colspan="6" class="empty-state" style="color: var(--danger);">Failed to load evidence data.</td></tr>`;
  }
}

window.previewEvidence = function (id) {
  const ev = evidenceList.find((item) => item.id === id);
  if (!ev) return;

  const modalBody = document.getElementById('evidence-preview-body');
  const cleanFile = escapeHtml(ev.file_path || '');
  const relPath = cleanFile.replace(/^evidence\/violations\//, '');
  const safeServeUrl = `/evidence/file/${encodeURIComponent(relPath)}`;

  modalBody.innerHTML = `
    <div style="margin-bottom: 16px; text-align: left; background: #f8fafc; padding: 12px 16px; border-radius: var(--radius-sm); border: 1px solid var(--border-color); font-size: 13px;">
      <div><strong>Record ID:</strong> #${escapeHtml(ev.id)}</div>
      <div><strong>Target Path:</strong> <code>${cleanFile}</code></div>
      <div><strong>Captured:</strong> ${formatDateTime(ev.captured_at)}</div>
      ${ev.metadata ? `<div style="margin-top: 6px;"><strong>Metadata:</strong> <pre style="font-size: 11px; margin-top: 2px;">${escapeHtml(ev.metadata)}</pre></div>` : ''}
    </div>

    <div style="background: #f1f5f9; border-radius: var(--radius-md); border: 1px solid var(--border-color); min-height: 180px; display: flex; align-items: center; justify-content: center; padding: 12px;">
      <img src="${safeServeUrl}" alt="Evidence Preview" style="max-width: 100%; max-height: 280px; border-radius: 6px;"
        onerror="this.parentElement.innerHTML='<div style=\'padding: 30px 20px; color: var(--text-muted);\'><div style=\'font-weight: 600; margin-bottom: 4px;\'>Evidence image not available</div><div style=\'font-size: 12px;\'>Only metadata is registered in Phase 2/3. Physical evidence capturing will occur in Phase 4.</div></div>';">
    </div>
  `;

  openModal('modal-evidence-preview');
};
