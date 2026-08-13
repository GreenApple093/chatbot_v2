import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

import chromadb
from sentence_transformers import SentenceTransformer, CrossEncoder

print("Loading embedder...")
embedder = SentenceTransformer("intfloat/multilingual-e5-base", device="cpu")
print("Loading reranker (downloads ~85 MB first time)...")
reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", max_length=512, device="cpu")
print("Connecting ChromaDB...")
col = chromadb.PersistentClient(path="vectordb/chroma").get_collection("saksham_knowledge")
print("Chunks:", col.count())

for query in ["beauty wellness courses Santacruz West", "income limit for CMEGP scheme"]:
    print("\n---", query)
    vec   = embedder.encode("query: " + query, normalize_embeddings=True).tolist()
    raw   = col.query(query_embeddings=[vec], n_results=20,
                      include=["documents", "metadatas", "distances"])
    docs  = (raw.get("documents") or [[]])[0]
    metas = (raw.get("metadatas") or [[]])[0]
    dists = (raw.get("distances") or [[]])[0]
    scores = list(reranker.predict([(query, d) for d in docs]))
    ranked = sorted(zip(scores, docs, metas, dists),
                    key=lambda x: float(x[0]), reverse=True)
    for i, (rs, doc, meta, dist) in enumerate(ranked[:2]):
        print(f"  #{i+1} rerank={float(rs):.3f}  vec={round(1-dist,3)}")
        print(f"  Source: {str(meta.get('source',''))[:70]}")
        print(f"  Text  : {doc[:100]}...")

print("\nDONE")