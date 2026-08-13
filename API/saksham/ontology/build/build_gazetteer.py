"""
Saksham Ontology Track - Step 2: Gazetteer builder
===================================================
Builds ontology/data/gazetteer.json - the canonical territory reference
implementing Ontology v0.2 §3.3 (Territory Grammar).

Inputs (in priority order):
  1. ontology/ontology_inputs_dump.json      (required - from Step 1)
  2. Aurora requery (optional, automatic):   SELECT DISTINCT locality, region
     FROM tbl_analytics_area_insights_dev    - completes the area-locality
     list that the Step 1 dump truncated (missing DISTINCT + LIMIT 300).
     Skipped gracefully if AWS env vars are absent.

Run from project root:
    cd C:\\Users\\RC\\Desktop\\API\\saksham
    .venv311\\Scripts\\Activate.ps1
    python ontology\\build\\build_gazetteer.py

Read-only against the DB. Writes exactly one file: ontology/data/gazetteer.json
"""

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ----------------------------------------------------------------------------
# Normalisation + alias generation
# ----------------------------------------------------------------------------

def norm(s: str) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"[\(\)\[\],\.\-_/']+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def gen_aliases(name: str) -> set[str]:
    """Deterministic spelling/format variants for one canonical name."""
    out = set()
    base = norm(name)
    if not base:
        return out
    out.add(base)
    out.add(base.replace(" ", ""))                       # khardanda
    if "santacruz" in base:
        out.add(base.replace("santacruz", "santa cruz"))
    if "santa cruz" in base:
        out.add(base.replace("santa cruz", "santacruz"))
    if base.endswith(" koliwada"):
        out.add(base[: -len(" koliwada")])
    if base.startswith("st "):
        out.add("st." + base[2:])
    # west-suffix variants: "khar west" -> "khar (w)", "khar w"
    if base.endswith(" west"):
        stem = base[: -len(" west")]
        out.update({f"{stem} (w)", f"{stem} w", f"{stem} (west)"})
    out.discard("")
    return out


# Hand-curated variants for the critical, frequently-misspelled localities.
# Variants below are all attested in real street_and_locality_name data or in
# the Ashwin test set ("Gazdher").
CURATED_VARIANTS = {
    "Gazdhar Bandh": [
        "gazdhar bandh", "gazdar bandh", "gajdhar bandh", "gazdher bandh",
        "gajdar bandh", "gajdhar baandh", "gazdhar baandh", "gazdhar bund",
        "gazdhar band", "gazdhar bandh road", "gazdhar bandh rasta",
        "gajdhar bandh road", "gazdar baandh",
    ],
    "Khotwadi": ["khotwadi", "khot wadi", "kothu wadi", "kotwadi", "khothwadi"],
    "Khar Danda": ["khar danda", "khardanda", "khar danda koliwada", "danda koliwada"],
}

# Region canon + aliases (negative guards handled in resolver.py)
REGIONS = {
    "Bandra West":     ["bandra west", "bandra (w)", "bandra w", "bandra"],
    "Khar West":       ["khar west", "khar (w)", "khar w", "khar"],
    "Santacruz West":  ["santacruz west", "santa cruz west", "santacruz (west)",
                        "santa cruz (west)", "santacruz (w)", "santacruz", "santa cruz"],
    "Juhu":            ["juhu"],
    "H/West Ward":     ["h west ward", "h/west ward", "h-west ward", "h west",
                        "hwest ward", "h ward west", "h/w ward", "hw ward"],
}

# street-segment stop patterns: these are never locality names on their own
_SEG_STOP = re.compile(
    r"^(mumbai|maharashtra|india|near|opp\.?|behind|off)$"
    r"|^\d{6}$"                       # pincode
    r"|maharashtra \d{6}"
)
_SEG_JUNK = {"", "na", "n/a", "same as above", "not available", "data not available",
             "no territory", "others", "lean"}

# never create entries for places outside the ward footprint, or for
# fragments that collide with region aliases
_SEG_FORBIDDEN = {"bandra east", "khar east", "santacruz east", "santa cruz east",
                  "vile parle", "vile parle east", "vile parle west", "andheri",
                  "andheri east", "dharavi", "mahim", "worli", "bandra kurla complex",
                  "santacruz w", "santa cruz w", "bandra w", "khar w", "santacruz",
                  "santa cruz", "bandra", "juhu", "khar", "mumbai suburban"}

_REGION_TOKENS = [
    ("bandra west", "Bandra West"), ("bandra (w", "Bandra West"),
    ("khar west", "Khar West"), ("khar danda", "Khar West"), ("khar", "Khar West"),
    ("santacruz", "Santacruz West"), ("santa cruz", "Santacruz West"),
    ("juhu", "Juhu"),
]


def infer_region(text: str) -> str | None:
    t = norm(text)
    for token, region in _REGION_TOKENS:
        if token in t:
            return region
    return None


# ----------------------------------------------------------------------------
# Entry store
# ----------------------------------------------------------------------------

