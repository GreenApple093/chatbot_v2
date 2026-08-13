# gateway.py
# Saksham API Gateway — Ontology Step 4 revision
# Wires Component 1 (Intelligence API) + LLM Layer + translation + the
# Ontology Engine. Exposes /chat on port 8000.
# The LiteLLM proxy must be running on port 4000 before starting this.
#
# WHAT CHANGED vs the previous version:
#   - route_data_source(), _extract_locality_candidate(), _extract_sector()
#     and fetch_db_chunks() are superseded by ontology.engine.OntologyEngine
#     (gazetteer resolver + intent classifier + playbook execution).
#   - Out-of-scope queries short-circuit with the ontology R1 message
#     (no LLM call, no rate-limit cost).
#   - Every turn's intent codes + retrieval plan are logged to the new
#     ontology_plan_log table (ontology/plan_audit.py); GET /plan_log reads it.
#   - Model routing: EXP/RCM/CMP/projected intents force saksham-smart.
# UNCHANGED: PII pre-check, translation at the edge, dual-model check,
# audit_log/blocked_log/feedback_log, response schema to the UI.

import os
from pathlib import Path

_env_path = Path(__file__).parent / ".env"
if _env_path.exists():
    for _line in _env_path.read_text().splitlines():
        if "=" in _line and not _line.startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

import requests
import logging
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

from llm_layer import answer_with_check, load_constitution
from translate import to_english, from_english

from gateway.hooks.pii_check import check_pii
from ontology.engine import OntologyEngine
from ontology.plan_audit import log_plan, recent_plans

# ── logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("gateway")

# ── startup ───────────────────────────────────────────────────────────────────

app = FastAPI(title="Saksham Gateway", version="0.2-ontology")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

INTELLIGENCE_API = "http://localhost:8001"
CONSTITUTION     = None   # loaded once at startup
ENGINE: OntologyEngine | None = None


@app.on_event("startup")
async def startup():
    global CONSTITUTION, ENGINE
    CONSTITUTION = load_constitution()
    ENGINE = OntologyEngine(intelligence_api=INTELLIGENCE_API)
    logger.info("Gateway ready — constitution loaded (%d chars), "
                "ontology engine loaded (gazetteer v%s)",
                len(CONSTITUTION), ENGINE.resolver.version)


# ── audit log ─────────────────────────────────────────────────────────────────

import time
from gateway.audit import log_turn, log_block

# ── request / response models ─────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message:    str
    session_id: str = ""
    top_k:      int = 5


class ChatResponse(BaseModel):
    answer:     str
    sources:    list[str]
    grounded:   bool
    language:   str
    reasoning:  str
    check:      dict
    session_id: str
    truncated:  bool = False   # True if the draft hit finish_reason=length and
                               # the answer may still be incomplete even after
                               # llm_layer.py's one auto-continuation attempt


def route_query(query: str, actions: set[str] | None = None,
                projected: bool = False) -> str:
    """
    Returns the LiteLLM model alias to use. Reasoning-heavy intents
    (Explain / Recommend / Compare / projections) always take the big model;
    otherwise keyword routing decides fast vs smart.
    """
    if projected or (actions and actions & {"EXP", "RCM", "CMP"}):
        return "saksham-smart"
    q = query.lower()
    COMPLEX_SIGNALS = [
        "compare", "analyse", "analyze", "why", "trend", "impact",
        "predict", "difference between", "which is better", "explain"
    ]
    SIMPLE_SIGNALS = [
        "what is", "list", "show me", "how many", "where is",
        "which scheme", "what courses", "tell me about", "kya hai", "kaay aahe"
    ]
    if any(s in q for s in COMPLEX_SIGNALS):
        return "saksham-smart"
    if any(s in q for s in SIMPLE_SIGNALS):
        return "saksham-fast"
    return "saksham-smart"  # default to smart if unsure


# ── /chat ─────────────────────────────────────────────────────────────────────

