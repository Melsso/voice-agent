DEFAULT_SESSION_ID = "default"
COMMANDS_STREAM = "commands"
PAYLOAD_FIELD = "data"


def events_stream(session_id: str) -> str:
    return f"events:{session_id}"


def speech_stream(session_id: str) -> str:
    return f"speech:{session_id}"


def voice_presence_key(session_id: str) -> str:
    return f"voice:active:{session_id}"