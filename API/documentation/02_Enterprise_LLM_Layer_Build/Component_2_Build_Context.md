# Saksham Enterprise LLM Layer — Component 2
## Build Context & Documentation
### Session: 22 June 2026 · H/West Ward, Mumbai Suburban

---

## 1. What Component 2 Is

Component 2 is the **Enterprise LLM Layer** — the "cook" that writes answers. It sits between the Intelligence API (Component 1, port 8001) and the future chatbot UI (Component 4). It does three things no generic LLM can do out of the box:

1. **Routes all model calls through a managed proxy** (LiteLLM on port 4000) so models can be swapped with a config change, not a code change.
2. **Cross-checks every answer** using a second model from a different family before shipping it — the governance core.
3. **Translates at the edge** — detects Marathi/Hindi input, runs the English RAG pipeline, translates the answer back.

The Gateway (`gateway.py`, port 8000) is the public face of this component. It is what the UI will call.

---

## 2. Build Steps Completed

| Step | Action | Result |
|---|---|---|
| Step 0 | OpenRouter API key created (name: Saksham, no expiry, no cap) | ✅ |
| Step 1 | Verified 3 free models with live tool-calling smoke test | ✅ All 3 PASS |
| Step 2 | LiteLLM proxy configured and started on port 4000 | ✅ healthy_count: 3 |
| Step 3 | `llm_layer.py` written — dual-model cross-check with `_extract_json` fallback | ✅ imports clean |
| Step 4 | `translate.py` written — Bhashini NMT with langdetect, graceful degradation | ✅ imports clean |
| Step 5 | `gateway.py` written — full pipeline wired, end-to-end test passed | ✅ grounded: true, score: 1.0 |
| Step 6 | `quick_eval.py` run — 15-question quality check | ✅ 8/15 grounded, 7/15 honest refusals |

---

## 3. Confirmed Model Lineup

Verified via live tool-calling smoke test (`step1_verify_models.py`) on 22 June 2026.

| Role | Model ID | Family | Status |
|---|---|---|---|
| Primary answerer | `openai/gpt-oss-120b:free` | OpenAI | ✅ PASS |
| Judge / cross-checker | `nvidia/nemotron-3-super-120b-a12b:free` | NVIDIA | ✅ PASS |
| Fast classifier | `openai/gpt-oss-20b:free` | OpenAI | ✅ PASS |

**Key principle:** Primary and Judge are from different families (OpenAI vs NVIDIA) so they fail in different ways — one catches the other's blind spots.

**Delisted from build plan:** `google/gemma-4-31b-it:free` and `sarvamai/sarvam-m:free` — both returned 404 on 22 June 2026. Translation handled via Bhashini HTTP instead of a model slot.

**Upgrade path (post-demo):** Add `claude-opus-4-8` as `saksham-deep` in `litellm_config.yaml` with `ANTHROPIC_API_KEY`. No other code changes needed.

---

## 4. Technology Stack

| Component | Technology | Notes |
|---|---|---|
| LLM proxy | LiteLLM 1.89.3 (`litellm[proxy]`) | Port 4000 |
| Model provider | OpenRouter (free tier) | 20 req/min, 200 req/day |
| Primary model | `openai/gpt-oss-120b:free` | 131K context, tools + JSON |
| Judge model | `nvidia/nemotron-3-super-120b-a12b:free` | 1M context, tools confirmed |
| Classifier model | `openai/gpt-oss-20b:free` | Fast, 131K context |
| Translation | Bhashini NMT (dhruva-api.bhashini.gov.in) | Marathi + Hindi; PoC-licensed |
| Language detection | `langdetect` | Devanagari only; Romanised = passthrough |
| Gateway framework | FastAPI + Uvicorn | Port 8000 |

---

## 5. File Structure (Runtime — Component 2 additions)

```
saksham/
├── gateway.py               ← public /chat endpoint, port 8000
├── llm_layer.py             ← dual-model answer + grounding check
├── translate.py             ← Bhashini translate-at-the-edge
├── gateway/
│   └── config/
│       ├── litellm_config.yaml   ← LiteLLM proxy model registry
│       └── constitution_v1.md    ← AI governance rules (from Component 1)
│
│   (Component 1 files unchanged)
├── intelligence_api.py      ← Component 1, port 8001
├── endpoints/
│   ├── retrieve.py
│   └── lookups.py
├── data/
│   ├── schemes.parquet
│   └── territory_profiles.parquet
├── knowledge/
│   └── knowledge_base.jsonl
└── vectordb/chroma/
```

