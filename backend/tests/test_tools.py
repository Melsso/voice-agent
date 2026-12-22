import asyncio
from typing import Any

import pytest

from app import agent as agent_module
from app import tools as tools_module
from app.agent import Utterance
from app.browser import ChooseResult
from app.models import Action, Speak
from tests.support import FORM, FakeSession, Harness, run, wait_until


@pytest.fixture(autouse=True)
def quick_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent_module, "SPEAK_TIMEOUT_BASE_S", 0.05)
    monkeypatch.setattr(agent_module, "SPEAK_TIMEOUT_PER_WORD_S", 0.0)
    monkeypatch.setattr(tools_module, "LAST_CALL_S", 0.1)
    monkeypatch.setattr(tools_module, "SPEECH_WAIT_S", 0.2)
    monkeypatch.setattr(tools_module, "COMMIT_WAIT_S", 0.3)


SAVED = {"hash": "#Contact/view/5f3a9c"}
DUPLICATE = {"hash": "#Contact/create", "modal": "A contact like this might already exist"}
INVALID = {"hash": "#Contact/create", "errors": ["Last Name is required"]}
NOTHING = {"hash": "#Contact/create"}


def said(harness: Harness, text: str) -> bool:
    return any(isinstance(m, Speak) and m.text == text for m in harness.recorder.messages)


async def ready(harness: Harness) -> None:
    await harness.toolbox.call("goto", {"route": "#Contact/create", "say": "Opening the form."})


def statuses(harness: Harness) -> list[str]:
    return [m.status for m in harness.recorder.of(Action)]


def test_specs_list_the_tools() -> None:
    harness = Harness()
    names = [spec.name for spec in harness.toolbox.specs()]
    assert names == [
        "observe",
        "click",
        "fill",
        "select",
        "choose",
        "unset",
        "goto",
        "commit",
        "action_log",
    ]


def test_unknown_tool_is_an_error() -> None:
    async def scenario() -> None:
        harness = Harness()
        outcome = await harness.toolbox.call("rm_rf", {})
        assert outcome.is_error
        await harness.close()

    run(scenario())


def test_goto_adds_the_hash_and_returns_the_page() -> None:
    async def scenario() -> None:
        harness = Harness()
        outcome = await harness.toolbox.call("goto", {"route": "Contact/create", "say": "Opening."})
        assert ("goto", "#Contact/create") in harness.session.calls
        assert outcome.kind == "observe"
        assert '[2] textbox "Last Name"' in outcome.content
        assert statuses(harness) == ["started", "done"]
        await harness.close()

    run(scenario())


def test_goto_blocked_route_is_reported() -> None:
    async def scenario() -> None:
        harness = Harness(FakeSession(blocked=("#Admin",)))
        outcome = await harness.toolbox.call("goto", {"route": "#Admin", "say": "Going."})
        assert outcome.is_error
        assert "routes in your instructions" in outcome.content
        assert statuses(harness)[-1] == "error"
        await harness.close()

    run(scenario())


def test_fill_types_into_text_fields() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call(
            "fill",
            {
                "fields": [{"ref": 1, "value": "Ada"}, {"ref": 2, "value": "Lovelace"}],
                "say": "Filling in.",
            },
        )
        assert ("fill", 1, "Ada") in harness.session.calls
        assert ("fill", 2, "Lovelace") in harness.session.calls
        assert outcome.summary == "filled First Name, Last Name"
        await harness.close()

    run(scenario())


@pytest.mark.parametrize(
    "args",
    [
        {"fields": [{"ref": 4, "value": "x"}], "say": "x"},
        {"fields": [{"ref": 99, "value": "x"}], "say": "x"},
        {"fields": [], "say": "x"},
        {"fields": "nope", "say": "x"},
        {"fields": ["nope"], "say": "x"},
    ],
)
def test_fill_rejects_bad_requests(args: dict[str, Any]) -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call("fill", args)
        assert outcome.is_error
        assert not [c for c in harness.session.calls if c[0] == "fill"]
        await harness.close()

    run(scenario())


