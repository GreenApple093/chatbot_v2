"""
add_territory_code_aliases.py — one-off gazetteer patch.

BUG FIXED: the gazetteer's alias index was built entirely from human place
names (street/nagar names) — the territory codes T1-T108 (the system's own
canonical IDs, used everywhere else: territory_profiles.parquet, the
/territories roster, doc_tiers.yaml) were never themselves searchable. A
query like "territory T13" resolved to zero locations, so no location
evidence was planned at all — not a data gap, a resolvability gap.

Patching individual existing entries was rejected: ~90% of territory codes
are shared across multiple overlapping street/landmark entries (e.g. "12th
Road" alone maps to two codes; only the compound "12th Road, Ram Krishna
Nagar" maps to exactly one) — there's no reliable unambiguous owner to
attach a code alias to for most codes.

Instead this appends 108 new, dedicated entries — one per territory_id in
territory_profiles.parquet, which already has exactly one row per code —
each carrying ONLY "t{n}" / "territory {n}" as aliases. These are new
entries, so nothing about the existing 513 aliases changes.

Run once: python3 ontology/build/add_territory_code_aliases.py
Idempotent: skips codes that already have a dedicated alias entry.
"""

import json
import re
from pathlib import Path

import pandas as pd

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
GAZETTEER_PATH = _DATA_DIR / "gazetteer.json"
TERRITORY_PARQUET = Path(__file__).resolve().parent.parent.parent / "data" / "territory_profiles.parquet"


def _norm_alias(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[\(\)\[\],\.\-_/']+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def main():
    gaz = json.loads(GAZETTEER_PATH.read_text(encoding="utf-8"))
    entries = gaz["entries"]
    existing_code_aliases = {
        a for e in entries for a in e.get("aliases", [])
        if re.fullmatch(r"t\d+", a)
    }

    df = pd.read_parquet(TERRITORY_PARQUET)
    added = 0
    for _, row in df.iterrows():
        code = str(row["territory_id"]).strip()          # "T1".."T108"
        code_alias = code.lower()                          # "t1"
        if code_alias in existing_code_aliases:
            continue

        locality = str(row.get("locality") or "").strip()
        sub_ward_raw = str(row.get("sub_ward") or "")
        m = re.search(r"\(([^)]+)\)", sub_ward_raw)
        region = m.group(1).strip() if m else None

        canonical = f"Territory {code[1:]} ({locality})" if locality else f"Territory {code[1:]}"

        entry = {
            "canonical": canonical,
            "level": "territory",
            "region": region,
            "aliases": [code_alias, f"territory {code[1:]}"],
            "bindings": {
                "area_locality": locality or None,
                "territory_codes": [code],
                "candidate_territory_values": [f"Territory {code[1:]}"],
                "candidate_street_like": None,
            },
            "evidence": {"n_surveyed": str(row.get("n_surveyed") or "")},
        }
        entries.append(entry)
        added += 1

    gaz["entries"] = entries
    GAZETTEER_PATH.write_text(json.dumps(gaz, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Added {added} new territory-code entries (skipped {len(df) - added} already present).")
    print(f"Gazetteer now has {len(entries)} entries.")


if __name__ == "__main__":
    main()
