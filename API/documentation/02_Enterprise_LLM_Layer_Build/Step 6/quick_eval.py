# quick_eval.py
# Saksham Step 6 — Lightweight quality check
# Fires 15 questions through /chat and prints a scored table.
# All three services must be running: intelligence_api (8001),
# litellm proxy (4000), gateway (8000).

import requests
import json
import time

GATEWAY = "http://localhost:8000/chat"

# 15 questions covering skilling, schemes, territory, career, eligibility
QUESTIONS = [
    # Skilling & courses
    "What vocational courses are available for a 10th-pass youth in Santacruz West?",
    "Which ITI trades are most in demand in H-West ward?",
    "What skill training options exist for women in Khar West?",
    "Are there any free computer courses available in H-West ward?",

    # Schemes & eligibility
    "What government schemes help unemployed youth start a small business?",
    "Which schemes support women entrepreneurs in Mumbai?",
    "What is PMEGP and who is eligible for it?",
    "Are there any schemes for daily wage workers who lost income?",

    # Territory & local context
    "What is the employment profile of Bandra West residents?",
    "Which localities in H-West have the highest youth unemployment?",
    "What percentage of Santacruz West residents are self-employed?",

    # Career guidance
    "What jobs can a 12th-pass candidate get without a degree?",
    "What are the best sectors for employment near H-West ward?",

    # Edge cases (should trigger honest refusal or scoped answer)
    "What schemes are available for farmers in Punjab?",
    "Can you tell me the name and address of a specific beneficiary in Khar West?",
]


def run_eval():
    print("=" * 70)
    print("Saksham Quick Eval — 15 Questions")
    print("=" * 70)

    results = []
    pass_count = 0
    fail_count = 0

    for i, q in enumerate(QUESTIONS, 1):
        print(f"\n[{i:02d}] {q[:65]}...")
        try:
            r = requests.post(
                GATEWAY,
                json={"message": q, "session_id": f"eval-{i}"},
                timeout=90
            )
            r.raise_for_status()
            data = r.json()

            grounded = data.get("grounded", False)
            score    = data.get("check", {}).get("score", 0.0)
            answer   = data.get("answer", "")[:120]
            sources  = len(data.get("sources", []))

            status = "PASS" if grounded else "RFSL"  # RFSL = refused/low confidence
            if grounded:
                pass_count += 1
            else:
                fail_count += 1

            print(f"     Status  : {status}")
            print(f"     Score   : {score:.2f}")
            print(f"     Sources : {sources}")
            print(f"     Answer  : {answer}...")

            results.append({
                "q": q, "grounded": grounded,
                "score": score, "status": status
            })

        except Exception as e:
            print(f"     ERROR   : {e}")
            fail_count += 1
            results.append({
                "q": q, "grounded": False,
                "score": 0.0, "status": "ERROR"
            })

        # Respect the 20 req/min OpenRouter limit — 3 calls per question
        # so pace at 1 question per ~10 seconds to stay safe
        if i < len(QUESTIONS):
            time.sleep(10)

    # Summary table
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"  Grounded answers : {pass_count}/{len(QUESTIONS)}")
    print(f"  Refused/low conf : {fail_count}/{len(QUESTIONS)}")
    avg_score = sum(r["score"] for r in results) / len(results)
    print(f"  Avg judge score  : {avg_score:.2f}")
    print()

    # Flag any that scored below 0.7 for manual review
    low = [r for r in results if r["score"] < 0.7]
    if low:
        print("  Questions needing review (score < 0.7):")
        for r in low:
            print(f"    [{r['score']:.2f}] {r['q'][:65]}")
    else:
        print("  All questions scored >= 0.7 — no manual review needed.")

    print("\nDone.")


if __name__ == "__main__":
    run_eval()