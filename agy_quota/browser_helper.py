#!/usr/bin/python3
"""Browser launcher helper for `agy login` targeting the main Firefox browser with OAuth `login_hint`."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def inject_google_login_hint(url: str, target_email: str) -> str:
    """Append standard OAuth 2.0 `login_hint` if URL points to Google OAuth endpoint."""
    if not target_email or "@" not in target_email:
        return url
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return url
        if parsed.hostname not in ("accounts.google.com",):
            return url
        query_items = parse_qsl(parsed.query, keep_blank_values=True)
        existing_keys = {k.lower() for k, _ in query_items}
        if "login_hint" not in existing_keys:
            query_items.append(("login_hint", target_email))
            new_query = urlencode(query_items)
            return urlunparse(parsed._replace(query=new_query))
    except Exception:
        return url
    return url


def open_in_main_firefox(url: str) -> int:
    """Open URL in the user's primary Firefox instance, falling back to xdg-open."""
    env = os.environ.copy()
    # Prevent recursive invocation when BROWSER points to this script
    orig_browser = env.pop("AGY_QUOTA_ORIG_BROWSER", "")
    if orig_browser:
        env["BROWSER"] = orig_browser
    else:
        env.pop("BROWSER", None)

    for binary in ("firefox", "firefox-esr", "xdg-open"):
        exe = shutil.which(binary, path=env.get("PATH"))
        if exe:
            proc = subprocess.Popen(
                [exe, url],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            proc.poll()
            return 0
    return 1


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        return 1
    raw_url = args[-1]
    target_email = os.environ.get("AGY_QUOTA_TARGET_EMAIL", "").strip()
    final_url = inject_google_login_hint(raw_url, target_email)
    return open_in_main_firefox(final_url)


if __name__ == "__main__":
    raise SystemExit(main())
