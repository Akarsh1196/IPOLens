"""ChromaDB wrapper: store chunk vectors on disk and search them.

Beginner note: Chroma is a small local vector database. We compute the
embeddings ourselves (see embeddings.py) and hand Chroma the numbers.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import get_settings
from app.ingest.embeddings import get_embedder

_clients: dict[str, chromadb.api.ClientAPI] = {}
# Reciprocal rank fusion constant. Small = the two rankings take turns at the top (best of both);
# the classic 60 flattens ranks and let mid-ranked chunks found by both lists push out the best ones.
RRF_K = 1


@dataclass
class Hit:
    text: str
    score: float  # cosine similarity, higher = more similar
    company_id: int
    doc_id: int
    page: int
    section: str
    company_name: str
    doc_type: str
    fiscal_year: str


def _collection():
    s = get_settings()
    s.ensure_dirs()
    path = str(s.chroma_dir)
    if path not in _clients:
        _clients[path] = chromadb.PersistentClient(
            path=path, settings=ChromaSettings(anonymized_telemetry=False)
        )
    # one collection per embedding backend: vectors from different models are not comparable
    return _clients[path].get_or_create_collection(
        f"chunks_{get_embedder().name}", metadata={"hnsw:space": "cosine"}
    )


def add_chunks(chunks: list[dict]) -> None:
    """chunks: dicts with id, text, embed_text and metadata fields."""
    if not chunks:
        return
    emb = get_embedder().embed([c["embed_text"] for c in chunks])
    col = _collection()
    for i in range(0, len(chunks), 200):
        part = chunks[i : i + 200]
        col.add(
            ids=[c["id"] for c in part],
            documents=[c["text"] for c in part],
            embeddings=emb[i : i + 200],
            metadatas=[c["meta"] for c in part],
        )


def delete_doc(doc_id: int) -> None:
    _collection().delete(where={"doc_id": doc_id})


def search(query: str, k: int = 6, company_id: int | None = None, doc_id: int | None = None) -> list[Hit]:
    """Top-k chunks. In hybrid mode (default) the embedding ranking and a BM25 keyword
    ranking are merged with reciprocal rank fusion: embeddings catch paraphrases, BM25
    catches exact names and numbers ("Walker Chandiok", "EBITDA", "face value")."""
    s = get_settings()
    if s.retrieval_mode == "vector":
        return _vector_search(query, k, company_id, doc_id)
    n = max(3 * k, 25)
    vec = _vector_search(query, n, company_id, doc_id)
    kw = _bm25_search(query, n, company_id, doc_id)
    if s.reranker == "cross-encoder":
        # The cover and first pages of an offer document summarise the offer (type, size, BRLMs,
        # registrar, promoters, selling shareholders) in layout-heavy text that search ranks poorly.
        # Always let the reranker consider them; it keeps them only if they are relevant.
        ranked = _rerank(query, vec + kw + _first_pages(company_id, doc_id), s.reranker_model)
        if ranked is not None:
            return ranked[:k]
    fused: dict[tuple, list] = {}
    for hits in (vec, kw):
        for rank, h in enumerate(hits):
            key = (h.doc_id, h.page, h.text[:80])
            fused.setdefault(key, [h, 0.0])[1] += 1.0 / (RRF_K + rank)
    best = sorted(fused.values(), key=lambda x: -x[1])[:k]
    return [h for h, _ in best]


FIRST_PAGES = 2


def _first_pages(company_id=None, doc_id=None) -> list[Hit]:
    col = _collection()
    where = {"page": {"$lte": FIRST_PAGES}}
    extra = _where(company_id, doc_id)
    if extra:
        where = {"$and": [where, *(extra["$and"] if "$and" in extra else [extra])]}
    got = col.get(where=where, include=["documents", "metadatas"])
    return [_hit(t, m, 0.0) for t, m in zip(got["documents"], got["metadatas"], strict=True)]


# ------------------------------------------------------------- reranking
_rerankers: dict[str, object] = {}


def _rerank(query: str, hits: list[Hit], model: str) -> list[Hit] | None:
    """Score each (question, passage) pair with a cross-encoder, which reads both together
    and so judges relevance far better than comparing two separate embeddings. Returns None
    when the model is unavailable (e.g. sentence-transformers not installed): caller falls back."""
    if model not in _rerankers:
        try:
            from sentence_transformers import CrossEncoder

            _rerankers[model] = CrossEncoder(model)
        except Exception as e:  # not installed / offline: remember and use rank fusion instead
            import logging

            logging.getLogger(__name__).warning(
                "Reranker unavailable (%s); using rank fusion.", type(e).__name__
            )
            _rerankers[model] = None
    ce = _rerankers[model]
    if ce is None:
        return None
    unique: dict[tuple, Hit] = {}
    for h in hits:
        unique.setdefault((h.doc_id, h.page, h.text[:80]), h)
    cands = list(unique.values())
    if not cands:
        return []
    scores = ce.predict([(query, h.text) for h in cands])
    order = sorted(zip(scores, range(len(cands)), strict=True), key=lambda x: -x[0])
    return [cands[i] for _, i in order]


def _where(company_id, doc_id):
    filters = []
    if company_id is not None:
        filters.append({"company_id": company_id})
    if doc_id is not None:
        filters.append({"doc_id": doc_id})
    return None if not filters else filters[0] if len(filters) == 1 else {"$and": filters}


def _hit(text: str, meta: dict, score: float) -> Hit:
    return Hit(
        text=text,
        score=score,
        company_id=meta["company_id"],
        doc_id=meta["doc_id"],
        page=meta["page"],
        section=meta.get("section", ""),
        company_name=meta["company_name"],
        doc_type=meta["doc_type"],
        fiscal_year=meta.get("fiscal_year", ""),
    )


# ---------------------------------------------------------------- BM25 (keyword)
_STOP = set(
    """a an the of in on at to for from by with and or is are was were be been what which who whom whose
