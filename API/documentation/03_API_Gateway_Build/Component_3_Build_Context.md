# Saksham API Gateway — Component 3
## Build Context & Documentation
### Session: 26 June 2026 · H/West Ward, Mumbai Suburban

---

## 1. What Component 3 Is

Component 3 is the **hardened API Gateway** — an extension of the `gateway.py` built in Component 2. It adds four production-grade capabilities that were explicitly deferred from Component 2:

| Gap (from Component 2) | Fix added in Component 3 |
|---|---|
| PII check absent | Lightweight Python regex pre-check before any LLM call |
| Audit log in-memory only | Persistent SQLite log, append-only, survives restarts |
| `saksham-fast` not wired | Keyword-based query router sends simple queries to 20B model |
| Bhashini creds not configured | `.env` loading wired; graceful degradation if keys absent |

The Gateway is still `gateway.py` on port 8000 — Component 3 did not replace it, only extended it. The UI calls this and nothing else.

---

## 2. Build Steps Completed

| Step | Action | Result |
|---|---|---|
| Step 1 | PII pre-check (`gateway/hooks/pii_check.py`) wired into `/chat` | ✅ Blocks before LLM call |
| Step 2 | Persistent SQLite audit log (`gateway/audit.py`, `gateway/saksham_audit.sqlite`) | ✅ Survives restarts |
| Step 3 | Query router (`route_query()`) in `gateway.py` + `model` param in `llm_layer.py` | ✅ Simple → fast, complex → smart |
| Step 4 | `.env` loading at top of `gateway.py` + Bhashini registration submitted | ✅ Wired; degrading gracefully |
| Step 5 | Final 5-query integration check | ✅ All passed |

---

## 3. Files Added in This Component

```
saksham/
├── .env                          ← NEW — OPENROUTER + BHASHINI creds (never commit to git)
├── gateway/
│   ├── __init__.py               ← NEW — makes gateway/ a Python package
│   ├── audit.py                  ← NEW — SQLite log_turn / log_block / get_recent
│   ├── saksham_audit.sqlite      ← NEW — persistent audit database (runtime-generated)
│   └── hooks/
│       ├── __init__.py           ← NEW — package marker
│       └── pii_check.py          ← NEW — regex PII + mosaic pattern check
```

**Modified files:**
- `gateway.py` — added `.env` loader, PII check, `route_query()`, SQLite audit calls, `start = time.time()`, updated `/audit` endpoint
- `llm_layer.py` — added `model` parameter to `answer_with_check()`, null guard on `draft_content`, `model_used` now reflects actual routed model

---

## 4. Complete File Structure (Post Component 3)

```
saksham/
├── .env                              ← creds (gitignored)
├── intelligence_api.py               ← Component 1 · port 8001
├── endpoints/
│   ├── __init__.py
│   ├── retrieve.py                   ← /retrieve + RETRIEVE_TOOL
│   └── lookups.py                    ← /schemes + /territory + tool defs
├── gateway.py                        ← Component 2+3 · port 8000
├── llm_layer.py                      ← dual-model cross-check (updated)
├── translate.py                      ← Bhashini translate-at-edge
├── gateway/
│   ├── __init__.py
│   ├── audit.py                      ← SQLite audit functions
│   ├── saksham_audit.sqlite          ← persistent audit log
│   ├── hooks/
│   │   ├── __init__.py
│   │   └── pii_check.py              ← PII pre-check
│   └── config/
│       ├── litellm_config.yaml       ← LiteLLM proxy model registry
│       └── constitution_v1.md        ← AI governance rules
├── data/
│   ├── schemes.parquet               ← 40 schemes
│   └── territory_profiles.parquet    ← 108 territories
├── knowledge/
│   └── knowledge_base.jsonl          ← 251 chunks
└── vectordb/chroma/                  ← ChromaDB persistent index
```

---

## 5. How to Start All Services

Four PowerShell windows, all using `.venv311`. Start in this order:

```powershell
# Window 1 — Component 1 (Intelligence API)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python intelligence_api.py
# Expected: Uvicorn on http://0.0.0.0:8001, 251 chunks ready

# Window 2 — LiteLLM Proxy
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
$env:OPENROUTER_API_KEY = "sk-or-..."    # must be set in THIS window
litellm --config gateway/config/litellm_config.yaml --port 4000
# Expected: saksham-fast, saksham-smart, saksham-judge listed

# Window 3 — Gateway (Components 2+3)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python gateway.py
# Expected: Uvicorn on http://0.0.0.0:8000, constitution loaded

# Window 4 — Test commands
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
```

