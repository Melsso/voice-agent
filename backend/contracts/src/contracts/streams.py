from typing import Any

StreamEntry = tuple[str, dict[str, str]]


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _entry(entry_id: Any, fields: Any) -> StreamEntry:
    return _text(entry_id), {_text(k): _text(v) for k, v in (fields or {}).items()}


def read_entries(response: Any) -> list[StreamEntry]:
    entries: list[StreamEntry] = []
    for _stream, items in response or []:
        entries.extend(_entry(entry_id, fields) for entry_id, fields in items)
    return entries


def range_entries(response: Any) -> list[StreamEntry]:
    return [_entry(entry_id, fields) for entry_id, fields in response or []]