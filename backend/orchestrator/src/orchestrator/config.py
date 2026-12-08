from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ORCH_",
        env_file=".env",
        extra="ignore",
    )

    redis_url: str = "redis://redis:6379/0"
    mcp_url: str = "http://browser-runtime:8100/mcp"

    llm_provider: str = "anthropic"
    llm_model: str = "claude-sonnet-5-5"
    llm_max_tokens: int = 4096
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )

    max_steps: int = 25
    tool_timeout_seconds: float = 120.0
    # How long an in-flight tool may keep running after a cancel.
    tool_grace_seconds: float = 30.0

    speech_pacing: bool = True
    speech_wait_seconds: float = 30.0

    history_max_messages: int = 60