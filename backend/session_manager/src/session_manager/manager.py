import asyncio
import logging
import secrets
import uuid

from contracts import (
    COMMANDS_STREAM,
    FAILED_TTL_SECONDS,
    LEASE_SECONDS,
    PAYLOAD_FIELD,
    RECORD_TTL_SECONDS,
    SESSION_ID_FIELD,
    SESSION_REQUESTS_GROUP,
    SESSION_REQUESTS_STREAM,
    STARTING_TTL_SECONDS,
    STOPPING_TTL_SECONDS,
    CancelRun,
    SessionInfo,
    SessionState,
    is_valid_session_id,
    manager_sessions_key,
    read_entries,
    session_alive_key,
    session_key,
)
from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError

from session_manager.config import Settings
from session_manager.docker_ops import DockerOps, browser_name, runtime_name

logger = logging.getLogger(__name__)

RUNTIME_PORT = 8100
BROWSER_PORT = 6080

HOST_LOCK_TTL_SECONDS = 15
_REFRESH_HOST_LOCK = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('EXPIRE', KEYS[1], ARGV[2]) end
return 0
"""


class StartError(Exception):
    pass


class SessionManager:
    def __init__(self, settings: Settings, ops: DockerOps, redis: Redis) -> None:
        self._s = settings
        self._ops = ops
        self._redis = redis
        self._id = ops.host_id()
        self._owned = manager_sessions_key(self._id)
        self._host_key = f"manager:{self._id}:lock"
        self._host_token = uuid.uuid4().hex
        self._refresh_host = redis.register_script(_REFRESH_HOST_LOCK)
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        await self._ensure_group()
        await self._acquire_host()
        try:
            await self.reap()
        except Exception:
            logger.exception("Initial reap failed")

        loops = [
            asyncio.create_task(self._consume()),
            asyncio.create_task(self._reap_forever()),
            asyncio.create_task(self._hold_host()),
        ]
        logger.info("Manager %s ready (max %d sessions)", self._id, self._s.max_sessions)
        try:
            await asyncio.gather(*loops)
        finally:
            for task in [*loops, *self._tasks]:
                task.cancel()
            await asyncio.gather(*loops, *self._tasks, return_exceptions=True)

    async def _ensure_group(self) -> None:
        while True:
            try:
                await self._redis.xgroup_create(
                    SESSION_REQUESTS_STREAM, SESSION_REQUESTS_GROUP, id="$", mkstream=True
                )
                return
            except ResponseError as exc:
                if "BUSYGROUP" in str(exc):
                    return
                raise
            except RedisError:
                logger.warning("Redis not ready, retrying")
                await asyncio.sleep(1)

    async def _acquire_host(self) -> None:
        while not await self._redis.set(
            self._host_key, self._host_token, nx=True, ex=HOST_LOCK_TTL_SECONDS
        ):
            logger.warning("Another manager controls this Docker host, waiting")
            await asyncio.sleep(HOST_LOCK_TTL_SECONDS / 3)
        logger.info("Manager %s controls this Docker host", self._id)

    async def _hold_host(self) -> None:
        while True:
            await asyncio.sleep(HOST_LOCK_TTL_SECONDS / 3)
            try:
                held = await self._refresh_host(
                    keys=[self._host_key], args=[self._host_token, HOST_LOCK_TTL_SECONDS]
                )
            except RedisError:
                logger.warning("Could not refresh the host lock, will retry")
                continue
            if not held:
                raise RuntimeError("Lost the Docker host lock, shutting down")

    def _lock(self, session_id: str) -> asyncio.Lock:
        return self._locks.setdefault(session_id, asyncio.Lock())

    def _spawn(self, coro) -> None:  # type: ignore[no-untyped-def]
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _record(self, session_id: str, state: SessionState, **fields: str) -> SessionInfo:
        return SessionInfo(session_id=session_id, state=state, owner=self._id, **fields)

    async def _read(self, session_id: str) -> SessionInfo | None:
        raw = await self._redis.get(session_key(session_id))
        if not raw:
            return None
        try:
            return SessionInfo.model_validate_json(raw)
        except ValueError:
            return None

    async def _consume(self) -> None:
        while True:
            try:
                if await self._redis.scard(self._owned) >= self._s.max_sessions:
                    await asyncio.sleep(1)
                    continue
                response = await self._redis.xreadgroup(
                    SESSION_REQUESTS_GROUP,
                    self._id,
                    {SESSION_REQUESTS_STREAM: ">"},
                    count=1,
                    block=2000,
                )
                for entry_id, fields in read_entries(response):
                    await self._accept(entry_id, fields.get(SESSION_ID_FIELD, ""))
            except Exception:
                logger.warning("Request loop error, retrying", exc_info=True)
                await asyncio.sleep(1)

    async def _accept(self, entry_id: str, session_id: str) -> None:
        if not is_valid_session_id(session_id):
            await self._redis.xack(SESSION_REQUESTS_STREAM, SESSION_REQUESTS_GROUP, entry_id)
            return

        lock = self._lock(session_id)
        await lock.acquire()
        handed_off = False
        try:
            claimed = await self._redis.set(
                session_key(session_id),
                self._record(session_id, "starting").model_dump_json(),
                nx=True,
                ex=STARTING_TTL_SECONDS,
            )
            await self._redis.xack(SESSION_REQUESTS_STREAM, SESSION_REQUESTS_GROUP, entry_id)
            if not claimed:
                return
            await self._redis.sadd(self._owned, session_id)
            self._spawn(self._start_session(session_id, lock))
            handed_off = True
        finally:
            if not handed_off:
                lock.release()

    async def _start_session(self, session_id: str, lock: asyncio.Lock) -> None:
        try:
            info = await self._start(session_id)
            await self._redis.set(session_alive_key(session_id), "1", ex=LEASE_SECONDS)
            await self._redis.set(
                session_key(session_id), info.model_dump_json(), ex=RECORD_TTL_SECONDS
            )
            logger.info("Session %s is ready", session_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Session %s failed to start", session_id)
            await self._fail(session_id, str(exc) or exc.__class__.__name__)
        finally:
            lock.release()

    async def _fail(self, session_id: str, message: str) -> None:
        try:
            await asyncio.to_thread(self._ops.remove_session, session_id)
            await self._redis.set(
                session_key(session_id),
                self._record(session_id, "failed", error=message).model_dump_json(),
                ex=FAILED_TTL_SECONDS,
            )
            await self._redis.srem(self._owned, session_id)
        except Exception:
            logger.exception("Could not record the failure of %s", session_id)

    async def _start(self, session_id: str) -> SessionInfo:
        password = secrets.token_urlsafe(6)
        await asyncio.to_thread(self._ops.remove_session, session_id)
        try:
            await asyncio.to_thread(self._ops.create_browser, session_id, password)
            await self._wait_healthy(browser_name(session_id))
            await asyncio.to_thread(self._ops.create_runtime, session_id)
            await self._wait_port(runtime_name(session_id), RUNTIME_PORT)
        except Exception:
            await asyncio.to_thread(self._ops.remove_session, session_id)
            raise

        return self._record(
            session_id,
            "ready",
            generation=uuid.uuid4().hex,
            browser_url=f"http://{browser_name(session_id)}:{BROWSER_PORT}",
            runtime_url=f"http://{runtime_name(session_id)}:{RUNTIME_PORT}/mcp",
            vnc_password=password,
        )

    async def _reap_forever(self) -> None:
        while True:
            await asyncio.sleep(self._s.reap_interval_seconds)
            try:
                await self.reap()
            except Exception:
                logger.exception("Reaper pass failed")

    async def reap(self) -> None:
        local = set(await asyncio.to_thread(self._ops.managed_session_ids))
        members = await self._redis.smembers(self._owned)
        owned = {m.decode() if isinstance(m, bytes) else m for m in members}
        for session_id in local | owned:
            try:
                await self._check(session_id)
            except Exception:
                logger.exception("Could not check session %s", session_id)

    async def _check(self, session_id: str) -> None:
        lock = self._lock(session_id)
        if lock.locked():
            return
        async with lock:
            record = await self._read(session_id)
            reason = await self._removal_reason(session_id, record)
            if reason is not None:
                await self._teardown(session_id, record, reason)

    async def _removal_reason(self, session_id: str, record: SessionInfo | None) -> str | None:
        if record is None or record.owner != self._id:
            return "orphan"
        if record.state in ("starting", "stopping"):
            return f"stale {record.state}"
        if record.state == "failed":
            return "failed"
        if not await self._redis.exists(session_alive_key(session_id)):
            return "lease lapsed"
        if not await asyncio.to_thread(self._ops.is_running, session_id):
            return "containers not running"
        return None

    async def _teardown(self, session_id: str, record: SessionInfo | None, reason: str) -> None:
        logger.info("Removing session %s (%s)", session_id, reason)
        ours = record is not None and record.owner == self._id
        keep_failed = record is not None and record.state == "failed"

        if ours and not keep_failed:
            assert record is not None
            stopping = record.model_copy(update={"state": "stopping"})
            await self._redis.set(
                session_key(session_id), stopping.model_dump_json(), ex=STOPPING_TTL_SECONDS
            )

        await self._redis.xadd(
            COMMANDS_STREAM,
            {PAYLOAD_FIELD: CancelRun(session_id=session_id).model_dump_json()},
        )
        await asyncio.to_thread(self._ops.remove_session, session_id)

        keys = [session_alive_key(session_id)]
        if ours and not keep_failed:
            keys.append(session_key(session_id))
        await self._redis.delete(*keys)
        await self._redis.srem(self._owned, session_id)

    async def _wait_healthy(self, name: str) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._s.startup_timeout_seconds
        while True:
            status, health = await asyncio.to_thread(self._ops.state, name)
            if health == "healthy":
                return
            if status not in {"created", "running"}:
                raise StartError(await self._failure(name, f"{name} stopped ({status})"))
            if loop.time() > deadline:
                raise StartError(await self._failure(name, f"{name} did not become healthy in time"))
            await asyncio.sleep(1)

    async def _wait_port(self, name: str, port: int) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._s.startup_timeout_seconds
        while True:
            try:
                _reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(name, port), timeout=2
                )
            except (OSError, TimeoutError):
                if loop.time() > deadline:
                    raise StartError(
                        await self._failure(name, f"{name} did not start listening")
                    ) from None
                await asyncio.sleep(0.5)
                continue
            writer.close()
            await writer.wait_closed()
            return

    async def _failure(self, name: str, message: str) -> str:
        logs = await asyncio.to_thread(self._ops.logs, name)
        return f"{message}. Last logs: {logs.strip()[-600:]}" if logs else message
