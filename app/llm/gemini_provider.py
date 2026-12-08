"""Real LLM provider (Google Gemini). Only used when LLM_PROVIDER=gemini.

Beginner note: this talks to the Gemini REST API with plain HTTP (httpx), so no
extra SDK is needed. The key goes in the `x-goog-api-key` header, never in the
URL, so it cannot end up in an error message or a log line that prints URLs.

Free tier: with no billing account attached, Google never charges; going over
the free limits returns HTTP 429 ("rate limited"). We wait and retry a couple of
times, then give up with a clear message.
"""

import time

import httpx

from app.config import Settings
from app.llm.base import LLMError, LLMResult, ToolChoice
from app.security import redact

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_WAITS = (5, 20)  # seconds to wait after a 429 before trying again (503 "busy" waits less)

# Gemini's tool schemas accept a subset of JSON Schema (OpenAPI style).
_ALLOWED_KEYS = {"type", "description", "properties", "required", "items", "enum", "format", "nullable"}


def _clean_schema(schema: dict) -> dict:
    """Convert an MCP JSON Schema into the subset Gemini accepts."""
    if not isinstance(schema, dict):
        return {}
    s = dict(schema)
    # pydantic writes optional args as anyOf: [{type: X}, {type: null}]
    for key in ("anyOf", "oneOf"):
        if key in s:
            options = [o for o in s.pop(key) if o.get("type") != "null"]
            if options:
                s = {**options[0], **s}
                s["nullable"] = True
    out = {k: v for k, v in s.items() if k in _ALLOWED_KEYS}
    if "properties" in out:
        out["properties"] = {k: _clean_schema(v) for k, v in out["properties"].items()}
    if "items" in out:
        out["items"] = _clean_schema(out["items"])
    if isinstance(out.get("type"), str):
        out["type"] = out["type"].upper()
    if "enum" in out:
        out["enum"] = [str(e) for e in out["enum"]]
    return out


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: Settings):
        key = settings.gemini_api_key.get_secret_value().strip() if settings.gemini_api_key else ""
        if not key:
            raise LLMError("GEMINI_API_KEY is not set in .env (see docs/SECURITY.md).")
        self.model = settings.effective_model
        self._s = settings
        self._key = key

    def _cost(self, i: int, o: int) -> float:
        return (i * self._s.llm_price_in_per_mtok + o * self._s.llm_price_out_per_mtok) / 1_000_000

    def _post(self, body: dict) -> dict:
        url = API.format(model=self.model)
        headers = {"x-goog-api-key": self._key, "Content-Type": "application/json"}
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                r = httpx.post(url, json=body, headers=headers, timeout=60)
            except httpx.TransportError as e:  # dropped connection / timeout: temporary, retry
                if attempt < len(RETRY_WAITS):
                    time.sleep(2 + 3 * attempt)
                    continue
                raise LLMError(redact(f"LLM call failed: {type(e).__name__}: {e}")) from None
            except Exception as e:
                raise LLMError(redact(f"LLM call failed: {type(e).__name__}: {e}")) from None
            busy = r.status_code in (500, 503)  # "model is experiencing high demand": temporary
            if (r.status_code == 429 or busy) and attempt < len(RETRY_WAITS):
                time.sleep(RETRY_WAITS[attempt] if r.status_code == 429 else 2 + 3 * attempt)
                continue
            if r.status_code == 429:
                raise LLMError(
                    "Gemini free-tier rate limit reached. Wait a minute (or until tomorrow) and try again."
                )
            if busy:
                raise LLMError("Gemini is busy right now (Google says: high demand). Try again in a minute.")
            if r.status_code >= 400:
                raise LLMError(redact(f"LLM call failed: HTTP {r.status_code}: {r.text[:300]}"))
            return r.json()
        raise LLMError("LLM call failed.")  # not reached

    def _base_body(self, system: str, user: str, max_tokens: int) -> dict:
        gen: dict = {"maxOutputTokens": max_tokens}
        if "2.5-flash" in self.model:
            gen["thinkingConfig"] = {"thinkingBudget": 0}  # no hidden "thinking" tokens eating the budget
        elif not self.model.startswith("gemini-2"):
            # Newer models may "think" before answering, and thinking tokens count
            # against maxOutputTokens. Leave room so the answer is not cut off.
            gen["maxOutputTokens"] = max_tokens + 2048
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": gen,
        }

    @staticmethod
    def _usage(data: dict) -> tuple[int, int]:
        u = data.get("usageMetadata", {})
        out = u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
        return u.get("promptTokenCount", 0), out

    @staticmethod
    def _parts(data: dict) -> list[dict]:
        cands = data.get("candidates") or []
        if not cands:
            return []
        return (cands[0].get("content") or {}).get("parts") or []

    def complete(self, system: str, user: str, max_tokens: int = 700, task: str = "answer") -> LLMResult:
        data = self._post(self._base_body(system, user, max_tokens))
        text = "".join(p.get("text", "") for p in self._parts(data) if not p.get("thought"))
        i, o = self._usage(data)
        return LLMResult(text, i, o, self._cost(i, o), "gemini", self.model)

    def choose_tool(self, question: str, tools: list[dict], context: str = "") -> ToolChoice:
        system = "You can call tools to answer the user. Choose the single best tool.\n" + context
        body = self._base_body(system, question, 300)
        body["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": t["name"],
                        "description": t.get("description", ""),
                        "parameters": _clean_schema(t.get("inputSchema") or {"type": "object"}),
                    }
                    for t in tools
                ]
            }
        ]
        body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        data = self._post(body)
        i, o = self._usage(data)
        for p in self._parts(data):
            fc = p.get("functionCall")
            if fc:
                return ToolChoice(fc.get("name"), dict(fc.get("args") or {}), i, o, self._cost(i, o))
        return ToolChoice(None, {}, i, o, self._cost(i, o))
