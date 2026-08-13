"""
Saksham Golden Test Runner (roadmap 8A)
========================================
Evaluates the chatbot against tests/golden_set_v1.json - the frozen
behavioural expectations for the 22-question Ashwin set.

Two modes:

  LIVE (all 3 services running; ~12-15 min on free-tier rate limits):
      python tests\\run_golden_tests.py

  OFFLINE (re-score an existing harness results file; no services needed):
      python tests\\run_golden_tests.py --from-file saksham_test_results_20260713_004943.json

Output: pass/fail scorecard per question + tests/golden_report_<ts>.json.
Exit code 0 = every non-waived question passed.

A check never asserts exact wording - only behaviour: substantive answer vs
refusal, required evidence keywords, disclosure language on Category C,
forbidden leakage (chunk IDs, boilerplate, CoT markers).
"""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_set_v1.json"
CHAT_URL = "http://localhost:8000/chat"


def evaluate(answer: str, checks: dict, meta: dict) -> list[str]:
    """Returns a list of failed-check descriptions (empty = pass)."""
    a = (answer or "").lower()
    fails = []
    if checks.get("expect_r1"):
        if "unable to provide required response" not in a:
            fails.append("expected R1 refusal")
        return fails
    if checks.get("forbid_refusal"):
        for m in meta["refusal_markers"]:
            if m in a:
                fails.append(f"flat refusal ('{m[:32]}...')")
                break
    mc = checks.get("min_chars", 0)
    if len(answer or "") < mc:
        fails.append(f"too short ({len(answer or '')} < {mc} chars)")
    any_kw = checks.get("must_contain_any")
    if any_kw and not any(k.lower() in a for k in any_kw):
        fails.append(f"missing all of: {any_kw[:5]}")
    for k in checks.get("must_contain_all", []):
        if k.lower() not in a:
            fails.append(f"missing required: '{k}'")
    for k in meta["global_forbid_any"] + [x.lower() for x in checks.get("forbid_any", [])]:
        if k in a:
            fails.append(f"forbidden content: '{k}'")
    return fails


def get_answer_live(question: str) -> tuple[str, float]:
    import requests
    t0 = time.time()
    r = requests.post(CHAT_URL, json={"message": question}, timeout=180)
    r.raise_for_status()
    return r.json().get("answer", ""), round(time.time() - t0, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-file", default=None,
                    help="Re-score an existing harness results JSON offline")
    ap.add_argument("--golden", default=str(GOLDEN_PATH))
    ap.add_argument("--delay", type=int, default=12,
                    help="Seconds to wait between live questions. Free-tier "
                         "OpenRouter allows 20 req/min and each turn costs "
                         "2-4 calls; the default 12s keeps a full run under "
                         "the window so the judge never gets 429'd. Use "
                         "--delay 0 once paid credits are active.")
    args = ap.parse_args()

    meta = json.load(open(args.golden, encoding="utf-8"))
    questions = meta["questions"]

    prior = {}
    if args.from_file:
        for it in json.load(open(args.from_file, encoding="utf-8")):
            prior[it["index"]] = it

    results, hard_failures, waived_failures = [], 0, 0
    for g in questions:
        qid, checks = g["id"], g["checks"]
        if args.from_file:
            it = prior.get(qid, {})
            answer, latency = it.get("answer", ""), it.get("latency_sec")
        else:
            try:
                answer, latency = get_answer_live(g["question"])
            except Exception as e:
                answer, latency = "", None
                print(f"[ERR ] Q{qid}: request failed: {str(e)[:80]}")
            if args.delay and g is not questions[-1]:
                time.sleep(args.delay)
        fails = evaluate(answer, checks, meta)
        waiver = g.get("waiver")
        if fails and waiver:
            status = "WAIVED"
            waived_failures += 1
        elif fails:
            status = "FAIL"
            hard_failures += 1
        else:
            status = "PASS"
        lat = f"{latency}s" if latency else "-"
        print(f"[{status:<6}] Q{qid:>2} ({g['category']}) {lat:>8}  "
              f"{g['question'][:64]}")
        for f in fails:
            print(f"          - {f}" + (f"  [waiver: {waiver[:60]}]" if waiver else ""))
        results.append({"id": qid, "category": g["category"], "status": status,
                        "failed_checks": fails, "waiver": waiver,
                        "latency_sec": latency,
                        "answer_chars": len(answer or ""),
                        "answer": answer or ""})

    n = len(questions)
    passed = sum(1 for r in results if r["status"] == "PASS")
    print("\n" + "=" * 64)
    print(f"GOLDEN SET v{meta['version']}: {passed}/{n} PASS | "
          f"{waived_failures} waived | {hard_failures} hard failures")
    print("Gate:", "PASSED" if hard_failures == 0 else "FAILED")

    report = {"golden_version": meta["version"],
              "run_at": datetime.now().isoformat(),
              "mode": f"offline:{args.from_file}" if args.from_file else "live",
              "pass": passed, "waived": waived_failures,
              "hard_failures": hard_failures, "results": results}
    out = Path(args.golden).parent / f"golden_report_{datetime.now():%Y%m%d_%H%M%S}.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("Report:", out)
    raise SystemExit(0 if hard_failures == 0 else 1)


if __name__ == "__main__":
    main()