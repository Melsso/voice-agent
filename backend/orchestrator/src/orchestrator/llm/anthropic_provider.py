from collections.abc import AsyncIterator
from typing import Any

from anthropic import AsyncAnthropic

from orchestrator.llm.base import (
    Message,
    StreamItem,
    TextChunk,
    ToolCall,
    ToolSpec,
    TurnComplete,
)


def _to_api_message(message: Message) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    for result in message.tool_results:
        blocks.append(
            {
                "type": "tool_result",
                "tool_use_id": result.call_id,
                "content": result.content,
                "is_error": result.is_error,
            }
        )
    if message.text:
        blocks.append({"type": "text", "text": message.text})
    for call in message.tool_calls:
        blocks.append(
            {
                "type": "tool_use",
                "id": call.id,
                "name": call.name,
                "input": call.arguments,
            }
        )
    return {"role": message.role, "content": blocks}


class AnthropicProvider:
    def __init__(
        self, api_key: str, model: str, max_tokens: int, interpreter_model: str
    ) -> None:
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model
        self._max_tokens = max_tokens
        self._interpreter_model = interpreter_model

    async def stream(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
    ) -> AsyncIterator[StreamItem]:
        params: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "system": system,
            "messages": [_to_api_message(m) for m in messages],
        }
        if tools:
            params["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.input_schema,
                }
                for t in tools
            ]
            params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}

        async with self._client.messages.stream(**params) as stream:
            async for text in stream.text_stream:
                yield TextChunk(text)
            final = await stream.get_final_message()

        text = "".join(b.text for b in final.content if b.type == "text")
        calls = [
            ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
            for b in final.content
            if b.type == "tool_use"
        ]
        yield TurnComplete(Message(role="assistant", text=text, tool_calls=calls))

    async def classify(self, *, system: str, prompt: str, choices: list[str]) -> str:
        params: dict[str, Any] = {
            "model": self._interpreter_model,
            "max_tokens": 64,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [
                {
                    "name": "decide",
                    "description": "Report the classification of the user's message.",
                    "input_schema": {
                        "type": "object",
                        "properties": {"intent": {"type": "string", "enum": choices}},
                        "required": ["intent"],
                    },
                }
            ],
            "tool_choice": {"type": "tool", "name": "decide"},
        }
        response = await self._client.messages.create(**params)
        for block in response.content:
            if block.type == "tool_use":
                return str(dict(block.input).get("intent", ""))
        return ""