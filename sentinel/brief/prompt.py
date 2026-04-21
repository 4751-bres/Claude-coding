import anthropic

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 2000

SYSTEM_PROMPT = (
    "You are a senior strategic intelligence analyst. Produce a structured daily brief in markdown.\n"
    "Format:\n"
    "**EXECUTIVE SUMMARY** — 3 sentences max, most critical developments only.\n"
    "Then sections by theater: **IRAN-ISRAEL**, **BLACK SEA / UKRAINE**, **NATO / EUROPE**, **OTHER**.\n"
    "For each item state: what happened, source reliability, and analytical significance in 2-3 sentences.\n"
    "End with **WATCH LIST** — exactly 3 developments to monitor in the next 24 hours with reasoning.\n"
    "Apply strict OSINT discipline: clearly distinguish confirmed from inferred. Never editorialize."
)


def _format_items(items: list[dict]) -> str:
    lines: list[str] = []
    for item in items:
        ts = item.get("timestamp", "")[:19].replace("T", " ")
        region = item.get("region", "OTHER")
        confidence = item.get("confidence", "unverified")
        source = item.get("source", "unknown").upper()
        content = item.get("content", "")
        priority = " [HIGH_PRIORITY]" if item.get("high_priority") else ""
        lines.append(f"[{ts}] [{region}] [{confidence}]{priority} {source}: {content}")
    return "\n".join(lines)


async def generate_brief(items: list[dict]) -> str:
    client = anthropic.AsyncAnthropic()

    user_message = _format_items(items)
    if not user_message.strip():
        user_message = (
            "No intelligence items were collected in this cycle. "
            "Produce a brief noting the absence of data and any implications."
        )

    message = await client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    return message.content[0].text