how when where why does do did has have had this that these those it its as any all our your their company
companies about into than then there per each""".split()
)
_bm25_cache: dict[tuple, tuple] = {}


def _tok(text: str) -> list[str]:
    toks = re.findall(r"[a-z0-9]+(?:[.,][0-9]+)*", text.lower())
    return [t.replace(",", "") for t in toks if t not in _STOP and len(t) > 1]


def _bm25_index(col, where):
    key = (id(col), col.name, col.count(), str(where))
    if key not in _bm25_cache:
        _bm25_cache.clear()  # one index at a time is enough for a local app
        got = col.get(where=where, include=["documents", "metadatas"])
        docs = [
            Counter(_tok(t + " " + m.get("section", "")))
            for t, m in zip(got["documents"], got["metadatas"], strict=True)
        ]
        df = Counter(w for d in docs for w in d)
        avg = sum(sum(d.values()) for d in docs) / max(len(docs), 1)
        _bm25_cache[key] = (got["documents"], got["metadatas"], docs, df, avg)
    return _bm25_cache[key]


def _bm25_search(query: str, k: int, company_id=None, doc_id=None) -> list[Hit]:
    col = _collection()
    if col.count() == 0:
        return []
    texts, metas, docs, df, avg = _bm25_index(col, _where(company_id, doc_id))
    n, q = len(docs), set(_tok(query))
    if not n or not q:
        return []
    k1, b = 1.5, 0.75
    idf = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in q if df[w]}
    scores = []
    for i, d in enumerate(docs):
        length = sum(d.values()) or 1
        s = sum(idf[w] * d[w] * (k1 + 1) / (d[w] + k1 * (1 - b + b * length / avg)) for w in idf if d[w])
        if s > 0:
            scores.append((s, i))
    scores.sort(reverse=True)
    return [_hit(texts[i], metas[i], s) for s, i in scores[:k]]


def _vector_search(
    query: str, k: int = 6, company_id: int | None = None, doc_id: int | None = None
) -> list[Hit]:
    col = _collection()
    if col.count() == 0:
        return []
    filters = []
    if company_id is not None:
        filters.append({"company_id": company_id})
    if doc_id is not None:
        filters.append({"doc_id": doc_id})
    where = None if not filters else filters[0] if len(filters) == 1 else {"$and": filters}
    q = get_embedder().embed([query], is_query=True)
    res = col.query(query_embeddings=q, n_results=k, where=where)
    hits = []
    for text, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0], strict=True):
        hits.append(
            Hit(
                text=text,
                score=1.0 - dist,
                company_id=meta["company_id"],
                doc_id=meta["doc_id"],
                page=meta["page"],
                section=meta.get("section", ""),
                company_name=meta["company_name"],
                doc_type=meta["doc_type"],
                fiscal_year=meta.get("fiscal_year", ""),
            )
        )
    return hits
