# Saksham Master Ontology Engine — Build Context & Documentation
## Ontology Track (Steps 1–6) · Sessions: 12–13 July 2026 · H/West Ward, Mumbai Suburban

---

## 1. What This Track Built

The **Ontology Engine** — the implementation of `Saksham_Intelligence_Ontology_v0_2`
(§3–§9) as a deterministic planning layer inside the Gateway. The ontology plans,
the LLM only writes.

```
question → PII check → translate
   → [resolver]    gazetteer lookup, fuzzy match, OOF guard      (v0.2 §3.3)
   → [classifier]  decompose → Action×Subject×domain, persona     (v0.2 §5–6)
   → [engine]      playbook → ordered evidence plan → execute     (v0.2 §7–8)
   → [llm_layer]   Response Contract draft → judge → gate         (v0.2 §9)
   → translate back → audit_log + ontology_plan_log
```

**Prime directive implemented:** answer everything livelihood-related with declared
confidence (G1 grounded / G2 modelled / I1 inferred / F1 declared fallback);
refusal (R1) only for genuinely out-of-scope queries — and R1 costs zero LLM calls.

---

## 2. Session Log

| Step | Date | Delivered | Gate result |
|---|---|---|---|
| 0 — Plan + ontology data pack | 12 Jul | `Saksham_Ontology_Build_Plan_v1.md`; `ontology/data/{entities,relations,intents,playbooks,doc_tiers}.yaml` | YAML loads validated |
| 1 — Ground-truth dump | 12 Jul | `ontology/build/dump_inputs.py` → `ontology_inputs_dump.json` | All 5 sections OK incl. Aurora |
| 2 — Gazetteer + resolver | 12–13 Jul | `build_gazetteer.py` → `gazetteer.json` (513 entries, 134 area localities); `resolver.py`; `test_resolver.py` | **GATE PASSED** — 20 probes + multi-location + binding plan |
| 3 — Tier A refresh | 13 Jul | `tier_a_snapshot_chunks.jsonl` (39 chunks); `ingest_tier_a.py` | ChromaDB 251 → 290; probe returns Collector headline |
| 4 — Engine + wiring | 13 Jul | `engine.py`, `classifier.py`, `plan_audit.py`, `test_engine.py`; **replaced** `gateway.py`; **fixed** `endpoints/db_analytics.py` | **GATE PASSED** — 7 plan cases + 9 assembly checks; live probes verified |
| 5 — Synthesis contract | 13 Jul | **replaced** `llm_layer.py` (Response Contract prompt, judge exemptions, fallback shipping, 90s timeouts, retry-once patch) | Verified via live /chat probes |
| 6 — Regression + golden set | 13 Jul | `tests/golden_set_v1.json` (frozen), `tests/run_golden_tests.py`, `check_vocab.py`, this document | Offline: 18/22 + 4 waived · **Live: 22/22 PASS, 0 waived** (golden_report_20260713_050424); waivers cleared → golden v1.1 |
| 6b — Vocab patch | 13 Jul | `db_analytics.py` v3 (real label vocabulary + latest-row-per-candidate), engine numeric age filters, extended `check_vocab.py` | Engine gate re-passed; live verification pending |

---

## 3. Regression Outcome (22-question Ashwin set)

Before the track: ~9/22 substantive answers; Category B mostly refused; Category C
flat-refused. After (`saksham_test_results_20260713_004943.json`):

- **19/22 substantive answers.** Category C now behaves per spec: Q7 (drug usage)
  pivots to evidenced vulnerability with disclosure; Q10 (complaints) says honestly
  what the data does not capture; Q12 (EV) ships a declared proxy inference;
  Q15 (10-year AI map) gives a labelled scenario; Q21 (attrition) states the gap,
  then reasons from leaving-reasons evidence.
- **Q2 (Gazdhar Bandh)** — the original flagship failure — returns an area-profile-
  grounded programme recommendation with course timeline. `Gazdhar Bandh` is a
  real locality row in the area-insights table (`candidates_surveyed=3451`,
  latest run); every attested misspelling (Gazdher/Gazdar/Gajdhar Ba(a)ndh)
  resolves to it.
- **R1** fires instantly on out-of-scope (political sentiment) with the exact
  ontology wording and no LLM call.
- **Q5, Q18, Q19** initially refused (empty-draft / CoT-leak guard path); the
  retry-once patch fixed all three — confirmed by the live golden run of
  13 Jul 2026: **22/22 PASS, 0 waived, 0 hard failures**. All waivers cleared
  (golden set v1.1). Track target state reached.

---

## 4. Data-Correctness Fixes (verified against live Aurora)

| Bug | Impact | Fix |
|---|---|---|
| `tbl_analytics_area_insights_dev`: ~6 report runs per locality (804 rows ≈ 134 localities); `/db/area` used `LIMIT 1` unordered | Stale/arbitrary run served | `ORDER BY report_run_date DESC`; region fallback now aggregates `DISTINCT ON (locality)` latest rows (was summing ~6×) |
| `tbl_analytics_dataset_dev`: 153,325 rows over multiple loads | `/db/candidate/aggregate` counts inflated ~3.4× | `COUNT(DISTINCT candidate_id)` everywhere; `count_basis` field added |
| Institute `locality` NULL for all rows | locality filter returns nothing | Engine never filters institutes by locality (sector only) |
| Employer `near_hwest_street` NULL 906/996 | locality filter unreliable | Sector is the primary employer filter |

