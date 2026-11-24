/**
 * Vehicle Registry Page Controller
 * Handles vehicle listing, search, modal registration, updates, and safe deletion.
 */

let vehiclesList = [];
let pendingDeleteId = null;

document.addEventListener('DOMContentLoaded', () => {
  loadVehicles();

  // Search listeners
  const searchInput = document.getElementById('input-search-plate');
  const searchBtn = document.getElementById('btn-search-vehicles');
  const resetBtn = document.getElementById('btn-reset-search');

  if (searchBtn) {
    searchBtn.addEventListener('click', () => {
      const q = searchInput.value.trim();
      loadVehicles(q);
    });
  }

  if (searchInput) {
    searchInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        loadVehicles(searchInput.value.trim());
      }
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      searchInput.value = '';
      loadVehicles();
    });
  }

  // Register vehicle modal trigger
  const addBtn = document.getElementById('btn-open-add-vehicle');
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      document.getElementById('form-vehicle').reset();
      document.getElementById('vehicle-id').value = '';
      document.getElementById('modal-vehicle-title').textContent = 'Register New Vehicle';
      openModal('modal-vehicle');
    });
  }

  // Save vehicle form submit
  const form = document.getElementById('form-vehicle');
  if (form) {
    form.addEventListener('submit', handleSaveVehicle);
  }

  // Delete confirm trigger
  const confirmDelBtn = document.getElementById('btn-confirm-delete');
  if (confirmDelBtn) {
    confirmDelBtn.addEventListener('click', executeDeleteVehicle);
  }
});

async function loadVehicles(query = '') {
  const tbody = document.getElementById('vehicles-table-body');
  if (!tbody) return;

  const url = query ? `/api/vehicles?plate_number=${encodeURIComponent(query)}` : '/api/vehicles';

  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to load vehicles');
    const json = await res.json();
    vehiclesList = json.data || [];

    const countLabel = document.getElementById('vehicles-count-label');
    if (countLabel) {
      countLabel.textContent = `Showing ${vehiclesList.length} registered vehicle(s)${query ? ` for "${query}"` : ''}`;
    }

    if (vehiclesList.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="8" class="empty-state">
            <div class="empty-state-title">No vehicles found</div>
            <div style="font-size: 12px; color: var(--text-muted);">
              ${query ? 'No vehicles match your search criteria.' : 'Click "Register New Vehicle" above to register a demo vehicle.'}
            </div>
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = vehiclesList
      .map((v) => {
        return `
          <tr>
            <td><strong>#${escapeHtml(v.id)}</strong></td>
            <td><code style="font-size: 13px; font-weight: 600;">${escapeHtml(v.plate_number)}</code></td>
            <td><span class="badge badge-primary">${escapeHtml(v.vehicle_type || 'unspecified')}</span></td>
            <td>${escapeHtml(v.owner_name || '—')}</td>
            <td>${escapeHtml(v.vehicle_model || '—')}</td>
            <td>${escapeHtml(v.color || '—')}</td>
            <td style="font-size: 12px; color: var(--text-muted);">${formatDateTime(v.created_at)}</td>
            <td style="text-align: right;">
              <button class="btn btn-secondary btn-sm" onclick="editVehicle(${v.id})">Edit</button>
              <button class="btn btn-danger btn-sm" onclick="confirmDeleteVehicle(${v.id}, '${escapeHtml(v.plate_number)}')">Delete</button>
            </td>
          </tr>
        `;
      })
      .join('');
  } catch (err) {
    console.error('Vehicles load error:', err);
    tbody.innerHTML = `<tr><td colspan="8" class="empty-state" style="color: var(--danger);">Error connecting to vehicle registry.</td></tr>`;
  }
}

async function handleSaveVehicle(e) {
  e.preventDefault();
  const vId = document.getElementById('vehicle-id').value;
  const plate = document.getElementById('v-plate').value.trim();
  const type = document.getElementById('v-type').value;
  const owner = document.getElementById('v-owner').value.trim();
  const model = document.getElementById('v-model').value.trim();
  const color = document.getElementById('v-color').value.trim();

  if (!plate) {
    showToast('Plate number is required', 'error');
    return;
  }

  const payload = {
    plate_number: plate,
    vehicle_type: type,
    owner_name: owner || null,
    vehicle_model: model || null,
    color: color || null,
  };

  const isEdit = Boolean(vId);
  const url = isEdit ? `/api/vehicles/${vId}` : '/api/vehicles';
  const method = isEdit ? 'PUT' : 'POST';

  try {
    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const json = await res.json();
    if (!res.ok) {
      throw new Error(json.message || 'Operation failed');
    }

    closeModal('modal-vehicle');
    showToast(isEdit ? 'Vehicle updated successfully' : 'Vehicle registered successfully', 'success');
    loadVehicles();
  } catch (err) {
    console.error('Save vehicle error:', err);
    showToast(err.message, 'error');
  }
}

window.editVehicle = function (id) {
  const v = vehiclesList.find((item) => item.id === id);
  if (!v) return;

  document.getElementById('vehicle-id').value = v.id;
  document.getElementById('v-plate').value = v.plate_number || '';
  document.getElementById('v-type').value = v.vehicle_type || 'car';
  document.getElementById('v-owner').value = v.owner_name || '';
  document.getElementById('v-model').value = v.vehicle_model || '';
  document.getElementById('v-color').value = v.color || '';

  document.getElementById('modal-vehicle-title').textContent = `Edit Vehicle #${v.id}`;
  openModal('modal-vehicle');
};

window.confirmDeleteVehicle = function (id, plate) {
  pendingDeleteId = id;
  document.getElementById('delete-plate-name').textContent = `${plate} (ID #${id})`;
  openModal('modal-delete-confirm');
};

async function executeDeleteVehicle() {
  if (!pendingDeleteId) return;

  try {
    const res = await fetch(`/api/vehicles/${pendingDeleteId}`, { method: 'DELETE' });
    const json = await res.json();

    if (!res.ok) {
      throw new Error(json.message || 'Failed to delete vehicle');
    }

    closeModal('modal-delete-confirm');
    showToast('Vehicle deleted successfully', 'success');
    pendingDeleteId = null;
    loadVehicles();
  } catch (err) {
    console.error('Delete vehicle error:', err);
    closeModal('modal-delete-confirm');
    showToast(err.message, 'error');
  }
}
