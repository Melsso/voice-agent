"""Send a command to the orchestrator and print the resulting events.

    python -m orchestrator.cli "open example.com and read me the heading"
    python -m orchestrator.cli --pause
    python -m orchestrator.cli --resume
    python -m orchestrator.cli --cancel
"""

import argparse
import asyncio
import json
import time

from contracts import (
    COMMANDS_STREAM,
    DEFAULT_SESSION_ID,
    PAYLOAD_FIELD,
    CancelRun,
    ErrorEvent,
    Narration,
    PauseRun,
    ResumeRun,
    RunFinished,
    StartRun,
    StateChanged,
    TextDelta,
    ToolCalled,
    ToolResulted,
    event_adapter,
    events_stream,
    read_entries,
)
from redis.asyncio import Redis

from orchestrator.config import Settings


def control_command(args: argparse.Namespace) -> CancelRun | PauseRun | ResumeRun | None:
    if args.cancel:
        return CancelRun(session_id=args.session)
    if args.pause:
        return PauseRun(session_id=args.session)
    if args.resume:
        return ResumeRun(session_id=args.session)
    return None


async def run(args: argparse.Namespace) -> None:
    redis = Redis.from_url(Settings().redis_url, decode_responses=True)
    try:
        control = control_command(args)
        if control is not None:
            await redis.xadd(COMMANDS_STREAM, {PAYLOAD_FIELD: control.model_dump_json()})
            return

        if not args.text:
            raise SystemExit("Provide the task text, or use --pause, --resume or --cancel")

        last_id = f"{int(time.time() * 1000)}-0"
        command = StartRun(session_id=args.session, text=args.text)
        await redis.xadd(COMMANDS_STREAM, {PAYLOAD_FIELD: command.model_dump_json()})

        while True:
            response = await redis.xread(
                {events_stream(args.session): last_id}, count=50, block=60_000
            )
            entries = read_entries(response)
            if not entries:
                print("\n(no events for 60s)")
                return
            for entry_id, fields in entries:
                last_id = entry_id
                event = event_adapter.validate_json(fields[PAYLOAD_FIELD])
                if event.run_id != command.run_id:
                    continue
                if isinstance(event, TextDelta):
                    print(event.text, end="", flush=True)
                elif isinstance(event, Narration):
                    print(f"\n(narration) {event.text}", flush=True)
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
    parser.add_argument("--pause", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--session", default=DEFAULT_SESSION_ID)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()