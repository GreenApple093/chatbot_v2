# Saksham Chatbot — Architecture Deep-Dive & Improvement Roadmap

*Compiled 23 Jul 2026 from a full codebase review of `/home/greenapple/sapio/chatbot_v2`.
Written for a new maintainer who inherited the system.*

---

## 1. What this system is

Saksham is a **grounded livelihood-intelligence chatbot** for H-West Ward, Mumbai
(Maharashtra government / Sapio Analytica). It answers questions about government
schemes, jobs, skills, and micro-locality (territory) survey data.

**Core design philosophy:** the LLM is never trusted to know facts. A deterministic
pipeline fetches evidence first; the LLM only rephrases that evidence, and a second
LLM ("judge") verifies the draft is grounded in it. Every step is logged and
replayable — auditability is a first-class feature because this is a government tool.

---

## 2. The four services

```
Browser ──► Frontend (Next.js, :3000)          saksham-chat/
                │ POST /chat
                ▼
            Gateway (FastAPI, :8000)           API/saksham/gateway.py
                │                                 - PII regex pre-check
                │                                 - Sarvam AI translation (mr/hi)
                │                                 - ontology engine orchestration
                │                                 - SQLite audit logging
       ┌────────┴────────┐
       ▼                 ▼
Intelligence API     LiteLLM proxy
(FastAPI, :8001)     (:4000)
API/saksham/         gateway/config/litellm_config.yaml
intelligence_api.py     - saksham-fast  → claude-haiku-4-5   (drafts)
   - RAG (ChromaDB)     - saksham-judge → claude-haiku-4-5   (grounding check)
   - parquet lookups    - saksham-smart → claude-sonnet-5    (EXP/RCM/CMP intents)
   - Aurora analytics
```

| Service | Port | Start command | Health check |
|---|---|---|---|
| Intelligence API | 8001 | `python intelligence_api.py` | `curl :8001/health` |
| LiteLLM proxy | 4000 | `litellm --config gateway/config/litellm_config.yaml --port 4000` | `curl :4000/health/liveliness` |
| Gateway | 8000 | `python gateway.py` | `curl :8000/health` |
| Frontend | 3000 | `npm run dev` (in `saksham-chat/`) | `curl -I :3000` |

One-command orchestration: `API/saksham/start_all.sh` / `stop_all.sh`
(logs and PID files in `API/saksham/logs/`).

Python env: `.venv-linux` (the checked-in `.venv311` is a Windows venv — unusable on Linux).

---

## 3. The query pipeline (Ontology Engine)

Everything interesting lives in `API/saksham/ontology/engine.py`. A query flows:

### 3.1 Locality resolution (gazetteer)
`ontology/data/gazetteer.json` (v0.2, **513 entries**) maps place names —
neighbourhoods, slum colloquial names, pincodes of Bandra/Khar/Santacruz — to
territory codes. Matching is fuzzy (rapidfuzz). 100 entries are territory-level;
67 carry a `region` field. Example: "jobs near Golibar" → territory code(s).

### 3.2 Intent classification (deterministic, zero LLM)
`ontology/data/intents.yaml` defines an **Action.Subject taxonomy** scored with
keywords/regex. Design rule from the source ontology doc: *"match to the nearest,
even if matching is not perfect — nothing is left unclassified."* No LLM call,
no rate-limit cost, fully explainable.

### 3.3 Evidence plan (playbooks)
`ontology/data/playbooks.yaml` holds one recipe per Action code: an ordered list
of evidence-gathering steps with `when` conditions. The engine turns intent +
localities into a concrete `_Plan` of API calls, each tagged with a
**confidence tier**:

| Tier | Meaning |
|---|---|
| G1 | Verified survey data (highest) |
| G2 | Internal analytical documents |
| I1 | Institutional / official external sources |
| F1 | Forecast / projection sources |
| R1 | General reference (lowest) |

Tier assignment comes from `ontology/data/doc_tiers.yaml`, which registers every
knowledge source with its authority level.

### 3.4 Execution
The engine executes steps against the Intelligence API, collecting evidence
chunks. Two resilience mechanisms added Jul 2026 (this review):

- **`skip_if_group_ok` runtime fallback:** territory-parquet steps are planned
  *alongside* Aurora (`db_area`) steps and only skipped if the Aurora step
  actually returned data at runtime. Previously they were dropped at plan time,
  so an Aurora outage blacked out location evidence for ~67% of territories.
- **Territory roster path:** `_TERRITORY_ROSTER_RX` detects "list/all/how many
  territories" queries and adds a `territory_list` step backed by the new
  `GET /territories` endpoint (`endpoints/lookups.py`), emitting all 108
  territories grouped by sub-ward with exact counts and a no-recount
  instruction so the LLM cannot miscount.

