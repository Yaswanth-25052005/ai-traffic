/**
 * Violations Management Page Controller
 * Handles filtering, review verification (approve/reject), and evidence inspection.
 */

let violationsList = [];
let pendingStatusUpdate = { id: null, status: null };

document.addEventListener('DOMContentLoaded', () => {
  loadViolations();

  // Filter actions
  const applyBtn = document.getElementById('btn-apply-filters');
  const resetBtn = document.getElementById('btn-reset-filters');

  if (applyBtn) {
    applyBtn.addEventListener('click', () => {
      const type = document.getElementById('filter-type').value;
      const status = document.getElementById('filter-status').value;
      const plate = document.getElementById('filter-plate').value.trim();
      loadViolations({ type, status, plate });
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      document.getElementById('filter-type').value = '';
      document.getElementById('filter-status').value = '';
      document.getElementById('filter-plate').value = '';
      loadViolations();
    });
  }

  // Submit status update button
  const submitStatusBtn = document.getElementById('btn-submit-status-update');
  if (submitStatusBtn) {
    submitStatusBtn.addEventListener('click', executeStatusUpdate);
  }
});

async function loadViolations(filters = {}) {
  const tbody = document.getElementById('violations-table-body');
  if (!tbody) return;

  const params = new URLSearchParams();
  if (filters.type) params.append('violation_type', filters.type);
  if (filters.status) params.append('review_status', filters.status);
  if (filters.plate) params.append('plate_number', filters.plate);

  const queryStr = params.toString();
  const url = queryStr ? `/api/violations?${queryStr}` : '/api/violations';

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to load violations');
    const json = await res.json();
    violationsList = json.data || [];

    const badge = document.getElementById('violations-count-badge');
    if (badge) badge.textContent = `${violationsList.length} Infraction(s)`;

    if (violationsList.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="8" class="empty-state">
            <div class="empty-state-title">No traffic violations found</div>
            <div style="font-size: 12px; color: var(--text-muted);">
              ${queryStr ? 'No violations match your filter criteria.' : 'No traffic violations have been recorded yet.'}
            </div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = violationsList
      .map((v) => {
        const typeBadge = `badge-type-${escapeHtml(v.violation_type)}`;
        const statusBadge = `badge-${escapeHtml(v.review_status)}`;
        const confText = v.confidence !== null && v.confidence !== undefined ? `${(v.confidence * 100).toFixed(1)}%` : '—';
        const formattedType = escapeHtml(v.violation_type || '').replace('_', ' ');
        let hasEvidence = '<span style="color: var(--text-muted); font-size: 11px;">None</span>';
        if (v.evidence_path) {
          const cleanPath = v.evidence_path.replace(/^[/\\]*evidence[/\\]+/, '').replace(/\\/g, '/');
          hasEvidence = `<a href="/evidence/file/${escapeHtml(cleanPath)}" target="_blank" class="badge badge-secondary" style="background: #eff6ff; color: #2563eb; text-decoration: none;">View Proof &rarr;</a>`;
        }

        const isPending = v.review_status === 'pending';
        const actionButtons = `
          <div style="display: flex; gap: 6px; justify-content: flex-end;">
            <button class="btn btn-secondary btn-sm" onclick="viewViolationDetail(${v.id})">Details</button>
            ${isPending ? `
              <button class="btn btn-success btn-sm" onclick="promptStatusUpdate(${v.id}, 'approved')">Approve</button>
              <button class="btn btn-danger btn-sm" onclick="promptStatusUpdate(${v.id}, 'rejected')">Reject</button>
            ` : `
              <button class="btn btn-secondary btn-sm" onclick="promptStatusUpdate(${v.id}, '${v.review_status === 'approved' ? 'rejected' : 'approved'}')">Change</button>
            `}
          </div>
        `;

        const trackSubtitle = v.tracking_id !== null && v.tracking_id !== undefined ? `<div style="font-size: 11px; color: var(--text-muted);">Track #${escapeHtml(v.tracking_id)}</div>` : '';

        return `
          <tr>
            <td><strong>#${escapeHtml(v.id)}</strong></td>
            <td><code style="font-weight: 600;">${escapeHtml(v.plate_number || 'UNKNOWN')}</code>${trackSubtitle}</td>
            <td><span class="badge ${typeBadge}">${formattedType}</span></td>
            <td><span style="font-weight: 600; color: #334155;">${confText}</span></td>
            <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(v.timestamp)}</td>
            <td>${hasEvidence}</td>
            <td><span class="badge ${statusBadge}">${escapeHtml(v.review_status)}</span></td>
            <td style="text-align: right;">${actionButtons}</td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Violations error:', err);
    tbody.innerHTML = `<tr><td colspan="8" class="empty-state" style="color: var(--danger);">Failed to retrieve traffic violations.</td></tr>`;
  }
}

window.viewViolationDetail = function (id) {
  const v = violationsList.find((item) => item.id === id);
  if (!v) return;

  const modalBody = document.getElementById('modal-detail-content');
  const typeBadge = `badge-type-${escapeHtml(v.violation_type)}`;
  const statusBadge = `badge-${escapeHtml(v.review_status)}`;
  const confText = v.confidence !== null && v.confidence !== undefined ? `${(v.confidence * 100).toFixed(1)}%` : '—';
  const cleanType = escapeHtml(v.violation_type || '').replace('_', ' ');

  // Safe evidence image or placeholder
  let evidenceDisplay = '';
  if (v.evidence_path) {
    const safeEvidenceUrl = `/evidence/file/${encodeURIComponent(v.evidence_path.replace(/^evidence\/violations\//, ''))}`;
    evidenceDisplay = `
      <div style="margin-top: 14px; border-top: 1px solid var(--border-color); padding-top: 14px;">
        <label class="form-label">Visual Evidence Snapshot:</label>
        <div style="background: #f1f5f9; border-radius: var(--radius-sm); border: 1px solid var(--border-color); text-align: center; padding: 12px;">
          <img src="${safeEvidenceUrl}" alt="Evidence" style="max-width: 100%; max-height: 220px; border-radius: 4px;" onerror="this.parentElement.innerHTML='<div style=\'color: var(--text-muted); font-size: 12.5px; padding: 20px;\'>Evidence image not available (Metadata registered: ${escapeHtml(v.evidence_path)})</div>';">
        </div>
      </div>
    `;
  } else {
    evidenceDisplay = `
      <div style="margin-top: 14px; border-top: 1px solid var(--border-color); padding-top: 14px;">
        <label class="form-label">Visual Evidence:</label>
        <div style="color: var(--text-muted); font-size: 12.5px; font-style: italic;">No visual evidence attached to this record.</div>
      </div>
    `;
  }

  modalBody.innerHTML = `
    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px; font-size: 13.5px;">
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Infraction ID</span>
        <strong>#${escapeHtml(v.id)}</strong>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Tracking ID</span>
        <strong>${v.tracking_id !== null && v.tracking_id !== undefined ? `#${escapeHtml(v.tracking_id)}` : '—'}</strong>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Plate Number</span>
        <code>${escapeHtml(v.plate_number || 'UNKNOWN')}</code>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Violation Type</span>
        <span class="badge ${typeBadge}">${cleanType}</span>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">AI Confidence</span>
        <strong>${confText}</strong>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Capture Timestamp</span>
        <span>${formatDateTime(v.timestamp)}</span>
      </div>
      <div>
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Review Status</span>
        <span class="badge ${statusBadge}">${escapeHtml(v.review_status)}</span>
      </div>
    </div>

    ${v.notes ? `
      <div style="margin-top: 14px; border-top: 1px solid var(--border-color); padding-top: 14px;">
        <span style="color: var(--text-muted); font-size: 12px; display: block;">Reviewer Notes</span>
        <p style="background: #f8fafc; padding: 8px 12px; border-radius: var(--radius-sm); border: 1px solid var(--border-color); margin-top: 4px;">${escapeHtml(v.notes)}</p>
      </div>
    ` : ''}

    ${evidenceDisplay}
  `;

  openModal('modal-violation-detail');
};

window.promptStatusUpdate = function (id, newStatus) {
  pendingStatusUpdate = { id, status: newStatus };
  const actionWord = newStatus === 'approved' ? 'Approve' : 'Reject';

  document.getElementById('status-confirm-title').textContent = `${actionWord} Violation #${id}`;
  document.getElementById('status-confirm-msg').innerHTML = `Are you sure you want to mark Violation <strong>#${id}</strong> as <strong>${newStatus.toUpperCase()}</strong>?`;
  document.getElementById('status-notes').value = '';

  const submitBtn = document.getElementById('btn-submit-status-update');
  submitBtn.className = newStatus === 'approved' ? 'btn btn-success' : 'btn btn-danger';
  submitBtn.textContent = `Confirm ${actionWord}`;

  openModal('modal-status-confirm');
};

async function executeStatusUpdate() {
  if (!pendingStatusUpdate.id || !pendingStatusUpdate.status) return;

  const notes = document.getElementById('status-notes').value.trim();
  const payload = {
    review_status: pendingStatusUpdate.status,
    notes: notes || null,
  };

  try {
    const res = await fetch(`/api/violations/${pendingStatusUpdate.id}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const json = await res.json();
    if (!res.ok) throw new Error(json.message || 'Status update failed');

    closeModal('modal-status-confirm');
    showToast(`Violation #${pendingStatusUpdate.id} marked as ${pendingStatusUpdate.status}`, 'success');
    pendingStatusUpdate = { id: null, status: null };
    loadViolations();
  } catch (err) {
    console.error('Update status error:', err);
    closeModal('modal-status-confirm');
    showToast(err.message, 'error');
  }
}
