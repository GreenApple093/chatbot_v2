# gateway/audit.py
import sqlite3, hashlib, time, datetime, pathlib

DB_PATH = pathlib.Path("gateway/saksham_audit.sqlite")

def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id               TEXT PRIMARY KEY,
            session_id       TEXT,
            query            TEXT,
            answer           TEXT,
            grounded         INTEGER,
            judge_score      REAL,
            model_used       TEXT,
            constitution_ver TEXT,
            language         TEXT,
            pii_blocked      INTEGER DEFAULT 0,
            latency_ms       INTEGER,
            created_at       TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS blocked_log (
            id           TEXT PRIMARY KEY,
            session_id   TEXT,
            query        TEXT,
            block_reason TEXT,
            created_at   TEXT
        )
    """)
    conn.commit()
    return conn

def log_turn(session_id: str, query: str, answer: str, grounded: bool,
             judge_score: float, model_used: str, language: str,
             latency_ms: int, pii_blocked: bool = False,
             constitution_ver: str = "v1"):
    """Append one row per chat turn. Never deletes, never updates."""
    conn = _get_conn()
    row_id = hashlib.sha1(f"{session_id}{query}{time.time()}".encode()).hexdigest()[:16]
    conn.execute(
        "INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (row_id, session_id, query, answer, int(grounded), judge_score,
         model_used, constitution_ver, language, int(pii_blocked),
         latency_ms, datetime.datetime.utcnow().isoformat())
    )
    conn.commit()

def log_block(session_id: str, query: str, reason: str):
    """Separate row for every blocked request."""
    conn = _get_conn()
    row_id = hashlib.sha1(f"{session_id}{query}{time.time()}".encode()).hexdigest()[:16]
    conn.execute(
        "INSERT INTO blocked_log VALUES (?,?,?,?,?)",
        (row_id, session_id, query, reason, datetime.datetime.utcnow().isoformat())
    )
    conn.commit()

def log_feedback(session_id: str, message_id: str, rating: str):
    """Append one row per thumbs up/down. Never deletes, never updates."""
    conn = _get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback_log (
            id           TEXT PRIMARY KEY,
            session_id   TEXT,
            message_id   TEXT,
            rating       TEXT,
            created_at   TEXT
        )
    """)
    conn.commit()
    row_id = hashlib.sha1(f"{session_id}{message_id}{time.time()}".encode()).hexdigest()[:16]
    conn.execute(
        "INSERT INTO feedback_log VALUES (?,?,?,?,?)",
        (row_id, session_id, message_id, rating, datetime.datetime.utcnow().isoformat())
    )
    conn.commit()

def get_recent(n: int = 20) -> list:
    """For the /audit endpoint — last n turns, most recent first."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT session_id, query, answer, grounded, judge_score, model_used, "
        "language, pii_blocked, latency_ms, created_at "
        "FROM audit_log ORDER BY created_at DESC LIMIT ?", (n,)
    ).fetchall()
    cols = ["session_id","query","answer","grounded","judge_score","model_used",
            "language","pii_blocked","latency_ms","created_at"]
    return [dict(zip(cols, r)) for r in rows]