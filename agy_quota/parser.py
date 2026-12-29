"""Parser and formatter strictly for Gemini quota buckets from `agy usage --json`."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any

THIRD_PARTY_KEYWORDS = ("claude", "gpt", "anthropic", "openai", "3p", "third-party")

INDONESIAN_DAYS = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
INDONESIAN_MONTHS = [
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
]


def extract_json_object(raw_output: str) -> dict[str, Any]:
    """Extract the JSON object from `agy usage --json` stdout even if log lines precede it."""
    text = raw_output.strip()
    if not text:
        raise ValueError("Output kosong dari `agy usage --json`.")

    # Fast path: entire stdout is JSON
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Fallback: scan lines from end for a valid JSON object
    for line in reversed(text.splitlines()):
        candidate = line.strip()
        if candidate.startswith("{") and candidate.endswith("}"):
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError("Tidak ditemukan objek JSON valid dari `agy usage --json`.")


def is_gemini_group(group: dict[str, Any]) -> bool:
    """Return True strictly for Gemini quota groups, excluding Claude/GPT/3P groups."""
    name = str(group.get("name") or "").strip().lower()
    if not name:
        return False
    if any(kw in name for kw in THIRD_PARTY_KEYWORDS):
        return False
    return "gemini" in name


def is_five_hour_bucket(bucket: dict[str, Any]) -> bool:
    """Return True if the bucket represents a 5-Hour quota window."""
    window = str(bucket.get("window") or "").lower()
    bucket_id = str(bucket.get("id") or "").lower()
    name = str(bucket.get("name") or "").lower()
    short_lbl = str(bucket.get("short_label") or "").lower()
    return (
        window == "5h"
        or "5h" in bucket_id
        or "five hour" in name
        or "5-hour" in name
        or short_lbl == "5-hour"
    )


def get_five_hour_percent(quota: dict[str, Any] | None) -> int | None:
    """Extract strictly the 5-Hour Gemini quota percentage for navbar display."""
    if not quota or not isinstance(quota, dict):
        return None
    if quota.get("five_hour_percent") is not None:
        return int(quota["five_hour_percent"])
    buckets = [b for b in (quota.get("buckets") or []) if isinstance(b, dict)]
    five_hour_buckets = [
        b for b in buckets if is_five_hour_bucket(b) and b.get("percent") is not None
    ]
    if five_hour_buckets:
        return min(int(b["percent"]) for b in five_hour_buckets)
    if buckets and buckets[0].get("percent") is not None:
        return int(buckets[0]["percent"])
    if quota.get("effective_percent") is not None:
        return int(quota["effective_percent"])
    return None


def label_for_bucket(bucket: dict[str, Any]) -> str:
    window = str(bucket.get("window") or "").lower()
    bucket_id = str(bucket.get("id") or "").lower()
    if window == "5h" or "5h" in bucket_id:
        return "Batas 5 Jam (5-Hour)"
    if window == "weekly" or "weekly" in bucket_id:
        return "Batas Mingguan (Weekly)"
    return str(bucket.get("name") or "Kuota Gemini")


def short_label_for_bucket(bucket: dict[str, Any]) -> str:
    window = str(bucket.get("window") or "").lower()
    bucket_id = str(bucket.get("id") or "").lower()
    if window == "5h" or "5h" in bucket_id:
        return "5-Hour"
    if window == "weekly" or "weekly" in bucket_id:
        return "Weekly"
    return str(bucket.get("name") or "Gemini")


def parse_iso_utc(iso_str: str | None) -> datetime | None:
    if not iso_str or not isinstance(iso_str, str):
        return None
    cleaned = iso_str.strip()
    if not cleaned:
        return None
    try:
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def format_reset_countdown(reset_iso: str | None, now_utc: datetime | None = None) -> str:
    """Format reset timestamp into concise Indonesian countdown + local time."""
    dt_utc = parse_iso_utc(reset_iso)
    if dt_utc is None:
        return "Tidak ada jadwal reset aktif"

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    delta_sec = int((dt_utc - now_utc).total_seconds())
    if delta_sec <= 0:
        return "Sudah mencapai waktu reset"

    days, rem = divmod(delta_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60

    if days > 0:
        countdown = f"{days}h {hours}j"
    elif hours > 0:
        countdown = f"{hours}j {minutes}m"
    else:
        countdown = f"{max(1, minutes)}m"

    local_dt = dt_utc.astimezone()
    tz_name = local_dt.tzname() or ""
    if tz_name in ("+07", "+0700"):
        tz_name = "WIB"
    elif tz_name in ("+08", "+0800"):
        tz_name = "WITA"
    elif tz_name in ("+09", "+0900"):
        tz_name = "WIT"

    if days > 0 or local_dt.date() != now_utc.astimezone().date():
        day_name = INDONESIAN_DAYS[local_dt.weekday()]
        month_name = INDONESIAN_MONTHS[local_dt.month]
        clock_str = f"{day_name}, {local_dt.day} {month_name} {local_dt:%H:%M} {tz_name}".strip()
    else:
        clock_str = f"{local_dt:%H:%M} {tz_name}".strip()

    return f"Reset {countdown} lagi ({clock_str})"


def parse_gemini_usage(raw_output: str) -> dict[str, Any]:
    """Parse `agy usage --json` output and return strictly Gemini quota data."""
    payload = extract_json_object(raw_output)
    cmd_data = ((payload.get("command") or {}).get("data")) or {}
    groups = cmd_data.get("groups") or []

    gemini_buckets: list[dict[str, Any]] = []
    group_description = ""

    for group in groups:
        if not isinstance(group, dict) or not is_gemini_group(group):
            continue
        if not group_description:
            group_description = str(group.get("description") or "")

        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            bucket_id = str(bucket.get("id") or "")
            if any(kw in bucket_id.lower() for kw in THIRD_PARTY_KEYWORDS):
                continue

            frac_raw = bucket.get("remaining_fraction")
            if frac_raw is None:
                continue
            fraction = max(0.0, min(1.0, float(frac_raw)))
            percent = max(0, min(100, int(round(fraction * 100))))

            gemini_buckets.append(
                {
                    "id": bucket_id or f"gemini-{len(gemini_buckets)}",
                    "name": str(bucket.get("name") or ""),
                    "label": label_for_bucket(bucket),
                    "short_label": short_label_for_bucket(bucket),
                    "window": str(bucket.get("window") or ""),
                    "remaining_fraction": fraction,
                    "percent": percent,
                    "reset_time": bucket.get("reset_time") or None,
                    "description": str(bucket.get("description") or ""),
                }
            )

    # Order 5-Hour first, then Weekly, so the immediate rate limit is prominent
    def sort_key(b: dict[str, Any]) -> tuple[int, str]:
        w = b.get("window", "").lower()
        if w == "5h" or "5h" in b.get("id", "").lower():
            return (0, b["id"])
        if w == "weekly" or "weekly" in b.get("id", "").lower():
            return (1, b["id"])
        return (2, b["id"])

    gemini_buckets.sort(key=sort_key)

    if not gemini_buckets:
        raise ValueError("Data kuota grup 'Gemini Models' tidak ditemukan pada respons `agy usage`.")

    five_hour_buckets = [b for b in gemini_buckets if is_five_hour_bucket(b)]
    if five_hour_buckets:
        navbar_bucket = min(five_hour_buckets, key=lambda b: b["percent"])
    else:
        navbar_bucket = gemini_buckets[0]
    five_hour_percent = int(navbar_bucket["percent"])

    effective_percent = min(b["percent"] for b in gemini_buckets)
    limiting_bucket = min(gemini_buckets, key=lambda b: b["percent"])

    return {
        "five_hour_percent": five_hour_percent,
        "effective_percent": effective_percent,
        "limiting_window": limiting_bucket["short_label"],
        "group_description": group_description,
        "buckets": gemini_buckets,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def estimate_cached_quota(cached_entry: dict[str, Any] | None, now_utc: datetime | None = None) -> dict[str, Any]:
    """Estimate current Gemini quota of a cached inactive account taking passed reset_time into account."""
    if not cached_entry or not cached_entry.get("buckets"):
        return {
            "known": False,
            "percent": None,
            "summary": "Belum pernah dicek",
        }

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    five_hour_percents: list[int] = []
    any_reset = False
    parts: list[str] = []

    for bucket in cached_entry.get("buckets", []):
        pct = int(bucket.get("percent", 0))
        reset_dt = parse_iso_utc(bucket.get("reset_time"))
        short_lbl = bucket.get("short_label") or "Gemini"
        if reset_dt is not None and now_utc >= reset_dt and pct < 100:
            pct = 100
            any_reset = True
            parts.append(f"{short_lbl}: 100% (reset)")
        else:
            parts.append(f"{short_lbl}: {pct}%")
        if is_five_hour_bucket(bucket):
            five_hour_percents.append(pct)

    fh_pct = (
        min(five_hour_percents)
        if five_hour_percents
        else (get_five_hour_percent(cached_entry) or 0)
    )
    return {
        "known": True,
        "percent": fh_pct,
        "any_reset": any_reset,
        "summary": " • ".join(parts),
    }
