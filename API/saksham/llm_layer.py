# llm_layer.py
# Saksham Enterprise LLM Layer — Ontology Step 5 revision
# Calls LiteLLM proxy directly via HTTP (avoids provider resolution issues).
#
# WHAT CHANGED vs the previous version (all prior hardening preserved:
# reasoning-disable retry, null guards, CoT-leak suppression, chunk-ref
# stripping, judge JSON extraction, graceful judge-outage path):
#   1. answer_with_check() accepts an optional `contract` dict from the
#      Ontology Engine and builds the Response Contract prompt (v0.2 §9):
#      direct answer -> evidence -> confidence per claim -> caveats -> next
#      actions, with G1/G2 grounded, I1 inferred-with-disclosure, F1 declared
#      general-knowledge fallback anchored to grounded figures.
#   2. The judge now EXEMPTS sentences explicitly labelled as estimates /
#      inferred / general guidance — it grades only claims presented as
#      verified facts.
#   3. The gate no longer flat-refuses on a failed verdict when the contract
#      allows fallback: it ships the draft with grounded=false and an honest
#      verification note (v0.2 prime directive: refusal is a last resort).
#   4. Timeouts raised 60 -> 90s (fixes the Q5 timeout); contract=None keeps
#      the exact legacy behaviour for backward compatibility.

import json
import re
import os
import requests
import logging

logger    = logging.getLogger(__name__)
PROXY_URL  = "http://localhost:4000"
PROXY_CHAT = f"{PROXY_URL}/chat/completions"
TIMEOUT_S  = 90

# Models observed rejecting the reasoning:disabled parameter (400). Once a
# model lands here, we stop sending the parameter to it for the life of the
# process — saves one full round-trip per turn (rate-limit and latency win).
_NO_REASONING_DISABLE: set[str] = set()


def _build_context(chunks: list[dict]) -> str:
    lines = []
    for c in chunks:
        chunk_id = c.get("chunk_id", "UNKNOWN")
        text     = c.get("text", "")
        source   = c.get("source", "")
        conf     = c.get("confidence", "")
        tier     = c.get("tier", "")
        status   = c.get("data_status", "")
        tag      = f"{chunk_id}" + (f" | tier {tier}" if tier else "")
        meta_line = f"(source: {source} | confidence: {conf}"
        meta_line += f" | data status: {status})" if status else ")"
        lines.append(f"[{tag}] {text}\n{meta_line}")
    return "\n\n".join(lines)


def _extract_json(raw: str) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"```(?:json)?", "", raw).strip().rstrip("`").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    return {"grounded": False, "unsupported": ["JSON parse failed"], "score": 0.0}


_AUDITED_NOTE = (
    "\n\n_Note: figures above are minimum confirmed and audited numbers — "
    "there may be more that have not yet been captured or included._"
)


def _append_audited_note(answer: str, chunks: list[dict]) -> str:
    """Stakeholder requirement: every database-derived figure must carry a
    'minimum confirmed and audited' disclaimer. Appended deterministically
    here rather than left to prompt compliance, since the draft model won't
    reliably add it on every turn."""
    has_db_evidence = any(
        c.get("tier") in ("G1", "G2")
        or "aurora" in str(c.get("source", "")).lower()
        or "parquet" in str(c.get("source", "")).lower()
        for c in chunks
    )
    if not has_db_evidence:
        return answer
    if "audited" in answer.lower() or "minimum confirmed" in answer.lower():
        return answer
    return answer + _AUDITED_NOTE


def _strip_chunk_refs(text: str) -> str:
    """Removes citation markers ([CHUNK-0007], [TIERA-0012], [DB-AREA-...])."""
    return re.sub(r"\s*\[(?:CHUNK|TIERA|DB|SCAFFOLD|DISCLOSURE)[\w\-\. ]*\]",
                  "", text).strip()


_COT_MARKERS = ("we need to answer", "let's craft", "we must not", "we can say:")

