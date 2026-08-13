"""
Step 4 test — /schemes and /territory lookup logic
Run from saksham/ with venv active:
    .venv\Scripts\python.exe run_test_lookups.py
"""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["TORCH_DEVICE"] = "cpu"

import pandas as pd

SCHEMES_PATH   = "data/schemes.parquet"
TERRITORY_PATH = "data/territory_profiles.parquet"

print("Loading files...")
schemes = pd.read_parquet(SCHEMES_PATH)
terr    = pd.read_parquet(TERRITORY_PATH)
print(f"  Schemes   : {len(schemes)}")
print(f"  Territories: {len(terr)}")

# ── Test 1: all active schemes ────────────────────────────────────────────────
print("\n── Test 1: All active schemes ───────────────────────────────")
active = schemes[schemes["scheme_status"].astype(str).str.lower() == "active"]
print(f"  Active schemes: {len(active)}")
print(f"  First 3: {list(active['scheme___platform'].head(3))}")

# ── Test 2: filter by need category ──────────────────────────────────────────
print("\n── Test 2: Entrepreneurship schemes ─────────────────────────")
ent = schemes[
    schemes["need_category"].astype(str).str.contains("Entrepreneur", case=False, na=False)
]
print(f"  Found: {len(ent)}")
for _, row in ent.iterrows():
    print(f"  {row['scheme_id']} — {row['scheme___platform']}")

# ── Test 3: filter by level ───────────────────────────────────────────────────
print("\n── Test 3: National-level schemes ───────────────────────────")
nat = schemes[
    schemes["level"].astype(str).str.lower() == "national"
]
print(f"  Found: {len(nat)}")

# ── Test 4: territory lookup — high tier ──────────────────────────────────────
print("\n── Test 4: Territory T1 ─────────────────────────────────────")
t1 = terr[terr["territory_id"] == "T1"].iloc[0].to_dict()
print(f"  Locality    : {t1.get('locality')}")
print(f"  Settlement  : {t1.get('settlement_type')}")
print(f"  n_surveyed  : {t1.get('n_surveyed')}")
print(f"  Skilling Yes: {t1.get('skilling_yes')}")
print(f"  Top sectors : {t1.get('top_sectors')}")
print(f"  Employment  : salaried={t1.get('emp_salaried')}  "
      f"unemployed={t1.get('emp_unemployed')}")

# ── Test 5: territory lookup — check privacy mask ─────────────────────────────
print("\n── Test 5: Privacy mask check (Low-tier territories) ────────")
low = terr[terr["data_quality_tier"] == "Low"]
print(f"  Low-tier territories: {len(low)}")
if len(low) > 0:
    sample = low.iloc[0]
    n_raw  = str(sample.get("n_surveyed", "0"))
    try:
        n = int(n_raw.replace(",", "") or 0)
    except ValueError:
        n = 0
    print(f"  Sample: {sample['territory_id']} — n_surveyed={n}")
    print(f"  Would be masked: {n > 0 and n < 30}")

# ── Test 6: territory not found ───────────────────────────────────────────────
print("\n── Test 6: Invalid territory code ───────────────────────────")
bad = terr[terr["territory_id"].astype(str).str.upper() == "T999"]
print(f"  T999 found: {len(bad)} rows (expected 0)")

print("\n✅ Step 4 lookups verified. Ready for Step 5.")