const API = "http://127.0.0.1:5555";
const ALARM_NAME = "checkMail";
const POLL_MINUTES = 5;

const api = (typeof browser !== "undefined") ? browser : chrome;

let authToken = "";

// --- Auth token bootstrap ---

async function getAuthToken() {
  if (authToken) return authToken;

  // Try stored token first
  try {
    const stored = await api.storage.local.get("authToken");
    if (stored.authToken) {
      authToken = stored.authToken;
      // Verify it still works
      const resp = await fetch(`${API}/status`, {
        headers: { "Authorization": `Bearer ${authToken}` },
      });
      if (resp.ok) return authToken;
    }
  } catch (e) {}

  // Fetch fresh token from bootstrap endpoint
  try {
    const resp = await fetch(`${API}/auth-token`);
    if (resp.ok) {
      const data = await resp.json();
      authToken = data.token;
      await api.storage.local.set({ authToken });
      return authToken;
    }
  } catch (e) {}

  return "";
}

async function authHeaders() {
  const token = await getAuthToken();
  return { "Authorization": `Bearer ${token}` };
}

// --- Badge management ---

// Safari uses browserAction (MV2-style) even in MV3; Chrome uses action
const badgeAPI = (api.action && api.action.setBadgeText) ? api.action
              : (api.browserAction && api.browserAction.setBadgeText) ? api.browserAction
              : null;

let badgeDebounceTimer = null;

function updateBadge(count) {
  if (!badgeAPI) return;
  // Debounce badge updates (700ms like uBlock)
  if (badgeDebounceTimer) clearTimeout(badgeDebounceTimer);
  badgeDebounceTimer = setTimeout(async () => {
    try {
      await badgeAPI.setBadgeText({
        text: count > 0 ? String(count) : "",
      });
    } catch (e) { console.log("setBadgeText error:", e); }

    try {
      await badgeAPI.setBadgeBackgroundColor({ color: "#e74c3c" });
    } catch (e) {}
  }, 700);
}

// Set badge color on startup
(async () => {
  try {
    if (badgeAPI) {
      await badgeAPI.setBadgeBackgroundColor({ color: "#e74c3c" });
    }
  } catch (e) {}
})();

// --- Mail checking ---

async function checkMail() {
  try {
    const headers = await authHeaders();
    if (!headers.Authorization.includes(" ")) return;

    const resp = await fetch(`${API}/status`, { headers });
    if (!resp.ok) {
      if (resp.status === 401) {
        // Token expired, clear and retry next cycle
        authToken = "";
        await api.storage.local.remove("authToken");
      }
      return;
    }

    const data = await resp.json();
    const totalUnread = data.total_unread || 0;

    // Store in extension storage for popup to read instantly
    await api.storage.local.set({
      cachedStatus: data,
      lastBackgroundCheck: new Date().toISOString(),
    });

    updateBadge(totalUnread);
  } catch (err) {
    console.error("Mail check failed:", err);
  }
}

// --- Alarms-based polling (survives service worker suspension) ---

// Register alarm
api.alarms.create(ALARM_NAME, { periodInMinutes: POLL_MINUTES });

// Listen for alarm
api.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    checkMail();
  }
});

// Initial check on startup
checkMail();

// --- Message listener for popup/options communication ---

if (api.runtime && api.runtime.onMessage) {
  api.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg.action === "refresh") {
      (async () => {
        try {
          const headers = await authHeaders();
          const resp = await fetch(`${API}/refresh`, {
            method: "POST",
            headers,
          });
          if (!resp.ok) {
            sendResponse({ ok: false });
            return;
          }
          const data = await resp.json();
          // Refresh is now synchronous — backend returns when polling is done
          await checkMail();
          sendResponse({ ok: true, data });
        } catch (e) {
          sendResponse({ ok: false });
        }
      })();
      return true; // keep message channel open for async response
    }

    if (msg.action === "updateBadge") {
      updateBadge(msg.count || 0);
      sendResponse({ ok: true });
      return false;
    }

    if (msg.action === "getToken") {
      (async () => {
        const token = await getAuthToken();
        sendResponse({ token });
      })();
      return true;
    }

    if (msg.action === "clearToken") {
      authToken = "";
      api.storage.local.remove("authToken");
      sendResponse({ ok: true });
      return true;
    }
  });
}
