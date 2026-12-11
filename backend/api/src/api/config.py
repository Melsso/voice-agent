from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="API_",
        env_file=".env",
        extra="ignore",
    )

    host: str
    port: int
    proxy_timeout: float = 30.0

    redis_url: str
    redis_socket_timeout: float = 30.0
    voice_ws_url: str

    ws_ping_interval: float = 10.0
    ws_ping_timeout: float = 10.0

    replay_count: int = 300


settings = Settings()