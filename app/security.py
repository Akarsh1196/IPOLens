"""Security helpers: secret redaction, upload validation, rate limiting, headers.

Beginner note: none of this talks to the LLM. It is the "bouncer" that sits in
front of everything else.
"""

import logging
import re
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

# ---------------------------------------------------------------- redaction
# Patterns that look like secrets. Anything matching is replaced by [REDACTED].
_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),  # Anthropic/OpenAI style keys
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)(x-api-key|api[_-]?key|authorization|secret|token|password)(['\"\s:=]+)[^\s'\",}]{6,}"),
    re.compile(r"\b[A-Za-z0-9_\-]{40,}\b"),  # long random-looking tokens
]
_extra_secrets: set[str] = set()


def register_secret(value: str | None) -> None:
    """Tell the redactor about an exact secret value (e.g. the configured key)."""
    if value and len(value) >= 6:
        _extra_secrets.add(value)


def redact(text: object) -> str:
    out = str(text)
    for s in _extra_secrets:
        out = out.replace(s, "[REDACTED]")
    for pat in _PATTERNS:
        if pat.groups >= 2:
            out = pat.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out


_factory_installed = False


def _redact_arg(a):
    """Strings are redacted; other objects are replaced by redacted text only if
    their text form contains a secret (so ints etc. keep their type)."""
    if isinstance(a, str):
        return redact(a)
    if isinstance(a, (int, float, bool)) or a is None:
        return a
    text = str(a)
    cleaned = redact(text)
    return cleaned if cleaned != text else a


def install_log_redaction() -> None:
    """Wrap the log record factory so EVERY log line is redacted, whatever handler prints it."""
    global _factory_installed
    if _factory_installed:
        return
    old_factory = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        record = old_factory(*args, **kwargs)
        # Redact the message and each argument IN PLACE. We must keep record.args
        # as it is: some formatters (uvicorn's access log) unpack it themselves.
        try:
            if isinstance(record.msg, str):
                record.msg = redact(record.msg)
            elif record.msg is not None and redact(str(record.msg)) != str(record.msg):
                record.msg = redact(str(record.msg))
            if isinstance(record.args, tuple):
                record.args = tuple(_redact_arg(a) for a in record.args)
            elif isinstance(record.args, dict):
                record.args = {k: _redact_arg(v) for k, v in record.args.items()}
        except Exception:  # never let logging crash the app
            pass
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


# ------------------------------------------------------------------ uploads
class UploadError(ValueError):
    """Raised with a user-friendly message when an upload is rejected."""


def validate_pdf_bytes(data: bytes, max_mb: int) -> None:
    if not data:
        raise UploadError("The file is empty.")
    if len(data) > max_mb * 1024 * 1024:
        raise UploadError(f"File is larger than the {max_mb} MB limit.")
    # Magic bytes: a real PDF starts with "%PDF-" (we allow a little leading junk).
    if b"%PDF-" not in data[:1024]:
        raise UploadError("This does not look like a PDF (missing %PDF header).")


def safe_stored_name() -> str:
    """Random filename. We never use the name the user's browser sent."""
    return secrets.token_hex(16) + ".pdf"


# ------------------------------------------------------------- rate limiting
class RateLimiter:
    """Tiny in-memory sliding-window limiter (per client + bucket)."""

    def __init__(self) -> None:
        self.hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, client: str, bucket: str, limit: int, window: float = 60.0) -> None:
        now = time.monotonic()
        q = self.hits[(client, bucket)]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Too many requests. Please wait a minute and try again.")
        q.append(now)


rate_limiter = RateLimiter()


def rate_limit(bucket: str):
    """FastAPI dependency factory: `Depends(rate_limit("ask"))`."""
    from app.config import get_settings

    def dep(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        rate_limiter.check(client, bucket, get_settings().rate_limit_per_minute)

    return dep


# ------------------------------------------------------------------ headers
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response


class SameOriginMiddleware(BaseHTTPMiddleware):
    """Block cross-site writes (CSRF) and DNS-rebinding: unsafe methods must
    come from the same host as the page that sent them."""

    async def dispatch(self, request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            host = request.headers.get("host", "")
            if origin and origin.split("://", 1)[-1] != host:
                from starlette.responses import JSONResponse

                return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
        return await call_next(request)
