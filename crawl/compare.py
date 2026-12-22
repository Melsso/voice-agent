"""Compare two interface maps and show how much of each the agent actually receives.
Run from backend/:
    uv run python ../crawl/compare.py packs/espocrm/map.json ../crawl/map.new.json
"""

import json
import sys
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from packs.espocrm.pack import MAP_MAX_CHARS, describe_entity, render_map  # noqa: E402


def load(path: str) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: not a map")
    return data


def by_route(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["route"]: e for e in data.get("entities", [])}


def fields_of(entity: dict[str, Any]) -> dict[str, dict[str, Any]]:
    create = entity.get("create") or {}
    return {f["label"]: f for f in create.get("fields", [])}


def listdiff(label: str, old: Any, new: Any) -> list[str]:
    a, b = set(old or []), set(new or [])
    out: list[str] = []
    if b - a:
        out.append(f"{label} added: {', '.join(sorted(b - a))}")
    if a - b:
        out.append(f"{label} removed: {', '.join(sorted(a - b))}")
    return out


def diff_entity(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    out = listdiff("columns", old.get("columns"), new.get("columns"))
    if bool(old.get("create")) != bool(new.get("create")):
        out.append("create form " + ("appeared" if new.get("create") else "disappeared"))
    old_fields, new_fields = fields_of(old), fields_of(new)
    out += listdiff("fields", old_fields, new_fields)
    for label in sorted(set(old_fields) & set(new_fields)):
        a, b = old_fields[label], new_fields[label]
        if bool(a.get("required")) != bool(b.get("required")):
            out.append(f"field {label}: required {bool(a.get('required'))} to {bool(b.get('required'))}")
        if a.get("kind") and b.get("kind") and a["kind"] != b["kind"]:
            out.append(f"field {label}: kind {a['kind']} to {b['kind']}")
        out += listdiff(f"field {label} options", a.get("options"), b.get("options"))
    if "filters" in old:
        out += listdiff("filters", old.get("filters"), new.get("filters"))
    elif new.get("filters"):
        out.append("filters: the old map has none")
    old_menu = (old.get("record") or {}).get("menu") if "record" in old else None
    new_menu = (new.get("record") or {}).get("menu")
    if old_menu is not None:
        out += listdiff("record menu", old_menu, new_menu)
    elif new_menu:
        out.append("record menu: the old map has none")
    return out


def coverage(name: str, data: dict[str, Any]) -> None:
    text = render_map(data)
    entities = data.get("entities", [])
    kept = [e["route"] for e in entities if describe_entity(e) in text]
    dropped = [e["route"] for e in entities if e["route"] not in kept]
    print(f"{name}: {len(entities)} entities, crawled {data.get('crawled_at', '?')}")
    print(f"  the agent receives {len(text)} of {MAP_MAX_CHARS} characters: {len(kept)} entities")
    if dropped:
        print(f"  cut off by the size cap: {', '.join(dropped)}")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: compare.py OLD.json NEW.json")
    old, new = load(sys.argv[1]), load(sys.argv[2])
    old_map, new_map = by_route(old), by_route(new)
    print("== coverage")
    coverage("old", old)
    coverage("new", new)
    print("\n== entities")
    gone = sorted(set(old_map) - set(new_map))
    fresh = sorted(set(new_map) - set(old_map))
    print(f"only in old: {', '.join(gone) or 'none'}")
    print(f"only in new: {', '.join(fresh) or 'none'}")
    print("\n== differences")
    changed = 0
    for route in sorted(set(old_map) & set(new_map)):
        lines = diff_entity(old_map[route], new_map[route])
        if lines:
            changed += 1
            print(route)
            for line in lines:
                print(f"  {line}")
    if not changed:
        print("no differences in shared entities")
    print("\n== suspicious entries in the new map")
    for route, entity in new_map.items():
        if not entity.get("columns"):
            print(f"{route}: no columns read")
        if entity.get("create") is None:
            print(f"{route}: no create form")


if __name__ == "__main__":
    main()
