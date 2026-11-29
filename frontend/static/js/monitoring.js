/**
 * Live Monitoring & AI Detection Controller
 *
 * Handles:
 * - Real-time AI vehicle detection start/stop lifecycle
 * - Dynamic MJPEG video stream display and standby fallback
 * - Real-time vehicle classification counters (Total, Cars, Motorcycles, Buses, Trucks)
 * - Telemetry metrics (Active Tracks, FPS)
 * - Traffic signal status and edge sensor telemetry streams
 */

let aiPollingInterval = null;
let isAiRunning = false;

document.addEventListener('DOMContentLoaded', () => {
  // Initialize Sensor & Traffic Signal Monitoring
  loadMonitoringData();

  // Initialize ANPR telemetry and recent recognitions
  loadAnprData();

  // Initialize Phase 6 Violation telemetry and recent infractions
  loadViolationData();

  // Initialize Phase 7 IoT & Edge Hardware Telemetry & Actuator Controls
  loadIotData();
  initIotControls();

  // Initialize AI Controls & Event Handlers
  initAiControls();

  // Initial AI status check and start polling
  checkAiStatus();
  aiPollingInterval = setInterval(() => {
    checkAiStatus();
    loadAnprData();
    loadViolationData();
    loadIotData();
  }, 1500);

  // Manual refresh button
  const refreshBtn = document.getElementById('btn-refresh-monitoring');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => {
      refreshBtn.disabled = true;
      refreshBtn.textContent = 'Refreshing...';
      Promise.all([loadMonitoringData(), checkAiStatus(), loadAnprData(), loadViolationData(), loadIotData()]).finally(() => {
        refreshBtn.disabled = false;
        refreshBtn.innerHTML = `
          <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none">
            <polyline points="23 4 23 10 17 10"></polyline>
            <polyline points="1 20 1 14 7 14"></polyline>
            <path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"></path>
          </svg> Refresh Feeds`;
        showToast('Feeds and telemetry refreshed', 'info');
      });
    });
  }
});

/**
 * Configure UI event listeners for the AI detection control bar.
 */
function initAiControls() {
  const sourceTypeSelect = document.getElementById('ai-source-type');
  const videoPathGroup = document.getElementById('ai-video-path-group');
  const webcamIndexGroup = document.getElementById('ai-webcam-index-group');
  const streamUrlGroup = document.getElementById('ai-stream-url-group');
  const btnStart = document.getElementById('btn-start-detection');
  const btnStop = document.getElementById('btn-stop-detection');

  if (sourceTypeSelect) {
    sourceTypeSelect.addEventListener('change', (e) => {
      const val = e.target.value;
      if (val === 'webcam') {
        if (videoPathGroup) videoPathGroup.style.display = 'none';
        if (streamUrlGroup) streamUrlGroup.style.display = 'none';
        if (webcamIndexGroup) webcamIndexGroup.style.display = 'block';
      } else if (val === 'stream') {
        if (videoPathGroup) videoPathGroup.style.display = 'none';
        if (webcamIndexGroup) webcamIndexGroup.style.display = 'none';
        if (streamUrlGroup) streamUrlGroup.style.display = 'block';
      } else {
        if (videoPathGroup) videoPathGroup.style.display = 'block';
        if (webcamIndexGroup) webcamIndexGroup.style.display = 'none';
        if (streamUrlGroup) streamUrlGroup.style.display = 'none';
      }
    });
  }

  if (btnStart) {
    btnStart.addEventListener('click', handleStartDetection);
  }

  if (btnStop) {
    btnStop.addEventListener('click', handleStopDetection);
  }
}

/**
 * Start AI Video Processing Pipeline.
 */
async function handleStartDetection() {
  const btnStart = document.getElementById('btn-start-detection');
  const sourceType = document.getElementById('ai-source-type')?.value || 'sample';
  const videoPath = document.getElementById('ai-video-path')?.value.trim();
  const streamUrl = document.getElementById('ai-stream-url')?.value.trim();
  const webcamIndex = parseInt(document.getElementById('ai-webcam-index')?.value, 10) || 0;
  const confThreshold = parseFloat(document.getElementById('ai-conf-threshold')?.value) || 0.35;
  const countingLine = document.getElementById('ai-counting-line')?.value || 'lower';
  const direction = document.getElementById('ai-direction')?.value || 'both';

  let effectiveVideoPath = null;
  if (sourceType === 'sample') {
    effectiveVideoPath = videoPath || null;
  } else if (sourceType === 'stream') {
    effectiveVideoPath = streamUrl || 'http://192.168.29.89:81/stream';
  }

  if (btnStart) {
    btnStart.disabled = true;
    btnStart.innerHTML = `<span style="display:inline-block; animation: spin 1s infinite linear;">&#9696;</span> Starting...`;
  }

  const payload = {
    source_type: sourceType,
    video_path: effectiveVideoPath,
    webcam_index: webcamIndex,
    conf_threshold: confThreshold,
    counting_line: countingLine,
    direction: direction,
  };

  try {
    const res = await fetch('/api/ai/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.message || 'Failed to start AI detection pipeline.');
    }

    showToast(data.message || 'AI detection pipeline started successfully.', 'success');
    await checkAiStatus();
  } catch (err) {
    console.error('Error starting AI pipeline:', err);
    showToast(err.message, 'error');
  } finally {
    if (btnStart) {
      btnStart.innerHTML = `
        <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="2" fill="currentColor">
          <polygon points="5 3 19 12 5 21 5 3"></polygon>
        </svg> Start AI Detection`;
      btnStart.disabled = isAiRunning;
    }
  }
}

/**
 * Stop AI Video Processing Pipeline.
 */
async function handleStopDetection() {
  const btnStop = document.getElementById('btn-stop-detection');

  if (btnStop) {
    btnStop.disabled = true;
    btnStop.innerHTML = `<span style="display:inline-block; animation: spin 1s infinite linear;">&#9696;</span> Stopping...`;
  }

  try {
    const res = await fetch('/api/ai/stop', { method: 'POST' });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.message || 'Failed to stop AI pipeline.');
    }

    showToast('AI detection pipeline stopped.', 'info');
    await checkAiStatus();
  } catch (err) {
    console.error('Error stopping AI pipeline:', err);
    showToast(err.message, 'error');
  } finally {
    if (btnStop) {
      btnStop.innerHTML = `
        <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="2" fill="currentColor">
          <rect x="6" y="6" width="12" height="12"></rect>
        </svg> Stop Detection`;
      btnStop.disabled = !isAiRunning;
    }
  }
}

/**
 * Poll AI pipeline status and telemetry stats from Flask API.
 */
async function checkAiStatus() {
  try {
    const res = await fetch('/api/ai/status');
    if (!res.ok) return;

    const statusData = await res.json();
    isAiRunning = !!statusData.is_running;

    updateAiUIState(statusData);
  } catch (err) {
    console.warn('AI status poll error:', err);
  }
}

