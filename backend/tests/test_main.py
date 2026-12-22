from fastapi.testclient import TestClient

from app.main import create_app
from app.models import Settings


def make_client(max_sessions: int = 3) -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, max_sessions=max_sessions)))


def test_health() -> None:
    assert make_client().get("/health").json() == {"status": "ok"}


def test_websocket_reports_ready_without_voice_when_no_browser_runs() -> None:
    with make_client().websocket_connect("/ws") as ws:
        assert ws.receive_json() == {"type": "session_status", "status": "ready", "voice": False}


def test_invalid_message_gets_an_error() -> None:
    with make_client().websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text("garbage")
        assert ws.receive_json() == {"type": "error", "message": "invalid message"}


def test_input_without_an_agent_is_refused() -> None:
    with make_client().websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "user_input", "text": "hello"})
        assert ws.receive_json()["type"] == "error"


def test_stop_ends_the_session() -> None:
    with make_client().websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "stop"})
        assert ws.receive_json() == {"type": "session_status", "status": "ended"}


def test_audio_frames_are_ignored_without_voice() -> None:
    with make_client().websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\x01" * 100)
        ws.send_json({"type": "stop"})
        assert ws.receive_json()["status"] == "ended"


def test_a_full_house_is_turned_away() -> None:
    client = make_client(max_sessions=1)
    with client.websocket_connect("/ws") as first:
        assert first.receive_json()["status"] == "ready"        
        with client.websocket_connect("/ws") as second:
            second_message = second.receive_json()
            assert second_message["status"] == "ready"


def test_a_freed_slot_can_be_used_again() -> None:
    client = make_client(max_sessions=1)
    with client.websocket_connect("/ws") as first:
        first.receive_json()
    with client.websocket_connect("/ws") as second:
        assert second.receive_json()["status"] == "ready"