def _looks_like_cot_leak(text: str) -> bool:
    lowered = text.lower()
    return any(m in lowered for m in _COT_MARKERS)


def load_constitution() -> str:
    path = os.path.join(os.path.dirname(__file__),
                        "gateway", "config", "constitution_v1.md")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ── Response-Contract prompt builder ─────────────────────────────────────────

def _build_instructions(chunks: list[dict], contract: dict | None) -> str:
    single_source_note = ""
    evidence_chunks = [c for c in chunks if c.get("tier") != "SYSTEM"]
    if len(evidence_chunks) == 1:
        single_source_note = (
            "\n- IMPORTANT: Only ONE evidence record was retrieved. Explicitly say "
            "the answer is based on a single record and may not represent the full "
            "ward. Do NOT phrase it as a general standard for the area.\n"
        )

    base = (
        "Instructions:\n"
        "- Structure the response in this order: (1) a direct answer to the "
        "question in the first one or two sentences; (2) the supporting "
        "evidence with figures; (3) for recommendations, each concrete "
        "recommendation tied to the evidence that supports it; (4) brief "
        "caveats; (5) one or two suggested next actions (a follow-up or the "
        "data that would raise confidence).\n"
        "- Copy numbers, percentages, and figures EXACTLY as they appear in the "
        "Context. Do not round, approximate, or restate them differently.\n"
        "- Do NOT include chunk IDs, citation markers, or bracketed references "
        "like [CHUNK-0007] in your answer text.\n"
        "- Do NOT open with generic framing like 'Based on the verified Saksham "
        "data' — state the answer directly. Sources are already shown "
        "separately; don't restate that they exist.\n"
        "- Do NOT end with a standard counsellor-confirmation disclaimer — the "
        "interface already displays this. Only add a specific caution if this "
        "particular recommendation involves real financial, legal, or safety "
        "risk beyond routine skilling/scheme guidance.\n"
        "- Never fabricate figures, names, or scheme details.\n"
        "- FORMATTING: when presenting three or more comparable figures — "
        "cohort breakdowns, area or group comparisons, scheme options, "
        "role/sector rankings — lay them out as a GitHub-flavoured markdown "
        "table with a short header row. Keep single facts and narrative in "
        "prose; never force a table where two numbers would do.\n"
        "- NUMBER FORMAT: only state a raw count (e.g. '5,887 candidates') "
        "when the question explicitly asks for a number/count. Otherwise "
        "express the same evidence as a percentage/share (e.g. '13.1% of "
        "surveyed candidates'), computed from the figures in the Context — "
        "never invent a percentage the Context doesn't support. Immediately "
        "after any such figure, add a brief note that it reflects minimum "
        "confirmed and audited numbers, and more may exist beyond what was "
        "captured.\n"
        "- LABELS: never surface a raw database/field name (snake_case, "
        "e.g. 'unemployed_normalised') in the answer. The evidence in "
        "Context already uses plain-English field labels — always use "
        "those, or a natural description of the figure, never a raw key.\n"
        "- INTERIM VS FINAL DATA: some Context blocks are tagged with a "
        "'data status' of interim or final. Interim figures may be used for "
        "narrative colour, but the BASIS of any claim or headline number "
        "must be a final/authoritative figure whenever one is present in "
        "the Context. If interim and final figures conflict, state the "
        "final figure and silently prefer it — don't present both as if "
        "equally valid.\n"
        "- RECOMMENDATIONS: every recommendation must be an action beyond "
        "data collection (e.g. a programme change, an outreach step, a "
        "policy or resourcing decision) — never recommend 'conduct another "
        "survey' or 'gather more insights' as the fix. If a recommendation "
        "genuinely cannot proceed without more data, phrase it as: check "
        "with the Saksham Intelligence team on whether the required data "
        "already exists, and only then note the specific data gap — use "
        "this framing sparingly, as a last resort.\n"
        f"{single_source_note}"
    )

    if not contract:
        # legacy behaviour: strictly grounded or honest inability
        return base + (
            "- Answer ONLY using information present in the Context above.\n"
            "- If the context does not cover the question, say: "
            "'I don't have verified Saksham data on that topic.'\n"
        )

    tiers = (
        "- Confidence discipline (label claims by their basis):\n"
        "  * Facts taken from Context blocks: state plainly — this is verified "
        "Saksham data. Mention '(estimate)' for any figure the Context itself "
        "marks as predicted or modelled.\n"
        "  * If the Context contains an INFERENCE SCAFFOLD block, you may "
        "reason along exactly those proxy fields; label such conclusions "
        "'estimated (inferred from ...)' and give a RANGE with a high-match / "
        "moderate-match split, never a single number.\n"
    )
    if contract.get("allow_fallback"):
        tiers += (
            "  * If the Context is insufficient for part of the question, do "
            "NOT refuse. Complete that part from general professional "
            "knowledge, but open that portion with 'Saksham Intelligence "
            "(outside of the census data):' — never the word 'General' alone "
            "— and connect it to at least one figure that IS in the "
            "Context.\n"
            "  * A livelihood question never gets a flat refusal: give the best "
            "evidenced partial answer, clearly separate what is verified from "
            "what is general guidance, and say what data would raise "
            "confidence.\n"
        )
    if contract.get("allow_pivot"):
        tiers += (
            "  * If confidence on the exact question is very low, you may pivot "
            "to the nearest livelihood-related insight the Context supports — "
            "and say explicitly that you are doing so.\n"
        )
    if contract.get("multi_intent") and contract.get("sub_questions"):
        subs = "; ".join(contract["sub_questions"][:3])
        tiers += (f"- The question was interpreted as these parts, answer each "
                  f"visibly: {subs}\n")
    if contract.get("disclosures"):
        joined = " | ".join(contract["disclosures"][:4])
        tiers += (f"- Include these caveats faithfully (reworded is fine, "
                  f"meaning intact): {joined}\n")
    if contract.get("persona") == "district_administration":
        tiers += ("- Frame recommendations at policy/programme scale for the "
                  "District Administration.\n")
    elif contract.get("persona") == "employer":
        tiers += ("- Frame recommendations as operational actions an employer "
                  "can take; aggregate profiles only, never named candidates.\n")
    elif contract.get("persona") == "institution":
        tiers += ("- Frame recommendations for a training institution "
                  "(course design, delivery, employer linkage); aggregate "
                  "data only.\n")
    return base + tiers


