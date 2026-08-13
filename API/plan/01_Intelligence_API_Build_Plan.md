# Component 1 — Saksham Intelligence API
### Build Plan (6-Hour Slice) · The Part No Other LLM Has

> **What this is:** The build steps for the **Intelligence API** — the service that holds your private H-West knowledge and hands it to the Gateway on request. This is *the* differentiator: any LLM can chat, but only Saksham can answer "what's actually happening in Khar West" from verified ground data.
>
> **Where it sits:** Component 1 in the master plan. The Gateway calls it; it never calls anything else. Build it **first** — the Gateway and chatbot above it need it ready.
>
> **Scope for today:** three endpoints — `/retrieve` (knowledge), `/schemes`, `/territory`. ML models, imputation, and graphs are deferred to the hardening pass.

---

## Step 0 — Folders and Tools (10 min)

**What you're doing:** one predictable home so every later path is stable.

```bash
mkdir -p saksham/{data,knowledge,vectordb,gateway/config}
cd saksham
python3 -m venv .venv && source .venv/bin/activate

pip install fastapi uvicorn qdrant-client sentence-transformers \
            pandas pyarrow openpyxl python-docx pyyaml rank-bm25
```

`openpyxl` and `python-docx` are the new additions — you need them to read the Excel/Word deliverables.

---

## Step 1 — Convert the Four Deliverables (30 min) ⚠️ DO NOT SKIP

**What you're doing:** turning the "Done" deliverables from Excel/Word into the machine formats the system reads. The roadmap marks these Done, but they're in the wrong format — this is the real first task.

**Why this matters:** the gateway and RAG read fixed file paths in fixed formats. A scheme map still in `.xlsx` or a constitution still in `.docx` breaks everything downstream at runtime.

**1a. Knowledge chunks → `knowledge_base.jsonl`** (from `Internal_/External_Knowledge_Chunk_Themes.xlsx`):

```python
# convert_knowledge.py
import pandas as pd, json, datetime
frames = []
for f in ["Internal_Knowledge_Chunk_Themes.xlsx", "External_Knowledge_Chunk_Themes.xlsx"]:
    df = pd.read_excel(f)
    frames.append(df)
df = pd.concat(frames, ignore_index=True)

# Map your actual column names here after you open the file once and look.
COLS = {"text": "Chunk Text", "source": "Source", "theme": "Theme",
        "language": "Language", "confidence": "Confidence", "url": "Source URL"}

with open("knowledge/knowledge_base.jsonl", "w", encoding="utf-8") as out:
    for i, r in df.iterrows():
        rec = {
            "chunk_id": f"CHUNK-{i:04d}",
            "text": str(r[COLS["text"]]),
            "source": str(r.get(COLS["source"], "Saksham")),
            "source_url": str(r.get(COLS["url"], "")),
            "confidence": str(r.get(COLS["confidence"], "medium")).lower(),
            "language": str(r.get(COLS["language"], "en")).lower()[:2],
            "theme": str(r.get(COLS["theme"], "general")),
            "last_updated": datetime.date.today().isoformat(),
        }
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
print("✓ wrote knowledge/knowledge_base.jsonl")
```

> Open the Excel file once first and fix `COLS` to match the real headers. This is the only fiddly part.

**1b. Scheme map → `schemes.parquet`** (from `saksham_scheme_mapping_logic.xlsx`):

```python
# convert_schemes.py
import pandas as pd, datetime
df = pd.read_excel("saksham_scheme_mapping_logic.xlsx")
df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
if "scheme_id" not in df.columns:
    df["scheme_id"] = [f"SCH-{i:03d}" for i in range(len(df))]
df["last_verified"] = datetime.date.today().isoformat()
df.to_parquet("data/schemes.parquet", index=False)
print("✓ wrote data/schemes.parquet —", list(df.columns))
```

**1c. Territory profiles → `territory_profiles.parquet`** (from `H West Territory Profiles.docx`):

```python
# convert_territory.py — docx tables → parquet. If the docx is prose not tables,
# copy the per-territory rows into a quick CSV by hand instead; it's faster.
import pandas as pd
from docx import Document
doc = Document("H West Territory Profiles.docx")
rows = []
for t in doc.tables:
    headers = [c.text.strip() for c in t.rows[0].cells]
    for r in t.rows[1:]:
        rows.append({headers[i]: c.text.strip() for i, c in enumerate(r.cells)})
df = pd.DataFrame(rows)
df.columns = [c.lower().replace(" ", "_") for c in df.columns]
df.to_parquet("data/territory_profiles.parquet", index=False)
print("✓ wrote data/territory_profiles.parquet —", len(df), "territories")
```