/**
 * Synchronize UI elements with current AI pipeline state.
 */
function updateAiUIState(statusData) {
  const isRunning = statusData.is_running;
  const stats = statusData.stats || {};

  // Buttons
  const btnStart = document.getElementById('btn-start-detection');
  const btnStop = document.getElementById('btn-stop-detection');
  if (btnStart) btnStart.disabled = isRunning;
  if (btnStop) btnStop.disabled = !isRunning;

  // Stream Views
  const standbyView = document.getElementById('camera-standby-view');
  const activeView = document.getElementById('camera-active-view');
  const streamImg = document.getElementById('live-stream-image');
  const streamStatusDot = document.getElementById('stream-status-dot');
  const streamStatusPill = document.getElementById('stream-status-pill');

  // Camera Status Badges
  const cameraBadge = document.getElementById('camera-status-badge');
  const cameraSourceSubtext = document.getElementById('camera-source-subtext');
  const cameraIcon = document.getElementById('camera-status-icon');

  if (isRunning) {
    if (standbyView) standbyView.style.display = 'none';
    if (activeView) activeView.style.display = 'block';

    if (streamImg && (!streamImg.src || streamImg.src.indexOf('/api/ai/video_feed') === -1)) {
      streamImg.src = `/api/ai/video_feed?t=${Date.now()}`;
    }

    if (streamStatusDot) streamStatusDot.style.background = '#10b981';
    if (streamStatusPill) {
      streamStatusPill.className = 'badge badge-approved';
      streamStatusPill.textContent = 'STREAM LIVE';
    }

    if (cameraBadge) {
      cameraBadge.className = 'badge badge-approved';
      cameraBadge.textContent = 'ONLINE – Tracking Active';
    }
    if (cameraSourceSubtext) {
      cameraSourceSubtext.textContent = `Source: ${statusData.source_name || statusData.source_type}`;
    }
    if (cameraIcon) {
      cameraIcon.className = 'stat-icon success';
    }

    // Phase 8: System Health Bar sync
    const sysAiBadge = document.getElementById('sysbar-ai-badge');
    if (sysAiBadge) {
      sysAiBadge.className = 'badge badge-approved';
      sysAiBadge.textContent = 'RUNNING';
    }
  } else {
    if (standbyView) standbyView.style.display = 'block';
    if (activeView) activeView.style.display = 'none';
    if (streamImg) streamImg.src = '';

    if (streamStatusDot) streamStatusDot.style.background = '#ef4444';
    if (streamStatusPill) {
      streamStatusPill.className = 'badge';
      streamStatusPill.style.background = '#1e293b';
      streamStatusPill.style.color = '#94a3b8';
      streamStatusPill.textContent = 'STANDBY';
    }

    if (cameraBadge) {
      cameraBadge.className = 'badge badge-rejected';
      cameraBadge.textContent = 'Not connected – hardware integration pending';
    }
    if (cameraSourceSubtext) {
      cameraSourceSubtext.textContent = 'ESP32-CAM / Video Feed (Phase 4)';
    }
    if (cameraIcon) {
      cameraIcon.className = 'stat-icon danger';
    }

    // Phase 8: System Health Bar sync
    const sysAiBadge = document.getElementById('sysbar-ai-badge');
    if (sysAiBadge) {
      sysAiBadge.className = 'badge badge-secondary';
      sysAiBadge.textContent = 'STOPPED';
    }
  }

  // Counters
  const totalCountEl = document.getElementById('live-vehicle-detection-count');
  const countCars = document.getElementById('count-cars');
  const countMotos = document.getElementById('count-motorcycles');
  const countBuses = document.getElementById('count-buses');
  const countTrucks = document.getElementById('count-trucks');
  const countActiveTracked = document.getElementById('count-active-tracked');
  const streamFps = document.getElementById('stream-fps');

  if (totalCountEl) totalCountEl.textContent = stats.total_count ?? 0;
  if (countCars) countCars.textContent = stats.car_count ?? 0;
  if (countMotos) countMotos.textContent = stats.motorcycle_count ?? 0;
  if (countBuses) countBuses.textContent = stats.bus_count ?? 0;
  if (countTrucks) countTrucks.textContent = stats.truck_count ?? 0;
  if (countActiveTracked) countActiveTracked.textContent = stats.active_tracked ?? 0;
  if (streamFps) streamFps.textContent = (stats.fps ?? 0.0).toFixed(1);

  // Phase 6 Violation Counters
  const countRedLight = document.getElementById('count-red-light');
  const countNoHelmet = document.getElementById('count-no-helmet');
  const countTotalViol = document.getElementById('count-total-violations');
  const statRedLight = document.getElementById('viol-stat-red-light');
  const statNoHelmet = document.getElementById('viol-stat-no-helmet');

  const rlCount = stats.red_light_violations ?? 0;
  const nhCount = stats.no_helmet_violations ?? 0;
  const totViol = stats.total_violations ?? (rlCount + nhCount);

  if (countRedLight) countRedLight.textContent = rlCount;
  if (countNoHelmet) countNoHelmet.textContent = nhCount;
  if (countTotalViol) countTotalViol.textContent = totViol;
  if (statRedLight) statRedLight.textContent = rlCount;
  if (statNoHelmet) statNoHelmet.textContent = nhCount;

  // Bottom Telemetry Metadata Bar
  const streamMeta = document.getElementById('telemetry-stream-meta');
  if (streamMeta) {
    const candidates = stats.crossing_candidates ?? 0;
    const historyCount = stats.tracks_with_history ?? 0;
    streamMeta.textContent = `FPS: ${(stats.fps ?? 0.0).toFixed(1)} • YOLO11n • Tracks: ${historyCount} • Near Line: ${candidates}`;
  }
}

/**
 * Fetch and update edge sensor events and traffic signal telemetry.
 */
let latestSignalEvent = null;

async function loadMonitoringData() {
  try {
    const [eventsRes, signalRes] = await Promise.all([
      fetch('/api/sensors/events?limit=20'),
      fetch('/api/sensors/events?sensor_type=traffic_light&limit=1'),
    ]);
    if (!eventsRes.ok) throw new Error('Failed to load sensor telemetry');
    const json = await eventsRes.json();
    const events = json.data || [];

    latestSignalEvent = null;
    if (signalRes && signalRes.ok) {
      const sigJson = await signalRes.json();
      if (sigJson.data && sigJson.data.length > 0) {
        latestSignalEvent = sigJson.data[0];
      }
    }
    if (!latestSignalEvent) {
      latestSignalEvent = events.find((e) => e.sensor_type === 'traffic_light') || null;
    }

    // Phase 8: Dynamic update of System Health Bar Database badge
    const sysDbBadge = document.getElementById('sysbar-db-badge');
    if (sysDbBadge) {
      sysDbBadge.className = 'badge badge-approved';
      sysDbBadge.textContent = 'CONNECTED';
    }

    updateTrafficSignalState(latestSignalEvent);
    updateSensorStatusBreakdown(events);
    updateRecentTelemetryTable(events);
  } catch (err) {
    console.error('Monitoring load error:', err);
    const sysDbBadge = document.getElementById('sysbar-db-badge');
    if (sysDbBadge) {
      sysDbBadge.className = 'badge badge-rejected';
      sysDbBadge.textContent = 'DISCONNECTED';
    }
  }
}

