const DEFAULT_DAEMON_URL = "http://127.0.0.1:17333";
const SETTINGS_KEY = "settings";
const QUEUE_KEY = "queue";
const ALARM_NAME = "shiyi_flush";

const MAX_QUEUE_ITEMS = 100;
const MAX_QUEUE_TEXT_CHARS = 8000;
const FETCH_TIMEOUT_MS = 5000;

const recentByTab = new Map(); // tabId -> { url, atMs }

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isHttpUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch (_e) {
    return false;
  }
}

async function getSettings() {
  const data = await chrome.storage.local.get(SETTINGS_KEY);
  const s = data[SETTINGS_KEY] || {};
  return {
    enabled: s.enabled !== false,
    captureOnScroll: s.captureOnScroll !== false,
    daemonUrl: (s.daemonUrl || DEFAULT_DAEMON_URL).replace(/\/+$/, ""),
    token: s.token || "",
  };
}

async function setDefaultsIfMissing() {
  const data = await chrome.storage.local.get(SETTINGS_KEY);
  if (data[SETTINGS_KEY]) return;
  await chrome.storage.local.set({
    [SETTINGS_KEY]: { enabled: true, captureOnScroll: true, daemonUrl: DEFAULT_DAEMON_URL, token: "" },
  });
}

function shouldSkipDuplicate(tabId, url) {
  const now = Date.now();
  const prev = recentByTab.get(tabId);
  if (prev && prev.url === url && now - prev.atMs < 1500) return true;
  recentByTab.set(tabId, { url, atMs: now });
  return false;
}

function isTopFrame(details) {
  return details.frameId === 0;
}

async function sendToDaemon(settings, payload) {
  if (!settings.token) {
    console.warn("[shiyi] missing token; set it in extension options");
    return { ok: false, error: "missing_token" };
  }

  const controller = new AbortController();
  const t = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${settings.daemonUrl}/ingest`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${settings.token}`,
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!res.ok) {
      console.warn("[shiyi] ingest failed", res.status, payload?.url || "");
      return { ok: false, error: `http_${res.status}` };
    }
    let data = null;
    try {
      data = await res.json();
    } catch {
      // ignore
    }
    if (data?.ignored) {
      console.info("[shiyi] ignored", data?.reason || "", payload?.url || "");
    } else if (data?.stored === false || data?.status !== "ok") {
      console.info("[shiyi] not stored", data?.status || "", payload?.url || "");
    }
    return { ok: true, data };
  } catch (e) {
    console.warn("[shiyi] ingest fetch_failed", payload?.url || "");
    return { ok: false, error: "fetch_failed" };
  } finally {
    clearTimeout(t);
  }
}

function truncateForQueue(payload) {
  const p = { ...payload };
  if (typeof p.text === "string" && p.text.length > MAX_QUEUE_TEXT_CHARS) {
    p.text = p.text.slice(0, MAX_QUEUE_TEXT_CHARS);
    p.status_hint = p.status_hint || "truncated_in_queue";
  }
  return p;
}

async function enqueue(payload) {
  const data = await chrome.storage.local.get(QUEUE_KEY);
  const q = Array.isArray(data[QUEUE_KEY]) ? data[QUEUE_KEY] : [];
  q.push({ payload: truncateForQueue(payload), atMs: Date.now(), attempts: 0 });
  while (q.length > MAX_QUEUE_ITEMS) q.shift();
  await chrome.storage.local.set({ [QUEUE_KEY]: q });
}

async function flushQueue() {
  const settings = await getSettings();
  if (!settings.enabled) return;

  const data = await chrome.storage.local.get(QUEUE_KEY);
  const q = Array.isArray(data[QUEUE_KEY]) ? data[QUEUE_KEY] : [];
  if (q.length === 0) return;

  const next = [];
  let sent = 0;

  for (const item of q) {
    if (sent >= 5) {
      next.push(item);
      continue;
    }
    const r = await sendToDaemon(settings, item.payload);
    if (r.ok) {
      sent += 1;
      continue;
    }
    item.attempts = (item.attempts || 0) + 1;
    next.push(item);
    break; // daemon likely still down; stop early
  }

  await chrome.storage.local.set({ [QUEUE_KEY]: next });
}

