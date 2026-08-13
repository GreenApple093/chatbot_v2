"""
Saksham Ontology - engine.py
============================
The deterministic planning layer implementing Ontology v0.2 §7 (Query
Processing Pipeline) and §8 (Retrieval Playbooks). The engine plans, the LLM
only writes: it resolves locations, classifies intent, builds an ordered
evidence plan over the existing Intelligence-API endpoints, executes it, and
returns a tier-tagged evidence pack + response contract for llm_layer.

    from ontology.engine import OntologyEngine
    engine = OntologyEngine()
    pack = engine.process("What programmes should run in Gazdher Bandh?")
    # pack.chunks  -> feed to answer_with_check()
    # pack.contract -> feed to answer_with_check(contract=...)
    # pack.refusal -> if set, answer with it directly (R1), no LLM call

Zero LLM calls inside the engine. All HTTP goes to localhost:8001.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import requests
import yaml

from ontology.resolver import Resolver, Resolution
from ontology.classifier import IntentClassifier, Classification

logger = logging.getLogger("ontology.engine")
_DATA_DIR = Path(__file__).resolve().parent / "data"

R1_MESSAGE = ("Livelihood Intelligence is unable to provide required response "
              "to this query right now. We request manual intervention to "
              "handle this query.")

_MAX_HTTP_STEPS = 14         # latency guard. Raised from 9: _execute() now runs
                             # steps in two parallel waves rather than serially,
                             # so the old "each step adds to wall-clock time"
                             # rationale for a low cap no longer holds - and 9
                             # was silently dropping legitimate evidence for any
                             # multi-location / multi-gender / multi-scheme
                             # query (all newly possible after the fixes above).
_MAX_CHUNKS = 16             # token guard for the draft model. Raised alongside
                             # the step cap so more planned evidence isn't
                             # thrown away again immediately after being fetched.
_TIMEOUT = 15                # local parquet/RAG endpoints (fast, generous ceiling)
_DB_TIMEOUT = 8              # AWS Aurora steps: tighter ceiling so a SLOW (not
                             # just dead) DB falls back to the parquet snapshot
                             # fast, instead of stalling the whole request.
_MAX_PARALLEL = 6            # concurrent evidence-fetch workers

_LOCALITY_HINT_RX = re.compile(
    r"\b(?:in|near|around|at)\s+([A-Z][\w'\-]+(?:\s+[A-Z][\w'\-]+){0,3})\s+"
    r"(?:area|ward|locality|colony|chawl|society|village)\b")

# Roster-style asks ("list all territories", "how many territories",
# "which localities are covered") — answered from the local parquet roster,
# no per-territory drill-down needed.
_TERRITORY_ROSTER_RX = re.compile(
    r"(?:\b(?:list|all|every|name|show|enumerate|how many|which)\b"
    r".{0,40}\b(?:territor|localit)"
    r"|\b(?:territor|localit)\w*\b.{0,30}\b(?:list|covered|are there|do you (?:have|cover))\b)",
    re.IGNORECASE)

# DB age_group holds lifecycle labels (Youth Entry / Early Career / ...), not
# numeric bands — numeric asks go through age_min/age_max on age_calculated.
_AGE_RANGE_RX = re.compile(r"\b(1[4-9]|[2-5]\d)\s*(?:to|-|–)\s*(1[4-9]|[2-5]\d)\b")
_YOUTH_RX = re.compile(r"\byouth\b|\byoung people\b|\byoungsters\b")
_FEMALE_RX = re.compile(r"\bwomen\b|\bwoman\b|\bfemale\b|\bgirls?\b|\bhomemakers?\b")
_MALE_RX = re.compile(r"\bmen\b|\bman\b|\bmale\b|\bboys?\b")


class _CircuitBreaker:
    """All four db_* endpoints share one upstream (Aurora via the RDS Data
    API), so when it's unreachable (current state: IAM permission gap) every
    one of them fails identically. Without this, every single query still
    pays the full _DB_TIMEOUT ceiling per Aurora step before falling back to
    the parquet snapshot. Trip the breaker after a couple of consecutive
    failures and skip straight to the fallback; retry periodically
    (half-open) so recovery is picked up automatically once IAM is fixed —
    no restart needed."""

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
                if self._opened_at is not None:
                    logger.info("engine | Aurora circuit breaker closed - connectivity restored")
                self._fails = 0
                self._opened_at = None
            else:
                self._fails += 1
                if self._fails >= self.fail_threshold and self._opened_at is None:
                    self._opened_at = time.monotonic()
                    logger.warning(
                        "engine | Aurora circuit breaker OPEN after %d consecutive "
                        "failures - skipping Aurora calls for %.0fs",
                        self._fails, self.cooldown)


_aurora_breaker = _CircuitBreaker()

# ── Field label map (stakeholder requirement: "never show the name of the
# field as a label, show it as proper names") ───────────────────────────────
# Every place evidence text is built from a raw DB column / parquet field
# name goes through _label() below instead of the bare key, so a name like
# 'unemployed_normalised' or 'moderate_or_high_job_ready' never reaches the
# LLM (and therefore never reaches the user) as a raw field name.
FIELD_LABELS: dict[str, str] = {
    # -- territory_profiles.parquet --
    "locality": "Locality", "settlement_type": "Settlement type",
    "pop_2023": "Population (2023)", "n_surveyed": "Households surveyed",
    "emp_salaried": "Salaried employment", "emp_self_employed": "Self-employed",
    "emp_unemployed": "Unemployed", "emp_daily_wage": "Daily-wage work",
    "emp_student": "Students", "emp_homemaker": "Homemakers",
    "edu_postgrad": "Postgraduate education", "edu_grad_ug": "Graduate/undergraduate education",
    "age_18_24": "Age 18-24", "age_25_29": "Age 25-29",
    "travel_le15min": "Commute under 15 minutes", "skilling_yes": "Interested in skilling",
    "top_sectors": "Top sectors", "entry_point": "Best outreach entry point",
    "best_timing": "Best outreach timing",
    # -- tbl_analytics_area_insights_dev (/db/area) --
    "region": "Region", "candidates_surveyed": "Candidates surveyed",
    "employment_group_distribution": "Employment group distribution",
    "top_3_preferred_roles": "Top 3 preferred roles",
    "top_3_preferred_sectors": "Top 3 preferred sectors",
    "mean_digital_tier": "Average digital-readiness tier",
    "mean_skill_readiness_score": "Average skill-readiness score",
    "pct_high_or_very_high_job_readiness": "Share with high/very-high job readiness",
    "pct_critical_or_marginal_financial_constraint": "Share with critical/marginal financial constraint",
    "most_common_barrier_cluster": "Most common barrier cluster",
    "most_common_aspiration_mismatch": "Most common aspiration mismatch",
    "predicted_training_uptake_rate": "Predicted training uptake rate (estimate)",
    "predicted_employment_intervention_priority": "Predicted employment intervention priority (estimate)",
    "predicted_coverage_gap_risk": "Predicted coverage-gap risk (estimate)",
    "predicted_data_reliability": "Data reliability (estimate)",
    "area_insight": "Area insight", "report_run_date": "Report run date",
    "total_candidates": "Total candidates", "avg_skill_readiness": "Average skill readiness",
    "avg_job_readiness_pct": "Average job-readiness share",
    "avg_financial_constraint_pct": "Average financial-constraint share",
    "localities_count": "Localities covered",
    # -- tbl_analytics_dataset_dev (/db/candidate/aggregate summary) --
    "moderate_or_high_job_ready": "Moderate-or-higher job readiness",
    "high_job_ready": "High job readiness", "gig_ready_with_support": "Gig-ready with support",
    "gig_somewhat_ready": "Somewhat gig-ready", "high_digital": "High digital readiness",
    "financially_strained": "Financially strained", "financially_stable": "Financially stable",
    "financially_aware_struggling": "Financially aware but struggling",
    "unemployed_count": "Unemployed", "employed_count": "Employed",
    "homemaker_count": "Homemakers",
    # -- tbl_employers_cleaned_dev (/db/employer/search) --
    "establishment_name": "Establishment name", "sector": "Sector",
    "location_area": "Location", "org_type": "Organisation type",
    "total_workforce": "Total workforce", "typical_monthly_wage": "Typical monthly wage",
    "recent_hires": "Recent hires (last 12 months)", "hiring_trend": "Hiring trend",
    "critical_skills": "Critical skills needed", "quality_tier": "Quality tier",
    "scheme_affiliation": "Government scheme affiliation", "city": "City",
    # -- tbl_institutes_cleaned_dev (/db/institute/search) --
    "institute_name": "Institute name", "sectors": "Sectors",
    "course_name": "Course name", "delivery_modes": "Delivery modes",
    "placement_rate": "Placement rate", "batch_size": "Batch size",
    "ownership_type": "Ownership type", "learner_constraints": "Learner constraints",
    "collaboration_willingness": "Willingness to collaborate",
}


def _label(key: str) -> str:
    """Proper-name a raw field key; unmapped keys fall back to a readable
    Title Case rendering so a raw snake_case name never leaks through."""
    return FIELD_LABELS.get(key, key.replace("_", " ").strip().title())


@dataclass
class EvidencePack:
    chunks: list[dict]
    contract: dict
    plan_log: list[dict]
    intents: list[str]
    locations: list[str]
    refusal: str | None = None


@dataclass
class _Plan:
    steps: list[dict] = field(default_factory=list)      # HTTP steps
    scaffolds: list[dict] = field(default_factory=list)  # offline chunks
    disclosures: list[str] = field(default_factory=list)
    locations: list[Resolution] = field(default_factory=list)
    classification: Classification | None = None
    refusal: str | None = None

    def add_step(self, endpoint, params, label, tier="G1", disclosure=None,
                 group=None, skip_if_group_ok=None):
        key = (endpoint, json.dumps(params, sort_keys=True))
        if any((s["endpoint"], json.dumps(s["params"], sort_keys=True)) == key
               for s in self.steps):
            return
        self.steps.append({"endpoint": endpoint, "params": params,
                           "group": group, "skip_if_group_ok": skip_if_group_ok,
                           "label": label, "tier": tier,
                           "disclosure": disclosure})


class OntologyEngine:
    def __init__(self, intelligence_api: str = "http://localhost:8001",
                 data_dir: str | Path = _DATA_DIR):
        self.api = intelligence_api.rstrip("/")
        self.resolver = Resolver(Path(data_dir) / "gazetteer.json")
        self.classifier = IntentClassifier(Path(data_dir) / "intents.yaml")
        rel = yaml.safe_load(open(Path(data_dir) / "relations.yaml", encoding="utf-8"))
        self.proxy_map = rel.get("proxy_map", [])
        self.causal_chains = rel.get("causal_chains", [])
        self.sector_adjacency = rel.get("sector_adjacency", [])

    # ================================================================== #
    # public API
    # ================================================================== #

    def process(self, query: str, execute: bool = True) -> EvidencePack:
        plan = self.build_plan(query)
        cls = plan.classification
        if plan.refusal:
            return EvidencePack(chunks=[], contract={}, plan_log=[],
                                intents=cls.intent_codes if cls else [],
                                locations=[], refusal=plan.refusal)

        chunks, plan_log = ([], [{"endpoint": s["endpoint"], "params": s["params"],
                                  "planned": True} for s in plan.steps])
        if execute:
            chunks, plan_log = self._execute(plan)
        chunks.extend(plan.scaffolds)
        for d in dict.fromkeys(plan.disclosures):
            chunks.append({"chunk_id": f"DISCLOSURE-{len(chunks)}", "text": d,
                           "source": "Saksham Ontology Engine - disclosure",
                           "confidence": "system", "tier": "SYSTEM"})
        chunks = chunks[:_MAX_CHUNKS + 4]      # scaffolds/disclosures ride on top

        contract = {
            "intents": cls.intent_codes,
            "actions": sorted(cls.actions),
            "persona": cls.persona,
            "domain": cls.domain,
            "projected": any(sq.projected for sq in cls.sub_queries),
            "allow_fallback": cls.domain != "out_of_scope",
            "allow_pivot": cls.domain == "livelihood_adjacent",
            "multi_intent": len(cls.sub_queries) > 1,
            "sub_questions": [sq.text for sq in cls.sub_queries],
            "disclosures": list(dict.fromkeys(plan.disclosures)),
            "locations": [r.canonical for r in plan.locations
                          if not r.out_of_footprint],
        }
        return EvidencePack(chunks=chunks, contract=contract, plan_log=plan_log,
                            intents=cls.intent_codes,
                            locations=contract["locations"])

    # ================================================================== #
    # planning (Stages 1-4)
    # ================================================================== #

    def build_plan(self, query: str) -> _Plan:
        plan = _Plan()

        # Stage 1 - intake: resolve locations
        locations = self.resolver.resolve_all(query)
        in_ward = [r for r in locations if not r.out_of_footprint]
        oof = [r for r in locations if r.out_of_footprint]
        plan.locations = locations
        for r in locations:
            plan.disclosures.extend(r.disclosures)

        # Stages 2-3 - decompose + classify
        cls = self.classifier.classify(query, has_location=bool(in_ward))
        plan.classification = cls

        # R1 - out of scope with no livelihood reframe (rare by design)
        if cls.domain == "out_of_scope":
            plan.refusal = R1_MESSAGE
            return plan

        # Stage 4 - retrieval planning
        # Tier A/KB check first - always (playbooks: tier_a_check)
        plan.add_step("retrieve", {"query": query, "top_k": 6},
                      "knowledge-base retrieval", tier="KB")

        # roster ask ("list all territories") - serve the full parquet roster;
        # the KB prose only mentions territory counts, never the enumeration
        if _TERRITORY_ROSTER_RX.search(query):
            plan.add_step("territory_list", {},
                          "full territory roster", tier="G1")

        # location evidence (Hyperlocal workflows A & C - each independently).
        # Cap raised from 2->3: the ontology's own Hyperlocal Workflow C rule
        # says "identify every territory independently; never merge" - a
        # hard cap of 2 silently dropped the 3rd+ named location's evidence
        # entirely, which reads to the LLM as "no data" for that place
        # rather than "evidence not gathered by design."
        _LOCATION_CAP = 3
        for res in in_ward[:_LOCATION_CAP]:
            self._plan_location(plan, res)
        if len(in_ward) > _LOCATION_CAP:
            dropped = ", ".join(r.canonical for r in in_ward[_LOCATION_CAP:])
            plan.disclosures.append(
                f"This query named more locations than could be evidenced in "
                f"one response; {dropped} were not looked up here - ask about "
                f"them separately for territory-level detail.")
        if oof and not in_ward:
            pass  # disclosure already added; retrieve step still gives context
        if not locations:
            m = _LOCALITY_HINT_RX.search(query)
            if m:
                plan.disclosures.append(
                    f"The location '{m.group(1)}' could not be matched to any "
                    f"territory in Saksham's verified data; any figures below "
                    f"reflect the broader H/West Ward dataset, not that "
                    f"specific place.")

        actions = cls.actions
        sector = cls.sectors[0] if cls.sectors else None
        subjects = {s for sq in cls.sub_queries for s in sq.subjects}

        # cohort aggregation (IDN / DSC / EXP over people)
        if subjects & {"cohort", "candidate", "household"}:
            base_params = self._cohort_params(query, in_ward)
            genders = self._gender_asks(query)
            if len(genders) > 1:
                # query asks about both genders together (e.g. "male and
                # female count") - a single filtered call can only return
                # ONE gender's total, so issue one call per gender and let
                # the evidence pack carry both breakdowns side by side.
                for g in genders:
                    plan.add_step("db_candidate_agg", {**base_params, "gender": g},
                                  f"cohort aggregate ({g})", tier="G1")
            else:
                params = dict(base_params)
                if genders[0]:
                    params["gender"] = genders[0]
                if params or not in_ward:
                    plan.add_step("db_candidate_agg", params,
                                  "cohort aggregate", tier="G1")

        # demand side (employers)
        if "employer" in subjects or "RCM" in actions:
            plan.add_step("db_employer_search",
                          {"sector": sector, "limit": 6} if sector else {"limit": 6},
                          "employer demand evidence", tier="G1",
                          disclosure=("Employer records are a self-selected "
                                      "outreach sample, not a ward inventory."))

        # supply side (institutes) - NEVER filter by locality (all NULL in DB)
        if "institution" in subjects or "programme" in subjects or "RCM" in actions:
            plan.add_step("db_institute_search",
                          {"sector": sector, "limit": 6} if sector else {"limit": 6},
                          "institute supply evidence", tier="G1",
                          disclosure=("Institute records are a self-selected "
                                      "sample; placement rates are self-reported."))

        # scheme layer - a query can trip more than one need-category keyword
        # (e.g. "startup funding schemes" matches both Entrepreneurship and
        # the more precise Startup bucket); only using needs[0] would let a
        # broad match silently shadow a precise one, so plan one lookup per
        # distinct category detected instead of picking just the first.
        if "scheme" in subjects or "RCM" in actions or cls.need_categories:
            needs = cls.need_categories or (["Skill"] if "RCM" in actions else [])
            for need in needs[:3]:
                plan.add_step("schemes", {"need_category": need, "status": "Active"},
                              f"scheme evidence ({need})", tier="G1")

        # best-practice enrichment for recommendations (Tier D)
        if "RCM" in actions:
            topic = sector or (in_ward[0].canonical if in_ward else "H/West")
            plan.add_step("retrieve",
                          {"query": f"best practice programme design barriers {topic}",
                           "top_k": 3},
                          "best-practice context", tier="KB")

        # offline scaffolds - EXP causal chains, projections, proxies
        if "EXP" in actions:
            plan.scaffolds.append(self._causal_scaffold(query))
        if any(sq.projected for sq in cls.sub_queries):
            sc = self._proxy_scaffold(query)
            if sc:
                plan.scaffolds.append(sc)

        if len(plan.steps) > _MAX_HTTP_STEPS:
            dropped = plan.steps[_MAX_HTTP_STEPS:]
            plan.disclosures.append(
                f"{len(dropped)} additional evidence lookup(s) for this query "
                f"were not run to keep response time reasonable "
                f"({', '.join(sorted({s['endpoint'] for s in dropped}))}); "
                f"ask a narrower follow-up to reach that data.")
            plan.steps = plan.steps[:_MAX_HTTP_STEPS]
        return plan

    def _plan_location(self, plan: _Plan, res: Resolution):
        steps = self.resolver.binding_plan(res)
        # guarantee area-profile evidence: the first db_area step (direct
        # locality match or parent-region fallback) always makes the plan
        area = [s for s in steps if s["endpoint"] == "db_area"][:1]
        territory = [s for s in steps if s["endpoint"] == "territory"]
        others = [s for s in steps if s["endpoint"] not in ("db_area", "territory")]
        # territory (the local parquet snapshot) runs right after db_area so
        # it survives the per-location step budget below. It's only skipped
        # at EXECUTION time (see _execute's skip_if_group_ok) if db_area
        # actually returned data — not merely because db_area was planned.
        # This is the fix for the AWS Aurora outage silently dropping all
        # location evidence: previously "area" being non-empty (i.e. a
        # db_area call was *planned*) unconditionally discarded the
        # territory step here, even when db_area failed at runtime.
        group = res.canonical
        added = 0
        for step in area + territory + others:
            ep = step["endpoint"]
            skip_if_ok = group if (ep == "territory" and area) else None
            plan.add_step(ep, step["params"],
                          f"location evidence: {res.canonical}",
                          tier=step.get("tier", "G1"),
                          disclosure=step.get("disclosure"),
                          group=group, skip_if_group_ok=skip_if_ok)
            added += 1
            if added >= 3:
                break
        if res.confidence_band == "medium":
            plan.disclosures.append(
                f"Location matched with medium confidence: interpreted as "
                f"'{res.canonical}'.")

    def _gender_asks(self, query: str) -> list[str | None]:
        """Which gender(s) the query is asking about. Returns a list of 2
        ("Male","Female") when both are mentioned together (e.g. 'male and
        female count') - callers must issue one filtered call PER gender in
        that case, since /db/candidate/aggregate can only total ONE gender
        filter per call, never both at once. [None] means unspecified."""
        q = query.lower()
        has_f = bool(_FEMALE_RX.search(q))
        has_m = bool(_MALE_RX.search(q))
        if has_m and has_f:
            return ["Male", "Female"]
        if has_f:
            return ["Female"]
        if has_m:
            return ["Male"]
        return [None]

    def _cohort_params(self, query: str, in_ward: list[Resolution]) -> dict:
        q = query.lower()
        params: dict = {}
        if re.search(r"\bunemploy|\bjob ?seek|\bseeking work\b", q):
            params["employment_status"] = "unemployed"
        elif re.search(r"\bhomemakers?\b", q):
            params["employment_status"] = "homemaker"
        elif re.search(r"\bstudents?\b", q):
            params["employment_status"] = "student"
        # DB age_group holds the dataset's own lifecycle labels (see
        # db_analytics.py VOCAB REVISION comment) - a filterable field that
        # was never wired up here, so a query using the DB's own vocabulary
        # ("mid-career candidates") had no way to reach it and fell back to
        # an unfiltered/wrong-shaped query. Checked before the numeric-range
        # path so an explicit lifecycle label takes priority over a looser
        # numeric guess.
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
            m = _AGE_RANGE_RX.search(q)
            if m:
                lo, hi = sorted((int(m.group(1)), int(m.group(2))))
                params["age_min"], params["age_max"] = lo, hi
            elif _YOUTH_RX.search(q):
                params["age_min"], params["age_max"] = 18, 25
        if in_ward:
            b = in_ward[0].bindings or {}
            # prefer the EXACT territory match (candidate_territory_values,
            # e.g. "Territory 13") over the fuzzy street-name LIKE fallback -
            # binding_plan() already uses this exact value for the parallel
            # db_candidate_agg step it plans; this call was silently using
            # the looser match instead, which is imprecise for compound
            # streets that span multiple territories.
            exact = (b.get("candidate_territory_values") or [None])[0]
            params["territory"] = (exact or b.get("candidate_street_like")
                                   or in_ward[0].canonical)
        return params

    def _causal_scaffold(self, query: str) -> dict:
        q = query.lower()
        picked = [c for c in self.causal_chains
                  if any(tok in q for tok in re.findall(r"[a-z]+", c["id"]))]
        chains = picked or self.causal_chains[:3]
        lines = ["REASONING SCAFFOLD (Explain playbook): first confirm the "
                 "observation from the evidence; then present RANKED drivers, "
                 "never a single cause. Causes stated by the cohort itself "
                 "(barriers / job-access challenges) come first, then derived "
                 "drivers. Candidate causal chains from the Saksham ontology:"]
        for c in chains:
            lines.append("  - " + " -> ".join(c["chain"]))
            if c.get("evidence_anchor"):
                lines.append("    anchor: " + " ".join(str(c["evidence_anchor"]).split()))
        return {"chunk_id": "SCAFFOLD-CAUSAL", "text": "\n".join(lines),
                "source": "Saksham Ontology - Reasoning Chain Annexure",
                "confidence": "system", "tier": "SYSTEM"}

    def _proxy_scaffold(self, query: str) -> dict | None:
        q = query.lower()
        best, best_hits = None, 0
        for p in self.proxy_map:
            toks = re.findall(r"[a-z]{4,}", str(p.get("concept", "")).lower())
            hits = sum(1 for t in toks if t in q)
            if hits > best_hits:
                best, best_hits = p, hits
        if not best:
            return None
        lines = [f"INFERENCE SCAFFOLD for '{best['concept']}' (tier I1 - "
                 f"inferred; disclose the proxy chain and state a RANGE with a "
                 f"high-match / moderate-match split, never a point estimate):"]
        for proxy in best.get("proxies", []):
            lines.append(f"  - proxy: {proxy}")
        if best.get("disclosure"):
            lines.append(f"  disclosure to include: {best['disclosure']}")
        if best.get("output_rule"):
            lines.append(f"  output rule: {best['output_rule']}")
        if best.get("behaviour"):
            lines.append(f"  behaviour: {' '.join(str(best['behaviour']).split())}")
        return {"chunk_id": "SCAFFOLD-PROXY", "text": "\n".join(lines),
                "source": "Saksham Ontology - proxy map",
                "confidence": "system", "tier": "SYSTEM"}

    # ================================================================== #
    # execution (Stage 5)
    # ================================================================== #

    def _run_step(self, step: dict) -> tuple[list[dict], bool]:
        """Execute one evidence step in isolation. Thread-safe: touches no
        shared engine state, returns (chunks, ok) for the caller to assemble."""
        fn = getattr(self, f"_exec_{step['endpoint']}", None)
        got: list[dict] = []
        ok = False
        try:
            if fn:
                got = fn(step["params"]) or []
                ok = bool(got)
        except Exception as e:
            logger.error("engine | step %s failed: %s", step["endpoint"], e)
        return got, ok

    def _execute(self, plan: _Plan) -> tuple[list[dict], list[dict]]:
        # Evidence steps are independent HTTP calls, so we fan them out
        # concurrently instead of paying their latencies back-to-back. The one
        # ordering constraint is the Aurora-outage fallback: a `territory`
        # (parquet) step tagged with skip_if_group_ok must only run if its
        # matching db_area (Aurora) step did NOT return data at runtime. So we
        # execute in two waves — independent steps first, then the conditional
        # ones once we know which Aurora groups actually produced data.
        independent = [(i, s) for i, s in enumerate(plan.steps)
                       if not s.get("skip_if_group_ok")]
        dependent = [(i, s) for i, s in enumerate(plan.steps)
                     if s.get("skip_if_group_ok")]
        results: dict[int, tuple[list[dict] | None, bool]] = {}

        def _fan_out(batch: list[tuple[int, dict]]):
            if not batch:
                return
            with ThreadPoolExecutor(max_workers=min(_MAX_PARALLEL, len(batch))) as ex:
                futs = {ex.submit(self._run_step, s): i for i, s in batch}
                for fut in futs:
                    idx = futs[fut]
                    got, ok = fut.result()
                    results[idx] = (got, ok)

        # ── wave 1: everything that doesn't depend on an Aurora result ──────
        _fan_out(independent)

        # which groups actually got live area data (drives the fallback skip)
        group_has_area_data: dict[str, bool] = {}
        for i, s in independent:
            got, ok = results.get(i, (None, False))
            if s["endpoint"] == "db_area" and s.get("group") and ok:
                group_has_area_data[s["group"]] = True

        # ── wave 2: conditional steps, skipping any superseded by live data ─
        wave2 = []
        for i, s in dependent:
            grp = s.get("skip_if_group_ok")
            if grp and group_has_area_data.get(grp):
                results[i] = (None, False)          # sentinel: superseded/skip
            else:
                wave2.append((i, s))
        _fan_out(wave2)

        # ── assemble in original plan order (stable, deterministic output) ──
        chunks, log = [], []
        for i, step in enumerate(plan.steps):
            got, ok = results.get(i, (None, False))
            if got is None:
                log.append({"endpoint": step["endpoint"], "params": step["params"],
                            "ok": False, "n_chunks": 0,
                            "skipped": "superseded_by_db_area"})
                continue
            for c in got:
                c.setdefault("tier", step.get("tier", "G1"))
            chunks.extend(got)
            if step.get("disclosure") and got:
                plan.disclosures.append(step["disclosure"])
            log.append({"endpoint": step["endpoint"], "params": step["params"],
                        "ok": ok, "n_chunks": len(got)})
        return chunks[:_MAX_CHUNKS], log

    def _get(self, path: str, params: dict | None = None, timeout: int = _TIMEOUT):
        r = requests.get(f"{self.api}{path}", params=params, timeout=timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def _get_db(self, path: str, params: dict | None = None):
        """Like _get, but gated by the shared Aurora circuit breaker: skips
        the HTTP call entirely (returns None immediately) while the breaker
        is open, instead of paying _DB_TIMEOUT on a connection known to be
        dead."""
        if not _aurora_breaker.allow():
            return None
        try:
            data = self._get(path, params=params, timeout=_DB_TIMEOUT)
            _aurora_breaker.record(True)
            return data
        except Exception:
            _aurora_breaker.record(False)
            raise

    def _exec_retrieve(self, params: dict) -> list[dict]:
        r = requests.post(f"{self.api}/retrieve", json=params, timeout=_TIMEOUT)
        r.raise_for_status()
        out = []
        for c in r.json().get("chunks", [])[:5]:
            c["tier"] = "A" if str(c.get("chunk_id", "")).startswith("TIERA") else "KB"
            out.append(c)
        return out

    def _exec_db_area(self, params: dict) -> list[dict]:
        locality = params.get("locality", "")
        data = self._get_db(f"/db/area/{urllib.parse.quote(locality)}")
        if not data:
            return []
        profile = data.get("profile", {})
        match_type = data.get("match_type", "unknown")
        text = (f"Area profile for {data.get('locality')} ({match_type}-level "
                "match, latest report run): "
                + "; ".join(f"{_label(k)}: {v}" for k, v in profile.items()
                            if v is not None))
        if match_type != "locality":
            text += (f". NOTE: '{locality}' could not be matched exactly - this "
                     f"is a {match_type}-level fallback profile.")
        return [{"chunk_id": f"DB-AREA-{locality[:24]}", "text": text,
                 "source": "AWS Aurora - tbl_analytics_area_insights_dev",
                 "confidence": "high"}]

    def _exec_db_candidate_agg(self, params: dict) -> list[dict]:
        data = self._get_db("/db/candidate/aggregate", params=params)
        if not data:
            return []
        label = params.get("territory") or "H/West Ward (all)"
        # distinguish parallel calls that share a territory but differ by
        # filter (e.g. gender=Male vs gender=Female) so each evidence block
        # gets its own citable chunk_id instead of colliding on one
        filt_tag = "-".join(str(v) for k, v in sorted(params.items())
                            if k != "territory" and v)
        chunk_id = f"DB-CANDIDATE-{label[:20]}" + (f"-{filt_tag[:20]}" if filt_tag else "")
        if "summary" not in data:
            note = data.get("note", "no data")
            return [{"chunk_id": chunk_id,
                     "text": (f"Candidate statistics for {label} "
                              f"(filters {params}): {note}"),
                     "source": "AWS Aurora - tbl_analytics_dataset_dev",
                     "confidence": "high"}]
        filt = {k: v for k, v in params.items() if k != "territory" and v}
        text = (f"Candidate statistics for {label}"
                + (f" (filters: {filt})" if filt else "")
                + " [distinct candidates, deduplicated]: "
                + "; ".join(f"{_label(k)}: {v}" for k, v in data["summary"].items()))
        return [{"chunk_id": chunk_id, "text": text,
                 "source": "AWS Aurora - tbl_analytics_dataset_dev",
                 "confidence": "high"}]

    def _exec_territory_list(self, params: dict) -> list[dict]:
        data = self._get("/territories")
        if not data or not data.get("territories"):
            return []
        rows = data["territories"]
        by_ward: dict[str, list[str]] = {}
        for r in rows:
            ward = str(r.get("sub_ward") or "Unspecified sub-ward")
            by_ward.setdefault(ward, []).append(
                f"{r.get('territory_id')}: {r.get('locality')}")
        lines = [f"Complete roster of all {data.get('count', len(rows))} "
                 f"surveyed territories in H/West Ward "
                 f"(source: territory_profiles.parquet, "
                 f"{data.get('data_version', '')}). Grouped by sub-ward:"]
        for ward in sorted(by_ward):
            lines.append(f"[Sub-ward {ward} — {len(by_ward[ward])} territories]")
            lines.extend("  " + item for item in by_ward[ward])
        lines.append("NOTE: when presenting this roster, reproduce the "
                     "territory IDs and per-sub-ward counts exactly as given "
                     "above; do not recount or drop entries.")
        return [{"chunk_id": "DB-TERR-ROSTER",
                 "text": "\n".join(lines),
                 "source": "territory_profiles.parquet",
                 "confidence": "high"}]

    def _exec_territory(self, params: dict) -> list[dict]:
        data = self._get(f"/territory/{params.get('code')}")
        if not data or "error" in data:
            return []
        if "profile" not in data:      # masked (n_surveyed < 30)
            return [{"chunk_id": f"DB-TERR-{params.get('code')}",
                     "text": (f"Territory {params.get('code')} "
                              f"({data.get('locality')}): profile masked - "
                              f"insufficient survey sample "
                              f"(n={data.get('n_surveyed')})."),
                     "source": "territory_profiles.parquet",
                     "confidence": "high"}]
        keep = ["locality", "settlement_type", "pop_2023", "n_surveyed",
                "emp_salaried", "emp_self_employed", "emp_unemployed",
                "emp_daily_wage", "emp_student", "emp_homemaker",
                "edu_postgrad", "edu_grad_ug", "age_18_24", "age_25_29",
                "travel_le15min", "skilling_yes", "top_sectors",
                "entry_point", "best_timing"]
        p = data["profile"]
        text = (f"Territory profile {params.get('code')}: "
                + "; ".join(f"{_label(k)}: {p[k]}" for k in keep
                            if p.get(k) not in (None, "", "nan")))
        return [{"chunk_id": f"DB-TERR-{params.get('code')}", "text": text,
                 "source": "territory_profiles.parquet", "confidence": "high"}]

    def _exec_db_employer_search(self, params: dict) -> list[dict]:
        data = self._get_db("/db/employer/search", params=params)
        out = []
        for i, e in enumerate((data or {}).get("employers", [])[:3]):
            text = "Surveyed employer: " + "; ".join(
                f"{_label(k)}: {v}" for k, v in e.items() if v is not None)
            out.append({"chunk_id": f"DB-EMPLOYER-{i}", "text": text,
                        "source": "AWS Aurora - tbl_employers_cleaned_dev",
                        "confidence": "high"})
        return out

    def _exec_db_institute_search(self, params: dict) -> list[dict]:
        params = {k: v for k, v in params.items() if k != "locality"}  # all NULL
        data = self._get_db("/db/institute/search", params=params)
        out = []
        for i, inst in enumerate((data or {}).get("institutes", [])[:3]):
            text = "Surveyed institute: " + "; ".join(
                f"{_label(k)}: {v}" for k, v in inst.items() if v is not None)
            out.append({"chunk_id": f"DB-INSTITUTE-{i}", "text": text,
                        "source": "AWS Aurora - tbl_institutes_cleaned_dev",
                        "confidence": "high"})
        return out

    def _exec_schemes(self, params: dict) -> list[dict]:
        data = self._get("/schemes", params=params)
        schemes = (data or {}).get("schemes", [])[:6]
        if not schemes:
            return []
        lines = [f"Government schemes matching "
                 f"'{params.get('need_category', 'all')}' (Active):"]
        for s in schemes:
            lines.append(
                f"  - {s.get('scheme___platform')} ({s.get('level')}): "
                f"provides {str(s.get('what_the_scheme_provides'))[:140]}; "
                f"eligibility: {str(s.get('eligibility_brief'))[:120]}")
        return [{"chunk_id": "DB-SCHEMES", "text": "\n".join(lines),
                 "source": "schemes.parquet (Scheme Knowledge Base)",
                 "confidence": "high"}]