function updateTrafficSignalState(signalEvent) {
  const textEl = document.getElementById('signal-state-text');
  const sourceEl = document.getElementById('signal-source-badge');
  const redLight = document.getElementById('light-red');
  const yellowLight = document.getElementById('light-yellow');
  const greenLight = document.getElementById('light-green');

  // Reset lights
  if (redLight) {
    redLight.style.background = '#334155';
    redLight.style.boxShadow = 'none';
  }
  if (yellowLight) {
    yellowLight.style.background = '#334155';
    yellowLight.style.boxShadow = 'none';
  }
  if (greenLight) {
    greenLight.style.background = '#334155';
    greenLight.style.boxShadow = 'none';
  }

  if (!signalEvent) {
    if (textEl) {
      textEl.textContent = 'No Signal Data';
      textEl.style.color = 'var(--text-muted)';
    }
    if (sourceEl) {
      sourceEl.className = 'badge badge-secondary';
      sourceEl.textContent = 'Awaiting Sensor Telemetry';
    }
    return;
  }

  const val = (signalEvent.event_value || '').toUpperCase();
  const rawSource = (signalEvent.source || '').toLowerCase();
  const isSimulation = rawSource.includes('sim') || (signalEvent.sensor_id && String(signalEvent.sensor_id).toLowerCase().includes('sim'));

  if (sourceEl) {
    if (isSimulation) {
      sourceEl.className = 'badge';
      sourceEl.style.background = '#fef3c7';
      sourceEl.style.color = '#92400e';
      sourceEl.style.border = '1px solid #fcd34d';
      sourceEl.textContent = 'SIMULATED (ESP32 Sim)';
    } else {
      sourceEl.className = 'badge badge-approved';
      sourceEl.style.background = '';
      sourceEl.style.color = '';
      sourceEl.style.border = '';
      sourceEl.textContent = 'PHYSICAL HARDWARE (Edge)';
    }
  }

  if (val.includes('RED')) {
    if (redLight) {
      redLight.style.background = '#ef4444';
      redLight.style.boxShadow = '0 0 8px #ef4444';
    }
    if (textEl) {
      textEl.textContent = 'RED SIGNAL (Active)';
      textEl.style.color = '#ef4444';
    }
  } else if (val.includes('YELLOW') || val.includes('AMBER')) {
    if (yellowLight) {
      yellowLight.style.background = '#f59e0b';
      yellowLight.style.boxShadow = '0 0 8px #f59e0b';
    }
    if (textEl) {
      textEl.textContent = 'YELLOW SIGNAL (Active)';
      textEl.style.color = '#f59e0b';
    }
  } else if (val.includes('GREEN')) {
    if (greenLight) {
      greenLight.style.background = '#10b981';
      greenLight.style.boxShadow = '0 0 8px #10b981';
    }
    if (textEl) {
      textEl.textContent = 'GREEN SIGNAL (Active)';
      textEl.style.color = '#10b981';
    }
  } else {
    if (textEl) {
      textEl.textContent = val;
      textEl.style.color = 'var(--text-color)';
    }
  }

  if (sourceEl) {
    sourceEl.textContent = `Source: ${isSimulation ? 'SIMULATED DATA' : 'ESP32 HARDWARE'}`;
    sourceEl.className = isSimulation ? 'badge badge-secondary' : 'badge badge-approved';
  }
}

function updateSensorStatusBreakdown(events) {
  const container = document.getElementById('sensor-health-list');
  const countBadge = document.getElementById('sensor-health-count-badge');
  const activeCountEl = document.getElementById('active-sensors-count');
  if (!container) return;

  // Group latest event by sensor_type
  const sensorMap = new Map();
  for (const e of events) {
    if (!sensorMap.has(e.sensor_type)) {
      sensorMap.set(e.sensor_type, e);
    }
  }

  if (activeCountEl) activeCountEl.textContent = sensorMap.size;
  if (countBadge) countBadge.textContent = `${sensorMap.size} Active Type(s)`;

  if (sensorMap.size === 0) {
    container.innerHTML = `
      <div style="text-align: center; color: var(--text-muted); padding: 24px 12px;">
        <div style="font-weight: 600; margin-bottom: 4px;">No sensor telemetry recorded</div>
        <div style="font-size: 12px;">Telemetry will populate when sensor triggers occur.</div>
      </div>
    `;
    return;
  }

  const items = [];
  sensorMap.forEach((event, type) => {
    const isSim = (event.source || 'simulation').toLowerCase() === 'simulation';
    const sourceBadge = isSim
      ? `<span class="badge" style="background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; font-size: 10.5px;">SIMULATION</span>`
      : `<span class="badge badge-approved" style="font-size: 10.5px;">ESP32 HARDWARE</span>`;

    const cleanType = escapeHtml(type).replace('_', ' ');

    items.push(`
      <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid var(--border-color); padding-bottom: 10px;">
        <div>
          <div style="font-weight: 600; font-size: 13px; text-transform: capitalize;">${cleanType}</div>
          <div style="font-size: 11px; color: var(--text-muted); margin-top: 2px;">
            ID: <code>${escapeHtml(event.sensor_id || 'system')}</code> &bull; Last: ${formatDateTime(event.received_at)}
          </div>
        </div>
        <div style="text-align: right; display: flex; flex-direction: column; align-items: flex-end; gap: 4px;">
          <strong style="font-size: 13px;">${escapeHtml(event.event_value || 'OK')}</strong>
          ${sourceBadge}
        </div>
      </div>
    `);
  });

  container.innerHTML = items.join('');
}

