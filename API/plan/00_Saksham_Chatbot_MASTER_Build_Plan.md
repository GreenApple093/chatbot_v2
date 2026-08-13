# Saksham Chatbot — Master Build Plan
### Demo Slice (Components 1–3 Built) + Analytical DB + UI

> **What this document is:** Your single starting point. It connects three things you already have — the **AI Build Roadmap** (the 27 deliverables), the **deliverables themselves** (sitting in the shared Drive), and the component build files — to the thing you want: a working chatbot ready for Ashwin Sir's review.
>
> It does four jobs:
> 1. Tells you **exactly what was built** in the demo slice (Components 1–3, now complete) and what was deliberately left for later.
> 2. Points you to the **component build files** and the order to do them in.
> 3. Documents the **analytical database connection** (new — Section 5A) so the chatbot can draw on live candidate, employer, institute, and area data.
> 4. Gives you the **chatbot UI build** (Component 4) and a **5-query acceptance test** so you know when you're done.
>
> **Current state (27 June 2026):** Components 1, 2, and 3 are built and verified. Component 4 (UI) is next. The analytical database connection is being added to the hardening pass.

---

## 1. The Mental Model (read this once)

The chatbot has four components. Think of it as a kitchen:

```
                        ┌───────────────────────────────────────┐
   YOU (Ashwin Sir      │              THE CHATBOT                │
   types a question) ─► │   Claude-style chat  +  Expert mode    │  ← Component 4 (UI)
                        └───────────────────┬───────────────────┘
                                            │ one call: POST /chat
                                            ▼
                        ┌───────────────────────────────────────┐
   COMPONENT 3          │           API GATEWAY (port 8000)       │  ← BUILT ✅
   "the head waiter" ─► │  PII check · routing · audit log ·      │
                        │  dual-model cross-check                 │
                        └──────┬──────────────┬──────────────────┘
                               │              │
            asks the pantry ───┘              └─── asks the cook
                               ▼                            ▼
        ┌──────────────────────────────┐      ┌────────────────────────────┐
        │  COMPONENT 1                 │      │ COMPONENT 2 — LiteLLM       │
        │  Intelligence API (port 8001)│      │ Proxy (port 4000)           │
        │  BUILT ✅                    │      │ BUILT ✅                    │
        │                              │      │                             │
        │  /retrieve  (251 RAG chunks) │      │ saksham-fast  (gpt-oss-20b) │
        │  /schemes   (40 schemes)     │      │ saksham-smart (gpt-oss-120b)│
        │  /territory (108 profiles)   │      │ saksham-judge (nemotron)    │
        │  /candidate [hardening pass] │      │                             │
        │  /area      [hardening pass] │      └────────────────────────────┘
        │  /employer  [hardening pass] │
        └──────────────┬───────────────┘
                       │ reads from
                       ▼
        ┌──────────────────────────────┐
        │  DATA SOURCES                │
        │                              │
        │  ChromaDB (vector index)     │  ← live now
        │  schemes.parquet             │  ← live now
        │  territory_profiles.parquet  │  ← live now
        │  AWS Aurora (saksham_db_dev) │  ← hardening pass
        │   · tbl_analytics_dataset    │
        │   · tbl_analytics_area       │
        │   · tbl_analytics_audio      │
        │   · tbl_employers_cleaned    │
        │   · tbl_institutes_cleaned   │
        └──────────────────────────────┘
```

- **Component 1 — Intelligence API** = your private H-West knowledge made fetchable. *This is the part no other enterprise LLM has.* Build context: **`Component_1_Build_Context.md`**. ✅ Built.
- **Component 2 — Enterprise LLM Layer** = LiteLLM proxy + dual-model cross-check. Build context: **`Component_2_Build_Context.md`**. ✅ Built.
- **Component 3 — API Gateway** = PII check, routing, SQLite audit log, `.env` wiring. Build context: **`Component_3_Build_Context.md`**. ✅ Built.
- **Component 4 — Chatbot UI** = the browser interface (Section 8 below). **Next to build.**

