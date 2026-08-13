"""
db_analytics.py  —  Component 1 extension  (Ontology Step 4 revision)
Connects Intelligence API to AWS Aurora (saksham_db_dev) via RDS Data API.
Adds 4 endpoints: /area/{locality}, /candidate/aggregate, /employer/search, /institute/search
Privacy rules enforced at query level — no PII fields ever returned.

STEP 4 FIXES (verified against live data, 12 Jul 2026):
  1. tbl_analytics_area_insights_dev holds ~6 report runs per locality
     (804 rows ≈ 134 localities). /area exact match now takes the LATEST
     run (ORDER BY report_run_date DESC); the region fallback now
     aggregates over one-row-per-locality (DISTINCT ON latest run) instead
     of summing across all runs (~6x inflation).
  2. tbl_analytics_dataset_dev holds 153,325 rows against ~45k candidates
     (multiple loads). /candidate/aggregate now counts
     DISTINCT candidate_id, not raw rows (~3.4x inflation fixed).
Response shapes are unchanged; only additive keys ('count_basis',
'report_run_date') appear.
"""

import os
import logging
import boto3
from botocore.exceptions import ClientError
from fastapi import APIRouter, HTTPException, Query
from typing import Optional

logger = logging.getLogger("db_analytics")

AWS_REGION        = os.getenv("AWS_REGION", "ap-south-1")
CLUSTER_ARN       = os.getenv("AWS_CLUSTER_ARN", "")
SECRET_ARN        = os.getenv("AWS_SECRET_ARN", "")
DB_NAME           = os.getenv("AWS_DB_NAME", "saksham_db_dev")
ACCESS_KEY_ID     = os.getenv("AWS_ACCESS_KEY_ID", "")
SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")

MIN_AGGREGATION   = 5

router = APIRouter(prefix="/db", tags=["analytical-db"])


def _get_client():
    kwargs = dict(region_name=AWS_REGION)
    if ACCESS_KEY_ID and SECRET_ACCESS_KEY:
        kwargs["aws_access_key_id"]     = ACCESS_KEY_ID
        kwargs["aws_secret_access_key"] = SECRET_ACCESS_KEY
    return boto3.client("rds-data", **kwargs)


