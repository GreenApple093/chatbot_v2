"""
Saksham Ontology Track - Step 1: Ground-truth input dump
=========================================================
Purpose : Extract the real vocabulary the ontology must be grounded in
          (localities, territory names, scheme categories, knowledge themes)
          so the gazetteer and tier registry are built from actual data,
          never from guessed names.

Run from the project root:
    cd C:\\Users\\RC\\Desktop\\API\\saksham
    .venv311\\Scripts\\Activate.ps1
    python ontology\\build\\dump_inputs.py

Output  : ontology\\ontology_inputs_dump.json   <-- send this file back

Safety  : READ-ONLY. Runs SELECT-only SQL against Aurora. Writes exactly one
          file (the output JSON). Never prints or stores credential VALUES -
          only which key NAMES exist. Grouped address strings are capped and
          filtered with HAVING COUNT(*) >= 5 (MIN_AGGREGATION discipline).
          If the Aurora section fails, everything else still completes.
"""

import json
import os
import re
import sys
import platform
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = ROOT / "ontology" / "ontology_inputs_dump.json"

RESULT = {
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "machine": platform.node(),
    "python": sys.version.split()[0],
    "project_root": str(ROOT),
    "sections": {},
}


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------

def clean(obj):
    """Recursively convert pandas/numpy values into JSON-safe primitives."""
    import math
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, float):
        return None if math.isnan(obj) or math.isinf(obj) else obj
    if isinstance(obj, (str, int, bool)):
        return obj
    # numpy scalars, Timestamps, Decimals, etc.
    item = getattr(obj, "item", None)
    if callable(item):
        try:
            return clean(item())
        except Exception:
            pass
    return str(obj)


def record(name, ok, data=None, error=None):
    RESULT["sections"][name] = {
        "ok": bool(ok),
        "data": clean(data) if data is not None else None,
        "error": str(error) if error else None,
    }
    status = "OK  " if ok else "FAIL"
    print(f"[{status}] {name}" + (f"  -> {error}" if error else ""))


# ----------------------------------------------------------------------------
# 1. territory_profiles.parquet  (Component 1 - 108 territories)
# ----------------------------------------------------------------------------

def dump_territory_profiles():
    import pandas as pd
    path = ROOT / "data" / "territory_profiles.parquet"
    df = pd.read_parquet(path)
    want = [
        "territory_id", "locality", "sub_ward", "sub_ward_section",
        "settlement_type", "data_quality_tier", "n_surveyed",
        "pop_2023", "coordinates",
    ]
    cols = [c for c in want if c in df.columns]
    rows = df[cols].to_dict("records")
    return {
        "path": str(path),
        "row_count": int(len(df)),
        "columns_all": list(df.columns),
        "rows": rows,
    }


# ----------------------------------------------------------------------------
# 2. schemes.parquet  (40 schemes)
# ----------------------------------------------------------------------------

def dump_schemes():
    import pandas as pd
    path = ROOT / "data" / "schemes.parquet"
    df = pd.read_parquet(path)
    want = [
        "scheme_id", "scheme___platform", "need_category", "level",
        "scheme_type", "administering_authority", "scheme_status",
        "target_categories", "min_age", "max_age",
    ]
    cols = [c for c in want if c in df.columns]

    def distinct(col):
        if col not in df.columns:
            return []
        return sorted({str(v) for v in df[col].dropna().unique()})

    return {
        "path": str(path),
        "row_count": int(len(df)),
        "columns_all": list(df.columns),
        "rows": df[cols].to_dict("records"),
        "distinct_need_category": distinct("need_category"),
        "distinct_level": distinct("level"),
        "distinct_scheme_type": distinct("scheme_type"),
        "distinct_status": distinct("scheme_status"),
    }


# ----------------------------------------------------------------------------
# 3. knowledge_base.jsonl  (251 chunks - themes/geographies drive doc_tiers)
# ----------------------------------------------------------------------------

def dump_knowledge_base():
    path = ROOT / "knowledge" / "knowledge_base.jsonl"
    themes, geos, langs, chunks = {}, {}, {}, []
    n = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n += 1
            try:
                c = json.loads(line)
            except Exception:
                continue
            theme = str(c.get("theme", ""))
            geo = str(c.get("geography", ""))
            lang = str(c.get("language", ""))
            themes[theme] = themes.get(theme, 0) + 1
            geos[geo] = geos.get(geo, 0) + 1
            langs[lang] = langs.get(lang, 0) + 1
            chunks.append({
                "chunk_id": c.get("chunk_id"),
                "chunk_name": c.get("chunk_name"),
                "theme": theme,
                "geography": geo,
                "language": lang,
                "confidence": c.get("confidence"),
                "source": str(c.get("source", ""))[:90],
            })
    return {
        "path": str(path),
        "chunk_count": n,
        "themes": dict(sorted(themes.items(), key=lambda kv: -kv[1])),
        "geographies": dict(sorted(geos.items(), key=lambda kv: -kv[1])),
        "languages": langs,
        "chunks": chunks,
    }


# ----------------------------------------------------------------------------
# 4. .env key NAMES (never values) + env keys referenced by db_analytics.py
# ----------------------------------------------------------------------------

def dump_env_key_names():
    names = []
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            names.append(line.split("=", 1)[0].strip())
    referenced = []
    da_path = ROOT / "endpoints" / "db_analytics.py"
    if da_path.exists():
        src = da_path.read_text(encoding="utf-8", errors="replace")
        pat = re.compile(
            r"os\.(?:getenv|environ(?:\.get)?)\s*[\(\[]\s*['\"]([A-Z0-9_]+)['\"]"
        )
        referenced = sorted(set(pat.findall(src)))
    return {
        "dotenv_key_names": names,
        "db_analytics_exists": da_path.exists(),
        "env_keys_referenced_in_db_analytics": referenced,
    }