function updateRecentTelemetryTable(events) {
  const tbody = document.getElementById('monitoring-sensors-table-body');
  if (!tbody) return;

  if (events.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="7" class="empty-state">
          <div class="empty-state-title">No sensor events recorded</div>
          <div style="font-size: 12px; color: var(--text-muted);">Incoming simulated or real IoT messages will stream here.</div>
        </td>
      </tr>
    `;
    return;
  }

  tbody.innerHTML = events
    .slice(0, 10)
    .map((e) => {
      const isSim = (e.source || 'simulation').toLowerCase() === 'simulation';
      const sourceBadge = isSim
        ? `<span class="badge" style="background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; font-size: 11px;">SIMULATION</span>`
        : `<span class="badge badge-approved" style="font-size: 11px;">ESP32 HARDWARE</span>`;

      const cleanType = escapeHtml(e.sensor_type || '').replace('_', ' ');

      return `
        <tr>
          <td><strong>#${escapeHtml(e.id)}</strong></td>
          <td><code>${escapeHtml(e.sensor_id || 'system')}</code></td>
          <td><span class="badge badge-secondary">${cleanType}</span></td>
          <td><strong>${escapeHtml(e.event_value || '—')}</strong></td>
          <td>${sourceBadge}</td>
          <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(e.received_at)}</td>
          <td>
            ${e.raw_payload ? `<code style="font-size: 11px; max-width: 180px; display: inline-block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${escapeHtml(e.raw_payload)}</code>` : '<span style="color: var(--text-muted); font-size: 11px;">none</span>'}
          </td>
        </tr>
      `;
    })
    .join('');
}

/**
 * Fetch ANPR system status and recent license plate recognitions.
 */
async function loadAnprData() {
  try {
    const [statusRes, recsRes] = await Promise.all([
      fetch('/api/anpr/status'),
      fetch('/api/anpr/recognitions?limit=10'),
    ]);

    if (statusRes.ok) {
      const statusJson = await statusRes.json();
      updateAnprStatusView(statusJson.data || {});
    }

    if (recsRes.ok) {
      const recsJson = await recsRes.json();
      const recognitions = recsJson.data || [];
      updateLatestPlateCard(recognitions);
      updateRecentRecognitionsTable(recognitions);
    }
  } catch (err) {
    console.debug('ANPR data poll error:', err);
  }
}

/**
 * Update ANPR Telemetry HUD & Status Badge.
 */
function updateAnprStatusView(statusData) {
  const statusBadge = document.getElementById('anpr-status-badge');
  const metrics = statusData.metrics || {};

  if (statusBadge) {
    if (statusData.pipeline_state === 'running' && statusData.model_loaded) {
      statusBadge.className = 'badge badge-approved';
      statusBadge.textContent = 'ONLINE – ANPR ACTIVE';
    } else {
      statusBadge.className = 'badge';
      statusBadge.style.background = '#1e293b';
      statusBadge.style.color = '#94a3b8';
      statusBadge.textContent = 'STANDBY';
    }
  }

  const statDetected = document.getElementById('anpr-stat-detected');
  const statRecognized = document.getElementById('anpr-stat-recognized');
  const statValidated = document.getElementById('anpr-stat-validated');
  const statMatches = document.getElementById('anpr-stat-matches');

  if (statDetected) statDetected.textContent = metrics.plates_detected ?? 0;
  if (statRecognized) statRecognized.textContent = metrics.plates_recognized ?? 0;
  if (statValidated) statValidated.textContent = metrics.plates_validated ?? 0;
  if (statMatches) statMatches.textContent = metrics.db_matches ?? 0;
}

/**
 * Update the Latest Recognized Plate Card in the Monitoring view.
 */
function updateLatestPlateCard(recognitions) {
  if (!recognitions || recognitions.length === 0) return;

  const latest = recognitions[0];
  const plateTextEl = document.getElementById('anpr-latest-plate-text');
  const trackIdEl = document.getElementById('anpr-latest-track-id');
  const vehicleTypeEl = document.getElementById('anpr-latest-vehicle-type');
  const ocrConfEl = document.getElementById('anpr-latest-ocr-conf');
  const matchBadge = document.getElementById('anpr-latest-match-badge');
  const ownerInfoEl = document.getElementById('anpr-latest-owner-info');
  const timestampEl = document.getElementById('anpr-latest-timestamp');
  const cropImg = document.getElementById('anpr-latest-crop');
  const placeholder = document.getElementById('anpr-latest-crop-placeholder');

  if (plateTextEl) plateTextEl.textContent = latest.normalized_plate || '--';
  if (trackIdEl) trackIdEl.textContent = latest.tracking_id !== null ? `#${latest.tracking_id}` : 'None';
  if (vehicleTypeEl) vehicleTypeEl.textContent = (latest.vehicle_type || 'Vehicle').toUpperCase();
  if (ocrConfEl) ocrConfEl.textContent = `${Math.round((latest.ocr_confidence || 0) * 100)}%`;

  if (matchBadge) {
    const st = (latest.recognition_status || '').toLowerCase();
    if (st === 'matched') {
      matchBadge.className = 'badge badge-approved';
      matchBadge.textContent = 'MATCHED (DB)';
    } else if (st === 'unknown') {
      matchBadge.className = 'badge badge-warning';
      matchBadge.textContent = 'UNKNOWN';
    } else if (st === 'low_confidence') {
      matchBadge.className = 'badge badge-secondary';
      matchBadge.textContent = 'LOW CONFIDENCE';
    } else if (st === 'invalid_format') {
      matchBadge.className = 'badge badge-rejected';
      matchBadge.textContent = 'INVALID FORMAT';
    } else {
      matchBadge.className = 'badge badge-info';
      matchBadge.textContent = 'RECOGNIZED';
    }
  }

  if (ownerInfoEl) {
    if (latest.owner_name) {
      const model = latest.vehicle_model ? `(${latest.vehicle_model})` : '';
      ownerInfoEl.textContent = `${latest.owner_name} ${model}`.trim();
      ownerInfoEl.style.color = 'var(--success, #10b981)';
    } else {
      ownerInfoEl.textContent = 'Not registered in demonstration database';
      ownerInfoEl.style.color = 'var(--text-muted, #94a3b8)';
    }
  }

  if (timestampEl) timestampEl.textContent = formatDateTime(latest.timestamp);

  if (latest.evidence_path && cropImg) {
    const cleanPath = latest.evidence_path.replace(/^[/\\]*evidence[/\\]+/, '').replace(/\\/g, '/');
    cropImg.src = `/evidence/file/${cleanPath}`;
    cropImg.style.display = 'block';
    if (placeholder) placeholder.style.display = 'none';
  }
}

/**
 * Render the Recent License Plate Recognitions Table.
 */
