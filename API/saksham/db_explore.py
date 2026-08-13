#!/usr/bin/env python3
"""
db_explore.py — ad-hoc read-only access to the Aurora DB via RDS Data API,
using the same credentials/secret as the running app (see .env). No VPC/psql
access needed since the Data API talks over HTTPS.

Usage:
  python3 db_explore.py                              # list all tables
  python3 db_explore.py "<table_name>"                # describe columns + row count
  python3 db_explore.py --sql "SELECT * FROM tbl_employers_cleaned_dev LIMIT 5"

Credentials are read-only (sapio_read_only DB role) — write statements will
fail at the database level regardless of what you type here.
"""

import os
import sys
import json
import argparse
import boto3
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

REGION      = os.getenv("AWS_REGION", "ap-south-1")
CLUSTER_ARN = os.getenv("AWS_CLUSTER_ARN")
SECRET_ARN  = os.getenv("AWS_SECRET_ARN")
DB_NAME     = os.getenv("AWS_DB_NAME", "saksham_db_dev")


def run_sql(sql: str) -> list[dict]:
    client = boto3.client("rds-data", region_name=REGION)
    resp = client.execute_statement(
        resourceArn=CLUSTER_ARN,
        secretArn=SECRET_ARN,
        database=DB_NAME,
        sql=sql,
        includeResultMetadata=True,
    )
    cols = [c["label"] for c in resp.get("columnMetadata", [])]
    rows = []
    for record in resp.get("records", []):
        row = {}
        for col, cell in zip(cols, record):
            row[col] = None if cell.get("isNull") else next(iter(cell.values()))
        rows.append(row)
    return rows


def print_table(rows: list[dict]):
    if not rows:
        print("(no rows)")
        return
    cols = list(rows[0].keys())
    widths = [max(len(c), max((len(str(r.get(c, ""))) for r in rows), default=0)) for c in cols]
    widths = [min(w, 40) for w in widths]

    def fmt_row(vals):
        return " | ".join(str(v)[:w].ljust(w) for v, w in zip(vals, widths))

    print(fmt_row(cols))
    print("-+-".join("-" * w for w in widths))
    for r in rows:
        print(fmt_row([r.get(c) for c in cols]))
    print(f"\n({len(rows)} row{'s' if len(rows) != 1 else ''})")


def list_tables():
    rows = run_sql(
        "SELECT table_name, table_type FROM information_schema.tables "
        "WHERE table_schema = 'public' ORDER BY table_name"
    )
    print_table(rows)


def describe_table(name: str):
    cols = run_sql(
        f"SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        f"WHERE table_name = '{name}' ORDER BY ordinal_position"
    )
    if not cols:
        print(f"No such table: {name}")
        return
    print(f"=== {name} — columns ===")
    print_table(cols)
    count = run_sql(f"SELECT COUNT(*) AS row_count FROM {name}")
    print(f"\nRow count: {count[0]['row_count']}")
    print(f"\n=== {name} — sample rows ===")
    sample = run_sql(f"SELECT * FROM {name} LIMIT 5")
    print_table(sample)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", nargs="?", help="table name to describe")
    parser.add_argument("--sql", help="run an arbitrary SQL statement")
    args = parser.parse_args()

    if not CLUSTER_ARN or not SECRET_ARN:
        print("AWS_CLUSTER_ARN / AWS_SECRET_ARN not set in .env")
        sys.exit(1)

    if args.sql:
        print_table(run_sql(args.sql))
    elif args.table:
        describe_table(args.table)
    else:
        list_tables()
