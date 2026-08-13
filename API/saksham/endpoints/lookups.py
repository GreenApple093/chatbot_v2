"""
Step 4 — /schemes and /territory endpoints
Simple filtered reads over the parquet files from Step 1.
No ML — just pandas lookups.
"""

import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

from fastapi import APIRouter
import pandas as pd
from typing import Optional

router = APIRouter()

# ── Load parquet files once at startup ────────────────────────────────────────
_SCHEMES_PATH   = "data/schemes.parquet"
_TERRITORY_PATH = "data/territory_profiles.parquet"

print("[lookups] Loading schemes...")
SCHEMES = pd.read_parquet(_SCHEMES_PATH)

print("[lookups] Loading territory profiles...")
TERR = pd.read_parquet(_TERRITORY_PATH)

print(f"[lookups] Ready — {len(SCHEMES)} schemes, {len(TERR)} territories.")

# Privacy rule from build plan: mask territories with tiny sample sizes
POP_THRESHOLD = 30   # using n_surveyed, not population


# ── /schemes ──────────────────────────────────────────────────────────────────
@router.get("/schemes")
def schemes(
    sector:        Optional[str] = None,
    need_category: Optional[str] = None,
    level:         Optional[str] = None,
    status:        Optional[str] = "Active",
):
    df = SCHEMES.copy()

    if status and "scheme_status" in df.columns:
        df = df[df["scheme_status"].astype(str).str.lower() == status.lower()]

    filters = {
        "need_category":     need_category,
        "scheme___platform": sector,
        "level":             level,
    }
    for col, val in filters.items():
        if val and col in df.columns:
            df = df[df[col].astype(str).str.contains(val, case=False, na=False)]

    KEEP = [
        "scheme_id", "need_category", "scheme___platform", "level",
        "eligibility_brief", "what_the_scheme_provides", "key_benefits",
        "official___source_link", "scheme_type", "administering_authority",
        "min_age", "max_age", "annual_family_income_cap_rs",
        "mh_domicile_required", "scheme_status", "last_verified",
        "use_case_in_saksham",
    ]
    keep_cols = [c for c in KEEP if c in df.columns]
    df = df[keep_cols]

    # Convert every value to a JSON-safe type — handles NaN, NaT, numpy types
    import math
    def safe(v):
        if v is None:
            return None
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        try:
            import numpy as np
            if isinstance(v, (np.integer,)):
                return int(v)
            if isinstance(v, (np.floating,)):
                return None if math.isnan(float(v)) else float(v)
            if isinstance(v, (np.bool_,)):
                return bool(v)
        except ImportError:
            pass
        return v

    records = [
        {k: safe(v) for k, v in row.items()}
        for row in df.to_dict(orient="records")
    ]

    return {
        "schemes":      records,
        "count":        len(records),
        "data_version": "schemes-2026-06",
    }

# ── /territories ──────────────────────────────────────────────────────────────
@router.get("/territories")
def territories():
    """
    Full roster of all territories: id, locality, sub-ward, survey size.
    Lightweight — no profile stats. Use /territory/{code} for a full profile.
    """
    KEEP = ["territory_id", "locality", "sub_ward", "n_surveyed",
            "data_quality_tier"]
    keep_cols = [c for c in KEEP if c in TERR.columns]
    df = TERR[keep_cols].copy()
    records = []
    for row in df.to_dict(orient="records"):
        clean = {k: ("" if (isinstance(v, float) and v != v) else v)
                 for k, v in row.items()}
        records.append(clean)
    return {
        "territories":  records,
        "count":        len(records),
        "data_version": "territory-2026-06",
    }


# ── /territory/{code} ─────────────────────────────────────────────────────────
@router.get("/territory/{code}")
def territory(code: str):
    """
    Return profile for a single territory by its ID (e.g. T1, T45, T108).
    Masks territories with insufficient survey data (n_surveyed < 30).
    """
    # Match by territory_id, case-insensitive
    mask = TERR["territory_id"].astype(str).str.upper() == code.upper()
    row  = TERR[mask]

    if row.empty:
        return {
            "error": f"Territory '{code}' not found. "
                     f"Valid range: T1 to T108."
        }

    d = row.iloc[0].to_dict()

    # Privacy guard — mask territories with too few survey respondents
    n = 0
    try:
        n = int(str(d.get("n_surveyed", "0")).replace(",", "") or 0)
    except (ValueError, TypeError):
        n = 0

    if n > 0 and n < POP_THRESHOLD:
        return {
            "territory_id": code.upper(),
            "locality":     d.get("locality", ""),
            "data":         "Insufficient survey sample — masked for privacy.",
            "n_surveyed":   n,
            "data_quality": d.get("data_quality_tier", "Low"),
        }

    # Clean up NaN values so JSON serialisation doesn't fail
    clean = {
        k: ("" if (isinstance(v, float) and v != v) else v)
        for k, v in d.items()
    }

    return {
        "territory_id": code.upper(),
        "profile":      clean,
        "data_version": "territory-2026-06",
    }


# ── Tool definitions for the LLM (wired in by Gateway — Step 5) ───────────────
LOOKUP_SCHEMES_TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_schemes",
        "description": (
            "Look up government schemes and programmes available to "
            "H-West Ward residents. Filter by sector or need category. "
            "Always cite the 'official___source_link' in your answer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sector": {
                    "type": "string",
                    "description": "Sector or scheme name keyword e.g. 'Beauty', 'MUDRA', 'skill'."
                },
                "need_category": {
                    "type": "string",
                    "description": "Need category e.g. 'Entrepreneurship', 'Scholarship', 'Skilling'."
                },
                "level": {
                    "type": "string",
                    "description": "Scheme level: 'National' or 'Maharashtra'."
                },
            },
            "required": [],
        },
    },
}

GET_TERRITORY_TOOL = {
    "type": "function",
    "function": {
        "name": "get_territory",
        "description": (
            "Get survey-based profile for a specific H-West Ward territory "
            "by its ID (T1 to T108). Returns employment mix, skilling "
            "interest, top sectors, and demographic data."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Territory ID e.g. 'T1', 'T45', 'T108'."
                },
            },
            "required": ["code"],
        },
    },
}