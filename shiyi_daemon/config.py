from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

import tomllib

from shiyi_daemon.canonicalize import DEFAULT_REMOVE_PARAMS, DEFAULT_REMOVE_PARAM_PREFIXES


DEFAULT_PORT = 17333
DEFAULT_STORAGE_ROOT = Path("~/ShiYi").expanduser()


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    token: str
    max_request_bytes: int


@dataclass(frozen=True)
class StorageConfig:
    root: Path
    max_text_chars: int
    min_text_lines: int


@dataclass(frozen=True)
class CanonicalConfig:
    remove_params: frozenset[str]
    remove_param_prefixes: tuple[str, ...]


@dataclass(frozen=True)
class BlacklistConfig:
    domains: tuple[str, ...]
    url_prefixes: tuple[str, ...]
    regex: tuple[str, ...]


@dataclass(frozen=True)
class RetentionConfig:
    keep_days: int


@dataclass(frozen=True)
class Config:
    server: ServerConfig
    storage: StorageConfig
    canonical: CanonicalConfig
    blacklist: BlacklistConfig
    retention: RetentionConfig


def default_config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "shiyi" / "config.toml"


def _expand_path(p: str) -> Path:
    return Path(os.path.expandvars(p)).expanduser()


def load_config(config_path: Path) -> Config:
    data = tomllib.loads(config_path.read_text(encoding="utf-8"))

    server = data.get("server", {})
    storage = data.get("storage", {})
    canonical = data.get("canonical", {})
    blacklist = data.get("blacklist", {})
    retention = data.get("retention", {})

    token = str(server.get("token") or "").strip()
    if not token:
        raise RuntimeError(f"Missing server.token in {config_path}")

    server_cfg = ServerConfig(
        host=str(server.get("host") or "127.0.0.1"),
        port=int(server.get("port") or DEFAULT_PORT),
        token=token,
        max_request_bytes=int(server.get("max_request_bytes") or 2_000_000),
    )

    storage_cfg = StorageConfig(
        root=_expand_path(str(storage.get("root") or str(DEFAULT_STORAGE_ROOT))),
        max_text_chars=int(storage.get("max_text_chars") or 200_000),
        min_text_lines=int(storage.get("min_text_lines") or 3),
    )

    canonical_cfg = CanonicalConfig(
        remove_params=frozenset(
            {str(x).lower() for x in (canonical.get("remove_params") or list(DEFAULT_REMOVE_PARAMS))}
        ),
        remove_param_prefixes=tuple(canonical.get("remove_param_prefixes") or list(DEFAULT_REMOVE_PARAM_PREFIXES)),
    )

    blacklist_cfg = BlacklistConfig(
        domains=tuple(blacklist.get("domains") or []),
        url_prefixes=tuple(blacklist.get("url_prefixes") or []),
        regex=tuple(blacklist.get("regex") or []),
    )

    retention_cfg = RetentionConfig(keep_days=int(retention.get("keep_days") or 90))

    return Config(
        server=server_cfg,
        storage=storage_cfg,
        canonical=canonical_cfg,
        blacklist=blacklist_cfg,
        retention=retention_cfg,
    )


def write_default_config(
    config_path: Path,
    storage_root: Path = DEFAULT_STORAGE_ROOT,
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    force: bool = False,
) -> None:
    config_path = config_path.expanduser()
    config_path.parent.mkdir(parents=True, exist_ok=True)

    if config_path.exists() and not force:
        return

    token = secrets.token_urlsafe(32)

    config_text = f"""# ShiYi config (TOML)

[server]
host = "{host}"
port = {int(port)}
token = "{token}"
max_request_bytes = 2000000

[storage]
root = "{storage_root.expanduser()}"
max_text_chars = 200000
# Only store item when extracted text has at least N non-empty lines.
min_text_lines = 3

[canonical]
# drop common tracking parameters
remove_params = [{", ".join(f'"{p}"' for p in sorted(DEFAULT_REMOVE_PARAMS))}]
remove_param_prefixes = [{", ".join(f'"{p}"' for p in DEFAULT_REMOVE_PARAM_PREFIXES)}]

[blacklist]
domains = []
url_prefixes = []
regex = []

[retention]
keep_days = 90
"""

    config_path.write_text(config_text, encoding="utf-8")
