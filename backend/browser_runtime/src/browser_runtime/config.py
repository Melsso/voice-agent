from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RUNTIME_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8100

    cdp_host: str = "browser"
    cdp_port: int = 9223
    cdp_timeout: float = 10.0

    navigation_timeout_ms: int = 30_000
    snapshot_max_chars: int = 20_000

    narration_ack_timeout_seconds: float = 45.0
    wait_max_seconds: float = 60.0