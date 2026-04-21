"""Gemini API briefing generator."""

import asyncio
import logging

import google.generativeai as genai

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a senior strategic intelligence analyst. "
    "Produce a structured daily brief in markdown.\n"
    "Format:\n"
    "**EXECUTIVE SUMMARY** — 3 sentences max, most critical developments only.\n"
    "Then sections by theater: **IRAN-ISRAEL**, **BLACK SEA / UKRAINE**, "
    "**NATO / EUROPE**, **OTHER**.\n"
    "For each item state: what happened, source reliability, and analytical "
    "significance in 2-3 sentences.\n"
    "End with **WATCH LIST** — exactly 3 developments to monitor in the next "
    "24 hours with reasoning.\n"
    "Apply strict OSINT discipline: clearly distinguish confirmed from inferred. "
    "Never editorialize."
)

# Cap items fed to the model to keep input tokens manageable
_MAX_ITEMS = 60


def _format_items(items: list) -> str:
    lines: list[str] = []
    for item in items[:_MAX_ITEMS]:
        ts = item.get("timestamp", "")[:16]
        region = item.get("region", "OTHER")
        confidence = item.get("confidence", "unverified")
        source = item.get("source", "unknown")
        content = item.get("content", "").strip()
        priority_tag = "[HIGH] " if item.get("high_priority") else ""
        lines.append(
            f"{priority_tag}[{ts}] [{region}] [{confidence}] {source}: {content}"
        )
    return "\n".join(lines)


async def generate_brief(items: list, api_key: str, config: dict) -> str:
    """Call Gemini and return a markdown briefing string."""
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name="gemini-2.5-pro",
        system_instruction=SYSTEM_PROMPT,
    )

    user_content = _format_items(items)
    if not user_content:
        user_content = "No intelligence items collected in the past 24 hours."

    log.info("Calling Gemini gemini-2.5-pro with %d items", len(items))
    response = await asyncio.to_thread(model.generate_content, user_content)
    log.info("Brief generated")
    return response.text
