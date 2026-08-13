"""
Saksham Ontology Track - Step 3: Tier A snapshot chunk ingestion
=================================================================
Appends knowledge/tier_a_snapshot_chunks.jsonl (39 chunks from the Milestone
and Collector snapshot reports) into:
  1. knowledge/knowledge_base.jsonl   (append-only, idempotent by chunk_id)
  2. the existing ChromaDB collection (embedded with the SAME model the index
     was built with: intfloat/multilingual-e5-base, 'passage: ' prefix)

ALWAYS run --check first, verify the printed plan, then run --apply.

    cd C:\\Users\\RC\\Desktop\\API\\saksham
    .venv311\\Scripts\\Activate.ps1
    python ontology\\build\\ingest_tier_a.py --check
    python ontology\\build\\ingest_tier_a.py --apply

After --apply: RESTART intelligence_api.py (Python does not hot-reload), then
probe:  Invoke-RestMethod -Method Post -Uri http://localhost:8001/retrieve `
          -ContentType 'application/json' `
          -Body '{"query":"how many households has Saksham covered","top_k":3}'
Expect TIERA chunks (59,824 households) in the results.
"""

import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""       # match project CPU discipline
os.environ["TORCH_DEVICE"] = "cpu"

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KB_PATH = ROOT / "knowledge" / "knowledge_base.jsonl"
NEW_PATH = ROOT / "knowledge" / "tier_a_snapshot_chunks.jsonl"
CHROMA_DIR = ROOT / "vectordb" / "chroma"

# e5 convention: documents are embedded with 'passage: ', queries with
# 'query: ' (the /retrieve endpoint already uses 'query: '). If your original
# step-2 indexing script used no prefix, set PASSAGE_PREFIX = "" here before
# --apply so old and new vectors stay consistent.
PASSAGE_PREFIX = "passage: "
EMBED_MODEL = "intfloat/multilingual-e5-base"


def load_jsonl(path: Path) -> list[dict]:
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def get_collection():
    import chromadb
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    cols = client.list_collections()
    if not cols:
        raise SystemExit("No ChromaDB collections found under vectordb/chroma")
    # pick the main knowledge collection = the one with the most documents
    best = max(cols, key=lambda c: client.get_collection(c.name).count()
               if hasattr(c, "name") else 0)
    name = best.name if hasattr(best, "name") else str(best)
    col = client.get_collection(name)
    return client, col


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    new_chunks = load_jsonl(NEW_PATH)
    kb = load_jsonl(KB_PATH)
    kb_ids = {c.get("chunk_id") for c in kb}
    pending = [c for c in new_chunks if c["chunk_id"] not in kb_ids]

    client, col = get_collection()
    n_before = col.count()
    existing_ids = set()
    try:
        peek = col.get(limit=1, include=["metadatas"])
        meta_keys = sorted((peek["metadatas"][0] or {}).keys()) if peek["metadatas"] else []
    except Exception:
        meta_keys = []
    try:
        all_ids = col.get(include=[])["ids"]
        existing_ids = set(all_ids)
    except Exception:
        pass
    pending_index = [c for c in new_chunks if c["chunk_id"] not in existing_ids]

    print(f"knowledge_base.jsonl : {len(kb)} chunks | new file: {len(new_chunks)} "
          f"| pending append: {len(pending)}")
    print(f"ChromaDB collection  : '{col.name}' | count: {n_before} "
          f"| pending index: {len(pending_index)}")
    print(f"existing metadata keys: {meta_keys or '(none detected)'}")
    print(f"embedding: {EMBED_MODEL} with prefix '{PASSAGE_PREFIX}'")

    if args.check:
        print("\n--check complete. If the collection name, counts and metadata "
              "keys look right, rerun with --apply.")
        return

    # ---- APPLY ---------------------------------------------------------
    if pending:
        with open(KB_PATH, "a", encoding="utf-8") as f:
            for c in pending:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")
        print(f"[jsonl] appended {len(pending)} chunks "
              f"-> {len(kb) + len(pending)} total")
    else:
        print("[jsonl] nothing to append (idempotent)")

    if pending_index:
        from sentence_transformers import SentenceTransformer
        print("[embed] loading model (CPU)...")
        model = SentenceTransformer(EMBED_MODEL, device="cpu")
        texts = [PASSAGE_PREFIX + c["text"] for c in pending_index]
        emb = model.encode(texts, normalize_embeddings=True,
                           show_progress_bar=True).tolist()

        def meta_for(c):
            base = {
                "chunk_name": c.get("chunk_name", ""),
                "theme": c.get("theme", ""),
                "geography": c.get("geography", ""),
                "language": c.get("language", "en"),
                "confidence": c.get("confidence", "high"),
                "source": c.get("source", ""),
                "last_updated": c.get("last_updated", ""),
                "tier": c.get("tier", "A"),
                "as_of": c.get("as_of", ""),
            }
            if meta_keys:  # mirror only keys the existing index actually uses
                mirrored = {k: str(base.get(k, c.get(k, ""))) for k in meta_keys}
                # keep tier/as_of even if the old index lacked them
                mirrored.setdefault("tier", base["tier"])
                mirrored.setdefault("as_of", base["as_of"])
                return mirrored
            return {k: str(v) for k, v in base.items()}

        col.add(
            ids=[c["chunk_id"] for c in pending_index],
            documents=[c["text"] for c in pending_index],
            metadatas=[meta_for(c) for c in pending_index],
            embeddings=emb,
        )
        print(f"[chroma] indexed {len(pending_index)} chunks: "
              f"{n_before} -> {col.count()}")
    else:
        print("[chroma] nothing to index (idempotent)")

    print("\nDONE. Restart intelligence_api.py, then run the /retrieve probe "
          "from this file's docstring.")


if __name__ == "__main__":
    main()