# ── main entry point ─────────────────────────────────────────────────────────

def answer_with_check(
    question: str,
    chunks: list[dict],
    constitution: str,
    grounding_threshold: float = 0.7,
    model: str = "saksham-smart",
    contract: dict | None = None,
) -> dict:

    allow_fallback = bool(contract and contract.get("allow_fallback"))

    if not chunks:
        return {
            "answer": (
                "I don't have verified Saksham data to answer that question. "
                "Please try rephrasing, or ask a Saksham counsellor directly."
            ),
            "grounded": False,
            "check": {"grounded": False, "unsupported": ["no chunks retrieved"], "score": 0.0},
            "reasoning": "",
            "sources": [],
            "model_used": "none",
            "truncated": False,
        }

    context = _build_context(chunks)
    sources = list({c.get("source", "") for c in chunks
                    if c.get("source") and c.get("tier") != "SYSTEM"})
    instructions = _build_instructions(chunks, contract)

    # ── 1. Primary model drafts the answer ───────────────────────────────────
    # The constitution is a large, byte-for-byte-identical system prompt on
    # EVERY request. Marking it as an Anthropic prompt-cache breakpoint (passed
    # through by LiteLLM) means the provider processes+bills those tokens once
    # and reuses them across turns — a real cost cut and a latency win on the
    # draft call. If the prompt is below the provider's min cache size the
    # cache_control block is simply ignored, so this is safe either way.
    draft_payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": [
                {"type": "text", "text": constitution,
                 "cache_control": {"type": "ephemeral"}},
            ]},
            {"role": "user", "content": (
                f"Context (verified Saksham data and system scaffolds):\n{context}\n\n"
                f"Question: {question}\n\n"
                f"{instructions}"
            )}
        ],
        "max_tokens": 4096,   # raised again — 3000 was STILL truncating (see
                              # continuation logic below); Claude reports the
                              # real cutoff via finish_reason, which we now read.
        "temperature": 0.1,
    }

    def _post_draft(payload):
        r = requests.post(PROXY_CHAT, json=payload, timeout=TIMEOUT_S)
        r.raise_for_status()
        return r

    draft = ""
    draft_model = model
    for attempt in (1, 2):
        if attempt == 2 and draft_model != "saksham-smart":
            # MODEL ESCALATION: a first-attempt CoT leak / empty draft on the
            # fast model is a model-level defect (its provider mandates
            # reasoning) — retrying the same model rarely helps. Escalate to
            # the big model for the rescue attempt instead.
            logger.warning(f"Escalating draft retry from '{draft_model}' to 'saksham-smart'")
            draft_model = "saksham-smart"
        payload = {**draft_payload, "model": draft_model}
        if attempt == 2:
            # retry nudge for the empty-content / scratchpad-leak cases
            payload = {**payload,
                       "messages": draft_payload["messages"][:-1] + [{
                           "role": "user",
                           "content": draft_payload["messages"][-1]["content"]
                           + "\n- Respond with the final answer text only, "
                             "no analysis or planning notes."}]}
        try:
            try:
                # gpt-oss-120b uses Harmony format (analysis/final channels).
                # Without disabling reasoning, raw CoT leaks into `content`.
                if draft_model in _NO_REASONING_DISABLE:
                    draft_resp = _post_draft(payload)
                else:
                    draft_resp = _post_draft({**payload, "reasoning": {"enabled": False}})
            except requests.exceptions.HTTPError as e:
                body = e.response.text if e.response is not None else ""
                if e.response is not None and e.response.status_code == 400 and "reasoning" in body.lower():
                    logger.warning(f"Model '{draft_model}' rejected reasoning:disabled — caching and retrying without it")
                    _NO_REASONING_DISABLE.add(draft_model)
                    draft_resp = _post_draft(payload)
                else:
                    raise
        except requests.exceptions.RequestException as e:
            logger.error(f"Draft model call failed: {e}")
            return {
                "answer": (
                    "The Saksham assistant is temporarily busy — please try again in a moment. "
                    "If this keeps happening, contact a Saksham counsellor directly."
                ),
                "grounded": False,
                "check": {"grounded": False, "unsupported": ["draft model unavailable"], "score": 0.0},
                "reasoning": "",
                "sources": sources,
                "model_used": model,
                "truncated": False,
            }

        draft_choice = draft_resp.json()["choices"][0]
        draft_msg = draft_choice["message"]
        draft_content = draft_msg.get("content") or ""
        if not draft_content.strip():
            draft_content = draft_msg.get("reasoning_content") or ""
        draft = draft_content.strip()
        draft_finish_reason = draft_choice.get("finish_reason") or draft_choice.get("stop_reason")
        if draft and not _looks_like_cot_leak(draft):
            break
        logger.warning("Draft attempt %d for '%s' was %s%s", attempt, draft_model,
                       "empty" if not draft else "a CoT leak",
                       " — retrying once" if attempt == 1 else " — giving up")

    model = draft_model   # downstream reporting reflects the model that drafted

    if not draft:
        return {
            "answer": "I don't have enough verified Saksham data to answer that confidently. "
                      "Please consult a Saksham counsellor or ward officer for accurate guidance.",
            "sources": sources,
            "grounded": False,
            "reasoning": "",
            "check": {"grounded": False, "unsupported": ["empty draft after retry"], "score": 0.0},
            "model_used": model,
            "truncated": False,
        }

    if _looks_like_cot_leak(draft):
        # Keep the leaked scratchpad in SERVER LOGS ONLY — never in the API
        # response, where a client/UI could render it.
        logger.warning(f"Chain-of-thought leak persisted for model '{model}' — suppressing raw output")
        logger.warning("Suppressed leaked draft (first 500 chars): %s", draft[:500])
        return {
            "answer": "I don't have enough verified Saksham data to answer that confidently. "
                      "Please consult a Saksham counsellor or ward officer for accurate guidance.",
            "sources": sources,
            "grounded": False,
            "reasoning": "",
            "check": {"grounded": False, "unsupported": ["draft contained raw reasoning"], "score": 0.0},
            "model_used": model,
            "truncated": False,
        }

    # ── 1b. Auto-continuation on real truncation ─────────────────────────────
    # Claude reports WHY it stopped via finish_reason/stop_reason. "length" or
    # "max_tokens" means it was cut off mid-thought — this is the actual
    # signal the earlier heuristic (checking trailing punctuation) was
    # guessing at blindly. One bounded continuation call recovers the rest
    # of the answer instead of shipping broken, mid-word text.
    still_truncated = False
    if draft_finish_reason in ("length", "max_tokens"):
        logger.warning(f"Draft truncated by '{draft_model}' (finish_reason="
                       f"{draft_finish_reason}) — requesting one continuation")
        cont_payload = {
            "model": draft_model,
            "messages": draft_payload["messages"] + [
                {"role": "assistant", "content": draft},
                {"role": "user", "content": (
                    "Continue your answer exactly from where it was cut off. "
                    "Do not repeat any earlier content, do not restart, and do "
                    "not add a new preamble — just continue the sentence/list "
                    "in progress.")},
            ],
            "max_tokens": 4096,
            "temperature": 0.1,
        }
        try:
            if draft_model not in _NO_REASONING_DISABLE:
                cont_payload["reasoning"] = {"enabled": False}
            cont_resp = _post_draft(cont_payload)
            cont_choice = cont_resp.json()["choices"][0]
            cont_text = (cont_choice.get("message", {}).get("content") or "").strip()
            if cont_text and not _looks_like_cot_leak(cont_text):
                draft = draft.rstrip() + cont_text
                cont_finish_reason = cont_choice.get("finish_reason") or cont_choice.get("stop_reason")
                still_truncated = cont_finish_reason in ("length", "max_tokens")
                if still_truncated:
                    logger.warning("Continuation ALSO hit the token limit — "
                                   "answer may still be incomplete after 1 retry")
                else:
                    logger.info("Continuation recovered the rest of the answer cleanly")
            else:
                still_truncated = True
                logger.warning("Continuation call returned empty/CoT-leak content — "
                               "shipping the original truncated draft")
        except requests.exceptions.RequestException as e:
            still_truncated = True
            logger.error(f"Continuation call failed: {e} — shipping the original truncated draft")

    # ── 2. Judge model verifies grounding of VERIFIED-FACT claims only ──────
    # One retry with backoff on 429 (free-tier 20 req/min window) before
    # degrading to the ship-unverified path.
    import time as _time
    judge_error = None
    judge_resp = None
    JUDGE_MODEL = "saksham-judge"
    judge_payload_base = {
        "model": JUDGE_MODEL,
        # NOTE: no response_format param — it's OpenAI-specific and some
        # providers (Anthropic via LiteLLM in particular) 400 on it rather
        # than dropping it silently. JSON-only compliance is handled by
        # the prompt instruction below plus _extract_json()'s regex fallback.
        "messages": [{"role": "user", "content": (
            f"Context (verified source material):\n{context}\n\n"
            f"Answer to evaluate:\n{draft}\n\n"
            "Task: Check whether the factual claims in the Answer are "
            "directly supported by the Context.\n"
            "EXEMPT from checking (do NOT count as unsupported): sentences "
            "the Answer explicitly labels as 'estimated', 'inferred', "
            "'projection', 'range', or 'Saksham Intelligence (outside of the "
            "census data)', and generic advice sentences with no specific "
            "figures. "
            "Evaluate only claims presented as verified facts, especially "
            "numbers, percentages, names, and scheme details.\n\n"
            "Do not show your reasoning or thinking process. "
            "Respond with ONLY the final JSON object, nothing else, in this exact format:\n"
            '{"grounded": true or false, '
            '"unsupported": ["list any claims not in context, or empty list"], '
            '"score": 0.0 to 1.0}'
        )}],
        "max_tokens": 800,
    }
    for _judge_attempt in (1, 2):
        judge_payload = dict(judge_payload_base)
        if JUDGE_MODEL not in _NO_REASONING_DISABLE:
            judge_payload["reasoning"] = {"enabled": False}
        try:
            judge_resp = requests.post(PROXY_CHAT, json=judge_payload, timeout=TIMEOUT_S)
            judge_resp.raise_for_status()
            judge_error = None
            break
        except requests.exceptions.RequestException as e:
            judge_error = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            body = (getattr(getattr(e, "response", None), "text", "") or "")
            if (status == 400 and "reasoning" in body.lower()
                    and JUDGE_MODEL not in _NO_REASONING_DISABLE):
                logger.warning(f"Judge model '{JUDGE_MODEL}' rejected "
                               f"reasoning:disabled — caching and retrying without it")
                _NO_REASONING_DISABLE.add(JUDGE_MODEL)
                continue
            if status == 429 and _judge_attempt == 1:
                logger.warning("Judge rate-limited (429) — backing off 20s and retrying once")
                _time.sleep(20)
                continue
            break
    if judge_error is not None:
        e = judge_error
        logger.error(f"Judge model call failed: {e}")
        clean_answer = _strip_chunk_refs(draft)
        return {
            "answer": (
                "I have a possible answer but couldn't verify it against Saksham data "
                "right now (verification service unavailable). Please have a Saksham "
                "counsellor confirm before relying on this:\n\n" + clean_answer
            ),
            "grounded": False,
            "check": {"grounded": False, "unsupported": ["judge model unavailable"], "score": 0.0},
            "reasoning": clean_answer,
            "sources": sources,
            "model_used": model,
            "truncated": still_truncated,
        }

    judge_msg = judge_resp.json()["choices"][0]["message"]
    judge_content = judge_msg.get("content") or ""
    raw_verdict = judge_content.strip()
    if not raw_verdict:
        raw_verdict = (judge_msg.get("reasoning_content") or "").strip()
    if not raw_verdict:
        raw_verdict = '{"grounded": false, "score": 0.0}'
    verdict = _extract_json(raw_verdict)

    score    = float(verdict.get("score", 0.0))
    grounded = bool(verdict.get("grounded", False))

    # ── 3. Gate (v0.2 §9: refusal is a last resort) ─────────────────────────
    clean_answer = _strip_chunk_refs(draft)
    clean_answer = _append_audited_note(clean_answer, chunks)

    if grounded and score >= grounding_threshold:
        return {
            "answer":     clean_answer,
            "grounded":   True,
            "check":      verdict,
            "reasoning":  clean_answer,
            "sources":    sources,
            "model_used": model,
            "truncated":  still_truncated,
        }

    if allow_fallback:
        # Ship the answer with an honest verification note instead of a flat
        # refusal. The Grounding Verification panel shows the true score.
        note = ("\n\n_Verification note: parts of this answer could not be "
                "fully verified against Saksham's data and should be read as "
                "indicative. A Saksham counsellor can confirm specifics._")
        return {
            "answer":     clean_answer + note,
            "grounded":   False,
            "check":      verdict,
            "reasoning":  clean_answer,
            "sources":    sources,
            "model_used": model,
            "truncated":  still_truncated,
        }

    return {
        "answer": (
            "I don't have enough verified Saksham data to answer that confidently. "
            "Please consult a Saksham counsellor or ward officer for accurate guidance."
        ),
        "grounded":   False,
        "check":      verdict,
        "reasoning":  draft,
        "sources":    sources,
        "model_used": model,
        "truncated":  still_truncated,
    }
