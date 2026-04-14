const content = document.getElementById("content");
const badge = document.getElementById("badge");
const status = document.getElementById("status");
const refreshBtn = document.getElementById("refreshBtn");

const API = "http://127.0.0.1:5555";
const api = (typeof browser !== "undefined") ? browser : chrome;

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

// --- Helpers ---

function timeAgo(isoDate) {
  if (!isoDate) return "";
  const now = new Date();
  const then = new Date(isoDate);
  const diff = Math.floor((now - then) / 1000);
  if (diff < 60) return "now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h`;
  if (diff < 604800) return `${Math.floor(diff / 86400)}d`;
  return then.toLocaleDateString("cs-CZ", { day: "numeric", month: "short" });
}

function esc(str) {
  const div = document.createElement("div");
  div.textContent = str || "";
  return div.innerHTML;
}

function safeUrl(url) {
  if (!url) return "";
  try {
    const u = new URL(url);
    if (u.protocol === "https:" || u.protocol === "http:") return url;
  } catch (e) {}
  return "";
}

// --- Delete ---

function deleteEmail(accountKey, uid, el) {
  el.style.opacity = "0.3";
  el.style.pointerEvents = "none";
  authFetch(`${API}/email/${accountKey}/${uid}`, { method: "DELETE" })
    .then(r => r.json())
    .then(data => {
      if (data.status === "deleted") {
        el.style.transition = "height 0.2s, padding 0.2s, opacity 0.2s";
        el.style.height = "0";
        el.style.padding = "0 16px";
        el.style.overflow = "hidden";
        setTimeout(() => { el.remove(); updateBadgeCount(); }, 250);
      } else {
        el.style.opacity = "1";
        el.style.pointerEvents = "auto";
      }
    })
    .catch(() => {
      el.style.opacity = "1";
      el.style.pointerEvents = "auto";
    });
}

function updateBadgeCount() {
  const items = content.querySelectorAll(".email-item");
  const count = items.length;
  badge.textContent = count;
  badge.className = count > 0 ? "badge" : "badge zero";
  // Sync toolbar badge via background
  api.runtime.sendMessage({ action: "updateBadge", count });
}

// --- Render ---

function render(data) {
  const emails = data.emails || [];
  const accounts = data.accounts || {};
  const total = emails.length;

  badge.textContent = total;
  badge.className = total > 0 ? "badge" : "badge zero";

  const groups = {};
  for (const [key, acc] of Object.entries(accounts)) {
    groups[key] = {
      label: acc.email,
      webmail: "",
      unread: acc.unread || 0,
      error: acc.error,
      emails: [],
    };
  }

  for (const em of emails) {
    if (!groups[em.account]) {
      groups[em.account] = {
        label: em.account_email,
        webmail: em.webmail,
        unread: 0,
        error: false,
        emails: [],
      };
    }
    groups[em.account].webmail = safeUrl(em.webmail);
    groups[em.account].emails.push(em);
  }

  if (Object.keys(groups).length === 0) {
    content.innerHTML = '<div class="empty">No accounts configured</div>';
    return;
  }

  let html = "";
  for (const [key, group] of Object.entries(groups)) {
    const countClass = group.unread > 0 ? "count active" : "count";
    const errorHtml = group.error
      ? `<div class="account-error">Connection error</div>`
      : "";

    const webmailUrl = safeUrl(group.webmail);
    html += `
      <div class="account-group">
        <div class="account-header" data-webmail="${esc(webmailUrl)}">
          <span>${esc(group.label)}</span>
          <span class="${countClass}">${group.unread}</span>
        </div>
        ${errorHtml}`;

    for (const em of group.emails) {
      const emWebmail = safeUrl(em.webmail);
      html += `
        <div class="email-item" data-account="${esc(em.account)}" data-uid="${esc(em.uid || '')}">
          <div class="email-main" data-webmail="${esc(emWebmail)}">
            <div class="email-row">
              <span class="email-from">${esc(em.from_name)}</span>
              <span class="email-date">${timeAgo(em.date)}</span>
            </div>
            <div class="email-subject">${esc(em.subject)}</div>
            ${em.snippet ? `<div class="email-snippet">${esc(em.snippet)}</div>` : ""}
          </div>
          <button class="btn-delete" title="Smazat">&times;</button>
        </div>`;
    }

    html += "</div>";
  }

  content.innerHTML = html;

  // Open webmail on click
  content.querySelectorAll(".email-main").forEach((el) => {
    el.addEventListener("click", () => {
      const url = safeUrl(el.dataset.webmail);
      if (url) {
        api.tabs.create({ url });
      }
    });
  });

  // Open webmail on account header click
  content.querySelectorAll(".account-header").forEach((el) => {
    el.addEventListener("click", () => {
      const url = safeUrl(el.dataset.webmail);
      if (url) {
        api.tabs.create({ url });
      }
    });
  });

  // Delete button
  content.querySelectorAll(".btn-delete").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const item = btn.closest(".email-item");
      const accountKey = item.dataset.account;
      const uid = item.dataset.uid;
      if (uid) {
        deleteEmail(accountKey, uid, item);
      }
    });
  });

  if (data.last_check) {
    status.textContent = `Last check: ${new Date(data.last_check).toLocaleTimeString("cs-CZ")}`;
  }
}

// --- Data loading ---

async function loadData() {
  // Try cached data from background first (instant popup open)
  try {
    const stored = await api.storage.local.get("cachedStatus");
    if (stored.cachedStatus) {
      render(stored.cachedStatus);
    }
  } catch (e) {}

  // Then fetch fresh data
  try {
    const resp = await authFetch(`${API}/status`);
    if (resp.ok) {
      const data = await resp.json();
      render(data);
    } else if (resp.status === 401) {
      content.innerHTML = '<div class="error">Auth error — restart backend</div>';
      status.textContent = "";
    }
  } catch (e) {
    // If we already rendered cached data, keep it; otherwise show error
    if (!content.querySelector(".account-group")) {
      content.innerHTML = '<div class="error">Backend not running (127.0.0.1:5555)</div>';
      status.textContent = "";
    }
  }
}

loadData();

// --- Refresh button ---

refreshBtn.addEventListener("click", () => {
  refreshBtn.classList.add("spinning");
  refreshBtn.disabled = true;
  status.textContent = "Refreshing...";

  api.runtime.sendMessage({ action: "refresh" }, (resp) => {
    refreshBtn.classList.remove("spinning");
    refreshBtn.disabled = false;
    if (resp?.ok) {
      loadData();
    } else {
      status.textContent = "Refresh failed";
    }
  });
});
