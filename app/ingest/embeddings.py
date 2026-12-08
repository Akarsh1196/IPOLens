"""Turn text into vectors (lists of numbers) so we can search by meaning.

Two backends:
  * sentence-transformers: real semantic model, runs locally, no API key.
    Install with `make setup-embeddings` (big download).
  * hash: a simple offline "bag of words" embedder. Not smart, but fast,
    deterministic and needs nothing installed. Used for tests and CI.
"""

import math
import re
import zlib

from app.config import get_settings

HASH_DIM = 512
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "the",
    "a",
    "an",
    "of",
    "and",
    "or",
    "to",
    "in",
    "on",
    "for",
    "is",
    "are",
    "was",
    "were",
    "be",
    "by",
    "with",
    "what",
    "which",
    "how",
    "does",
    "do",
    "it",
    "its",
    "this",
    "that",
    "our",
    "we",
    "as",
    "at",
    "from",
}


class HashEmbedder:
    name = "hash"

    def embed(self, texts: list[str], is_query: bool = False) -> list[list[float]]:
        return [self._one(t) for t in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        toks = [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        vec = [0.0] * HASH_DIM
        for f in feats:
            h = zlib.crc32(f.encode())
            vec[h % HASH_DIM] += 1.0
        vec = [math.log1p(v) for v in vec]  # dampen very frequent words
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


class STEmbedder:
    name = "st"

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)
        self.is_bge = "bge" in model_name.lower()

    def embed(self, texts: list[str], is_query: bool = False) -> list[list[float]]:
        if is_query and self.is_bge:
            texts = ["Represent this sentence for searching relevant passages: " + t for t in texts]
        return self.model.encode(texts, normalize_embeddings=True).tolist()


_cache: dict[str, object] = {}


def get_embedder():
    s = get_settings()
    backend = s.embedding_backend
    if backend == "auto":
        try:
            import sentence_transformers  # noqa: F401

            backend = "sentence-transformers"
        except ImportError:
            backend = "hash"
    key = f"{backend}:{s.embedding_model}"
    if key not in _cache:
        _cache[key] = STEmbedder(s.embedding_model) if backend == "sentence-transformers" else HashEmbedder()
    return _cache[key]
