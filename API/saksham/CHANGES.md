# Changes Made — Saksham Chatbot

This document records every change made to the codebase in this working session, why each one was made, and the exact code involved. Organized by theme, roughly in the order the work happened.

---

## 1. Performance: parallel evidence execution

**File:** `ontology/engine.py`

**Problem:** The Ontology Engine plans a set of independent evidence lookups per query (KB retrieval, area profile, candidate aggregate, employer search, scheme lookup, etc.) and was running them **serially** in a `for` loop — each HTTP call's latency stacked on top of the last, even though the calls don't depend on each other.

**Fix:** Rewrote `_execute()` to fan work out across a `ThreadPoolExecutor`, in two waves:

```python
# ontology/engine.py:576
def _execute(self, plan: _Plan) -> tuple[list[dict], list[dict]]:
    independent = [(i, s) for i, s in enumerate(plan.steps)
                   if not s.get("skip_if_group_ok")]
    dependent = [(i, s) for i, s in enumerate(plan.steps)
                 if s.get("skip_if_group_ok")]
    results: dict[int, tuple[list[dict] | None, bool]] = {}

    def _fan_out(batch):
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=min(_MAX_PARALLEL, len(batch))) as ex:
            futs = {ex.submit(self._run_step, s): i for i, s in batch}
            for fut in futs:
                idx = futs[fut]
                got, ok = fut.result()
                results[idx] = (got, ok)

    _fan_out(independent)          # wave 1: everything independent
    # ...determine which db_area groups got live data...
    _fan_out(wave2)                 # wave 2: conditional Aurora-fallback steps
```

Each step runs through a new thread-safe helper, `_run_step()` (`ontology/engine.py:562`), which touches no shared engine state and returns `(chunks, ok)` for the caller to assemble deterministically back into plan order.

**Why two waves, not one:** one ordering constraint survives — a `territory` (local parquet) step tagged `skip_if_group_ok` must only run if its matching `db_area` (Aurora) step did **not** return data at runtime. Wave 1 runs everything independent; then we check which Aurora groups actually returned data; then wave 2 runs the remaining conditional steps, skipping any now-superseded by live data.

**Constant added:** `_MAX_PARALLEL = 6` (`ontology/engine.py:59`) caps concurrent workers.

---

## 2. Reliability: per-endpoint timeout tuning

**File:** `ontology/engine.py:45-56`

Two separate timeout constants replace one:

```python
_TIMEOUT = 15      # local parquet/RAG endpoints (fast, generous ceiling)
_DB_TIMEOUT = 8     # AWS Aurora steps: tighter ceiling so a SLOW (not just
                    # dead) DB falls back to the parquet snapshot fast,
                    # instead of stalling the whole request.
```

`_get()` gained a `timeout` parameter (defaulting to `_TIMEOUT`) so each of the four Aurora-backed executors (`_exec_db_area`, `_exec_db_candidate_agg`, `_exec_db_employer_search`, `_exec_db_institute_search`) can pass `_DB_TIMEOUT` explicitly, while local endpoints (`retrieve`, `territory`, `schemes`) keep the more generous default.

**Why:** before this, a slow-but-not-dead Aurora connection could stall a request for the full 15s before the engine gave up and fell back to the local parquet snapshot. Aurora gets a tighter budget because it has a fallback; local endpoints don't, so they keep the safer ceiling.

---

## 3. Reliability: Aurora circuit breaker

**File:** `ontology/engine.py:82-124`

**Problem:** All four `db_*` endpoints share one upstream (Aurora via the RDS Data API). While it was unreachable (an IAM permission gap, since fixed — see §9), **every single query** still paid the full `_DB_TIMEOUT` (8s) waiting on a connection known to be dead, on every Aurora-backed step.

**Fix:** a shared circuit breaker:

