"""
Step 2 — Load Knowledge Base into ChromaDB (no Docker required)
Run from inside saksham/ with .venv active:
    python step2_load_chromadb.py
"""

import json
import chromadb
from sentence_transformers import SentenceTransformer

JSONL_PATH   = "knowledge/knowledge_base.jsonl"
CHROMA_PATH  = "vectordb/chroma"          # persisted to disk here
COLLECTION   = "saksham_knowledge"
EMB_MODEL    = "intfloat/multilingual-e5-base"
EMB_VERSION  = "multilingual-e5-base-v1"

print("=" * 60)
print("  Step 2 — Loading knowledge base into ChromaDB")
print("=" * 60)

# ── Load the embedding model (downloads ~280 MB on first run) ──
print("\n[1/4] Loading embedding model (first run downloads ~280 MB)...")
model = SentenceTransformer(EMB_MODEL)
print("      Model ready.")

# ── Read all chunks from JSONL ──────────────────────────────────
print("\n[2/4] Reading knowledge_base.jsonl...")
chunks = []
with open(JSONL_PATH, encoding="utf-8") as f:
    for line in f:
        chunks.append(json.loads(line.strip()))
print(f"      {len(chunks)} chunks loaded.")

# ── Set up ChromaDB (persistent, saved to vectordb/chroma/) ────
print("\n[3/4] Setting up ChromaDB collection...")
client = chromadb.PersistentClient(path=CHROMA_PATH)

# Delete existing collection if re-running (clean slate)
try:
    client.delete_collection(COLLECTION)
    print("      Cleared existing collection.")
except Exception:
    pass

collection = client.create_collection(
    name=COLLECTION,
    metadata={"hnsw:space": "cosine"}
)

# ── Embed and index in batches of 50 ───────────────────────────
print("\n[4/4] Embedding and indexing chunks (this takes a few minutes)...")
BATCH = 50
for start in range(0, len(chunks), BATCH):
    batch = chunks[start : start + BATCH]
    texts = ["passage: " + c["text"] for c in batch]

    vectors = model.encode(texts, show_progress_bar=False).tolist()

    collection.add(
        ids        = [c["chunk_id"] for c in batch],
        embeddings = vectors,
        documents  = [c["text"] for c in batch],
        metadatas  = [{
            "chunk_id":    c["chunk_id"],
            "source":      c["source"],
            "theme":       c["theme"],
            "confidence":  c["confidence"],
            "language":    c["language"],
            "geography":   c.get("geography", ""),
            "source_type": c.get("source_type", ""),
            "embedding_model_version": EMB_VERSION,
        } for c in batch],
    )
    print(f"      Indexed {min(start + BATCH, len(chunks))} / {len(chunks)}")

print(f"\n✓ Indexed {collection.count()} chunks into ChromaDB")
print(f"  Saved to: {CHROMA_PATH}")

# ── Quick search test ───────────────────────────────────────────
print("\n── Search test ──────────────────────────────────────────────")
test_query = "skill courses in Santacruz West"
q_vec = model.encode("query: " + test_query).tolist()

results = collection.query(
    query_embeddings = [q_vec],
    n_results        = 3,
    include          = ["documents", "metadatas", "distances"]
)

print(f"Query: '{test_query}'")
for i, (doc, meta, dist) in enumerate(zip(
    results["documents"][0],
    results["metadatas"][0],
    results["distances"][0]
)):
    score = round(1 - dist, 3)   # cosine: distance → similarity
    print(f"\n  Result {i+1}  (score {score})")
    print(f"  Source : {meta['source']}")
    print(f"  Theme  : {meta['theme']}")
    print(f"  Text   : {doc[:120]}...")

print("\n✅ Step 2 complete. ChromaDB is ready for Step 3.")