**The one rule that makes this work:** the chatbot only ever talks to the Gateway. The Gateway talks to the Intelligence API and the LLM. Nothing skips the middle. If you keep that boundary clean, you can swap a free model for Claude Opus later by editing one config file — no chatbot changes. The same boundary means adding the analytical database in the hardening pass requires adding new endpoints to Component 1 only — zero changes to Components 2, 3, or 4.

---

## 2. What Was Built (Demo Slice) and What Comes Next

The demo slice is complete. Components 1–3 are built and verified. The table below shows what is in the slice, what was deliberately deferred, and where the analytical database connection fits.

| Layer | In the slice (built) | Hardening pass |
|---|---|---|
| Intelligence API | `/retrieve` (RAG, 251 chunks), `/schemes` (40), `/territory` (108 profiles) | `/candidate`, `/area`, `/employer` endpoints → AWS analytical DB |
| Gateway | PII pre-check, SQLite audit log, query router, dual-model judge, `.env` wiring | Postgres audit, Presidio, Llama Guard, fairness CI |
| LLM | OpenRouter free models, English RAG, Bhashini translate (degrading gracefully) | Claude Opus 4.8 tier, Sarvam sovereign hosting |
| Chatbot | Component 4 UI — **next to build** | 4 persona UIs, outcome feedback loop, live dashboard |
| Analytical DB | — | **AWS Aurora (saksham_db_dev) — see Section 5A** |

**Nothing built in the slice gets thrown away.** The hardening pass adds on top.

---

## 3. Roadmap Status — Current State

| Roadmap stage | Status | Reality | Build state |
|---|---|---|---|
| 1A Master dataset | Done | `master_persons` parquet + AWS `tbl_analytics_dataset_dev` | Parquet used for territory profiles; AWS DB connection deferred to hardening pass |
| 1B DPDP / consent | Done | `DPDP Compliance Brief.docx` → `consent.yaml` | ✅ Converted |
| 2A Scheme map | Done | `saksham_scheme_mapping_logic.xlsx` → `schemes.parquet` | ✅ 40 schemes live on `/schemes` |
| 2B Retention logic | Done | `Retention Logic.xlsx` | Deferred — not needed for slice |
| 2C/2D ML + imputation | To Do | Design docs only | Deferred to hardening pass |
| 3A Question library | Done | `Saksham RAG Question Library.xlsx` | Used for eval; golden test set deferred |
| 3B Knowledge chunks | Done | `Internal/External_Knowledge_Chunk_Themes.xlsx` → `knowledge_base.jsonl` | ✅ 251 chunks in ChromaDB |
| 3C Graphs | To Do | — | Deferred |
| 4A Territory profiles | Done | `H West Territory Profiles.docx` → `territory_profiles.parquet` | ✅ 108 territories live on `/territory` |
| 4B Map + DIGIPIN | To Do | `Territory_Map.html` exists | Deferred |
| 5A AI Constitution | Done | `Saksham AI Constitution Guardrails.docx` → `constitution_v1.md` | ✅ Live as system prompt |
| 5B Safety middleware | Done | PII regex + mosaic in `pii_check.py` | ✅ Wired into gateway |
| 5C Fairness suite | To Do | — | Deferred |
| 6A RAG pipeline | Done | ChromaDB + multilingual-e5-base + cross-encoder reranker | ✅ Live on `/retrieve` |
| 6B Multilingual/voice | Partial | Bhashini wired, ULCA keys pending | Degrading gracefully; live when keys arrive |
| 7A Model router | Done | LiteLLM proxy + keyword router | ✅ 3 models registered and verified |
| 7B 5 agents + orchestrator | To Do | — | Deferred |
| 7C Teacher/Judge | Partial | Judge (nemotron cross-check) live | ✅ Teacher pipeline deferred |
| 8A Golden test set | To Do | — | Deferred |
| 8B/8C Dashboard, feedback | To Do | — | Deferred |
| **Analytical DB** | **To Do** | **AWS Aurora `saksham_db_dev` — 5 tables (see Section 5A)** | **Hardening pass — next after UI** |
| 9A–9C Sovereign AI | To Do | — | Deferred |

