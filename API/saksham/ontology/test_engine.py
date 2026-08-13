"""
Saksham Ontology - Step 4 gate: engine plan + assembly test
Run from project root (no services needed - fully offline):
    python -m ontology.test_engine
Exit 0 = gate passed.
"""

import json
from ontology.engine import OntologyEngine, EvidencePack

# (query, expected_action_in, expected_endpoints_subset, expect_refusal)
CASES = [
    ("If a skilling program has to be run in Gazdher Bandh area of H West ward, "
     "what would be the most relevant programs? Also, design the course timeline "
     "and structure.",
     {"RCM"}, {"retrieve", "db_area", "db_institute_search", "schemes"}, False),

    ("How many people from H West ward may be interested in building a career "
     "in the EV ecosystem? Predict based on interest in similar areas.",
     {"DSC"}, {"retrieve"}, False),

    ("Companies struggle with retention when they hire people from this ward. "
     "What should we say to these companies to increase their retention?",
     {"RCM"}, {"retrieve", "db_employer_search"}, False),

    ("Compare job readiness between Gazdhar Bandh and Khotwadi.",
     {"CMP"}, {"retrieve", "db_area", "db_candidate_agg"}, False),

    ("Why is unemployment high among women in Khar Danda?",
     {"EXP"}, {"retrieve", "db_candidate_agg"}, False),

    ("How many unemployed women are there in Santacruz West?",
     {"DSC"}, {"retrieve", "db_candidate_agg"}, False),

    ("What is the local political sentiment in Bandra West?",
     set(), set(), True),
]


def dry_run_gate(engine: OntologyEngine) -> int:
    failures = 0
    for query, want_actions, want_eps, want_refusal in CASES:
        plan = engine.build_plan(query)
        cls = plan.classification
        if want_refusal:
            ok = plan.refusal is not None
            print(f"[{'PASS' if ok else 'FAIL'}] R1 refusal: {query[:55]}")
            failures += 0 if ok else 1
            continue
        eps = {s["endpoint"] for s in plan.steps}
        ok_a = want_actions.issubset(cls.actions)
        ok_e = want_eps.issubset(eps)
        ok = ok_a and ok_e and plan.refusal is None
        print(f"[{'PASS' if ok else 'FAIL'}] {query[:55]:<55}")
        print(f"        intents={cls.intent_codes}")
        print(f"        steps  ={sorted(eps)}"
              + ("" if ok_e else f"  MISSING {sorted(want_eps - eps)}"))
        if plan.scaffolds:
            print(f"        scaffolds={[s['chunk_id'] for s in plan.scaffolds]}")
        failures += 0 if ok else 1
    return failures


def mocked_execution_gate(engine: OntologyEngine) -> int:
    """Stub every HTTP call and run the full process() to validate assembly."""
    import requests

    class _FakeResp:
        def __init__(self, payload, status=200):
            self._p, self.status_code = payload, status
        def raise_for_status(self): pass
        def json(self): return self._p

    def fake_get(url, params=None, timeout=None):
        if "/db/area/" in url:
            return _FakeResp({"locality": "Gazdhar Bandh", "match_type": "locality",
                              "profile": {"locality": "Gazdhar Bandh",
                                          "region": "Santacruz West",
                                          "candidates_surveyed": 9271,
                                          "top_3_preferred_sectors": "Retail; BFSI; Apparel",
                                          "predicted_training_uptake_rate": "0.42",
                                          "report_run_date": "2026-07-01"}})
        if "/db/candidate/aggregate" in url:
            return _FakeResp({"summary": {"total_candidates": 9271,
                                          "unemployed_count": 812,
                                          "high_job_ready": 2210},
                              "count_basis": "distinct candidates"})
        if "/db/employer/search" in url:
            return _FakeResp({"employers": [{"establishment_name": "Acme Textiles",
                                             "sector": "Textile",
                                             "typical_monthly_wage": "18000-24000"}]})
        if "/db/institute/search" in url:
            return _FakeResp({"institutes": [{"institute_name": "Vocskill",
                                              "course_name": "Retail Associate",
                                              "placement_rate": "70-90%"}]})
        if "/schemes" in url:
            return _FakeResp({"schemes": [{"scheme___platform": "PMKVY 4.0",
                                           "level": "National",
                                           "what_the_scheme_provides": "Free short-term skilling",
                                           "eligibility_brief": "15-45, Indian citizen"}]})
        if "/territory/" in url:
            return _FakeResp({"profile": {"locality": "Bandh Creek Road 1, Gazdhar Bandh",
                                          "n_surveyed": 812, "settlement_type": "Chawl"}})
        return _FakeResp({}, 404)

    def fake_post(url, json=None, timeout=None):
        return _FakeResp({"chunks": [
            {"chunk_id": "TIERA-0034", "text": "59,824 households covered...",
             "source": "Collector Snapshot", "confidence": "high"},
            {"chunk_id": "CHUNK-0102", "text": "Barriers: lack of time 18,698...",
             "source": "Snapshot Report", "confidence": "high"}]})

    orig_get, orig_post = requests.get, requests.post
    requests.get, requests.post = fake_get, fake_post
    try:
        pack: EvidencePack = engine.process(
            "What skilling programmes should we run for women in Gazdhar Bandh, "
            "and how should the course be structured?")
    finally:
        requests.get, requests.post = orig_get, orig_post

    checks = {
        "has chunks":            len(pack.chunks) >= 5,
        "tier A tagged":         any(c.get("tier") == "A" for c in pack.chunks),
        "area evidence":         any(c["chunk_id"].startswith("DB-AREA") for c in pack.chunks),
        "cohort evidence":       any(c["chunk_id"].startswith("DB-CANDIDATE") for c in pack.chunks),
        "scheme evidence":       any(c["chunk_id"] == "DB-SCHEMES" for c in pack.chunks),
        "contract fallback on":  pack.contract.get("allow_fallback") is True,
        "location resolved":     "Gazdhar Bandh" in pack.locations,
        "RCM intent":            any(i.startswith("RCM") for i in pack.intents),
        "plan logged":           len(pack.plan_log) >= 4,
    }
    failures = 0
    for name, ok in checks.items():
        print(f"[{'PASS' if ok else 'FAIL'}] assembly: {name}")
        failures += 0 if ok else 1
    if failures == 0:
        print("\n  sample contract:",
              json.dumps({k: pack.contract[k] for k in
                          ("intents", "domain", "allow_fallback", "locations")},
                         ensure_ascii=False))
    return failures


def main():
    engine = OntologyEngine()
    f = dry_run_gate(engine)
    print()
    f += mocked_execution_gate(engine)
    print(f"\n{'GATE PASSED' if f == 0 else f'GATE FAILED ({f} checks)'}")
    raise SystemExit(0 if f == 0 else 1)


if __name__ == "__main__":
    main()
