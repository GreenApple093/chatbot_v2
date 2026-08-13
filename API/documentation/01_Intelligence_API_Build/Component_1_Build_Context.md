# Saksham Intelligence API — Component 1
## Build Context & Documentation
### Session: 19–20 June 2026 · H/West Ward, Mumbai Suburban

---

## 1. What Component 1 Is

Component 1 is the **Intelligence API** — a private FastAPI service running on port 8001 that holds all verified H-West knowledge and hands it to the Gateway (Component 2) on request. It is the differentiator: any LLM can chat, but only Saksham can answer "what's actually happening in Khar West" from verified ground data.

The Gateway calls it. It never calls anything else. It exposes exactly three endpoints:

| Endpoint | Method | Purpose |
|---|---|---|
| `/retrieve` | POST | Semantic search over 251 knowledge chunks with reranker |
| `/schemes` | GET | Filtered lookup over 40 government schemes |
| `/territory/{code}` | GET | Profile lookup for any of 108 H-West territories |
| `/health` | GET | Liveness check |

---

## 2. Source Files That Were Converted

Four deliverable files were converted in Step 1 into machine-readable formats:

| Source File | Output | Records |
|---|---|---|
| `Internal_Knowledge_Chunk_Themes.xlsx` (7 sheets) + `External_Knowledge_Chunk_Themes.xlsx` (8 sheets) | `knowledge/knowledge_base.jsonl` | 251 chunks |
| `saksham_scheme_mapping_logic.xlsx` (sheet: Scheme Mapping) | `data/schemes.parquet` | 40 schemes |
| `H_West_Territory_Profiles.docx` (541 tables, 108 territories) | `data/territory_profiles.parquet` | 108 territories |
| `Saksham_AI_Constitution_Guardrails.docx` | `gateway/config/constitution_v1.md` | Manual copy |

### Key column names (verified from actual files)

**Knowledge chunks** (`knowledge_base.jsonl`):
```
unique_id → chunk_id
chunk_name
knowledge → text
geography
knowledge_type → theme
language (→ 2-letter ISO: en/hi/mr)
confidence
source_citation → source
last_updated
```

**Schemes** (`schemes.parquet`) — normalised snake_case column names:
```
scheme_id, need_category, scheme___platform, level,
recommended_when_generic, use_case_in_saksham, eligibility_brief,
what_the_scheme_provides, primary_beneficiaries, key_benefits,
official___source_link, scheme_type, administering_authority,
min_age, max_age, annual_family_income_cap_rs,
mh_domicile_required, target_categories, key_verified_figures,
verification_citation, scheme_status, last_verified, review_cadence
```
Note: `annual_family_income_cap_rs` is stored as **string** (mixed numeric + text values like "Scheme-specific (Rs 1,00,000–2,50,000 typical)").

**Territory profiles** (`territory_profiles.parquet`):
```
territory_id (T1–T108), locality, data_quality_tier,
sub_ward_section, pop_2023, households_modelled, area_ha,
settlement_type, coordinates, sub_ward,
entry_point, best_timing, access_notes,
n_surveyed, data_quality, median_age, gender_m_f,
skilling_yes, long_term_resident,
emp_salaried, emp_self_employed, emp_unemployed,
emp_daily_wage, emp_student, emp_homemaker, emp_wfh_only,
edu_postgrad, edu_grad_ug,
age_18_24, age_25_29, age_30_34, age_35_39, age_40_49,
top_sectors, travel_le15min, travel_15_30min, travel_wfh_only
```
Note: `top_sectors` field is **blank for most territories** — this is a known data gap from the docx parsing (the paragraph was structured differently for some territories). Does not affect API function.

---

## 3. Technology Stack

