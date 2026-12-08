"""Test setup: every test gets its own empty data folder and runs in MOCK mode."""

import pytest

from app.config import reset_settings_cache
from app.llm import force_provider, guard


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("RERANKER", "none")  # no model download in tests
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("ENABLE_GMP_FETCH", "false")
    reset_settings_cache()
    force_provider(None)
    guard.reset_run(None)
    yield
    reset_settings_cache()
