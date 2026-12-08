from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="API_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8000
    browser_http_url: str = "http://browser:6080"
    proxy_timeout: float = 30.0
    vnc_password: SecretStr = Field(validation_alias="API_VNC_PASSWORD")

    redis_url: str = "redis://redis:6379/0"
    voice_ws_url: str = "ws://voice:8200/ws"
    session_id: str = "default"

    replay_count: int = 300


settings = Settings()