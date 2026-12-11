from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

INPUT_SAMPLE_RATE = 16_000


class SpeechStart(BaseModel):
    type: Literal["speech_start"] = "speech_start"


class SpeechEnd(BaseModel):
    type: Literal["speech_end"] = "speech_end"


class PlaybackStop(BaseModel):
    type: Literal["playback_stop"] = "playback_stop"


class Speak(BaseModel):
    type: Literal["speak"] = "speak"
    text: str = Field(min_length=1, max_length=2000)


VoiceControl = Annotated[
    SpeechStart | SpeechEnd | PlaybackStop | Speak, Field(discriminator="type")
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