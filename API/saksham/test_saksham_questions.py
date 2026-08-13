"""
Saksham - Batch Question Tester
--------------------------------
Runs the 22 Ashwin-Sir test questions against the Gateway's /chat endpoint
ONE AT A TIME (no shared conversation history — this is the #1 way people
accidentally blow the context window when "testing a series of questions").

Safety features:
1. Each question is sent as an ISOLATED single-turn request (no accumulated
   history), so token usage per call stays bounded regardless of how many
   questions you run.
2. Detects silent truncation by checking finish_reason / stop_reason on the
   response (if your Gateway passes it through) and flags any answer whose
   length hits max_tokens.
3. Rate-limits calls with a configurable delay + exponential backoff on 429s,
   since OpenRouter free-tier models cap requests-per-minute.
4. Logs everything (question, answer, judge verdict/score, tokens, latency,
   truncation flag, errors) to a CSV + a JSON for full traceability, so you
   have a paper trail for the stakeholder demo, not just terminal scrollback.
5. Fails LOUD, not silent — any non-200, timeout, or suspicious truncation
   prints a clear [FLAG] line instead of quietly moving on.

BEFORE RUNNING:
- Adjust GATEWAY_URL if your Gateway isn't on localhost:8000
- Adjust the `payload` dict in call_gateway() to match your actual /chat
  request schema (I don't have your exact Pydantic model field names in
  front of me — check gateway/main.py or wherever /chat is defined)
- Make sure LiteLLM proxy + Gateway are both already running before you run this
- Run with: python test_saksham_questions.py
"""

import requests
import time
import json
import csv
from datetime import datetime

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill
    from openpyxl.utils import get_column_letter
    _HAVE_OPENPYXL = True
except ImportError:
    _HAVE_OPENPYXL = False

GATEWAY_URL = "http://localhost:8000/chat"
# Pacing relaxed for the Claude swap (13 Jul 2026): these were tuned for
# OpenRouter's free-tier 20 req/min ceiling. Anthropic's paid-tier limits are
# far higher, so a short pause is now just courtesy, not a requirement.
DELAY_BETWEEN_CALLS_SEC = 2
MAX_RETRIES = 3
BACKOFF_BASE_SEC = 10
REQUEST_TIMEOUT_SEC = 90             # Sonnet-5 + reranker + judge can still be slow on rich answers

QUESTIONS = [
    "Which area in H West Mumbai has the largest gap between youth seeking work and locally available jobs in their declared skill, and what sectors absorb that gap fastest?",
    "If a skilling program has to be run in Gazdher Bandh area of H West ward, what would be the most relevant programs? Also, design the course timeline and structure (when to conduct, where to conduct, what duration).",
    "If the District were to launch one new skilling intervention next quarter with ₹5 crore, where would the marginal rupee produce the highest livelihood uplift, and what's the second-best option?",
    "I want to standardise the facilities in digital training institutes in the area. What facilities should I make mandatory for maximum livelihood impact?",
    "A company is looking for a part time workforce who can give 2-3 hours a day, and work from home, to do digital gig work. Identify this list and provide a sample from this list. Also, inform how many are fit for this as per our H West data?",
    "An institute plans to launch a drone training course in Mumbai Suburban district? Which areas of H West Mumbai should be targeted for highest livelihood impact? And which demographics?",
    "Drug usage may be high in areas where both unemployment and aspirational mismatch is the maximum. Which are those predicted areas? Also, what is the % of youth in H West with this potential challenge (vulnerability towards drugs)?",
    "Companies struggle with retention when they hire people from this ward. What should we say to these companies, what kind of preparation they should have to increase their retention when hiring from here?",
    "From all women youth in the age group of 18-25 in H West ward, applying for back end roles, what are the chances of their retention? What policies can be followed to increase their retention?",
    "Are there any citizen complaints about skilling schemes (delayed stipends, certificate issues, fake placements)? If not, which demographic groups should I most focus on, where there can be a high probability of complaints?",
    "Are there some corporate policies that the district administration can recommend, to ensure more satisfaction for the freshers who are hired from the H West Ward?",
    "How many people from H West ward may be interested in building a career in the EV (electric vehicles) ecosystem? Predict based on interest in similar areas.",
    "If we launch a micro-financing program to support the youth who are currently unemployed, and are seeking employment or livelihood opportunities, which demographics and which geographic areas within H West ward should we focus on?",
    "What are the biggest challenges faced by the youth in undergoing training courses? What kind of changes should we bring in our training programs based on this?",
    "What does the next 10-year livelihood map of H West ward Mumbai look like if AI/automation displaces 20% of current BPO and retail roles - which demographic groups would be most impacted? With this group, we can plan special AI native readiness programs.",
    "What number of people in the H West Ward would be the most fit for starting a fresh career in retail? What kind of skillsets should these youth be trained for before they start a career?",
    "Which sectors are the most significant in H West ward, in terms of the expectations of the youth and the possibility of providing good livelihood?",
    "What is the number of economically strained youth in H West, the ones that need monetary support to get any kind of training? Give a sample list.",
    "For a 23-year-old graduate in Khar West earning ₹12,000 in retail, what is the shortest realistic skilling path to a ₹35,000 role, and which schemes already entitle her to that path for free?",
    "Based on current data of H West ward, do you recommend increasing the minimum wage of certain sectors in the area? Why?",
    "What is the expected attrition rate within 3 months for youth of H West joining jobs in the retail sector? How to improve that?",
    "Which NSQF programs are most relevant for H West Ward, and what kind of quantity should we plan for each of these programs? Accordingly, the budget will be decided.",
]