def _run(sql: str, params: list | None = None) -> list[dict]:
    if not CLUSTER_ARN or not SECRET_ARN:
        raise HTTPException(status_code=503, detail="AWS DB not configured")
    client = _get_client()
    kwargs = dict(
        resourceArn=CLUSTER_ARN,
        secretArn=SECRET_ARN,
        database=DB_NAME,
        sql=sql,
        includeResultMetadata=True,
    )
    if params:
        kwargs["parameters"] = params
    try:
        resp = client.execute_statement(**kwargs)
    except ClientError as e:
        logger.error("RDS error: %s", e)
        raise HTTPException(status_code=502, detail="Database query failed")

    cols = [c["label"] for c in resp.get("columnMetadata", [])]
    rows = []
    for record in resp.get("records", []):
        row = {}
        for col, cell in zip(cols, record):
            if "isNull" in cell and cell["isNull"]:
                val = None
            else:
                val = next(iter(cell.values()))
            row[col] = val
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Endpoint 1 — /db/area/{locality}
# ---------------------------------------------------------------------------
@router.get("/area/{locality}")
def get_area_profile(locality: str):
    # FIX 1a: latest report run for this locality, not an arbitrary one
    sql_exact = """
        SELECT locality, region, candidates_surveyed,
            employment_group_distribution, top_3_preferred_roles,
            top_3_preferred_sectors, mean_digital_tier,
            mean_skill_readiness_score, pct_high_or_very_high_job_readiness,
            pct_critical_or_marginal_financial_constraint,
            most_common_barrier_cluster, most_common_aspiration_mismatch,
            predicted_training_uptake_rate,
            predicted_employment_intervention_priority,
            predicted_coverage_gap_risk, predicted_data_reliability,
            area_insight, report_run_date
        FROM tbl_analytics_area_insights_dev
        WHERE LOWER(locality) = LOWER(:locality)
        ORDER BY report_run_date DESC NULLS LAST
        LIMIT 1
    """
    rows = _run(sql_exact, [{"name": "locality", "value": {"stringValue": locality}}])
    if rows:
        return {"locality": locality, "match_type": "locality",
                "profile": rows[0], "source": "tbl_analytics_area_insights_dev"}

    # FIX 1b: region aggregation over ONE latest row per locality — the old
    # version summed candidates_surveyed across all ~6 report runs.
    sql_region = """
        SELECT
            region,
            SUM(candidates_surveyed) AS total_candidates,
            AVG(CASE WHEN mean_skill_readiness_score ~ '^[0-9.]+$'
                     THEN CAST(mean_skill_readiness_score AS NUMERIC) END) AS avg_skill_readiness,
            AVG(CASE WHEN pct_high_or_very_high_job_readiness ~ '^[0-9.]+$'
                     THEN CAST(pct_high_or_very_high_job_readiness AS NUMERIC) END) AS avg_job_readiness_pct,
            AVG(CASE WHEN pct_critical_or_marginal_financial_constraint ~ '^[0-9.]+$'
                     THEN CAST(pct_critical_or_marginal_financial_constraint AS NUMERIC) END) AS avg_financial_constraint_pct,
            COUNT(*) AS localities_count
        FROM (
            SELECT DISTINCT ON (locality) *
            FROM tbl_analytics_area_insights_dev
            WHERE LOWER(region) = LOWER(:region)
            ORDER BY locality, report_run_date DESC NULLS LAST
        ) latest
        GROUP BY region
        LIMIT 1
    """
    sql_top = """
        SELECT top_3_preferred_sectors, top_3_preferred_roles,
               most_common_barrier_cluster, predicted_training_uptake_rate,
               predicted_employment_intervention_priority
        FROM (
            SELECT DISTINCT ON (locality) *
            FROM tbl_analytics_area_insights_dev
            WHERE LOWER(region) = LOWER(:region)
            ORDER BY locality, report_run_date DESC NULLS LAST
        ) latest
        ORDER BY candidates_surveyed DESC
        LIMIT 1
    """
    param = [{"name": "region", "value": {"stringValue": locality}}]
    region_rows = _run(sql_region, param)
    if not region_rows:
        raise HTTPException(status_code=404, detail=f"No area profile found for: {locality}")
    top_rows = _run(sql_top, param)
    profile = region_rows[0]
    if top_rows:
        profile.update(top_rows[0])
    return {"locality": locality, "match_type": "region",
            "profile": profile, "source": "tbl_analytics_area_insights_dev"}


