'use strict';

// ── OS display info ────────────────────────────────────────────────────────
const OS_ICONS = { windows: '🪟', linuxmint: '🌿', arch: '🔷' };

// ── DOM refs ───────────────────────────────────────────────────────────────
const vmGrid          = document.getElementById('vmGrid');
const openCreateModal = document.getElementById('openCreateModal');
const modalOverlay    = document.getElementById('modalOverlay');
const closeModal      = document.getElementById('closeModal');
const cancelCreate    = document.getElementById('cancelCreate');
const createForm      = document.getElementById('createForm');
const createBtn       = document.getElementById('createBtn');
const createError     = document.getElementById('createError');
const osCards         = document.querySelectorAll('.os-card');
const selectedOsInput = document.getElementById('selectedOs');

const isoModalOverlay = document.getElementById('isoModalOverlay');
const closeIsoModal   = document.getElementById('closeIsoModal');
const cancelStart     = document.getElementById('cancelStart');
const confirmStart    = document.getElementById('confirmStart');
const startIsoPath    = document.getElementById('startIsoPath');
const startError      = document.getElementById('startError');

let pendingStartName = null;

// ── Modal helpers ──────────────────────────────────────────────────────────
function openModal(overlay)  { overlay.classList.add('open'); }
function closeModalFn(overlay) { overlay.classList.remove('open'); }

openCreateModal.addEventListener('click', () => {
  createForm.reset();
  clearOsSelection();
  createError.style.display = 'none';
  openModal(modalOverlay);
});
closeModal.addEventListener('click',  () => closeModalFn(modalOverlay));
cancelCreate.addEventListener('click',() => closeModalFn(modalOverlay));
modalOverlay.addEventListener('click', e => { if (e.target === modalOverlay) closeModalFn(modalOverlay); });

closeIsoModal.addEventListener('click',  () => closeModalFn(isoModalOverlay));
cancelStart.addEventListener('click',   () => closeModalFn(isoModalOverlay));
isoModalOverlay.addEventListener('click', e => { if (e.target === isoModalOverlay) closeModalFn(isoModalOverlay); });

// ── OS selection ───────────────────────────────────────────────────────────
function clearOsSelection() {
  osCards.forEach(c => c.classList.remove('selected'));
  selectedOsInput.value = '';
}

osCards.forEach(card => {
  card.addEventListener('click', () => {
    osCards.forEach(c => c.classList.remove('selected'));
    card.classList.add('selected');
    selectedOsInput.value = card.dataset.os;
  });
});

// ── Render VMs ─────────────────────────────────────────────────────────────
function vmCard(vm) {
  const icon    = OS_ICONS[vm.os] || '💻';
  const running = vm.status === 'running';

  return `
    <div class="vm-card" id="card-${vm.name}">
      <div class="vm-card-header">
        <div class="vm-os-icon">${icon}</div>
        <div>
          <div class="vm-name">${esc(vm.name)}</div>
          <div class="vm-os-lbl">${esc(vm.os_label)}</div>
        </div>
        <span class="vm-status-badge ${running ? 'running' : 'stopped'}">
          <span class="status-dot"></span>
          ${running ? 'Running' : 'Stopped'}
        </span>
      </div>

      <div class="vm-specs">
        <div class="spec-item">
          <div class="spec-val">${vm.ram_mb >= 1024 ? (vm.ram_mb/1024).toFixed(vm.ram_mb % 1024 === 0 ? 0 : 1) + 'GB' : vm.ram_mb + 'MB'}</div>
          <div class="spec-lbl">RAM</div>
        </div>
        <div class="spec-item">
          <div class="spec-val">${vm.cpus}</div>
          <div class="spec-lbl">CPUs</div>
        </div>
        <div class="spec-item">
          <div class="spec-val">${vm.disk_gb}GB</div>
          <div class="spec-lbl">Disk</div>
        </div>
      </div>

      <div class="vm-actions">
        ${running
          ? `<button class="btn btn-connect" onclick="connectVm('${vm.name}')">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                 <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>
                 <polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>
               </svg>
               Connect
             </button>
             <button class="btn btn-danger" onclick="stopVm('${vm.name}', this)">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                 <rect x="3" y="3" width="18" height="18" rx="2"/>
               </svg>
               Stop
             </button>`
          : `<button class="btn btn-success" onclick="startVm('${vm.name}')">
               <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                 <polygon points="5 3 19 12 5 21 5 3"/>
               </svg>
               Start
             </button>`
        }
        <button class="btn btn-danger" style="margin-left:auto" onclick="deleteVm('${vm.name}', this)" ${running ? 'disabled title="Stop VM first"' : ''}>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14H6L5 6"/>
            <path d="M10 11v6M14 11v6"/><path d="M9 6V4h6v2"/>
          </svg>
          Delete
        </button>
      </div>
    </div>`;
}

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

