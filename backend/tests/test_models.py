import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.main import load_pack
from app.models import (
    Settings,
    Speak,
    SpeakStop,
    UserInput,
    client_message_adapter,
    to_json,
)
from tests.support import PACK

PACKS_DIR = Path(__file__).resolve().parent.parent / "packs"


def test_client_message_accepts_user_input() -> None:
    message = client_message_adapter.validate_json('{"type":"user_input","text":"hello"}')
    assert isinstance(message, UserInput)
    assert message.text == "hello"


@pytest.mark.parametrize(
    "raw",
    [
        '{"type":"user_input","text":""}',
        '{"type":"user_input","text":"' + "x" * 501 + '"}',
        '{"type":"user_input","text":"hi","extra":1}',
        '{"type":"nonsense"}',
        '{"text":"hi"}',
        "not json",
    ],
)
def test_client_message_rejects_bad_input(raw: str) -> None:
    with pytest.raises(ValidationError):
        client_message_adapter.validate_json(raw)


@pytest.mark.parametrize("kind", ["pause", "resume", "stop", "speech_start", "speech_end"])
def test_client_message_simple_types(kind: str) -> None:
    assert client_message_adapter.validate_json(json.dumps({"type": kind})).type == kind


def test_speak_done_needs_an_id() -> None:
    assert (
        client_message_adapter.validate_json('{"type":"speak_done","id":"s1"}').type == "speak_done"
    )
    with pytest.raises(ValidationError):
        client_message_adapter.validate_json('{"type":"speak_done"}')


def test_to_json_leaves_out_empty_fields() -> None:
    assert json.loads(to_json(Speak(id="s1", text="hi"))) == {
        "type": "speak",
        "id": "s1",
        "text": "hi",
    }
    assert json.loads(to_json(SpeakStop())) == {"type": "speak_stop"}


def test_to_json_keeps_audio_when_present() -> None:
    data = json.loads(to_json(Speak(id="s1", text="hi", audio="AAA=", rate=22050)))
    assert data["audio"] == "AAA="
    assert data["rate"] == 22050


def test_pack_host_check_ignores_case_and_none() -> None:
    assert PACK.host_allowed("APP.test")
    assert not PACK.host_allowed("evil.test")
    assert not PACK.host_allowed(None)


def test_pack_routes() -> None:
    assert PACK.route_allowed("#Contact/create")
    assert PACK.route_allowed("#Contact/view/5f3a")
    assert not PACK.route_allowed("#Account")
    assert not PACK.route_allowed("#Contact/create/extra")


def test_pack_commit_and_destructive_buttons() -> None:
    assert PACK.is_commit("button", "Save")
    assert PACK.is_commit("button", "Create")
    assert not PACK.is_commit("link", "Save")
    assert not PACK.is_commit("button", "Cancel")
    assert PACK.is_destructive("Export")
    assert PACK.is_destructive("Mass Update")
    assert not PACK.is_destructive("Remove")
    assert not PACK.is_destructive("Save")
    assert not PACK.is_destructive("removeEmailAddress")
    assert PACK.is_removal("Remove")
    assert not PACK.is_removal("Export")


def test_espocrm_pack_loads_and_limits_routes() -> None:
    pack = load_pack("espocrm", PACKS_DIR)
    assert pack.name == "espocrm"
    assert pack.host_allowed("demo.us.espocrm.com")
    assert pack.route_allowed("#Contact/create")
    assert pack.route_allowed("#Home")
    assert not pack.route_allowed("#Account/create")
    assert not pack.route_allowed("#Admin")
    assert pack.record_regex is not None


def test_load_pack_rejects_a_missing_pack() -> None:
    with pytest.raises(FileNotFoundError):
        load_pack("does-not-exist", PACKS_DIR)


def test_settings_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.llm == "auto"
    assert settings.voice == "server"
    assert settings.llm_calls_per_hour == 200


def test_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MAX_SESSIONS", "5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    settings = Settings(_env_file=None)
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == "sk-test"
