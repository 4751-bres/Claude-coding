import hashlib


def _content_hash(item: dict) -> str:
    return hashlib.sha256(item.get("content", "").encode()).hexdigest()


def deduplicate(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    unique: list[dict] = []
    for item in items:
        h = _content_hash(item)
        if h not in seen:
            seen.add(h)
            unique.append(item)
    return unique
