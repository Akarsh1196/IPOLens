"""LLM access. Always go through `llm_complete` / `llm_choose_tool` so the cost guard runs."""

import time

from app.config import get_settings
from app.llm import guard
from app.llm.base import LLMError, LLMLimitError, LLMResult, ToolChoice
from app.llm.mock import MockProvider
from app.security import register_secret

__all__ = [
    "LLMError",
    "LLMLimitError",
    "LLMResult",
    "ToolChoice",
    "get_provider",
    "llm_complete",
    "llm_choose_tool",
    "force_provider",
]

_forced: str | None = None  # evals force "mock" for deterministic suites


def force_provider(name: str | None) -> None:
    global _forced
    _forced = name


def get_provider():
    s = get_settings()
    for key in (s.anthropic_api_key, s.gemini_api_key):
        if key and key.get_secret_value().strip():
            register_secret(key.get_secret_value().strip())  # so logs redact it
    name = _forced or s.llm_provider
    if name == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(s)
    if name == "gemini":
        from app.llm.gemini_provider import GeminiProvider

        return GeminiProvider(s)
    return MockProvider()


_last_call = 0.0


def _pace() -> None:
    """Space out real calls (MIN_SECONDS_BETWEEN_CALLS) for free-tier rate limits."""
    global _last_call
    gap = get_settings().min_seconds_between_calls
    wait = _last_call + gap - time.monotonic()
    if gap > 0 and wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def llm_complete(system: str, user: str, max_tokens: int = 700, task: str = "answer") -> LLMResult:
    provider = get_provider()
    if provider.name != "mock":
        guard.check_before_call()
        _pace()
    result = provider.complete(system, user, max_tokens, task)
    if provider.name != "mock":
        guard.record_call(result.cost_usd)
    return result


def llm_choose_tool(question: str, tools: list[dict], context: str = "") -> ToolChoice:
    provider = get_provider()
    if provider.name != "mock":
        guard.check_before_call()
        _pace()
    choice = provider.choose_tool(question, tools, context)
    if provider.name != "mock":
        guard.record_call(choice.cost_usd)
    return choice
