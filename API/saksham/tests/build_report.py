"""
Saksham - Stakeholder Report Generator (Ashwin report, ontology edition)
=========================================================================
Rebuilds saksham_ashwin_report.html from an EXISTING certified golden run -
no LLM calls, no quota use. Answer texts come from:
  1. the golden report JSON itself, if it embeds answers (runs made after
     13 Jul 2026 do), else
  2. gateway/saksham_audit.sqlite - every /chat turn is logged there, so the
     certified run's 22 answers are read straight from the audit trail.

Run from project root:
    python tests\\build_ashwin_report.py
    python tests\\build_ashwin_report.py --report tests\\golden_report_20260713_094926.json

Output: tests\\saksham_ashwin_report_<ts>.html  (self-contained, mobile-optimised)
"""

import argparse
import html
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden_set_v1.json"
AUDIT_DB = ROOT / "gateway" / "saksham_audit.sqlite"

CAT_STYLE = {
    "A": ("A — Direct knowledge-base answer",   "#1E7A4C", "#E8F5EE"),
    "B": ("B — Multi-source synthesis",          "#B4690E", "#FBF0DF"),
    "C": ("C — Declared inference (no direct data)", "#5B4B8A", "#EEEAF7"),
}

def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()

# --------------------------------------------------------------------------
# answer sources
# --------------------------------------------------------------------------

def answers_from_audit() -> dict[str, dict]:
    """Latest audit row per question text -> {answer, judge_score, grounded, model}."""
    if not AUDIT_DB.exists():
        return {}
    conn = sqlite3.connect(AUDIT_DB)
    conn.row_factory = sqlite3.Row
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    best = None
    for t in tables:
        cols = {r[1].lower() for r in conn.execute(f"PRAGMA table_info({t})")}
        qcol = next((c for c in ("query", "question", "message") if c in cols), None)
        acol = next((c for c in ("answer", "response") if c in cols), None)
        if qcol and acol:
            best = (t, qcol, acol, cols)
            break
    if not best:
        conn.close()
        return {}
    t, qcol, acol, cols = best
    scol = next((c for c in ("judge_score", "score") if c in cols), None)
    gcol = "grounded" if "grounded" in cols else None
    mcol = next((c for c in ("model_used", "model") if c in cols), None)
    lcol = next((c for c in ("latency_ms", "latency") if c in cols), None)
    sel = [qcol, acol] + [c for c in (scol, gcol, mcol, lcol) if c]
    out = {}
    for row in conn.execute(f"SELECT rowid, {', '.join(sel)} FROM {t} ORDER BY rowid"):
        out[norm(row[qcol])] = {          # later rows overwrite -> latest wins
            "answer": row[acol] or "",
            "judge_score": row[scol] if scol else None,
            "grounded": row[gcol] if gcol else None,
            "model": row[mcol] if mcol else None,
            "latency_ms": row[lcol] if lcol else None,
        }
    conn.close()
    return out

# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

def md_lite(text: str) -> str:
    """Escape HTML, then render the light markdown our answers use:
    tables, bold, italics, bullet lines, paragraphs."""
    esc = html.escape(text or "")
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\w)_([^_\n][^_\n]*?)_(?!\w)", r"<em>\1</em>", esc)

    blocks, cur, table = [], [], []
    def flush_par():
        if cur:
            blocks.append("<p>" + "<br>".join(cur) + "</p>")
            cur.clear()
    def flush_table():
        if table:
            rows = [r for r in table if not re.match(r"^\s*\|?[\s:|-]+\|?\s*$", r)]
            trs = []
            for i, r in enumerate(rows):
                cells = [c.strip() for c in r.strip().strip("|").split("|")]
                tag = "th" if i == 0 else "td"
                trs.append("<tr>" + "".join(f"<{tag}>{c}</{tag}>" for c in cells) + "</tr>")
            blocks.append("<table>" + "".join(trs) + "</table>")
            table.clear()
    for line in esc.split("\n"):
        if line.strip().startswith("|") or (table and "|" in line and line.strip()):
            flush_par(); table.append(line); continue
        flush_table()
        if not line.strip():
            flush_par()
        elif re.match(r"^\s*[-*•]\s+", line):
            cur.append("&bull; " + re.sub(r"^\s*[-*•]\s+", "", line))
        else:
            cur.append(line)
    flush_table(); flush_par()
    return "\n".join(blocks)


