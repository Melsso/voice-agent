import argparse
import asyncio
import json
import time
from typing import cast

from contracts import (
    COMMANDS_STREAM,
    DEFAULT_SESSION_ID,
    PAYLOAD_FIELD,
    CancelRun,
    ErrorEvent,
    RunFinished,
    StartRun,
    StateChanged,
    TextDelta,
    ToolCalled,
    ToolResulted,
    event_adapter,
    events_stream,
)
from redis.asyncio import Redis

from orchestrator.config import Settings

StreamResponse = list[
    tuple[
        str,
        list[tuple[str, dict[str, str]]],
    ]
]

async def run(args: argparse.Namespace) -> None:
    redis = Redis.from_url(Settings().redis_url, decode_responses=True)
    try:
        if args.cancel:
            cancel_command = CancelRun(session_id=args.session)
            await redis.xadd(COMMANDS_STREAM, {PAYLOAD_FIELD: cancel_command.model_dump_json()})
            return

        if not args.text:
            raise SystemExit("Provide the task text, or use --cancel")

        last_id = f"{int(time.time() * 1000)}-0"
        command = StartRun(session_id=args.session, text=args.text)
        await redis.xadd(COMMANDS_STREAM, {PAYLOAD_FIELD: command.model_dump_json()})

        while True:
            response = cast(
                StreamResponse,
                await redis.xread({events_stream(args.session): last_id}, count=50, block=60_000)
            )
            if not response:
                print("\n(no events for 60s)")
                return
            for _stream, entries in response:
                for entry_id, fields in entries:
                    last_id = entry_id
                    event = event_adapter.validate_json(fields[PAYLOAD_FIELD])
                    if event.run_id != command.run_id:
                        continue
                    if isinstance(event, TextDelta):
                        print(event.text, end="", flush=True)
                    elif isinstance(event, StateChanged):
                        print(f"\n[{event.state}]", flush=True)
                    elif isinstance(event, ToolCalled):
                        print(f"-> {event.name}({json.dumps(event.arguments)})", flush=True)
                    elif isinstance(event, ToolResulted):
                        flag = " (error)" if event.is_error else ""
                        print(f"<- {event.content[:300]}{flag}", flush=True)
                    elif isinstance(event, ErrorEvent):
                        print(f"\nerror: {event.message}")
                        return
                    elif isinstance(event, RunFinished):
                        print(f"\nfinished: {event.status}")
                        return
    finally:
        await redis.aclose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("text", nargs="?")
    parser.add_argument("--cancel", action="store_true")
    parser.add_argument("--session", default=DEFAULT_SESSION_ID)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()