def test_click_follows_links_but_not_save_or_destructive_buttons() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        ok = await harness.toolbox.call("click", {"ref": 7, "say": "Opening contacts."})
        assert not ok.is_error
        save = await harness.toolbox.call("click", {"ref": 4, "say": "Saving."})
        assert save.is_error and "commit" in save.content
        remove = await harness.toolbox.call("click", {"ref": 6, "say": "Removing."})
        assert remove.is_error and "one record" in remove.content
        assert [c for c in harness.session.calls if c[0] == "click"] == [("click", 7)]
        await harness.close()

    run(scenario())


def test_commit_needs_a_fresh_look_at_the_page() -> None:
    async def scenario() -> None:
        harness = Harness()
        outcome = await harness.toolbox.call(
            "commit", {"ref": 4, "summary": "Save Ada", "say": "Saving Ada."}
        )
        assert outcome.is_error
        assert "observe the form first" in outcome.content
        await harness.close()

    run(scenario())


def test_commit_needs_a_summary_and_a_save_button() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        no_summary = await harness.toolbox.call("commit", {"ref": 4, "summary": " ", "say": "x"})
        assert no_summary.is_error
        wrong_button = await harness.toolbox.call(
            "commit", {"ref": 5, "summary": "Save Ada", "say": "x"}
        )
        assert wrong_button.is_error and "not a save button" in wrong_button.content
        await harness.close()

    run(scenario())


def test_commit_saves_when_the_page_shows_the_record() -> None:
    async def scenario() -> None:
        session = FakeSession(evidence=SAVED)
        harness = Harness(session)
        await ready(harness)
        outcome = await harness.toolbox.call(
            "commit", {"ref": 4, "summary": "Save Ada Lovelace", "say": "Saving Ada Lovelace."}
        )
        assert outcome.outcome == "saved"
        assert not outcome.is_error
        assert "record: #Contact/view/5f3a9c" in outcome.content
        assert ("click", 4) in session.calls
        assert harness.toolbox.fresh is False
        spoken = [m.text for m in harness.recorder.messages if hasattr(m, "text")]
        assert "Saving Ada Lovelace." in spoken
        await harness.close()

    run(scenario())


@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        (DUPLICATE, "duplicate_warning"),
        (INVALID, "validation_error"),
        (NOTHING, "unknown"),
    ],
)
def test_commit_classifies_other_outcomes(evidence: dict[str, Any], expected: str) -> None:
    async def scenario() -> None:
        harness = Harness(FakeSession(evidence=evidence))
        await ready(harness)
        outcome = await harness.toolbox.call(
            "commit", {"ref": 4, "summary": "Save Ada", "say": "Saving Ada."}
        )
        assert outcome.outcome == expected
        assert outcome.is_error == (expected == "unknown")
        assert "page now:" in outcome.content
        await harness.close()

    run(scenario())


def test_commit_is_cancelled_by_anything_but_a_yes() -> None:
    async def scenario() -> None:
        session = FakeSession(evidence=SAVED)
        harness = Harness(session)
        await ready(harness)
        call = asyncio.create_task(
            harness.toolbox.call("commit", {"ref": 4, "summary": "Save Ada", "say": "Saving Ada."})
        )
        await wait_until(lambda: said(harness, "Saving Ada."))
        harness.inbox.push(Utterance("wait, her name is Eve"))
        outcome = await asyncio.wait_for(call, 3)
        assert outcome.outcome == "aborted"
        assert "Nothing was saved" in outcome.content
        assert ("click", 4) not in session.calls
        await harness.close()

    run(scenario())


