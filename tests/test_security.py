import logging

import pytest
from fastapi import HTTPException

from app.config import get_settings, reset_settings_cache
from app.llm import get_provider, guard
from app.llm.base import LLMLimitError
from app.security import (
    RateLimiter,
    UploadError,
    install_log_redaction,
    redact,
    register_secret,
    safe_stored_name,
    validate_pdf_bytes,
)

# Built at run time so the source never holds a string shaped like a real Anthropic key.
FAKE_KEY = "sk-ant-" + "api03-" + "FAKE" * 3 + "1234567890abcdefXYZ"


def test_redact_removes_key_shapes():
    assert FAKE_KEY not in redact(f"error calling api with {FAKE_KEY}")
    assert "abc123secret" not in redact("Authorization: Bearer abc123secretvalue")
    assert "hunter2hunter2" not in redact('{"api_key": "hunter2hunter2"}')  # pragma: allowlist secret


def test_fake_key_never_in_logs_or_repr(monkeypatch, caplog):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    reset_settings_cache()
    s = get_settings()
    assert s.api_key_set
    assert FAKE_KEY not in repr(s) and FAKE_KEY not in str(s)  # SecretStr hides it
    install_log_redaction()
    get_provider()  # registers the exact key with the redactor
    logging.getLogger("ipolens.test").warning("calling with key %s", FAKE_KEY)
    logging.getLogger("ipolens.test").warning("custom token=%s", "totally-different-plain-secret")
    assert FAKE_KEY not in caplog.text
    register_secret("totally-different-plain-secret")
    assert "totally-different-plain-secret" not in redact("x totally-different-plain-secret y")


def test_pdf_validation():
    validate_pdf_bytes(b"%PDF-1.7 hello", 1)
    with pytest.raises(UploadError):
        validate_pdf_bytes(b"MZ not a pdf", 1)
    with pytest.raises(UploadError):
        validate_pdf_bytes(b"", 1)
    with pytest.raises(UploadError):
        validate_pdf_bytes(b"%PDF-" + b"0" * (2 * 1024 * 1024), 1)


def test_safe_names_are_random_and_clean():
    a, b = safe_stored_name(), safe_stored_name()
    assert a != b and a.endswith(".pdf") and "/" not in a and ".." not in a


def test_rate_limiter():
    rl = RateLimiter()
    for _ in range(3):
        rl.check("c", "ask", 3)
    with pytest.raises(HTTPException):
        rl.check("c", "ask", 3)


def test_cost_guard_run_budget():
    guard.reset_run(0.01)
    guard.check_before_call()
    guard.record_call(0.02)
    with pytest.raises(LLMLimitError):
        guard.check_before_call()


def test_cost_guard_daily_calls(monkeypatch):
    monkeypatch.setenv("MAX_LLM_CALLS_PER_DAY", "2")
    reset_settings_cache()
    guard.record_call(0.0)
    guard.record_call(0.0)
    with pytest.raises(LLMLimitError):
        guard.check_before_call()


# Built at run time so the source never holds a string shaped like a real Google key
# (GitHub secret scanning flags any "AIza" + 35 characters, fake or not).
FAKE_GEMINI_KEY = "AIza" + "FAKE" * 8 + "123"


def test_gemini_key_never_in_api_or_logs(monkeypatch, caplog):
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_KEY)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    reset_settings_cache()
    s = get_settings()
    assert s.api_key_set and s.effective_model.startswith("gemini")
    assert FAKE_GEMINI_KEY not in repr(s)
    install_log_redaction()
    p = get_provider()
    assert p.name == "gemini"
    logging.getLogger("ipolens.test").warning("key %s", FAKE_GEMINI_KEY)
    assert FAKE_GEMINI_KEY not in caplog.text


def test_gemini_without_key_fails_clearly(monkeypatch):
    import pytest

    from app.llm import LLMError

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    reset_settings_cache()
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        get_provider()


def test_gemini_schema_cleaning():
    from app.llm.gemini_provider import _clean_schema

    s = _clean_schema(
        {
            "type": "object",
            "title": "x",
            "additionalProperties": False,
            "properties": {
                "fy": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None, "title": "Fy"}
            },
            "required": [],
        }
    )
    assert s == {"type": "OBJECT", "properties": {"fy": {"type": "STRING", "nullable": True}}, "required": []}


def test_redaction_keeps_uvicorn_access_log_working(monkeypatch):
    """Regression: redaction used to empty record.args, which crashed uvicorn's
    access-log formatter ("not enough values to unpack")."""
    from uvicorn.logging import AccessFormatter

    from app.security import register_secret

    install_log_redaction()
    register_secret(FAKE_GEMINI_KEY)
    rec = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", f"/api/x?k={FAKE_GEMINI_KEY}", "1.1", 200),
        None,
    )
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s').format(rec)
    assert "GET /api/x" in line and "200" in line
    assert FAKE_GEMINI_KEY not in line
