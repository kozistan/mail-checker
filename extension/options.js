const API = "http://127.0.0.1:5555";
const api = (typeof browser !== "undefined") ? browser : chrome;

const accountsEl = document.getElementById("accounts");
const addBtn = document.getElementById("addBtn");
const modal = document.getElementById("modal");
const modalTitle = document.getElementById("modalTitle");
const accountForm = document.getElementById("accountForm");
const editKeyInput = document.getElementById("editKey");
const accKey = document.getElementById("accKey");
const accEmail = document.getElementById("accEmail");
const accImap = document.getElementById("accImap");
const accWebmail = document.getElementById("accWebmail");
const accPassword = document.getElementById("accPassword");
const passwordHint = document.getElementById("passwordHint");
const formError = document.getElementById("formError");
const cancelBtn = document.getElementById("cancelBtn");
const submitBtn = document.getElementById("submitBtn");
const pollInterval = document.getElementById("pollInterval");
const saveIntervalBtn = document.getElementById("saveIntervalBtn");
const statusInfo = document.getElementById("statusInfo");

let authToken = "";

// --- Auth ---

async function getToken() {
  if (authToken) return authToken;
  return new Promise((resolve) => {
    api.runtime.sendMessage({ action: "getToken" }, (resp) => {
      authToken = resp?.token || "";
      resolve(authToken);
    });
  });
}

async function authFetch(url, options = {}) {
  const token = await getToken();
  options.headers = {
    ...(options.headers || {}),
    "Authorization": `Bearer ${token}`,
  };
  return fetch(url, options);
}

// --- Render accounts ---

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str || "";
  return div.innerHTML;
}

async function loadAccounts() {
  try {
    const resp = await authFetch(`${API}/config/accounts`);
    if (!resp.ok) {
      accountsEl.innerHTML = '<div style="color:#e74c3c">Failed to load accounts</div>';
      return;
    }
    const data = await resp.json();

    if (data.poll_interval) {
      pollInterval.value = String(data.poll_interval);
    }

    if (!data.accounts || data.accounts.length === 0) {
      accountsEl.innerHTML = '<div style="color:#86868b;padding:12px 0">No accounts configured. Click "Add Account" to get started.</div>';
      return;
    }

    let html = "";
    for (const acc of data.accounts) {
      const pwTag = acc.has_password
        ? '<span class="tag ok">Keychain OK</span>'
        : '<span class="tag error">No password</span>';
      html += `
        <div class="account-card" data-key="${esc(acc.key)}">
          <div class="account-info">
            <div class="account-email">${esc(acc.email)}</div>
            <div class="account-meta">
              <span class="tag">${esc(acc.key)}</span>
              <span class="tag">${esc(acc.imap_server)}</span>
              ${pwTag}
            </div>
          </div>
          <div class="account-actions">
            <button class="btn btn-small btn-edit" data-key="${esc(acc.key)}">Edit</button>
            <button class="btn btn-small btn-danger btn-remove" data-key="${esc(acc.key)}">Remove</button>
          </div>
        </div>`;
    }

    accountsEl.innerHTML = html;

    // Edit handlers
    accountsEl.querySelectorAll(".btn-edit").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.key;
        const acc = data.accounts.find(a => a.key === key);
        if (acc) openEditModal(acc);
      });
    });

    // Remove handlers
    accountsEl.querySelectorAll(".btn-remove").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.dataset.key;
        if (!confirm(`Remove account "${key}"? This will also delete the Keychain password.`)) return;
        try {
          const resp = await authFetch(`${API}/config/accounts/${key}`, { method: "DELETE" });
          if (resp.ok) {
            loadAccounts();
          } else {
            alert("Failed to remove account");
          }
        } catch (e) {
          alert("Error: backend not reachable");
        }
      });
    });
  } catch (e) {
    accountsEl.innerHTML = '<div style="color:#e74c3c">Backend not running (127.0.0.1:5555)</div>';
  }
}

// --- Modal ---

function openAddModal() {
  modalTitle.textContent = "Add Account";
  editKeyInput.value = "";
  accKey.value = "";
  accKey.disabled = false;
  accEmail.value = "";
  accImap.value = "";
  accWebmail.value = "";
  accPassword.value = "";
  passwordHint.textContent = "Required for new accounts.";
  accPassword.required = true;
  submitBtn.textContent = "Add Account";
  formError.classList.add("hidden");
  modal.classList.remove("hidden");
  accKey.focus();
}

function openEditModal(acc) {
  modalTitle.textContent = "Edit Account";
  editKeyInput.value = acc.key;
  accKey.value = acc.key;
  accKey.disabled = true;
  accEmail.value = acc.email;
  accImap.value = acc.imap_server;
  accWebmail.value = acc.webmail || "";
  accPassword.value = "";
  passwordHint.textContent = "Leave empty to keep existing password.";
  accPassword.required = false;
  submitBtn.textContent = "Save Changes";
  formError.classList.add("hidden");
  modal.classList.remove("hidden");
  accEmail.focus();
}

function closeModal() {
  modal.classList.add("hidden");
  formError.classList.add("hidden");
}

addBtn.addEventListener("click", openAddModal);
cancelBtn.addEventListener("click", closeModal);
document.querySelector(".modal-backdrop").addEventListener("click", closeModal);

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModal();
});

// --- Form submit ---

accountForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  formError.classList.add("hidden");
  submitBtn.disabled = true;
  submitBtn.textContent = "Connecting...";

  const isEdit = !!editKeyInput.value;
  const key = accKey.value.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");

  const body = {
    key: key,
    email: accEmail.value.trim(),
    imap_server: accImap.value.trim(),
    webmail: accWebmail.value.trim(),
  };
  if (accPassword.value) {
    body.password = accPassword.value;
  }

  try {
    let resp;
    if (isEdit) {
      resp = await authFetch(`${API}/config/accounts/${editKeyInput.value}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    } else {
      resp = await authFetch(`${API}/config/accounts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    }

    const data = await resp.json();
    if (resp.ok) {
      closeModal();
      loadAccounts();
    } else {
      formError.textContent = data.error || "Unknown error";
      formError.classList.remove("hidden");
    }
  } catch (e) {
    formError.textContent = "Backend not reachable";
    formError.classList.remove("hidden");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = isEdit ? "Save Changes" : "Add Account";
  }
});

// --- Poll interval ---

saveIntervalBtn.addEventListener("click", async () => {
  const interval = parseInt(pollInterval.value, 10);
  try {
    const resp = await authFetch(`${API}/config/poll-interval`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ interval }),
    });
    if (resp.ok) {
      saveIntervalBtn.textContent = "Saved!";
      setTimeout(() => { saveIntervalBtn.textContent = "Save"; }, 1500);
    }
  } catch (e) {
    alert("Failed to save");
  }
});

// --- Status ---

async function loadStatus() {
  try {
    const resp = await authFetch(`${API}/status`);
    if (resp.ok) {
      const data = await resp.json();
      const lastCheck = data.last_check
        ? new Date(data.last_check).toLocaleString("cs-CZ")
        : "never";
      statusInfo.textContent = `Unread: ${data.total_unread} | Last check: ${lastCheck} | Polling: ${data.polling ? "yes" : "idle"}`;
    } else {
      statusInfo.textContent = "Error connecting to backend";
    }
  } catch (e) {
    statusInfo.textContent = "Backend not running";
  }
}

// --- Init ---

loadAccounts();
loadStatus();
