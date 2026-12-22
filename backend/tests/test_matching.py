import pytest

from app.matching import first_line, normalize, pick_candidate, pick_option


def test_normalize_and_first_line() -> None:
    assert normalize("  Mr.   Smith ") == "mr. smith"
    assert first_line("\n  Acme Corp \nCustomer") == "Acme Corp"
    assert first_line("") == ""


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        ("mobile", "Mobile"),
        ("Fax", "Fax"),
        ("off", "Office"),
        ("fic", "Office"),
        ("", None),
        ("pager", None),
        ("o", None),
    ],
)
def test_pick_option(wanted: str, expected: str | None) -> None:
    assert pick_option(["", "Mobile", "Office", "Home", "Fax", "Other"], wanted) == expected


def test_pick_option_prefers_an_exact_match() -> None:
    assert pick_option(["Home", "Home office"], "home") == "Home"


def test_pick_candidate_by_exact_name() -> None:
    candidates = ["Acme Corp\nCustomer", "Acme Ltd\nPartner"]
    assert pick_candidate(candidates, "acme ltd") == 1


def test_pick_candidate_takes_a_single_suggestion() -> None:
    assert pick_candidate(["Globex Corporation"], "glob") == 0


def test_pick_candidate_is_ambiguous_with_several_matches() -> None:
    assert pick_candidate(["Acme Corp", "Acme Ltd"], "acme") is None
    assert pick_candidate(["Acme", "Acme"], "acme") is None


def test_pick_candidate_by_prefix_when_unique() -> None:
    assert pick_candidate(["Acme Corp", "Globex"], "acm") == 0


def test_pick_candidate_by_index() -> None:
    candidates = ["Acme", "Acme"]
    assert pick_candidate(candidates, "acme", index=2) == 1
    assert pick_candidate(candidates, "acme", index=3) is None
    assert pick_candidate(candidates, "acme", index=0) is None
