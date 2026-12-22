from app.matching import strip_ids


def test_ids_are_removed_with_their_lead_in() -> None:
    text = "Removing the Eve Martin contact with id 2f1379bc05e074b0b, the one with email a@b.co."
    assert strip_ids(text) == "Removing the Eve Martin contact, the one with email a@b.co."


def test_text_without_ids_is_unchanged() -> None:
    assert strip_ids("Saved Ada Lovelace.") == "Saved Ada Lovelace."