# ---------------------------------------------------------------------------
# Endpoint 2 — /db/candidate/aggregate
# VOCAB REVISION (from check_vocab.py, 13 Jul 2026 — real label values):
#   job_readiness_label:  Incomplete data / Very Low / Low / Moderate / High
#   gig_readiness_label:  Not Ready / Somewhat Ready / Ready with Support / Incomplete data
#   financial_situation_label: behavioural awareness labels (No Clear Pattern /
#       Aware and Stable / Striving / Struggling / Resigned) — NOT surplus bands;
#       surplus/deficit lives in financial_constraint_level (matched via LIKE)
#   age_group: Youth Entry / Early Career / Establishing Career / Mid-Career /
#       Experienced — numeric filters use age_calculated via age_min/age_max
# DEDUP REVISION: candidates carry different labels across data loads (per-label
# sums exceeded distinct IDs), so counts run on the LATEST row per candidate
# (DISTINCT ON candidate_id ORDER BY report_run_date DESC), filters applied to
# that current-state row.
# ---------------------------------------------------------------------------
@router.get("/candidate/aggregate")
def get_candidate_aggregate(
    territory:         Optional[str] = Query(None),
    age_group:         Optional[str] = Query(None),
    gender:            Optional[str] = Query(None),
    employment_status: Optional[str] = Query(None),
    age_min:           Optional[int] = Query(None, ge=14, le=60),
    age_max:           Optional[int] = Query(None, ge=14, le=60),
):
    where_clauses = ["1=1"]
    params = []

    if territory:
        # Accepts either "Territory N" (T1-T108 style) or a ward/locality name
        # e.g. "Khar West" / "Gazdhar Bandh" via street_and_locality_name free text
        if territory.lower().startswith("territory"):
            where_clauses.append("LOWER(territory_name) = LOWER(:territory)")
            params.append({"name": "territory", "value": {"stringValue": territory}})
        else:
            where_clauses.append("LOWER(street_and_locality_name) LIKE LOWER(:territory)")
            params.append({"name": "territory", "value": {"stringValue": f"%{territory}%"}})
    if age_group:
        where_clauses.append("age_group = :age_group")
        params.append({"name": "age_group", "value": {"stringValue": age_group}})
    if gender:
        where_clauses.append("LOWER(gender_clean) = LOWER(:gender)")
        params.append({"name": "gender", "value": {"stringValue": gender}})
    if employment_status:
        where_clauses.append("LOWER(employment_status_normalised) LIKE LOWER(:emp)")
        params.append({"name": "emp", "value": {"stringValue": f"%{employment_status}%"}})
    if age_min is not None:
        where_clauses.append(
            "(CASE WHEN age_calculated::text ~ '^[0-9]+(\\.[0-9]+)?$' "
            "THEN (age_calculated)::numeric END) >= :age_min")
        params.append({"name": "age_min", "value": {"longValue": age_min}})
    if age_max is not None:
        where_clauses.append(
            "(CASE WHEN age_calculated::text ~ '^[0-9]+(\\.[0-9]+)?$' "
            "THEN (age_calculated)::numeric END) <= :age_max")
        params.append({"name": "age_max", "value": {"longValue": age_max}})

    where = " AND ".join(where_clauses)

    sql = f"""
        SELECT
            COUNT(*) AS total_candidates,
            COUNT(CASE WHEN LOWER(job_readiness_label) IN ('high','very high','moderate') THEN 1 END) AS moderate_or_high_job_ready,
            COUNT(CASE WHEN LOWER(job_readiness_label) IN ('high','very high')            THEN 1 END) AS high_job_ready,
            COUNT(CASE WHEN LOWER(gig_readiness_label) = 'ready with support'             THEN 1 END) AS gig_ready_with_support,
            COUNT(CASE WHEN LOWER(gig_readiness_label) = 'somewhat ready'                 THEN 1 END) AS gig_somewhat_ready,
            COUNT(CASE WHEN digital_readiness_tier >= 3                                   THEN 1 END) AS high_digital,
            COUNT(CASE WHEN LOWER(financial_constraint_level) LIKE '%critical%'
                        OR LOWER(financial_constraint_level) LIKE '%marginal%'
                        OR LOWER(financial_constraint_level) LIKE '%deficit%'             THEN 1 END) AS financially_strained,
            COUNT(CASE WHEN LOWER(financial_constraint_level) LIKE '%surplus%'            THEN 1 END) AS financially_stable,
            COUNT(CASE WHEN LOWER(financial_situation_label) = 'aware and struggling'
                        OR LOWER(financial_situation_label) = 'aware and resigned'        THEN 1 END) AS financially_aware_struggling,
            COUNT(CASE WHEN LOWER(employment_status_normalised) LIKE '%unemployed%'       THEN 1 END) AS unemployed_count,
            COUNT(CASE WHEN LOWER(employment_status_normalised) LIKE '%employed%'
                        AND LOWER(employment_status_normalised) NOT LIKE '%unemployed%'   THEN 1 END) AS employed_count,
            COUNT(CASE WHEN LOWER(employment_status_normalised) LIKE '%homemaker%'        THEN 1 END) AS homemaker_count
        FROM (
            SELECT DISTINCT ON (candidate_id) *
            FROM tbl_analytics_dataset_dev
            ORDER BY candidate_id, report_run_date DESC NULLS LAST
        ) latest
        WHERE {where}
    """
    rows = _run(sql, params if params else None)
    if not rows:
        return {"error": "No data found"}

    total = rows[0].get("total_candidates") or 0
    if isinstance(total, str):
        total = int(total)

    if total < MIN_AGGREGATION:
        return {
            "total_candidates": total,
            "note": f"Insufficient sample (n < {MIN_AGGREGATION}) — breakdown suppressed per privacy rules.",
        }

    return {
        "filters": {"territory": territory, "age_group": age_group,
                    "gender": gender, "employment_status": employment_status,
                    "age_min": age_min, "age_max": age_max},
        "summary": rows[0],
        "count_basis": ("latest record per distinct candidate (current state, "
                        "deduplicated across data loads)"),
        "base_note": ("The analytics dataset holds the processed candidate "
                      "subset; the ward-identified total in the Collector "
                      "snapshot is larger."),
        "source": "tbl_analytics_dataset_dev",
        "privacy_note": "Aggregated counts only. No individual records returned.",
    }


