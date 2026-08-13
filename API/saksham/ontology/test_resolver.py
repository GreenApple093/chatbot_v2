"""
Saksham Ontology - Step 2 gate: resolver probe test
Run from project root:
    python -m ontology.test_resolver
Exit code 0 = gate passed. Prints one line per probe.
"""

from ontology.resolver import Resolver

# (query, expected_canonical or None, expected_min_band)
# expected_canonical None  -> must be unresolved
# expected 'OOF:<name>'    -> must be out-of-footprint
PROBES = [
    ("If a skilling program has to be run in Gazdher Bandh area of H West ward, "
     "what programs are relevant?",                        "Gazdhar Bandh", "medium"),
    ("Gazdhar Bandh",                                      "Gazdhar Bandh", "high"),
    ("gazdar bandh unemployment",                          "Gazdhar Bandh", "high"),
    ("women in Gajdhar Baandh koliwada",                   "Gazdhar Bandh", "high"),
    ("programmes for women in Khar Danda",                 "Khar Danda",    "high"),
    ("khardanda youth",                                    "Khar Danda",    "high"),
    ("Why is readiness lower in Khotwadi?",                "Khotwadi",      "high"),
    ("courses near Kothu Wadi",                            "Khotwadi",      "high"),
    ("skill profile of Santacruz West",                    "Santacruz West","high"),
    ("santa cruz (w) residents",                           "Santacruz West","high"),
    ("employment profile of Bandra West residents",        "Bandra West",   "high"),
    ("What schemes work in Juhu?",                         "Juhu",          "high"),
    ("area profile Pali Hill",                             "Pali Hill",     "high"),
    ("shops on Carter Road hiring",                        "Carter Road",   "high"),
    ("households on Bazar Road",                           "Bazar Road",    "high"),
    ("people around Mount Mary",                           "Mount Mary",    "high"),
    ("what about Govind Nagar",                            "Govind Nagar",  "high"),
    ("jobs data for Bandra East",                          "OOF:Bandra East", "high"),
    ("skilling in Hiranandani Gardens Powai",              "OOF:Powai",     "high"),
    ("training uptake in Indiranagar Bengaluru",           None,            None),
]

MULTI = ("Compare course completion between Gazdhar Bandh and Khotwadi",
         {"Gazdhar Bandh", "Khotwadi"})

BAND_RANK = {"medium": 1, "high": 2}


def main():
    R = Resolver()
    failures = 0
    for query, expected, min_band in PROBES:
        hits = R.resolve_all(query)
        top = R.resolve(query)
        if expected is None:
            ok = not hits
            got = top.canonical if top else "(unresolved)"
        elif expected.startswith("OOF:"):
            ok = bool(top and top.out_of_footprint)
            got = f"OOF:{top.canonical}" if top and top.out_of_footprint else \
                  (top.canonical if top else "(unresolved)")
        else:
            ok = bool(top and top.canonical == expected
                      and BAND_RANK[top.confidence_band] >= BAND_RANK[min_band])
            got = (f"{top.canonical} [{top.confidence_band}/{top.match_type}]"
                   if top else "(unresolved)")
        failures += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {query[:58]:<58} -> {got}")

    hits = {r.canonical for r in R.resolve_all(MULTI[0]) if not r.out_of_footprint}
    ok = MULTI[1].issubset(hits)
    failures += 0 if ok else 1
    print(f"[{'PASS' if ok else 'FAIL'}] MULTI: {MULTI[0][:52]:<52} -> {sorted(hits)}")

    # show a binding plan for the flagship case
    top = R.resolve("Gazdher Bandh")
    print("\nBinding plan for 'Gazdher Bandh' ->", top.canonical)
    for step in R.binding_plan(top):
        print("  ", step["endpoint"], step["params"],
              ("| " + step["disclosure"]) if step.get("disclosure") else "")

    print(f"\n{'GATE PASSED' if failures == 0 else f'GATE FAILED ({failures} probes)'}")
    raise SystemExit(0 if failures == 0 else 1)


if __name__ == "__main__":
    main()