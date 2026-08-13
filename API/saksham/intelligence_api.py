from dotenv import load_dotenv
load_dotenv()
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

print("[startup] Pre-loading embedding model...")
from sentence_transformers import SentenceTransformer, CrossEncoder
_embedder = SentenceTransformer("intfloat/multilingual-e5-base", device="cpu")

print("[startup] Pre-loading reranker model...")
_reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", max_length=512, device="cpu")

print("[startup] Models ready.")

import endpoints.retrieve as _ret
_ret._embedder = _embedder
_ret._reranker = _reranker

import chromadb as _cdb
_ret._chroma = _cdb.PersistentClient(path="vectordb/chroma")
_ret._col    = _ret._chroma.get_collection("saksham_knowledge")
print(f"[startup] ChromaDB ready — {_ret._col.count()} chunks.")

from fastapi import FastAPI
from endpoints.retrieve import router as retrieve_router
from endpoints.lookups      import router as lookups_router
from endpoints.db_analytics import router as db_router

app = FastAPI(title="Saksham Intelligence API", version="0.1-slice")
app.include_router(retrieve_router)
app.include_router(lookups_router)
app.include_router(db_router)

@app.get("/health")
def health():
    return {"status": "ok", "component": "intelligence-api", "version": "0.1-slice"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)