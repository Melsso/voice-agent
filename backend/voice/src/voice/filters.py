import re

_PHANTOMS = {
    "thank you",
    "thanks",
    "thanks for watching",
    "thank you for watching",
    "you",
    "bye",
    "okay",
    "ok",
    "uh",
    "um",
    "hmm",
}


def clean_transcript(text: str) -> str:
    stripped = text.strip()
    normalized = re.sub(r"[^\w\s']", "", stripped).strip().lower()
    if not any(c.isalnum() for c in normalized) or normalized in _PHANTOMS:
        return ""
    return stripped