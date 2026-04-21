# SENTINEL-BRIEF

Web-based OSINT aggregator that collects open-source intelligence and generates a daily geopolitical briefing using the Claude API. Fully usable from a mobile browser.

## Architecture

```
COLLECT → PROCESS → BRIEF
```

1. **COLLECT** — flight tracking (OpenSky), ISW scrape, Politico/Reuters RSS, ACLED API
2. **PROCESS** — normalize → deduplicate → tag with region/confidence/priority
3. **BRIEF** — send processed intel to Claude API, receive structured markdown briefing

## Prerequisites

- Python 3.11+
- An [Anthropic API key](https://console.anthropic.com/)
- (Optional) An [ACLED API key](https://acleddata.com/sign-up/) — free registration

## Local Setup

```bash
# 1. Clone
git clone https://github.com/4751-bres/claude-coding.git
cd claude-coding

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
cp .env.example .env
# Edit .env and set ANTHROPIC_API_KEY (and optionally ACLED_API_KEY + ACLED_EMAIL)

# 4. Start the server
uvicorn main:app --reload

# Open http://localhost:8000 in your browser
```

## Railway Deployment

1. Push this repository to GitHub (already done on this branch).
2. Create a new [Railway](https://railway.app) project → **Deploy from GitHub repo**.
3. Set environment variables in Railway's **Variables** panel:
   - `ANTHROPIC_API_KEY` — required
   - `ACLED_API_KEY` — optional
   - `ACLED_EMAIL` — required if ACLED_API_KEY is set
4. Railway auto-detects `railway.toml` and runs:
   ```
   uvicorn main:app --host 0.0.0.0 --port $PORT
   ```
5. Health-check endpoint: `GET /health`

## Watchlist Keywords

Edit `config.yaml` → `watchlist` to add or remove terms:

```yaml
watchlist:
  - Kogălniceanu
  - SAMP/T
  - your new term here
```

Keywords are case-insensitive. Items matching any keyword are flagged `HIGH_PRIORITY` and surfaced prominently in the Claude prompt.

## Source Setup

| Source | Auth | Notes |
|--------|------|-------|
| OpenSky Network | None | 1 req/10 s rate limit enforced automatically |
| ISW | None | Scraped from understandingwar.org |
| Politico EU | None | RSS feed |
| Reuters | None | RSS feed, filtered by keyword |
| ACLED | API key + email | Register free at https://acleddata.com/sign-up/ |

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/run` | Trigger full pipeline (SSE stream) |
| `GET` | `/api/brief/latest` | Latest briefing |
| `GET` | `/api/briefs` | List all briefings |
| `GET` | `/api/brief/{id}` | Specific briefing by ID |
| `GET` | `/api/status` | Per-source health status |
| `GET` | `/api/flights` | Current filtered flight picture |
| `GET` | `/health` | Uptime check (always 200) |

## Project Structure

```
sentinel/
  collect/
    flights.py      OpenSky Network bounding-box queries
    web.py          ISW scrape, Politico/Reuters RSS, ACLED API
  process/
    normalize.py    Ensure consistent item shape
    dedupe.py       SHA-256 content deduplication
    tagger.py       Region + confidence + priority tagging
  brief/
    prompt.py       Claude API call + prompt construction
  config.py         Load config.yaml
main.py             FastAPI app, SSE pipeline, all endpoints
frontend/
  index.html        Single-file mobile-first UI
config.yaml         Watchlist, regions, source toggles
.env.example        Environment variable template
requirements.txt
railway.toml        Railway deployment config
```
