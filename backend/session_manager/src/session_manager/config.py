from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MANAGER_",
        env_file=".env",
        extra="ignore",
    )

    redis_url: str
    redis_socket_timeout: float = 30.0

    docker_network: str
    browser_image: str
    runtime_image: str
    seccomp_path: Path | None = Path("/etc/seccomp/browser.json")

    max_sessions: int = 8
    reap_interval_seconds: float = 5.0
    startup_timeout_seconds: float = 90.0

    browser_mem_limit: str
    browser_cpus: float
    browser_shm_size: str
    runtime_mem_limit: str
    pids_limit: int


settings = Settings()