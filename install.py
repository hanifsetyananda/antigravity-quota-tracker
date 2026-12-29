#!/usr/bin/python3
"""Installer script: configures permissions, systemd user service, and XFCE4 top navbar widget."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agy_quota.config import load_config, save_config  # noqa: E402


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def setup_permissions() -> None:
    for script in [
        ROOT_DIR / "bin" / "agy-quota-daemon",
        ROOT_DIR / "bin" / "agy-quota-ctl",
        ROOT_DIR / "bin" / "agy-quota-genmon",
        ROOT_DIR / "agy_quota" / "browser_helper.py",
    ]:
        if script.exists() and os.access(script, os.W_OK):
            try:
                script.chmod(0o755)
            except OSError:
                pass


def _resolve_command_paths() -> tuple[str, str]:
    """Return (daemon_cmd, genmon_cmd), preferring /usr/bin wrappers when installed via .deb."""
    if str(ROOT_DIR).startswith("/usr/") and Path("/usr/bin/agy-quota-daemon").is_file():
        return "/usr/bin/agy-quota-daemon", "/usr/bin/agy-quota-genmon"
    return str(ROOT_DIR / "bin" / "agy-quota-daemon"), str(ROOT_DIR / "bin" / "agy-quota-genmon")


def setup_systemd_and_autostart() -> None:
    daemon_cmd, _genmon_cmd = _resolve_command_paths()

    # 1. Install systemd --user unit
    systemd_dir = Path.home() / ".config" / "systemd" / "user"
    systemd_dir.mkdir(parents=True, exist_ok=True)
    dst_unit = systemd_dir / "agy-quota.service"
    exec_start = (
        daemon_cmd
        if daemon_cmd.startswith("/usr/bin/")
        else f"/usr/bin/python3 {daemon_cmd}"
    )
    dst_unit.write_text(
        "[Unit]\n"
        "Description=Antigravity Gemini Quota Monitor Daemon (GTK3 + XFCE4 Panel)\n"
        "After=graphical-session.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        "Environment=DISPLAY=:0\n"
        f"ExecStart={exec_start}\n"
        "Restart=on-failure\n"
        "RestartSec=3\n\n"
        "[Install]\n"
        "WantedBy=default.target\n",
        encoding="utf-8",
    )

    # 2. Install XDG autostart .desktop entry for XFCE session
    autostart_dir = Path.home() / ".config" / "autostart"
    autostart_dir.mkdir(parents=True, exist_ok=True)
    desktop_entry = autostart_dir / "agy-quota.desktop"
    desktop_entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Antigravity Quota Tracker\n"
        "Comment=Menampilkan sisa kuota 5 Jam Gemini Antigravity di navbar XFCE\n"
        f"Exec={daemon_cmd}\n"
        "Icon=utilities-system-monitor\n"
        "Terminal=false\n"
        "Hidden=false\n"
        "X-GNOME-Autostart-enabled=true\n",
        encoding="utf-8",
    )

    if shutil.which("systemctl"):
        run_cmd(
            [
                "systemctl",
                "--user",
                "import-environment",
                "DISPLAY",
                "XAUTHORITY",
                "XDG_RUNTIME_DIR",
                "DBUS_SESSION_BUS_ADDRESS",
            ],
            check=False,
        )
        run_cmd(["systemctl", "--user", "daemon-reload"], check=False)
        run_cmd(["systemctl", "--user", "enable", "agy-quota.service"], check=False)
        run_cmd(["systemctl", "--user", "restart", "agy-quota.service"], check=False)


def register_xfce_panel_genmon() -> int | None:
    if not shutil.which("xfconf-query"):
        print("Peringatan: xfconf-query tidak ditemukan, lewati pendaftaran panel otomatis.")
        return None

    _daemon_cmd, genmon_cmd = _resolve_command_paths()

    # Inspect all existing panel properties
    res = run_cmd(["xfconf-query", "-c", "xfce4-panel", "-l", "-v"], check=False)
    if res.returncode != 0:
        print(f"Gagal membaca konfigurasi xfce4-panel: {res.stderr}")
        return None

    existing_ids: set[int] = set()
    matched_plugin_id: int | None = None

    for line in res.stdout.splitlines():
        m = re.match(r"^/plugins/plugin-(\d+)(?:/(\S+))?\s+(.*)$", line.strip())
        if not m:
            continue
        pid = int(m.group(1))
        prop = m.group(2)
        val = m.group(3).strip()
        existing_ids.add(pid)
        if prop == "command" and "agy-quota-genmon" in val:
            matched_plugin_id = pid

    plugin_id = matched_plugin_id if matched_plugin_id is not None else (max(existing_ids or {25}) + 1)

    # Set xfconf properties for our genmon instance (preserve user label on existing plugin)
    props = [
        (f"/plugins/plugin-{plugin_id}", "string", "genmon"),
        (f"/plugins/plugin-{plugin_id}/command", "string", genmon_cmd),
        (f"/plugins/plugin-{plugin_id}/update-period", "int", "2000"),
        (f"/plugins/plugin-{plugin_id}/enable-single-row", "bool", "true"),
        (f"/plugins/plugin-{plugin_id}/font", "string", "Fira Code Bold 9"),
    ]
    if matched_plugin_id is None:
        props.extend(
            [
                (f"/plugins/plugin-{plugin_id}/use-label", "bool", "false"),
                (f"/plugins/plugin-{plugin_id}/text", "string", ""),
            ]
        )
    for path, typ, val in props:
        run_cmd(
            ["xfconf-query", "-c", "xfce4-panel", "-p", path, "-n", "-t", typ, "-s", val],
            check=False,
        )

    # Also write ~/.config/xfce4/panel/genmon-<ID>.rc for older/dual-config compatibility
    panel_rc_dir = Path.home() / ".config" / "xfce4" / "panel"
    panel_rc_dir.mkdir(parents=True, exist_ok=True)
    rc_file = panel_rc_dir / f"genmon-{plugin_id}.rc"
    rc_file.write_text(
        f"Command={genmon_cmd}\n"
        "UseLabel=0\n"
        "Text=\n"
        "UpdatePeriod=2000\n"
        "Font=Fira Code Bold 9\n",
        encoding="utf-8",
    )

    # Read current /panels/panel-1/plugin-ids order
    ids_res = run_cmd(
        ["xfconf-query", "-c", "xfce4-panel", "-p", "/panels/panel-1/plugin-ids"],
        check=False,
    )
    current_order: list[int] = [
        int(x) for x in re.findall(r"\b\d+\b", ids_res.stdout)
        if not ids_res.stdout.strip().startswith("Value is an array")
    ]
    # Re-parse strictly line-by-line integers so header count isn't included
    parsed_order: list[int] = []
    for line in ids_res.stdout.splitlines():
        s = line.strip()
        if s.isdigit():
            parsed_order.append(int(s))
    if parsed_order:
        current_order = parsed_order

    if current_order and plugin_id not in current_order:
        # Insert right before systray (14) or pulseaudio (16) so it sits cleanly on the right navbar status zone
        insert_idx = len(current_order)
        for anchor in (14, 15, 16, 18, 19):
            if anchor in current_order:
                insert_idx = current_order.index(anchor)
                break
        current_order.insert(insert_idx, plugin_id)

        update_cmd = [
            "xfconf-query",
            "-c",
            "xfce4-panel",
            "-p",
            "/panels/panel-1/plugin-ids",
            "--force-array",
        ]
        for pid in current_order:
            update_cmd.extend(["-t", "int", "-s", str(pid)])
        run_cmd(update_cmd, check=False)

    # Save plugin_id in config so daemon can trigger instant refresh events
    cfg = load_config()
    cfg["genmon_plugin_id"] = plugin_id
    save_config(cfg)

    # Reload xfce4-panel so the new plugin appears immediately
    if shutil.which("xfce4-panel"):
        run_cmd(["xfce4-panel", "-r"], check=False)

    return plugin_id


def main() -> int:
    setup_permissions()
    cfg = load_config()
    save_config(cfg)
    plugin_id = register_xfce_panel_genmon()
    setup_systemd_and_autostart()
    print(json.dumps({"installed": True, "genmon_plugin_id": plugin_id, "config": cfg}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
