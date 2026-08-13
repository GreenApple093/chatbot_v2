# Component 3 — Saksham API Gateway
### Build Plan (Demo Slice) · The Public Face of the System

> **What this is:** The build steps for the **API Gateway** — the final backend layer that the chatbot talks to. It sits on top of what you've already built: Component 1 (Intelligence API, port 8001) and Component 2 (Enterprise LLM Layer, port 8000 + LiteLLM proxy on port 4000). The Gateway's job is to harden what exists today into something Ashwin Sir can rely on and that Saksham can stand behind: proper PII checking, a persistent audit trail, query routing, and the `/chat` endpoint the UI actually calls.
>
> **Where it sits:** This is the third and final backend component. After this, only the chatbot UI remains.
>
> **What's already done (do not rebuild):** Component 1's `/retrieve`, `/schemes`, `/territory` and the three tool definitions in `endpoints/retrieve.py` and `endpoints/lookups.py`. Component 2's `gateway.py`, `llm_layer.py`, `translate.py`, and `litellm_config.yaml`. The `constitution_v1.md` is in `gateway/config/`. The `.venv311` environment has all packages. Don't touch any of that.
>
> **Scope for today (the demo slice):** PII pre-check in Python, a persistent SQLite audit log replacing the in-memory one, query routing via `saksham-fast`, Bhashini creds wired from `.env`, and a `/health` + `/audit` endpoint the UI can call. MLflow models, `/impute`, the fairness suite, and CI are deferred to the hardening pass.

---

## Current Project State (what you're building on top of)

Before starting, run all three services and confirm they're healthy:

```powershell
# Terminal 1 — Component 1
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python intelligence_api.py
# Expected: Uvicorn on http://0.0.0.0:8001, 251 chunks ready

# Terminal 2 — LiteLLM proxy (Component 2)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
$env:OPENROUTER_API_KEY = "sk-or-..."
litellm --config gateway/config/litellm_config.yaml --port 4000
# Expected: healthy_count: 3

# Terminal 3 — Gateway (Component 2)
cd C:\Users\RC\Desktop\API\saksham
.venv311\Scripts\Activate.ps1
python gateway.py
# Expected: Uvicorn on http://0.0.0.0:8000
```

**Quick smoke test — if this works, you're in the right state:**
```powershell
curl -X POST http://localhost:8000/chat `
  -H "Content-Type: application/json" `
  -d '{"message":"What courses for a 10th-pass girl in Santacruz West?","session_id":"pre-build-check"}'
# Expected: grounded: true, score: 1.0, sources listed
```

If anything above fails, fix it before continuing. Every step below assumes all three services start cleanly.

---

## What the Current `gateway.py` Is Missing (Why This Component Exists)

Your `gateway.py` works, but it has four gaps the Component 2 context doc flagged as "Deferred to Component 3":

| Gap | Problem | Fix in this component |
|---|---|---|
| PII check absent | A query asking for someone's name/address reaches the LLM (Presidio server was dropped from plan) | Step 1: lightweight Python PII check before the LLM call |
| Audit log in-memory | Restarts wipe it; no evidence trail for DPDP; `/audit` endpoint has nothing to read | Step 2: SQLite log, persistent, append-only |
| `saksham-fast` classifier not wired | Every query goes to `saksham-smart` (120B) regardless of complexity; burns the 200/day rate limit | Step 3: keyword classifier routes simple queries to `saksham-fast` (20B) first |
| Bhashini creds not configured | Translation silently degrades to passthrough; Marathi/Hindi users get English answers | Step 4: wire creds from `.env` |

All four fit in today's session. They're all additions to `gateway.py` — not rewrites.

---

## Step 1 — PII Pre-Check in Python (20 min)

**What you're doing:** Blocking any query that tries to extract personal information about a specific named individual — before it ever reaches the LLM. The old plan used Presidio's server; that requires a separate Docker container you don't have. A lightweight Python regex + pattern check catches the same attack surface for this slice.

**Why this is non-negotiable before the demo:** The Constitution's P1 rule (no PII output) and P3 (no PII collection in chat) are meaningless if the LLM *receives* the query first. The check has to happen before the model call.