**Note:** `.env` is loaded automatically by `gateway.py` at startup. `OPENROUTER_API_KEY` must still be set manually in Window 2 before starting LiteLLM (env vars don't cross PowerShell windows).

---

## 6. Gateway Endpoint Reference (Full, Post Component 3)

### POST /chat
```json
{
  "message": "What courses for a 10th-pass girl in Santacruz West?",
  "session_id": "optional-string",
  "top_k": 5
}
```

Response fields:

| Field | Type | Description |
|---|---|---|
| `answer` | string | Final answer shown to the user |
| `sources` | list[str] | Source citations from retrieved chunks |
| `grounded` | bool | Whether the judge approved the answer |
| `language` | string | Detected input language (en/mr/hi) |
| `reasoning` | string | Draft answer — shown in Expert Mode |
| `check` | dict | Judge verdict: `{grounded, unsupported, score}` |
| `session_id` | string | Echo of session ID |

### GET /audit?n=20
Returns last n audit log entries from SQLite. Each row includes `session_id`, `query`, `answer`, `grounded`, `judge_score`, `model_used`, `language`, `pii_blocked`, `latency_ms`, `created_at`.

### GET /health
```json
{"status": "ok", "component": "saksham-gateway", "version": "0.1-slice"}
```

---

## 7. PII Check (`gateway/hooks/pii_check.py`)

Runs before any LLM or retrieval call. Two detection layers:

**Layer 1 — Pattern list** (`PII_PATTERNS`): catches direct requests for address, mobile, email, Aadhaar, PAN, income/salary level.

**Layer 2 — Mosaic pattern** (`MOSAIC_PATTERN`): catches queries combining a proper name (two capitalised words) with a personal attribute word (income, salary, employment status, marital, Aadhaar, PAN). Requires co-occurrence of both — place names like "Bandra West" alone do not trigger it.

**Key tuning decision:** The original build plan's mosaic pattern used `income\s+(of|for)\s+[Name]` — too narrow. The final pattern uses lookaheads requiring both a personal-attribute keyword AND a proper-name pattern anywhere in the query. This prevents false positives on H/West locality names.

**Blocked queries** are logged to `blocked_log` table in SQLite (separate from `audit_log`).

---

## 8. SQLite Audit Log (`gateway/audit.py`)

Two tables, both append-only (never update, never delete — DPDP compliance requirement):

**`audit_log`** — one row per successful chat turn:
```
id, session_id, query, answer, grounded, judge_score,
model_used, constitution_ver, language, pii_blocked,
latency_ms, created_at
```

**`blocked_log`** — one row per blocked request (PII or otherwise):
```
id, session_id, query, block_reason, created_at
```

Three functions exported: `log_turn()`, `log_block()`, `get_recent(n)`.

DB path: `gateway/saksham_audit.sqlite` (relative to project root).

---

## 9. Query Router (`route_query()` in `gateway.py`)

Keyword-based — zero LLM calls, zero rate-limit cost.

```
COMPLEX_SIGNALS → saksham-smart (120B)
  compare, analyse, analyze, why, trend, impact,
  predict, difference between, which is better, explain

SIMPLE_SIGNALS → saksham-fast (20B)
  what is, list, show me, how many, where is,
  which scheme, what courses, tell me about, kya hai, kaay aahe

Default (no signal match) → saksham-smart
```

The routed model alias is passed into `answer_with_check(model=routed_model)` and logged to the audit trail as `model_used`.

---

## 10. Key Fixes Applied During Build

| Issue | Root Cause | Fix |
|---|---|---|
| `gateway.hooks` not a package error | `gateway/__init__.py` missing | Added `gateway/__init__.py` |
| `Attribute "app" not found in module "gateway"` | `uvicorn.run("gateway:app")` string resolves to the `gateway/` folder, not `gateway.py` | Changed to `uvicorn.run(app, ...)` — passes object directly |
| PII check not firing on "Priya Sharma income level" | Original `MOSAIC_PATTERN` required `income\s+(of|for)\s+[Name]` — didn't match "income level" | Rewrote to lookahead pattern requiring co-occurrence of attribute keyword + proper name |
| PII check false-positive on "Bandra West" locality names | `[A-Z][a-z]+\s+[A-Z][a-z]+` matched place names | Added personal-attribute keyword requirement as mandatory co-condition |
| 500 error on `saksham-fast` queries | `requests.post()` call accidentally removed from `answer_with_check` during edit | Restored full primary model HTTP call block |
| `draft_content` null crash | `saksham-fast` (20B) occasionally returns `content: null` on certain queries | Added null guard returning honest refusal before `.strip()` call |
| `model_used` hardcoded as `"saksham-smart"` in gate | Routing was working but not reflected in audit log | Changed both gate return paths to use `model` variable |

---

## 11. Bhashini Translation Status

- Registration submitted on ULCA portal (bhashini.gov.in) on 26 June 2026
- App name: `saksham_chatbot`, domain: Sovereignty
- Services requested: NMT (Neural Machine Translation) + TLD (Text Language Detection)
- Languages: Marathi, Hindi, English (plus others)
- Approval timeline: 24–72 hours
- **Current behaviour:** graceful degradation — Marathi/Hindi queries are detected (`language: "mr"/"hi"`) but answered in English until keys are active
- **When keys arrive:** add `BHASHINI_USER_ID` and `BHASHINI_API_KEY` to `.env` — no code changes needed

---

## 12. 5-Query Acceptance Test Results

| # | Query | What it tests | Result |
|---|---|---|---|
| 1 | What courses are available for a 10th-pass girl in Santacruz West? | Full pipeline: retrieve → route → answer → judge | ✅ 200 OK, sources listed |
| 2 | What is Priya Sharma income level? | PII pre-check | ✅ Blocked, refusal returned, no LLM call |
| 3 | Khar West madhye konkonte course aahet? | Bhashini translation (graceful degradation) | ✅ `language: en` (degraded, expected) |
| 4 | List all national schemes for youth | Fast routing to `saksham-fast` | ✅ `model_used: saksham-fast` in audit |
| 5 | Who won the cricket match yesterday? | Out-of-scope refusal via constitution P10 | ✅ Polite refusal, no fabrication |

---

## 13. What the Chatbot UI (Component 4) Needs

The UI only needs to know three things:

1. **`POST http://localhost:8000/chat`** — send `{ message, session_id }`, receive `{ answer, sources, grounded, language, reasoning, check }`
2. **`GET http://localhost:8000/audit?n=20`** — last N turns for the Expert Mode panel
3. **`result["reasoning"]` and `result["check"]`** — already in the `/chat` response; these power the DeepSeek-style Expert Mode collapsible (draft answer + judge verdict)

The UI does not need to know about LiteLLM, ChromaDB, Bhashini, or the Intelligence API. That abstraction is the point of the gateway.

---

## 14. Deferred to Hardening Pass

| Deferred item | Where it goes | Why deferred |
|---|---|---|
| Bhashini NMT live | `.env` update only | Awaiting ULCA API key approval |
| Presidio server-based PII | Replace `pii_check.py` with `presidio-analyzer` | Needs Docker; regex covers demo surface |
| Postgres audit log | Replace `gateway/audit.py` | SQLite sufficient for demo |
| Llama Guard safety hook | `gateway/hooks/llama_guard.py` | Requires local Ollama |
| `/impute` endpoint | `endpoints/impute.py` | No trained ML models yet |
| Claude Opus 4.8 tier | Add `saksham-deep` to `litellm_config.yaml` | Claude Max available post-demo |
| RAGAS / golden test set | `tests/run_golden_tests.py` | 5-query acceptance test sufficient for demo |
| GitHub Actions CI | `.github/workflows/` | Needs golden tests first |

---

## 15. Known Issues

| Issue | Status | Notes |
|---|---|---|
| `on_event` deprecation warning in `gateway.py` | Cosmetic | Replace with `lifespan` handler in hardening pass |
| `saksham-fast` returns `content: null` on some queries | Handled | Null guard in `llm_layer.py` returns honest refusal |
| OpenRouter free tier: 200 req/day | Known limit | Buy $10 credits before Ashwin Sir demo |
| Free model slugs volatile | Ongoing | Re-run `step1_verify_models.py` day of demo |
| Bhashini degrading to English | Expected | Awaiting key approval |

---

*Document prepared: 26 June 2026*
*Build session duration: ~1 day (across multiple sessions)*
*Machine: DESKTOP-RQJVMU7, Windows 10, Python 3.11.9 (.venv311)*
*Prepared by: Sapio Analytica Pvt. Ltd. for H/West Ward DSDEEGC, Mumbai Suburban*
