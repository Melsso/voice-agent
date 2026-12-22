import asyncio
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import numpy.typing as npt
import pytest

from app.models import ServerMessage, Speak, SpeakStop
from app.speech import SAMPLE_RATE, Speech, VoiceChannel, clean_transcript, is_speech, normalize
from tests.support import run, wait_until


def voiced(seconds: float) -> bytes:
    return (np.ones(int(seconds * SAMPLE_RATE)) * 8000).astype(np.int16).tobytes()


def test_normalize_and_clean_transcript() -> None:
    assert normalize("  Saved the contact!  ") == "saved the contact"
    assert clean_transcript("[BLANK_AUDIO] hello (music) there") == "hello there"
    assert clean_transcript("[silence]") == ""


def test_is_speech() -> None:
    assert is_speech("create a contact")
    assert is_speech("stop")
    assert is_speech("Okay")
    assert is_speech("Thank you very much")
    assert not is_speech("")
    assert not is_speech("  ...  ")
    assert not is_speech("Thank you.")


class FakeTranscriber:
    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.seen: list[npt.NDArray[np.float32]] = []

    def transcribe(self, samples: npt.NDArray[np.float32], **options: Any) -> tuple[Any, None]:
        self.seen.append(samples)
        assert options["language"] == "en"
        assert options["vad_filter"] is True
        return [SimpleNamespace(text=t) for t in self.texts], None


class FakeVoice:
    def synthesize(self, text: str) -> list[Any]:
        return [
            SimpleNamespace(audio_int16_bytes=b"\x01\x00"),
            SimpleNamespace(audio_int16_bytes=b"\x02\x00"),
        ]


def test_speech_transcribes_and_cleans() -> None:
    async def scenario() -> None:
        transcriber = FakeTranscriber([" create a contact ", "[BLANK_AUDIO]"])
        speech = Speech(transcriber, FakeVoice(), 22050)
        assert await speech.transcribe(voiced(0.5)) == "create a contact"
        assert transcriber.seen[0].dtype == np.float32
        assert abs(float(transcriber.seen[0][0]) - 8000 / 32768) < 1e-6

    run(scenario())


def test_speech_synthesizes_by_joining_chunks() -> None:
    async def scenario() -> None:
        speech = Speech(FakeTranscriber([]), FakeVoice(), 22050)
        assert await speech.synthesize("hello") == b"\x01\x00\x02\x00"

    run(scenario())


class FakeSpeech:
    rate = 22050

    def __init__(self, text: str = "create a contact") -> None:
        self.text = text
        self.gate: asyncio.Event | None = None

    async def transcribe(self, pcm: bytes) -> str:
        return self.text

    async def synthesize(self, text: str) -> bytes:
        if self.gate is not None:
            await self.gate.wait()
        return b"\x01\x00" * 10


class FakeListener:
    def __init__(self) -> None:
        self.log: list[Any] = []

    async def on_user_text(self, text: str) -> None:
        self.log.append(("text", text))

    def speech_failed(self) -> None:
        self.log.append("failed")


def make_channel(
    text: str = "create a contact",
) -> tuple[VoiceChannel, FakeSpeech, FakeListener, list[ServerMessage]]:
    sent: list[ServerMessage] = []

    async def send(message: ServerMessage) -> None:
        sent.append(message)

    speech = FakeSpeech(text)
    listener = FakeListener()
    channel = VoiceChannel(cast(Speech, speech), listener, send)
    return channel, speech, listener, sent


def test_channel_attaches_audio_to_speech() -> None:
    async def scenario() -> None:
        channel, _, _, sent = make_channel()
        await channel.emit(Speak(id="s1", text="Saved the contact."))
        message = sent[0]
        assert isinstance(message, Speak)
        assert message.audio is not None
        assert message.rate == 22050
        await channel.close()

    run(scenario())


def test_channel_drops_audio_that_was_stopped_while_synthesizing() -> None:
    async def scenario() -> None:
        channel, speech, _, sent = make_channel()
        speech.gate = asyncio.Event()
        pending = asyncio.create_task(channel.emit(Speak(id="s1", text="Too late.")))
        await asyncio.sleep(0.01)
        await channel.emit(SpeakStop())
        speech.gate.set()
        await pending
        assert [type(m) for m in sent] == [SpeakStop]
        await channel.close()

    run(scenario())


@pytest.mark.parametrize("text", ["create a contact", "stop", "make it Eve"])
def test_channel_submits_what_it_heard(text: str) -> None:
    async def scenario() -> None:
        channel, _, listener, _ = make_channel(text=text)
        await channel.feed(voiced(0.5))
        await wait_until(lambda: ("text", text) in listener.log)
        assert "failed" not in listener.log
        await channel.close()

    run(scenario())


@pytest.mark.parametrize("text", ["", "Thank you."])
def test_channel_releases_the_hold_on_unusable_speech(text: str) -> None:
    async def scenario() -> None:
        channel, _, listener, _ = make_channel(text=text)
        await channel.feed(voiced(0.5))
        await wait_until(lambda: "failed" in listener.log)
        assert listener.log == ["failed"]
        await channel.close()

    run(scenario())
