import logging
from typing import Literal, cast

from orchestrator.llm.base import LLMProvider

logger = logging.getLogger(__name__)

Intent = Literal["amend", "cancel", "pause", "resume", "ignore"]
INTENTS: list[str] = ["amend", "cancel", "pause", "resume", "ignore"]

SYSTEM_PROMPT = """You decide what a user's message means while an AI agent operates their web browser and narrates its work aloud. The message was spoken or typed while the agent was working or on hold. Answer with the decide tool.

- amend: the user adds to, corrects or redirects the current task ("also check the price", "no, use the other site").
- cancel: the user abandons the task ("never mind", "forget it", "cancel that").
- pause: the user wants the agent to hold still without abandoning the task ("wait", "hold on", "stop", "give me a second").
- resume: the user wants the agent to carry on ("continue", "go ahead", "keep going").
- ignore: not addressed to the agent: background noise, a fragment, or the agent's own words picked up by the microphone.

The agent's recent words are included because the microphone can hear the agent's own voice. Text that repeats them is ignore.
If a message could be pause or cancel, choose pause. If it contains a concrete instruction for the task, choose amend."""


class Interpreter:
    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    async def interpret(
        self, *, goal: str, state: str, spoken: list[str], text: str
    ) -> Intent:
        recent = " / ".join(spoken) if spoken else "(nothing yet)"
        prompt = (
            f"Task: {goal}\n"
            f"Agent state: {state}\n"
            f"Agent recently said: {recent}\n"
            f"User said: {text}"
        )
        try:
            answer = await self._provider.classify(
                system=SYSTEM_PROMPT, prompt=prompt, choices=INTENTS
            )
        except Exception:
            logger.exception("Interpreter failed, pausing to be safe")
            return "pause"
        return cast(Intent, answer) if answer in INTENTS else "pause"