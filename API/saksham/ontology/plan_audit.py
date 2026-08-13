"""
Saksham Ontology - plan_audit.py
Append-only log of intent codes + retrieval plans (Ontology v0.2 §7 stage 9).
Writes to a NEW table in the existing audit database - never touches the
audit_log / blocked_log / feedback_log schemas.
"""

import json
import sqlite3
import datetime
from pathlib import Path

_DB = Path(__file__).resolve().parents[1] / "gateway" / "saksham_audit.sqlite"

_DDL = """CREATE TABLE IF NOT EXISTS ontology_plan_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT, intent_codes TEXT, locations TEXT,
    plan TEXT, created_at TEXT)"""


def log_plan(session_id: str, intent_codes: list, locations: list, plan: list):
    try:
        conn = sqlite3.connect(_DB)
        conn.execute(_DDL)
        conn.execute(
            "INSERT INTO ontology_plan_log "
            "(session_id, intent_codes, locations, plan, created_at) "
            "VALUES (?,?,?,?,?)",
            (session_id, json.dumps(intent_codes), json.dumps(locations),
             json.dumps(plan)[:4000],
             datetime.datetime.utcnow().isoformat()))
        conn.commit()
        conn.close()
    except Exception:
        pass  # plan logging is best-effort, never blocks a chat turn


def recent_plans(n: int = 20) -> list[dict]:
    try:
        conn = sqlite3.connect(_DB)
        conn.execute(_DDL)
        rows = conn.execute(
            "SELECT session_id, intent_codes, locations, plan, created_at "
            "FROM ontology_plan_log ORDER BY id DESC LIMIT ?", (n,)).fetchall()
        conn.close()
        return [{"session_id": r[0], "intent_codes": json.loads(r[1]),
                 "locations": json.loads(r[2]), "plan": json.loads(r[3]),
                 "created_at": r[4]} for r in rows]
    except Exception:
        return []