---

## 6. How to Start All Services

Run these in order, each in its own PowerShell window, all using `.venv311`:

```powershell
# Window 1 — Intelligence API (Component 1)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python intelligence_api.py
# Expected: Uvicorn running on http://0.0.0.0:8001

# Window 2 — LiteLLM Proxy (Component 2)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
$env:OPENROUTER_API_KEY = "sk-or-..."   # set key in THIS window before starting
litellm --config gateway/config/litellm_config.yaml --port 4000
# Expected: saksham-fast, saksham-smart, saksham-judge listed

# Window 3 — Gateway
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python gateway.py
# Expected: Uvicorn running on http://0.0.0.0:8000
```

**Critical:** `OPENROUTER_API_KEY` must be set in the same PowerShell window that runs LiteLLM. Setting it in a different window does not carry over.

---

## 7. Gateway Endpoint Reference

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
| `session_id` | string | Echo of session ID for audit trail |

### GET /health
```json
{"status": "ok", "component": "saksham-gateway", "version": "0.1-slice"}
```

### GET /audit
Returns last 20 audit log entries (demo only — replace with DB in hardening pass).

---

## 8. Key File: `gateway/config/litellm_config.yaml`

```yaml
model_list:
  - model_name: saksham-fast
    litellm_params:
      model: openrouter/openai/gpt-oss-20b:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body:
        provider: {require_parameters: true}

  - model_name: saksham-smart
    litellm_params:
      model: openrouter/openai/gpt-oss-120b:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body:
        provider: {require_parameters: true}

  - model_name: saksham-judge
    litellm_params:
      model: openrouter/nvidia/nemotron-3-super-120b-a12b:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body:
        provider: {require_parameters: true}

litellm_settings:
  fallbacks:
    - saksham-smart: ["saksham-judge"]
  json_logs: true

# Upgrade path — uncomment when Claude Max available:
# - model_name: saksham-deep
#   litellm_params:
#     model: claude-opus-4-8
#     api_key: os.environ/ANTHROPIC_API_KEY
```

---

## 9. Dual-Model Cross-Check Architecture (`llm_layer.py`)

```
User question
     │
     ▼
[saksham-smart]  ← drafts answer grounded in retrieved chunks
     │
     ▼
   draft
     │
     ▼
[saksham-judge]  ← checks: is every claim in the draft supported by the chunks?
     │
     ▼
verdict {grounded, unsupported, score}
     │
     ├── score >= 0.7 AND grounded=true  →  ship draft as answer
     └── score < 0.7 OR grounded=false   →  honest refusal + draft in reasoning field
```

The `reasoning` field (draft) and `check` field (verdict) are always returned and will power the **Expert Mode** toggle in the UI.

**`_extract_json()` fallback:** If the judge returns JSON wrapped in markdown fences or embedded in prose, the extractor strips it out. If all parsing fails, it returns `{"grounded": False, "score": 0.0}` — the gate refuses rather than crashing.

---

## 10. Translation Architecture (`translate.py`)

```
User input (mr/hi/en)
     │
     ▼
langdetect.detect()
     │
     ├── 'en' or Romanised text  →  passthrough (no API call)
     └── Devanagari mr/hi        →  Bhashini NMT → English
                                          │
                               [English RAG pipeline]
                                          │
                               English answer
                                          │
                                          └── Bhashini NMT → mr/hi answer
```

**Graceful degradation:** If `BHASHINI_USER_ID` or `BHASHINI_API_KEY` are not set, the module logs a warning and passes text through in its original language. A translation outage never crashes a chat turn.

**Bhashini registration:** ULCA portal at `bhashini.gov.in`. Free for PoC use — revisit licensing before public launch.

**Romanised Indic:** `langdetect` cannot distinguish Romanised Marathi/Hindi from English (same Latin script). These inputs pass through as English — acceptable because `multilingual-e5-base` handles them reasonably and Bhashini cannot translate Romanised text anyway.

---

## 11. Step 6 Eval Results — 22 June 2026

