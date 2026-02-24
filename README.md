# ShiYi (拾遗)

[English](./README.md) | [Chinese](./README_CN.md)

Chinese README: `README_CN.md`.

ShiYi is a local web memory store for **agents / terminal search**: a browser extension records pages you visit, extracts readable text + metadata, and writes them as plain-text files on disk so you can search with system tools (`grep` / `find` / `mdfind`).

## Quick start (macOS + Chrome/Edge)

### 1) Initialize config and data directory

```bash
python3 -m shiyi_daemon init
```

Defaults:
- Store root: `~/ShiYi`
- Config file: `~/.config/shiyi/config.toml`
- Listen address: `127.0.0.1:17333`

### 2) Start the local ingest daemon

```bash
python3 -m shiyi_daemon run
```

If you don’t want to start it manually every time (recommended), install it as a **macOS login service**:

```bash
python3 -m shiyi_daemon service install
python3 -m shiyi_daemon service status
```

Uninstall the service:

```bash
python3 -m shiyi_daemon service uninstall
```

### 3) Install the browser extension

1. Open `chrome://extensions`
2. Enable Developer mode
3. Click “Load unpacked” and select this repo’s `extension/` directory
4. Open the extension Options page and set:
   - Daemon URL: `http://127.0.0.1:17333`
   - Token: copy `server.token` from `~/.config/shiyi/config.toml`

Then browse normally. Captures are written to `~/ShiYi/items/`.
If the extracted body text is too short (default: fewer than 3 non-empty lines), ShiYi only records a `visit` event and does not create an item file.

## Install as a command (optional)

If you’d like to use the `shiyi-daemon` command instead of `python3 -m ...`, run this in the repo root:

```bash
python3 -m pip install -e .
```

## Terminal search recipes (no extra tools)

### Full-text keyword
```bash
grep -RIn "keyword" ~/ShiYi/items
```

### Limit to last N days (by file mtime)
```bash
find ~/ShiYi/items -type f -name '*.md' -mtime -7 -print0 | xargs -0 grep -n "keyword"
```

### Filter by domain, then search
```bash
grep -RIl '^domain: example.com$' ~/ShiYi/items | xargs grep -n "keyword"
```

### Spotlight (built-in, optional)
```bash
mdfind -onlyin ~/ShiYi "keyword"
```

## Data format

- `~/ShiYi/items/YYYY/MM/DD/<id>.md`: at most 1 item per `canonical_url` per day (same-day revisits overwrite; cross-day history is kept)
- `~/ShiYi/events/YYYY/MM/DD.logfmt`: daily append-only event log (logfmt; one `visit` per line)

Note: by default only `http/https` pages are recorded; internal pages like `chrome://...` are ignored.

Common `status` values:
- `ok`: readable body text extracted
- `empty_text`: page accessible but extracted text is empty (or nearly empty)
- `too_short`: extracted text is non-empty but below the minimum line threshold (default: < 3), so no item file is written
- `no_access`: browser restrictions prevent injection / reading (e.g. some internal pages)
- `blacklisted`: matched blacklist (no item file)

## Blacklist / retention

Edit `~/.config/shiyi/config.toml`:
- `blacklist.domains / url_prefixes / regex`
- `retention.keep_days`
- `storage.min_text_lines` (default 3: fewer than 3 non-empty lines => no item)

Restart the daemon for changes to take effect.

## Debug logs

By default the daemon prints only `WARNING` logs (e.g. `too_short/no_access` resulting in no item).
To see logs for successful writes too:

```bash
SHIYI_LOG_LEVEL=INFO python3 -m shiyi_daemon run
```

## Manual verification (no extension)

```bash
TOKEN="$(python3 - <<'PY'\nfrom pathlib import Path\nimport tomllib\np=Path.home()/'.config'/'shiyi'/'config.toml'\nprint(tomllib.loads(p.read_text())['server']['token'])\nPY\n)"
curl -sS -X POST "http://127.0.0.1:17333/ingest" \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"at":"2026-02-09T00:00:00Z","url":"https://example.com","title":"Example","referrer":"","lang":"en","extraction":"manual","text":"hello"}'
```
