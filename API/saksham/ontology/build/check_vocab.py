"""
Saksham Ontology - label vocabulary + dedup diagnostic
=======================================================
Explains the two anomalies from the Step 4 sanity check:
  - financially_stable=0 and high_gig_ready=0 (label values in the DB
    probably differ from the exact strings db_analytics matches on)
  - total_candidates=26,436 vs ~45k identified (NULL candidate_id rows?)

Read-only. Run from project root:
    python ontology\\build\\check_vocab.py
Paste the output back - it dictates a small db_analytics label-matching patch.
"""

import os, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for line in (ROOT / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

import boto3
client = boto3.client("rds-data", region_name=os.getenv("AWS_REGION", "ap-south-1"))

QUERIES = {
    "candidate_id_coverage": """
        SELECT COUNT(*) AS total_rows,
               COUNT(candidate_id) AS rows_with_id,
               COUNT(DISTINCT candidate_id) AS distinct_ids
        FROM tbl_analytics_dataset_dev""",
    "financial_situation_labels": """
        SELECT financial_situation_label, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY financial_situation_label ORDER BY n DESC LIMIT 15""",
    "gig_readiness_labels": """
        SELECT gig_readiness_label, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY gig_readiness_label ORDER BY n DESC LIMIT 15""",
    "job_readiness_labels": """
        SELECT job_readiness_label, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY job_readiness_label ORDER BY n DESC LIMIT 15""",
    "employment_status_values": """
        SELECT employment_status_normalised, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY employment_status_normalised ORDER BY n DESC LIMIT 15""",
    "age_group_values": """
        SELECT age_group, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY age_group ORDER BY n DESC LIMIT 10""",
    "financial_constraint_levels": """
        SELECT financial_constraint_level, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY financial_constraint_level ORDER BY n DESC LIMIT 15""",
    "candidates_per_data_load": """
        SELECT report_run_date, COUNT(DISTINCT candidate_id) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY report_run_date ORDER BY report_run_date DESC LIMIT 12""",
}

for name, sql in QUERIES.items():
    print(f"\n=== {name} ===")
    try:
        resp = client.execute_statement(
            resourceArn=os.environ["AWS_CLUSTER_ARN"],
            secretArn=os.environ["AWS_SECRET_ARN"],
            database=os.getenv("AWS_DB_NAME", "saksham_db_dev"),
            sql=sql, includeResultMetadata=True)
        cols = [c["label"] for c in resp["columnMetadata"]]
        for rec in resp.get("records", []):
            vals = [None if c.get("isNull") else next(iter(c.values())) for c in rec]
            print("  ", dict(zip(cols, vals)))
    except Exception as e:
        print("   FAILED:", str(e)[:200])