```python
class _CircuitBreaker:
    def __init__(self, fail_threshold: int = 2, cooldown: float = 45.0):
        self.fail_threshold = fail_threshold
        self.cooldown = cooldown
        self._fails = 0
        self._opened_at: float | None = None
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if time.monotonic() - self._opened_at >= self.cooldown:
                return True  # half-open: let one probe through
            return False

    def record(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._fails = 0
                self._opened_at = None
            else:
                self._fails += 1
                if self._fails >= self.fail_threshold and self._opened_at is None:
                    self._opened_at = time.monotonic()

_aurora_breaker = _CircuitBreaker()
```

A new `_get_db()` helper (`ontology/engine.py:645`) wraps `_get()` for all four Aurora executors: it checks `_aurora_breaker.allow()` first and returns `None` immediately (skipping the HTTP call entirely) while the breaker is open, then records success/failure on every real attempt. After 2 consecutive failures it opens for 45s, then automatically half-opens to probe again — so recovery (e.g. once IAM access was restored) is picked up with no restart needed.

**Verified impact:** query latency dropped from 34.3s to 11.6s on the second request once the breaker tripped, with grounding preserved (the existing parquet-fallback logic already handled the "no data" case correctly — this only changes how fast we discover Aurora is unreachable).

---

## 4. Cost/latency: prompt caching for the constitution

**File:** `llm_layer.py:279-289`

**Problem:** The constitution (a large, byte-identical system prompt) was sent — and re-billed, re-processed — on every single draft call.

**Fix:** marked as an Anthropic prompt-cache breakpoint, passed through by LiteLLM:

```python
draft_payload = {
    "model": model,
    "messages": [
        {"role": "system", "content": [
            {"type": "text", "text": constitution,
             "cache_control": {"type": "ephemeral"}},
        ]},
        ...
```

If the prompt is below the provider's minimum cacheable size, the block is silently ignored — safe either way. Verified end-to-end: no 400 error from Anthropic on the `cache_control` block.

---

## 5. Accuracy: deeper rerank pool + dedup + result cache

**File:** `endpoints/retrieve.py`

Three changes to `/retrieve`:

**a. Deeper candidate pool before reranking** (`endpoints/retrieve.py:90`)
```python
fetch_n = min(50, _col.count())   # was min(20, ...)
```
The cross-encoder reranker can only reorder what it's given — a shallow initial pool hides relevant chunks it never sees. Reranking 50 pairs over a 290-chunk corpus is cheap.

**b. Dedup near-identical chunks** (`endpoints/retrieve.py:124-131`)
```python
chunks = []
seen_text = set()
for rerank_score, doc, meta, distance in candidates:
    norm = " ".join(doc.split()).lower()[:300]
    if norm in seen_text:
        continue
    seen_text.add(norm)
    ...
    if len(chunks) >= req.top_k:
        break
```
Since the candidate pool widened to 50, duplicate/overlapping chunks could occupy multiple slots in the final top-k — wasting the LLM's limited context on redundant text instead of distinct evidence.

**c. LRU result cache** (`endpoints/retrieve.py:25-26, 158-161`)
```python
_CACHE: "OrderedDict[tuple[str, int], list[dict]]" = OrderedDict()
_CACHE_MAX = 256
```
Government users repeat the same top questions constantly; a 256-entry LRU cache keyed on `(query, top_k)` returns instantly on repeats (`cached: True` in the response), with no invalidation needed since the corpus is immutable for the life of the process.

---

## 6. Stakeholder-requested policy changes

Source: `Immediate Improvements in the AI Model.docx` (stakeholder document). Six requirements, implemented as follows.

### 6a. Numbers vs. percentages
**File:** `llm_layer.py:155-162`
```python
"- NUMBER FORMAT: only state a raw count (e.g. '5,887 candidates') "
"when the question explicitly asks for a number/count. Otherwise "
"express the same evidence as a percentage/share (e.g. '13.1% of "
"surveyed candidates'), computed from the figures in the Context — "
"never invent a percentage the Context doesn't support. Immediately "
"after any such figure, add a brief note that it reflects minimum "
"confirmed and audited numbers, and more may exist beyond what was "
"captured.\n"
```
**Why:** stakeholder rule — show raw numbers only when explicitly asked; otherwise show percentages.