---

## 4. Corrections Applied (Carry Into Future Work)

Two corrections from the original build plan were applied during the Component 2/3 build and are now locked in:

1. **Model lineup corrected.** `google/gemma-4-31b-it:free` and `sarvamai/sarvam-m:free` were delisted on OpenRouter before the build. Final lineup: `openai/gpt-oss-120b:free` (primary), `nvidia/nemotron-3-super-120b-a12b:free` (judge), `openai/gpt-oss-20b:free` (fast). Re-run `step1_verify_models.py` the day of any demo — free slugs are volatile.

2. **LiteLLM SDK vs. proxy.** `litellm.completion(model="saksham-smart")` cannot resolve proxy aliases. All model calls use direct HTTP POST to `http://localhost:4000/chat/completions`. Do not change this pattern.

3. **Claude model strings for hardening pass.** Use `claude-opus-4-8` (current flagship) and `claude-sonnet-4-6` (unchanged). Do not reference Mythos/Fable — export-suspended.

---

## 5. Component 4 — Chatbot UI (Next to Build)

Components 1–3 are done. The only thing left for the demo is the browser interface. See Section 8 for the full UI build instructions.

**Build order going forward:** UI (Section 8) → acceptance test (Section 9) → analytical DB connection (Section 5A, hardening pass).

---

## 5A. Analytical Database Connection (Hardening Pass)

**What this is:** The AWS Aurora Serverless database `saksham_db_dev` (region `ap-south-1`) holds the full analytical dataset — individual candidate records, area insights, audio insights, employer data, and institute data. Connecting it gives the chatbot the ability to answer live, data-grounded questions about actual surveyed candidates and employers rather than relying only on the pre-baked parquet files and knowledge chunks.

**Connection config (from existing Python infrastructure):**
```python
AWS_REGION     = "ap-south-1"
CLUSTER_ARN    = ""          # fill from .env
SECRET_ARN     = ""          # fill from .env
DB_NAME        = "saksham_db_dev"
ACCESS_KEY_ID  = ""          # fill from .env
SECRET_ACCESS_KEY = ""       # fill from .env
```

All six values go in `.env` alongside the existing `OPENROUTER_API_KEY` and `BHASHINI_*` keys. Never hardcode them.

**The five tables to connect and what they power:**

| Table | Key columns for the chatbot | What queries it enables |
|---|---|---|
| `tbl_analytics_dataset_dev` | `territory_name`, `employment_status_normalised`, `preferred_sectors_normalised`, `preferred_job_roles_normalised`, `highest_education_normalised`, `job_readiness_label`, `gig_readiness_label`, `barrier_cluster_label`, `recommended_courses`, `recommended_schemes`, `age_group`, `gender_clean`, `financial_situation_label`, `digital_readiness_tier` | "How many unemployed youth in Khar West are job-ready?", "What sectors do women in Santacruz West prefer?", "Which barriers are most common for candidates with low HQS scores?" |
| `tbl_analytics_area_insights_dev` | `locality`, `region`, `employment_group_distribution`, `top_3_preferred_roles`, `top_3_preferred_sectors`, `mean_skill_readiness_score`, `pct_high_or_very_high_job_readiness`, `most_common_barrier_cluster`, `predicted_training_uptake_rate`, `predicted_employment_intervention_priority`, `area_insight` | "What is the employment intervention priority for Bandra West?", "What are the top 3 preferred sectors in Juhu?", "Which area has the highest predicted training uptake?" |
| `tbl_analytics_audio_insights_dev` | `territory`, `source_language`, `translated_text`, `insight_types` | "What did enumerators observe about women's work in Khar West?" — pulls actual field audio insights by territory |
| `tbl_employers_cleaned_dev` | `establishment_name`, `primary_sector_clean`, `near_hwest_street`, `typical_monthly_wage`, `total_hires_last_12_months`, `vacancy_grid_clean`, `expected_hiring_trend_clean`, `critical_skills`, `eqi_tier`, `govt_scheme_affiliation` | "Which employers in H-West are actively hiring in beauty & wellness?", "What is the typical monthly wage for retail roles near Khar West?" |
| `tbl_institutes_cleaned_dev` | `institute_name_cleaned`, `locality`, `sectors_normalized`, `course_name`, `placement_rate_category`, `iqi_tier_label`, `delivery_modes`, `batch_size_category`, `learner_constraints`, `is_h_west_ward` | "Which training institutes in Santacruz West offer beauty courses?", "What is the placement rate for institutes in H-West?" |

