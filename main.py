import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncGenerator

from dotenv import load_dotenv

load_dotenv()

_api_key = os.getenv("ANTHROPIC_API_KEY")
if not _api_key:
    raise RuntimeError(
        "ANTHROPIC_API_KEY is required. "
        "Create a .env file with ANTHROPIC_API_KEY=sk-ant-... or set the environment variable."
    )

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from sentinel.config import load_config
from sentinel.collect.flights import fetch_flights
from sentinel.collect.web import fetch_isw, fetch_politico_rss, fetch_reuters_rss, fetch_acled
from sentinel.process.normalize import normalize_items
from sentinel.process.dedupe import deduplicate
from sentinel.process.tagger import tag_items
from sentinel.brief.prompt import generate_brief

app = FastAPI(title="SENTINEL-BRIEF", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

config = load_config()
BRIEFINGS_DIR = Path(config.get("output_dir", "briefings/"))
BRIEFINGS_DIR.mkdir(exist_ok=True)

# In-memory source status (reset on restart; populated by pipeline runs)
source_status: dict[str, dict] = {
    "flights": {"name": "OpenSky Network", "last_checked": None, "ok": None, "item_count": 0},
    "isw": {"name": "ISW Daily Update", "last_checked": None, "ok": None, "item_count": 0},
    "politico": {"name": "Politico EU Defense", "last_checked": None, "ok": None, "item_count": 0},
    "reuters": {"name": "Reuters Middle East", "last_checked": None, "ok": None, "item_count": 0},
    "acled": {"name": "ACLED Conflict Data", "last_checked": None, "ok": None, "item_count": 0},
}


# ---------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def serve_frontend() -> FileResponse:
    return FileResponse("frontend/index.html")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

@app.get("/api/status")
async def get_status() -> list:
    return list(source_status.values())


# ---------------------------------------------------------------------------
# Flights snapshot
# ---------------------------------------------------------------------------

@app.get("/api/flights")
async def get_flights() -> dict:
    try:
        flights = await fetch_flights(config)
        return {"flights": flights, "count": len(flights)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Briefings CRUD
# ---------------------------------------------------------------------------

def _brief_files() -> list[Path]:
    return sorted(
        [p for p in BRIEFINGS_DIR.glob("*.json") if "_raw" not in p.name],
        reverse=True,
    )


@app.get("/api/brief/latest")
async def get_latest_brief() -> dict:
    files = _brief_files()
    if not files:
        raise HTTPException(status_code=404, detail="No briefings found")
    try:
        return json.loads(files[0].read_text())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read brief: {e}")


@app.get("/api/briefs")
async def list_briefs() -> list:
    result = []
    for p in _brief_files():
        try:
            data = json.loads(p.read_text())
            result.append({
                "id": data["id"],
                "timestamp": data["timestamp"],
                "item_count": data.get("item_count", 0),
            })
        except Exception:
            continue
    return result


@app.get("/api/brief/{brief_id}")
async def get_brief(brief_id: str) -> dict:
    # Sanitise to prevent path traversal
    safe_id = Path(brief_id).name
    brief_file = BRIEFINGS_DIR / f"{safe_id}.json"
    if not brief_file.exists():
        raise HTTPException(status_code=404, detail="Brief not found")
    try:
        return json.loads(brief_file.read_text())
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read brief: {e}")


# ---------------------------------------------------------------------------
# Pipeline — SSE stream
# ---------------------------------------------------------------------------

@app.post("/api/run")
async def run_pipeline() -> StreamingResponse:
    return StreamingResponse(
        _pipeline_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


async def _pipeline_generator() -> AsyncGenerator[str, None]:
    all_items: list[dict] = []

    def sse(data: dict) -> str:
        return f"data: {json.dumps(data)}\n\n"

    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _update_status(key: str, ok: bool | None, count: int) -> None:
        source_status[key].update({"last_checked": now(), "ok": ok, "item_count": count})

    # ── COLLECT ──────────────────────────────────────────────────────────────

    try:
        flights = await fetch_flights(config)
        all_items.extend(flights)
        _update_status("flights", True, len(flights))
        yield sse({"stage": "collect", "source": "flights", "status": "ok", "count": len(flights)})
    except Exception as e:
        _update_status("flights", False, 0)
        yield sse({"stage": "collect", "source": "flights", "status": "error", "error": str(e)})

    try:
        isw_items = await fetch_isw()
        all_items.extend(isw_items)
        _update_status("isw", True, len(isw_items))
        yield sse({"stage": "collect", "source": "isw", "status": "ok", "count": len(isw_items)})
    except Exception as e:
        _update_status("isw", False, 0)
        yield sse({"stage": "collect", "source": "isw", "status": "error", "error": str(e)})

    try:
        politico_items = await fetch_politico_rss()
        all_items.extend(politico_items)
        _update_status("politico", True, len(politico_items))
        yield sse({"stage": "collect", "source": "politico", "status": "ok", "count": len(politico_items)})
    except Exception as e:
        _update_status("politico", False, 0)
        yield sse({"stage": "collect", "source": "politico", "status": "error", "error": str(e)})

    try:
        reuters_items = await fetch_reuters_rss()
        all_items.extend(reuters_items)
        _update_status("reuters", True, len(reuters_items))
        yield sse({"stage": "collect", "source": "reuters", "status": "ok", "count": len(reuters_items)})
    except Exception as e:
        _update_status("reuters", False, 0)
        yield sse({"stage": "collect", "source": "reuters", "status": "error", "error": str(e)})

    if os.getenv("ACLED_API_KEY"):
        try:
            acled_items = await fetch_acled()
            all_items.extend(acled_items)
            _update_status("acled", True, len(acled_items))
            yield sse({"stage": "collect", "source": "acled", "status": "ok", "count": len(acled_items)})
        except Exception as e:
            _update_status("acled", False, 0)
            yield sse({"stage": "collect", "source": "acled", "status": "error", "error": str(e)})
    else:
        _update_status("acled", None, 0)
        yield sse({"stage": "collect", "source": "acled", "status": "skipped", "count": 0})

    # ── PROCESS ──────────────────────────────────────────────────────────────

    normalized = normalize_items(all_items)
    deduped = deduplicate(normalized)
    tagged = tag_items(deduped, config)
    yield sse({"stage": "process", "status": "deduped", "total": len(tagged)})

    # ── BRIEF ────────────────────────────────────────────────────────────────

    yield sse({"stage": "brief", "status": "generating"})

    brief_id = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M")

    async def _attempt() -> str:
        return await generate_brief(tagged)

    markdown: str
    try:
        markdown = await _attempt()
    except Exception as first_err:
        # Persist raw data before retry so nothing is lost
        raw_path = BRIEFINGS_DIR / f"{brief_id}_raw.json"
        try:
            raw_path.write_text(json.dumps(tagged, indent=2, default=str))
        except Exception:
            pass

        yield sse({"stage": "brief", "status": "retrying", "error": str(first_err)})
        await asyncio.sleep(10)

        try:
            markdown = await _attempt()
        except Exception as second_err:
            yield sse({"stage": "error", "error": f"Claude API failed after retry: {second_err}"})
            return

    brief_data = {
        "id": brief_id,
        "timestamp": now(),
        "markdown": markdown,
        "item_count": len(tagged),
    }
    (BRIEFINGS_DIR / f"{brief_id}.json").write_text(json.dumps(brief_data, indent=2))
    yield sse({"stage": "done", "brief_id": brief_id})
