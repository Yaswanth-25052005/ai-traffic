/**
 * Sensor Events Page Controller
 * Displays simulated and live IoT telemetry stream with type filtering and payload inspection.
 */

document.addEventListener('DOMContentLoaded', () => {
  loadSensorEvents();

  const filterSelect = document.getElementById('filter-sensor-type');
  if (filterSelect) {
    filterSelect.addEventListener('change', () => {
      loadSensorEvents(filterSelect.value);
    });
  }

  const refreshBtn = document.getElementById('btn-refresh-sensors');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => {
      loadSensorEvents(filterSelect ? filterSelect.value : '');
      showToast('Sensor telemetry refreshed', 'info');
    });
  }
});

async function loadSensorEvents(sensorType = '') {
  const tbody = document.getElementById('sensors-table-body');
  if (!tbody) return;

  const url = sensorType ? `/api/sensors/events?sensor_type=${encodeURIComponent(sensorType)}` : '/api/sensors/events';

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to load sensor events');
    const json = await res.json();
    const events = json.data || [];

    const countLabel = document.getElementById('sensors-count-label');
    if (countLabel) {
      countLabel.textContent = `Showing ${events.length} telemetry event(s)${sensorType ? ` for ${sensorType}` : ''}`;
    }

    if (events.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-state">
            <div class="empty-state-title">No sensor events recorded</div>
            <div style="font-size: 12px; color: var(--text-muted);">
              ESP32 sensor streams and simulated messages will populate this log in Phase 5.
            </div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = events
      .map((s) => {
        let typeBadgeClass = 'badge-secondary';
        if (s.sensor_type === 'traffic_light') typeBadgeClass = 'badge-pending';
        else if (s.sensor_type === 'ir_vehicle') typeBadgeClass = 'badge-primary';
        else if (s.sensor_type === 'speed_sensor') typeBadgeClass = 'badge-approved';

        const prettyType = escapeHtml(s.sensor_type || '').replace('_', ' ');

        return `
          <tr>
            <td><strong>#${escapeHtml(s.id)}</strong></td>
            <td><code>${escapeHtml(s.sensor_id || 'unassigned')}</code></td>
            <td><span class="badge ${typeBadgeClass}">${prettyType}</span></td>
            <td><strong style="font-size: 13.5px;">${escapeHtml(s.event_value || '—')}</strong></td>
            <td><span class="badge badge-secondary" style="font-size: 11px;">${escapeHtml(s.source || 'simulation')}</span></td>
            <td style="font-size: 12.5px; color: var(--text-muted);">${formatDateTime(s.received_at)}</td>
            <td>
              ${s.raw_payload ? `<code style="font-size: 11px; max-width: 200px; display: inline-block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(s.raw_payload)}</code>` : '<span style="color: var(--text-muted); font-size: 11px;">none</span>'}
            </td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Sensors error:', err);
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state" style="color: var(--danger);">Failed to stream sensor events.</td></tr>`;
  }
}
