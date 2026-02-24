from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from shiyi_daemon.config import (
    DEFAULT_PORT,
    DEFAULT_STORAGE_ROOT,
    Config,
    default_config_path,
    load_config,
    write_default_config,
)
from shiyi_daemon.storage import ensure_store_layout


LAUNCH_AGENT_LABEL = "com.shiyi.daemon"


@dataclass(frozen=True)
class ServiceInstallResult:
    plist_path: Path
    label: str
    target: str


def _launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def launch_agent_plist_path(label: str = LAUNCH_AGENT_LABEL) -> Path:
    return _launch_agents_dir() / f"{label}.plist"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True)


def _launchctl_available() -> bool:
    return bool(shutil_which("launchctl"))


def shutil_which(name: str) -> str | None:
    # avoid importing shutil just for which; keep minimal
    path = os.environ.get("PATH", "")
    for p in path.split(os.pathsep):
        cand = Path(p) / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def _launchctl_target() -> str:
    return f"gui/{os.getuid()}"


def _service_name(label: str) -> str:
    return f"{_launchctl_target()}/{label}"


def _render_plist(cfg: Config, config_path: Path, label: str) -> bytes:
    ensure_store_layout(cfg.storage.root)
    logs_dir = cfg.storage.root / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    # Ensure shiyi_daemon is importable for launchd even when running from a repo checkout.
    pkg_root = Path(__file__).resolve().parent.parent

    program = [
        sys.executable,
        "-m",
        "shiyi_daemon",
        "--config",
        str(config_path),
        "run",
    ]

    plist: dict[str, object] = {
        "Label": label,
        "ProgramArguments": program,
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "EnvironmentVariables": {
            "PYTHONUNBUFFERED": "1",
            "PYTHONPATH": str(pkg_root),
        },
        "StandardOutPath": str(logs_dir / "daemon.out.log"),
        "StandardErrorPath": str(logs_dir / "daemon.err.log"),
    }

    return plistlib.dumps(plist, fmt=plistlib.FMT_XML, sort_keys=False)


def install_launch_agent(
    *,
    config_path: Path | None = None,
    label: str = LAUNCH_AGENT_LABEL,
    force_config: bool = False,
    host: str = "127.0.0.1",
    port: int | None = None,
    storage_root: Path | None = None,
) -> ServiceInstallResult:
    if sys.platform != "darwin":
        raise RuntimeError("launchd service install is only supported on macOS")

    config_path = (config_path or default_config_path()).expanduser()
    if not config_path.exists() or force_config:
        write_default_config(
            config_path=config_path,
            storage_root=(storage_root or DEFAULT_STORAGE_ROOT).expanduser(),
            host=host,
            port=int(port) if port is not None else DEFAULT_PORT,
            force=True,
        )

    cfg = load_config(config_path)
    ensure_store_layout(cfg.storage.root)

    plist_path = launch_agent_plist_path(label)
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    plist_path.write_bytes(_render_plist(cfg, config_path, label))

    if not _launchctl_available():
        return ServiceInstallResult(plist_path=plist_path, label=label, target=_launchctl_target())

    target = _launchctl_target()

    # Best-effort idempotency across macOS versions.
    _run(["launchctl", "bootout", target, str(plist_path)])
    _run(["launchctl", "unload", "-w", str(plist_path)])

    r = _run(["launchctl", "bootstrap", target, str(plist_path)])
    if r.returncode != 0:
        # Fallback for older systems
        _run(["launchctl", "load", "-w", str(plist_path)])
    else:
        _run(["launchctl", "enable", _service_name(label)])
        _run(["launchctl", "kickstart", "-k", _service_name(label)])

    return ServiceInstallResult(plist_path=plist_path, label=label, target=target)


def uninstall_launch_agent(*, label: str = LAUNCH_AGENT_LABEL) -> Path:
    if sys.platform != "darwin":
        raise RuntimeError("launchd service uninstall is only supported on macOS")

    plist_path = launch_agent_plist_path(label)
    if _launchctl_available() and plist_path.exists():
        target = _launchctl_target()
        _run(["launchctl", "bootout", target, str(plist_path)])
        _run(["launchctl", "unload", "-w", str(plist_path)])
    try:
        plist_path.unlink()
    except FileNotFoundError:
        pass
    return plist_path


def service_status(*, label: str = LAUNCH_AGENT_LABEL) -> tuple[bool, str]:
    if sys.platform != "darwin":
        return (False, "unsupported_platform")
    if not _launchctl_available():
        return (False, "launchctl_not_found")
    r = _run(["launchctl", "print", _service_name(label)])
    if r.returncode != 0:
        return (False, (r.stderr or r.stdout or "").strip() or "not_loaded")
    return (True, r.stdout.strip())
