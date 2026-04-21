# SENTINEL-BRIEF

A web-based OSINT aggregator that collects open-source intelligence from flight tracking, news, and conflict databases, then generates a structured daily geopolitical briefing using the Google Gemini API.

## Architecture

```
COLLECT  →  PROCESS  →  BRIEF
```

| Stage   | What it does |
|---------|--------------|
| COLLECT | Pulls data from OpenSky, ISW, Politico EU RSS, Reuters RSS, and ACLED |
| PROCESS | Normalises, deduplicates (MD5 hash), and tags each item with region, confidence, and priority |
| BRIEF   | Sends tagged intel to Gemini; receives a structured markdown brief |

## Prerequisites

- Python 3.11+
- A [Google Gemini API key](https://aistudio.google.com/app/apikey) (Google AI Studio, free tier available)
- (Optional) An [ACLED API key](https://developer.acleddata.com/) for conflict data

## Local setup

```bash
# 1. Clone
git clone <repo-url>
cd sentinel-brief

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env
# Edit .env — add your GEMINI_API_KEY at minimum

# 4. Start the server
uvicorn main:app --host 0.0.0.0 --port 8000

# 5. Open in browser
open http://localhost:8000
```

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `GEMINI_API_KEY` | **Yes** | Google Gemini API key — app refuses to start without it |
| `ACLED_API_KEY` | No | ACLED data API key — ACLED source is skipped gracefully if absent |
| `ACLED_EMAIL` | No | Email registered with ACLED (required alongside key) |

## Railway deployment

1. Push this repo to GitHub.
2. In [Railway](https://railway.app/), create a new project → **Deploy from GitHub repo**.
3. Add the environment variables in Railway's Variables panel.
4. Railway reads `railway.toml` automatically — no further configuration needed.
5. The health check path is `/health`.

## Configuring the watchlist

Edit `config.yaml` and modify the `watchlist` block:

```yaml
watchlist:
  - Epic Fury
  - Hormuz
  - NATO Article 5
  # ... add or remove keywords freely
```

Restart the server (or re-run the pipeline) for changes to take effect.
The watchlist is hot-reloaded on each pipeline run — no server restart needed.

## Changing the Gemini model

The model is hardcoded as `gemini-2.5-pro` in `sentinel/brief/prompt.py`.
Edit the `model_name` argument in `generate_brief()` to switch models
(e.g. `gemini-1.5-pro`, `gemini-2.0-flash`).

The `gemini:` block in `config.yaml` documents the current selection but is
not read at runtime.

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/run` | Trigger full pipeline; streams progress via SSE |
| `GET` | `/api/brief/latest` | Latest briefing `{markdown, timestamp, item_count}` |
| `GET` | `/api/briefs` | List of past briefings |
| `GET` | `/api/brief/{id}` | Specific past briefing |
| `GET` | `/api/status` | Source health: last checked, ok/error, item count |
| `GET` | `/api/flights` | Current filtered flight picture |
| `GET` | `/health` | Uptime check — always 200 |

## Registering for ACLED

1. Visit https://developer.acleddata.com/
2. Create a free account.
3. Copy the API key and email into `.env` as `ACLED_API_KEY` and `ACLED_EMAIL`.

ACLED covers conflict events in the Middle East (region 11) and Eastern Europe (region 12) going back to 1997; the pipeline filters to the last 24 hours.

## OpenSky rate limits

The OpenSky Network allows 1 anonymous request per 10 seconds.
SENTINEL-BRIEF enforces an 11-second gap between each of the four bounding-box queries.
Total flight collection time is approximately 33–40 seconds per pipeline run.

## Project structure

```
sentinel/
  collect/
    flights.py     — OpenSky Network collector
    web.py         — ISW scraper, RSS feeds, ACLED API
  process/
    normalize.py   — Common item schema
    dedupe.py      — MD5-hash deduplication
    tagger.py      — Region / confidence / priority tagging
  brief/
    prompt.py      — Gemini API call
config.py          — YAML + env loader
main.py            — FastAPI app
frontend/
  index.html       — Single-file mobile-first UI
config.yaml        — Watchlist, regions, source toggles
.env.example       — Environment variable template
requirements.txt
railway.toml
```
