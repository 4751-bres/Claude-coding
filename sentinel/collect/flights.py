import asyncio
import httpx
from datetime import datetime, timezone

OPENSKY_URL = "https://opensky-network.org/api/states/all"

CALLSIGN_FILTERS = ["FORTE", "JAKE", "REDEYE", "AWACS", "LUIGI", "RRR", "UAVGH"]

# OpenSky state vector field indices
_CS = 1    # callsign
_OC = 2    # origin_country
_LON = 5   # longitude
_LAT = 6   # latitude
_ALT = 7   # baro_altitude (metres)
_HDG = 10  # true_track (degrees)


async def _fetch_box(
    client: httpx.AsyncClient,
    box_name: str,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
) -> list[dict]:
    params = {"lamin": lat_min, "lomin": lon_min, "lamax": lat_max, "lomax": lon_max}
    resp = await client.get(OPENSKY_URL, params=params, timeout=30)
    resp.raise_for_status()
    states = resp.json().get("states") or []

    results = []
    for s in states:
        if len(s) < 11:
            continue
        callsign = (s[_CS] or "").strip()
        if not callsign:
            continue
        if not any(f in callsign.upper() for f in CALLSIGN_FILTERS):
            continue

        lat = s[_LAT]
        lon = s[_LON]
        alt = s[_ALT]
        hdg = s[_HDG]

        results.append({
            "source": "flight_tracker",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {
                "icao24": s[0],
                "callsign": callsign,
                "origin_country": s[_OC],
                "longitude": lon,
                "latitude": lat,
                "altitude": alt,
                "heading": hdg,
                "region": box_name,
            },
            "content": (
                f"Aircraft {callsign} ({s[_OC]}) tracked over "
                f"{box_name.replace('_', ' ').title()} at "
                f"{lat:.2f}°N {lon:.2f}°E, altitude {alt}m, heading {hdg}°"
            ),
        })
    return results


async def fetch_flights(config: dict) -> list[dict]:
    boxes = config.get("regions", {})
    all_flights: list[dict] = []

    async with httpx.AsyncClient() as client:
        for box_name, box_cfg in boxes.items():
            try:
                flights = await _fetch_box(
                    client,
                    box_name,
                    box_cfg.get("lat_min", 0),
                    box_cfg.get("lat_max", 0),
                    box_cfg.get("lon_min", 0),
                    box_cfg.get("lon_max", 0),
                )
                all_flights.extend(flights)
            except Exception as e:
                print(f"[flights] Warning: box {box_name} failed — {e}")
            # Anonymous OpenSky limit: 1 req / 10 s
            await asyncio.sleep(10)

    return all_flights
