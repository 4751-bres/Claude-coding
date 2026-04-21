"""Web-source collector: ISW, Politico EU RSS, Reuters RSS, ACLED API."""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import feedparser
import httpx
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

ISW_INDEX_URL = "https://understandingwar.org/ukraine-conflict-updates"
ISW_BASE = "https://understandingwar.org"

POLITICO_RSS = "https://www.politico.eu/feed/"

REUTERS_RSS_URLS = [
    "https://feeds.reuters.com/reuters/worldNews",
    "https://feeds.reuters.com/Reuters/worldNews",
    "https://www.reutersagency.com/feed/?best-topics=political-general&post_type=best",
]

REUTERS_FILTER_KEYWORDS = [
    "iran", "israel", "idf", "irgc", "us military", "pentagon", "strike",
    "missile", "drone", "nuclear", "hezbollah", "hamas", "houthi",
    "ukraine", "russia", "nato", "military",
]

ACLED_API_URL = "https://api.acleddata.com/acled/read"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; SENTINEL-BRIEF/1.0; "
        "+https://github.com/sentinel-brief)"
    )
}


# ---------------------------------------------------------------------------
# ISW scraper
# ---------------------------------------------------------------------------

async def _scrape_isw(client: httpx.AsyncClient) -> tuple[list, Optional[str]]:
    try:
        resp = await client.get(ISW_INDEX_URL, timeout=30.0)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")

        # Find the first link to a backgrounder / campaign-assessment article
        article_url: Optional[str] = None
        for a in soup.find_all("a", href=True):
            href: str = a["href"]
            if any(
                kw in href
                for kw in (
                    "backgrounder",
                    "offensive-campaign-assessment",
                    "ukraine-conflict",
                    "russia-ukraine",
                )
            ):
                if href.startswith("http"):
                    article_url = href
                elif href.startswith("/"):
                    article_url = ISW_BASE + href
                if article_url:
                    break

        if not article_url:
            return [], "Could not locate latest ISW article link"

        art_resp = await client.get(article_url, timeout=30.0)
        art_resp.raise_for_status()
        art_soup = BeautifulSoup(art_resp.text, "lxml")

        title_el = art_soup.find("h1")
        title = title_el.get_text(strip=True) if title_el else "ISW Daily Update"

        # Try known Drupal / Wordpress content containers in order
        content_area = (
            art_soup.find("div", class_="field-items")
            or art_soup.find("div", class_="field--name-body")
            or art_soup.find("div", class_="node__content")
            or art_soup.find("article")
            or art_soup.find("main")
        )

        paragraphs: list[str] = []
        if content_area:
            for p in content_area.find_all("p"):
                text = p.get_text(strip=True)
                if text and len(text) > 60:
                    paragraphs.append(text)
                if len(paragraphs) >= 3:
                    break

        if not paragraphs:
            return [], "Could not extract article paragraphs from ISW page"

        content = title + "\n\n" + "\n\n".join(paragraphs)
        return [
            {
                "source": "isw",
                "title": title,
                "content": content,
                "url": article_url,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ], None

    except Exception as exc:
        return [], str(exc)


# ---------------------------------------------------------------------------
# RSS helpers
# ---------------------------------------------------------------------------

def _struct_to_iso(st) -> str:
    if st is None:
        return datetime.now(timezone.utc).isoformat()
    try:
        return datetime(*st[:6], tzinfo=timezone.utc).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


def _parse_feed_sync(raw: str) -> object:
    return feedparser.parse(raw)


async def _fetch_rss(
    client: httpx.AsyncClient,
    urls: list[str],
    keywords: Optional[list[str]] = None,
    max_items: int = 10,
    source_tag: str = "rss",
) -> tuple[list, Optional[str]]:
    raw_text: Optional[str] = None
    last_err: Optional[str] = None

    for url in urls:
        try:
            resp = await client.get(url, timeout=30.0)
            resp.raise_for_status()
            raw_text = resp.text
            break
        except Exception as exc:
            last_err = str(exc)
            log.warning("RSS fetch failed %s: %s", url, exc)

    if raw_text is None:
        return [], last_err or "All RSS URLs failed"

    feed = await asyncio.to_thread(_parse_feed_sync, raw_text)

    items: list[dict] = []
    for entry in feed.entries:
        title = entry.get("title", "")
        summary = (
            entry.get("summary", "")
            or entry.get("description", "")
            or entry.get("content", [{}])[0].get("value", "")
        )
        content = f"{title}. {summary}".strip()

        if keywords:
            content_lower = content.lower()
            if not any(kw.lower() in content_lower for kw in keywords):
                continue

        ts = _struct_to_iso(entry.get("published_parsed") or entry.get("updated_parsed"))

        items.append({
            "source": source_tag,
            "title": title,
            "content": content,
            "url": entry.get("link", ""),
            "timestamp": ts,
        })

        if len(items) >= max_items:
            break

    return items, None


# ---------------------------------------------------------------------------
# ACLED
# ---------------------------------------------------------------------------

async def _fetch_acled(config: dict) -> tuple[list, Optional[str]]:
    api_key = os.getenv("ACLED_API_KEY", "").strip()
    acled_email = os.getenv("ACLED_EMAIL", "").strip()

    if not api_key:
        return [], "ACLED_API_KEY not set — skipping ACLED source"
    if not acled_email:
        return [], "ACLED_EMAIL not set — skipping ACLED source"

    from_date = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d")

    params = {
        "key": api_key,
        "email": acled_email,
        "region": "11|12",          # 11 = Middle East, 12 = Eastern Europe
        "event_date": from_date,
        "event_date_where": ">=",
        "limit": 50,
        "page": 1,
        "fields": (
            "event_date|event_type|sub_event_type|actor1|actor2"
            "|country|location|notes|fatalities|source"
        ),
    }

    try:
        async with httpx.AsyncClient(headers=_HEADERS) as client:
            resp = await client.get(ACLED_API_URL, params=params, timeout=30.0)
            resp.raise_for_status()
            data = resp.json()

        items: list[dict] = []
        for ev in data.get("data", []):
            country = ev.get("country", "")
            location = ev.get("location", "")
            event_type = ev.get("event_type", "")
            sub_event = ev.get("sub_event_type", "")
            actor1 = ev.get("actor1", "")
            actor2 = ev.get("actor2", "")
            notes = (ev.get("notes") or "")[:300]
            fatalities = ev.get("fatalities", 0)
            event_date = ev.get("event_date", "")
            src = ev.get("source", "ACLED")

            content = (
                f"{event_type} ({sub_event}) in {location}, {country}: "
                f"{actor1} vs {actor2}. "
                f"Fatalities: {fatalities}. "
                f"{notes} [Source: {src}]"
            ).strip()

            ts = (
                f"{event_date}T00:00:00+00:00"
                if event_date
                else datetime.now(timezone.utc).isoformat()
            )

            items.append({
                "source": "acled",
                "content": content,
                "country": country,
                "location": location,
                "event_type": event_type,
                "url": None,
                "timestamp": ts,
            })

        return items, None

    except Exception as exc:
        return [], str(exc)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

async def collect_web(config: dict) -> tuple[dict, dict]:
    """Return (web_data, errors).

    web_data keys: isw, politico, reuters, acled
    errors keys: same — value is None if OK, string if failed
    """
    web_data: dict = {}
    errors: dict = {}

    async with httpx.AsyncClient(
        headers=_HEADERS, follow_redirects=True
    ) as client:
        isw_items, isw_err = await _scrape_isw(client)
        web_data["isw"] = isw_items
        if isw_err:
            errors["isw"] = isw_err

        politico_items, pol_err = await _fetch_rss(
            client,
            [POLITICO_RSS],
            keywords=None,
            max_items=10,
            source_tag="politico",
        )
        web_data["politico"] = politico_items
        if pol_err:
            errors["politico"] = pol_err

        reuters_items, reu_err = await _fetch_rss(
            client,
            REUTERS_RSS_URLS,
            keywords=REUTERS_FILTER_KEYWORDS,
            max_items=10,
            source_tag="reuters",
        )
        web_data["reuters"] = reuters_items
        if reu_err:
            errors["reuters"] = reu_err

    acled_items, acled_err = await _fetch_acled(config)
    web_data["acled"] = acled_items
    if acled_err:
        errors["acled"] = acled_err

    return web_data, errors