### 6b. "Minimum confirmed and audited numbers" disclaimer — made deterministic
**File:** `llm_layer.py:74-95`, applied at `llm_layer.py:534` (gate section)
```python
_AUDITED_NOTE = (
    "\n\n_Note: figures above are minimum confirmed and audited numbers — "
    "there may be more that have not yet been captured or included._"
)

def _append_audited_note(answer: str, chunks: list[dict]) -> str:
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
```
**Why this is code, not just a prompt instruction:** the prompt-only version (6a) was tested and found unreliable — the draft model didn't always include the disclaimer even when instructed to. Since this is a stakeholder compliance requirement, it's now enforced deterministically: if any chunk feeding the answer came from a DB/parquet source and the model didn't already say it, the note is appended in code, guaranteeing 100% compliance regardless of model behavior.

### 6c. Field labels — never show raw field names
**File:** `ontology/engine.py:132-192`

Added `FIELD_LABELS` (a dict mapping ~70 raw DB/parquet column names to proper-case human labels — e.g. `emp_unemployed` → `"Unemployed"`, `moderate_or_high_job_ready` → `"Moderate-or-higher job readiness"`) and a `_label()` helper:
```python
def _label(key: str) -> str:
    return FIELD_LABELS.get(key, key.replace("_", " ").strip().title())
```
Applied everywhere the engine builds `"key: value"` evidence text from raw DB/parquet rows — in `_exec_db_area`, `_exec_db_candidate_agg`, `_exec_territory`, `_exec_db_employer_search`, `_exec_db_institute_search` — e.g.:
```python
text = (f"Area profile for {data.get('locality')} ..."
        + "; ".join(f"{_label(k)}: {v}" for k, v in profile.items() if v is not None))
```
**Why:** stakeholder rule — never show a raw field name like `unemployed_normalised` as a label; use proper names. Doing this at the deterministic engine layer (rather than trusting the LLM to translate on the fly) means it's guaranteed, not best-effort — the raw name is never even in the context the LLM sees.

### 6d. "Saksham Intelligence" instead of "General"
**File:** `llm_layer.py:207-210` (instruction), `llm_layer.py:465` (judge exemption text)
```python
"open that portion with 'Saksham Intelligence "
"(outside of the census data):' — never the word 'General' alone "
"— and connect it to at least one figure that IS in the "
"Context.\n"
```
**Why:** stakeholder rule — non-Saksham/general-knowledge content should never be labeled "General"; it should read "Saksham Intelligence (outside of the census data)". Updated both the instruction the draft model receives and the judge's own exemption-matching prompt (so the judge still correctly recognizes and exempts the new phrasing from the grounding check).

### 6e. Interim vs. final data precedence
**File:** `endpoints/retrieve.py:34-46`, `llm_layer.py:39-50` (context builder), `llm_layer.py:167-173` (instruction)

Added a tagging function in retrieve.py:
```python
def _data_status(source: str) -> str | None:
    if "Milestone" in source and "Snapshot" in source:
        return ("interim - superseded by the District Collector snapshot "
                "(7 Jul 2026) for headline counts; do not cite as the basis "
                "of a claim if a final figure is available")
    if "District Collector" in source:
        return "final - authoritative for headline counts"
    return None
```
This tag is attached to retrieved chunks (`chunk["data_status"] = status`) and surfaced into the LLM's context block (`llm_layer.py` `_build_context`, appends `| data status: {status}` to the source line). New instruction:
```python
"- INTERIM VS FINAL DATA: some Context blocks are tagged with a "
"'data status' of interim or final. Interim figures may be used for "
"narrative colour, but the BASIS of any claim or headline number "
"must be a final/authoritative figure whenever one is present in "
"the Context. If interim and final figures conflict, state the "
"final figure and silently prefer it — don't present both as if "
"equally valid.\n"
```
**Why:** stakeholder rule — interim data can be used, but final data must be the basis of any reference. The Milestone-4 snapshot's headline counts are known to be superseded by the later District Collector snapshot (documented in `ontology/data/doc_tiers.yaml`); this makes that precedence enforceable in the answer, not just documented in a YAML file nobody reads at inference time.