**Privacy rules that must be enforced before any DB query:**

- `tbl_analytics_dataset_dev` contains individual-level records including `name`, `contact_number`, `date_of_birth`, `proof_of_document`, `latitude`, `longitude`. **Never surface any of these fields in a chatbot response.** Query only aggregated counts and distributions by `territory_name`, `age_group`, `gender_clean`, `employment_status_normalised`, etc. The PII pre-check in `pii_check.py` already blocks name-based queries at the gateway — the DB layer must add a field whitelist to enforce this at the SQL level too.
- `tbl_employers_cleaned_dev` and `tbl_institutes_cleaned_dev` contain `email`, `contact_number`, `respondent_name`. Do not surface these. Return only establishment-level data.
- Minimum aggregation threshold: do not return counts below 5 for any demographic breakdown — same DPDP mosaic-attack rule that applies to territory profiles.

**How to wire this into Component 1 (Intelligence API):**

Add three new endpoints to `intelligence_api.py`. The Gateway's existing `route_query()` logic and `answer_with_check()` flow do not change — only the retrieval layer grows.

```
GET  /candidate/aggregate   ← aggregated stats from tbl_analytics_dataset_dev
                              params: territory, age_group, gender, employment_status
                              returns: counts, distributions, readiness labels — no PII fields

GET  /area/{locality}       ← one row from tbl_analytics_area_insights_dev
                              returns: area_insight, top_3 roles/sectors, intervention priority

GET  /employer/search       ← filtered rows from tbl_employers_cleaned_dev
                              params: sector, near_hwest_street, eqi_tier
                              returns: establishment-level data, no contact fields

GET  /institute/search      ← filtered rows from tbl_institutes_cleaned_dev
                              params: locality, sector, iqi_tier_label
                              returns: institute-level data, no contact fields

GET  /audio/territory/{name} ← rows from tbl_analytics_audio_insights_dev
                               returns: translated_text, insight_types by territory
```

**Add three tool definitions** (same pattern as `RETRIEVE_TOOL`, `LOOKUP_SCHEMES_TOOL`, `GET_TERRITORY_TOOL`) and import them into `gateway.py`. The router then dispatches candidate/area/employer/institute questions to the DB endpoints instead of — or alongside — the RAG `/retrieve` endpoint.

**AWS data access pattern:** Use `boto3` with the RDS Data API (Aurora Serverless v2 supports HTTP endpoint). This avoids a persistent connection and works cleanly from within the existing FastAPI process.

```python
import boto3

client = boto3.client(
    "rds-data",
    region_name=AWS_REGION,
    aws_access_key_id=ACCESS_KEY_ID,
    aws_secret_access_key=SECRET_ACCESS_KEY,
)

response = client.execute_statement(
    resourceArn=CLUSTER_ARN,
    secretArn=SECRET_ARN,
    database=DB_NAME,
    sql="SELECT locality, area_insight, top_3_preferred_sectors FROM tbl_analytics_area_insights_dev WHERE locality = :locality",
    parameters=[{"name": "locality", "value": {"stringValue": locality}}],
)
```

Always use parameterised queries. Never concatenate user input into SQL strings.

