from __future__ import annotations

import argparse
import sys
from pathlib import Path

from shiyi_daemon.config import (
    DEFAULT_PORT,
    DEFAULT_STORAGE_ROOT,
    default_config_path,
    load_config,
    write_default_config,
)
from shiyi_daemon.server import run_server
from shiyi_daemon.service import install_launch_agent, service_status, uninstall_launch_agent
from shiyi_daemon.storage import ensure_store_layout, prune_store


def _cmd_init(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser() if args.config else default_config_path()
    storage_root = Path(args.root).expanduser() if args.root else DEFAULT_STORAGE_ROOT

    write_default_config(
        config_path=config_path,
        storage_root=storage_root,
        host=args.host,
        port=args.port,
        force=args.force,
    )

    cfg = load_config(config_path)
    ensure_store_layout(cfg.storage.root)

    print("ShiYi initialized:")
    print(f"- Config: {config_path}")
    print(f"- Store : {cfg.storage.root}")
    print(f"- Daemon: http://{cfg.server.host}:{cfg.server.port}")
    print(f"- Token : {cfg.server.token}")
    print("Next:")
    print("  python3 -m shiyi_daemon run")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = load_config(config_path)
    ensure_store_layout(cfg.storage.root)
    run_server(cfg)
    return 0


def _cmd_prune(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser() if args.config else default_config_path()
    cfg = load_config(config_path)
    deleted = prune_store(cfg.storage.root, cfg.retention.keep_days)
    print(f"Pruned {deleted} file(s).")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser() if args.config else default_config_path()
    print(f"Config: {config_path}")
    cfg = load_config(config_path)
    print(f"Store : {cfg.storage.root}")
    print(f"Daemon: http://{cfg.server.host}:{cfg.server.port}")
    print(f"Keep days: {cfg.retention.keep_days}")
    return 0


def _cmd_service_install(args: argparse.Namespace) -> int:
    config_path = Path(args.config).expanduser() if args.config else default_config_path()
    storage_root = Path(args.root).expanduser() if args.root else DEFAULT_STORAGE_ROOT
    result = install_launch_agent(
        config_path=config_path,
        force_config=args.force_config,
        host=args.host,
        port=args.port,
        storage_root=storage_root,
    )

    cfg = load_config(config_path)
    print("ShiYi service installed (launchd):")
    print(f"- Plist : {result.plist_path}")
    print(f"- Label : {result.label}")
    print(f"- Target: {result.target}")
    print(f"- Store : {cfg.storage.root}")
    print(f"- Daemon: http://{cfg.server.host}:{cfg.server.port}")
    print(f"- Token : {cfg.server.token}")
    return 0


def _cmd_service_uninstall(args: argparse.Namespace) -> int:
    plist_path = uninstall_launch_agent()
    print("ShiYi service removed:")
    print(f"- Plist : {plist_path}")
    return 0


def _cmd_service_status(args: argparse.Namespace) -> int:
    ok, out = service_status()
    if ok:
        print(out)
        return 0
    print(out)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shiyi_daemon", description="ShiYi local ingest daemon")
    parser.add_argument("--config", help="Path to config.toml (default: ~/.config/shiyi/config.toml)")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Create default config + store layout")
    p_init.add_argument("--root", help=f"Store root (default: {DEFAULT_STORAGE_ROOT})")
    p_init.add_argument("--host", default="127.0.0.1", help="Listen host (default: 127.0.0.1)")
    p_init.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Listen port (default: {DEFAULT_PORT})")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config")
    p_init.set_defaults(func=_cmd_init)

    p_run = sub.add_parser("run", help="Run the ingest daemon")
    p_run.set_defaults(func=_cmd_run)

    p_prune = sub.add_parser("prune", help="Delete items/events older than keep_days")
    p_prune.set_defaults(func=_cmd_prune)

    p_doc = sub.add_parser("doctor", help="Print resolved config + basic checks")
    p_doc.set_defaults(func=_cmd_doctor)

    p_service = sub.add_parser("service", help="Manage macOS launchd service")
    service_sub = p_service.add_subparsers(dest="service_cmd", required=True)

    p_s_install = service_sub.add_parser("install", help="Install + start launchd service (macOS)")
    p_s_install.add_argument("--root", help=f"Store root (default: {DEFAULT_STORAGE_ROOT})")
    p_s_install.add_argument("--host", default="127.0.0.1", help="Listen host (default: 127.0.0.1)")
    p_s_install.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Listen port (default: {DEFAULT_PORT})")
    p_s_install.add_argument("--force-config", action="store_true", help="Overwrite config file")
    p_s_install.set_defaults(func=_cmd_service_install)

    p_s_uninstall = service_sub.add_parser("uninstall", help="Stop + remove launchd service (macOS)")
    p_s_uninstall.set_defaults(func=_cmd_service_uninstall)

    p_s_status = service_sub.add_parser("status", help="Show launchd service status (macOS)")
    p_s_status.set_defaults(func=_cmd_service_status)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
