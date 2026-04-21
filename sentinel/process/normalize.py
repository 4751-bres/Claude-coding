"""Convert raw collected data into a uniform item schema."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

log = logging.getLogger(__name__)

# Normalised item schema:
# {
#   "source":    str   — flight_tracker | isw | politico | reuters | acled
#   "timestamp": str   — ISO-8601 UTC
#   "content":   str   — human-readable intelligence text
#   "url":       str | None
#   "raw":       dict  — original source record
# }
# Fields added later by tagger:
#   "region", "confidence", "high_priority"


def _parse_ts(ts_str: str, fallback: datetime) -> datetime:
    if not ts_str:
        return fallback
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(ts_str, fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except ValueError:
        return fallback


def normalize_all(flights: list, web_data: dict, max_age_hours: int = 24) -> list:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=max_age_hours)
    items: list[dict] = []

    # --- flights ---
    for f in flights:
        ts = _parse_ts(f.get("timestamp", ""), now)
        if ts < cutoff:
            continue
        content = f.get("content", "").strip()
        if not content:
            continue
        items.append({
            "source": "flight_tracker",
            "timestamp": ts.isoformat(),
            "content": content,
            "url": None,
            "raw": f,
        })

    # --- web sources ---
    for source_key, source_items in web_data.items():
        for item in source_items:
            ts = _parse_ts(item.get("timestamp", ""), now)
            if ts < cutoff:
                continue
            content = (item.get("content") or item.get("title") or "").strip()
            if not content:
                continue
            items.append({
                "source": source_key,
                "timestamp": ts.isoformat(),
                "content": content,
                "url": item.get("url"),
                "raw": item,
            })

    log.info("Normalised %d items from %d sources", len(items), 1 + len(web_data))
    return items
