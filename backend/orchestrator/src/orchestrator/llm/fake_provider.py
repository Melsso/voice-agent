import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from orchestrator.llm.base import (
    Message,
    StreamItem,
    TextChunk,
    ToolCall,
    ToolSpec,
    TurnComplete,
)

_URL = re.compile(r"\b((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?)", re.IGNORECASE)
_SECONDS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)\b", re.IGNORECASE)
_TITLE = re.compile(r'"title":\s*"([^"]*)"')

WORD_DELAY_SECONDS = 0.03


@dataclass(frozen=True)
class _Step:
    say: str
    tool: str
    arguments: dict[str, Any]


def _host(url: str) -> str:
    candidate = url if "://" in url else f"https://{url}"
    return urlsplit(candidate).netloc or url


def _plan(text: str) -> list[_Step]:
    steps: list[_Step] = []

    url = _URL.search(text)
    if url:
        target = url.group(1).rstrip(".,;:!?")
        steps.append(_Step(f"Alright, I'll open {_host(target)}.", "open_tab", {"url": target}))
        steps.append(_Step("Now let me read what is on the page.", "snapshot", {}))

    if "wait" in text.lower():
        match = _SECONDS.search(text)
        seconds = float(match.group(1)) if match else 5.0
        steps.append(_Step("I'll wait for a moment.", "wait", {"seconds": seconds}))

    return steps


class FakeProvider:
    async def stream(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        start = max(
            (i for i, m in enumerate(messages) if m.role == "user" and m.text and not m.tool_results),
            default=0,
        )
        request = messages[start].text if messages else ""
        done = sum(1 for m in messages[start + 1 :] if m.tool_results)
        plan = _plan(request)

        if done < len(plan):
            step = plan[done]
            async for chunk in self._speak(step.say):
                yield chunk
            call = ToolCall(id=f"fake_{uuid.uuid4().hex[:12]}", name=step.tool, arguments=step.arguments)
            yield TurnComplete(Message(role="assistant", text=step.say, tool_calls=[call]))
            return

        if not plan:
            final = "I'm the scripted test model. Ask me to open a website, or to wait for ten seconds."
        else:
            title = self._find_title(messages[start + 1 :])
            final = f"All done. The page is titled {title}." if title else "All done."

        async for chunk in self._speak(final):
            yield chunk
        yield TurnComplete(Message(role="assistant", text=final))

    async def classify(self, *, system: str, prompt: str, choices: list[str]) -> str:
        said = prompt.rsplit("User said:", 1)[-1].strip().lower()
        if not any(c.isalpha() for c in said):
            return "ignore"
        if any(p in said for p in ("never mind", "nevermind", "cancel", "forget it", "abort")):
            return "cancel"
        if any(p in said for p in ("continue", "go ahead", "carry on", "resume", "keep going")):
            return "resume"
        if any(p in said for p in ("pause", "hold on", "wait", "stop")):
            return "pause"
        return "amend"

    @staticmethod
    async def _speak(text: str) -> AsyncIterator[TextChunk]:
        words = text.split(" ")
        for index, word in enumerate(words):
            await asyncio.sleep(WORD_DELAY_SECONDS)
            yield TextChunk(word if index == len(words) - 1 else word + " ")

    @staticmethod
    def _find_title(messages: list[Message]) -> str | None:
        for message in messages:
            for result in message.tool_results:
                match = _TITLE.search(result.content)
                if match:
                    return match.group(1)
        return None