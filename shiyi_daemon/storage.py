from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path


_EVENT_LOCK = threading.Lock()
_ITEM_LOCK = threading.Lock()


def ensure_store_layout(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name in ("items", "events", "logs", "tmp"):
        (root / name).mkdir(parents=True, exist_ok=True)


def _safe_single_line(value: str) -> str:
    value = value.replace("\r", " ").replace("\n", " ").strip()
    return re.sub(r"\s+", " ", value)


def _safe_path_component(value: str, default: str = "unknown") -> str:
    value = (value or "").strip().lower()
    if not value:
        return default
    value = value.replace(os.sep, "_")
    value = value.replace("..", "_")
    value = re.sub(r"[^a-z0-9._-]+", "_", value)
    value = re.sub(r"_+", "_", value).strip("_")
    return value or default


def _logfmt_escape(value: str) -> str:
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{value}"'


def _logfmt_kv(key: str, value: str | int | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, int):
        return f"{key}={value}"
    v = str(value)
    if v == "":
        return f"{key}="
    if any(c.isspace() for c in v) or any(c in v for c in ['"', "\\", "="]):
        return f"{key}={_logfmt_escape(v)}"
    return f"{key}={v}"


@dataclass(frozen=True)
class ItemRecord:
    id: str
    captured_at: datetime
    url: str
    canonical_url: str
    title: str
    domain: str
    referrer: str
    extraction: str
    lang: str
    text: str
    text_chars: int
    status: str
    truncated: bool


@dataclass(frozen=True)
class EventRecord:
    at: datetime
    type: str
    id: str
    url: str
    canonical_url: str
    domain: str
    title: str
    status: str


def _day_path(dt: datetime) -> tuple[str, str, str]:
    dt = dt.astimezone(UTC)
    return (f"{dt.year:04d}", f"{dt.month:02d}", f"{dt.day:02d}")


def write_item(root: Path, item: ItemRecord) -> Path:
    # Keep only the latest item per canonical_url *within the same day*.
    # Store under items/YYYY/MM/DD so it's easy to list "what I read today".
    dt_local = item.captured_at.astimezone()
    y = f"{dt_local.year:04d}"
    m = f"{dt_local.month:02d}"
    d = f"{dt_local.day:02d}"
    day_dir = root / "items" / y / m / d
    day_dir.mkdir(parents=True, exist_ok=True)

    final_path = day_dir / f"{item.id}.md"
    tmp_path = root / "tmp" / f"{item.id}.md.tmp"

    title = _safe_single_line(item.title)
    url = _safe_single_line(item.url)
    canonical_url = _safe_single_line(item.canonical_url)
    domain = _safe_single_line(item.domain)
    referrer = _safe_single_line(item.referrer)
    extraction = _safe_single_line(item.extraction)
    lang = _safe_single_line(item.lang)
    status = _safe_single_line(item.status)

    truncated_line = "true" if item.truncated else "false"

    header = "\n".join(
        [
            "format: shiyi-item-v1",
            f"id: {item.id}",
            f"captured_at: {item.captured_at.astimezone(UTC).isoformat().replace('+00:00', 'Z')}",
            f"url: {url}",
            f"canonical_url: {canonical_url}",
            f"title: {title}",
            f"domain: {domain}",
            f"referrer: {referrer}",
            f"extraction: {extraction}",
            f"lang: {lang}",
            f"text_chars: {item.text_chars}",
            f"status: {status}",
            f"truncated: {truncated_line}",
            "---",
            f"# {title}" if title else "#",
            "",
        ]
    )

    body = item.text.rstrip() + "\n" if item.text else ""
    content = header + body

    with _ITEM_LOCK:
        if final_path.exists():
            existing_at = _read_item_captured_at(final_path)
            if existing_at is not None and existing_at >= item.captured_at:
                return final_path

        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, final_path)

    return final_path


def append_event(root: Path, ev: EventRecord) -> Path:
    y, m, d = _day_path(ev.at)
    events_dir = root / "events" / y / m
    events_dir.mkdir(parents=True, exist_ok=True)
    path = events_dir / f"{d}.logfmt"

    at = ev.at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    parts = [
        _logfmt_kv("at", at),
        _logfmt_kv("type", ev.type),
        _logfmt_kv("id", ev.id),
        _logfmt_kv("url", ev.url),
        _logfmt_kv("canonical_url", ev.canonical_url),
        _logfmt_kv("domain", ev.domain),
        _logfmt_kv("title", ev.title),
        _logfmt_kv("status", ev.status),
    ]
    line = " ".join(p for p in parts if p is not None) + "\n"

    with _EVENT_LOCK:
        with path.open("a", encoding="utf-8") as f:
            f.write(line)

    return path


def prune_store(root: Path, keep_days: int) -> int:
    if keep_days <= 0:
        return 0

    cutoff_dt = datetime.now(tz=UTC) - timedelta(days=keep_days)
    cutoff_ts = cutoff_dt.timestamp()
    deleted = 0

    def _prune_items(items_root: Path) -> None:
        nonlocal deleted
        if not items_root.exists():
            return

        for f in items_root.rglob("*.md"):
            try:
                if f.stat().st_mtime < cutoff_ts:
                    f.unlink()
                    deleted += 1
            except Exception:
                pass

        _prune_empty_dirs(items_root)

    def _prune_events(events_root: Path) -> None:
        nonlocal deleted
        if not events_root.exists():
            return
        for year_dir in sorted(events_root.iterdir()):
            if not year_dir.is_dir() or not year_dir.name.isdigit():
                continue
            for month_dir in sorted(year_dir.iterdir()):
                if not month_dir.is_dir() or not month_dir.name.isdigit():
                    continue
                for file in sorted(month_dir.glob("*.logfmt")):
                    try:
                        dt = datetime(int(year_dir.name), int(month_dir.name), int(file.stem), tzinfo=UTC)
                    except Exception:
                        continue
                    if dt >= cutoff_dt:
                        continue
                    try:
                        file.unlink()
                        deleted += 1
                    except Exception:
                        pass
                _rmtree_if_empty(month_dir)
            _rmtree_if_empty(year_dir)

    _prune_items(root / "items")
    _prune_events(root / "events")

    return deleted


def _rmtree_if_empty(path: Path) -> None:
    try:
        next(path.iterdir())
    except StopIteration:
        try:
            path.rmdir()
        except Exception:
            pass


def _prune_empty_dirs(root: Path) -> None:
    # Remove empty directories bottom-up.
    try:
        entries = list(root.rglob("*"))
    except Exception:
        return
    for p in sorted((e for e in entries if e.is_dir()), key=lambda x: len(str(x)), reverse=True):
        _rmtree_if_empty(p)


def _read_item_captured_at(path: Path) -> datetime | None:
    try:
        with path.open("r", encoding="utf-8") as f:
            for _ in range(50):
                line = f.readline()
                if not line:
                    break
                if line.startswith("---"):
                    break
                if line.startswith("captured_at:"):
                    value = line.split(":", 1)[1].strip()
                    if value.endswith("Z"):
                        value = value[:-1] + "+00:00"
                    dt = datetime.fromisoformat(value)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=UTC)
                    return dt.astimezone(UTC)
    except Exception:
        return None
    return None
