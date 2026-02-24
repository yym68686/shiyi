const SETTINGS_KEY = "settings";
const QUEUE_KEY = "queue";

function $(id) {
  return document.getElementById(id);
}

function showStatus(text) {
  $("status").textContent = text;
}

async function load() {
  const data = await chrome.storage.local.get([SETTINGS_KEY, QUEUE_KEY]);
  const s = data[SETTINGS_KEY] || {};
  const q = Array.isArray(data[QUEUE_KEY]) ? data[QUEUE_KEY] : [];

  $("enabled").checked = s.enabled !== false;
  $("captureOnScroll").checked = s.captureOnScroll !== false;
  $("daemonUrl").value = s.daemonUrl || "http://127.0.0.1:17333";
  $("token").value = s.token || "";

  showStatus(`Queue: ${q.length} item(s)`);
}

async function save() {
  const enabled = $("enabled").checked;
  const captureOnScroll = $("captureOnScroll").checked;
  const daemonUrl = $("daemonUrl").value.trim();
  const token = $("token").value.trim();

  await chrome.storage.local.set({
    [SETTINGS_KEY]: { enabled, captureOnScroll, daemonUrl, token },
  });
  await load();
  showStatus("Saved.\n" + $("status").textContent);
}

async function flush() {
  showStatus("Flushing queue...");
  const r = await chrome.runtime.sendMessage({ type: "SHIYI_FLUSH" });
  await load();
  if (r?.ok) return;
  showStatus(`Flush failed: ${r?.error || "unknown"}`);
}

$("save").addEventListener("click", () => void save());
$("flush").addEventListener("click", () => void flush());

load().catch((e) => showStatus(String(e)));
