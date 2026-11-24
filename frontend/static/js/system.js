/**
 * System Diagnostics Page Controller
 * Tests and displays health metrics, database status, API latency, and record volume.
 */

document.addEventListener('DOMContentLoaded', () => {
  runDiagnostics();

  const pingBtn = document.getElementById('btn-ping-health');
  if (pingBtn) {
    pingBtn.addEventListener('click', () => {
      pingBtn.disabled = true;
      pingBtn.textContent = 'Testing...';
      runDiagnostics().finally(() => {
        pingBtn.disabled = false;
        pingBtn.innerHTML = `
          <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none">
            <path d="M22 12h-4l-3 9L9 3l-3 9H2"></path>
          </svg> Run Health Diagnostics`;
        showToast('Diagnostics completed', 'success');
      });
    });
  }
});

async function runDiagnostics() {
  const startTime = performance.now();

  try {
    const [healthRes, statsRes] = await Promise.all([
      fetch('/health'),
      fetch('/api/dashboard/stats'),
    ]);

    const latency = Math.round(performance.now() - startTime);
    const latencyEl = document.getElementById('sys-latency');
    if (latencyEl) latencyEl.textContent = `${latency} ms`;

    if (healthRes.ok) {
      const healthData = await healthRes.json();
      const appBadge = document.getElementById('sys-app-badge');
      const dbBadge = document.getElementById('sys-db-badge');
      const dbMsg = document.getElementById('sys-db-msg');
      const envEl = document.getElementById('sys-env');
      const timeEl = document.getElementById('sys-timestamp');

      if (appBadge) {
        appBadge.textContent = healthData.status === 'healthy' ? 'Healthy (200 OK)' : 'Unhealthy';
        appBadge.className = healthData.status === 'healthy' ? 'badge badge-approved' : 'badge badge-rejected';
      }

      if (dbBadge && healthData.database) {
        const dbConnected = healthData.database.status === 'connected';
        dbBadge.textContent = dbConnected ? 'Connected' : 'Error';
        dbBadge.className = dbConnected ? 'badge badge-approved' : 'badge badge-rejected';
        if (dbMsg) dbMsg.textContent = healthData.database.message || 'Connected';
      }

      if (envEl) envEl.textContent = healthData.environment || 'development';
      if (timeEl) timeEl.textContent = formatDateTime(healthData.timestamp);
    }

    if (statsRes.ok) {
      const statsJson = await statsRes.json();
      const stats = statsJson.data || {};

      document.getElementById('sys-count-vehicles').textContent = stats.vehicles_count ?? 0;
      document.getElementById('sys-count-violations').textContent = stats.violations_total ?? 0;
      document.getElementById('sys-count-sensors').textContent = stats.sensor_events_total ?? 0;
      document.getElementById('sys-count-evidence').textContent = stats.evidence_total ?? 0;
    }
  } catch (err) {
    console.error('Diagnostics failure:', err);
    showToast('Failed to complete system diagnostics', 'error');
  }
}
