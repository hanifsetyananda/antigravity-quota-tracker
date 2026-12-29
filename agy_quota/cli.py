"""Subprocess client around the official `agy` CLI (`usage`, `login`, `logout`)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

from .parser import parse_gemini_usage

SIGNED_IN_RE = re.compile(r"Signed in as\s+([^\s()]+)", re.IGNORECASE)


class AgyCliError(RuntimeError):
    """Raised when an `agy` CLI invocation fails."""


class AgyCliClient:
    def __init__(self, agy_binary: str = "agy") -> None:
        self.agy_binary = agy_binary

    def _base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        local_bin = str(Path.home() / ".local" / "bin")
        path_parts = env.get("PATH", "").split(os.pathsep)
        if local_bin not in path_parts:
            env["PATH"] = f"{local_bin}{os.pathsep}{env.get('PATH', '')}"
        return env

    def get_login_status(self, timeout: float = 12.0) -> dict[str, Any]:
        """Run `agy login --status` and return `{logged_in, email, raw}`."""
        try:
            proc = subprocess.run(
                [self.agy_binary, "login", "--status"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._base_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise AgyCliError("Waktu tunggu `agy login --status` habis.") from exc
        except OSError as exc:
            raise AgyCliError(f"Gagal menjalankan `{self.agy_binary}`: {exc}") from exc

        combined = f"{proc.stdout}\n{proc.stderr}".strip()
        match = SIGNED_IN_RE.search(combined)
        email = match.group(1).strip() if match else None
        logged_in = (proc.returncode == 0) and bool(email or "signed in" in combined.lower())
        return {
            "logged_in": logged_in,
            "email": email,
            "raw": combined,
        }

    def fetch_gemini_quota(self, timeout: float = 30.0) -> dict[str, Any]:
        """Run `agy usage --json` and parse strictly Gemini quota buckets."""
        try:
            proc = subprocess.run(
                [self.agy_binary, "usage", "--json"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._base_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise AgyCliError("Waktu tunggu `agy usage --json` habis.") from exc
        except OSError as exc:
            raise AgyCliError(f"Gagal menjalankan `{self.agy_binary} usage`: {exc}") from exc

        if proc.returncode != 0 and not proc.stdout.strip():
            err_msg = (proc.stderr or "").strip().splitlines()[-1:] or ["Gagal mengambil kuota"]
            raise AgyCliError(err_msg[0])

        try:
            return parse_gemini_usage(proc.stdout)
        except Exception as exc:
            raise AgyCliError(f"Gagal memproses data kuota Gemini: {exc}") from exc

    def logout(self, timeout: float = 20.0) -> None:
        """Run `agy logout` to clear current session credentials."""
        try:
            subprocess.run(
                [self.agy_binary, "logout"],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._base_env(),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AgyCliError("Waktu tunggu `agy logout` habis.") from exc
        except OSError as exc:
            raise AgyCliError(f"Gagal menjalankan `agy logout`: {exc}") from exc

    def start_browser_login_process(self, target_email: str | None = None) -> subprocess.Popen[str]:
        """Spawn `agy login` asynchronously, routing browser launch to main Firefox with `login_hint`."""
        env = self._base_env()
        helper_path = Path(__file__).resolve().parent / "browser_helper.py"
        launcher_wrapper = self._ensure_browser_shim(helper_path)

        if "BROWSER" in env and env["BROWSER"] != str(launcher_wrapper):
            env["AGY_QUOTA_ORIG_BROWSER"] = env["BROWSER"]
        env["BROWSER"] = str(launcher_wrapper)

        if target_email:
            env["AGY_QUOTA_TARGET_EMAIL"] = target_email
        else:
            env.pop("AGY_QUOTA_TARGET_EMAIL", None)

        return subprocess.Popen(
            [self.agy_binary, "login"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            start_new_session=True,
        )

    def _ensure_browser_shim(self, helper_path: Path) -> Path:
        """Create an executable single-file browser shim script so `$BROWSER <url>` works with no spaces."""
        from .config import get_runtime_dir

        shim = get_runtime_dir() / "open-firefox-hint.sh"
        python_exe = "/usr/bin/python3" if os.path.isfile("/usr/bin/python3") else (shutil.which("python3") or sys.executable)
        content = f'#!/bin/sh\nexec "{python_exe}" "{helper_path}" "$@"\n'
        if not shim.exists() or shim.read_text(encoding="utf-8") != content:
            shim.write_text(content, encoding="utf-8")
            shim.chmod(0o755)
        return shim
