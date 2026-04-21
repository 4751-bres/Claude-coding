import os
from datetime import datetime, timedelta, timezone

import feedparser
import httpx
from bs4 import BeautifulSoup

_UA = "Mozilla/5.0 (compatible; SENTINEL-BRIEF/1.0; +https://github.com)"

REUTERS_KEYWORDS = [
    "iran", "israel", "pentagon", "hezbollah", "hamas", "gaza",
    "us military", "syria", "lebanon", "hormuz", "idf", "irgc",
]

ISW_BASE = "https://www.understandingwar.org"
ISW_FEED = f"{ISW_BASE}/publications/iswreports"

POLITICO_RSS_URLS = [
    "https://www.politico.eu/feed/",
    "https://www.politico.eu/rss/",
]

REUTERS_RSS_URLS = [
    "https://feeds.reuters.com/reuters/worldNews",
    "https://feeds.reuters.com/reuters/topNews",
    "https://www.reutersagency.com/feed/?best-topics=political-general&post_type=best",
]


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    return await client.get(url, headers={"User-Agent": _UA}, timeout=30, follow_redirects=True)


# ---------------------------------------------------------------------------
# ISW
# ---------------------------------------------------------------------------

async def fetch_isw() -> list[dict]:
    async with httpx.AsyncClient() as client:
        # Try RSS first
        for rss_url in [f"{ISW_BASE}/rss.xml", f"{ISW_BASE}/feed"]:
            try:
                resp = await _get(client, rss_url)
                if resp.status_code == 200:
                    feed = feedparser.parse(resp.text)
                    if feed.entries:
                        entry = feed.entries[0]
                        title = entry.get("title", "ISW Update")
                        summary = BeautifulSoup(
                            entry.get("summary", entry.get("description", "")), "html.parser"
                        ).get_text(" ", strip=True)[:1200]
                        link = entry.get("link", rss_url)
                        return [{
                            "source": "isw",
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "raw": {"url": link, "title": title},
                            "content": f"{title}\n\n{summary}",
                        }]
            except Exception:
                pass

        # Fall back to scraping the publications page
        resp = await _get(client, ISW_FEED)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        article_url = None
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if any(k in href for k in ["/report/", "/backgrounder/", "/assessment/"]):
                article_url = href if href.startswith("http") else ISW_BASE + href
                break

        if not article_url:
            # Grab any internal link that looks like a publication
            for a in soup.select("article a[href], .view-content a[href], h3 a[href]"):
                href = a["href"]
                if href.startswith("/") and len(href) > 10:
                    article_url = ISW_BASE + href
                    break

        if not article_url:
            raise RuntimeError("Could not find ISW article link")

        resp2 = await _get(client, article_url)
        resp2.raise_for_status()
        soup2 = BeautifulSoup(resp2.text, "html.parser")

        title_el = soup2.find("h1") or soup2.find("h2")
        title = title_el.get_text(strip=True) if title_el else "ISW Daily Update"

        body = (
            soup2.find("div", class_="field-items")
            or soup2.find("div", class_="node-body")
            or soup2.find("article")
            or soup2.find("main")
        )

        paragraphs: list[str] = []
        if body:
            for p in body.find_all("p"):
                text = p.get_text(" ", strip=True)
                if len(text) > 60:
                    paragraphs.append(text)
                if len(paragraphs) >= 3:
                    break

        content = title + "\n\n" + "\n\n".join(paragraphs)
        return [{
            "source": "isw",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"url": article_url, "title": title},
            "content": content,
        }]


# ---------------------------------------------------------------------------
# Politico EU RSS
# ---------------------------------------------------------------------------

async def fetch_politico_rss() -> list[dict]:
    async with httpx.AsyncClient() as client:
        last_err: Exception | None = None
        for url in POLITICO_RSS_URLS:
            try:
                resp = await _get(client, url)
                resp.raise_for_status()
                feed = feedparser.parse(resp.text)
                if not feed.entries:
                    continue

                items: list[dict] = []
                for entry in feed.entries[:10]:
                    title = entry.get("title", "")
                    summary = BeautifulSoup(
                        entry.get("summary", entry.get("description", "")), "html.parser"
                    ).get_text(" ", strip=True)[:600]
                    link = entry.get("link", "")
                    items.append({
                        "source": "politico",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "raw": {"url": link, "title": title},
                        "content": f"{title}: {summary}",
                    })
                return items
            except Exception as e:
                last_err = e
        raise RuntimeError(f"All Politico RSS URLs failed: {last_err}")


# ---------------------------------------------------------------------------
# Reuters RSS
# ---------------------------------------------------------------------------

async def fetch_reuters_rss() -> list[dict]:
    seen_titles: set[str] = set()
    items: list[dict] = []

    async with httpx.AsyncClient() as client:
        for url in REUTERS_RSS_URLS:
            try:
                resp = await _get(client, url)
                resp.raise_for_status()
                feed = feedparser.parse(resp.text)

                for entry in feed.entries[:25]:
                    title = entry.get("title", "")
                    summary = BeautifulSoup(
                        entry.get("summary", entry.get("description", "")), "html.parser"
                    ).get_text(" ", strip=True)[:600]
                    link = entry.get("link", "")

                    combined = (title + " " + summary).lower()
                    if not any(kw in combined for kw in REUTERS_KEYWORDS):
                        continue
                    if title in seen_titles:
                        continue
                    seen_titles.add(title)

                    items.append({
                        "source": "reuters",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "raw": {"url": link, "title": title},
                        "content": f"{title}: {summary}",
                    })
                    if len(items) >= 10:
                        break
            except Exception as e:
                print(f"[reuters] Warning: {url} failed — {e}")

            if len(items) >= 10:
                break

    return items[:10]


# ---------------------------------------------------------------------------
# ACLED
# ---------------------------------------------------------------------------

async def fetch_acled() -> list[dict]:
    api_key = os.getenv("ACLED_API_KEY")
    if not api_key:
        raise RuntimeError("ACLED_API_KEY not set")

    email = os.getenv("ACLED_EMAIL", "")
    if not email:
        raise RuntimeError("ACLED_EMAIL not set — required alongside ACLED_API_KEY")

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    params = {
        "key": api_key,
        "email": email,
        "event_date": yesterday,
        "event_date_where": "BETWEEN",
        "event_date2": today,
        # ACLED region codes: 11=Middle East, 4=Eastern Europe (Ukraine)
        "region": "11|4",
        "limit": 50,
        "fields": "event_date|event_type|country|location|latitude|longitude|source|notes",
    }

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get("https://api.acleddata.com/acled/read", params=params)
        resp.raise_for_status()
        data = resp.json()

    items: list[dict] = []
    for event in data.get("data", []):
        notes = (event.get("notes") or "")[:400]
        content = (
            f"[ACLED] {event.get('event_type', 'Event')} in "
            f"{event.get('location', '')}, {event.get('country', '')} "
            f"on {event.get('event_date', '')}: {notes}"
        )
        items.append({
            "source": "acled",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {k: event.get(k) for k in ["event_date", "event_type", "country", "location", "source"]},
            "content": content,
        })
    return items
