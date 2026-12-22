import json
from pathlib import Path

from packs.espocrm.pack import BASE_KNOWLEDGE, MAP_MAX_CHARS, build_knowledge, load_map, render_map

SAMPLE = {
    "crawled_at": "2026-12-18",
    "entities": [
        {
            "route": "#Account",
            "label": "Accounts",
            "columns": ["Name", "Website"],
            "create": {
                "route": "#Account/create",
                "fields": [
                    {"label": "Name", "required": True, "options": []},
                    {"label": "Type", "required": False, "options": ["Customer", "Investor"]},
                ],
            },
        },
        {"route": "#Report", "label": "Reports", "columns": [], "create": None},
    ],
}


def test_render_map_lists_columns_required_fields_and_options() -> None:
    text = render_map(SAMPLE)
    assert "2026-12-18" in text
    assert "- Accounts (#Account): columns Name, Website." in text
    assert "create form: Name*, Type [Customer, Investor]" in text
    assert "- Reports (#Report): columns not read. no create form." in text


def test_render_map_lists_filters_kinds_and_the_record_menu() -> None:
    data = {
        "entities": [
            {
                "route": "#Contact",
                "label": "Contacts",
                "columns": ["Name"],
                "filters": ["Phone", "Email"],
                "record": {"menu": ["Remove", "Duplicate"]},
                "create": {
                    "route": "#Contact/create",
                    "fields": [
                        {"label": "Birthday", "kind": "date", "options": []},
                        {"label": "Accounts", "kind": "link", "options": []},
                    ],
                },
            }
        ]
    }
    text = render_map(data)
    assert "create form: Birthday (date), Accounts (link)." in text
    assert "Filters: Phone, Email." in text
    assert "Record menu: Remove, Duplicate." in text


def test_render_map_respects_the_size_cap() -> None:
    many = {
        "entities": [
            {"route": f"#E{i}", "label": f"Entity {i}", "columns": ["Name"] * 40, "create": None}
            for i in range(500)
        ]
    }
    assert len(render_map(many)) <= MAP_MAX_CHARS


def test_load_map_reads_a_file(tmp_path: Path) -> None:
    path = tmp_path / "map.json"
    path.write_text(json.dumps(SAMPLE), encoding="utf-8")
    assert "Accounts" in load_map(path)


def test_load_map_ignores_missing_or_broken_files(tmp_path: Path) -> None:
    assert load_map(tmp_path / "missing.json") == ""
    broken = tmp_path / "broken.json"
    broken.write_text("{nope", encoding="utf-8")
    assert load_map(broken) == ""
    listing = tmp_path / "list.json"
    listing.write_text("[]", encoding="utf-8")
    assert load_map(listing) == ""


def test_build_knowledge_appends_the_map_only_when_present(tmp_path: Path) -> None:
    assert build_knowledge(tmp_path / "missing.json") == BASE_KNOWLEDGE
    path = tmp_path / "map.json"
    path.write_text(json.dumps(SAMPLE), encoding="utf-8")
    text = build_knowledge(path)
    assert text.startswith(BASE_KNOWLEDGE)
    assert "## Interface map" in text