# ---------------------------------------------------------------------------
# Endpoint 3 — /db/employer/search   (unchanged)
# ---------------------------------------------------------------------------
@router.get("/employer/search")
def search_employers(
    sector:   Optional[str] = Query(None),
    locality: Optional[str] = Query(None),
    eqi_tier: Optional[str] = Query(None),
    limit:    int           = Query(10, ge=1, le=30),
):
    where_clauses = ["1=1"]
    params = []

    if sector:
        where_clauses.append("LOWER(primary_sector_clean) LIKE LOWER(:sector)")
        params.append({"name": "sector", "value": {"stringValue": f"%{sector}%"}})
    if locality:
        where_clauses.append("LOWER(near_hwest_street) LIKE LOWER(:locality)")
        params.append({"name": "locality", "value": {"stringValue": f"%{locality}%"}})
    if eqi_tier:
        where_clauses.append("LOWER(eqi_tier) = LOWER(:eqi_tier)")
        params.append({"name": "eqi_tier", "value": {"stringValue": eqi_tier}})

    where = " AND ".join(where_clauses)
    params.append({"name": "lim", "value": {"longValue": limit}})

    sql = f"""
        SELECT
            establishment_name_clean        AS establishment_name,
            primary_sector_clean            AS sector,
            near_hwest_street                AS location_area,
            organisation_type_clean         AS org_type,
            total_workforce_parsed          AS total_workforce,
            typical_monthly_wage,
            total_hires_last_12_months_parsed AS recent_hires,
            expected_hiring_trend_clean     AS hiring_trend,
            critical_skills,
            eqi_tier                        AS quality_tier,
            govt_scheme_affiliation         AS scheme_affiliation,
            city_clean                      AS city
        FROM tbl_employers_cleaned_dev
        WHERE {where}
        ORDER BY eqi_tier ASC NULLS LAST
        LIMIT :lim
    """
    rows = _run(sql, params)
    return {
        "filters": {"sector": sector, "locality": locality, "eqi_tier": eqi_tier},
        "count": len(rows),
        "employers": rows,
        "source": "tbl_employers_cleaned_dev",
        "privacy_note": "Contact details excluded per DPDP rules.",
    }


