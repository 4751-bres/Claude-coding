from datetime import datetime, timedelta, timezone

# Keywords that map content to a geopolitical theater
_REGION_KEYWORDS: dict[str, list[str]] = {
    "IRAN_ISRAEL": [
        "iran", "israel", "tehran", "tel aviv", "gaza", "hezbollah", "hamas",
        "hormuz", "fordow", "natanz", "idf", "irgc", "persian gulf", "iran_gulf",
        "nuclear", "mossad", "beirut", "lebanon", "syria", "houthi", "red sea",
        "strait of hormuz", "arabian sea",
    ],
    "BLACK_SEA_UKRAINE": [
        "ukraine", "russia", "kyiv", "moscow", "black sea", "donbas", "kharkiv",
        "zaporizhzhia", "dnipro", "odesa", "crimea", "azov", "danube", "moldova",
        "kherson", "mariupol", "black_sea", "eastern_med",
    ],
    "NATO_EUROPE": [
        "nato", "romania", "kogălniceanu", "kogalnicean", "bucharest", "poland",
        "baltics", "finland", "sweden", "united kingdom", "france", "germany",
        "brussels", "article 5", "article five", "european", "safe fund",
        "mk airbase", "romanian airspace", "eastern europe", "estonia", "latvia",
        "lithuania", "slovakia", "hungary",
    ],
}

_SOURCE_CONFIDENCE: dict[str, str] = {
    "flight_tracker": "direct_report",
    "isw": "secondhand",
    "reuters": "secondhand",
    "politico": "secondhand",
    "acled": "direct_report",
}

_FLIGHT_BOX_REGION: dict[str, str] = {
    "black_sea": "BLACK_SEA_UKRAINE",
    "eastern_med": "BLACK_SEA_UKRAINE",
    "romania": "NATO_EUROPE",
    "iran_gulf": "IRAN_ISRAEL",
}


def _classify_region(content: str, raw: dict) -> str:
    # For flight data, the bounding box already encodes the region
    box = raw.get("region", "")
    if box in _FLIGHT_BOX_REGION:
        return _FLIGHT_BOX_REGION[box]

    combined = (content + " " + str(raw)).lower()
    scores: dict[str, int] = {r: 0 for r in _REGION_KEYWORDS}
    for region, keywords in _REGION_KEYWORDS.items():
        for kw in keywords:
            if kw in combined:
                scores[region] += 1

    best = max(scores, key=lambda r: scores[r])
    return best if scores[best] > 0 else "OTHER"


def _is_recent(timestamp_str: str, max_age_hours: int) -> bool:
    try:
        ts = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts >= datetime.now(timezone.utc) - timedelta(hours=max_age_hours)
    except Exception:
        return True


def tag_items(items: list[dict], config: dict) -> list[dict]:
    watchlist = [kw.lower() for kw in config.get("watchlist", [])]
    max_age = int(config.get("max_age_hours", 24))

    tagged: list[dict] = []
    for item in items:
        if not _is_recent(item.get("timestamp", ""), max_age):
            continue

        content = item.get("content", "")
        raw = item.get("raw", {})

        item["region"] = _classify_region(content, raw)
        item["confidence"] = _SOURCE_CONFIDENCE.get(item.get("source", ""), "unverified")
        item["high_priority"] = bool(watchlist and any(kw in content.lower() for kw in watchlist))
        tagged.append(item)

    return tagged
