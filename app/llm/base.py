"""Common types for LLM providers."""

from dataclasses import dataclass, field
from typing import Protocol


class LLMError(RuntimeError):
    """Any LLM failure. The message is always redacted (no keys)."""


class LLMLimitError(LLMError):
    """Daily-call or cost limit reached (the cost guard fired)."""


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    provider: str = "mock"
    model: str = "mock"


@dataclass
class ToolChoice:
    """Which MCP tool the model picked, and with what arguments."""

    name: str | None
    args: dict = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class LLMProvider(Protocol):
    name: str
    model: str

    def complete(self, system: str, user: str, max_tokens: int = 700, task: str = "answer") -> LLMResult: ...

    def choose_tool(self, question: str, tools: list[dict], context: str = "") -> ToolChoice: ...
