from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOICE_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8200
    redis_url: str = "redis://redis:6379/0"

    models_dir: Path = Path("/models")

    stt_provider: str = "whisper"
    stt_model: str = "small.en"
    stt_language: str = "en"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"

    tts_provider: str = "piper"
    tts_voice: str = "en_US-lessac-medium"

    submit_transcripts: bool = True

    min_audio_ms: int = 300
    max_audio_seconds: int = 60


settings = Settings()