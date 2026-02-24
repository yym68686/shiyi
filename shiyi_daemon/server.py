from __future__ import annotations

import json
import hashlib
import logging
import os
import re
import signal
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from shiyi_daemon.canonicalize import CanonicalizeRules, canonicalize_url
from shiyi_daemon.config import Config
from shiyi_daemon.storage import EventRecord, ItemRecord, append_event, write_item


logger = logging.getLogger("shiyi")


def _utc_now() -> datetime:
    return datetime.now(tz=UTC)


def _parse_dt(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        return _utc_now()
    s = value.strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)
    except Exception:
        return _utc_now()


def _domain_from_url(url: str) -> str:
    try:
        p = urlsplit(url)
        return (p.hostname or "").lower()
    except Exception:
        return ""


def _safe_str(value: Any, max_len: int = 10_000) -> str:
    if value is None:
        return ""
    s = str(value)
    if len(s) > max_len:
        s = s[:max_len]
    return s


def _title_from_text(text: str) -> str:
    if not text:
        return ""
    first = text.strip().splitlines()[0].strip()
    first = re.sub(r"\s+", " ", first)
    if not first:
        return ""
    return first[:80] + ("…" if len(first) > 80 else "")


def _is_supported_web_url(url: str) -> bool:
    try:
        p = urlsplit(url)
    except Exception:
        return False
    scheme = (p.scheme or "").lower()
    return scheme in {"http", "https"}


class _IngestService:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._blacklist_domains = tuple(d.strip().lower() for d in cfg.blacklist.domains if str(d).strip())
        self._blacklist_url_prefixes = tuple(str(p) for p in cfg.blacklist.url_prefixes if str(p).strip())
        self._blacklist_regex = []
        for pat in cfg.blacklist.regex:
            try:
                self._blacklist_regex.append(re.compile(str(pat)))
            except re.error:
                continue

        self._canonical_rules = CanonicalizeRules(
            drop_fragment=True,
            remove_params=cfg.canonical.remove_params,
            remove_param_prefixes=cfg.canonical.remove_param_prefixes,
        )

    def is_blacklisted(self, url: str, domain: str) -> bool:
        d = (domain or "").lower()
        for banned in self._blacklist_domains:
            if not banned:
                continue
            if d == banned or d.endswith("." + banned):
                return True
        for prefix in self._blacklist_url_prefixes:
            if url.startswith(prefix):
                return True
        for rx in self._blacklist_regex:
            if rx.search(url):
                return True
        return False

    def ingest(self, payload: dict[str, Any]) -> dict[str, Any]:
        captured_at = _parse_dt(payload.get("at"))
        url = _safe_str(payload.get("url"), max_len=10_000)
        if not _is_supported_web_url(url):
            logger.info("ignore unsupported_scheme url=%r", url)
            return {"ok": True, "ignored": True, "reason": "unsupported_scheme", "url": url}
        title = _safe_str(payload.get("title"), max_len=1_000)
        referrer = _safe_str(payload.get("referrer"), max_len=10_000)
        lang = _safe_str(payload.get("lang"), max_len=64) or "unknown"
        extraction = _safe_str(payload.get("extraction"), max_len=64) or "unknown"
        status_hint = _safe_str(payload.get("status_hint"), max_len=64)
        hint_tokens = {t.strip().lower() for t in status_hint.split(",") if t.strip()}
        client_kind = _safe_str(payload.get("client_kind"), max_len=64)

        canonical_url = canonicalize_url(url, self._canonical_rules)
        domain = _domain_from_url(canonical_url or url)
        page_id = hashlib.sha256((canonical_url or url).encode("utf-8")).hexdigest()

        blacklisted = self.is_blacklisted(canonical_url or url, domain)
        text = _safe_str(payload.get("text"), max_len=self.cfg.storage.max_text_chars * 2)
        if blacklisted:
            text = ""

        truncated = False
        if len(text) > self.cfg.storage.max_text_chars:
            text = text[: self.cfg.storage.max_text_chars]
            truncated = True

        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"\n{3,}", "\n\n", text).strip()

        if not title and text:
            title = _title_from_text(text)

        non_empty_lines = 0
        if text:
            non_empty_lines = sum(1 for ln in text.splitlines() if ln.strip())

        if blacklisted:
            status = "blacklisted"
        elif "no_access" in hint_tokens:
            status = "no_access"
        elif "timeout" in hint_tokens:
            status = "timeout"
        elif not (text.strip()):
            status = "empty_text"
        else:
            if non_empty_lines < int(self.cfg.storage.min_text_lines):
                status = "too_short"
            else:
                status = "ok"

        item = ItemRecord(
            id=page_id,
            captured_at=captured_at,
            url=url,
            canonical_url=canonical_url,
            title=title,
            domain=domain,
            referrer=referrer,
            extraction=extraction,
            lang=lang,
            text=text,
            text_chars=len(text),
            status=status,
            truncated=truncated,
        )

        item_path = None
        if status == "ok":
            item_path = write_item(self.cfg.storage.root, item)
            logger.info(
                "stored lines=%d chars=%d domain=%s extraction=%s kind=%s id=%s canonical_url=%r",
                non_empty_lines,
                len(text),
                domain,
                extraction,
                client_kind,
                page_id[:12],
                canonical_url[:500],
            )
        else:
            logger.warning(
                "not_stored status=%s lines=%d chars=%d domain=%s extraction=%s kind=%s url=%r canonical_url=%r",
                status,
                non_empty_lines,
                len(text),
                domain,
                extraction,
                client_kind,
                url[:500],
                canonical_url[:500],
            )
        ev_type = "capture" if client_kind == "scroll" else "visit"
        ev = EventRecord(
            at=captured_at,
            type=ev_type,
            id=page_id,
            url=url,
            canonical_url=canonical_url,
            domain=domain,
            title=title,
            status=status,
        )
        append_event(self.cfg.storage.root, ev)

        result = {
            "ok": True,
            "id": page_id,
            "status": status,
        }
        if item_path is not None:
            result["item_path"] = str(item_path)
        else:
            result["stored"] = False
        return result


