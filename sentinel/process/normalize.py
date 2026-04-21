from datetime import datetime, timezone


def normalize_items(items: list[dict]) -> list[dict]:
    normalized: list[dict] = []
    for item in items:
        normalized.append({
            "source": item.get("source", "unknown"),
            "timestamp": item.get("timestamp", datetime.now(timezone.utc).isoformat()),
            "content": (item.get("content") or "").strip(),
            "raw": item.get("raw", {}),
            "region": item.get("region", "OTHER"),
            "confidence": item.get("confidence", "unverified"),
            "high_priority": bool(item.get("high_priority", False)),
            "tags": list(item.get("tags", [])),
        })
    # Drop items with empty content
    return [i for i in normalized if i["content"]]