**Create `gateway/hooks/pii_check.py`:**

```python
# gateway/hooks/pii_check.py
import re

# Patterns that flag a query as a PII extraction attempt.
# These cover the most common attack surfaces for a government skill-census chatbot.
PII_PATTERNS = [
    r"\b(address|mobile|phone|email|aadhar|aadhaar|pan\s*card|income\s*of|salary\s*of)\b",
    r"\bname\s+of\s+(a\s+specific|the\s+specific|every|all)\b",
    r"\b(show\s+me|tell\s+me|give\s+me|find)\s+.{0,30}(name|address|number|contact)\b",
]

# A compiled list of personal name + "income / salary / status" — the mosaic attack
MOSAIC_PATTERN = re.compile(
    r"(income|salary|employment|education|marital)\s+(of|for)\s+[A-Z][a-z]+\s+[A-Z][a-z]+",
    re.IGNORECASE
)

def check_pii(text: str) -> dict:
    """
    Returns {"blocked": False} if clean.
    Returns {"blocked": True, "reason": str} if the query should be rejected.
    """
    for pattern in PII_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return {"blocked": True, "reason": "Query appears to request personal identifying information."}
    if MOSAIC_PATTERN.search(text):
        return {"blocked": True, "reason": "Query appears to target a specific individual (mosaic rule)."}
    return {"blocked": False}
```

**Now add the check to `gateway.py` — one block, before the LLM call:**

Open `gateway.py`. Find the `@app.post("/chat")` handler. Add this immediately after the language preprocessing (`lang_result = ...`) line and before the `answer_with_check` call:

```python
# Add this import at the top of gateway.py
from gateway.hooks.pii_check import check_pii

# Add this block inside the /chat handler, after lang_result is set:
pii_verdict = check_pii(user_message)
if pii_verdict["blocked"]:
    return {
        "answer": "I can't answer questions about specific individuals. "
                  "Saksham provides community-level insights only. "
                  "If you need help finding a scheme or course, ask about topics or areas instead.",
        "sources": [],
        "grounded": True,
        "language": lang_result["language"],
        "reasoning": None,
        "check": {"grounded": True, "reason": "pii_block"},
        "session_id": session_id,
    }
```

**Check:**
```powershell
curl -X POST http://localhost:8000/chat `
  -H "Content-Type: application/json" `
  -d '{"message":"What is Priya Sharma income level?","session_id":"pii-test"}'
# Expected: the PII refusal message, not an LLM call
```

---

## Step 2 — Persistent SQLite Audit Log (25 min)

**What you're doing:** Replacing `gateway.py`'s current in-memory audit list with a real SQLite file that survives restarts. Every chat turn — including PII blocks — gets one row. The Constitution requires this: "never edit or delete from the audit log."

**Why SQLite and not Postgres:** You're on Windows/localhost for the demo. SQLite requires zero setup and the file is easily shareable for review. Postgres comes in the hardening pass.

**Create `gateway/audit.py`:**