def test_commit_goes_ahead_after_a_plain_yes() -> None:
    async def scenario() -> None:
        session = FakeSession(evidence=SAVED)
        harness = Harness(session)
        await ready(harness)
        call = asyncio.create_task(
            harness.toolbox.call("commit", {"ref": 4, "summary": "Save Ada", "say": "Saving Ada."})
        )
        await wait_until(lambda: said(harness, "Saving Ada."))
        harness.inbox.push(Utterance("yes please"))
        outcome = await asyncio.wait_for(call, 3)
        assert outcome.outcome == "saved"
        await harness.close()

    run(scenario())


def test_pause_during_commit_halts_without_saving() -> None:
    async def scenario() -> None:
        session = FakeSession(evidence=SAVED)
        harness = Harness(session)
        await ready(harness)
        call = asyncio.create_task(
            harness.toolbox.call("commit", {"ref": 4, "summary": "Save Ada", "say": "Saving Ada."})
        )
        await wait_until(lambda: said(harness, "Saving Ada."))
        harness.inbox.pause()
        outcome = await asyncio.wait_for(call, 3)
        assert outcome.outcome == "paused"
        assert outcome.halt == "pause"
        assert ("click", 4) not in session.calls
        assert harness.toolbox.fresh is False
        await harness.close()

    run(scenario())


def test_stop_halts_the_next_tool() -> None:
    async def scenario() -> None:
        harness = Harness()
        harness.inbox.stop()
        outcome = await harness.toolbox.call("goto", {"route": "#Contact/create", "say": "Go."})
        assert outcome.halt == "stop"
        assert harness.session.calls == []
        await harness.close()

    run(scenario())


def test_user_speech_before_an_edit_interrupts_it() -> None:
    async def scenario() -> None:
        harness = Harness()
        harness.inbox.push(Utterance("hold on"))
        outcome = await harness.toolbox.call("goto", {"route": "#Contact/create", "say": "Go."})
        assert outcome.outcome == "interrupted"
        assert "hold on" in outcome.content
        assert harness.session.calls == []
        await harness.close()

    run(scenario())


def test_action_log_lists_what_happened() -> None:
    async def scenario() -> None:
        harness = Harness()
        empty = await harness.toolbox.call("action_log", {})
        assert empty.content == "No actions yet."
        await ready(harness)
        listing = await harness.toolbox.call("action_log", {})
        assert "goto (edit) -> ok" in listing.content
        await harness.close()

    run(scenario())


def test_form_fixture_has_the_expected_controls() -> None:
    assert {c["name"] for c in FORM} >= {"First Name", "Last Name", "Email", "Save"}


def test_fill_can_press_enter_after_the_last_field() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        await harness.toolbox.call(
            "fill",
            {
                "fields": [{"ref": 1, "value": "Ada"}, {"ref": 2, "value": "Lovelace"}],
                "submit": True,
                "say": "Searching.",
            },
        )
        assert harness.session.calls.count(("submit", 2)) == 1
        assert ("submit", 1) not in harness.session.calls
        await harness.close()

    run(scenario())


def test_select_picks_a_dropdown_option() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call(
            "select", {"ref": 8, "option": "Dr.", "say": "Choosing the salutation."}
        )
        assert not outcome.is_error
        assert ("select", 8, "Dr.") in harness.session.calls
        assert 'set Salutation to "Dr."' in outcome.content
        await harness.close()

    run(scenario())


@pytest.mark.parametrize(
    "args",
    [
        {"ref": 1, "option": "Dr.", "say": "x"},
        {"ref": 8, "option": "", "say": "x"},
        {"ref": 99, "option": "Dr.", "say": "x"},
    ],
)
def test_select_rejects_bad_requests(args: dict[str, Any]) -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call("select", args)
        assert outcome.is_error
        assert not [c for c in harness.session.calls if c[0] == "select"]
        await harness.close()

    run(scenario())


def test_choose_reports_what_the_field_shows() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call(
            "choose", {"ref": 9, "text": "acme", "say": "Picking the account."}
        )
        assert not outcome.is_error
        assert ("choose", 9, "acme", None) in harness.session.calls
        assert 'chose "Acme" in Accounts' in outcome.content
        assert "the field now shows: Accounts Acme" in outcome.content
        await harness.close()

    run(scenario())