class Store:
    def __init__(self):
        self.entries: dict[str, dict] = {}   # key = norm(canonical)

    def upsert(self, canonical, level, region=None, aliases=None, bindings=None,
               evidence=None, note=None, region_authoritative=False):
        key = norm(canonical)
        if not key or key in _SEG_JUNK:
            return None
        e = self.entries.get(key)
        if e is None:
            e = {
                "canonical": canonical.strip(),
                "level": level,
                "region": region,
                "aliases": sorted(gen_aliases(canonical)),
                "bindings": {
                    "area_locality": None,
                    "territory_codes": [],            # T1..T108
                    "candidate_territory_values": [], # "Territory 1".."Territory 108"
                    "candidate_street_like": canonical.strip(),
                },
                "evidence": {},
            }
            self.entries[key] = e
        # merge
        rank = {"region": 0, "master_locality": 1, "territory": 2,
                "sub_locality": 3, "landmark": 4}
        if rank.get(level, 9) < rank.get(e["level"], 9):
            e["level"] = level
        if region and (region_authoritative or not e.get("region")):
            e["region"] = region
        if aliases:
            e["aliases"] = sorted(set(e["aliases"]) | {norm(a) for a in aliases if norm(a)})
        if bindings:
            b = e["bindings"]
            if bindings.get("area_locality"):
                b["area_locality"] = bindings["area_locality"]
            for k in ("territory_codes", "candidate_territory_values"):
                if bindings.get(k):
                    b[k] = sorted(set(b[k]) | set(bindings[k]))
            if bindings.get("candidate_street_like"):
                b["candidate_street_like"] = bindings["candidate_street_like"]
        if evidence:
            e["evidence"].update(evidence)
        if note:
            e["note"] = note
        return e


# ----------------------------------------------------------------------------
# Builders per source
# ----------------------------------------------------------------------------

def add_regions(store: Store):
    for canonical, aliases in REGIONS.items():
        level = "ward" if canonical == "H/West Ward" else "region"
        store.upsert(canonical, level, region=canonical if level == "region" else None,
                     aliases=aliases,
                     bindings={"area_locality": canonical if level == "region" else None})


def add_curated(store: Store):
    store.upsert("Gazdhar Bandh", "master_locality", region="Khar West",
                 aliases=CURATED_VARIANTS["Gazdhar Bandh"],
                 note=("Straddles the Khar West / Santacruz West boundary "
                       "(Khar Danda side dominant in survey data). Not an "
                       "area-insights locality; reach candidates via street match."))
    store.upsert("Khotwadi", "master_locality", region="Santacruz West",
                 aliases=CURATED_VARIANTS["Khotwadi"])
    store.upsert("Khar Danda", "master_locality", region="Khar West",
                 aliases=CURATED_VARIANTS["Khar Danda"])
    store.upsert("Dandpada", "sub_locality", region="Khar West",
                 aliases=["dandpada", "dand pada"])


def add_territories(store: Store, tp_rows: list[dict]):
    """108 parquet territories. Locality strings are compound: 'Part1, Part2'."""
    for r in tp_rows:
        tid = str(r.get("territory_id") or "").strip()          # T1..T108
        loc = str(r.get("locality") or "").strip()
        if not tid or not loc:
            continue
        tnum = tid.lstrip("Tt")
        cand_val = f"Territory {tnum}"
        parts = [p.strip() for p in loc.split(",") if p.strip()]
        region = infer_region(loc) or infer_region(str(r.get("sub_ward_section") or ""))
        # full compound name = territory-level entry
        store.upsert(loc, "territory", region=region,
                     bindings={"territory_codes": [tid],
                               "candidate_territory_values": [cand_val],
                               "candidate_street_like": parts[0]},
                     evidence={"n_surveyed": r.get("n_surveyed")})
        # each meaningful part becomes/reinforces a locality entry
        for p in parts:
            if norm(p) in _SEG_JUNK or re.fullmatch(r"\d+[\-A-Za-z]*", p):
                continue  # premise numbers like '245', '93-B'
            if norm(p) in {"h w ward", "h/w ward", "khar", "bandra west", "santacruz west"}:
                continue  # region/ward qualifiers, already covered
            store.upsert(p, "sub_locality", region=region,
                         bindings={"territory_codes": [tid],
                                   "candidate_territory_values": [cand_val]})


def add_area_localities(store: Store, pairs: list[tuple[str, str]]):
    """(locality, region) pairs from tbl_analytics_area_insights_dev."""
    for loc, region in pairs:
        loc = (loc or "").strip()
        if not loc or norm(loc) in _SEG_JUNK:
            continue
        store.upsert(loc, "master_locality", region=(region or "").strip() or None,
                     bindings={"area_locality": loc}, region_authoritative=True)


def add_imputed_localities(store: Store, rows: list[dict]):
    for r in rows:
        loc = (r.get("loc") or "").strip()
        n = r.get("n") or 0
        if not loc or norm(loc) in _SEG_JUNK or norm(loc) in _SEG_FORBIDDEN:
            continue
        # POI-ish names (banks, schools, shops) become low-priority landmarks
        poi = re.search(r"\b(bank|school|hospital|academy|gymkhana|bakery|boarding|"
                        r"cemetery|sports|centre|center|terminus|flyover|sea link|"
                        r"highway|freeway|convent)\b", norm(loc))
        level = "landmark" if poi else "sub_locality"
        store.upsert(loc, level, region=infer_region(loc),
                     evidence={"imputed_candidates": n})