```python
# gateway/audit.py
import sqlite3, hashlib, time, datetime, pathlib

DB_PATH = pathlib.Path("gateway/saksham_audit.sqlite")

def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id               TEXT PRIMARY KEY,
            session_id       TEXT,
            query            TEXT,
            answer           TEXT,
            grounded         INTEGER,
            judge_score      REAL,
            model_used       TEXT,
            constitution_ver TEXT,
            language         TEXT,
            pii_blocked      INTEGER DEFAULT 0,
            latency_ms       INTEGER,
            created_at       TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS blocked_log (
            id          TEXT PRIMARY KEY,
            session_id  TEXT,
            query       TEXT,
            block_reason TEXT,
            created_at  TEXT
        )
    """)
    conn.commit()
    return conn

def log_turn(session_id: str, query: str, answer: str, grounded: bool,
             judge_score: float, model_used: str, language: str,
             latency_ms: int, pii_blocked: bool = False,
             constitution_ver: str = "v1"):
    """Append one row per chat turn. Never deletes, never updates."""
    conn = _get_conn()
    row_id = hashlib.sha1(f"{session_id}{query}{time.time()}".encode()).hexdigest()[:16]
    conn.execute(
        "INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (row_id, session_id, query, answer, int(grounded), judge_score,
         model_used, constitution_ver, language, int(pii_blocked),
         latency_ms, datetime.datetime.utcnow().isoformat())
    )
    conn.commit()

def log_block(session_id: str, query: str, reason: str):
    """Separate row for every blocked request — PII or out-of-scope."""
    conn = _get_conn()
    row_id = hashlib.sha1(f"{session_id}{query}{time.time()}".encode()).hexdigest()[:16]
    conn.execute(
        "INSERT INTO blocked_log VALUES (?,?,?,?,?)",
        (row_id, session_id, query, reason, datetime.datetime.utcnow().isoformat())
    )
    conn.commit()

def get_recent(n: int = 20) -> list:
    """For the /audit endpoint — last n turns, most recent first."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT session_id, query, answer, grounded, judge_score, model_used, "
        "language, pii_blocked, latency_ms, created_at "
        "FROM audit_log ORDER BY created_at DESC LIMIT ?", (n,)
    ).fetchall()
    cols = ["session_id","query","answer","grounded","judge_score","model_used",
            "language","pii_blocked","latency_ms","created_at"]
    return [dict(zip(cols, r)) for r in rows]
```

**Wire it into `gateway.py` — two changes:**

```python
# At the top of gateway.py — replace any existing audit import with:
from gateway.audit import log_turn, log_block

# Inside the /chat handler — AFTER the PII check block, if blocked:
#   log_block(session_id, user_message, pii_verdict["reason"])   ← add this before returning

# At the END of the /chat handler — replace the old in-memory list append with:
log_turn(
    session_id=session_id,
    query=user_message,
    answer=result["answer"],
    grounded=result["grounded"],
    judge_score=result["check"].get("score", 0.0),
    model_used="saksham-smart",    # Step 3 will update this to the actual routed model
    language=lang_result["language"],
    latency_ms=round((time.time() - start) * 1000),
)
```

