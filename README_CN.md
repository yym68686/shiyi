# 拾遗（ShiYi）

[英文](./README.md) | [中文](./README_CN.md)

面向 **Agent/终端检索** 的本地网页记忆库：浏览器自动记录访问过的网页，将“可读文本 + 元数据”落盘为纯文本文件，直接用系统命令（`grep`/`find`/`mdfind`）搜索。

## 快速开始（macOS + Chrome/Edge）

### 1) 初始化配置与数据目录

```bash
python3 -m shiyi_daemon init
```

默认：
- 数据目录：`~/ShiYi`
- 配置文件：`~/.config/shiyi/config.toml`
- 监听地址：`127.0.0.1:17333`

### 2) 启动本地接收端（daemon）

```bash
python3 -m shiyi_daemon run
```

如果你不希望每次都手动启动（推荐），可安装为 **macOS 登录自启服务**：

```bash
python3 -m shiyi_daemon service install
python3 -m shiyi_daemon service status
```

卸载服务：

```bash
python3 -m shiyi_daemon service uninstall
```

### 3) 安装浏览器扩展

1. 打开 `chrome://extensions`
2. 打开开发者模式
3. 选择“加载已解压的扩展程序”，选择本仓库的 `extension/` 目录
4. 打开扩展的 Options 页面，填写：
   - Daemon URL：`http://127.0.0.1:17333`
   - Token：复制 `~/.config/shiyi/config.toml` 里的 `server.token`

完成后开始正常浏览网页，访问会自动落盘到 `~/ShiYi/items/`。
如果抽取到的正文过短（默认：少于 3 行非空文本），则只记录 visit 事件，不生成 item 文件。

## 安装为命令（可选）

如果你希望用 `shiyi-daemon` 命令而不是 `python3 -m ...`，可以在本仓库根目录执行：

```bash
python3 -m pip install -e .
```

## 终端检索范式（无需额外工具）

### 全文关键词
```bash
grep -RIn "关键词" ~/ShiYi/items
```

### 限定最近 N 天（按最后写入时间）
```bash
find ~/ShiYi/items -type f -name '*.md' -mtime -7 -print0 | xargs -0 grep -n "关键词"
```

### 按域名过滤再搜内容
```bash
grep -RIl '^domain: example.com$' ~/ShiYi/items | xargs grep -n "关键词"
```

### 用 Spotlight（系统自带，可选）
```bash
mdfind -onlyin ~/ShiYi "关键词"
```

## 数据格式

- `~/ShiYi/items/YYYY/MM/DD/<id>.md`：同一天内每个 `canonical_url` 最多 1 个 item（多次访问覆盖为当天最新；跨天保留历史）
- `~/ShiYi/events/YYYY/MM/DD.logfmt`：每日事件追加日志（logfmt，一行一个 visit）
说明：默认只记录 `http/https` 页面，类似 `chrome://...` 这类内部页面会被忽略。

常见 `status`：
- `ok`：抽取到正文文本
- `empty_text`：可访问但未抽取到正文（或几乎为空）
- `too_short`：正文非空但行数不足（默认少于 3 行），不写入 item
- `no_access`：浏览器限制无法注入/读取正文（如部分内部页面）
- `blacklisted`：命中黑名单（不写入 item）

## 黑名单/留存

编辑配置文件 `~/.config/shiyi/config.toml`：
- `blacklist.domains / url_prefixes / regex`
- `retention.keep_days`
- `storage.min_text_lines`（默认 3：少于 3 行非空正文则不生成 item）

修改后重启 daemon 生效。

## 调试日志

daemon 默认只输出 `WARNING` 级别日志（例如 `too_short/no_access` 导致未写入 item）。
如需看到每次成功写入的日志，可用：

```bash
SHIYI_LOG_LEVEL=INFO python3 -m shiyi_daemon run
```

## 手工验证（无需扩展）

```bash
TOKEN="$(python3 - <<'PY'\nfrom pathlib import Path\nimport tomllib\np=Path.home()/'.config'/'shiyi'/'config.toml'\nprint(tomllib.loads(p.read_text())['server']['token'])\nPY\n)"
curl -sS -X POST "http://127.0.0.1:17333/ingest" \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{"at":"2026-02-09T00:00:00Z","url":"https://example.com","title":"Example","referrer":"","lang":"en","extraction":"manual","text":"hello"}'
```
