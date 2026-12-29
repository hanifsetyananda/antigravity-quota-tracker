"""Background GTK3 daemon managing Gemini quota polling, XFCE panel state, and multi-account OAuth switching."""

from __future__ import annotations

from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import threading
import time
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from .cli import AgyCliClient, AgyCliError  # noqa: E402
from .config import (  # noqa: E402
    SWITCH_LOGIN_TIMEOUT_SECONDS,
    get_accounts_cache_path,
    get_icons_dir,
    get_panel_state_path,
    get_socket_path,
    load_config,
)
from .parser import get_five_hour_percent  # noqa: E402
from .popup import QuotaPopupWindow  # noqa: E402
from .renderer import (  # noqa: E402
    render_panel_quota_icon,
    render_panel_spinner_frame,
    render_panel_spinner_frames,
)


class QuotaDaemon:
    SPINNER_TOTAL_FRAMES = 12

    def __init__(self) -> None:
        self.config = load_config()
        self.cli = AgyCliClient(agy_binary=str(self.config.get("agy_binary") or "agy"))
        self.icons_dir = get_icons_dir()
        self.spinner_paths = render_panel_spinner_frames(
            self.icons_dir, total_frames=self.SPINNER_TOTAL_FRAMES, size=28
        )

        self.accounts: list[str] = list(self.config.get("accounts") or [])
        self.accounts_cache: dict[str, Any] = self._load_accounts_cache()

        self.logged_in: bool = False
        self.active_email: str | None = None
        self.quota: dict[str, Any] | None = None
        self.error: str | None = None
        self.last_updated_local: str = "-"

        self.refreshing: bool = False
        self.switching_to: str | None = None
        self._switch_generation: int = 0
        self._login_proc: subprocess.Popen[str] | None = None

        self._spinner_frame: int = 0
        self._spinner_timer_id: int | None = None
        self._server_sock: socket.socket | None = None

        self.popup = QuotaPopupWindow(
            on_refresh=self.trigger_refresh,
            on_switch_account=self.trigger_switch_account,
            on_cancel_switch=self.cancel_switch,
        )

    # ------------------------------------------------------------------
    # Persistence & XFCE panel synchronization
    # ------------------------------------------------------------------
    def _load_accounts_cache(self) -> dict[str, Any]:
        path = get_accounts_cache_path()
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_accounts_cache(self) -> None:
        path = get_accounts_cache_path()
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(
                json.dumps(self.accounts_cache, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, path)
        except OSError:
            pass

    def _current_state_dict(self) -> dict[str, Any]:
        return {
            "logged_in": self.logged_in,
            "active_email": self.active_email,
            "quota": self.quota,
            "error": self.error,
            "refreshing": self.refreshing,
            "switching_to": self.switching_to,
            "accounts": self.accounts,
            "accounts_cache": self.accounts_cache,
            "last_updated_local": self.last_updated_local,
        }

    def _sync_ui_and_panel(self) -> None:
        """Write atomic panel_state.json for genmon, ping xfce4-panel, and refresh popup if open."""
        spinning = self.refreshing or (self.switching_to is not None)
        five_hour_pct = get_five_hour_percent(self.quota)

        if spinning:
            center_num = "" if (self.switching_to or five_hour_pct is None) else str(int(five_hour_pct))
            icon_path = render_panel_spinner_frame(
                self.icons_dir,
                frame_idx=self._spinner_frame,
                total_frames=self.SPINNER_TOTAL_FRAMES,
                center_text=center_num,
                size=28,
            )
        elif not self.logged_in or five_hour_pct is None:
            icon_path = render_panel_quota_icon(self.icons_dir, None, size=28)
        else:
            icon_path = render_panel_quota_icon(self.icons_dir, int(five_hour_pct), size=28)

        tooltip_lines = ["<b>Antigravity Quota (Gemini)</b>"]
        if self.switching_to:
            tooltip_lines.append(f"Sedang beralih ke: {GLib.markup_escape_text(self.switching_to)}")
        elif self.logged_in and self.active_email:
            tooltip_lines.append(f"Akun: {GLib.markup_escape_text(self.active_email)}")
        else:
            tooltip_lines.append("Status: Belum login")

        if self.quota and self.quota.get("buckets"):
            for b in self.quota["buckets"]:
                tooltip_lines.append(f"• {GLib.markup_escape_text(b['label'])}: <b>{b['percent']}%</b>")
        if self.error:
            tooltip_lines.append(f'<span foreground="#f87171">{GLib.markup_escape_text(self.error)}</span>')
        tooltip_lines.append("<i>Klik untuk detail &amp; switch akun</i>")

        panel_payload = {
            "icon_path": str(icon_path),
            "tooltip_markup": "\n".join(tooltip_lines),
            "updated_at": time.time(),
        }

        state_path = get_panel_state_path()
        tmp_path = state_path.with_suffix(".tmp")
        try:
            tmp_path.write_text(json.dumps(panel_payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp_path, state_path)
        except OSError:
            pass

        self._ensure_spinner_timer(spinning)
        self._ping_xfce_genmon()

        if self.popup.get_visible():
            self.popup.update_view(self._current_state_dict())

    def _ensure_spinner_timer(self, active: bool) -> None:
        if active and self._spinner_timer_id is None:
            self._spinner_timer_id = GLib.timeout_add(160, self._on_spinner_tick)
        elif not active and self._spinner_timer_id is not None:
            GLib.source_remove(self._spinner_timer_id)
            self._spinner_timer_id = None

    def _on_spinner_tick(self) -> bool:
        if not (self.refreshing or self.switching_to):
            self._spinner_timer_id = None
            return False
        self._spinner_frame = (self._spinner_frame + 1) % self.SPINNER_TOTAL_FRAMES
        self._sync_ui_and_panel()
        return True

    def _ping_xfce_genmon(self) -> None:
        """Ask xfce4-panel to immediately re-read genmon output without waiting for poll period."""
        self.config = load_config()
        plugin_id = self.config.get("genmon_plugin_id")
        if not plugin_id:
            return
        xfce_panel = shutil.which("xfce4-panel")
        if not xfce_panel:
            return
        try:
            subprocess.Popen(
                [xfce_panel, f"--plugin-event=genmon-{plugin_id}:refresh:bool:true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass

    @staticmethod
    def _notify(summary: str, body: str) -> None:
        notify_bin = shutil.which("notify-send")
        if not notify_bin:
            return
        try:
            subprocess.Popen(
                [notify_bin, "-a", "Antigravity Quota", "-i", "dialog-information", summary, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass

    @staticmethod
    def _copy_to_clipboard(text: str) -> None:
        for cmd in (["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
            if shutil.which(cmd[0]):
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    proc.communicate(input=text.encode("utf-8"), timeout=2.0)
                    return
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Quota Refresh Flow
    # ------------------------------------------------------------------
    def trigger_refresh(self) -> None:
        if self.refreshing or self.switching_to is not None:
            return
        self.refreshing = True
        self.error = None
        self._sync_ui_and_panel()

        thread = threading.Thread(target=self._refresh_worker, daemon=True)
        thread.start()

    def _refresh_worker(self) -> None:
        try:
            status = self.cli.get_login_status()
            logged_in = bool(status["logged_in"])
            email = status.get("email")

            if not logged_in:
                GLib.idle_add(self._on_refresh_complete, False, None, None, None)
                return

            quota = self.cli.fetch_gemini_quota()
            GLib.idle_add(self._on_refresh_complete, True, email, quota, None)
        except AgyCliError as exc:
            GLib.idle_add(self._on_refresh_complete, self.logged_in, self.active_email, self.quota, str(exc))
        except Exception as exc:
            GLib.idle_add(
                self._on_refresh_complete,
                self.logged_in,
                self.active_email,
                self.quota,
                f"Kesalahan sistem: {exc}",
            )

    def _on_refresh_complete(
        self,
        logged_in: bool,
        email: str | None,
        quota: dict[str, Any] | None,
        error: str | None,
    ) -> bool:
        self.refreshing = False
        self.logged_in = logged_in
        self.active_email = email
        if quota is not None:
            self.quota = quota
            self.last_updated_local = datetime.now().strftime("%H:%M:%S")
            if email:
                self.accounts_cache[email] = quota
                self._save_accounts_cache()
        elif not logged_in:
            self.quota = None
            self.last_updated_local = datetime.now().strftime("%H:%M:%S")

        self.error = error
        self._sync_ui_and_panel()
        return False

    # ------------------------------------------------------------------
    # 3-Account Switch Flow (agy logout -> agy login via Firefox Utama)
    # ------------------------------------------------------------------
    def trigger_switch_account(self, target_email: str) -> None:
        target_email = target_email.strip()
        if not target_email or self.switching_to is not None:
            return

        self._switch_generation += 1
        gen = self._switch_generation
        self.switching_to = target_email
        self.error = None
        self._copy_to_clipboard(target_email)
        self._notify(
            "Switch Akun Antigravity",
            f"Logout sesi lama dan membuka Firefox untuk login {target_email} (email disalin ke clipboard).",
        )
        self._sync_ui_and_panel()

        thread = threading.Thread(
            target=self._switch_worker,
            args=(target_email, gen),
            daemon=True,
        )
        thread.start()

    def cancel_switch(self) -> None:
        self._switch_generation += 1
        proc = self._login_proc
        self._login_proc = None
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except OSError:
                try:
                    proc.terminate()
                except OSError:
                    pass
        self.switching_to = None
        self.error = "Proses switch akun dibatalkan."
        self._sync_ui_and_panel()
        self.trigger_refresh()

    def _switch_worker(self, target_email: str, generation: int) -> None:
        try:
            # 1. Sign out of current account cleanly
            self.cli.logout()
            if generation != self._switch_generation:
                return

            # 2. Launch `agy login` directed to primary Firefox with OAuth `login_hint`
            proc = self.cli.start_browser_login_process(target_email=target_email)
            self._login_proc = proc

            deadline = time.monotonic() + SWITCH_LOGIN_TIMEOUT_SECONDS
            signed_in_email: str | None = None

            while time.monotonic() < deadline:
                if generation != self._switch_generation:
                    return
                rc = proc.poll()
                if rc is not None:
                    status = self.cli.get_login_status()
                    if status["logged_in"]:
                        signed_in_email = status.get("email")
                        break
                    stderr_tail = ""
                    if proc.stderr:
                        stderr_tail = (proc.stderr.read() or "").strip()
                    raise AgyCliError(stderr_tail or "Login browser ditutup sebelum selesai.")

                time.sleep(1.2)
                status = self.cli.get_login_status()
                if status["logged_in"]:
                    signed_in_email = status.get("email")
                    break

            if generation != self._switch_generation:
                return

            if not signed_in_email:
                if proc.poll() is None:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    except OSError:
                        proc.terminate()
                raise AgyCliError("Waktu tunggu login di Firefox habis (150 detik).")

            # 3. Fetch Gemini quota immediately for the newly signed-in account
            quota = self.cli.fetch_gemini_quota()
            GLib.idle_add(
                self._on_switch_complete,
                generation,
                target_email,
                signed_in_email,
                quota,
                None,
            )
        except AgyCliError as exc:
            GLib.idle_add(self._on_switch_complete, generation, target_email, None, None, str(exc))
        except Exception as exc:
            GLib.idle_add(
                self._on_switch_complete,
                generation,
                target_email,
                None,
                None,
                f"Gagal switch akun: {exc}",
            )
        finally:
            self._login_proc = None

    def _on_switch_complete(
        self,
        generation: int,
        target_email: str,
        signed_in_email: str | None,
        quota: dict[str, Any] | None,
        error: str | None,
    ) -> bool:
        if generation != self._switch_generation:
            return False

        self.switching_to = None
        if error:
            self.error = error
            self._sync_ui_and_panel()
            self.trigger_refresh()
            return False

        self.logged_in = True
        self.active_email = signed_in_email
        self.quota = quota
        self.last_updated_local = datetime.now().strftime("%H:%M:%S")

        if signed_in_email and quota:
            self.accounts_cache[signed_in_email] = quota
            self._save_accounts_cache()

        if signed_in_email and signed_in_email.lower() != target_email.lower():
            self.error = (
                f"Catatan: Anda login sebagai {signed_in_email} (bukan {target_email})."
            )
        else:
            self.error = None

        fh_pct = get_five_hour_percent(quota)
        pct_label = str(fh_pct) if fh_pct is not None else "--"
        self._notify(
            "Akun Antigravity Aktif",
            f"Login sebagai {signed_in_email} • Sisa kuota 5 Jam: {pct_label}%",
        )
        self._sync_ui_and_panel()
        return False

    # ------------------------------------------------------------------
    # UNIX Domain Socket IPC Server
    # ------------------------------------------------------------------
    def _setup_ipc_socket(self) -> None:
        sock_path = get_socket_path()
        if sock_path.exists():
            try:
                sock_path.unlink()
            except OSError:
                pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        os.chmod(sock_path, 0o600)
        srv.listen(8)
        srv.setblocking(False)
        self._server_sock = srv
        GLib.io_add_watch(srv.fileno(), GLib.IO_IN, self._on_ipc_connection)

    def _on_ipc_connection(self, _fd: int, _cond: GLib.IOCondition) -> bool:
        if self._server_sock is None:
            return False
        try:
            conn, _ = self._server_sock.accept()
        except BlockingIOError:
            return True

        with conn:
            conn.settimeout(1.0)
            try:
                raw = conn.recv(1024).decode("utf-8", errors="replace").strip()
            except OSError:
                return True

            resp = self._handle_ipc_command(raw)
            try:
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                pass
        return True

    def _handle_ipc_command(self, raw_cmd: str) -> dict[str, Any]:
        parts = raw_cmd.split(maxsplit=1)
        cmd = parts[0].lower() if parts else "status"
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "toggle-popup":
            self.popup.update_view(self._current_state_dict())
            self.popup.toggle_near_pointer()
            return {"ok": True, "visible": self.popup.get_visible()}

        if cmd == "show-popup":
            self.popup.update_view(self._current_state_dict())
            self.popup.show_near_pointer()
            return {"ok": True, "visible": True}

        if cmd == "hide-popup":
            self.popup.hide()
            return {"ok": True, "visible": False}

        if cmd == "refresh":
            self.trigger_refresh()
            return {"ok": True, "action": "refresh"}

        if cmd == "switch" and arg:
            self.trigger_switch_account(arg)
            return {"ok": True, "switching_to": arg}

        if cmd == "cancel-switch":
            self.cancel_switch()
            return {"ok": True, "action": "cancel-switch"}

        if cmd == "reload-config":
            self.config = load_config()
            self.accounts = list(self.config.get("accounts") or [])
            self._sync_ui_and_panel()
            return {"ok": True, "accounts": self.accounts}

        if cmd == "quit":
            GLib.idle_add(Gtk.main_quit)
            return {"ok": True, "action": "quit"}

        return {"ok": True, "state": self._current_state_dict()}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _on_periodic_poll(self) -> bool:
        self.trigger_refresh()
        return True

    def run(self) -> None:
        self._setup_ipc_socket()
        self._sync_ui_and_panel()
        self.trigger_refresh()

        poll_sec = max(30, int(self.config.get("poll_interval_seconds") or 180))
        GLib.timeout_add_seconds(poll_sec, self._on_periodic_poll)

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)

        try:
            Gtk.main()
        finally:
            if self._server_sock is not None:
                try:
                    self._server_sock.close()
                except OSError:
                    pass
            sock_path = get_socket_path()
            if sock_path.exists():
                try:
                    sock_path.unlink()
                except OSError:
                    pass


def main() -> int:
    from .config import get_runtime_dir

    lock_path = get_runtime_dir() / "daemon.lock"
    lock_fd = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    lock_fd.write(f"{os.getpid()}\n")
    lock_fd.flush()

    daemon = QuotaDaemon()
    daemon.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
