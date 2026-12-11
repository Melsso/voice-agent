DEFAULT_SESSION_ID = "default"
COMMANDS_STREAM = "commands"
PAYLOAD_FIELD = "data"

SESSION_REQUESTS_STREAM = "session_requests"
SESSION_REQUESTS_GROUP = "session_managers"
SESSION_ID_FIELD = "session_id"


def events_stream(session_id: str) -> str:
    return f"events:{session_id}"


def speech_stream(session_id: str) -> str:
    return f"speech:{session_id}"


def voice_presence_key(session_id: str) -> str:
    return f"voice:active:{session_id}"


def manager_sessions_key(manager_id: str) -> str:
    return f"manager:{manager_id}:sessions"