**1d. Constitution → `constitution_v1.md`** (from `Saksham AI Constitution Guardrails.docx`):
Open the docx, copy the system-prompt text into `gateway/config/constitution_v1.md`. Make sure these three lines are explicit (they're your governance promises): always cite the source; never name an individual; say "estimate" when a value is imputed.

**Check Step 1:**

```python
import pandas as pd, pathlib, json
assert pathlib.Path("knowledge/knowledge_base.jsonl").exists()
print("chunks:", sum(1 for _ in open("knowledge/knowledge_base.jsonl")))
print("schemes:", len(pd.read_parquet("data/schemes.parquet")))
print("territories:", len(pd.read_parquet("data/territory_profiles.parquet")))
print("constitution:", pathlib.Path("gateway/config/constitution_v1.md").exists())
```

All four must print real numbers / `True` before moving on.

---

## Step 2 — Start Qdrant and Load the Knowledge Base (25 min)

**What you're doing:** starting the vector database and indexing every knowledge chunk so it can be searched by meaning in milliseconds.

**Why Qdrant:** one Docker command gives a real service with metadata filtering (you'll filter by language/theme later). If you can't run Docker, swap to `pip install chromadb` and use an in-process Chroma collection — same idea, no container.

```bash
docker run -d -p 6333:6333 -v $(pwd)/vectordb:/qdrant/storage qdrant/qdrant:latest
```

```python
# load_qdrant.py
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from sentence_transformers import SentenceTransformer
import json

EMB = "intfloat/multilingual-e5-base"          # handles Marathi/Hindi/English
EMB_VERSION = "multilingual-e5-base-v1"          # stamp into every response for audit
model = SentenceTransformer(EMB)
client = QdrantClient("localhost", port=6333)

client.recreate_collection("saksham_knowledge",
    vectors_config=VectorParams(size=768, distance=Distance.COSINE))

points = []
for i, line in enumerate(open("knowledge/knowledge_base.jsonl", encoding="utf-8")):
    c = json.loads(line)
    vec = model.encode("passage: " + c["text"]).tolist()   # e5 needs the prefix
    points.append(PointStruct(id=i, vector=vec, payload={**c, "embedding_model_version": EMB_VERSION}))
client.upsert("saksham_knowledge", points=points)
print(f"✓ indexed {len(points)} chunks")
```

**Check:**

```python
hits = client.search("saksham_knowledge",
    query_vector=model.encode("query: skill courses in Santacruz West").tolist(), limit=3)
for h in hits: print(round(h.score, 3), h.payload["source"], "—", h.payload["text"][:60])
# expect 3 relevant chunks, top score above ~0.8
```

---

## Step 3 — Build `/retrieve` (20 min)

**What you're doing:** the core search endpoint. Given a question, return the top chunks with their sources, so the LLM can answer *with citations* instead of guessing.

```python
# endpoints/retrieve.py
from fastapi import APIRouter
from pydantic import BaseModel
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer
from datetime import datetime

router = APIRouter()
EMB_VERSION = "multilingual-e5-base-v1"
model = SentenceTransformer("intfloat/multilingual-e5-base")
client = QdrantClient("localhost", port=6333)

class Q(BaseModel):
    query: str
    top_k: int = 5

@router.post("/retrieve")
def retrieve(q: Q):
    vec = model.encode("query: " + q.query).tolist()
    hits = client.search("saksham_knowledge", query_vector=vec, limit=q.top_k, with_payload=True)
    return {
        "chunks": [{
            "chunk_id": h.payload["chunk_id"], "text": h.payload["text"],
            "source": h.payload["source"], "source_url": h.payload.get("source_url", ""),
            "confidence": h.payload.get("confidence", "medium"), "score": round(float(h.score), 3),
        } for h in hits],
        "retrieval_version": EMB_VERSION,
        "retrieved_at": datetime.utcnow().isoformat(),
    }

# Tool definition the LLM calls (used by file 02 / the gateway)
RETRIEVE_TOOL = {
  "type": "function",
  "function": {
    "name": "search_knowledge_bank",
    "description": "Search Saksham's verified H-West knowledge base. Call before answering any "
                   "question about schemes, courses, employers, or territory. Always cite 'source'.",
    "parameters": {"type": "object",
      "properties": {"query": {"type": "string"}, "top_k": {"type": "integer", "default": 5}},
      "required": ["query"]}}
}
```

**(Optional, if you have the extra hour) reranker:** retrieve `top_k=20`, then `pip install` a cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`), score `(query, chunk)` pairs, keep the best 4. Measurably sharper; skip for the base slice.

---

## Step 4 — Build `/schemes` and `/territory` (25 min)

**What you're doing:** two simple lookup endpoints over the parquet files from Step 1. No ML — just filtered reads. Together with `/retrieve` these are everything the chatbot can look up today.

```python
# endpoints/lookups.py
from fastapi import APIRouter
import pandas as pd

router = APIRouter()
SCHEMES = pd.read_parquet("data/schemes.parquet")
TERR = pd.read_parquet("data/territory_profiles.parquet")
POP_THRESHOLD = 50      # roadmap 4A rule: mask tiny territories (DPDP re-identification guard)

@router.get("/schemes")
def schemes(sector: str = None, income_level: str = None):
    df = SCHEMES.copy()
    for col, val in [("sector", sector), ("income_eligibility", income_level)]:
        if val and col in df.columns:
            df = df[df[col].astype(str).str.contains(val, case=False, na=False)]
    return {"schemes": df.to_dict(orient="records"), "data_version": "schemes-2026-06"}

@router.get("/territory/{code}")
def territory(code: str):
    col = "territory_code" if "territory_code" in TERR.columns else TERR.columns[0]
    row = TERR[TERR[col].astype(str).str.lower() == code.lower()]
    if row.empty:
        return {"error": "Territory not found"}
    d = row.iloc[0].to_dict()
    pop = pd.to_numeric(d.get("population_est", 0), errors="coerce") or 0
    if pop and pop < POP_THRESHOLD:
        return {"territory_code": code, "data": "Insufficient sample — masked for privacy."}
    return {"territory_code": code, "profile": d}
```

Define matching tool stubs (`lookup_schemes`, `get_territory`) the same way as `RETRIEVE_TOOL` so the LLM can call them — file 02 wires these into the model call.

---

## Step 5 — Run the Intelligence API (10 min)

**What you're doing:** combine the three endpoints into one small FastAPI app on port 8001. (The Gateway runs separately on 8000 and calls this.)

```python
# intelligence_api.py
from fastapi import FastAPI
from endpoints.retrieve import router as r
from endpoints.lookups import router as l
app = FastAPI(title="Saksham Intelligence API", version="0.1-slice")
app.include_router(r); app.include_router(l)
```

```bash
uvicorn intelligence_api:app --host 0.0.0.0 --port 8001
```

**Check — the whole component, end to end:**

```bash
curl -s -X POST localhost:8001/retrieve -H "Content-Type: application/json" \
     -d '{"query":"beauty wellness courses Santacruz West"}' | head -c 400
curl -s "localhost:8001/schemes?sector=Beauty"
curl -s "localhost:8001/territory/KW-N"
```

Each should return real H-West data. **When all three do, Component 1 is done** — move to file 02 (Enterprise LLM), then the trimmed Gateway, then the UI.

---

## What's Deferred (and where it comes back)

| Deferred | Roadmap | Comes back as |
|---|---|---|
| ML retention/support models | 2C | MLflow `/predict` in hardening pass |
| Imputation + `is_imputed` | 2D | `/impute` + the "estimate" disclosure rule |
| 3 relationship graphs | 3C | `/graph` traversal for joined-up answers |
| DIGIPIN + map layer | 4B | wire existing `Territory_Map.html` into the UI |
| Hybrid BM25 + reranker | 6A | upgrade `/retrieve` (stub already structured for it) |

Nothing here is wasted — `/retrieve`, `/schemes`, `/territory` stay exactly as built; the rest are added beside them.

---

### Three rules for this component
1. **Conversions first** (Step 1) — it's the real bottleneck, not the code.
2. **Stamp versions** — `retrieval_version` and `data_version` on every response, so any answer is traceable to one exact file (roadmap 1A requirement).
3. **Mask small territories** — the `< 50` rule is a DPDP guard, not optional.