function updateRecentRecognitionsTable(recognitions) {
  const tbody = document.getElementById('anpr-recognitions-table-body');
  const countBadge = document.getElementById('anpr-history-count-badge');
  if (!tbody) return;

  if (countBadge) countBadge.textContent = `${recognitions.length} Records`;

  if (!recognitions || recognitions.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="9" class="empty-state">
          No license plates recognized yet. Start AI detection to begin live ANPR.
        </td>
      </tr>
    `;
    return;
  }

  tbody.innerHTML = recognitions
    .map((r) => {
      const st = (r.recognition_status || '').toLowerCase();
      let statusBadge = '<span class="badge badge-info">RECOGNIZED</span>';
      if (st === 'matched') {
        statusBadge = '<span class="badge badge-approved">MATCHED</span>';
      } else if (st === 'unknown') {
        statusBadge = '<span class="badge badge-warning">UNKNOWN</span>';
      } else if (st === 'low_confidence') {
        statusBadge = '<span class="badge badge-secondary">LOW CONF</span>';
      } else if (st === 'invalid_format') {
        statusBadge = '<span class="badge badge-rejected">INVALID</span>';
      }

      let cropThumbnail = '<span style="color: var(--text-muted); font-size: 11px;">none</span>';
      if (r.evidence_path) {
        const cleanPath = r.evidence_path.replace(/^[/\\]*evidence[/\\]+/, '').replace(/\\/g, '/');
        cropThumbnail = `<img src="/evidence/file/${escapeHtml(cleanPath)}" alt="Plate" style="width: 76px; height: 26px; object-fit: contain; border-radius: 3px; background: #000; border: 1px solid #334155; display: inline-block;">`;
      }

      const vehicleInfo = r.owner_name
        ? `<strong>${escapeHtml(r.owner_name)}</strong> <span style="font-size: 11px; color: var(--text-muted);">(${escapeHtml(r.vehicle_model || r.vehicle_type || '')})</span>`
        : '<span style="color: var(--text-muted); font-style: italic;">Unregistered (Demo)</span>';

      return `
        <tr>
          <td>${cropThumbnail}</td>
          <td><code style="font-weight: 700; font-size: 13px; color: #1e293b;">${escapeHtml(r.normalized_plate)}</code></td>
          <td>${r.tracking_id !== null ? `<strong>#${escapeHtml(r.tracking_id)}</strong>` : '—'}</td>
          <td><span class="badge badge-secondary" style="text-transform: capitalize;">${escapeHtml(r.vehicle_type || 'vehicle')}</span></td>
          <td><strong>${Math.round((r.ocr_confidence || 0) * 100)}%</strong></td>
          <td><span style="color: var(--text-muted);">${Math.round((r.plate_detection_confidence || 0) * 100)}%</span></td>
          <td>${statusBadge}</td>
          <td>${vehicleInfo}</td>
          <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(r.timestamp)}</td>
        </tr>
      `;
    })
    .join('');
}

/**
 * Fetch and update Phase 6 Traffic Violation telemetry and live candidates.
 */
async function loadViolationData() {
  try {
    const res = await fetch('/api/violations?limit=10');
    if (!res.ok) return;
    const json = await res.json();
    const violations = json.data || [];

    updateViolationsUi(violations);
  } catch (err) {
    console.debug('Error updating violations data:', err);
  }
}

/**
 * Update Phase 6 Violation Candidate Card and Infraction Log Table.
 */
function updateViolationsUi(violations) {
  const tbody = document.getElementById('monitoring-violations-table-body');
  const statusBadge = document.getElementById('violation-status-badge');

  if (statusBadge) {
    statusBadge.className = 'badge badge-approved';
    statusBadge.textContent = isAiRunning ? 'ACTIVE' : 'STANDBY';
  }

  // Update Latest Violation Card if records exist
  if (violations && violations.length > 0) {
    const latest = violations[0];

    const typeEl = document.getElementById('viol-latest-type');
    const trackEl = document.getElementById('viol-latest-track-id');
    const plateEl = document.getElementById('viol-latest-plate');
    const sigEl = document.getElementById('viol-latest-signal-badge');
    const confEl = document.getElementById('viol-latest-conf');
    const reviewEl = document.getElementById('viol-latest-review-status');
    const tsEl = document.getElementById('viol-latest-timestamp');
    const imgEl = document.getElementById('viol-latest-evidence-img');
    const placeEl = document.getElementById('viol-latest-evidence-placeholder');

    const cleanType = (latest.violation_type || 'violation').replace('_', ' ').toUpperCase();
    if (typeEl) typeEl.textContent = cleanType;
    if (trackEl) trackEl.textContent = latest.tracking_id !== null ? `#${latest.tracking_id}` : '—';
    if (plateEl) plateEl.textContent = latest.plate_number || 'UNKNOWN';
    if (confEl) confEl.textContent = latest.confidence !== null ? `${Math.round(latest.confidence * 100)}%` : '—';
    if (tsEl) tsEl.textContent = formatDateTime(latest.timestamp);

    if (sigEl) {
      sigEl.textContent = latest.notes && latest.notes.includes('RED') ? 'RED' : 'LIVE SYNC';
      sigEl.style.background = '#dc2626';
      sigEl.style.color = '#ffffff';
    }

    if (reviewEl) {
      const st = (latest.review_status || 'pending').toLowerCase();
      reviewEl.textContent = st.toUpperCase();
      reviewEl.className = st === 'approved' ? 'badge badge-approved' : (st === 'rejected' ? 'badge badge-rejected' : 'badge badge-warning');
    }

    if (imgEl && latest.evidence_path) {
      const cleanPath = latest.evidence_path.replace(/^[/\\]*evidence[/\\]+/, '').replace(/\\/g, '/');
      imgEl.src = `/evidence/file/${escapeHtml(cleanPath)}`;
      imgEl.style.display = 'block';
      if (placeEl) placeEl.style.display = 'none';
    } else {
      if (imgEl) imgEl.style.display = 'none';
      if (placeEl) placeEl.style.display = 'block';
    }
  }

  // Populate Table
  if (!tbody) return;

  if (!violations || violations.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="9" class="empty-state">
          No violations detected in this session yet.
        </td>
      </tr>
    `;
    return;
  }

  tbody.innerHTML = violations
    .map((v) => {
      const formattedType = (v.violation_type || '').replace('_', ' ').toUpperCase();
      const typeBadge = v.violation_type === 'red_light' ? 'badge-rejected' : 'badge-warning';

      let evThumb = '<span style="color: var(--text-muted); font-size: 11px;">none</span>';
      if (v.evidence_path) {
        const cleanPath = v.evidence_path.replace(/^[/\\]*evidence[/\\]+/, '').replace(/\\/g, '/');
        evThumb = `<a href="/evidence/file/${escapeHtml(cleanPath)}" target="_blank"><img src="/evidence/file/${escapeHtml(cleanPath)}" alt="Evidence" style="width: 60px; height: 34px; object-fit: cover; border-radius: 3px; border: 1px solid #334155;"></a>`;
      }

      const st = (v.review_status || 'pending').toLowerCase();
      const stBadge = st === 'approved' ? 'badge-approved' : (st === 'rejected' ? 'badge-rejected' : 'badge-warning');

      return `
        <tr>
          <td>${evThumb}</td>
          <td><strong>#${escapeHtml(v.id)}</strong></td>
          <td><span class="badge ${typeBadge}">${formattedType}</span></td>
          <td>${v.tracking_id !== null ? `<strong>#${escapeHtml(v.tracking_id)}</strong>` : '—'}</td>
          <td><code style="font-weight: 700; color: #1e293b;">${escapeHtml(v.plate_number || 'UNKNOWN')}</code></td>
          <td><span class="badge" style="background:#fee2e2; color:#dc2626;">SYNCED</span></td>
          <td><strong>${v.confidence !== null ? `${Math.round(v.confidence * 100)}%` : '—'}</strong></td>
          <td><span class="badge ${stBadge}">${st.toUpperCase()}</span></td>
          <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(v.timestamp)}</td>
        </tr>
      `;
    })
    .join('');
}

/**
 * =============================================================================
 * PHASE 7: IOT TELEMETRY & EDGE ACTUATOR CONTROLLER (MQTT)
 * =============================================================================
 */

let ledLocalState = { RED: 'OFF', YELLOW: 'OFF', GREEN: 'ON' };

function initIotControls() {
  // Traffic Light Signal Controls
  const btnTlRed = document.getElementById('btn-tl-red');
  const btnTlYellow = document.getElementById('btn-tl-yellow');
  const btnTlGreen = document.getElementById('btn-tl-green');

  if (btnTlRed) btnTlRed.addEventListener('click', () => sendTrafficLightCommand('RED'));
  if (btnTlYellow) btnTlYellow.addEventListener('click', () => sendTrafficLightCommand('YELLOW'));
  if (btnTlGreen) btnTlGreen.addEventListener('click', () => sendTrafficLightCommand('GREEN'));

  // Servo Barrier Controls
  const btnBarrierOpen = document.getElementById('btn-barrier-open');
  const btnBarrierClose = document.getElementById('btn-barrier-close');

  if (btnBarrierOpen) btnBarrierOpen.addEventListener('click', () => sendBarrierCommand('OPEN'));
  if (btnBarrierClose) btnBarrierClose.addEventListener('click', () => sendBarrierCommand('CLOSE'));

  // Commands Type Filter
  const filterCmd = document.getElementById('commands-filter-type');
  if (filterCmd) {
    filterCmd.addEventListener('change', () => loadCommandsHistory());
  }

  // Initial barrier state load from confirmed physical history
  updateConfirmedBarrierState();

  // LED Controls
  const btnLedRed = document.getElementById('btn-led-red');
  const btnLedYellow = document.getElementById('btn-led-yellow');
  const btnLedGreen = document.getElementById('btn-led-green');

  if (btnLedRed) btnLedRed.addEventListener('click', () => toggleLedCommand('RED'));
  if (btnLedYellow) btnLedYellow.addEventListener('click', () => toggleLedCommand('YELLOW'));
  if (btnLedGreen) btnLedGreen.addEventListener('click', () => toggleLedCommand('GREEN'));

  // LCD Preset Buttons
  document.querySelectorAll('.lcd-preset-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const msg = btn.getAttribute('data-msg');
      if (msg) {
        const inp = document.getElementById('custom-lcd-input');
        if (inp) inp.value = msg;
        sendHardwareCommand('lcd', { text: msg });
      }
    });
  });

  // Custom LCD Button
  const btnSendLcd = document.getElementById('btn-send-custom-lcd');
  if (btnSendLcd) {
    btnSendLcd.addEventListener('click', () => {
      const inp = document.getElementById('custom-lcd-input');
      const text = (inp ? inp.value : '').trim();
      if (!text) {
        showToast('Please enter text for LCD display', 'warning');
        return;
      }
      sendHardwareCommand('lcd', { text: text });
    });
  }

  // Simulator Start / Stop
  const btnStartSim = document.getElementById('btn-start-simulator');
  const btnStopSim = document.getElementById('btn-stop-simulator');

  if (btnStartSim) {
    btnStartSim.addEventListener('click', async () => {
      btnStartSim.disabled = true;
      try {
        const res = await fetch('/api/iot/simulator/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        const json = await res.json();
        if (res.ok && json.data && json.data.success) {
          showToast(`ESP32 Simulator started (PID: ${json.data.pid})`, 'success');
        } else {
          showToast(`Could not start simulator: ${json.data ? json.data.error : 'Unknown'}`, 'error');
        }
      } catch (err) {
        showToast(`Simulator launch error: ${err.message}`, 'error');
      } finally {
        loadIotData();
      }
    });
  }

  if (btnStopSim) {
    btnStopSim.addEventListener('click', async () => {
      btnStopSim.disabled = true;
      try {
        const res = await fetch('/api/iot/simulator/stop', { method: 'POST' });
        const json = await res.json();
        showToast(json.data ? json.data.message : 'Simulator stopped', 'info');
      } catch (err) {
        showToast(`Simulator stop error: ${err.message}`, 'error');
      } finally {
        loadIotData();
      }
    });
  }
}

async function sendTrafficLightCommand(state) {
  try {
    const res = await fetch('/api/iot/traffic-light', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ state }),
    });
    const json = await res.json();
    if (res.ok && json.data && json.data.success) {
      showToast(`Traffic light set to ${state} (via MQTT)`, 'success');
      const srcEl = document.getElementById('traffic-light-source-pill');
      if (srcEl) srcEl.textContent = 'Manual Command';
    } else {
      showToast(`Command delivery failed: ${json.data ? json.data.error : 'Broker not connected'}`, 'error');
    }
  } catch (err) {
    showToast(`Traffic light command error: ${err.message}`, 'error');
  } finally {
    loadIotData();
  }
}

async function toggleLedCommand(color) {
  const nextState = ledLocalState[color] === 'ON' ? 'OFF' : 'ON';
  ledLocalState[color] = nextState;
  await sendHardwareCommand('led', { color, state: nextState });
}

let confirmedBarrierState = 'CLOSED';
let pendingBarrierCommandId = null;
let pendingBarrierAction = null;

function renderConfirmedBarrierState() {
  const pill = document.getElementById('barrier-state-pill');
  if (!pill) return;
  if (confirmedBarrierState === 'OPEN') {
    pill.textContent = 'OPEN';
    pill.className = 'badge badge-approved';
    pill.style.background = '#dcfce7';
    pill.style.color = '#15803d';
  } else {
    pill.textContent = 'CLOSED';
    pill.className = 'badge badge-secondary';
    pill.style.background = '#f1f5f9';
    pill.style.color = '#475569';
  }
}

async function sendBarrierCommand(action) {
  const pill = document.getElementById('barrier-state-pill');
  const btnOpen = document.getElementById('btn-barrier-open');
  const btnClose = document.getElementById('btn-barrier-close');

  // 1. Show pending state indicator immediately (do NOT optimistically assume success)
  if (pill) {
    pill.textContent = action === 'OPEN' ? 'OPENING...' : 'CLOSING...';
    pill.className = 'badge badge-warning';
    pill.style.background = '#fef3c7';
    pill.style.color = '#b45309';
  }
  if (btnOpen) btnOpen.disabled = true;
  if (btnClose) btnClose.disabled = true;

  try {
    const res = await fetch('/api/iot/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command_type: 'barrier', action: action }),
    });
    const json = await res.json();
    if (res.ok && json.data && json.data.success) {
      pendingBarrierCommandId = json.data.command_id;
      pendingBarrierAction = action;
      showToast(`Barrier command (${action}) dispatched to ESP32...`, 'info');
    } else {
      pendingBarrierCommandId = null;
      pendingBarrierAction = null;
      renderConfirmedBarrierState();
      showToast(`Barrier command dispatch failed: ${json.data ? json.data.error : 'Broker offline'}`, 'error');
    }
  } catch (err) {
    pendingBarrierCommandId = null;
    pendingBarrierAction = null;
    renderConfirmedBarrierState();
    showToast(`Barrier command error: ${err.message}`, 'error');
  } finally {
    if (btnOpen) btnOpen.disabled = false;
    if (btnClose) btnClose.disabled = false;
    await updateConfirmedBarrierState();
    loadCommandsHistory();
  }
}

async function updateConfirmedBarrierState() {
  const pill = document.getElementById('barrier-state-pill');
  if (!pill) return;

  try {
    // Query recent barrier commands (filtered to isolate from automated LCD announcements)
    const res = await fetch('/api/iot/commands?type=barrier&limit=5');
    if (!res.ok) return;
    const json = await res.json();
    const commands = json.data || [];

    // Filter to physical hardware commands only (do not infer physical state from simulator)
    const physicalCommands = commands.filter(
      (c) => c.target_device && !c.target_device.toUpperCase().includes('SIM')
    );

    if (physicalCommands.length === 0) {
      if (!pendingBarrierCommandId) renderConfirmedBarrierState();
      return;
    }

    if (pendingBarrierCommandId) {
      const match = physicalCommands.find((c) => c.command_id === pendingBarrierCommandId);
      if (match) {
        const st = (match.status || '').toLowerCase();
        if (st === 'acknowledged') {
          confirmedBarrierState = pendingBarrierAction || 'CLOSED';
          pendingBarrierCommandId = null;
          pendingBarrierAction = null;
          renderConfirmedBarrierState();
          showToast(`ESP32 Confirmed: Barrier ${confirmedBarrierState}`, 'success');
          return;
        } else if (st === 'failed') {
          pendingBarrierCommandId = null;
          pendingBarrierAction = null;
          renderConfirmedBarrierState();
          showToast('ESP32 Rejected: Barrier command failed', 'error');
          return;
        }
        // Still pending/sent on broker
        pill.textContent = 'PENDING...';
        pill.className = 'badge badge-warning';
        pill.style.background = '#fef3c7';
        pill.style.color = '#b45309';
        return;
      }
    }

    // Reflect latest confirmed physical barrier command
    const latestConfirmed = physicalCommands.find((c) => (c.status || '').toLowerCase() === 'acknowledged');
    if (latestConfirmed) {
      let action = 'CLOSED';
      try {
        const payloadObj = typeof latestConfirmed.payload === 'string' ? JSON.parse(latestConfirmed.payload) : latestConfirmed.payload;
        if (payloadObj && payloadObj.action) action = payloadObj.action.toUpperCase();
      } catch (e) {}

      if (latestConfirmed.response_payload) {
        try {
          const respObj = typeof latestConfirmed.response_payload === 'string' ? JSON.parse(latestConfirmed.response_payload) : latestConfirmed.response_payload;
          if (respObj && respObj.message && respObj.message.includes('OPEN')) action = 'OPEN';
          if (respObj && respObj.message && respObj.message.includes('CLOSED')) action = 'CLOSED';
        } catch (e) {}
      }

      confirmedBarrierState = action === 'OPEN' ? 'OPEN' : 'CLOSED';
      renderConfirmedBarrierState();
    } else {
      renderConfirmedBarrierState();
    }
  } catch (err) {
    // Retain last confirmed state on fetch error
  }
}

async function sendHardwareCommand(type, params) {
  try {
    const res = await fetch('/api/iot/command', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command_type: type, ...params }),
    });
    const json = await res.json();
    if (res.ok && json.data && json.data.success) {
      showToast(`Hardware command (${type.toUpperCase()}) dispatched`, 'success');
      if (type === 'lcd' && params.text) {
        const prevEl = document.getElementById('lcd-display-preview');
        if (prevEl) prevEl.textContent = `> ${params.text}`;
      }
    } else {
      showToast(`Hardware command failed: ${json.data ? json.data.error : 'Broker offline'}`, 'error');
    }
  } catch (err) {
    showToast(`Command dispatch error: ${err.message}`, 'error');
  } finally {
    loadIotData();
  }
}

/**
 * Periodically fetch live MQTT and edge telemetry.
 */
async function loadIotData() {
  try {
    const res = await fetch('/api/iot/status');
    if (!res.ok) return;
    const json = await res.json();
    const data = json.data || {};

    // 1. MQTT Broker pill & dot
    const dotEl = document.getElementById('mqtt-broker-dot');
    const pillEl = document.getElementById('mqtt-broker-pill');
    const hostEl = document.getElementById('mqtt-broker-host');
    const timeEl = document.getElementById('mqtt-last-conn-time');

    if (hostEl && data.broker_host && data.broker_port) {
      hostEl.textContent = `${data.broker_host}:${data.broker_port}`;
    }

    if (pillEl && dotEl) {
      if (data.is_connected) {
        dotEl.style.background = '#10b981';
        pillEl.textContent = 'CONNECTED';
        pillEl.style.background = '#065f46';
        pillEl.style.color = '#6ee7b7';
      } else if (data.connection_state === 'broker_unavailable') {
        dotEl.style.background = '#f59e0b';
        pillEl.textContent = 'BROKER OFFLINE';
        pillEl.style.background = '#78350f';
        pillEl.style.color = '#fde68a';
      } else {
        dotEl.style.background = '#ef4444';
        pillEl.textContent = 'DISCONNECTED';
        pillEl.style.background = '#1e293b';
        pillEl.style.color = '#94a3b8';
      }
    }

    if (timeEl && data.last_connected_at) {
      timeEl.textContent = `Connected: ${formatDateTime(data.last_connected_at)}`;
    }

    // Phase 8: Update System Health Bar MQTT & Simulator & Automation badges
    const sysMqttBadge = document.getElementById('sysbar-mqtt-badge');
    if (sysMqttBadge) {
      if (data.is_connected) {
        sysMqttBadge.className = 'badge badge-approved';
        sysMqttBadge.style.background = '';
        sysMqttBadge.style.color = '';
        sysMqttBadge.textContent = 'CONNECTED';
      } else {
        sysMqttBadge.className = 'badge';
        sysMqttBadge.style.background = '#334155';
        sysMqttBadge.style.color = '#cbd5e1';
        sysMqttBadge.textContent = 'STANDBY';
      }
    }

    const sysSimBadge = document.getElementById('sysbar-sim-badge');
    const simData = data.simulator || {};
    if (sysSimBadge) {
      if (simData.is_running) {
        sysSimBadge.className = 'badge badge-approved';
        sysSimBadge.textContent = `RUNNING (PID: ${simData.pid})`;
      } else {
        sysSimBadge.className = 'badge badge-secondary';
        sysSimBadge.textContent = 'STOPPED';
      }
    }

    const sysAutoBadge = document.getElementById('sysbar-auto-badge');
    const auto = data.automation || {};
    if (sysAutoBadge) {
      if (auto.enabled) {
        sysAutoBadge.className = 'badge badge-approved';
        sysAutoBadge.textContent = `ACTIVE (${auto.cooldown_sec || 5}s)`;
      } else {
        sysAutoBadge.className = 'badge badge-warning';
        sysAutoBadge.textContent = 'PAUSED';
      }
    }

    // 2. ESP32 Device Badge & Telemetry
    const espBadge = document.getElementById('mqtt-esp32-badge');
    const espDevId = document.getElementById('mqtt-esp32-dev-id');
    const espMeta = document.getElementById('mqtt-esp32-telemetry-meta');

    const devices = data.active_devices || [];
    // Prefer active online physical device or any online device
    const activeDev = devices.find(d => d.status === 'online' && !d.device_id.includes('SIM'))
      || devices.find(d => d.status === 'online')
      || (devices.length > 0 ? devices[0] : null);

    if (espBadge && espDevId) {
      if (activeDev && activeDev.status === 'online') {
        espBadge.textContent = 'ONLINE';
        espBadge.className = 'badge badge-approved';
        espDevId.textContent = activeDev.device_id || 'ESP32_TRAFFIC_01';
      } else {
        espBadge.textContent = 'OFFLINE';
        espBadge.className = 'badge badge-secondary';
        espDevId.textContent = activeDev ? activeDev.device_id : '--';
      }
    }

    if (espMeta && activeDev && activeDev.telemetry) {
      const tel = activeDev.telemetry;
      const uptimeVal = tel.uptime !== undefined ? tel.uptime : tel.uptime_sec;
      const uptime = uptimeVal !== undefined ? `${uptimeVal}s` : '--';
      const heapVal = tel.free_heap !== undefined ? tel.free_heap : tel.free_heap_bytes;
      const heap = heapVal ? `${Math.round(heapVal / 1024)} KB` : '--';
      const rssiStr = (tel.rssi !== undefined && tel.rssi !== null) ? ` • RSSI: ${tel.rssi} dBm` : '';
      const ipStr = tel.ip_address ? ` • IP: ${tel.ip_address}` : '';
      espMeta.textContent = `Uptime: ${uptime} • Heap: ${heap}${rssiStr}${ipStr}`;
    }

    // 3. Dual IR Beams & Speed
    const ir1El = document.getElementById('ir1-beam-state');
    const ir2El = document.getElementById('ir2-beam-state');
    const speedEl = document.getElementById('ir-speed-val');

    const speedStats = data.speed_stats || {};
    if (speedEl) {
      if (speedStats.last_speed_kmph !== null && speedStats.last_speed_kmph !== undefined) {
        speedEl.textContent = `${speedStats.last_speed_kmph} km/h`;
      } else {
        speedEl.textContent = '-- km/h';
      }
    }

    // Update IR beam highlight if active
    if (ir1El) {
      const activeTransits = speedStats.active_transits_count || 0;
      if (activeTransits > 0) {
        ir1El.textContent = 'ACTIVE';
        ir1El.style.color = '#f97316';
      } else {
        ir1El.textContent = 'CLEAR';
        ir1El.style.color = '#10b981';
      }
    }

    // 4. Traffic Light State highlight
    const activeLight = (data.active_traffic_light || '').toUpperCase();
    const btnRed = document.getElementById('btn-tl-red');
    const btnYel = document.getElementById('btn-tl-yellow');
    const btnGrn = document.getElementById('btn-tl-green');

    if (btnRed) btnRed.style.boxShadow = activeLight === 'RED' ? '0 0 0 3px #ef4444' : 'none';
    if (btnYel) btnYel.style.boxShadow = activeLight === 'YELLOW' ? '0 0 0 3px #f59e0b' : 'none';
    if (btnGrn) btnGrn.style.boxShadow = activeLight === 'GREEN' ? '0 0 0 3px #10b981' : 'none';

    // Synchronize signal widget if activeLight exists and no recent DB event was found
    if (activeLight && (!latestSignalEvent || !latestSignalEvent.event_value)) {
      updateTrafficSignalState({
        event_value: activeLight,
        source: 'simulation',
        sensor_id: 'ACTIVE_BROKER_FEED',
      });
    }

    // 5. Simulator Status
    const sim = data.simulator || {};
    const simLabel = document.getElementById('sim-status-label');
    const btnStart = document.getElementById('btn-start-simulator');
    const btnStop = document.getElementById('btn-stop-simulator');

    if (simLabel) {
      if (sim.is_running) {
        simLabel.textContent = `Status: Running • PID: ${sim.pid} • Uptime: ${sim.uptime_sec}s`;
        simLabel.style.color = '#16a34a';
        if (btnStart) btnStart.disabled = true;
        if (btnStop) btnStop.disabled = false;
      } else {
        simLabel.textContent = 'Status: Stopped • PID: --';
        simLabel.style.color = 'var(--text-muted)';
        if (btnStart) btnStart.disabled = false;
        if (btnStop) btnStop.disabled = true;
      }
    }

    // 6. Confirmed Physical Barrier State
    updateConfirmedBarrierState();

    // 7. Fetch Recent Commands Table
    loadCommandsHistory();
  } catch (err) {
    // Silent fail on polling errors
  }
}

async function loadCommandsHistory() {
  const tbody = document.getElementById('monitoring-commands-table-body');
  const countBadge = document.getElementById('commands-history-count-badge');
  const filterSelect = document.getElementById('commands-filter-type');
  if (!tbody) return;

  const typeFilter = filterSelect ? filterSelect.value.trim() : '';
  const url = typeFilter
    ? `/api/iot/commands?type=${encodeURIComponent(typeFilter)}&limit=15`
    : '/api/iot/commands?limit=15';

  try {
    const res = await fetch(url);
    if (!res.ok) return;
    const json = await res.json();
    const commands = json.data || [];

    if (countBadge) countBadge.textContent = `${commands.length} Commands`;

    if (commands.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-state">
            No hardware commands dispatched in this session yet.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = commands
      .map((c) => {
        const st = (c.status || 'sent').toLowerCase();
        let stBadge = 'badge-secondary';
        if (st === 'acknowledged') stBadge = 'badge-approved';
        else if (st === 'failed') stBadge = 'badge-rejected';
        else if (st === 'sent') stBadge = 'badge-warning';

        return `
          <tr>
            <td><code>${escapeHtml(c.command_id)}</code></td>
            <td><strong>${escapeHtml(c.target_device)}</strong></td>
            <td><span class="badge badge-primary">${escapeHtml((c.command_type || '').toUpperCase())}</span></td>
            <td><code style="font-size: 11px;">${escapeHtml(c.payload)}</code></td>
            <td><span class="badge ${stBadge}">${st.toUpperCase()}</span></td>
            <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(c.issued_at)}</td>
            <td style="font-size: 12px; color: var(--text-muted);">${c.acknowledged_at ? formatDateTime(c.acknowledged_at) : '—'}</td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    // Silent fail
  }
}