@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    start = time.time()
    session_id = req.session_id or str(uuid.uuid4())

    # 1. PII pre-check — before any LLM or retrieval call
    pii_verdict = check_pii(req.message)
    if pii_verdict["blocked"]:
        log_block(session_id, req.message, pii_verdict["reason"])
        return ChatResponse(
            answer="I can't answer questions about specific individuals. "
                   "Saksham provides community-level insights only. "
                   "If you need help finding a scheme or course, ask about topics or areas instead.",
            sources=[],
            grounded=True,
            language="en",
            reasoning="",
            check={"grounded": True, "reason": "pii_block"},
            session_id=session_id,
        )

    # 2. Translate input to English at the edge
    q_en, lang = to_english(req.message)
    logger.info("chat | session=%s lang=%s q='%s'", session_id, lang, q_en[:80])

    # 3. Ontology engine: resolve -> classify -> plan -> execute
    try:
        pack = ENGINE.process(q_en)
    except Exception as e:
        logger.error("chat | ontology engine failed: %s — falling back to plain retrieve", e)
        pack = None

    if pack is not None and pack.refusal:
        # R1 — out of scope, no livelihood reframe (v0.2 §9.2). No LLM call.
        final_answer = from_english(pack.refusal, lang)
        log_plan(session_id, pack.intents, [], [{"refusal": "R1"}])
        log_turn(session_id=session_id, query=req.message, answer=final_answer,
                 grounded=True, judge_score=1.0, model_used="none",
                 language=lang, latency_ms=round((time.time() - start) * 1000))
        return ChatResponse(answer=final_answer, sources=[], grounded=True,
                            language=lang, reasoning="",
                            check={"grounded": True, "reason": "out_of_scope_R1"},
                            session_id=session_id, truncated=False)

    if pack is not None:
        chunks = pack.chunks
        contract = pack.contract
        logger.info("chat | intents=%s locations=%s chunks=%d",
                    pack.intents, pack.locations, len(chunks))
        log_plan(session_id, pack.intents, pack.locations, pack.plan_log)
    else:
        # engine outage fallback: plain RAG, legacy behaviour
        contract = None
        try:
            retrieve_resp = requests.post(
                f"{INTELLIGENCE_API}/retrieve",
                json={"query": q_en, "top_k": req.top_k},
                timeout=15
            )
            retrieve_resp.raise_for_status()
            chunks = retrieve_resp.json().get("chunks", [])
        except Exception as e:
            logger.error("chat | fallback retrieve failed: %s", e)
            raise HTTPException(status_code=502,
                                detail="Intelligence API unavailable. Please try again.")

    # 4. Dual-model answer + grounding check
    actions = set(contract.get("actions", [])) if contract else None
    projected = bool(contract.get("projected")) if contract else False
    routed_model = route_query(q_en, actions=actions, projected=projected)
    result = answer_with_check(q_en, chunks, CONSTITUTION,
                               model=routed_model, contract=contract)

    # 5. Translate answer back to user's language
    final_answer = from_english(result["answer"], lang)

    # 6. Audit log
    log_turn(
        session_id=session_id,
        query=req.message,
        answer=final_answer,
        grounded=result["grounded"],
        judge_score=result["check"].get("score", 0.0),
        model_used=routed_model,
        language=lang,
        latency_ms=round((time.time() - start) * 1000),
    )

    return ChatResponse(
        answer=final_answer,
        sources=result.get("sources", []),
        grounded=result["grounded"],
        language=lang,
        reasoning=result.get("reasoning", ""),
        check=result["check"],
        session_id=session_id,
        truncated=result.get("truncated", False)
    )

# ── /health ───────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {
        "status":    "ok",
        "component": "saksham-gateway",
        "version":   "0.2-ontology"
    }


# ── /audit (demo only — remove before public launch) ─────────────────────────

@app.get("/audit")
async def audit(n: int = 20):
    """Returns last n turns. Demo only — add auth before any public deployment."""
    from gateway.audit import get_recent
    return {"entries": get_recent(n)}


@app.get("/plan_log")
async def plan_log(n: int = 20):
    """Last n ontology retrieval plans (intent codes + executed steps).
    Demo/debug only."""
    return {"entries": recent_plans(n)}


class FeedbackRequest(BaseModel):
    session_id: str
    message_id: str
    rating: str  # "up" | "down"

@app.post("/feedback")
async def feedback(req: FeedbackRequest):
    from gateway.audit import log_feedback
    log_feedback(req.session_id, req.message_id, req.rating)
    return {"status": "ok"}

# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
