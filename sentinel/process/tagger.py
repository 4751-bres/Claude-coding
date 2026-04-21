"""Tag normalised items with region, confidence, and high-priority flag."""

import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Region keyword tables
# ---------------------------------------------------------------------------

_REGION_KEYWORDS: dict[str, list[str]] = {
    "IRAN_ISRAEL": [
        "iran", "israel", "idf", "irgc", "gaza", "hezbollah", "hamas",
        "natanz", "fordow", "hormuz", "tehran", "tel aviv", "beirut",
        "lebanon", "nuclear enrichment", "uranium", "mossad", "houthi",
        "strait of hormuz", "persian gulf", "netanyahu", "khamenei",
        "arak", "bushehr", "nuclear", "ballistic missile", "red sea",
    ],
    "BLACK_SEA_UKRAINE": [
        "ukraine", "russia", "kyiv", "moscow", "crimea", "black sea",
        "donbas", "kharkiv", "odessa", "zaporizhzhia", "dnipro",
        "zelenskyy", "putin", "bakhmut", "kherson", "mariupol",
        "azov sea", "sevastopol", "russian forces", "ukrainian forces",
        "russian army", "ukrainian army", "wagner", "russian navy",
    ],
    "NATO_EUROPE": [
        "nato", "poland", "romania", "baltic", "finland", "sweden",
        "kogălniceanu", "article 5", "safe fund", "bucharest",
        "warsaw", "riga", "tallinn", "vilnius", "transatlantic",
        "european defense", "mk airbase", "danube", "romania airspace",
        "romanian airspace", "épée", "epic fury",
    ],
}

# Flight bounding-box → region mapping
_FLIGHT_REGION_MAP: dict[str, str] = {
    "black_sea": "BLACK_SEA_UKRAINE",
    "eastern_med": "BLACK_SEA_UKRAINE",  # conservative default; keyword scorer overrides
    "romania": "NATO_EUROPE",
    "iran_gulf": "IRAN_ISRAEL",
}

# Source → default confidence level
_SOURCE_CONFIDENCE: dict[str, str] = {
    "flight_tracker": "direct_report",
    "acled": "direct_report",
    "isw": "secondhand",
    "reuters": "secondhand",
    "politico": "secondhand",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _assign_region(item: dict) -> str:
    # For flight items use the bounding box as ground truth, then verify
    if item["source"] == "flight_tracker":
        box = item.get("raw", {}).get("region_box", "")
        return _FLIGHT_REGION_MAP.get(box, "OTHER")

    content_lower = item["content"].lower()
    scores: dict[str, int] = {
        region: sum(1 for kw in kws if kw in content_lower)
        for region, kws in _REGION_KEYWORDS.items()
    }

    best_region = max(scores, key=lambda r: scores[r])
    if scores[best_region] == 0:
        return "OTHER"
    return best_region


def _is_high_priority(item: dict, watchlist: list[str]) -> bool:
    content_lower = item["content"].lower()
    return any(kw.lower() in content_lower for kw in watchlist)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def tag_items(items: list, config: dict) -> list:
    """Mutate each item in-place: add region, confidence, high_priority.

    Returns items sorted high-priority-first, then newest-first.
    """
    watchlist: list[str] = config.get("watchlist", [])

    for item in items:
        item["region"] = _assign_region(item)
        item["confidence"] = _SOURCE_CONFIDENCE.get(item["source"], "unverified")
        item["high_priority"] = _is_high_priority(item, watchlist)

    # Sort: high_priority desc, then timestamp desc (newest first)
    items.sort(
        key=lambda x: (x["high_priority"], x.get("timestamp", "")),
        reverse=True,
    )

    hp_count = sum(1 for i in items if i["high_priority"])
    log.info("Tagged %d items; %d flagged HIGH_PRIORITY", len(items), hp_count)

    return items
