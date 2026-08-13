# Component 3 — Saksham Enterprise LLM Layer
### Build Plan (6-Hour Slice) · Free Models + Self-Checking

> **What this is:** The build steps for the **Enterprise LLM layer** — the "cook" that actually writes answers. It replaces Gemini Flash with **OpenRouter** (many free models behind one API), adds a **second model that checks the first** (so the chatbot doesn't confidently make things up or quietly drop facts), and handles **Marathi/Hindi** by translating at the edges.
>
> **Where it sits:** Component 3 in the master plan. The Gateway routes to it; it never talks to the chatbot directly.
>
> **Scope for today:** free models only, English RAG with translate-in/translate-out, one dual-model cross-check. Self-hosting Sarvam and the full model bake-off are deferred. Claude Opus 4.8 plugs in later via Claude Max — one line.

---

## Step 0 — Get the OpenRouter Key (5 min)

**What you're doing:** one API key that unlocks dozens of models.

1. Sign up at `openrouter.ai` → Keys → create a key.
2. `export OPENROUTER_API_KEY="sk-or-..."`

**Free-tier limits you must design around** (OpenRouter's own docs):
- **20 requests per minute**, always (never lifts on free models).
- **50 free-model requests per day** if you've purchased under $10 of credits — **1000/day** once you've ever purchased ≥ $10.
- Failed attempts still count toward the daily quota.

**The math for tomorrow:** each chat turn fires ~3 calls (classify + answer + judge). 50/day ≈ ~16 turns — fine for a solo build, tight for a live demo. **Buying $10 of credits once raises you to 1000/day** and is the single best $10 you can spend before Ashwin Sir tests. The 20/min ceiling stays, so serialize calls and add a small retry/backoff.

---

## Step 1 — Pick and Verify the Free Models (20 min) ⚠️ VERIFY, DON'T TRUST

**What you're doing:** choosing free models that actually support **tool calling** and **JSON output** — because your RAG needs the model to call `search_knowledge_bank`, and most free models can't. The free roster changes weekly, so you verify each one *today*.

**The slice line-up (verified June 2026):**

| Role | Model ID | Tools | JSON | Why |
|---|---|---|---|---|
| **Primary answerer** | `google/gemma-4-31b-it:free` | ✅ | ✅ | Tools + JSON + big context |
| **Fallback answerer** | `openai/gpt-oss-120b:free` | ✅ | ✅ | Different family (good for cross-check) |
| **Fast classifier** | `openai/gpt-oss-20b:free` | ✅ | ✅ | Tiny + fast for routing |
| Marathi/Hindi helper | `sarvamai/sarvam-m:free` | ✅ | ❌ | Indic-strong; **no JSON**, may be delisted |

**Verify each before you build** (this saves you from a model that silently ignores your tools):

```bash
curl -s https://openrouter.ai/api/v1/models/google/gemma-4-31b-it/endpoints \
  -H "Authorization: Bearer $OPENROUTER_API_KEY" | grep -o '"supported_parameters":\[[^]]*\]'
# Look for "tools" and "response_format" (or "structured_outputs") in the output.
```

If `gemma-4-31b-it:free` has been delisted or lost tools, drop to `gpt-oss-120b:free` as primary. **Always pass `require_parameters` so OpenRouter only picks providers that honour your tools/JSON request** (see Step 2).

---

## Step 2 — Register the Models in the Gateway's LiteLLM Config (15 min)

**What you're doing:** telling the Gateway (Component 2) which models to use and in what order. This file lives with the Gateway but it's *your* model decisions, so it's documented here.

```yaml
# gateway/config/litellm_config.yaml
model_list:
  - model_name: saksham-fast            # query classification
    litellm_params:
      model: openrouter/openai/gpt-oss-20b:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body: { provider: { require_parameters: true } }
  - model_name: saksham-smart           # main answerer
    litellm_params:
      model: openrouter/google/gemma-4-31b-it:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body: { provider: { require_parameters: true } }
  - model_name: saksham-judge           # the second opinion (different family)
    litellm_params:
      model: openrouter/openai/gpt-oss-120b:free
      api_key: os.environ/OPENROUTER_API_KEY
      extra_body: { provider: { require_parameters: true } }

litellm_settings:
  fallbacks: [{ "saksham-smart": ["saksham-judge"] }]    # if primary 429s, use the other
  json_logs: true

# --- Built-in PII guardrail (replaces the old hand-written hook) ---
guardrails:
  - guardrail_name: "saksham-pii"
    litellm_params:
      guardrail: presidio          # Presidio is built into LiteLLM now
      mode: "pre_call"
      pii_entities_config:
        PERSON: "BLOCK"            # block queries that try to name a person
        PHONE_NUMBER: "MASK"
```

> **Correction to your Gateway plan:** it used the old `pre_call_hook(kwargs, result, start_time, end_time)` signature and a hand-written Presidio file. Current LiteLLM has Presidio **built in** — the YAML above is all you need. If you want a *custom* rule (e.g. block out-of-Maharashtra scheme questions), write a class subclassing `litellm.integrations.custom_guardrail.CustomGuardrail` with `async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type)` and register it the same way. The old signature will not fire.

```bash
litellm --config gateway/config/litellm_config.yaml --port 4000
curl localhost:4000/health        # expect the three models listed
```

---

## Step 3 — The Dual-Model Cross-Check (25 min) · the governance core

**What you're doing:** after the primary model drafts an answer, a *different* model checks whether every claim is backed by the retrieved chunks. If it isn't grounded, you re-retrieve or refuse — instead of shipping a confident guess. This is what stakeholders mean by "self-governed."

**Why a different family:** Gemma and gpt-oss fail in different ways, so one catches the other's mistakes. Two of the same model would share blind spots.

```python
# llm_layer.py — called by the gateway's /chat after retrieval
import litellm, json
litellm.api_base = "http://localhost:4000"   # everything goes through the gateway proxy

def answer_with_check(question, chunks, constitution):
    context = "\n\n".join(f"[{c['chunk_id']}] {c['text']} (source: {c['source']})" for c in chunks)

    # 1) Primary model drafts an answer, grounded in context, with citations
    draft = litellm.completion(model="saksham-smart", messages=[
        {"role": "system", "content": constitution},
        {"role": "user", "content":
            f"Context:\n{context}\n\nQuestion: {question}\n\n"
            "Answer ONLY from the context. Cite chunk IDs like [CHUNK-0007]. "
            "If the context doesn't cover it, say you don't have verified data on that."}
    ]).choices[0].message.content

    # 2) Judge model (different family) checks grounding — returns JSON
    verdict = litellm.completion(model="saksham-judge",
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content":
            f"Context:\n{context}\n\nAnswer:\n{draft}\n\n"
            'Is every claim in the Answer supported by the Context? '
            'Reply JSON: {"grounded": true/false, "unsupported": ["..."], "score": 0.0-1.0}'}]
    ).choices[0].message.content
    v = json.loads(verdict)

    # 3) Gate: ship if grounded, otherwise be honest
    if v.get("score", 0) < 0.7 or not v.get("grounded", False):
        return {"answer": "I don't have enough verified Saksham data to answer that confidently.",
                "grounded": False, "check": v, "reasoning": draft}
    return {"answer": draft, "grounded": True, "check": v, "reasoning": draft}
```

The `reasoning` and `check` fields are what the chatbot's **Expert Mode** displays. The `answer` is the Claude-style default view.

---

## Step 4 — Marathi / Hindi via Translate-at-the-Edge (20 min)

**What you're doing:** the simplest free path to multilingual — translate the question to English on the way in, run the English pipeline, translate the answer back. No voice, no extra models in the core.

**Why at the edge:** translate **once** at the gateway, not inside every step, so you don't pay/translate repeatedly.

**Free options (pick one):**
- **Bhashini NMT** (government, free) — 3-call flow (Pipeline Search → Config → Compute) at `dhruva-api.bhashini.gov.in`. Register on the ULCA/Bhashini portal for `userID` + `ulcaApiKey`. Note: free tier is **PoC-use only** per their terms — fine for a stakeholder demo, revisit before public launch.
- **Sarvam Translate** (free signup credits) — `client.text.translate(input=..., source_language_code="mr-IN", target_language_code="en-IN", model="sarvam-translate:v1")`.

```python
# translate.py — wrap whichever provider you registered
from langdetect import detect   # pip install langdetect

def to_english(text):
    lang = detect(text)                       # 'mr', 'hi', or 'en'
    if lang in ("mr", "hi"):
        return translate(text, src=lang, tgt="en"), lang   # your Bhashini/Sarvam call
    return text, "en"

def from_english(text, lang):
    return translate(text, src="en", tgt=lang) if lang in ("mr", "hi") else text
```

Keep embeddings multilingual (file 01 already uses `multilingual-e5-base`), so retrieval still works even if a translation is rough.

**Check:** `to_english("Khar West madhye konkonte course aahet?")` returns English + `"mr"`.

---

## Step 5 — Wire Into the Gateway's /chat (15 min)

**What you're doing:** the order the gateway runs your layer in. (This is the gateway's `/chat`, shown here so you see how Component 3 plugs in.)

```python
# inside the gateway's /chat handler
q_en, lang = to_english(user_message)                       # Step 4
chunks = requests.post("http://localhost:8001/retrieve",    # Component 1
                       json={"query": q_en}).json()["chunks"]
result = answer_with_check(q_en, chunks, CONSTITUTION)      # Step 3
final = from_english(result["answer"], lang)               # Step 4 back
log_to_audit(session_id, user_message, final, "saksham-smart", "v1", result["check"])
return {"answer": final, "sources": [c["source"] for c in chunks],
        "reasoning": result["reasoning"], "check": result["check"], "language": lang}
```

**Check — the whole component:**

```bash
curl -s -X POST localhost:8000/chat -H "Content-Type: application/json" \
  -d '{"message":"What courses for a 10th-pass girl in Santacruz West?","session_id":"t"}'
# expect: grounded answer + sources + a reasoning/check block
```

---

## Step 6 — Lightweight Quality Check (15 min)

**What you're doing:** instead of full RAGAS (overkill for today), pull ~15 questions from `Saksham RAG Question Library.xlsx`, run them through `/chat`, and let one free model judge each answer.

```python
# quick_eval.py
import requests, json, litellm
litellm.api_base = "http://localhost:4000"
questions = [ "...15 questions from the Question Library..." ]
for q in questions:
    r = requests.post("http://localhost:8000/chat", json={"message": q, "session_id": "eval"}).json()
    score = litellm.completion(model="saksham-judge", response_format={"type":"json_object"},
        messages=[{"role":"user","content":
          f'Q: {q}\nA: {r["answer"]}\nScore JSON {{"accuracy":0-5,"cited":0/1,"helpful":0-5}}'}]
    ).choices[0].message.content
    print(q[:40], "→", score)
```

Eyeball the results, fix the worst one, ship. Full RAGAS + golden set in Git is a hardening-pass job (roadmap 8A).

---

## The Later Upgrade — Claude Max (one line)

When you have the Claude Max plan, add a smart tier for complex queries. **No other code changes** — the gateway abstraction handles it:

```yaml
  - model_name: saksham-deep
    litellm_params:
      model: claude-opus-4-8          # current flagship (NOT claude-opus-4-6, NOT Fable 5)
      api_key: os.environ/ANTHROPIC_API_KEY
```

Then route complex queries (your classifier's "complex" bucket) to `saksham-deep`. Use `claude-opus-4-8` for complex and keep `claude-sonnet-4-6` available for mid-tier. Avoid Fable 5 / Mythos 5 — they're export-suspended.

---

### Three rules for this component
1. **Verify every free model the day you ship** — the roster shifts weekly; a model that loses tools/JSON breaks the RAG silently.
2. **The judge is non-negotiable** — it's the difference between "a chatbot" and "a self-governed Saksham chatbot." One extra call, huge trust gain.
3. **Translate once, at the edge** — never inside the loop, or you burn your free quota 3× per turn.

---

> **Caveats to keep visible:** free-model availability is volatile (re-check `:free` slugs at build time); Bhashini's free API is PoC-licensed; OpenRouter daily limits are 50 (<$10 spent) / 1000 (≥$10). This layer is a stakeholder-test slice, not a hardened production LLM stack — model bake-off, fairness testing, and sovereign self-hosting come later.
