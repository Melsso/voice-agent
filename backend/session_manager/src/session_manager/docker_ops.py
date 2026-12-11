import hashlib
import json
import logging
from typing import Any

import docker
from docker.errors import ImageNotFound, NotFound

from session_manager.config import Settings

logger = logging.getLogger(__name__)

LABEL_MANAGED = "voice-agent.managed"
LABEL_SESSION = "voice-agent.session"
LABEL_ROLE = "voice-agent.role"

SECOND = 1_000_000_000

BROWSER_HEALTHCHECK: dict[str, Any] = {
    "test": [
        "CMD",
        "python3",
        "-c",
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9223/json/version', timeout=2)",
    ],
    "interval": 3 * SECOND,
    "timeout": 3 * SECOND,
    "retries": 20,
    "start_period": 5 * SECOND,
}


class ImageMissing(RuntimeError):
    pass


def browser_name(session_id: str) -> str:
    return f"browser-{session_id}"


def runtime_name(session_id: str) -> str:
    return f"runtime-{session_id}"


def profile_volume(session_id: str) -> str:
    return f"browser-profile-{session_id}"


class DockerOps:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = docker.from_env()
        self._seccomp = self._load_seccomp()

    def host_id(self) -> str:
        daemon_id = str(self._client.info().get("ID", ""))
        if not daemon_id:
            raise RuntimeError("The Docker daemon did not report an ID")
        return hashlib.sha256(daemon_id.encode()).hexdigest()[:12]

    def _load_seccomp(self) -> str | None:
        path = self._settings.seccomp_path
        if path is None:
            return None
        if not path.exists():
            raise RuntimeError(f"Seccomp profile not found at {path}")
        return json.dumps(json.loads(path.read_text()))

    def _labels(self, session_id: str, role: str) -> dict[str, str]:
        return {
            LABEL_MANAGED: "true",
            LABEL_SESSION: session_id,
            LABEL_ROLE: role,
        }

    def _run(self, **options: Any) -> None:
        try:
            self._client.containers.run(
                detach=True,
                init=True,
                network=self._settings.docker_network,
                **options,
            )
        except ImageNotFound as exc:
            raise ImageMissing(
                f"Image {options['image']} not found. "
                "Build it with: docker compose build browser browser-runtime"
            ) from exc

    def managed_session_ids(self) -> set[str]:
        containers = self._client.containers.list(
            all=True, filters={"label": f"{LABEL_MANAGED}=true"}
        )
        return {
            container.labels[LABEL_SESSION]
            for container in containers
            if LABEL_SESSION in container.labels
        }

    def is_running(self, session_id: str) -> bool:
        for name in (browser_name(session_id), runtime_name(session_id)):
            status, _health = self.state(name)
            if status != "running":
                return False
        return True

    def state(self, name: str) -> tuple[str, str]:
        try:
            container = self._client.containers.get(name)
        except NotFound:
            return "missing", "none"
        state = container.attrs.get("State", {})
        health = state.get("Health", {}).get("Status", "none")
        return str(state.get("Status", "unknown")), str(health)

    def logs(self, name: str, tail: int = 30) -> str:
        try:
            container = self._client.containers.get(name)
            return str(container.logs(tail=tail).decode("utf-8", errors="replace"))
        except NotFound:
            return ""

    def create_browser(self, session_id: str, password: str) -> None:
        settings = self._settings
        security_opt = ["no-new-privileges:true"]
        if self._seccomp:
            security_opt.append(f"seccomp={self._seccomp}")

        self._run(
            image=settings.browser_image,
            name=browser_name(session_id),
            hostname="browser",
            environment={"VNC_PASSWORD": password},
            volumes={
                profile_volume(session_id): {
                    "bind": "/home/browser/chrome-profile",
                    "mode": "rw",
                }
            },
            shm_size=settings.browser_shm_size,
            mem_limit=settings.browser_mem_limit,
            nano_cpus=int(settings.browser_cpus * 1_000_000_000),
            pids_limit=settings.pids_limit,
            cap_drop=["ALL"],
            cap_add=["SETUID", "SETGID"],
            security_opt=security_opt,
            healthcheck=BROWSER_HEALTHCHECK,
            labels=self._labels(session_id, "browser"),
        )

    def create_runtime(self, session_id: str) -> None:
        settings = self._settings
        self._run(
            image=settings.runtime_image,
            name=runtime_name(session_id),
            hostname="runtime",
            environment={
                "RUNTIME_CDP_HOST": browser_name(session_id),
                "RUNTIME_HOST": "0.0.0.0",
                "RUNTIME_PORT": "8100",
            },
            mem_limit=settings.runtime_mem_limit,
            pids_limit=settings.pids_limit,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            labels=self._labels(session_id, "runtime"),
        )

    def remove_session(self, session_id: str) -> None:
        for name in (runtime_name(session_id), browser_name(session_id)):
            try:
                container = self._client.containers.get(name)
            except NotFound:
                continue
            try:
                container.stop(timeout=20)
            except Exception:
                logger.warning("Could not stop %s cleanly", name, exc_info=True)
            container.remove(force=True)