**Vocabulary findings (check_vocab.py, 13 Jul) and the v3 patch:**
- 153,325 rows / 26,436 distinct candidate_ids, all rows carry IDs → ~5.8 loads
  per candidate. Per-label counts summed above the distinct base, proving label
  values CHANGE across loads → aggregation now runs on the **latest row per
  candidate** (`DISTINCT ON (candidate_id) ... ORDER BY report_run_date DESC`),
  giving current-state counts.
- Real label vocab bound in: job readiness (Very Low/Low/Moderate/High — 2,400
  High), gig readiness (Not Ready/Somewhat Ready 3,321/Ready with Support 157),
  financial_situation_label is a behavioural-awareness taxonomy (Aware and
  Stable/Striving/Struggling/Resigned), while surplus/deficit lives in
  `financial_constraint_level` (matched via LIKE %critical/%marginal/%deficit/
  %surplus for robustness). New summary fields: moderate_or_high_job_ready,
  gig_ready_with_support, gig_somewhat_ready, financially_strained,
  financially_stable, financially_aware_struggling, homemaker_count.
- `age_group` holds lifecycle labels (Youth Entry/Early Career/Establishing/
  Mid-Career/Experienced), not numeric bands → the endpoint gained
  `age_min`/`age_max` numeric filters on `age_calculated`, and the engine now
  extracts numeric ranges ("women aged 18-25" → age_min=18&age_max=25;
  "youth" → 18-25).
- 26,436 vs 44,982 (Collector): the analytics dataset holds the processed
  subset; responses now carry a `base_note` saying so, and the Tier A chunks
  carry the authoritative headline for reconciliation.

---

## 5. File Map (final state of the track)

```
saksham/
├── gateway.py                     REPLACED — ontology engine wired; /plan_log; R1 short-circuit
├── llm_layer.py                   REPLACED — Response Contract; judge exemptions; fallback shipping; retry-once
├── endpoints/db_analytics.py      REPLACED — dedup fixes (latest-run, DISTINCT candidate_id)
├── ontology/
│   ├── data/  entities.yaml · relations.yaml · intents.yaml · playbooks.yaml
│   │          doc_tiers.yaml · gazetteer.json (regenerable)
│   ├── resolver.py · classifier.py · engine.py · plan_audit.py
│   ├── test_resolver.py · test_engine.py
│   └── build/ dump_inputs.py · build_gazetteer.py · ingest_tier_a.py · check_vocab.py
├── knowledge/ knowledge_base.jsonl (290) · tier_a_snapshot_chunks.jsonl (39)
└── tests/     golden_set_v1.json · run_golden_tests.py
Backups: gateway_v1.bak · llm_layer_v1.bak · endpoints/db_analytics_v1.bak
```

---

## 6. Standing Gates (run before every demo / after every change)

```powershell
python -m ontology.test_resolver        # locality resolution (offline)
python -m ontology.test_engine          # intent + plan + assembly (offline)
python tests\run_golden_tests.py        # 22-question behavioural gate (live, ~12-15 min)
# offline re-score of any harness output:
python tests\run_golden_tests.py --from-file saksham_test_results_<ts>.json
```

Golden-set principle: checks assert **behaviour** (answer vs refusal, evidence
keywords, disclosure language, no chunk-ID/boilerplate/CoT leakage) — never exact
wording, so model swaps don't break it. Waivers document known issues and are
removed when fixed; the gate fails only on non-waived failures.

---

## 7. Open Items / Next Track

1. ~~Re-run Q5/Q18/Q19~~ **DONE** — 22/22, waivers cleared (golden v1.1).
2. ~~Label vocab patch~~ **SHIPPED** (db_analytics v3) — verify live: ward
   aggregate should show financially_strained/gig fields > 0 and
   `age_min=18&age_max=25` should return a plausible youth count.
3. **EV/projection scaffold refinement** — anchor interest projections to Tier A
   sector-preference counts (IT-ITeS 2,617; Electronics 2,109-class figures)
   instead of the single high_digital proxy the model currently favours.
4. **Q1-class area rankings** — "which area has the largest X gap" wants a
   locality-ranked aggregation endpoint (natural part of 8B dashboard work).
5. **Claude model swap** (planned all along): add `saksham-deep` to
   `litellm_config.yaml` with `ANTHROPIC_API_KEY`; no code changes — the
   Response Contract prompt and golden gate carry over unchanged.
6. Roadmap continuation: 6A hybrid BM25, 5C fairness suite, 2C/2D real models
   (retiring the I1 fallbacks to G2), 3C graph materialisation from
   `relations.yaml`, 8B/8C dashboard + feedback loop.

---

*Document prepared: 13 July 2026 · Sapio Analytica Pvt. Ltd. for H/West Ward DSDEEGC, Mumbai Suburban*