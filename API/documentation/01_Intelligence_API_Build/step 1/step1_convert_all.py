"""
Step 1 — Convert the Four Deliverables
=======================================
Run from inside:  saksham/
Command          :  python step1_convert_all.py

Reads (place these files next to this script OR pass full paths):
  Internal_Knowledge_Chunk_Themes.xlsx
  External_Knowledge_Chunk_Themes.xlsx
  saksham_scheme_mapping_logic.xlsx
  H_West_Territory_Profiles.docx

Writes:
  knowledge/knowledge_base.jsonl
  data/schemes.parquet
  data/territory_profiles.parquet

Run the check block at the bottom after execution.
"""

import json
import datetime
import re
import pathlib
import pandas as pd
from docx import Document
from docx.oxml.ns import qn

TODAY = datetime.date.today().isoformat()

# ─────────────────────────────────────────────────────────────────────────────
# PATHS  — edit if your files are in a different location
# ─────────────────────────────────────────────────────────────────────────────
INTERNAL_XLSX   = "Internal_Knowledge_Chunk_Themes.xlsx"
EXTERNAL_XLSX   = "External_Knowledge_Chunk_Themes.xlsx"
SCHEMES_XLSX    = "saksham_scheme_mapping_logic.xlsx"
TERRITORY_DOCX  = "H_West_Territory_Profiles.docx"

OUT_JSONL       = "knowledge/knowledge_base.jsonl"
OUT_SCHEMES     = "data/schemes.parquet"
OUT_TERRITORY   = "data/territory_profiles.parquet"

# ─────────────────────────────────────────────────────────────────────────────
# 1a. KNOWLEDGE BASE  →  knowledge/knowledge_base.jsonl
#     Sources: Internal_Knowledge_Chunk_Themes.xlsx  (7 data sheets)
#              External_Knowledge_Chunk_Themes.xlsx  (8 data sheets)
#
#     Actual columns (verified from files):
#       unique_id | chunk_name | knowledge | geography | knowledge_type
#       language  | confidence | source_citation | last_updated
#
#     Sheets to SKIP (metadata, not chunk data):
#       Internal: "Source Citation Index"
#       External: "Source Citation Index"
# ─────────────────────────────────────────────────────────────────────────────

SKIP_SHEETS = {"Source Citation Index"}

# Maps the real Excel column names → canonical output field names
COL_MAP = {
    "unique_id":       "chunk_id",
    "chunk_name":      "chunk_name",
    "knowledge":       "text",
    "geography":       "geography",
    "knowledge_type":  "theme",
    "language":        "language",
    "confidence":      "confidence",
    "source_citation": "source",
    "last_updated":    "last_updated_raw",
}

def _safe_str(val) -> str:
    if pd.isna(val):
        return ""
    return str(val).strip()

def _lang_code(val: str) -> str:
    """Extract 2-letter ISO code from the language cell (e.g. 'English' → 'en')."""
    v = val.lower().strip()
    if v.startswith("mar"):
        return "mr"
    if v.startswith("hin"):
        return "hi"
    # default / English
    return "en"