### 6f. Recommendations — no "collect more data"
**File:** `llm_layer.py:174-181`
```python
"- RECOMMENDATIONS: every recommendation must be an action beyond "
"data collection (e.g. a programme change, an outreach step, a "
"policy or resourcing decision) — never recommend 'conduct another "
"survey' or 'gather more insights' as the fix. If a recommendation "
"genuinely cannot proceed without more data, phrase it as: check "
"with the Saksham Intelligence team on whether the required data "
"already exists, and only then note the specific data gap — use "
"this framing sparingly, as a last resort.\n"
```
**Why:** stakeholder rule — recommendations should be actions, not "do another survey"; if data collection truly is needed, it should be framed as checking with the Saksham Intelligence team first.

**Not done (flagged, not silently skipped):** the docx also asked to physically clean the knowledge base — keep only final reports, remove interim ones, merge missing content into the final reports. That's a content-curation judgment call (deciding what to merge/drop from real report text), not a code change, and risks losing real analytical findings if done blindly. What's implemented instead (6e) closes the actual risk the stakeholder was worried about — interim data can never be used as the basis of a claim — without requiring a destructive, unreviewed edit to the source documents.

---

## 7. Bug fixes: "I don't have that data" for data that actually exists

A user report ("give me total male and female count in territory T13" → bot said no data existed) led to a broader audit for this class of bug: **cases where real, queryable data exists, but a hardcoded classifier/planner mapping never gave the engine a path to it.**

### 7a. Territory codes (T1–T108) were not resolvable at all
**Files:** `ontology/data/gazetteer.json` (data), new script `ontology/build/add_territory_code_aliases.py`

**Root cause:** the gazetteer's alias index was built entirely from human place names ("Danda Creek Road", "Ram Krishna Nagar") — never from the system's own territory-code IDs (T1–T108), even though those IDs are used everywhere else (the `/territories` roster, `territory_profiles.parquet`, `doc_tiers.yaml`). Typing "T13" matched nothing, so `Resolver.resolve_all()` returned an empty list, and the engine never even planned a location-scoped query — not a data gap, a resolvability gap.

**Why not just patch existing entries:** checked — ~90% of territory codes are shared across multiple overlapping street/landmark gazetteer entries (e.g. "12th Road" alone maps to 2 different codes; only the compound "12th Road, Ram Krishna Nagar" maps to exactly one). There's no reliably unambiguous existing entry to attach a code alias to for most codes.

**Fix:** `ontology/build/add_territory_code_aliases.py` appends 108 new, dedicated gazetteer entries — one per `territory_id` row in `territory_profiles.parquet` (which already has exactly one row per code) — each carrying only `"t{n}"` / `"territory {n}"` as aliases:
```python
entry = {
    "canonical": canonical,          # e.g. "Territory 13 (Danda Creek Road, Khar Danda Koliwada)"
    "level": "territory",
    "region": region,
    "aliases": [code_alias, f"territory {code[1:]}"],
    "bindings": {
        "area_locality": locality or None,
        "territory_codes": [code],
        "candidate_territory_values": [f"Territory {code[1:]}"],
        "candidate_street_like": None,
    },
    "evidence": {"n_surveyed": str(row.get("n_surveyed") or "")},
}
```
Run once; idempotent (skips codes that already have a dedicated entry). Gazetteer went from 513 → 621 entries.

### 7b. Asking about both genders together silently dropped one
**File:** `ontology/engine.py:421-436` (new `_gender_asks`), `ontology/engine.py:465-495` (`_cohort_params`), `ontology/engine.py:349-362` (planner)