### 3.5 Draft → Judge (llm_layer.py)
- **Draft:** `saksham-fast` (or `saksham-smart` for explain/recommend/compare
  intents) writes an answer using *only* the evidence chunks + the behavioral
  rules in `gateway/config/constitution_v1.md`.
- **Judge:** `saksham-judge` checks the draft against the evidence and returns
  `grounded: true/false`. Ungrounded drafts are caught before reaching the user.

### 3.6 Logging
- Every plan + execution outcome → plan-log table (`ontology/plan_audit.py`),
  readable at `GET /plan_log`. **This is the #1 debugging tool.**
- Every chat turn / block / feedback → `gateway/saksham_audit.sqlite`
  (`gateway/audit.py`), readable at `GET /audit` (marked "demo only" in code).

### Debugging recipe for a wrong answer
1. Reproduce the question, then `curl :8000/plan_log`.
2. Relevant data **never planned** → gap in `gazetteer.json` / `intents.yaml` /
   `playbooks.yaml` / `engine.py` (this was the roster bug).
3. **Planned but step failed** → `logs/intelligence_api.log` (this was the Aurora bug).
4. **Evidence fetched but answer wrong** → prompt/judge issue in `llm_layer.py` (rare).

---

## 4. Data assets on disk (the complete inventory)

```
API/saksham/
├── data/
│   ├── schemes.parquet             40 govt schemes (eligibility, benefits, docs)
│   └── territory_profiles.parquet  108 territory survey profiles ("territory-2026-06" export)
├── knowledge/
│   ├── knowledge_base.jsonl        290 curated chunks — the RAG source of truth
│   └── tier_a_snapshot_chunks.jsonl  highest-authority subset
├── vectordb/chroma/                3.5 MB ChromaDB — the 290 chunks pre-embedded
├── ontology/data/                  the "knowledge graph as config" (see §5)
├── gateway/
│   ├── saksham_audit.sqlite        chat audit trail (SENSITIVE — real conversations)
│   └── config/
│       ├── constitution_v1.md      LLM behavioral rules / system prompt
│       └── litellm_config.yaml     model routing
└── tests/
    ├── golden_set_v1.json          regression suite (paid Claude calls to run)
    └── golden_report_2026-07-13*.json  last runs — PRE-DATE the Jul-23 fixes
```

Also outside the repo: embedding models cached in `~/.cache/huggingface/`
(`intfloat/multilingual-e5-base` embedder, `ms-marco-MiniLM-L-6-v2` reranker) —
downloaded once, then fully offline.

**Knowledge-base profile (from the jsonl metadata):** fields include `theme`,
`source`, `confidence`, `geography`, `language`, `last_updated`. Top themes:
Assessment & Career Guidance (16), Beneficiary Registration & Profiling (15),
Resident Census (10). Largest single source: the Milestone-4 Snapshot Report
(33 chunks). External sources include WEF, OECD, NSDC.

**⚠ Two copies of knowledge exist:** editing `knowledge_base.jsonl` does NOT
update `vectordb/chroma` — the index must be re-ingested or the bot silently
answers from the stale version.

---

## 5. "Knowledge graph" — what exists vs. what was planned

There is **no graph database**. The "graph" is six hand-written config files in
`ontology/data/` that the engine walks at query time:

| File | Role | Graph analogue |
|---|---|---|
| `entities.yaml` | candidate, household, employer, scheme, territory… mapped to real DB columns | **nodes** |
| `relations.yaml` | lives_in / employed_by / eligible_for + causal reasoning chains | **edges** |
| `gazetteer.json` | 513 places → territory codes (fuzzy matched) | geography layer |
| `intents.yaml` | Action.Subject question taxonomy | query classifier |
| `playbooks.yaml` | per-intent evidence recipes | traversal plans |
| `doc_tiers.yaml` | source-authority registry | trust weights |

`relations.yaml`'s own header calls itself *"the seed of roadmap item 3C
(relationship graphs)"* — i.e. the original author planned a real relationship
graph as a later phase and encoded the schema for it. The YAML engine is the
scaffolding; the graph was intended to grow from it.

**Assessment:** at current scale (1 ward, 108 territories, 40 schemes) this
design is correct — auditable, deterministic, zero-hallucination planning.
It cracks at multi-ward scale: hand-maintained gazetteer, regex intents, and no
multi-hop reasoning (e.g. territory→employer→sector→scheme joins). Aurora was
meant to be the relational backbone for exactly those joins.

---

## 6. Databases

| Store | Tech | Status | Contents |
|---|---|---|---|
| Aurora Serverless (ap-south-1) | boto3 RDS Data API (`endpoints/db_analytics.py`) | ❌ **DEAD locally** | live records: employer search, institute search, on-the-fly ward aggregates. Parameterized SQL, MIN_AGGREGATION=5 privacy floor |
| Parquet snapshots | pandas | ✅ | June-2026 exports of the same data |
| ChromaDB | sqlite-backed vector store | ✅ | 290 embedded KB chunks |
| `saksham_audit.sqlite` | SQLite | ✅ | chat audit trail |
| plan-log table | SQLite | ✅ | plan/execution audit |