def convert_knowledge():
    print("\n── 1a. Converting knowledge chunks ──────────────────────────────────")
    pathlib.Path("knowledge").mkdir(exist_ok=True)

    frames = []
    for fname, source_type in [
        (INTERNAL_XLSX, "internal"),
        (EXTERNAL_XLSX, "external"),
    ]:
        xl = pd.ExcelFile(fname)
        data_sheets = [s for s in xl.sheet_names if s not in SKIP_SHEETS]
        print(f"  {fname}: {len(data_sheets)} data sheets → {data_sheets}")
        for sheet in data_sheets:
            df = pd.read_excel(fname, sheet_name=sheet)
            df["_sheet"]  = sheet
            df["_source_type"] = source_type
            frames.append(df)

    all_df = pd.concat(frames, ignore_index=True)
    print(f"  Total raw rows: {len(all_df)}")

    # Drop rows where the primary text column is empty
    all_df = all_df.dropna(subset=["knowledge"])
    all_df = all_df[all_df["knowledge"].astype(str).str.strip() != ""]
    print(f"  Rows after dropping empty 'knowledge': {len(all_df)}")

    with open(OUT_JSONL, "w", encoding="utf-8") as f:
        for i, row in all_df.iterrows():
            chunk_id = _safe_str(row.get("unique_id")) or f"CHUNK-{i:05d}"
            text     = _safe_str(row.get("knowledge"))
            source   = _safe_str(row.get("source_citation")) or "Saksham"
            theme    = _safe_str(row.get("knowledge_type")) or _safe_str(row.get("_sheet"))
            lang_raw = _safe_str(row.get("language", "English"))
            conf_raw = _safe_str(row.get("confidence", "Medium")).lower()
            geo      = _safe_str(row.get("geography", ""))
            name     = _safe_str(row.get("chunk_name", ""))

            rec = {
                "chunk_id":    chunk_id,
                "chunk_name":  name,
                "text":        text,
                "source":      source,
                "source_url":  "",            # not present in these files; populated later
                "confidence":  conf_raw,
                "language":    _lang_code(lang_raw),
                "theme":       theme,
                "geography":   geo,
                "source_type": _safe_str(row.get("_source_type")),
                "sheet":       _safe_str(row.get("_sheet")),
                "last_updated": TODAY,
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    count = sum(1 for _ in open(OUT_JSONL, encoding="utf-8"))
    print(f"  ✓ Wrote {OUT_JSONL}  ({count} chunks)")


# ─────────────────────────────────────────────────────────────────────────────
# 1b. SCHEMES  →  data/schemes.parquet
#     Source: saksham_scheme_mapping_logic.xlsx  →  sheet "Scheme Mapping"
#
#     Actual columns (verified):
#       Scheme ID | Need Category | Scheme / Platform | Level |
#       Recommended When (Generic) | Use Case in Saksham | Eligibility Brief |
#       What The Scheme Provides | Primary Beneficiaries | Key Benefits |
#       Official / Source Link | Scheme Type | Administering Authority |
#       Min Age | Max Age | Annual Family Income Cap (Rs) |
#       MH Domicile Required | Target Categories | Key Verified Figures |
#       Verification Citation | Scheme Status | Last Verified | Review Cadence
# ─────────────────────────────────────────────────────────────────────────────

def convert_schemes():
    print("\n── 1b. Converting schemes ───────────────────────────────────────────")
    pathlib.Path("data").mkdir(exist_ok=True)

    df = pd.read_excel(SCHEMES_XLSX, sheet_name="Scheme Mapping")
    print(f"  Raw rows: {len(df)}  |  Cols: {list(df.columns)}")

    # Normalise column names to snake_case
    df.columns = [
        c.strip()
         .lower()
         .replace(" ", "_")
         .replace("/", "_")
         .replace("(", "")
         .replace(")", "")
         .replace(".", "")
        for c in df.columns
    ]

    # Drop entirely empty rows
    df = df.dropna(how="all")

    # Force the income cap column to string so mixed values (numbers + text)
    # like "Scheme-specific (Rs 1,00,000–2,50,000 typical)") don't crash PyArrow
    if "annual_family_income_cap_rs" in df.columns:
        df["annual_family_income_cap_rs"] = df["annual_family_income_cap_rs"].astype(str)

    # Ensure scheme_id exists (it does: "scheme_id" after normalisation)
    if "scheme_id" not in df.columns:
        df.insert(0, "scheme_id", [f"SCH-{i:03d}" for i in range(len(df))])

    df["data_version"]  = "schemes-2026-06"
    df["last_converted"] = TODAY

    df.to_parquet(OUT_SCHEMES, index=False)
    print(f"  ✓ Wrote {OUT_SCHEMES}  ({len(df)} schemes)")
    print(f"  Columns: {list(df.columns)}")


# ─────────────────────────────────────────────────────────────────────────────
# 1c. TERRITORY PROFILES  →  data/territory_profiles.parquet
#     Source: H_West_Territory_Profiles.docx
#
#     Document structure (verified):
#       Each territory = 1 heading paragraph + 5 tables + 1 sectors/travel para
#
#     Heading para format:
#       "T{n}   {locality}      {data_quality_tier}"
#
#     Table layout per territory (5 tables, each 2 rows: header + data):
#       Table A (6 cols): Pop. (2023 est.) | Households (modelled) | Area (ha)
#                         | Settlement | Coordinates | Sub-ward
#       Table B (3 cols): Entry point | Best timing | Access notes
#       Table C (6 cols): n (surveyed) | Data quality | Median age
#                         | Gender M / F | Skilling Yes | Long-term resident
#       Table D (8 cols): Employment | Salaried | Self-emp | Unemployed
#                         | Daily-wage | Student | Homemaker | WFH-only
#       Table E (8 cols): Education | Postgrad | Grad/UG | 18–24 | 25–29
#                         | 30–34 | 35–39 | 40–49
#
#     Sectors/travel para format (single paragraph after Table E):
#       "Top preferred sectors (stated):  X · Y · Z      Travel: ≤15 min N% · ..."
# ─────────────────────────────────────────────────────────────────────────────

# Regex to detect the territory heading paragraph
_T_HEAD = re.compile(r'^(T\d+)\s{2,}(.+?)\s{2,}(High|Moderate|Low|No survey)')

def _cell_text(cell_el) -> str:
    """Extract all text from a <w:tc> element."""
    return " ".join(
        t.text for t in cell_el.iter() if t.tag.endswith("}t") and t.text
    ).strip()

def _table_row(tbl_el, row_idx: int) -> list[str]:
    """Return cleaned cell texts for a given row index of a <w:tbl> element."""
    rows = tbl_el.findall(".//" + qn("w:tr"))
    if row_idx >= len(rows):
        return []
    return [_cell_text(c) for c in rows[row_idx].findall(".//" + qn("w:tc"))]

def _parse_sectors_travel(para_text: str) -> tuple[str, str, str, str]:
    """Parse the free-text sectors+travel paragraph."""
    sectors, travel_15, travel_30, travel_wfh = "", "", "", ""

    # Sectors block
    sm = re.search(r'Top preferred sectors \(stated\):\s*(.+?)(?:\s{3,}Travel:|$)', para_text)
    if sm:
        raw = sm.group(1).strip()
        sectors = " | ".join(s.strip() for s in raw.split("·") if s.strip())

    # Travel block
    tm = re.search(r'Travel:\s*(.+)$', para_text)
    if tm:
        travel_raw = tm.group(1)
        m15 = re.search(r'≤15 min\s*([\d]+%)', travel_raw)
        m30 = re.search(r'15.30 min\s*([\d]+%)', travel_raw)
        mwfh = re.search(r'WFH[- ]only\s*([\d]+%)', travel_raw)
        if m15:  travel_15  = m15.group(1)
        if m30:  travel_30  = m30.group(1)
        if mwfh: travel_wfh = mwfh.group(1)

    return sectors, travel_15, travel_30, travel_wfh

def convert_territory():
    print("\n── 1c. Converting territory profiles ────────────────────────────────")
    pathlib.Path("data").mkdir(exist_ok=True)

    doc  = Document(TERRITORY_DOCX)
    body = doc.element.body
    elements = list(body)

    records = []
    i = 0
    current_sub_ward_label = ""

    while i < len(elements):
        el  = elements[i]
        tag = el.tag.split("}")[-1]

        # ── Sub-ward section heading (prose paragraph) ──────────────────────
        if tag == "p":
            texts = [r.text for r in el.iter() if r.tag.endswith("}t") and r.text]
            para_text = " ".join(texts).strip()

            # Track sub-ward label (e.g. "Sub-Ward 102 — Santacruz West")
            if para_text.startswith("Sub-Ward") or para_text.startswith("Sub-ward"):
                current_sub_ward_label = para_text
                i += 1
                continue

            # Territory heading: "T1   MSEB Colony, Santacruz West      High (n≥100)"
            hm = _T_HEAD.match(para_text)
            if hm:
                t_id       = hm.group(1)          # "T1"
                locality   = hm.group(2).strip()  # "MSEB Colony, Santacruz West"
                data_tier  = hm.group(3).strip()  # "High" / "Moderate" / "Low"

                rec = {
                    "territory_id":        t_id,
                    "locality":            locality,
                    "data_quality_tier":   data_tier,
                    "sub_ward_section":    current_sub_ward_label,
                    # Table A
                    "pop_2023":            "",
                    "households_modelled": "",
                    "area_ha":             "",
                    "settlement_type":     "",
                    "coordinates":         "",
                    "sub_ward":            "",
                    # Table B
                    "entry_point":         "",
                    "best_timing":         "",
                    "access_notes":        "",
                    # Table C
                    "n_surveyed":          "",
                    "data_quality":        "",
                    "median_age":          "",
                    "gender_m_f":          "",
                    "skilling_yes":        "",
                    "long_term_resident":  "",
                    # Table D
                    "emp_salaried":        "",
                    "emp_self_employed":   "",
                    "emp_unemployed":      "",
                    "emp_daily_wage":      "",
                    "emp_student":         "",
                    "emp_homemaker":       "",
                    "emp_wfh_only":        "",
                    # Table E
                    "edu_postgrad":        "",
                    "edu_grad_ug":         "",
                    "age_18_24":           "",
                    "age_25_29":           "",
                    "age_30_34":           "",
                    "age_35_39":           "",
                    "age_40_49":           "",
                    # Sectors/travel para
                    "top_sectors":         "",
                    "travel_le15min":      "",
                    "travel_15_30min":     "",
                    "travel_wfh_only":     "",
                    "last_updated":        TODAY,
                }

                # Consume the 5 tables that follow this paragraph
                j = i + 1
                tables_consumed = 0
                while j < len(elements) and tables_consumed < 5:
                    ej  = elements[j]
                    tj  = ej.tag.split("}")[-1]

                    if tj == "tbl":
                        data_row = _table_row(ej, 1)    # row 1 = data (row 0 = headers)
                        hdr_row  = _table_row(ej, 0)

                        if tables_consumed == 0:         # Table A — spatial
                            if len(data_row) >= 6:
                                rec["pop_2023"]            = data_row[0]
                                rec["households_modelled"] = data_row[1]
                                rec["area_ha"]             = data_row[2]
                                rec["settlement_type"]     = data_row[3]
                                rec["coordinates"]         = data_row[4]
                                rec["sub_ward"]            = data_row[5]

                        elif tables_consumed == 1:       # Table B — access
                            if len(data_row) >= 3:
                                rec["entry_point"]  = data_row[0]
                                rec["best_timing"]  = data_row[1]
                                rec["access_notes"] = data_row[2]

                        elif tables_consumed == 2:       # Table C — survey KPIs
                            if len(data_row) >= 6:
                                rec["n_surveyed"]         = data_row[0]
                                rec["data_quality"]       = data_row[1]
                                rec["median_age"]         = data_row[2]
                                rec["gender_m_f"]         = data_row[3]
                                rec["skilling_yes"]       = data_row[4]
                                rec["long_term_resident"] = data_row[5]

                        elif tables_consumed == 3:       # Table D — employment
                            # hdr_row[0] = "Employment", data starts at col 1
                            if len(data_row) >= 8:
                                rec["emp_salaried"]      = data_row[1]
                                rec["emp_self_employed"] = data_row[2]
                                rec["emp_unemployed"]    = data_row[3]
                                rec["emp_daily_wage"]    = data_row[4]
                                rec["emp_student"]       = data_row[5]
                                rec["emp_homemaker"]     = data_row[6]
                                rec["emp_wfh_only"]      = data_row[7]

                        elif tables_consumed == 4:       # Table E — education + age
                            if len(data_row) >= 8:
                                rec["edu_postgrad"]  = data_row[1]
                                rec["edu_grad_ug"]   = data_row[2]
                                rec["age_18_24"]     = data_row[3]
                                rec["age_25_29"]     = data_row[4]
                                rec["age_30_34"]     = data_row[5]
                                rec["age_35_39"]     = data_row[6]
                                rec["age_40_49"]     = data_row[7]

                        tables_consumed += 1
                        j += 1

                    elif tj == "p":
                        ptexts = [r.text for r in ej.iter() if r.tag.endswith("}t") and r.text]
                        ptext  = " ".join(ptexts).strip()

                        if ptext.startswith("Top preferred sectors"):
                            # Sectors + travel paragraph
                            s, t15, t30, twfh = _parse_sectors_travel(ptext)
                            rec["top_sectors"]    = s
                            rec["travel_le15min"] = t15
                            rec["travel_15_30min"] = t30
                            rec["travel_wfh_only"] = twfh
                            j += 1
                            break  # done with this territory
                        elif _T_HEAD.match(ptext) or ptext.startswith("Sub-Ward"):
                            # Next territory starts — stop consuming
                            break
                        else:
                            j += 1
                    else:
                        j += 1

                records.append(rec)
                i = j   # resume outer loop from where we left off
                continue

        i += 1

    df = pd.DataFrame(records)
    df.to_parquet(OUT_TERRITORY, index=False)
    print(f"  ✓ Wrote {OUT_TERRITORY}  ({len(df)} territories)")
    if len(df) > 0:
        print(f"  Sample: {df[['territory_id','locality','settlement_type','n_surveyed']].head(3).to_string(index=False)}")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN — run all three conversions
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 65)
    print("  Saksham Intelligence API — Step 1: Convert Deliverables")
    print("=" * 65)

    convert_knowledge()
    convert_schemes()
    convert_territory()

    print("\n── Verification check ───────────────────────────────────────────────")
    chunks     = sum(1 for _ in open(OUT_JSONL, encoding="utf-8"))
    schemes_df = pd.read_parquet(OUT_SCHEMES)
    terr_df    = pd.read_parquet(OUT_TERRITORY)

    print(f"  Knowledge chunks : {chunks}")
    print(f"  Schemes          : {len(schemes_df)}")
    print(f"  Territories      : {len(terr_df)}")
    print(f"  Constitution     : check gateway/config/constitution_v1.md manually")
    print()

    ok = True
    if chunks == 0:
        print("  ✗ FAIL — knowledge_base.jsonl is empty"); ok = False
    else:
        print("  ✓ knowledge_base.jsonl OK")

    if len(schemes_df) == 0:
        print("  ✗ FAIL — schemes.parquet is empty"); ok = False
    else:
        print("  ✓ schemes.parquet OK")

    if len(terr_df) == 0:
        print("  ✗ FAIL — territory_profiles.parquet is empty"); ok = False
    else:
        print("  ✓ territory_profiles.parquet OK")

    if ok:
        print("\n  ✅ All three file conversions passed. Proceed to Step 1d and then Step 2.")
    else:
        print("\n  ❌ One or more conversions failed. Review the errors above.")
