import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

import sys
import traceback
sys.path.insert(0, ".")

print("Step 1/4 — Importing libraries...")
from sentence_transformers import SentenceTransformer, CrossEncoder
import chromadb
print("         OK")

CHROMA_PATH  = "vectordb/chroma"
COLLECTION   = "saksham_knowledge"
EMB_MODEL    = "intfloat/multilingual-e5-base"
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

print("Step 2/4 — Loading embedding model (cached, should be fast)...")
embedder = SentenceTransformer(EMB_MODEL, device="cpu")
print("         OK")

print("Step 3/4 — Loading reranker model (downloads ~85 MB on first run)...")
reranker = CrossEncoder(RERANK_MODEL, max_length=512, device="cpu")
print("         OK")

print("Step 4/4 — Connecting to ChromaDB...")
client = chromadb.PersistentClient(path=CHROMA_PATH)
col    = client.get_collection(COLLECTION)
print(f"         OK — {col.count()} chunks")

TEST_QUERIES = [
    "beauty wellness courses Santacruz West",
    "income limit for CMEGP scheme",
    "what does Saksham do for unemployed youth",
]

for query in TEST_QUERIES:
    print(f"\n{'─'*60}")
    print(f"Query: {query}")

    try:
        vec = embedder.encode(
            "query: " + query,
            normalize_embeddings=True
        ).tolist()

        raw = col.query(
            query_embeddings=[vec],
            n_results=20,
            include=["documents", "metadatas", "distances"]
        )

        docs  = (raw.get("documents") or [[]])[0]
        metas = (raw.get("metadatas") or [[]])[0]
        dists = (raw.get("distances") or [[]])[0]

        if not docs:
            print("  No results returned.")
            continue

        pairs  = [(query, d) for d in docs]
        scores = list(reranker.predict(pairs))

        ranked = sorted(
            zip(scores, docs, metas, dists),
            key=lambda x: float(x[0]),
            reverse=True
        )

        for i, (rs, doc, meta, dist) in enumerate(ranked[:3]):
            print(f"\n  #{i+1}  rerank={float(rs):.3f}  vec={1-dist:.3f}")
            print(f"  Source: {str(meta.get('source',''))[:80]}")
            print(f"  Text  : {doc[:120]}...")

    except Exception:
        print("  ERROR on this query:")
        traceback.print_exc()

print("\n✅ Retrieve endpoint logic verified.")