"""Deduplicate items by MD5 hash of their content field."""

import hashlib
import logging

log = logging.getLogger(__name__)


def deduplicate(items: list) -> list:
    seen: set[str] = set()
    result: list = []

    for item in items:
        h = hashlib.md5(item["content"].encode("utf-8", errors="replace")).hexdigest()
        if h not in seen:
            seen.add(h)
            result.append(item)

    removed = len(items) - len(result)
    if removed:
        log.info("Deduplication removed %d duplicate(s), %d remain", removed, len(result))

    return result
