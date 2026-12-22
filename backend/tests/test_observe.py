from typing import Any, cast

import pytest

from app.observe import RefNotFoundError, locate_ref, render, render_control


def test_render_control_plain() -> None:
    assert render_control({"ref": 4, "role": "button", "name": "Save"}) == '[4] button "Save"'


def test_render_control_with_state() -> None:
    line = render_control(
        {
            "ref": 2,
            "role": "textbox",
            "name": "Last Name",
            "value": "Lovelace",
            "required": True,
            "error": "Required",
        }
    )
    assert line == '[2] textbox "Last Name" value="Lovelace" required error="Required"'


def test_render_control_flags_and_options() -> None:
    line = render_control(
        {
            "ref": 9,
            "role": "combobox",
            "name": "Salutation",
            "group": "Name",
            "disabled": True,
            "checked": False,
            "options": ["Mr.", "Ms."],
        }
    )
    assert 'group="Name"' in line
    assert "unchecked" in line
    assert "disabled" in line
    assert 'options="Mr. | Ms."' in line


def test_render_control_replaces_double_quotes() -> None:
    line = render_control({"ref": 1, "role": "textbox", "name": 'say "hi"'})
    assert line == "[1] textbox \"say 'hi'\""


def test_render_page_sections() -> None:
    data: dict[str, Any] = {
        "title": "Create Contact",
        "url": "#Contact/create",
        "headings": ["Contacts", "Create"],
        "toasts": ["Saved"],
        "popovers": ["Required"],
        "modal": "Duplicate found",
        "scope": "main",
        "controls": [{"ref": 1, "role": "button", "name": "Save"}],
        "truncated": 3,
        "text": "Some text",
    }
    text = render(data)
    assert text.splitlines()[0] == "Page: Create Contact (#Contact/create)"
    assert "Headings: Contacts / Create" in text
    assert 'Toast: "Saved"' in text
    assert 'Popover: "Required"' in text
    assert "Modal open: Duplicate found" in text
    assert "Controls (main, 1, 3 more not shown):" in text
    assert '[1] button "Save"' in text
    assert text.endswith("Text:\nSome text")


def test_render_empty_page() -> None:
    text = render({"controls": []})
    assert "Controls (main, 0):" in text


class _Page:
    def locator(self, selector: str) -> str:
        return selector


def test_locate_ref_builds_a_selector() -> None:
    located: Any = locate_ref(cast(Any, _Page()), 7)
    assert located == '[data-aref="7"]'


@pytest.mark.parametrize("bad", [-1, True, "3", 2.5, None])
def test_locate_ref_rejects_bad_refs(bad: Any) -> None:
    with pytest.raises(RefNotFoundError):
        locate_ref(cast(Any, _Page()), bad)