async function collectFromTab(tabId, kind) {
  try {
    return await chrome.tabs.sendMessage(tabId, { type: "SHIYI_COLLECT", kind });
  } catch (_e) {
    return null;
  }
}

async function collectFromTabWithRetry(tabId, kind) {
  const delays = [0, 200, 500, 1000, 1500];
  let last = null;
  for (const d of delays) {
    if (d) await sleep(d);
    last = await collectFromTab(tabId, kind);
    if (last) return last;
  }
  return last;
}

async function fallbackFromTab(tabId, url) {
  try {
    const tab = await chrome.tabs.get(tabId);
    return {
      url: tab?.url || url || "",
      title: tab?.title || "",
      referrer: "",
      lang: "unknown",
      extraction: "none",
      text: "",
      status_hint: "no_access",
    };
  } catch (_e) {
    return {
      url: url || "",
      title: "",
      referrer: "",
      lang: "unknown",
      extraction: "none",
      text: "",
      status_hint: "no_access",
    };
  }
}

async function handleVisit(details, kind) {
  if (!isTopFrame(details)) return;
  const settings = await getSettings();
  if (!settings.enabled) return;

  const url = details.url || "";
  if (!url) return;
  if (!isHttpUrl(url)) return;
  if (details.tabId == null || details.tabId < 0) return;
  if (shouldSkipDuplicate(details.tabId, url)) return;

  if (kind === "history" || kind === "committed") {
    await sleep(750);
  }

  const at = new Date().toISOString();
  let collected = await collectFromTabWithRetry(details.tabId, kind);
  if (!collected || typeof collected !== "object") {
    console.warn("[shiyi] collect failed; fallback no_access", url);
    collected = await fallbackFromTab(details.tabId, url);
  }

  const payload = {
    at,
    url: collected.url || url,
    title: collected.title || "",
    referrer: collected.referrer || "",
    lang: collected.lang || "unknown",
    extraction: collected.extraction || "unknown",
    text: collected.text || "",
    status_hint: collected.status_hint || "",
    client_kind: kind,
  };

  const r = await sendToDaemon(settings, payload);
  if (!r.ok) {
    await enqueue(payload);
  }
}

async function handleIngestFromContent(collected, kind) {
  const settings = await getSettings();
  if (!settings.enabled) return { ok: false, error: "disabled" };
  if (kind === "scroll" && !settings.captureOnScroll) return { ok: false, error: "scroll_disabled" };

  const url = collected?.url || "";
  if (!url || !isHttpUrl(url)) return { ok: true, ignored: true, reason: "unsupported_scheme" };

  const payload = {
    at: new Date().toISOString(),
    url,
    title: collected?.title || "",
    referrer: collected?.referrer || "",
    lang: collected?.lang || "unknown",
    extraction: collected?.extraction || "unknown",
    text: collected?.text || "",
    status_hint: collected?.status_hint || "",
    client_kind: kind || "unknown",
  };

  const r = await sendToDaemon(settings, payload);
  if (!r.ok) await enqueue(payload);
  return r;
}

chrome.runtime.onInstalled.addListener(async () => {
  await setDefaultsIfMissing();
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 1 });
  void flushQueue();
});

chrome.runtime.onStartup?.addListener(() => {
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 1 });
  void flushQueue();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) void flushQueue();
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "SHIYI_INGEST") {
    const kind = msg.kind || "unknown";
    handleIngestFromContent(msg.payload, kind)
      .then((r) => sendResponse(r))
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
  if (msg.type === "SHIYI_FLUSH") {
    flushQueue()
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
  if (msg.type === "SHIYI_GET_QUEUE_LEN") {
    chrome.storage.local
      .get(QUEUE_KEY)
      .then((data) => {
        const q = Array.isArray(data[QUEUE_KEY]) ? data[QUEUE_KEY] : [];
        sendResponse({ ok: true, len: q.length });
      })
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true;
  }
});

chrome.webNavigation.onCommitted.addListener((details) => {
  void handleVisit(details, "committed");
});

chrome.webNavigation.onHistoryStateUpdated.addListener((details) => {
  void handleVisit(details, "history");
});
