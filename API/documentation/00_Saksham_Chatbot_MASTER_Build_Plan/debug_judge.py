"""
Standalone debug script — reproduces the judge call exactly as llm_layer.py does,
but prints the RAW judge response so we can see why JSON parsing fails.
Run from C:\\Users\\RC\\Desktop\\API\\saksham with .venv311 active.
"""
import requests

PROXY_CHAT = "http://localhost:4000/chat/completions"

context = (
    "[DB-AREA] Area profile for Khar West (region level): region=Khar West; "
    "total_candidates=31111; avg_skill_readiness=6.3780457516339869; "
    "avg_job_readiness_pct=0.14358598726114649682; "
    "avg_financial_constraint_pct=0.12451764705882352941; localities_count=216; "
    "top_3_preferred_sectors=IT-ITeS (Information Technology & ITeS) | Retail & Wholesale Trade | Construction & Infrastructure; "
    "top_3_preferred_roles=Customer Service | Office Assistant | Retail Assistant; "
    "most_common_barrier_cluster=Mixed Barriers Review; predicted_training_uptake_rate=high; "
    "predicted_employment_intervention_priority=2.6\n"
    "(source: AWS Aurora — tbl_analytics_area_insights_dev | confidence: high)"
)

draft = (
    "Employment profile of Khar West: Total candidates: 31,111 [CHUNK-0007]. "
    "Average skill readiness: 6.38/10 [CHUNK-0007]. Average job-readiness percentage: 14.36% [CHUNK-0007]. "
    "Top sectors: IT-ITeS, Retail & Wholesale Trade, Construction & Infrastructure [CHUNK-0007]."
)

resp = requests.post(PROXY_CHAT, json={
    "model": "saksham-judge",
    "response_format": {"type": "json_object"},
    "messages": [{"role": "user", "content": (
        f"Context (verified source material):\n{context}\n\n"
        f"Answer to evaluate:\n{draft}\n\n"
        "Task: Check whether every factual claim in the Answer "
        "is directly supported by the Context.\n\n"
        "Reply with ONLY a JSON object in this exact format:\n"
        '{"grounded": true or false, '
        '"unsupported": ["list any claims not in context, or empty list"], '
        '"score": 0.0 to 1.0}'
    )}],
    "max_tokens": 300
}, timeout=60)

print("STATUS:", resp.status_code)
print("RAW BODY:")
print(resp.text)
