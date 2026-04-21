"""SENTINEL-BRIEF — FastAPI application entry point."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from config import get_config, validate_env
from sentinel.brief.prompt import generate_brief
from sentinel.collect.flights import collect_flights
from sentinel.collect.web import collect_web
from sentinel.process.dedupe import deduplicate
from sentinel.process.normalize import normalize_all
from sentinel.process.tagger import tag_items

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger(__name__)

BRIEFINGS_DIR = Path("briefings")
FRONTEND_DIR = Path("frontend")

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

pipeline_lock = asyncio.Lock()

source_status: dict = {
    "flights": {
        "name": "OpenSky Flight Tracker",
        "last_checked": None,
        "ok": None,
        "item_count": 0,
    },
    "isw": {
        "name": "ISW Daily Update",
        "last_checked": None,
        "ok": None,
        "item_count": 0,
    },
    "politico": {
        "name": "Politico EU Defense",
        "last_checked": None,
        "ok": None,
        "item_count": 0,
    },
    "reuters": {
        "name": "Reuters Middle East",
        "last_checked": None,
        "ok": None,
        "item_count": 0,
    },
    "acled": {
        "name": "ACLED Conflict Data",
        "last_checked": None,
        "ok": None,
        "item_count": 0,
    },
}

latest_flights: list = []


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_env()
    BRIEFINGS_DIR.mkdir(exist_ok=True)
    FRONTEND_DIR.mkdir(exist_ok=True)
    log.info("SENTINEL-BRIEF started — briefings dir: %s", BRIEFINGS_DIR.resolve())
    yield


app = FastAPI(title="SENTINEL-BRIEF", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _list_briefings() -> list[dict]:
    files = sorted(
        (f for f in BRIEFINGS_DIR.glob("*.json") if "_raw" not in f.name),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    result: list[dict] = []
    for f in files:
        try:
            data = json.loads(f.read_text())
            result.append({
                "id": data["id"],
                "timestamp": data["timestamp"],
                "item_count": data.get("item_count", 0),
            })
        except Exception:
            pass
    return result


def _load_brief(brief_id: str) -> Optional[dict]:
    path = BRIEFINGS_DIR / f"{brief_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _save_brief(brief_id: str, markdown: str, item_count: int) -> None:
    data = {
        "id": brief_id,
        "timestamp": _now_iso(),
        "markdown": markdown,
        "item_count": item_count,
    }
    (BRIEFINGS_DIR / f"{brief_id}.json").write_text(json.dumps(data, indent=2))


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

async def _run_pipeline(queue: asyncio.Queue) -> None:
    global latest_flights

    config = get_config()
    api_key = validate_env()

    async def emit(event: dict) -> None:
        await queue.put(event)

    try:
        # ── Stage 1: COLLECT ────────────────────────────────────────────────

        await emit({"stage": "collect", "source": "flights", "status": "running"})
        flights, flight_err = await collect_flights(config)
        now_iso = _now_iso()
        source_status["flights"]["last_checked"] = now_iso
        source_status["flights"]["ok"] = flight_err is None
        source_status["flights"]["item_count"] = len(flights)
        if flight_err:
            log.warning("Flights error: %s", flight_err)
            await emit({
                "stage": "collect", "source": "flights",
                "status": "error", "error": flight_err, "count": 0,
            })
        else:
            latest_flights = flights
            await emit({
                "stage": "collect", "source": "flights",
                "status": "ok", "count": len(flights),
            })

        await emit({"stage": "collect", "source": "web", "status": "running"})
        web_data, web_errors = await collect_web(config)

        for src in ("isw", "politico", "reuters", "acled"):
            src_items = web_data.get(src, [])
            err = web_errors.get(src)
            source_status[src]["last_checked"] = _now_iso()
            source_status[src]["ok"] = err is None
            source_status[src]["item_count"] = len(src_items)
            event: dict = {
                "stage": "collect",
                "source": src,
                "status": "error" if err else "ok",
                "count": len(src_items),
            }
            if err:
                event["error"] = err
                log.warning("%s error: %s", src, err)
            await emit(event)

        # ── Stage 2: PROCESS ────────────────────────────────────────────────

        max_age = int(config.get("max_age_hours", 24))
        normalized = normalize_all(flights, web_data, max_age_hours=max_age)
        deduped = deduplicate(normalized)
        tagged = tag_items(deduped, config)

        await emit({"stage": "process", "status": "deduped", "total": len(tagged)})

        # ── Stage 3: BRIEF ──────────────────────────────────────────────────

        await emit({"stage": "brief", "status": "generating"})

        markdown: Optional[str] = None
        brief_error: Optional[str] = None

        try:
            markdown = await generate_brief(tagged, api_key, config)
        except Exception as exc:
            log.warning("Claude API attempt 1 failed: %s — retrying in 10s", exc)
            await asyncio.sleep(10)
            try:
                markdown = await generate_brief(tagged, api_key, config)
            except Exception as exc2:
                brief_error = str(exc2)

        if brief_error:
            # Persist raw collected data so the run isn't lost
            raw_id = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")
            raw_path = BRIEFINGS_DIR / f"{raw_id}_raw.json"
            raw_path.write_text(
                json.dumps(
                    {"timestamp": _now_iso(), "items": tagged},
                    indent=2, default=str,
                )
            )
            await emit({
                "stage": "error",
                "message": f"Claude API failed after retry: {brief_error}",
            })
            return

        brief_id = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")
        _save_brief(brief_id, markdown, len(tagged))
        log.info("Brief saved: %s", brief_id)

        await emit({"stage": "done", "brief_id": brief_id})

    except Exception as exc:
        log.exception("Pipeline error")
        await emit({"stage": "error", "message": str(exc)})
    finally:
        await queue.put(None)  # Signal stream end


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok", "ts": _now_iso()}


@app.get("/")
async def serve_frontend():
    index = FRONTEND_DIR / "index.html"
    if not index.exists():
        return JSONResponse({"error": "Frontend not found"}, status_code=404)
    return FileResponse(index)


@app.post("/api/run")
async def run_pipeline():
    if pipeline_lock.locked():
        return JSONResponse(
            {"error": "Pipeline already running — try again shortly"},
            status_code=409,
        )

    queue: asyncio.Queue = asyncio.Queue()
    asyncio.create_task(_run_with_lock(queue))

    async def event_stream():
        while True:
            event = await queue.get()
            if event is None:
                return
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _run_with_lock(queue: asyncio.Queue) -> None:
    async with pipeline_lock:
        await _run_pipeline(queue)


@app.get("/api/brief/latest")
async def get_latest_brief():
    briefs = _list_briefings()
    if not briefs:
        raise HTTPException(status_code=404, detail="No briefings available yet — run the pipeline first")
    data = _load_brief(briefs[0]["id"])
    if not data:
        raise HTTPException(status_code=404, detail="Could not load latest briefing file")
    return JSONResponse(data)


@app.get("/api/briefs")
async def list_briefs():
    return JSONResponse(_list_briefings())


@app.get("/api/brief/{brief_id}")
async def get_brief(brief_id: str):
    # Prevent path traversal
    if "/" in brief_id or "\\" in brief_id or ".." in brief_id:
        raise HTTPException(status_code=400, detail="Invalid brief ID")
    data = _load_brief(brief_id)
    if not data:
        raise HTTPException(status_code=404, detail=f"Brief '{brief_id}' not found")
    return JSONResponse(data)


@app.get("/api/status")
async def get_status():
    return JSONResponse(source_status)


@app.get("/api/flights")
async def get_flights():
    return JSONResponse(latest_flights)
