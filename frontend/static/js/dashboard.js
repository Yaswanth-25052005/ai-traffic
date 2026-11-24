/**
 * Dashboard Overview Controller
 * Fetches analytics, populates metric cards, renders local charts, and streams recent activity.
 */

document.addEventListener('DOMContentLoaded', () => {
  loadDashboardData();

  const refreshBtn = document.getElementById('btn-refresh-dashboard');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => {
      refreshBtn.disabled = true;
      refreshBtn.textContent = 'Refreshing...';
      loadDashboardData().finally(() => {
        refreshBtn.disabled = false;
        refreshBtn.innerHTML = `
          <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none">
            <polyline points="23 4 23 10 17 10"></polyline>
            <polyline points="1 20 1 14 7 14"></polyline>
            <path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"></path>
          </svg> Refresh Data`;
        showToast('Dashboard refreshed successfully', 'info');
      });
    });
  }
});

async function loadDashboardData() {
  await Promise.all([
    fetchDashboardStats(),
    fetchRecentViolations(),
    fetchRecentSensors(),
    fetchSystemHealth(),
  ]);
}

async function fetchDashboardStats() {
  try {
    const res = await fetch('/api/dashboard/stats');
    if (!res.ok) throw new Error('Failed to load dashboard metrics');
    const json = await res.json();
    const stats = json.data || {};

    // Update Summary Counters
    document.getElementById('stat-total-vehicles').textContent = stats.vehicles_count ?? 0;
    document.getElementById('stat-total-violations').textContent = stats.violations_total ?? 0;
    document.getElementById('stat-pending-violations').textContent = stats.violations_pending ?? 0;
    document.getElementById('stat-approved-violations').textContent = stats.violations_approved ?? 0;
    document.getElementById('stat-rejected-violations').textContent = stats.violations_rejected ?? 0;

    // Render Violations by Type Bar Chart
    const typeCanvas = document.getElementById('chart-violations-type');
    if (typeCanvas && stats.violations_by_type) {
      const typeLabels = ['Red Light', 'No Helmet', 'Triple Riding', 'Overspeeding'];
      const typeValues = [
        stats.violations_by_type.red_light || 0,
        stats.violations_by_type.no_helmet || 0,
        stats.violations_by_type.triple_riding || 0,
        stats.violations_by_type.overspeeding || 0,
      ];
      SimpleChart.bar(typeCanvas, {
        data: {
          labels: typeLabels,
          values: typeValues,
          color: '#2563eb',
        },
      });
    }

    // Render Review Status Doughnut Chart
    const statusCanvas = document.getElementById('chart-violations-status');
    if (statusCanvas && stats.violations_by_status) {
      SimpleChart.doughnut(statusCanvas, {
        data: {
          labels: ['Pending', 'Approved', 'Rejected'],
          values: [
            stats.violations_by_status.pending || 0,
            stats.violations_by_status.approved || 0,
            stats.violations_by_status.rejected || 0,
          ],
          colors: ['#f59e0b', '#10b981', '#ef4444'],
        },
      });
    }
  } catch (err) {
    console.error('Stats error:', err);
    showToast('Failed to load statistics', 'error');
  }
}

async function fetchRecentViolations() {
  const tbody = document.getElementById('recent-violations-body');
  if (!tbody) return;

  try {
    const res = await fetch('/api/violations?limit=6');
    if (!res.ok) throw new Error('Failed to load violations');
    const json = await res.json();
    const records = json.data || [];

    if (records.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-state">
            <div class="empty-state-title">No violations recorded</div>
            <div style="font-size: 12px; color: var(--text-muted);">Simulated or detected traffic events will appear here.</div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = records
      .map((v) => {
        const typeClass = `badge-type-${escapeHtml(v.violation_type)}`;
        const statusClass = `badge-${escapeHtml(v.review_status)}`;
        const confPercent = v.confidence !== null && v.confidence !== undefined ? `${(v.confidence * 100).toFixed(0)}%` : '—';
        const formattedType = escapeHtml(v.violation_type || '').replace('_', ' ');

        return `
          <tr>
            <td><strong>#${escapeHtml(v.id)}</strong></td>
            <td><code>${escapeHtml(v.plate_number || 'UNKNOWN')}</code></td>
            <td><span class="badge ${typeClass}">${formattedType}</span></td>
            <td>${confPercent}</td>
            <td style="font-size: 12.5px; color: var(--text-muted);">${formatDateTime(v.timestamp)}</td>
            <td><span class="badge ${statusClass}">${escapeHtml(v.review_status)}</span></td>
            <td>
              <a href="/violations" class="btn btn-secondary btn-sm">Inspect</a>
            </td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Recent violations error:', err);
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state" style="color: var(--danger);">Failed to load recent violations.</td></tr>`;
  }
}

async function fetchRecentSensors() {
  const tbody = document.getElementById('recent-sensors-body');
  if (!tbody) return;

  try {
    const res = await fetch('/api/sensors/events?limit=5');
    if (!res.ok) throw new Error('Failed to load sensor events');
    const json = await res.json();
    const events = json.data || [];

    if (events.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="4" class="empty-state">
            <div class="empty-state-title">No sensor events recorded</div>
            <div style="font-size: 12px; color: var(--text-muted);">Incoming IoT telemetry will populate here.</div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = events
      .map((s) => {
        const cleanType = escapeHtml(s.sensor_type || '').replace('_', ' ');
        return `
          <tr>
            <td><code style="font-size: 12px;">${escapeHtml(s.sensor_id || 'system-edge')}</code></td>
            <td><span class="badge badge-secondary">${cleanType}</span></td>
            <td><strong>${escapeHtml(s.event_value || '—')}</strong></td>
            <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(s.received_at)}</td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Sensors error:', err);
    tbody.innerHTML = `<tr><td colspan="4" class="empty-state" style="color: var(--danger);">Failed to load sensor stream.</td></tr>`;
  }
}

async function fetchSystemHealth() {
  try {
    const res = await fetch('/health');
    if (!res.ok) throw new Error('Health check error');
    const data = await res.json();

    const flaskEl = document.getElementById('health-flask-status');
    const dbEl = document.getElementById('health-db-status');
    const timeEl = document.getElementById('health-timestamp');
    const badgeEl = document.getElementById('dashboard-health-badge');

    if (flaskEl) flaskEl.textContent = 'Running (200 OK)';
    if (dbEl && data.database) {
      dbEl.textContent = data.database.status === 'connected' ? 'Connected' : 'Unhealthy';
      dbEl.className = data.database.status === 'connected' ? 'badge badge-approved' : 'badge badge-rejected';
    }
    if (timeEl) timeEl.textContent = formatDateTime(data.timestamp);
    if (badgeEl) {
      badgeEl.textContent = data.status === 'healthy' ? 'Online' : 'Degraded';
      badgeEl.className = data.status === 'healthy' ? 'badge badge-approved' : 'badge badge-rejected';
    }
  } catch (err) {
    console.error('Health error:', err);
  }
}
