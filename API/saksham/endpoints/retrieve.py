"""
Step 3 — /retrieve endpoint
Semantic search over the Saksham knowledge base with reranker.
Called by the Gateway (Step 5). Never calls anything else.
"""

import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

from fastapi import APIRouter
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer, CrossEncoder
from datetime import datetime, timezone
from collections import OrderedDict
import chromadb

router = APIRouter()

# ── Result cache ──────────────────────────────────────────────────────────────
# Government users hammer the same top questions; embedding + reranking the same
# string repeatedly is pure waste. Cache the final chunk list keyed on the exact
# (query, top_k). The corpus is immutable for the life of the process, so the
# only invalidation needed is a restart (which happens on any KB re-ingest).
_CACHE: "OrderedDict[tuple[str, int], list[dict]]" = OrderedDict()
_CACHE_MAX = 256

# ── Interim vs. final report tagging ────────────────────────────────────────
# Stakeholder rule: interim data may be shown for context but must never be
# the sole basis of a claim — final data is authoritative. The Milestone 4
# snapshot's headline counts are superseded by the later District Collector
# snapshot (see ontology/data/doc_tiers.yaml: collector_snapshot_2026_07_07
# "supersedes snapshot_milestone_mar_jun_26 for headline coverage").
def _data_status(source: str) -> str | None:
    if "Milestone" in source and "Snapshot" in source:
        return ("interim - superseded by the District Collector snapshot "
                "(7 Jul 2026) for headline counts; do not cite as the basis "
                "of a claim if a final figure is available")
    if "District Collector" in source:
        return "final - authoritative for headline counts"
    return None


# ── Constants ─────────────────────────────────────────────────────────────────
CHROMA_PATH  = "vectordb/chroma"
COLLECTION   = "saksham_knowledge"
EMB_MODEL    = "intfloat/multilingual-e5-base"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
EMB_VERSION  = "multilingual-e5-base-v1"

# ── Load once at startup ───────────────────────────────────────────────────────
# Models are pre-loaded by intelligence_api.py to avoid Python 3.14 crash.
# These are set to None here and injected before the router is used.
_embedder = None
_reranker = None
_chroma   = None
_col      = None


# ── Request schema ─────────────────────────────────────────────────────────────
class RetrieveRequest(BaseModel):
    query: str
    top_k: int = 5


# ── Endpoint ───────────────────────────────────────────────────────────────────
@router.post("/retrieve")
def retrieve(req: RetrieveRequest):
    # Step 0 — cache lookup (exact query + top_k)
    cache_key = (req.query, req.top_k)
    cached = _CACHE.get(cache_key)
    if cached is not None:
        _CACHE.move_to_end(cache_key)
        return {
            "chunks":            cached,
            "retrieval_version": EMB_VERSION,
            "retrieved_at":      datetime.now(timezone.utc).isoformat(),
            "cached":            True,
        }

    # Step 1 — embed
    query_vec = _embedder.encode(
        "query: " + req.query,
        normalize_embeddings=True
    ).tolist()

    # Step 2 — broad retrieval. Fetch a deeper candidate pool than we return so
    # the cross-encoder can rerank relevant chunks it would otherwise never see;
    # reranking ~50 pairs over a 290-chunk corpus is cheap.
    fetch_n = min(50, _col.count())
    raw = _col.query(
        query_embeddings=[query_vec],
        n_results=fetch_n,
        include=["documents", "metadatas", "distances"]
    )

    docs  = (raw.get("documents") or [[]])[0]
    metas = (raw.get("metadatas") or [[]])[0]
    dists = (raw.get("distances") or [[]])[0]

    if not docs:
        _cache_put(cache_key, [])
        return {
            "chunks": [],
            "retrieval_version": EMB_VERSION,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        }

    # Step 3 — rerank
    pairs         = [(req.query, doc) for doc in docs]
    rerank_scores = list(_reranker.predict(pairs))

    candidates = sorted(
        zip(rerank_scores, docs, metas, dists),
        key=lambda x: float(x[0]),
        reverse=True
    )

    # Step 4 — build response. Dedup near-identical chunks (the corpus has
    # some repeated/overlapping passages across sources) so the top_k slots
    # actually fed to the LLM aren't wasted on redundant text — walk the
    # ranked list and keep the first (highest-scoring) copy of each.
    chunks = []
    seen_text = set()
    for rerank_score, doc, meta, distance in candidates:
        norm = " ".join(doc.split()).lower()[:300]
        if norm in seen_text:
            continue
        seen_text.add(norm)
        source = meta.get("source", "Saksham")
        chunk = {
            "chunk_id":     meta.get("chunk_id", ""),
            "text":         doc,
            "source":       source,
            "confidence":   meta.get("confidence", "medium"),
            "theme":        meta.get("theme", ""),
            "geography":    meta.get("geography", ""),
            "language":     meta.get("language", "en"),
            "vec_score":    round(1 - distance, 3),
            "rerank_score": round(float(rerank_score), 4),
        }
        status = _data_status(source)
        if status:
            chunk["data_status"] = status
        chunks.append(chunk)
        if len(chunks) >= req.top_k:
            break

    _cache_put(cache_key, chunks)
    return {
        "chunks":            chunks,
        "retrieval_version": EMB_VERSION,
        "retrieved_at":      datetime.now(timezone.utc).isoformat(),
    }


def _cache_put(key: "tuple[str, int]", chunks: list[dict]) -> None:
    _CACHE[key] = chunks
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)


# ── Tool definition for the LLM (wired in by Gateway — Step 5) ────────────────
RETRIEVE_TOOL = {
    "type": "function",
    "function": {
        "name": "search_knowledge_bank",
        "description": (
            "Search Saksham's verified H-West knowledge base. "
            "Call this before answering ANY question about schemes, "
            "courses, employers, territory data, or eligibility. "
            "Always cite the 'source' field in your answer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The user's question, in their language."
                },
                "top_k": {
                    "type": "integer",
                    "default": 5,
                    "description": "Number of chunks to return (default 5)."
                },
            },
            "required": ["query"],
        },
    },
}