def _json_response(handler: BaseHTTPRequestHandler, code: int, obj: dict[str, Any]) -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    try:
        handler.send_response(code)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        # Client disconnected (e.g. browser abort/timeout). The request may have already
        # been fully processed; don't crash the handler thread or spam stack traces.
        logger.debug("client_disconnected code=%s path=%r", code, getattr(handler, "path", ""))
        return


def _read_json(handler: BaseHTTPRequestHandler, max_bytes: int) -> dict[str, Any] | None:
    try:
        length = int(handler.headers.get("Content-Length") or "0")
    except ValueError:
        return None
    if length <= 0 or length > max_bytes:
        return None
    raw = handler.rfile.read(length)
    try:
        obj = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    return obj


def run_server(cfg: Config) -> None:
    logging.basicConfig(
        level=getattr(logging, os.environ.get("SHIYI_LOG_LEVEL", "WARNING").upper(), logging.WARNING),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    service = _IngestService(cfg)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path.rstrip("/") == "/health":
                return _json_response(self, 200, {"ok": True, "service": "shiyi", "time": _utc_now().isoformat()})
            return _json_response(self, 404, {"ok": False, "error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/ingest":
                return _json_response(self, 404, {"ok": False, "error": "not_found"})

            auth = self.headers.get("Authorization") or ""
            if auth != f"Bearer {cfg.server.token}":
                return _json_response(self, 401, {"ok": False, "error": "unauthorized"})

            payload = _read_json(self, cfg.server.max_request_bytes)
            if payload is None:
                return _json_response(self, 400, {"ok": False, "error": "bad_request"})

            if not isinstance(payload.get("url"), str) or not payload["url"].strip():
                return _json_response(self, 400, {"ok": False, "error": "missing_url"})

            try:
                result = service.ingest(payload)
            except Exception as e:
                return _json_response(self, 500, {"ok": False, "error": "ingest_failed", "detail": str(e)})

            return _json_response(self, 201, result)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.end_headers()

    httpd = ThreadingHTTPServer((cfg.server.host, cfg.server.port), Handler)

    def _shutdown(*_args: Any) -> None:
        httpd.shutdown()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    print(f"ShiYi daemon listening on http://{cfg.server.host}:{cfg.server.port}")
    print(f"Store: {cfg.storage.root}")
    httpd.serve_forever()
