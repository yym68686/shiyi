const MAX_TEXT_CHARS = 200000;
const CACHE_TTL_MS = 15000;
const SETTINGS_KEY = "settings";

let lastCache = null; // { url, atMs, payload }

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function cleanText(text) {
  if (!text) return "";
  let t = String(text).replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  t = t.replace(/[ \t]+\n/g, "\n").replace(/\n[ \t]+/g, "\n");
  t = t.replace(/\n{3,}/g, "\n\n");
  return t.trim();
}

function isXHost(hostname) {
  const host = (hostname || "").toLowerCase();
  return host === "x.com" || host.endsWith(".x.com") || host === "twitter.com" || host.endsWith(".twitter.com");
}

function isBadXTitle(title) {
  const t = (title || "").trim().toLowerCase();
  return t === "x" || t === "twitter";
}

function safeTitleFromText(text) {
  const firstLine = cleanText(text).split("\n")[0] || "";
  const t = firstLine.replace(/\s+/g, " ").trim();
  if (!t) return "";
  return t.length > 80 ? t.slice(0, 80) + "…" : t;
}

function stripClone(clone) {
  const selectorsToRemove = [
    "script",
    "style",
    "noscript",
    "nav",
    "header",
    "footer",
    "aside",
    "iframe",
    "img",
    "svg",
    "video",
    "canvas",
    "form",
    "input",
    "textarea",
    "select",
    "[role=\"navigation\"]",
    "[role=\"complementary\"]",
    "[aria-hidden=\"true\"]",
  ];
  for (const sel of selectorsToRemove) {
    clone.querySelectorAll(sel).forEach((el) => el.remove());
  }
  clone.querySelectorAll("[contenteditable]").forEach((el) => el.remove());
  return clone;
}

function xStatusIdFromPathname(pathname) {
  const p = String(pathname || "");
  const m = p.match(/\/status\/(\d+)/);
  return m ? m[1] : "";
}

function xHandleFromPathname(pathname) {
  const p = String(pathname || "");
  const m = p.match(/^\/([^/]+)\/status\/\d+/);
  if (!m) return "";
  const u = (m[1] || "").trim();
  if (!u || u.toLowerCase() === "i") return "";
  return "@" + u;
}

function extractXStatus(mainRoot, statusId) {
  const root = mainRoot || document.querySelector("main") || document.body;
  if (!root || !statusId) return null;

  const links = root.querySelectorAll(`a[href*="/status/${statusId}"]`);
  let article = null;
  for (const a of links) {
    const art = a.closest('article[data-testid="tweet"], article[role="article"], article');
    if (!art) continue;
    if (!art.querySelector('[data-testid="tweetText"]')) continue;
    article = art;
    break;
  }
  if (!article) {
    const articles = root.querySelectorAll('article[data-testid="tweet"], article[role="article"], article');
    for (const art of articles) {
      if (art.querySelector('[data-testid="tweetText"]')) {
        article = art;
        break;
      }
    }
  }
  if (!article) return null;

  const tweetTextEl = article.querySelector('[data-testid="tweetText"]');
  const tweetText = cleanText(tweetTextEl?.innerText || "");
  if (!tweetText) return null;

  const userNameEl = article.querySelector('[data-testid="User-Name"]');
  const userRaw = cleanText(userNameEl?.innerText || "");
  const userLines = userRaw ? userRaw.split("\n").map((s) => s.trim()).filter(Boolean) : [];

  let handle = "";
  for (const ln of userLines) {
    const m = ln.match(/@[A-Za-z0-9_]{1,30}/);
    if (m) {
      handle = m[0];
      break;
    }
  }
  if (!handle) handle = xHandleFromPathname(location.pathname);

  let displayName = "";
  for (const ln of userLines) {
    if (handle && ln.includes(handle)) continue;
    if (ln.startsWith("@")) continue;
    displayName = ln;
    break;
  }
  if (!displayName && userLines.length > 0 && handle) {
    const first = userLines[0];
    const i = first.indexOf(handle);
    if (i > 0) displayName = first.slice(0, i).trim();
  }

  const timeEl = article.querySelector("time");
  const dt = (timeEl && timeEl.getAttribute("datetime")) || "";

  let authorLine = "";
  if (displayName && handle) authorLine = `${displayName} (${handle})`;
  else if (handle) authorLine = handle;
  else if (displayName) authorLine = displayName;
  else authorLine = "author: unknown";

  const timeLine = dt ? `tweet_at: ${dt}` : "tweet_at: unknown";
  const combined = cleanText(`${tweetText}\n\n${authorLine}\n${timeLine}`);

  return {
    extraction: "x_status",
    text: combined,
  };
}

