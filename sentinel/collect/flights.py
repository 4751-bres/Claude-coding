"""OpenSky Network flight data collector.

Anonymous API allows 1 request per 10 seconds across all calls; we enforce
RATE_LIMIT_SLEEP seconds between bounding-box fetches.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

import httpx

log = logging.getLogger(__name__)

OPENSKY_BASE = "https://opensky-network.org/api/states/all"
RATE_LIMIT_SLEEP = 11  # seconds between bounding-box requests

DEFAULT_CALLSIGN_PREFIXES = [
    "FORTE", "JAKE", "REDEYE", "AWACS", "LUIGI", "RRR", "UAVGH"
]

# Bounding boxes: (lat_min, lat_max, lon_min, lon_max)
BOUNDING_BOXES: dict[str, dict] = {
    "black_sea": {"lat_min": 43, "lat_max": 47, "lon_min": 28, "lon_max": 36},
    "eastern_med": {"lat_min": 33, "lat_max": 37, "lon_min": 28, "lon_max": 36},
    "romania": {"lat_min": 43, "lat_max": 48, "lon_min": 20, "lon_max": 30},
    "iran_gulf": {"lat_min": 24, "lat_max": 32, "lon_min": 48, "lon_max": 60},
}

# OpenSky state vector field indices
_CALLSIGN = 1
_COUNTRY = 2
_LON = 5
_LAT = 6
_BARO_ALT = 7
_ON_GROUND = 8
_VELOCITY = 9
_HEADING = 10
_GEO_ALT = 13
_ICAO24 = 0


def _parse_state(sv: list) -> dict:
    return {
        "icao24": sv[_ICAO24] or "",
        "callsign": (sv[_CALLSIGN] or "").strip(),
        "origin_country": sv[_COUNTRY] or "Unknown",
        "longitude": sv[_LON],
        "latitude": sv[_LAT],
        "baro_altitude": sv[_BARO_ALT],
        "on_ground": sv[_ON_GROUND],
        "velocity": sv[_VELOCITY],
        "heading": sv[_HEADING],
        "geo_altitude": sv[_GEO_ALT],
    }


def _matches_callsign(callsign: str, prefixes: list[str]) -> bool:
    cs = callsign.upper()
    return any(cs.startswith(p.upper()) for p in prefixes)


async def _fetch_box(
    client: httpx.AsyncClient, box_name: str, box: dict
) -> tuple[str, list]:
    params = {
        "lamin": box["lat_min"],
        "lamax": box["lat_max"],
        "lomin": box["lon_min"],
        "lomax": box["lon_max"],
    }
    try:
        resp = await client.get(OPENSKY_BASE, params=params, timeout=30.0)
        resp.raise_for_status()
        data = resp.json()
        return box_name, data.get("states") or []
    except Exception as exc:
        log.warning("OpenSky fetch failed for %s: %s", box_name, exc)
        return box_name, []


async def collect_flights(config: dict) -> tuple[list, Optional[str]]:
    """Return (items, error).  Items is a list of normalised flight dicts."""
    callsign_prefixes = config.get("flight_callsigns", DEFAULT_CALLSIGN_PREFIXES)
    seen_icao: set[str] = set()
    results: list[dict] = []
    error: Optional[str] = None

    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": "SENTINEL-BRIEF/1.0 (OSINT aggregator)"},
            follow_redirects=True,
        ) as client:
            boxes = list(BOUNDING_BOXES.items())
            for i, (box_name, box) in enumerate(boxes):
                if i > 0:
                    await asyncio.sleep(RATE_LIMIT_SLEEP)

                _, states = await _fetch_box(client, box_name, box)

                for sv in states:
                    if not sv or len(sv) < 14:
                        continue

                    parsed = _parse_state(sv)
                    callsign = parsed["callsign"]
                    icao24 = parsed["icao24"]

                    if not callsign:
                        continue
                    if not _matches_callsign(callsign, callsign_prefixes):
                        continue
                    if icao24 in seen_icao:
                        continue

                    seen_icao.add(icao24)

                    alt_ft: Optional[int] = None
                    if parsed["baro_altitude"] is not None:
                        alt_ft = int(parsed["baro_altitude"] * 3.28084)

                    lat = parsed["latitude"]
                    lon = parsed["longitude"]
                    hdg = parsed["heading"]

                    lat_str = f"{lat:.2f}" if lat is not None else "?"
                    lon_str = f"{lon:.2f}" if lon is not None else "?"
                    alt_str = str(alt_ft) if alt_ft is not None else "unknown"
                    hdg_str = f"{hdg:.0f}" if hdg is not None else "unknown"

                    content = (
                        f"Aircraft {callsign} ({parsed['origin_country']}) observed in "
                        f"{box_name.replace('_', ' ').title()} area at {alt_str} ft, "
                        f"heading {hdg_str}°, position {lat_str}°N {lon_str}°E"
                    )

                    results.append({
                        "source": "flight_tracker",
                        "callsign": callsign,
                        "icao24": icao24,
                        "origin_country": parsed["origin_country"],
                        "latitude": lat,
                        "longitude": lon,
                        "altitude_ft": alt_ft,
                        "heading": hdg,
                        "velocity_ms": parsed["velocity"],
                        "on_ground": parsed["on_ground"],
                        "region_box": box_name,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "content": content,
                    })

    except Exception as exc:
        error = str(exc)
        log.error("Flight collection error: %s", exc)

    return results, error