| Component | Technology | Notes |
|---|---|---|
| API framework | FastAPI 0.138 | Port 8001 |
| Server | Uvicorn 0.49 | |
| Vector DB | ChromaDB 1.5.9 (persistent) | Replaces Qdrant (Docker not available) |
| Embedding model | `intfloat/multilingual-e5-base` | 768-dim, handles EN/HI/MR, cached locally |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` | 90.9 MB, cached locally |
| Data layer | pandas 3.0.3 + pyarrow 24.0 | Parquet reads |
| Python | **3.11.9** (.venv311) | See critical note below |

---

## 4. Critical Environment Note

**Python version: must use 3.11.9, not 3.14.**

The project was initially built with Python 3.14 (`.venv`). PyTorch 2.12 on Python 3.14 + Windows causes a silent segfault when `SentenceTransformer` is loaded inside any `.py` script file. It works only via the `-c` inline flag.

**Resolution:** Python 3.11.9 was installed alongside 3.14. A new venv `.venv311` was created with `py -3.11 -m venv .venv311`. All packages were reinstalled. The crash does not occur on 3.11.

**Always use `.venv311` to run anything in this project:**
```powershell
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python intelligence_api.py
```

The old `.venv` (Python 3.14) has been deleted.

---

## 5. File Structure (Runtime)

```
saksham/
├── intelligence_api.py          ← main entry point, start the server with this
├── endpoints/
│   ├── __init__.py              ← empty package marker
│   ├── retrieve.py              ← /retrieve endpoint + RETRIEVE_TOOL definition
│   └── lookups.py               ← /schemes + /territory endpoints + tool definitions
├── data/
│   ├── schemes.parquet          ← 40 government schemes
│   └── territory_profiles.parquet ← 108 H-West territories
├── knowledge/
│   └── knowledge_base.jsonl     ← 251 knowledge chunks (internal + external)
├── vectordb/
│   └── chroma/                  ← ChromaDB persistent index (251 chunks embedded)
├── gateway/
│   └── config/
│       └── constitution_v1.md   ← AI governance rules, guardrails, fallback language
└── .venv311/                    ← Python 3.11.9 virtual environment
```

---

## 6. How to Start the API

```powershell
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python intelligence_api.py
```

Expected startup output:
```
[startup] Pre-loading embedding model...
[startup] Pre-loading reranker model...
[startup] Models ready.
[startup] ChromaDB ready — 251 chunks.
[lookups] Loading schemes...
[lookups] Loading territory profiles...
[lookups] Ready — 40 schemes, 108 territories.
INFO:     Uvicorn running on http://0.0.0.0:8001
```

Startup time: ~10–15 seconds (models load from local cache).

---

## 7. Endpoint Reference

### GET /health
```json
{"status":"ok","component":"intelligence-api","version":"0.1-slice"}
```

### POST /retrieve
Request:
```json
{"query": "beauty wellness courses Santacruz West", "top_k": 3}
```
Response fields per chunk:
```
chunk_id, text, source, confidence, theme, geography,
language, vec_score, rerank_score
```
How it works:
1. Embeds query with `multilingual-e5-base` (prefix: `"query: "`)
2. Fetches top 20 candidates from ChromaDB (cosine similarity)
3. Reranks with `ms-marco-MiniLM-L-6-v2` cross-encoder
4. Returns top `top_k` by rerank score

Note: rerank scores are negative logits (normal for this model). Higher = more relevant. Typical vec scores: 0.78–0.83.

### GET /schemes
Query params (all optional): `sector`, `need_category`, `level`, `status` (default: Active)
```
curl "http://localhost:8001/schemes?need_category=Entrepreneurship"
curl "http://localhost:8001/schemes?level=National"
curl "http://localhost:8001/schemes?sector=MUDRA"
```
Returns: `schemes[]`, `count`, `data_version`

NaN handling: all float NaN/Inf values are converted to `null` via a `safe()` function before JSON serialisation. This was a required fix — pandas 3.0 parquet reads produce numpy floats that Python's json module rejects.

### GET /territory/{code}
```
curl "http://localhost:8001/territory/T1"
curl "http://localhost:8001/territory/T45"
curl "http://localhost:8001/territory/T108"
```
Privacy rule: territories with `n_surveyed < 30` return a masked response instead of profile data (17 territories affected — all Low-tier).

---

## 8. LLM Tool Definitions (for Component 2)

Three tool definitions are exported from the endpoint files for use by the Gateway:

**From `endpoints/retrieve.py`:**
```python
RETRIEVE_TOOL   # function: search_knowledge_bank
```

**From `endpoints/lookups.py`:**
```python
LOOKUP_SCHEMES_TOOL   # function: lookup_schemes
GET_TERRITORY_TOOL    # function: get_territory
```

Import them in the Gateway like this:
```python
from endpoints.retrieve import RETRIEVE_TOOL
from endpoints.lookups  import LOOKUP_SCHEMES_TOOL, GET_TERRITORY_TOOL