async function loadVms() {
  try {
    const res  = await fetch('/api/vms');
    const vms  = await res.json();
    if (!vms.length) {
      vmGrid.innerHTML = `
        <div class="empty-state">
          <h2>No virtual machines yet</h2>
          <p>Create your first VM to get started.</p>
          <button class="btn btn-primary" onclick="document.getElementById('openCreateModal').click()">+ New VM</button>
        </div>`;
      return;
    }
    vmGrid.innerHTML = vms.map(vmCard).join('');
  } catch (e) {
    vmGrid.innerHTML = `<div class="loading-msg">Error loading VMs: ${e.message}</div>`;
  }
}

// ── VM actions ─────────────────────────────────────────────────────────────
window.connectVm = function(name) {
  window.open(`/connect/${encodeURIComponent(name)}`, '_blank');
};

window.startVm = function(name) {
  pendingStartName = name;
  startIsoPath.value = '';
  startError.style.display = 'none';
  openModal(isoModalOverlay);
};

confirmStart.addEventListener('click', async () => {
  if (!pendingStartName) return;
  confirmStart.disabled = true;
  startError.style.display = 'none';
  try {
    const body = {};
    if (startIsoPath.value.trim()) body.iso_path = startIsoPath.value.trim();
    const res  = await fetch(`/api/vms/${encodeURIComponent(pendingStartName)}/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) { showStartError(data.error || 'Failed to start VM'); return; }
    closeModalFn(isoModalOverlay);
    await loadVms();
  } catch (e) {
    showStartError(e.message);
  } finally {
    confirmStart.disabled = false;
  }
});

function showStartError(msg) {
  startError.textContent = msg;
  startError.style.display = 'block';
}

window.stopVm = async function(name, btn) {
  btn.disabled = true;
  try {
    const res = await fetch(`/api/vms/${encodeURIComponent(name)}/stop`, { method: 'POST' });
    if (!res.ok) {
      const d = await res.json();
      alert(d.error || 'Failed to stop VM');
    }
    await loadVms();
  } finally {
    btn.disabled = false;
  }
};

window.deleteVm = async function(name, btn) {
  if (!confirm(`Delete VM "${name}" and all its data? This cannot be undone.`)) return;
  btn.disabled = true;
  try {
    const res = await fetch(`/api/vms/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (!res.ok) {
      const d = await res.json();
      alert(d.error || 'Failed to delete VM');
      btn.disabled = false;
      return;
    }
    document.getElementById(`card-${name}`)?.remove();
    if (!document.querySelector('.vm-card')) loadVms(); // show empty state
  } catch (e) {
    alert(e.message);
    btn.disabled = false;
  }
};

// ── Create VM ──────────────────────────────────────────────────────────────
createForm.addEventListener('submit', async e => {
  e.preventDefault();
  createError.style.display = 'none';
  createBtn.disabled = true;
  createBtn.textContent = 'Creating…';

  const body = {
    name:   document.getElementById('vmName').value.trim(),
    os:     selectedOsInput.value,
  };

  const iso     = document.getElementById('isoPath').value.trim();
  const ramMb   = document.getElementById('ramMb').value;
  const cpus    = document.getElementById('cpus').value;
  const diskGb  = document.getElementById('diskGb').value;

  if (iso)    body.iso_path = iso;
  if (ramMb)  body.ram_mb  = parseInt(ramMb,  10);
  if (cpus)   body.cpus    = parseInt(cpus,   10);
  if (diskGb) body.disk_gb = parseInt(diskGb, 10);

  if (!body.os) {
    showCreateError('Please select an operating system.');
    createBtn.disabled = false;
    createBtn.textContent = 'Create VM';
    return;
  }

  try {
    const res  = await fetch('/api/vms', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) { showCreateError(data.error || 'Failed to create VM'); return; }

    closeModalFn(modalOverlay);
    await loadVms();
  } catch (err) {
    showCreateError(err.message);
  } finally {
    createBtn.disabled = false;
    createBtn.textContent = 'Create VM';
  }
});

function showCreateError(msg) {
  createError.textContent = msg;
  createError.style.display = 'block';
}

// ── Poll status every 5s ───────────────────────────────────────────────────
loadVms();
setInterval(loadVms, 5000);
