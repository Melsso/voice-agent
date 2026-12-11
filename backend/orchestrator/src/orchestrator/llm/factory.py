from orchestrator.config import Settings
from orchestrator.llm.base import LLMProvider


def create_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "fake":
        from orchestrator.llm.fake_provider import FakeProvider

        return FakeProvider()

    if settings.llm_provider == "anthropic":
        from orchestrator.llm.anthropic_provider import AnthropicProvider

        if settings.anthropic_api_key is None:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        return AnthropicProvider(
            api_key=settings.anthropic_api_key.get_secret_value(),
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            interpreter_model=settings.interpreter_model or settings.llm_model,
        )

    raise RuntimeError(f"Unknown LLM provider: {settings.llm_provider}")