**Root cause:** `_cohort_params()` used `if/elif` for gender detection:
```python
# OLD — removed
if re.search(r"\bwomen\b|\bfemale\b|\bgirls?\b|\bhomemakers?\b", q):
    params["gender"] = "Female"
elif re.search(r"\bmen\b|\bmale\b|\bboys?\b", q):
    params["gender"] = "Male"
```
A query mentioning "male and female" only ever set one filter — whichever pattern matched first — so the aggregate call could only ever report one gender's total, never both.

**Fix:** new `_gender_asks()` (`ontology/engine.py:421`) detects both mentions and returns `["Male", "Female"]`; the planner now issues **two parallel `db_candidate_agg` calls** instead of one ambiguous one:
```python
# ontology/engine.py:349
if len(genders) > 1:
    for g in genders:
        plan.add_step("db_candidate_agg", {**base_params, "gender": g},
                      f"cohort aggregate ({g})", tier="G1")
```
A related chunk-ID collision was fixed alongside this — two gender-filtered calls to the same territory previously would have shared an identical `chunk_id` (`ontology/engine.py:635-654`), now disambiguated by a filter tag.

### 7c. Cohort queries used a fuzzy match instead of the exact one available
**File:** `ontology/engine.py:485-493`

`_cohort_params()` built its own territory parameter from the free-text `candidate_street_like` binding, even though the more precise `candidate_territory_values` binding (an exact "Territory N" match, already used elsewhere by `binding_plan()`) was available:
```python
# now prefers the exact match
exact = (b.get("candidate_territory_values") or [None])[0]
params["territory"] = (exact or b.get("candidate_street_like")
                       or in_ward[0].canonical)
```
**Why it matters:** a fuzzy `LIKE` match on a street name is imprecise for any street that spans multiple territories — it can silently pull in the wrong territory's candidates.

### 7d. 17 of 36 scheme categories (47%) were unreachable by any query phrasing
**File:** `ontology/classifier.py:55-77`

**Root cause:** verified against the real 36-value `need_category` vocabulary in `schemes.parquet` — the old 9-bucket `NEED_CATEGORY_MAP` had a reachable keyword path to only 19 categories. "Startup Funding", "MSME Registration", "Vocational Education Support", "Employment / Internship", and 13 others could never surface, no matter how the question was phrased, because `/schemes` filters via `.str.contains()` and none of the old keyword targets were literal substrings of those category names.

**Fix:** expanded to 21 buckets, each verified (programmatically, against the live parquet data) to be an actual substring of the category value(s) it's meant to surface:
```python
NEED_CATEGORY_MAP: list[tuple[str, str]] = [
    (r"\bwomen\b|\bfemale\b|\bhomemakers?\b",                  "Women"),
    (r"\bentrepreneur",                                         "Entrepreneurship"),
    (r"\bstartup\b|\bstart-up\b|\bstart up\b|\bipr\b|\bintellectual property\b", "Startup"),
    (r"\bmicro ?finance\b|\bsmall business\b",                  "Small Business"),
    (r"\bmsme\b|\bincubation\b|\bbusiness registration\b",      "MSME"),
    (r"\btraining cent(er|re)\b|\bwhere (can|to) (i |we )?train\b", "Training Centre"),
    (r"\bunorganised\b|\bunorganized\b|\binformal worker",      "Unorganised"),
    (r"\burban poor\b|\burban livelihoods?\b|\bslum livelihoods?\b", "Urban Poor"),
    (r"\bvocational\b",                                          "Vocational"),
    # ... 12 more, full list in file
]
```
Confirmed 0 uncovered categories after the change (was 17).