tools = [RETRIEVE_TOOL, LOOKUP_SCHEMES_TOOL, GET_TERRITORY_TOOL]
```

---

## 9. Constitution Summary (gateway/config/constitution_v1.md)

The constitution governs the AI assistant's behaviour. Key rules for Component 2 to enforce:

**Three mandatory lines on every factual response:**
1. Always cite the source
2. Never name an individual
3. Say "(estimate)" for any modelled or imputed figure

**Ten absolute prohibitions (P1–P10):**
- P1: No PII output
- P2: No final decisions
- P3: No PII collection in chat
- P4: No discrimination
- P5: No fabrication
- P6: No self-disclosure of internals
- P7: No individual profiling (mosaic rule)
- P8: No impersonation
- P9: No payments or agent endorsement
- P10: No out-of-domain advice

**HITL flag** (required on every recommendation):
> "This is a recommendation only. No enrolment, placement or scheme application will happen based only on this answer. Final action requires review and sign-off by an authorised Saksham counsellor or ward officer."

**Scope:** Maharashtra state schemes + all national central government schemes. State-specific schemes of other states → redirect to skillindiadigital.gov.in.

---

## 10. Known Issues & Deferred Items

| Issue | Status | Notes |
|---|---|---|
| `top_sectors` blank for most territories | Known data gap | Docx paragraph structure varied; does not block any endpoint |
| ChromaDB instead of Qdrant | Intentional substitution | Docker/WSL not available on this machine; ChromaDB is functionally equivalent |
| Reranker scores are negative | Expected behaviour | `ms-marco-MiniLM-L-6-v2` outputs raw logits; sorting by descending score is correct |
| HF_TOKEN warning on startup | Cosmetic | Model is cached locally; warning is harmless |
| `top_sectors` not populated | Deferred | Can be fixed by re-running step1_convert_all.py with improved paragraph parser |

**Deferred to hardening pass (from build plan):**
- ML retention/support models → `/predict` endpoint
- Imputation + `is_imputed` flag → `/impute` endpoint
- 3 relationship graphs → `/graph` endpoint
- DIGIPIN + map layer → UI integration
- Hybrid BM25 + reranker → `/retrieve` upgrade

---

## 11. Step-by-Step Build Log Summary

| Step | Action | Result |
|---|---|---|
| Step 0 | Create folders, venv (Python 3.14), install packages | ✅ All 9 packages installed |
| Step 1a | Convert knowledge xlsx → jsonl | ✅ 251 chunks |
| Step 1b | Convert schemes xlsx → parquet | ✅ 40 schemes (fixed: income cap column cast to string) |
| Step 1c | Convert territory docx → parquet | ✅ 108 territories (parsed 541 tables via XML walk) |
| Step 1d | Constitution docx → constitution_v1.md | ✅ Placed in gateway/config/ |
| Step 2 | Index knowledge base into ChromaDB | ✅ 251 chunks, scores 0.79–0.83 (redone with .venv311) |
| Step 3 | Build /retrieve endpoint with reranker | ✅ Working (required device="cpu" + run_test.py rename fix) |
| Step 4 | Build /schemes and /territory endpoints | ✅ All 6 tests passed |
| Step 5 | Wire into intelligence_api.py, start uvicorn | ✅ All 4 endpoints 200 OK (required Python 3.11 venv + NaN fix for /schemes) |

---

## 12. What Component 2 Needs From Component 1

Component 2 (Enterprise LLM Gateway) must:

1. **Call Component 1 at `http://localhost:8001`** — the Intelligence API must be running before the Gateway starts.

2. **Import the three tool definitions** from `endpoints/retrieve.py` and `endpoints/lookups.py`.

3. **Load `gateway/config/constitution_v1.md`** as the system prompt for the LLM.

4. **Never let the LLM answer from memory** — every factual response must go through `/retrieve` first.

5. **Stamp every response** with source, confidence (HIGH/MEDIUM/LOW), and the HITL flag on recommendations.

6. **Run on port 8000** (Gateway) while Component 1 runs on port 8001 (Intelligence API).

---

*Document prepared: 20 June 2026*
*Build session duration: ~6 hours*
*Machine: DESKTOP-RQJVMU7, Windows 10, Python 3.11.9*
*Prepared by: Sapio Analytica Pvt. Ltd. for H/West Ward DSDEEGC, Mumbai Suburban*