def mine_street_segments(store: Store, rows: list[dict], min_mentions=100):
    """Split street_and_locality_name strings into comma segments; frequent
    named segments become sub-locality aliases/entries with real evidence."""
    seg_count, seg_region = Counter(), defaultdict(Counter)
    for r in rows:
        s, n = (r.get("s") or ""), (r.get("n") or 0)
        region = infer_region(s)
        for seg in s.split(","):
            seg = seg.strip()
            ns = norm(seg)
            if (not ns or ns in _SEG_JUNK or _SEG_STOP.search(ns)
                    or re.fullmatch(r"\d+.*", ns) or len(ns) < 4):
                continue
            # skip pure road/lane/marg strings only when they duplicate a region token
            if ns in {"bandra west", "khar west", "santacruz (west)",
                      "santacruz west", "santa cruz west", "mumbai"} or ns in _SEG_FORBIDDEN:
                continue
            if "(" in seg or ")" in seg:
                continue  # geocoder fragments like 'santacruz(w'
            seg_count[seg] += n
            if region:
                seg_region[seg][region] += n
    for seg, total in seg_count.items():
        if total < min_mentions:
            continue
        region = seg_region[seg].most_common(1)[0][0] if seg_region[seg] else None
        store.upsert(seg, "sub_locality", region=region,
                     evidence={"street_mentions": total})


# ----------------------------------------------------------------------------
# Optional Aurora requery (complete area-locality list)
# ----------------------------------------------------------------------------

def aurora_distinct_localities() -> list[tuple[str, str]] | None:
    cluster = os.getenv("AWS_CLUSTER_ARN", "")
    secret = os.getenv("AWS_SECRET_ARN", "")
    if not (cluster and secret):
        # try .env at project root
        envp = ROOT / ".env"
        if envp.exists():
            for line in envp.read_text(encoding="utf-8", errors="replace").splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())
            cluster = os.getenv("AWS_CLUSTER_ARN", "")
            secret = os.getenv("AWS_SECRET_ARN", "")
    if not (cluster and secret):
        return None
    try:
        import boto3
        client = boto3.client("rds-data", region_name=os.getenv("AWS_REGION", "ap-south-1"))
        resp = client.execute_statement(
            resourceArn=cluster, secretArn=secret,
            database=os.getenv("AWS_DB_NAME", "saksham_db_dev"),
            sql=("SELECT DISTINCT locality, region "
                 "FROM tbl_analytics_area_insights_dev ORDER BY region, locality"),
            includeResultMetadata=True,
        )
        pairs = []
        for rec in resp.get("records", []):
            vals = [None if c.get("isNull") else next(iter(c.values())) for c in rec]
            pairs.append((str(vals[0] or ""), str(vals[1] or "")))
        print(f"[aurora] complete DISTINCT locality list: {len(pairs)} rows")
        return pairs
    except Exception as e:
        print(f"[aurora] requery skipped ({str(e)[:120]})")
        return None


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", default=str(ROOT / "ontology" / "ontology_inputs_dump.json"))
    ap.add_argument("--out", default=str(ROOT / "ontology" / "data" / "gazetteer.json"))
    ap.add_argument("--no-aurora", action="store_true")
    args = ap.parse_args()

    dump = json.load(open(args.dump, encoding="utf-8"))
    S = dump["sections"]
    store = Store()

    add_regions(store)
    add_curated(store)
    add_territories(store, S["territory_profiles"]["data"]["rows"])

    aq = (S.get("aurora", {}).get("data") or {}).get("queries", {})
    dump_pairs = sorted({(r["locality"], r["region"])
                         for r in aq.get("area_localities", {}).get("rows", [])
                         if r.get("locality")})
    live_pairs = None if args.no_aurora else aurora_distinct_localities()
    add_area_localities(store, live_pairs or dump_pairs)
    if live_pairs is None:
        print(f"[warn] using dump-captured area localities only ({len(dump_pairs)} pairs);"
              " rerun on the project machine to pull the complete DISTINCT list.")

    add_imputed_localities(store, aq.get("candidate_imputed_localities", {}).get("rows", []))
    mine_street_segments(store, aq.get("candidate_street_locality_strings", {}).get("rows", []))

    entries = sorted(store.entries.values(),
                     key=lambda e: ({"ward": 0, "region": 1, "master_locality": 2,
                                     "territory": 3, "sub_locality": 4, "landmark": 5}
                                    .get(e["level"], 9), e["canonical"]))
    out = {
        "version": "0.2",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source_dump": Path(args.dump).name,
        "aurora_complete_list": bool(live_pairs),
        "stats": dict(Counter(e["level"] for e in entries)),
        "entries": entries,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"[done] {len(entries)} entries -> {args.out}")
    print("       levels:", out["stats"])


if __name__ == "__main__":
    main()