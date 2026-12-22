import re


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def first_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def pick_option(options: list[str], wanted: str) -> str | None:
    target = normalize(wanted)
    if not target:
        return None
    named = [o for o in options if normalize(o)]
    exact = [o for o in named if normalize(o) == target]
    if exact:
        return exact[0]
    starts = [o for o in named if normalize(o).startswith(target)]
    if len(starts) == 1:
        return starts[0]
    inside = [o for o in named if target in normalize(o)]
    if len(inside) == 1:
        return inside[0]
    return None


def pick_candidate(candidates: list[str], wanted: str, index: int | None = None) -> int | None:
    if index is not None:
        return index - 1 if 1 <= index <= len(candidates) else None
    target = normalize(wanted)
    heads = [normalize(first_line(c)) for c in candidates]
    exact = [i for i, h in enumerate(heads) if h == target]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    if len(candidates) == 1:
        return 0
    starts = [i for i, h in enumerate(heads) if h.startswith(target)]
    if len(starts) == 1:
        return starts[0]
    return None


_ID_TOKEN = re.compile(
    r"(?:(?:\b(?:with|its|the)\s+)?(?:record\s+)?\bids?\b(?:\s+is)?[:\s]*)?\b[0-9a-f]{15,}\b",
    re.IGNORECASE,
)


def strip_ids(text: str) -> str:
    cleaned = _ID_TOKEN.sub("", text)
    cleaned = re.sub(r"\s+([,.;!?])", r"\1", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()
