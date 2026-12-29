"""Configuration and runtime path management for Antigravity Gemini Quota Monitor."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

APP_ID = "com.antigravity.quota"
APP_NAME = "Antigravity Quota"

DEFAULT_ACCOUNTS: list[str] = []

DEFAULT_POLL_INTERVAL_SECONDS = 180
SWITCH_LOGIN_TIMEOUT_SECONDS = 150


def get_config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    path = (Path(base) if base else Path.home() / ".config") / "agy-quota"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_runtime_dir() -> Path:
    xdg_runtime = os.environ.get("XDG_RUNTIME_DIR")
    if xdg_runtime and os.path.isdir(xdg_runtime):
        path = Path(xdg_runtime) / "agy-quota"
    else:
        path = Path(f"/tmp/agy-quota-{os.getuid()}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_icons_dir() -> Path:
    icons = get_runtime_dir() / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    return icons


def get_socket_path() -> Path:
    return get_runtime_dir() / "daemon.sock"


def get_panel_state_path() -> Path:
    return get_runtime_dir() / "panel_state.json"


def get_accounts_cache_path() -> Path:
    return get_config_dir() / "accounts_cache.json"


def get_config_file_path() -> Path:
    return get_config_dir() / "config.json"


def load_config() -> dict[str, Any]:
    cfg_path = get_config_file_path()
    default_cfg: dict[str, Any] = {
        "accounts": list(DEFAULT_ACCOUNTS),
        "poll_interval_seconds": DEFAULT_POLL_INTERVAL_SECONDS,
        "genmon_plugin_id": None,
        "agy_binary": find_agy_binary(),
    }
    if not cfg_path.exists():
        save_config(default_cfg)
        return default_cfg

    try:
        loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            merged = {**default_cfg, **loaded}
            if not isinstance(merged.get("accounts"), list):
                merged["accounts"] = list(DEFAULT_ACCOUNTS)
            if not merged.get("agy_binary") or not os.path.exists(str(merged["agy_binary"])):
                merged["agy_binary"] = find_agy_binary()
            return merged
    except (OSError, json.JSONDecodeError):
        pass
    return default_cfg


def save_config(cfg: dict[str, Any]) -> None:
    cfg_path = get_config_file_path()
    tmp_path = cfg_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, cfg_path)


def find_agy_binary() -> str:
    candidates = [
        str(Path.home() / ".local" / "bin" / "agy"),
        "/usr/local/bin/agy",
        "/usr/bin/agy",
    ]
    for path_dir in os.environ.get("PATH", "").split(os.pathsep):
        if path_dir:
            candidates.append(os.path.join(path_dir, "agy"))
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return "agy"