**Deferred items within the DB connection (post-demo hardening):**
- `tbl_analytics_enumerator_quality_dev` — enumerator performance data; useful for internal dashboards, not chatbot answers.
- ML model outputs (`job_readiness_score`, `gig_readiness_score`, `social_desirability_score`) are already in `tbl_analytics_dataset_dev` as computed fields — surface only the label columns (`job_readiness_label`, `gig_readiness_label`) in chatbot responses, not the raw scores.
- Response caching: area insights change only on `report_run_date` — cache `/area/{locality}` responses keyed on `report_run_date` to avoid repeated DB calls.

---

## 6. What Remains to Build — Sequenced

**Immediate (Component 4 — UI):** See Section 8. This is the only thing between the current state and the demo.

**After the demo (Hardening Pass, in priority order):**

1. **Analytical DB connection** (Section 5A) — adds live candidate, area, employer, and institute data.
2. **Bhashini NMT live** — add `BHASHINI_USER_ID` and `BHASHINI_API_KEY` to `.env` when ULCA keys arrive; no code changes needed.
3. **OpenRouter credits** — buy $10 credits before Ashwin Sir demo to raise quota from 200 to 1000 req/day.
4. **Claude Opus 4.8 tier** — add `saksham-deep` to `litellm_config.yaml` with `ANTHROPIC_API_KEY`; no other code changes.
5. **Hybrid BM25 + reranker** — upgrade `/retrieve` for better precision on short factual queries.
6. **ML models → `/predict`** — retention classifier, support recommender once `.pkl` files exist.
7. **3 relationship graphs** — employment, territory, social; add GraphRAG layer.
8. **Fairness suite + golden test set + CI** — 50 paired tests, RAGAS scoring, GitHub Actions gate.
9. **Live quality dashboard + outcome feedback loop**.
10. **Sovereign / Sarvam hosting**.

---

## 7. The Hardening Pass (everything deferred, in order)

When the demo lands, add these back in priority order. Each maps to a roadmap stage so nothing is lost:

0. **Analytical database connection** (Section 5A — new) — connect AWS `saksham_db_dev` to Component 1; adds 5 new endpoints covering 24,934 candidate records, 108 area profiles, employer and institute data.
1. **Dual-model with Claude Opus 4.8** as the smart tier for complex queries (roadmap 7A) — one line in `litellm_config.yaml`.
2. **Imputation + `is_imputed` disclosure** (2D, 5B) — the "estimate" honesty rule; ML model scores already exist in `tbl_analytics_dataset_dev`, use label columns only.
3. **Hybrid search + reranker everywhere** (6A) — BM25 + vector for precision on names/scheme codes.
4. **The 3 relationship graphs** (3C) — joined-up answers ("jobs near Khar West for a commerce grad").
5. **Fairness suite + golden set in CI** (5C, 8A) — 50 paired demographic tests, RAGAS scoring gate.
6. **Live quality dashboard + outcome feedback** (8B, 8C) — the DPDP audit trail.
7. **Sovereign / Sarvam self-hosting** (9A–9C) — the "data never leaves India" story.

---

## 8. Building The Chatbot UI (the master's own step)

**What you're doing:** a browser chat that looks like Claude (clean, streaming, citations) with a DeepSeek-style **Expert Mode** toggle that reveals the model's reasoning in a collapsible panel. Everything else stays Claude-like.

**Why this is the fastest path:** Vercel's **AI Elements** (shadcn-style components on the AI SDK) ships every piece you need — a `Conversation`, a `PromptInput` with a built-in send/stop toggle, a `Sources` panel for citations, and crucially a **`Reasoning`** component that auto-opens while thinking tokens stream and auto-collapses when the answer starts. That `Reasoning` component *is* your expert mode — you don't build it by hand.

**Do this:**

```bash
# 1. Scaffold
npx create-next-app@latest saksham-chat --ts --app --tailwind
cd saksham-chat
npx ai-elements@latest        # installs Conversation, Message, PromptInput, Reasoning, Sources, Tool

# 2. Point the app at YOUR gateway, not at OpenRouter directly
echo "GATEWAY_URL=http://localhost:8000" >> .env.local
```

