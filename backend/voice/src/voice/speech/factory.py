from voice.config import Settings
from voice.speech.base import SpeechToText, TextToSpeech
from voice.speech.models import ensure_piper_voice


def create_stt(settings: Settings) -> SpeechToText:
    if settings.stt_provider == "whisper":
        from voice.speech.whisper_stt import WhisperSTT

        return WhisperSTT(
            model=settings.stt_model,
            language=settings.stt_language or None,
            device=settings.stt_device,
            compute_type=settings.stt_compute_type,
            download_root=settings.models_dir / "whisper",
            workers=settings.stt_workers,
            cpu_threads=settings.stt_cpu_threads,
        )
    raise RuntimeError(f"Unknown STT provider: {settings.stt_provider}")


def create_tts(settings: Settings) -> TextToSpeech:
    if settings.tts_provider == "piper":
        from voice.speech.piper_tts import PiperTTS

        model_path = ensure_piper_voice(settings.tts_voice, settings.models_dir / "piper")
        return PiperTTS(model_path)
    raise RuntimeError(f"Unknown TTS provider: {settings.tts_provider}")