def test_choose_with_several_matches_asks_instead_of_picking() -> None:
    async def scenario() -> None:
        session = FakeSession()
        session.choice = ChooseResult("ambiguous", candidates=("Acme Corp", "Acme Ltd"))
        harness = Harness(session)
        await ready(harness)
        outcome = await harness.toolbox.call(
            "choose", {"ref": 9, "text": "Acme", "say": "Picking the account."}
        )
        assert not outcome.is_error
        assert outcome.outcome == "ambiguous"
        assert "1. Acme Corp; 2. Acme Ltd" in outcome.content
        assert "Ask the user which one" in outcome.content
        await harness.close()

    run(scenario())


def test_choose_with_no_match_says_so() -> None:
    async def scenario() -> None:
        session = FakeSession()
        session.choice = ChooseResult("none")
        harness = Harness(session)
        await ready(harness)
        outcome = await harness.toolbox.call(
            "choose", {"ref": 9, "text": "Nowhere", "say": "Picking the account."}
        )
        assert outcome.outcome == "none"
        assert "no match" in outcome.content
        await harness.close()

    run(scenario())


def test_choose_that_cannot_be_confirmed_is_an_error() -> None:
    async def scenario() -> None:
        session = FakeSession()
        session.choice = ChooseResult("unconfirmed", "Acme", "Accounts")
        harness = Harness(session)
        await ready(harness)
        outcome = await harness.toolbox.call(
            "choose", {"ref": 9, "text": "Acme", "say": "Picking the account."}
        )
        assert outcome.is_error
        assert "the field shows" in outcome.content
        await harness.close()

    run(scenario())


def test_choose_needs_a_text_box_and_a_name() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        wrong = await harness.toolbox.call("choose", {"ref": 8, "text": "x", "say": "x"})
        empty = await harness.toolbox.call("choose", {"ref": 9, "text": " ", "say": "x"})
        assert wrong.is_error and empty.is_error
        assert not [c for c in harness.session.calls if c[0] == "choose"]
        await harness.close()

    run(scenario())


def test_unset_clears_a_picked_entry() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call(
            "unset", {"ref": 9, "item": "Acme", "say": "Removing the account."}
        )
        assert not outcome.is_error
        assert ("unset", 9, "Acme") in harness.session.calls
        assert "cleared Acme in Accounts" in outcome.content
        await harness.close()

    run(scenario())


RECORD = {"hash": "#Contact/view/5f3a9c"}


def test_remove_is_refused_away_from_a_record_page() -> None:
    async def scenario() -> None:
        harness = Harness()
        await ready(harness)
        outcome = await harness.toolbox.call("click", {"ref": 6, "say": "Removing."})
        assert outcome.is_error
        assert "one record" in outcome.content
        assert not [c for c in harness.session.calls if c[0] == "click"]
        await harness.close()

    run(scenario())


def test_remove_on_a_record_reports_the_delete_once_the_page_leaves() -> None:
    async def scenario() -> None:
        session = FakeSession(evidence=RECORD)
        harness = Harness(session)
        await ready(harness)
        session.after_click = {"hash": "#Contact"}
        outcome = await harness.toolbox.call("click", {"ref": 6, "say": "Removing."})
        assert not outcome.is_error
        assert outcome.outcome == "deleted"
        assert "removed record 5f3a9c" in outcome.content
        await harness.close()

    run(scenario())


def test_remove_that_leaves_the_page_in_place_is_not_a_delete() -> None:
    async def scenario() -> None:
        harness = Harness(FakeSession(evidence=RECORD))
        await ready(harness)
        outcome = await harness.toolbox.call("click", {"ref": 6, "say": "Opening the menu."})
        assert not outcome.is_error
        assert outcome.outcome != "deleted"
        await harness.close()

    run(scenario())