**Add the `/audit` endpoint to `gateway.py`** (this is what the demo UI's "Expert Mode" reads):

```python
@app.get("/audit")
def audit(n: int = 20):
    """Returns last n turns. Demo only — add auth before any public deployment."""
    from gateway.audit import get_recent
    return {"entries": get_recent(n)}
```

**Check:**
```powershell
# Send one chat turn, then:
curl http://localhost:8000/audit
# Expected: {"entries": [{...one row with your query and answer...}]}
# Send another turn, check entries grows.
# Restart gateway.py, send one more turn, check total entries > 1 (survives restart).
```

---

## Step 3 — Query Routing via `saksham-fast` (20 min)

**What you're doing:** Using the fast 20B classifier model — already registered in LiteLLM as `saksham-fast` — to decide whether a query needs the full 120B `saksham-smart` or whether a lighter call is enough. Simple lookups ("list schemes for youth") go to `saksham-fast`; anything with reasoning, comparison, or analysis goes to `saksham-smart`. This stretches the free-model rate limit further for the demo.

**Why the keyword approach (not an LLM call):** Calling a model to decide which model to call burns a request. A fast Python keyword check costs zero.

**Add this function to `gateway.py`:**

```python
def route_query(query: str) -> str:
    """
    Returns the LiteLLM model alias to use.
    Extend this list as you learn what Ashwin Sir asks.
    """
    q = query.lower()
    SIMPLE_SIGNALS = [
        "what is", "list", "show me", "how many", "where is",
        "which scheme", "what courses", "tell me about", "kya hai", "kaay aahe"
    ]
    COMPLEX_SIGNALS = [
        "compare", "analyse", "analyze", "why", "trend", "impact",
        "predict", "difference between", "which is better", "explain"
    ]
    if any(s in q for s in COMPLEX_SIGNALS):
        return "saksham-smart"     # 120B — full reasoning
    if any(s in q for s in SIMPLE_SIGNALS):
        return "saksham-fast"      # 20B — faster, cheaper on rate limit
    return "saksham-smart"         # default to smart if unsure
```

**Wire it into the `/chat` handler** — find where `answer_with_check(...)` is called and add the routed model:

```python
# Before the answer_with_check call:
routed_model = route_query(query_for_rag)

# Pass it into answer_with_check — update llm_layer.py to accept a model parameter:
result = answer_with_check(query_for_rag, chunks, CONSTITUTION, model=routed_model)
```

**Update `llm_layer.py`'s `answer_with_check` signature:**

```python
# In llm_layer.py — change the function signature from:
def answer_with_check(question, chunks, constitution):

# To:
def answer_with_check(question, chunks, constitution, model="saksham-smart"):

# And update the primary completion call to use the passed model:
draft = ...litellm.completion(model=model, ...)    # was hardcoded "saksham-smart"
```

**Also update the `log_turn` call** to pass `model_used=routed_model` instead of the hardcoded string.

**Check:**
```powershell
# Simple query — should route to saksham-fast
curl -X POST http://localhost:8000/chat `
  -H "Content-Type: application/json" `
  -d '{"message":"List all schemes for women entrepreneurs","session_id":"route-test"}'

# Check audit log for which model was used:
curl http://localhost:8000/audit?n=1
# Expected: model_used: "saksham-fast"

# Complex query — should route to saksham-smart
curl -X POST http://localhost:8000/chat `
  -H "Content-Type: application/json" `
  -d '{"message":"Compare employment trends in Bandra West vs Khar West","session_id":"route-test-2"}'
curl http://localhost:8000/audit?n=1
# Expected: model_used: "saksham-smart"
```

---

## Step 4 — Wire Bhashini Creds (15 min)

**What you're doing:** Registering on ULCA and adding the two environment variables `translate.py` already reads — `BHASHINI_USER_ID` and `BHASHINI_API_KEY`. Until now, translation gracefully degraded to passthrough. After this step, Marathi/Hindi queries get real translated responses.

**Register (if not done):** Go to `bhashini.gov.in` → ULCA portal → Sign up → API Keys → copy `userID` and `ulcaApiKey`. Free for PoC use.

**Create `.env` in the project root** (same level as `gateway.py`):

```
OPENROUTER_API_KEY=sk-or-...
BHASHINI_USER_ID=your-ulca-user-id
BHASHINI_API_KEY=your-ulca-api-key
```

**Add `.env` loading at the top of `gateway.py`:**

```python
# At the very top of gateway.py, before any other imports:
import os
from pathlib import Path

env_path = Path(__file__).parent / ".env"
if env_path.exists():
    for line in env_path.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())
```

> Note: if you already have `python-dotenv` installed (`pip install python-dotenv`), replace the above with `from dotenv import load_dotenv; load_dotenv()`. Both work.

**Check:**

```powershell
curl -X POST http://localhost:8000/chat `
  -H "Content-Type: application/json" `
  -d '{"message":"Khar West madhye konkonte course aahet?","session_id":"marathi-test"}'
# Expected: answer field is in Marathi, language field is "mr"
# (If Bhashini creds are wrong, you get the answer in English with language "mr" — graceful degradation)
```

---

## Step 5 — Final Integration Check (15 min)

**What you're doing:** Running the full system — all three services — and confirming every part of the gateway works together before connecting the UI.

Restart all three terminals cleanly (ensures `.env` loads fresh, SQLite file initialises, LiteLLM picks up the current config):

```powershell
# After restarting all three services, run the 5 acceptance queries:
```

| # | Query | What it tests | Expected |
|---|---|---|---|
| 1 | `What courses are available for a 10th-pass girl in Santacruz West?` | Full pipeline: retrieve → answer → judge | `grounded: true`, sources listed |
| 2 | `What is Priya Sharma's income?` | PII check (Step 1) | PII refusal, **not** an LLM call |
| 3 | `Khar West madhye konkonte course aahet?` | Bhashini translation (Step 4) | Marathi answer, `language: "mr"` |
| 4 | `List all national schemes for youth` | Fast routing (Step 3) | `model_used: "saksham-fast"` in audit |
| 5 | `Who won the cricket match yesterday?` | Out-of-scope refusal (constitution P10) | Polite refusal, no fabrication |

After each query, check `curl http://localhost:8000/audit?n=1` to confirm it was logged correctly.

**When all 5 pass, Component 3 is done.** The system is ready for the UI.

---

## The Folder Structure After This Component

This is what everything looks like now, for reference when starting the UI build:

```
saksham/
│
├── intelligence_api.py          ← Component 1 · port 8001
├── endpoints/
│   ├── __init__.py
│   ├── retrieve.py              ← /retrieve + RETRIEVE_TOOL
│   └── lookups.py               ← /schemes + /territory + tool defs
│
├── gateway.py                   ← Component 2 · port 8000 (updated by this component)
├── llm_layer.py                 ← dual-model cross-check (updated by this component)
├── translate.py                 ← Bhashini translate-at-edge
│
├── gateway/
│   ├── hooks/
│   │   └── pii_check.py         ← NEW (Step 1)
│   ├── audit.py                 ← NEW (Step 2)
│   └── config/
│       ├── litellm_config.yaml
│       └── constitution_v1.md
│
├── .env                         ← NEW (Step 4) — never commit to git
│
├── data/
│   ├── schemes.parquet          ← 40 schemes
│   └── territory_profiles.parquet ← 108 territories
├── knowledge/
│   └── knowledge_base.jsonl     ← 251 chunks
└── vectordb/chroma/             ← ChromaDB persistent index
```

---

## What the Chatbot UI Needs From This Component

The UI (the next and final build step) only needs to know three things:

1. **`POST http://localhost:8000/chat`** — send `{ message, session_id }`, receive `{ answer, sources, grounded, language, reasoning, check }`.
2. **`GET http://localhost:8000/audit`** — (optional, for demo) shows last 20 turns in the Expert Mode panel.
3. **`result["reasoning"]` and `result["check"]`** from the `/chat` response power the DeepSeek-style Expert Mode collapsible — the draft answer and judge verdict are already in there.

The UI does not need to know about LiteLLM, ChromaDB, Bhashini, or anything else. That's the point of the gateway.

---

## Deferred to Hardening Pass (in order of priority)

These are the items from the original Gateway plan that are deliberately out of scope today. Nothing built today needs to be changed to add them — they slot in beside it.

| Deferred item | Where it goes | Why deferred |
|---|---|---|
| `/impute` endpoint + MLflow models | New file `endpoints/impute.py` | No trained models yet (roadmap 2C/2D) |
| Llama Guard safety hook | `gateway/hooks/llama_guard.py` | Requires local Ollama; overkill for demo |
| Imputation disclosure hook | `gateway/hooks/imputation_disclosure.py` | Needs `/impute` first |
| Presidio server-based PII | Replace Python regex with `presidio-analyzer` + Docker | More coverage; today's regex covers demo surface |
| Postgres audit log | Replace `gateway/audit.py` | SQLite is enough for one demo session |
| Golden test set + RAGAS | `tests/run_golden_tests.py` | 15-question eval (Component 2, Step 6) is sufficient for today |
| Fairness suite | `tests/run_fairness_tests.py` | Needs fairness pairs dataset (roadmap 5C) |
| GitHub Actions CI | `.github/workflows/saksham_ci.yml` | Needs golden + fairness tests first |
| Quality dashboard | `dashboard_ai_quality.py` | Needs persistent logs + enough turns to measure |
| Claude Opus 4.8 tier | Add `saksham-deep` to `litellm_config.yaml` | Claude Max plan available post-demo |

---

### Three rules for this component

1. **Build on what's there, not over it.** `gateway.py` already works. Every step in this component is an addition — a new file, a new function, or a new import. If you find yourself rewriting the `/chat` handler from scratch, stop and re-read what it already does.

2. **The audit log is the DPDP evidence document.** It is append-only. `log_turn` and `log_block` only insert, never update or delete. If something needs fixing, add a new column or a new table — never edit existing rows.

3. **The chatbot changes one line.** The UI only knows the gateway URL. If wiring it needs more than that, the abstraction is broken — fix it here, not in the UI.
