"""Settings loaded from the `.env` file in the project folder.

Beginner note: pydantic-settings reads environment variables (and `.env`) and
validates them. The API key is a `SecretStr`, so printing the settings object
shows `**********` instead of the real key.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = the folder that contains `app/`. We load `.env` from here
# (not from the current directory) so the MCP server finds it even when
# Claude Desktop starts it from somewhere else.
ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    # LLM
    llm_provider: Literal["mock", "anthropic", "gemini"] = "mock"
    llm_model: str = "claude-haiku-5-5"
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    # Wait at least this many seconds between real LLM calls (free tiers limit
    # requests per minute; 4-5 keeps Gemini's free tier happy). 0 = no wait.
    min_seconds_between_calls: float = 0.0
    max_llm_calls_per_day: int = 200
    max_cost_per_run: float = 1.0
    llm_price_in_per_mtok: float = 1.0
    llm_price_out_per_mtok: float = 5.0

    # Retrieval
    embedding_backend: Literal["auto", "hash", "sentence-transformers"] = "auto"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    chunk_tokens: int = 300
    chunk_overlap_tokens: int = 40
    top_k: int = 8
    retrieval_mode: Literal["vector", "hybrid"] = "hybrid"  # hybrid = embeddings + BM25 keyword search
    # Rerank hybrid candidates with a small cross-encoder (needs sentence-transformers; falls back if missing)
    reranker: Literal["none", "cross-encoder"] = "cross-encoder"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    # Server
    host: str = "127.0.0.1"
    port: int = 8000
    max_upload_mb: int = 30
    rate_limit_per_minute: int = 20
    data_dir: Path = ROOT / "data"

    # Optional features
    enable_gmp_fetch: bool = False
    # The https page to read GMP from (you choose it, after checking its terms).
    gmp_source_url: str = ""

    @staticmethod
    def _has(key: SecretStr | None) -> bool:
        return bool(key and key.get_secret_value().strip())

    @property
    def api_key_set(self) -> bool:
        """Is the key for the selected provider set? (In mock mode: is any key set.)"""
        if self.llm_provider == "anthropic":
            return self._has(self.anthropic_api_key)
        if self.llm_provider == "gemini":
            return self._has(self.gemini_api_key)
        return self._has(self.anthropic_api_key) or self._has(self.gemini_api_key)

    @property
    def effective_model(self) -> str:
        """The model actually used. Gemini uses GEMINI_MODEL, so a leftover
        Claude name in LLM_MODEL never gets sent to Google."""
        return self.gemini_model if self.llm_provider == "gemini" else self.llm_model

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ipolens.db"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.upload_dir, self.chroma_dir):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Used by tests and the eval compare helper after changing env vars."""
    get_settings.cache_clear()