# ----------------------------------------------------------------------------
# 5. Aurora (RDS Data API) - SELECT-only, each query independent
# ----------------------------------------------------------------------------

AURORA_QUERIES = {
    "table_row_counts": """
        SELECT 'tbl_analytics_dataset_dev' AS t, COUNT(*) AS n FROM tbl_analytics_dataset_dev
        UNION ALL SELECT 'tbl_analytics_area_insights_dev', COUNT(*) FROM tbl_analytics_area_insights_dev
        UNION ALL SELECT 'tbl_employers_cleaned_dev', COUNT(*) FROM tbl_employers_cleaned_dev
        UNION ALL SELECT 'tbl_institutes_cleaned_dev', COUNT(*) FROM tbl_institutes_cleaned_dev
    """,
    "area_localities": """
        SELECT locality, region, candidates_surveyed
        FROM tbl_analytics_area_insights_dev
        ORDER BY region, locality
        LIMIT 300
    """,
    "candidate_territory_names": """
        SELECT territory_name, COUNT(*) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY territory_name
        ORDER BY n DESC
        LIMIT 200
    """,
    "candidate_imputed_localities": """
        SELECT imputed_locality_name AS loc, COUNT(*) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY imputed_locality_name
        HAVING COUNT(*) >= 5
        ORDER BY n DESC
        LIMIT 400
    """,
    "candidate_street_locality_strings": """
        SELECT street_and_locality_name AS s, COUNT(*) AS n
        FROM tbl_analytics_dataset_dev
        GROUP BY street_and_locality_name
        HAVING COUNT(*) >= 5
        ORDER BY n DESC
        LIMIT 400
    """,
    "institute_localities": """
        SELECT locality, city, COUNT(*) AS n
        FROM tbl_institutes_cleaned_dev
        GROUP BY locality, city
        ORDER BY n DESC
        LIMIT 200
    """,
    "employer_streets": """
        SELECT near_hwest_street_clean AS s, COUNT(*) AS n
        FROM tbl_employers_cleaned_dev
        GROUP BY near_hwest_street_clean
        ORDER BY n DESC
        LIMIT 200
    """,
}


def _find_aurora_config():
    """Locate ARNs by VALUE pattern and db/region by key heuristics."""
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except Exception:
        pass

    cluster_arn, secret_arn = None, None
    for v in os.environ.values():
        if isinstance(v, str):
            if v.startswith("arn:aws:rds") and cluster_arn is None:
                cluster_arn = v
            elif v.startswith("arn:aws:secretsmanager") and secret_arn is None:
                secret_arn = v

    database = None
    for k, v in os.environ.items():
        if re.search(r"(DB|DATABASE)", k) and re.search(r"NAME|^DB$|DATABASE$", k):
            if v and not v.startswith("arn:"):
                database = v
                break
    if not database:
        database = "saksham_db_dev"

    region = (
        os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or "ap-south-1"
    )
    return cluster_arn, secret_arn, database, region


def _parse_rds_rows(resp):
    cols = [c.get("name", f"c{i}") for i, c in enumerate(resp.get("columnMetadata", []))]
    rows = []
    for rec in resp.get("records", []):
        row = {}
        for i, field in enumerate(rec):
            key = cols[i] if i < len(cols) else f"c{i}"
            if field.get("isNull"):
                row[key] = None
            else:
                row[key] = next(iter(field.values()))
        rows.append(row)
    return rows


def dump_aurora():
    import boto3
    cluster_arn, secret_arn, database, region = _find_aurora_config()
    out = {
        "config_used": {
            "region": region,
            "database": database,
            "cluster_arn_found": bool(cluster_arn),
            "secret_arn_found": bool(secret_arn),
        },
        "queries": {},
    }
    if not (cluster_arn and secret_arn):
        raise RuntimeError(
            "Aurora ARNs not found in environment (.env). "
            "Parquet/JSONL sections above are still complete - send the dump anyway."
        )
    client = boto3.client("rds-data", region_name=region)
    for name, sql in AURORA_QUERIES.items():
        try:
            resp = client.execute_statement(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                database=database,
                sql=sql,
                includeResultMetadata=True,
            )
            rows = _parse_rds_rows(resp)
            out["queries"][name] = {"ok": True, "row_count": len(rows), "rows": rows}
            print(f"    aurora.{name}: {len(rows)} rows")
        except Exception as e:
            out["queries"][name] = {"ok": False, "error": str(e)[:400]}
            print(f"    aurora.{name}: FAILED -> {str(e)[:160]}")
    return out


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main():
    print("Saksham Ontology - Step 1 ground-truth dump")
    print(f"Project root: {ROOT}\n")

    for name, fn in [
        ("territory_profiles", dump_territory_profiles),
        ("schemes", dump_schemes),
        ("knowledge_base", dump_knowledge_base),
        ("env_key_names", dump_env_key_names),
        ("aurora", dump_aurora),
    ]:
        try:
            record(name, True, fn())
        except Exception as e:
            record(name, False, error=e)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(RESULT, f, ensure_ascii=False, indent=2, default=str)

    print("\n" + "=" * 60)
    print("DUMP WRITTEN:", OUT_PATH)
    print("Send this file back in the next message.")
    print("If the aurora section failed, send it anyway together with")
    print("the error text - the parquet/JSONL sections are what Step 2")
    print("needs first.")
    print("=" * 60)


if __name__ == "__main__":
    main()