# Questions that ask for data your current system does NOT actually track
# (no drug-use survey, no retention/attrition tracking, no complaints log).
# These will still get an answer from the LLM — flagged here so you know
# to sanity-check them harder before showing Ashwin Sir.
LIKELY_UNGROUNDED_INDICES = {7, 9, 10, 12, 15, 21}  # 1-indexed, matches list above


def call_gateway(question: str) -> dict:
    """Single isolated call — no conversation history carried between questions."""
    payload = {
        "message": question,     # Gateway requires this exact field name (confirmed via 422 body)
        "language": "en",        # kept — Gateway didn't reject it, so it's presumably optional/accepted
    }

    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        start = time.time()
        try:
            resp = requests.post(GATEWAY_URL, json=payload, timeout=REQUEST_TIMEOUT_SEC)
            latency = round(time.time() - start, 2)

            if resp.status_code == 429:
                wait = BACKOFF_BASE_SEC * attempt
                print(f"  [RATE LIMIT] 429 received, backing off {wait}s (attempt {attempt}/{MAX_RETRIES})")
                time.sleep(wait)
                last_error = "429 rate limited"
                continue

            if resp.status_code == 500:
                # Often a transient upstream rate-limit/timeout surfaced as a raw 500 —
                # worth a backoff+retry rather than failing immediately.
                wait = BACKOFF_BASE_SEC * attempt
                print(f"  [SERVER ERROR] 500 received, backing off {wait}s (attempt {attempt}/{MAX_RETRIES})")
                time.sleep(wait)
                last_error = f"500 (retried): {resp.text[:300]}"
                continue

            if resp.status_code != 200:
                return {
                    "success": False,
                    "error": f"HTTP {resp.status_code}: {resp.text[:300]}",
                    "latency_sec": latency,
                }

            data = resp.json()
            return {"success": True, "data": data, "latency_sec": latency}

        except requests.exceptions.Timeout:
            last_error = f"Timeout after {REQUEST_TIMEOUT_SEC}s"
            print(f"  [TIMEOUT] attempt {attempt}/{MAX_RETRIES}")
        except Exception as e:
            last_error = str(e)
            print(f"  [ERROR] {e} (attempt {attempt}/{MAX_RETRIES})")

        time.sleep(BACKOFF_BASE_SEC)

    return {"success": False, "error": last_error, "latency_sec": None}


def check_truncation(data: dict) -> bool:
    """
    Truncation check. As of the Claude swap (13 Jul 2026), the Gateway's
    /chat response carries an AUTHORITATIVE `truncated` field straight from
    Claude's own finish_reason — llm_layer.py already attempts one
    auto-continuation on a real cutoff, so `truncated: true` here means the
    answer may STILL be incomplete even after that retry and needs a manual
    look. The old heuristic (checking trailing punctuation) is kept only as
    a secondary sanity flag since it can false-positive on answers that
    legitimately end with a markdown table row or the italic verification
    note (no terminal period by design) — treat it as advisory, not proof.
    """
    flags = []

    if data.get("truncated") is True:
        flags.append("CONFIRMED truncation: Claude hit finish_reason=length "
                      "and the answer is still incomplete after llm_layer.py's "
                      "auto-continuation attempt")

    answer = data.get("answer", "")
    if isinstance(answer, str) and answer.strip():
        tail = answer.strip()
        # don't flag legitimate endings: verification note (ends in italic
        # underscore), table rows, or bullet points without trailing periods
        if not (tail.endswith("_") or tail.endswith("*") or tail.endswith("|")):
            last_char = tail.rstrip("*_").strip()[-1:] or ""
            if last_char and last_char not in (".", "?", "!", '"', ")", ":"):
                flags.append("heuristic: answer doesn't end on typical "
                             "sentence-ending punctuation (advisory only — "
                             "check the 'truncated' field above for certainty)")

    # New: catch raw chain-of-thought leaking into the final answer instead of
    # a clean response. If you see this flag, check llm_layer.py's handling
    # of the primary model the same way you fixed the Nemotron judge extraction.
    cot_markers = ["we need to answer", "let's craft", "we must not", "we can say:"]
    if isinstance(answer, str) and any(m in answer.lower() for m in cot_markers):
        flags.append("possible chain-of-thought leak (raw reasoning in answer field)")

    return flags


