"""Real LLM provider (Anthropic). Only used when LLM_PROVIDER=anthropic."""

from app.config import Settings
from app.llm.base import LLMError, LLMResult, ToolChoice
from app.security import redact


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, settings: Settings):
        if not settings.api_key_set:
            raise LLMError("ANTHROPIC_API_KEY is not set in .env (see docs/SECURITY.md).")
        import anthropic  # imported lazily so mock mode never needs it

        self.model = settings.llm_model
        self._s = settings
        self._client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key.get_secret_value(), max_retries=2
        )

    def _cost(self, i: int, o: int) -> float:
        return (i * self._s.llm_price_in_per_mtok + o * self._s.llm_price_out_per_mtok) / 1_000_000

    def complete(self, system: str, user: str, max_tokens: int = 700, task: str = "answer") -> LLMResult:
        try:
            r = self._client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except Exception as e:  # SDK errors may echo request details: always redact
            raise LLMError(redact(f"LLM call failed: {type(e).__name__}: {e}")) from None
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        i, o = r.usage.input_tokens, r.usage.output_tokens
        return LLMResult(text, i, o, self._cost(i, o), "anthropic", self.model)

    def choose_tool(self, question: str, tools: list[dict], context: str = "") -> ToolChoice:
        api_tools = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "input_schema": t["inputSchema"],
            }
            for t in tools
        ]
        system = "You can call tools to answer the user. Choose the single best tool.\n" + context
        try:
            r = self._client.messages.create(
                model=self.model,
                max_tokens=300,
                system=system,
                tools=api_tools,
                messages=[{"role": "user", "content": question}],
            )
        except Exception as e:
            raise LLMError(redact(f"LLM call failed: {type(e).__name__}: {e}")) from None
        i, o = r.usage.input_tokens, r.usage.output_tokens
        for b in r.content:
            if getattr(b, "type", "") == "tool_use":
                return ToolChoice(b.name, dict(b.input), i, o, self._cost(i, o))
        return ToolChoice(None, {}, i, o, self._cost(i, o))