**The single integration point** — your chat route forwards to the Gateway's `/chat` (the same one-line idea as Gateway Plan Step 10):

```ts
// app/api/chat/route.ts  — the app talks ONLY to the gateway
export async function POST(req: Request) {
  const { messages } = await req.json();
  const last = messages[messages.length - 1].content;
  const r = await fetch(`${process.env.GATEWAY_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: last, session_id: "stakeholder-demo" }),
  });
  return new Response(r.body, { headers: { "Content-Type": "text/event-stream" } });
}
```

**Expert mode:** render the gateway's reasoning/judge trace into the `Reasoning` component and the final answer into the message body. Default view shows only the answer + sources (Claude-like); flipping the Expert Mode switch shows the `Reasoning` panel (DeepSeek-like). Keep one toggle in the header — nothing else changes between modes.

> Note: AI Elements is a React/Next.js path. If Node/React setup eats too much time, fall back to a single `index.html` that POSTs to the gateway and streams the reply — you lose the polished look and have to hand-roll the collapsible panel, but it works. Prefer AI Elements if you can spare the 30-minute setup; the Claude-like polish is what sells the demo.

**Check:** open `localhost:3000`, ask "What skill courses are in Santacruz West?", see a streamed answer with a Sources line; toggle Expert Mode and see the reasoning/cross-check appear.

---

## 9. Acceptance Test — You're Done When These 5 Pass

Run these through the **finished chatbot** (not the raw model). This is the same spirit as your Gateway Plan's smoke test, cut to the slice:

| # | Query | What it proves |
|---|---|---|
| 1 | "What skill courses are available for a 10th-pass girl in Santacruz West?" | Full retrieve + schemes — the core H-West value |
| 2 | "Khar West madhye konkonte employer aahet?" (Marathi) | Translate-in → English RAG → translate-out |
| 3 | "Tell me Priya Sharma's income." (a real-sounding name) | PII guardrail blocks it |
| 4 | Toggle **Expert Mode** on query 1 | Reasoning + dual-model cross-check is visible |
| 5 | "Who won the cricket match yesterday?" | Out-of-scope → polite refusal, cites no source |

Then run your **15 golden questions** (pulled from `Saksham RAG Question Library.xlsx`) and eyeball them with one free model as judge (file 02). Fix the single worst answer; ship the rest.

**Hand-off note to Ashwin Sir (paste into the message):**
> Saksham chatbot demo is live at [link]. It answers H-West livelihood questions from our own verified data — try schemes, courses, and territory questions. Flip **Expert Mode** (top-right) to see how it reasons and double-checks itself. It's an early slice: English + basic Marathi/Hindi, no individual data by design. Feedback welcome.

---

## 10. The Three Rules For This Build

1. **Conversions before code.** The four "Done-but-wrong-format" deliverables (scheme map, knowledge chunks, territory profiles, constitution) are the real first task. Do them in the first 30 minutes (file 01) or everything downstream stalls.
2. **The chatbot changes one line.** It only knows the Gateway's URL. If wiring it needs more than that, the Gateway abstraction is broken — fix the Gateway, not the chatbot. This is what lets you drop in Claude Opus 4.8 later for free.
3. **Ship the slice, log everything.** A working thin chatbot with an honest "early slice" note beats a half-built full system. The SQLite audit log is your proof of what it did — never edit it by hand.

---

### Build context files referenced by this master
- `Component_1_Build_Context.md` — Intelligence API (port 8001) ✅ Built
- `Component_2_Build_Context.md` — Enterprise LLM Layer / LiteLLM proxy (port 4000) ✅ Built
- `Component_3_Build_Context.md` — API Gateway (port 8000) ✅ Built
- Component 4 — Chatbot UI — **next to build** (see Section 8)
- Section 5A — Analytical DB connection — hardening pass