function extractX(mainRoot) {
  const root = mainRoot || document.querySelector("main") || document.body;
  const statusId = xStatusIdFromPathname(location.pathname);
  if (statusId) {
    const st = extractXStatus(root, statusId);
    if (st) return st;
    return { extraction: "x_wait", text: "" };
  }

  const nodes = root ? root.querySelectorAll('[data-testid="tweetText"]') : [];
  if (!nodes || nodes.length === 0) return null;

  const seen = new Set();
  const parts = [];
  for (const n of nodes) {
    const t = cleanText(n.innerText || "");
    if (!t) continue;
    if (seen.has(t)) continue;
    seen.add(t);
    parts.push(t);
    if (parts.length >= 20) break;
  }

  if (parts.length === 0) return null;
  return {
    extraction: "x_tweetText",
    text: parts.join("\n\n"),
  };
}

function extractGeneric() {
  const url = location.href;
  const title = (document.title || "").replace(/\s+/g, " ").trim();
  const referrer = document.referrer || "";
  const lang =
    document.documentElement?.lang ||
    document.querySelector("html")?.getAttribute("lang") ||
    navigator.language ||
    "unknown";

  const candidates = [];
  const main = document.querySelector("main") || document.querySelector('[role="main"]');
  if (main) candidates.push(main);

  const articles = Array.from(document.querySelectorAll("main article, [role=\"main\"] article, article")).slice(
    0,
    12
  );
  for (const a of articles) candidates.push(a);

  if (document.body) candidates.push(document.body);

  let bestText = "";
  let bestExtraction = "innerText";
  let bestTitle = title;

  for (const el of candidates) {
    try {
      const raw = el?.innerText || "";
      const t = cleanText(raw);
      if (t.length > bestText.length) {
        bestText = t;
        bestExtraction = el === document.body ? "innerText" : "heuristic";
      }
    } catch {
      // ignore
    }
  }

  // If title is empty, derive from content to make grep output more useful.
  if (!bestTitle && bestText) bestTitle = safeTitleFromText(bestText);

  return { url, title: bestTitle, referrer, lang, extraction: bestExtraction, text: bestText, status_hint: "" };
}

function extractOnce(kind) {
  const url = location.href;
  const titleRaw = (document.title || "").replace(/\s+/g, " ").trim();
  const referrer = document.referrer || "";
  const lang =
    document.documentElement?.lang ||
    document.querySelector("html")?.getAttribute("lang") ||
    navigator.language ||
    "unknown";

  const main = document.querySelector("main") || document.querySelector('[role="main"]') || document.body;

  if (isXHost(location.hostname)) {
    const x = extractX(main);
    if (x) {
      const finalTitle = !isBadXTitle(titleRaw) && titleRaw ? titleRaw : safeTitleFromText(x.text) || "";
      return {
        url,
        title: finalTitle,
        referrer,
        lang,
        extraction: x.extraction,
        text: x.text,
        status_hint:
          kind === "history"
            ? x.text
              ? "spa_history"
              : "spa_history,timeout"
            : x.text
              ? ""
              : "timeout",
      };
    }
  }

  // Generic: prefer the most "text-rich" root among main/article/body.
  let payload = extractGeneric();

  // If generic is still very short, try a stripped clone as a last resort.
  if ((payload.text || "").length < 60 && main && main !== document.body) {
    try {
      const cloned = stripClone(main.cloneNode(true));
      const t = cleanText(cloned.innerText || "");
      if (t.length > (payload.text || "").length) {
        payload = { ...payload, extraction: "stripped", text: t };
      }
    } catch {
      // ignore
    }
  }

  return payload;
}