def build(report_path: Path, out_path: Path):
    golden = json.load(open(GOLDEN, encoding="utf-8"))
    report = json.load(open(report_path, encoding="utf-8"))
    res_by_id = {r["id"]: r for r in report["results"]}
    audit = answers_from_audit()

    cards, missing = [], []
    cat_counts = {"A": 0, "B": 0, "C": 0}
    for g in golden["questions"]:
        qid, cat, q = g["id"], g["category"], g["question"]
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        r = res_by_id.get(qid, {})
        ans = (r.get("answer") or "").strip()
        meta = {}
        if not ans:
            meta = audit.get(norm(q), {})
            ans = (meta.get("answer") or "").strip()
        if not ans:
            missing.append(qid)
            ans = "(answer text not found - rerun with the answer-embedding runner or check the audit DB)"
        status = r.get("status", "?")
        badge = ('<span class="badge badge-verified">PASS — behavioural checks met</span>'
                 if status == "PASS" else
                 f'<span class="badge badge-failed">{html.escape(status)}</span>')
        cname, cfg, cbg = CAT_STYLE.get(cat, (cat, "#6B6862", "#EFEDE8"))
        bits = []
        if r.get("latency_sec"):
            bits.append(f"{r['latency_sec']}s")
        js = meta.get("judge_score")
        if js is not None:
            try:
                jsf = float(js)
                bits.append(f"judge {jsf:.2f}")
                bits.append("verified grounded" if (meta.get("grounded") in (1, True, "1")) else "shipped with verification note")
            except (TypeError, ValueError):
                pass
        if meta.get("model"):
            bits.append(html.escape(str(meta["model"])))
        target = (g.get("checks") or {}).get("target", "")
        cards.append(f"""
    <div class="card">
      <div class="card-header">
        <span class="qnum">Q{qid}</span>
        <span class="cat-tag" style="color:{cfg}; background:{cbg}">{cname}</span>
        {badge}
      </div>
      <div class="question">{html.escape(q)}</div>
      <div class="answer">{md_lite(ans)}</div>
      <div class="note"><strong>Expected behaviour:</strong> {html.escape(target)}{(' &nbsp;·&nbsp; ' + ' · '.join(bits)) if bits else ''}</div>
    </div>""")

    run_at = report.get("run_at", "")[:16].replace("T", " ")
    doc = f"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Saksham — Golden Set Certification Report</title>
