DEFAULT_SESSION_ID = "default"
COMMANDS_STREAM = "commands"
PAYLOAD_FIELD = "data"


def events_stream(session_id: str) -> str:
    return f"events:{session_id}"