# ---------------------------------------------------------------------------
# Endpoint 4 — /db/institute/search   (unchanged)
# Verified: is_h_west_ward is TEXT with values 'Yes' / 'No' — not boolean
# NOTE (data reality): institute `locality` is NULL for all rows — callers
# should filter by sector, not locality.
# ---------------------------------------------------------------------------
@router.get("/institute/search")
def search_institutes(
    locality:    Optional[str] = Query(None),
    sector:      Optional[str] = Query(None),
    iqi_tier:    Optional[str] = Query(None),
    h_west_only: bool          = Query(True),
    limit:       int           = Query(10, ge=1, le=30),
):
    where_clauses = ["1=1"]
    params = []

    if h_west_only:
        where_clauses.append("LOWER(is_h_west_ward) = 'yes'")
    if locality:
        where_clauses.append("LOWER(locality) LIKE LOWER(:locality)")
        params.append({"name": "locality", "value": {"stringValue": f"%{locality}%"}})
    if sector:
        where_clauses.append("LOWER(sectors_normalized) LIKE LOWER(:sector)")
        params.append({"name": "sector", "value": {"stringValue": f"%{sector}%"}})
    if iqi_tier:
        where_clauses.append("LOWER(iqi_tier_label) = LOWER(:iqi_tier)")
        params.append({"name": "iqi_tier", "value": {"stringValue": iqi_tier}})

    where = " AND ".join(where_clauses)
    params.append({"name": "lim", "value": {"longValue": limit}})

    sql = f"""
        SELECT
            institute_name_cleaned          AS institute_name,
            locality,
            city,
            sectors_normalized               AS sectors,
            course_name,
            delivery_modes,
            placement_rate_category          AS placement_rate,
            iqi_tier_label                    AS quality_tier,
            batch_size_category              AS batch_size,
            ownership_type,
            learner_constraints,
            collaboration_willingness_cleaned AS collaboration_willingness
        FROM tbl_institutes_cleaned_dev
        WHERE {where}
        ORDER BY iqi_tier_label ASC NULLS LAST
        LIMIT :lim
    """
    rows = _run(sql, params)
    return {
        "filters": {"locality": locality, "sector": sector,
                    "iqi_tier": iqi_tier, "h_west_only": h_west_only},
        "count": len(rows),
        "institutes": rows,
        "source": "tbl_institutes_cleaned_dev",
        "privacy_note": "Contact details excluded per DPDP rules.",
    }


# ---------------------------------------------------------------------------
# Tool definitions (unchanged)
# ---------------------------------------------------------------------------
GET_AREA_TOOL = {
    "type": "function",
    "function": {
        "name": "get_area_profile",
        "description": "Get aggregated livelihood profile for a locality or ward in H/West. Returns employment distribution, preferred sectors, job readiness stats, and intervention priorities.",
        "parameters": {
            "type": "object",
            "properties": {
                "locality": {"type": "string",
                             "description": "Locality or ward name e.g. 'Khar West', 'Bandra West', 'Gazdhar Bandh'"}
            },
            "required": ["locality"],
        },
    },
}

GET_CANDIDATE_AGGREGATE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_candidate_aggregate",
        "description": "Get aggregated candidate statistics for a territory or demographic slice. Returns job readiness, employment status, and financial situation counts. Never returns individual records.",
        "parameters": {
            "type": "object",
            "properties": {
                "territory":         {"type": "string"},
                "age_group":         {"type": "string"},
                "gender":            {"type": "string"},
                "employment_status": {"type": "string"},
            },
            "required": [],
        },
    },
}

SEARCH_EMPLOYERS_TOOL = {
    "type": "function",
    "function": {
        "name": "search_employers",
        "description": "Search employers in H/West Ward by sector or location. Returns establishment-level hiring and wage data.",
        "parameters": {
            "type": "object",
            "properties": {
                "sector":   {"type": "string"},
                "locality": {"type": "string"},
                "eqi_tier": {"type": "string"},
            },
            "required": [],
        },
    },
}

SEARCH_INSTITUTES_TOOL = {
    "type": "function",
    "function": {
        "name": "search_institutes",
        "description": "Search training institutes in H/West Ward by locality or sector. Returns course, placement rate, and quality tier data.",
        "parameters": {
            "type": "object",
            "properties": {
                "locality": {"type": "string"},
                "sector":   {"type": "string"},
                "iqi_tier": {"type": "string"},
            },
            "required": [],
        },
    },
}