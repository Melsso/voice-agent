from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

INPUT_SAMPLE_RATE = 16_000


class PttStart(BaseModel):
    type: Literal["ptt_start"] = "ptt_start"


class PttEnd(BaseModel):
    type: Literal["ptt_end"] = "ptt_end"


class PlaybackStop(BaseModel):
    type: Literal["playback_stop"] = "playback_stop"


class Speak(BaseModel):
    """Debug/utility: synthesize this text directly, bypassing the orchestrator."""

    type: Literal["speak"] = "speak"
    text: str = Field(min_length=1, max_length=2000)


VoiceControl = Annotated[
    PttStart | PttEnd | PlaybackStop | Speak, Field(discriminator="type")
]
voice_control_adapter: TypeAdapter[VoiceControl] = TypeAdapter(VoiceControl)


class TtsFormat(BaseModel):
    type: Literal["tts_format"] = "tts_format"
    sample_rate: int


class TtsStop(BaseModel):
    type: Literal["tts_stop"] = "tts_stop"


class Transcript(BaseModel):
    type: Literal["transcript"] = "transcript"
    text: str
    submitted: bool = False


class VoiceError(BaseModel):
    type: Literal["voice_error"] = "voice_error"
    message: str


class BarrierReached(BaseModel):
    type: Literal["barrier_reached"] = "barrier_reached"
    token: str