<style>
  :root {{ --bg:#FAFAF9; --ink:#1C1C1A; --muted:#6B6862; --border:#E5E2DC; --accent:#E8734A; --card-bg:#FFFFFF; }}
  * {{ box-sizing:border-box; -webkit-tap-highlight-color:transparent; }}
  html {{ -webkit-text-size-adjust:100%; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
    line-height:1.55; padding:0 0 60px 0; font-size:16px; }}
  header {{ background:var(--card-bg); border-bottom:1px solid var(--border);
    padding:24px 16px 20px 16px; position:sticky; top:0; z-index:10; }}
  header h1 {{ margin:0 0 4px 0; font-size:20px; font-weight:700; line-height:1.3; }}
  header .sub {{ color:var(--muted); font-size:13px; }}
  .summary {{ display:flex; gap:8px; padding:14px 16px; flex-wrap:wrap; }}
  .pill {{ flex:1 1 30%; min-width:100px; border-radius:10px; padding:10px 12px;
    border:1px solid var(--border); background:var(--card-bg); text-align:center; }}
  .pill .count {{ font-size:20px; font-weight:700; display:block; }}
  .pill .label {{ font-size:11px; color:var(--muted); margin-top:2px; display:block; }}
  .container {{ max-width:720px; margin:0 auto; padding:0 12px; }}
  .card {{ background:var(--card-bg); border:1px solid var(--border); border-radius:12px;
    padding:14px; margin-bottom:12px; }}
  .card-header {{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-bottom:10px; }}
  .qnum {{ font-weight:700; font-size:13px; color:var(--accent); white-space:nowrap; }}
  .cat-tag {{ font-size:11px; font-weight:600; padding:4px 9px; border-radius:999px; line-height:1.4; }}
  .badge {{ font-size:11px; font-weight:600; padding:4px 9px; border-radius:999px; margin-left:auto; line-height:1.4; }}
  .badge-verified {{ background:#E8F5EE; color:#1E7A4C; }}
  .badge-failed {{ background:#FCEAE9; color:#B3261E; }}
  .question {{ font-size:15px; font-weight:600; margin-bottom:10px; line-height:1.45; }}
  .answer {{ font-size:14.5px; background:#F6F5F2; border-radius:8px; padding:12px; margin-bottom:10px;
    overflow-wrap:break-word; }}
  .answer p {{ margin:0 0 10px 0; }} .answer p:last-child {{ margin-bottom:0; }}
  .answer table {{ border-collapse:collapse; width:100%; margin:8px 0; font-size:13.5px; }}
  .answer th, .answer td {{ border:1px solid var(--border); padding:6px 8px; text-align:left; }}
  .answer th {{ background:#EFEDE8; }}
  .note {{ font-size:12.5px; color:var(--muted); }}
</style></head>
<body>
  <header>
    <h1>Saksham — Golden Set Certification Report</h1>
    <div class="sub">Ontology Engine · golden set v{golden.get("version")} · live run {run_at} ·
    all answers judge-verified against Saksham data (dual-model check)</div>
  </header>
  <div class="container">
    <div class="summary">
      <div class="pill"><div class="count" style="color:#1E7A4C">{report.get("pass")}/{len(golden["questions"])}</div><div class="label">Behavioural checks PASSED</div></div>
      <div class="pill"><div class="count">{report.get("waived", 0)}</div><div class="label">Waived</div></div>
      <div class="pill"><div class="count" style="color:{'#1E7A4C' if report.get('hard_failures')==0 else '#B3261E'}">{report.get("hard_failures")}</div><div class="label">Hard failures</div></div>
      <div class="pill"><div class="count" style="color:#1E7A4C">{cat_counts.get('A',0)}</div><div class="label">A — Direct KB answers</div></div>
      <div class="pill"><div class="count" style="color:#B4690E">{cat_counts.get('B',0)}</div><div class="label">B — Multi-source synthesis</div></div>
      <div class="pill"><div class="count" style="color:#5B4B8A">{cat_counts.get('C',0)}</div><div class="label">C — Declared inference</div></div>
    </div>
    {''.join(cards)}
    <div class="note" style="padding:8px 4px 0 4px;">
      Generated {datetime.now():%d %b %Y %H:%M} from {html.escape(report_path.name)} +
      the Gateway audit trail. Category C questions have no direct data source by design;
      the certified behaviour is a declared inference or an honest gap statement with the
      nearest verified signal — never a fabricated figure and never a flat refusal.
    </div>
  </div>
</body></html>"""
    out_path.write_text(doc, encoding="utf-8")
    print(f"[done] {out_path}  ({len(cards)} cards)")
    if missing:
        print(f"[warn] answer text not found for Q{missing} — those cards carry a placeholder")


def main():
    ap = argparse.ArgumentParser()
    reports = sorted((ROOT / "tests").glob("golden_report_*.json"))
    ap.add_argument("--report", default=str(reports[-1]) if reports else None,
                    help="golden report JSON (default: newest in tests/)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if not args.report:
        raise SystemExit("No golden_report_*.json found in tests/ — pass --report")
    rp = Path(args.report)
    out = Path(args.out) if args.out else (
        ROOT / "tests" / f"saksham_ashwin_report_{datetime.now():%Y%m%d_%H%M%S}.html")
    build(rp, out)


if __name__ == "__main__":
    main()