async function extractWithWait(kind) {
  const url = location.href;
  const now = Date.now();
  const useCache = kind !== "scroll";
  if (useCache && lastCache && lastCache.url === url && now - lastCache.atMs < CACHE_TTL_MS) {
    return lastCache.payload;
  }

  const isX = isXHost(location.hostname);
  const scheduleMs = isX
    ? [0, 800, 1600, 3000, 5000, 8000, 12000]
    : kind === "history"
      ? [0, 500, 1000, 2000, 3500, 5500]
      : [0, 300, 700, 1500, 2500];

  const minChars = 80;
  let best = null;
  let lastDelay = 0;

  for (const delay of scheduleMs) {
    if (delay > lastDelay) await sleep(delay - lastDelay);
    lastDelay = delay;

    const p = extractOnce(kind);
    const pIsX = isX && typeof p?.extraction === "string" && p.extraction.startsWith("x_");
    const bestIsXBefore = isX && typeof best?.extraction === "string" && best.extraction.startsWith("x_");

    if (!best) {
      best = p;
    } else if (pIsX && !bestIsXBefore) {
      best = p;
    } else if (pIsX === bestIsXBefore && (p.text || "").length > (best.text || "").length) {
      best = p;
    }

    if (isX) {
      const bestIsX = typeof best?.extraction === "string" && best.extraction.startsWith("x_");
      if (bestIsX && (best.text || "").length > 0) break;
    } else {
      if ((best.text || "").length >= minChars) break;
    }
  }

  let status_hint = best?.status_hint || "";
  let text = best?.text || "";
  let truncated = false;
  if (text.length > MAX_TEXT_CHARS) {
    text = text.slice(0, MAX_TEXT_CHARS);
    truncated = true;
  }
  if (truncated) status_hint = status_hint ? `${status_hint},client_truncated` : "client_truncated";

  if (isX && !(typeof best?.extraction === "string" && best.extraction.startsWith("x_"))) {
    status_hint = status_hint ? `${status_hint},x_fallback` : "x_fallback";
  }

  const finalPayload = {
    url: best?.url || location.href,
    title: best?.title || "",
    referrer: best?.referrer || "",
    lang: best?.lang || "unknown",
    extraction: best?.extraction || "unknown",
    text,
    status_hint,
  };

  lastCache = { url: finalPayload.url, atMs: Date.now(), payload: finalPayload };
  return finalPayload;
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.type !== "SHIYI_COLLECT") return;
  if (window.top !== window) return;

  const kind = msg.kind || "unknown";
  extractWithWait(kind)
    .then(sendResponse)
    .catch(() => {
      sendResponse({
        url: location.href,
        title: "",
        referrer: "",
        lang: "unknown",
        extraction: "error",
        text: "",
        status_hint: "no_access",
      });
    });

  return true;
});

function isHttpPage() {
  return location.protocol === "http:" || location.protocol === "https:";
}

function fastFingerprint(text) {
  const t = String(text || "");
  const len = t.length;
  if (len === 0) return "0:0";

  let sample = t;
  if (len > 12000) {
    sample = t.slice(0, 6000) + "\n" + t.slice(-6000) + "\n" + String(len);
  }

  let h = 2166136261;
  for (let i = 0; i < sample.length; i++) {
    h ^= sample.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  h >>>= 0;
  return `${len}:${h.toString(16)}`;
}

function sendIngestToBackground(kind, payload) {
  try {
    const p = chrome.runtime.sendMessage({ type: "SHIYI_INGEST", kind, payload });
    if (p && typeof p.catch === "function") p.catch(() => {});
  } catch {
    // ignore
  }
}

function scheduleIdle(fn, timeoutMs = 2000) {
  if (typeof requestIdleCallback === "function") {
    requestIdleCallback(() => fn(), { timeout: timeoutMs });
    return;
  }
  setTimeout(fn, 0);
}

function setupScrollCapture() {
  if (window.top !== window) return;
  if (!isHttpPage()) return;

  const SCROLL_IDLE_MS = 1200;
  const SCROLL_MIN_INTERVAL_MS = 10000;

  let enabled = true;
  let timer = null;
  let lastSentAtMs = 0;
  let lastSentUrl = "";
  let lastSentFp = "";

  const updateEnabledFromSettings = (s) => {
    const obj = s || {};
    enabled = obj.enabled !== false && obj.captureOnScroll !== false;
  };

  const loadSettings = async () => {
    try {
      if (!chrome?.storage?.local) return;
      const data = await chrome.storage.local.get(SETTINGS_KEY);
      updateEnabledFromSettings(data?.[SETTINGS_KEY] || {});
    } catch {
      // ignore
    }
  };

  void loadSettings();

  if (chrome?.storage?.onChanged) {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local") return;
      const c = changes?.[SETTINGS_KEY];
      if (!c) return;
      updateEnabledFromSettings(c.newValue || {});
    });
  }

  const trigger = () => {
    if (!enabled) return;

    const now = Date.now();
    if (now - lastSentAtMs < SCROLL_MIN_INTERVAL_MS) return;
    if (document.visibilityState && document.visibilityState !== "visible") return;

    scheduleIdle(() => {
      if (!enabled) return;
      extractWithWait("scroll")
        .then((payload) => {
          const url = payload?.url || location.href;
          const fp = fastFingerprint(payload?.text || "");
          if (url === lastSentUrl && fp === lastSentFp) return;
          lastSentAtMs = Date.now();
          lastSentUrl = url;
          lastSentFp = fp;
          sendIngestToBackground("scroll", payload);
        })
        .catch(() => {});
    });
  };

  const onScroll = () => {
    if (!enabled) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(trigger, SCROLL_IDLE_MS);
  };

  window.addEventListener("scroll", onScroll, { passive: true });
}

setupScrollCapture();