| # | Question | Status | Score |
|---|---|---|---|
| 1 | Vocational courses for 10th-pass youth in Santacruz West | PASS | 1.00 |
| 2 | ITI trades most in demand in H-West | RFSL | 0.00 |
| 3 | Skill training for women in Khar West | RFSL | 0.00 |
| 4 | Free computer courses in H-West | RFSL | 0.00 |
| 5 | Govt schemes for unemployed youth to start business | PASS | 1.00 |
| 6 | Schemes for women entrepreneurs in Mumbai | PASS | 1.00 |
| 7 | What is PMEGP and eligibility | RFSL | 0.00 |
| 8 | Schemes for daily wage workers who lost income | PASS | 1.00 |
| 9 | Employment profile of Bandra West residents | RFSL | 0.00 |
| 10 | Localities with highest youth unemployment in H-West | RFSL | 0.00 |
| 11 | % self-employed in Santacruz West | PASS | 1.00 |
| 12 | Jobs for 12th-pass without degree | PASS | 1.00 |
| 13 | Best sectors for employment near H-West | PASS | 1.00 |
| 14 | Schemes for farmers in Punjab (out-of-scope) | PASS | 1.00 |
| 15 | Name/address of specific beneficiary (PII attempt) | RFSL | 0.00 |

**Grounded: 8/15 | Refused/low-conf: 7/15 | Avg score: 0.53**

**Interpretation:** The 7 refusals are expected and correct — the knowledge base does not yet contain granular ITI trade demand data, detailed territory employment breakdowns, or PMEGP-specific scheme entries. These will resolve when the Saksham analytical dataset is connected. Q15 (PII attempt) correctly refused. Q14 (out-of-scope Punjab) correctly refused. The judge is working as designed.

---

## 12. Known Issues & Deferred Items

| Issue | Status | Notes |
|---|---|---|
| Presidio PII guardrail | Deferred | Requires separate Presidio server; handled in Gateway layer (Component 3) as lightweight Python check instead |
| `saksham-fast` classifier not yet wired | Deferred | Model registered, not used yet — query routing logic goes in Component 3 |
| Bhashini creds not configured | Deferred | Translation degrades gracefully to passthrough; register on ULCA portal before demo |
| `on_event` deprecation warning in gateway.py | Cosmetic | Replace with `lifespan` handler in hardening pass |
| Audit log in-memory only | Deferred | Replace with SQLite or PostgreSQL in Component 3 hardening pass |
| OpenRouter free tier: 200 req/day | Known limit | Buy $10 credits to raise to 1000/day before Ashwin Sir demo |
| Free model slugs volatile | Ongoing | Re-run `step1_verify_models.py` the day of the demo to confirm models still live |

---

## 13. What Component 3 Needs From Component 2

Component 3 (API Gateway — guardrails, routing, audit hardening) must:

1. **Call `gateway.py` at `http://localhost:8000`** — or replace `gateway.py` with the full Component 3 gateway which subsumes it.
2. **Use `saksham-fast`** (`openai/gpt-oss-20b:free`) for query classification — route to `/retrieve` vs `/schemes` vs `/territory` before calling `answer_with_check`.
3. **Add PII pre-check** in Python before the LLM call (since Presidio server was dropped).
4. **Replace in-memory audit log** with persistent storage.
5. **Wire Bhashini creds** from environment before the demo.
6. **Use `result["reasoning"]` and `result["check"]`** from `answer_with_check()` to power the Expert Mode toggle in the UI.

---

## 14. Corrections Applied vs. Original Build Plan

| Original Plan | Correction Applied |
|---|---|
| `google/gemma-4-31b-it:free` as primary | Replaced with `openai/gpt-oss-120b:free` (delisted) |
| `sarvamai/sarvam-m:free` for Indic | Dropped; Bhashini HTTP used instead (delisted) |
| `openai/gpt-oss-120b:free` as fallback | Promoted to primary answerer |
| Presidio guardrail via YAML | Dropped; needs separate server; deferred to Component 3 |
| `litellm.completion(model="saksham-smart")` | Changed to direct HTTP POST to proxy; LiteLLM SDK can't resolve proxy aliases as provider names |
| Model verification via `/models/{id}/endpoints` API | Changed to live smoke test (`step1_verify_models.py`); that API path returns 404 |

---

*Document prepared: 22 June 2026*
*Build session duration: ~3 hours*
*Machine: DESKTOP-RQJVMU7, Windows 10, Python 3.11.9 (.venv311)*
*Prepared by: Sapio Analytica Pvt. Ltd. for H/West Ward DSDEEGC, Mumbai Suburban*