**Aurora root cause (proven 22 Jul):** IAM user `sapio-rds` (account 963324162652)
lacks `secretsmanager:GetSecretValue` on the cluster secret
(`rds!cluster-a5ed5f30-…`). Credentials are valid (`sts get_caller_identity`
succeeds); the deny is an explicit "no identity-based policy allows" from
Secrets Manager. **Not fixable locally** — an AWS admin must grant
`secretsmanager:GetSecretValue` + `rds-data:ExecuteStatement`/`BatchExecuteStatement`.
Until then: employer/institute search and live aggregates return nothing
(gracefully, post-fix).

---

## 7. Current status scorecard (23 Jul 2026)

### Working (verified end-to-end)
- All 4 services boot & interoperate; `start_all.sh`/`stop_all.sh` orchestration
- RAG retrieval + reranking; scheme & territory parquet lookups
- Draft+judge flow with grounded answers; translation; PII check; audit logs
- Aurora-outage territory fallback (fixed this review)
- Full territory roster queries — all 108 territories enumerated (fixed this review)

### Broken
- Aurora / everything behind it (IAM — see §6)
- Data inconsistency: KB prose says **105** AI-demarcated territories, parquet has **108** rows — data team must rule which is canonical

### Working but must fix before any public exposure
- **No auth** on `/chat`, `/audit`, `/plan_log`, `/feedback` (audit endpoint self-describes as "demo only")
- **Live secrets** in `API/saksham/.env`; **hardcoded OpenRouter key committed** at
  `API/documentation/02_Enterprise_LLM_Layer_Build/Step 1/step1_verify_models.py:8` → rotate + scrub
- No rate limiting; PII detection is regex-only
- `documentation/` is partially stale vs. code — trust the code
- Golden-set reports are from 13 Jul (pre-fixes) — re-run for a current baseline

---

## 8. Improvement roadmap

### Phase 0 — Stabilize (days) · *do first, no architecture changes*
1. **Aurora IAM** — get the admin to grant the two permissions (§6). Single biggest capability unlock; ~third of the designed system is dark without it.
2. **Re-run the golden set** (`tests/run_golden_tests.py`) for a post-fix accuracy baseline; triage every failure via `/plan_log`.
3. **Resolve 105 vs 108** with the data team; fix whichever source is wrong.
4. **Rotate + scrub committed secrets**; move `.env` handling to a secrets manager or at minimum out of the repo tree.
5. **Add auth** (even a static bearer token) to all gateway endpoints; remove/gate `/audit`.

### Phase 1 — Systematize (weeks) · *same architecture, scalable maintenance*
6. **Generate the ontology instead of hand-writing it**: build gazetteer from census/geo locality lists, entities from the DB schema. Kills the whack-a-mole coverage-gap problem.
7. **Automated KB re-ingestion**: one script from `knowledge_base.jsonl` → ChromaDB, with a version stamp checked at API startup (kills the silent-staleness trap).
8. **Data refresh pipeline** for the parquet snapshots (currently frozen at June 2026).
9. **Expand the golden set** with real user questions from `saksham_audit.sqlite`; wire it into CI as a regression gate.
10. **Harden intents**: keep regex as the fast path, add an LLM-fallback classifier for queries the regex scores poorly — logged so new patterns feed back into the YAML.

### Phase 2 — Compose (1–2 months) · *light up relational reasoning*
11. **Use Aurora as the first "graph"**: 90% of imagined multi-hop questions (territory→employer→sector→scheme) are SQL joins over existing foreign keys. Add playbook steps that express these joins.
12. **Answer-quality telemetry**: judge verdicts + user feedback dashboards; track grounded-rate over time.
13. **Marathi/Hindi quality pass**: golden-set variants in both languages through the Sarvam translation path.

### Phase 3 — Scale (multi-ward rollout) · *when the question shapes demand it*
14. **Real knowledge graph** (Neo4j or similar), schema seeded from `relations.yaml` exactly as the original author intended ("roadmap item 3C"). Justified when you have cross-ward entity resolution, thousands of localities, and genuinely graph-shaped questions (paths, similarity, communities).
15. Multi-ward gazetteer generation, per-ward data partitioning, proper deployment (containers, TLS, real auth/rate limits, monitoring).

**Ordering rationale:** accuracy today is blocked by the dead database, coverage
gaps, and stale snapshots — not by the absence of a graph. The YAML engine is
what makes answers auditable; the graph is the scale play. Do them in this order
and you keep both properties.
