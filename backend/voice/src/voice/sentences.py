import re

_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")


class SentenceChunker:
    def __init__(self, min_chars: int = 20) -> None:
        self._min_chars = min_chars
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        sentences: list[str] = []

        while True:
            boundary = next(
                (m for m in _BOUNDARY.finditer(self._buffer) if m.start() >= self._min_chars),
                None,
            )
            if boundary is None:
                break
            sentence = self._buffer[: boundary.start()].strip()
            self._buffer = self._buffer[boundary.end() :]
            if sentence:
                sentences.append(sentence)

        return sentences

    def flush(self) -> str | None:
        rest = self._buffer.strip()
        self._buffer = ""
        return rest or None


def split_sentences(text: str) -> list[str]:
    chunker = SentenceChunker()
    sentences = chunker.feed(text)
    tail = chunker.flush()
    if tail:
        sentences.append(tail)
    return sentences