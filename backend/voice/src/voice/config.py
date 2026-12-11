from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VOICE_",
        env_file=".env",
        extra="ignore",
    )

    host: str
    port: int
    redis_url: str
    redis_socket_timeout: float = 30.0

    models_dir: Path = Path("/models")

    stt_provider: str
    stt_model: str
    stt_language: str
    stt_device: str
    stt_compute_type: str
    stt_workers: int = 2
    stt_cpu_threads: int = 0

    tts_provider: str
    tts_voice: str

    submit_transcripts: bool = True

    min_audio_ms: int = 300
    max_audio_seconds: int = 60


settings = Settings()