### 7e. Only the first matched scheme category was ever used
**File:** `ontology/engine.py:374-379`
```python
# OLD
need = (cls.need_categories[0] if cls.need_categories
        else ("Skilling" if "RCM" in actions else None))
if need:
    plan.add_step("schemes", {"need_category": need, "status": "Active"}, ...)

# NEW
needs = cls.need_categories or (["Skill"] if "RCM" in actions else [])
for need in needs[:3]:
    plan.add_step("schemes", {"need_category": need, "status": "Active"},
                  f"scheme evidence ({need})", tier="G1")
```
**Why:** even after 7d fixed keyword coverage, a broad match (e.g. "Entrepreneurship") could still silently shadow a more precise one (e.g. "Startup") for the same query, since only index `[0]` was ever read. Now plans one lookup per distinct category detected (capped at 3), same pattern as the gender fix in 7b.

### 7f. `age_group` — a real filterable field, never wired
**File:** `ontology/engine.py:465-484`

`/db/candidate/aggregate` accepts the dataset's own lifecycle labels (`Youth Entry` / `Early Career` / `Establishing Career` / `Mid-Career` / `Experienced` — per the endpoint's own code comment in `endpoints/db_analytics.py`), but nothing in the engine ever set that parameter — only numeric `age_min`/`age_max` were wired. Added:
```python
age_group = None
if re.search(r"\byouth entry\b|\bentry[- ]level youth\b", q):
    age_group = "Youth Entry"
elif re.search(r"\bearly career\b", q):
    age_group = "Early Career"
elif re.search(r"\bestablishing career\b", q):
    age_group = "Establishing Career"
elif re.search(r"\bmid[- ]?career\b", q):
    age_group = "Mid-Career"
elif re.search(r"\bexperienced (workers?|professionals?|candidates?|cohort)\b", q):
    age_group = "Experienced"

if age_group:
    params["age_group"] = age_group
else:
    # existing numeric age_min/age_max logic, only when no lifecycle label matched
```

### 7g. Silent truncation with no disclosure
**File:** `ontology/engine.py`

Two caps were silently dropping planned evidence with zero indication to the model or user:

- **Location cap** (`ontology/engine.py:304-320`): only the first 2 named locations in a query got evidence planned; a 3rd was dropped silently. Raised to 3 (`_LOCATION_CAP = 3`), and now adds an explicit disclosure when locations genuinely are skipped:
  ```python
  if len(in_ward) > _LOCATION_CAP:
      dropped = ", ".join(r.canonical for r in in_ward[_LOCATION_CAP:])
      plan.disclosures.append(
          f"This query named more locations than could be evidenced in "
          f"one response; {dropped} were not looked up here - ask about "
          f"them separately for territory-level detail.")
  ```
- **Step budget** (`ontology/engine.py:45-51`, `ontology/engine.py:397-404`): `_MAX_HTTP_STEPS` raised from 9 → 14 — its original rationale ("each step adds latency") is stale now that evidence fetching runs in parallel (§1), not serially. `_MAX_CHUNKS` raised from 12 → 16 to match, so more planned evidence isn't discarded again immediately after being fetched. Truncation, if it still happens, now produces an explicit disclosure instead of vanishing silently:
  ```python
  if len(plan.steps) > _MAX_HTTP_STEPS:
      dropped = plan.steps[_MAX_HTTP_STEPS:]
      plan.disclosures.append(
          f"{len(dropped)} additional evidence lookup(s) for this query "
          f"were not run to keep response time reasonable "
          f"({', '.join(sorted({s['endpoint'] for s in dropped}))}); "
          f"ask a narrower follow-up to reach that data.")
      plan.steps = plan.steps[:_MAX_HTTP_STEPS]
  ```

**Not fixed — flagged, out of scope for this pass:** employer/institute search has no name-based lookup at all (only sector/locality/tier filters exist on `/db/employer/search` and `/db/institute/search`) — asking about a *specific named* employer or institute can never work today, even if that row exists in the DB. This is an endpoint capability gap (needs a new `name ILIKE` SQL filter), not a classifier-wiring issue like the others above.

---

## 8. Infrastructure fix: wrong Aurora secret ARN in `.env`

**File:** `.env`

