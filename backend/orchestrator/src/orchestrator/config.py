from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ORCH_",
        env_file=".env",
        extra="ignore",
    )

    redis_url: str
    redis_socket_timeout: float = 30.0

    llm_provider: str
    llm_model: str
    llm_max_tokens: int = 4096
    anthropic_api_key: SecretStr | None = Field(default=None)
    interpreter_model: str = ""

    max_steps: int = 25
    tool_timeout_seconds: float = 120.0
    tool_grace_seconds: float = 30.0

    speech_pacing: bool = True
    speech_wait_seconds: float = 30.0

    history_max_messages: int = 60