def write_xlsx(results: list, path: str):
    """Readable, presentation-ready Excel export — wrapped text, sized
    columns, colour-coded flags. Falls back silently if openpyxl is absent."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Saksham Test Results"

    headers = ["#", "Category", "Question", "Answer", "Latency (s)",
               "Judge Score", "Truncation Flags", "Likely Ungrounded", "Error"]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="2B2A28")
    for col, _ in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = header_fill
        c.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"

    flag_fill = PatternFill("solid", fgColor="FCEAE9")
    ungrounded_fill = PatternFill("solid", fgColor="FBF0DF")
    fail_fill = PatternFill("solid", fgColor="FCEAE9")

    for r in results:
        row = [
            r["index"], "", r["question"], r.get("answer", ""),
            r.get("latency_sec", ""), r.get("judge_score", ""),
            r.get("truncation_flags", ""),
            "Yes" if r.get("likely_ungrounded") else "",
            r.get("error", ""),
        ]
        ws.append(row)
        excel_row = ws.max_row
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=excel_row, column=col)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        if not r.get("success"):
            for col in range(1, len(headers) + 1):
                ws.cell(row=excel_row, column=col).fill = fail_fill
        elif r.get("truncation_flags"):
            for col in range(1, len(headers) + 1):
                ws.cell(row=excel_row, column=col).fill = flag_fill
        elif r.get("likely_ungrounded"):
            for col in range(1, len(headers) + 1):
                ws.cell(row=excel_row, column=col).fill = ungrounded_fill

    widths = {1: 5, 2: 10, 3: 40, 4: 70, 5: 11, 6: 11, 7: 26, 8: 14, 9: 20}
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = w

    legend = wb.create_sheet("Legend")
    legend.append(["Colour", "Meaning"])
    legend.append(["Red", "Request failed (non-200 / timeout / error)"])
    legend.append(["Orange", "Possible truncation flagged — check manually"])
    legend.append(["Yellow", "Question asks for data the system likely doesn't track"])
    for col, w in ((1, 12), (2, 60)):
        legend.column_dimensions[get_column_letter(col)].width = w

    wb.save(path)
    print(f"  {path}")


def main():
    results = []
    print(f"Running {len(QUESTIONS)} questions against {GATEWAY_URL}")
    print(f"Delay between calls: {DELAY_BETWEEN_CALLS_SEC}s\n")

    for i, q in enumerate(QUESTIONS, start=1):
        print(f"[{i}/{len(QUESTIONS)}] {q[:80]}...")
        ungrounded_flag = i in LIKELY_UNGROUNDED_INDICES

        outcome = call_gateway(q)

        row = {
            "index": i,
            "question": q,
            "likely_ungrounded": ungrounded_flag,
            "success": outcome["success"],
            "latency_sec": outcome.get("latency_sec"),
            "error": outcome.get("error", ""),
            "answer": "",
            "judge_verdict": "",
            "judge_score": "",
            "truncation_flags": "",
        }

        if outcome["success"]:
            data = outcome["data"]
            row["answer"] = data.get("answer", json.dumps(data)[:2000])
            row["judge_verdict"] = data.get("verdict", data.get("judge_verdict", ""))
            row["judge_score"] = data.get("score", data.get("judge_score", ""))
            trunc_flags = check_truncation(data)
            row["truncation_flags"] = "; ".join(trunc_flags)
            if trunc_flags:
                print(f"  [FLAG] Possible truncation: {trunc_flags}")
            if ungrounded_flag:
                print(f"  [NOTE] This question asks for data your system likely doesn't track — sanity-check the answer.")
            print(f"  OK ({row['latency_sec']}s)")
        else:
            print(f"  [FAILED] {row['error']}")

        results.append(row)

        if i < len(QUESTIONS):
            time.sleep(DELAY_BETWEEN_CALLS_SEC)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = f"saksham_test_results_{timestamp}.json"
    csv_path = f"saksham_test_results_{timestamp}.csv"

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    xlsx_path = f"saksham_test_results_{timestamp}.xlsx"
    if _HAVE_OPENPYXL:
        write_xlsx(results, xlsx_path)
    else:
        print("[note] openpyxl not installed — skipping .xlsx output "
              "(pip install openpyxl --break-system-packages). CSV/JSON still written.")
        xlsx_path = None

    n_success = sum(1 for r in results if r["success"])
    n_flagged = sum(1 for r in results if r["truncation_flags"])
    n_ungrounded = sum(1 for r in results if r["likely_ungrounded"])

    print("\n" + "=" * 60)
    print(f"Done. {n_success}/{len(QUESTIONS)} succeeded.")
    print(f"{n_flagged} answers flagged for possible truncation.")
    print(f"{n_ungrounded} questions ask for data the system likely doesn't track — review these manually before the demo.")
    print(f"Results saved to:\n  {json_path}\n  {csv_path}"
          + (f"\n  {xlsx_path}" if xlsx_path else ""))


if __name__ == "__main__":
    main()