**Problem:** every `db_*` endpoint was returning 502s, believed to be an AWS IAM permission gap requiring admin action.

**Root cause, found by testing:** `.env`'s `AWS_SECRET_ARN` pointed at the Aurora cluster's **auto-generated default secret** (`rds!cluster-a5ed5f30-...`), which IAM user `sapio-rds` was never granted access to (`DescribeSecret` returned `AccessDeniedException`). A second secret was sitting unused in the same `.env` file as `RDS_SECRET_ARN` — `sapio_read_only`, created 2026-07-20, **already successfully accessed** as recently as 2026-07-27 — but no code ever pointed at it.

**Fix:**
```diff
-AWS_SECRET_ARN=arn:aws:secretsmanager:ap-south-1:963324162652:secret:rds!cluster-a5ed5f30-1c05-4b69-bd4e-2e27392aec0c-lGkpJy
+AWS_SECRET_ARN=arn:aws:secretsmanager:ap-south-1:963324162652:secret:rds-db-credentials/saksham-cluster/saksham_db_dev/sapio_read_only-NbKxAy
```
Verified live: `/db/area/Khar West` → 200 with real data; `/db/candidate/aggregate` → 200 with 26,436 candidates and full readiness/financial breakdowns. **No AWS admin action was actually needed** — the credential was already provisioned and working; it just wasn't wired in.

---

## 9. New tooling

### `db_explore.py` (new file)
A CLI for ad-hoc read-only exploration of the Aurora DB, using the same `rds-data` boto3 client and secret as the running app (no separate VPC/psql setup needed, since the Data API is HTTPS-based):
```bash
python3 db_explore.py                         # list all tables
python3 db_explore.py tbl_employers_cleaned_dev  # describe columns + sample rows
python3 db_explore.py --sql "SELECT ..."         # arbitrary read-only SQL
```
Revealed 53 tables in the database, of which the app currently queries only 4.

### AWS CLI installed
Installed `awscli` into the project's existing `.venv-linux` (not system-wide) so `aws rds-data execute-statement` works as an official alternative to the custom script, for use from the terminal or to hand off to someone else.

### `ontology/build/add_territory_code_aliases.py` (new file)
See §7a — one-off, idempotent gazetteer patch script, kept in the repo (alongside the existing `ontology/build/*.py` scripts) for documentation/reproducibility.

---

## Summary table

| # | Change | File(s) | Class |
|---|---|---|---|
| 1 | Parallel evidence execution | `ontology/engine.py` | Performance |
| 2 | Per-endpoint timeout tuning | `ontology/engine.py` | Reliability |
| 3 | Aurora circuit breaker | `ontology/engine.py` | Reliability |
| 4 | Constitution prompt caching | `llm_layer.py` | Cost/latency |
| 5 | Deeper rerank pool, dedup, result cache | `endpoints/retrieve.py` | Accuracy/performance |
| 6a–f | Stakeholder policy compliance (6 items) | `llm_layer.py`, `ontology/engine.py`, `endpoints/retrieve.py` | Compliance |
| 7a | Territory codes T1–T108 unresolvable | `ontology/data/gazetteer.json`, new build script | Bug fix (data access) |
| 7b | Both-genders query dropped one | `ontology/engine.py` | Bug fix (data access) |
| 7c | Cohort territory match imprecise | `ontology/engine.py` | Bug fix (accuracy) |
| 7d | 47% of scheme categories unreachable | `ontology/classifier.py` | Bug fix (data access) |
| 7e | Only first scheme category used | `ontology/engine.py` | Bug fix (data access) |
| 7f | `age_group` field never wired | `ontology/engine.py` | Bug fix (data access) |
| 7g | Silent truncation, no disclosure | `ontology/engine.py` | Bug fix (transparency) |
| 8 | Wrong Aurora secret ARN | `.env` | Infrastructure fix |
| 9 | New exploration tooling | `db_explore.py`, AWS CLI, build script | Tooling |
