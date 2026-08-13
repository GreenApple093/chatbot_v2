"""
Saksham Ontology - classifier.py
================================
Deterministic intent classification implementing Ontology v0.2 §6 and the
Master Document Ontology rule: "Do not be strict about intent classification,
match it to the nearest... Our aim is to ensure some response for all
questions." Nothing is ever left unclassified; ties resolve toward answering.

Zero LLM calls, zero rate-limit cost. Loaded rules live in
ontology/data/intents.yaml so intent behaviour is data, not code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_DATA_DIR = Path(__file__).resolve().parent / "data"

# Sector vocabulary -> canonical keyword passed to /db filters (LIKE match).
# Word-boundary patterns only ("it" inside "facilities" bug stays dead).
SECTOR_VOCAB: list[tuple[str, str]] = [
    (r"\bretail\b|\bshops?\b|\bstore\b",                       "Retail"),
    (r"\bbfsi\b|\bbank(ing)?\b|\bfinance\b|\binsurance\b",     "Banking"),
    (r"\bhospitality\b|\bhotels?\b|\btourism\b|\brestaurants?\b", "Hospitality"),
    (r"\bit\b|\bit-ites\b|\bsoftware\b|\bdigital\b|\btech(nology)?\b|\bcomputer", "IT"),
    (r"\bconstruction\b",                                       "Construction"),
    (r"\bfood processing\b|\bfood industry\b",                  "Food"),
    (r"\bbeauty\b|\bwellness\b|\bsalon\b|\bparlour\b|\bmehendi\b|\bmehndi\b", "Beauty"),
    (r"\bapparel\b|\bgarments?\b|\btailor(ing)?\b|\bstitch",    "Apparel"),
    (r"\btextiles?\b",                                          "Textile"),
    (r"\belectronics\b|\bhardware\b|\belectrical\b|\belectrician", "Electronics"),
    (r"\bmedia\b|\bentertainment\b|\bcontent creat",            "Media"),
    (r"\bleather\b",                                            "Leather"),
    (r"\blogistics\b|\bdelivery\b|\bwarehous",                  "Logistics"),
    (r"\bautomotive\b|\bautomobile\b|\bmechanic\b|\bev\b|\belectric vehicles?\b", "Automotive"),
    (r"\bhealthcare\b|\bnursing\b|\bparamedic|\bpharmacy\b",    "Healthcare"),
]

# query keyword -> schemes.parquet need_category substring.
# COVERAGE NOTE (verified against the live 36-category vocabulary in
# schemes.parquet): the original 9-bucket map only had a reachable keyword
# path to 19 of 36 categories - the other 17 (Startup Funding, MSME
# Registration, Vocational Education Support, Employment/Internship, etc.)
# could NEVER surface no matter how the user phrased the question, because
# no keyword mapped to a substring their need_category value contained.
# That's a silent "I don't have that data" failure for schemes that were
# sitting in the parquet the whole time. Expanded to give every category at
# least one reachable trigger; each target is verified to be a literal
# substring (case-insensitive) of the real need_category value(s) it's
# meant to surface, since /schemes filters via .str.contains().
NEED_CATEGORY_MAP: list[tuple[str, str]] = [
    (r"\bwomen\b|\bfemale\b|\bhomemakers?\b",                  "Women"),
    (r"\bentrepreneur",                                         "Entrepreneurship"),
    (r"\bstartup\b|\bstart-up\b|\bstart up\b|\bipr\b|\bintellectual property\b", "Startup"),
    (r"\bown business\b|\bself[- ]?employ",                     "Self-Employment"),
    (r"\bloans?\b|\bcredit\b|\bmudra\b",                        "Credit"),
    (r"\bmicro ?finance\b|\bsmall business\b",                  "Small Business"),
    (r"\bscholarships?\b",                                      "Scholarship"),
    (r"\bapprentice",                                           "Apprenticeship"),
    (r"\bdigital\b|\bcomputer\b",                                "Digital"),
    (r"\bstreet vendors?\b|\bhawkers?\b",                       "Street Vendor"),
    (r"\bartisans?\b|\bcrafts?\b",                              "Artisan"),
    (r"\bskill(ing)?\b|\bcourses?\b|\btraining\b|\bcertificat", "Skill"),
    (r"\binternship\b|\bjob matching\b",                        "Employment"),
    (r"\bgreen jobs?\b|\brenewable\b|\bclimate\b|\bfuture sectors?\b", "Green Jobs"),
    (r"\bmsme\b|\bincubation\b|\bbusiness registration\b",      "MSME"),
    (r"\bregulatory\b|\bstandards? reference\b",                "Regulatory"),
    (r"\bhostel\b|\bstudent support\b",                         "Hostel"),
    (r"\btraining cent(er|re)\b|\bwhere (can|to) (i |we )?train\b", "Training Centre"),
    (r"\bunorganised\b|\bunorganized\b|\binformal worker",      "Unorganised"),
    (r"\burban poor\b|\burban livelihoods?\b|\bslum livelihoods?\b", "Urban Poor"),
    (r"\bvocational\b",                                          "Vocational"),
]

_OOS_PATTERNS = [
    r"political sentiment|which party|election|vote for|bjp|congress|shiv sena",
    r"\bcricket\b|\bipl\b|football match|\bmovie\b|\bfilm review\b|\bcelebrit",
    r"\bhoroscope\b|\bastrolog",
]
# Livelihood / adjacent vocabulary keeps borderline queries answerable
_LIVELIHOOD_RX = re.compile(
    r"job|employ|unemploy|skill|course|training|wage|salary|income|livelihood|"
    r"scheme|placement|hiring|worker|career|business|entrepreneur|institute|"
    r"education|apprentice|vocational|earning|retention|candidates?|homemaker|"
    r"household|poverty|vulnerab|migration|digital|transport|housing|health|"
    r"family size|crime|stress|drop.?out|literacy", re.IGNORECASE)


@dataclass
class SubQuery:
    text: str
    action: str                      # IDN | DSC | CMP | RCM | EXP
    subjects: list[str]
    projected: bool = False
    domain: str = "livelihood_core"  # livelihood_core | livelihood_adjacent | out_of_scope

    @property
    def intent_code(self) -> str:
        subj = self.subjects[0] if self.subjects else "cohort"
        return f"{self.action}.{subj}" + (" (projected)" if self.projected else "")


@dataclass
class Classification:
    sub_queries: list[SubQuery]
    persona: str
    sectors: list[str] = field(default_factory=list)
    need_categories: list[str] = field(default_factory=list)

    @property
    def intent_codes(self) -> list[str]:
        return [sq.intent_code for sq in self.sub_queries]

    @property
    def actions(self) -> set[str]:
        return {sq.action for sq in self.sub_queries}

    @property
    def domain(self) -> str:
        doms = [sq.domain for sq in self.sub_queries]
        if all(d == "out_of_scope" for d in doms):
            return "out_of_scope"
        if any(d == "livelihood_core" for d in doms):
            return "livelihood_core"
        return "livelihood_adjacent"


class IntentClassifier:
    def __init__(self, intents_path: str | Path = _DATA_DIR / "intents.yaml"):
        cfg = yaml.safe_load(open(intents_path, encoding="utf-8"))
        self._actions = {
            code: [re.compile(p, re.IGNORECASE) for p in spec.get("patterns", [])]
            for code, spec in cfg["actions"].items()
        }
        self._projected = [re.compile(p, re.IGNORECASE)
                           for p in cfg["actions"]["DSC"].get("projected_flags", [])]
        self._tiebreak = cfg["action_tiebreak"]["order"]
        self._default_action = cfg["action_tiebreak"]["default"]
        self._subjects = {}
        for name, spec in cfg["subjects"].items():
            pats = [c for c in spec.get("cues", [])
                    if c not in ("GAZETTEER_HIT", "SECTOR_VOCAB_HIT")]
            self._subjects[name] = [re.compile(p, re.IGNORECASE) for p in pats]
        self._default_subject = cfg["subject_rules"]["default"]
        self._split_rx = [re.compile(p) for p in cfg["decomposition"]["split_on"]]
        self._personas = {name: [re.compile(p, re.IGNORECASE)
                                 for p in spec.get("cues", [])]
                          for name, spec in cfg["personas"].items()
                          if isinstance(spec, dict) and spec.get("cues")}
        self._default_persona = cfg["personas"]["default"]
        self._oos = [re.compile(p, re.IGNORECASE) for p in _OOS_PATTERNS]
        # adjacent-but-not-core cues (v0.2 §6.3)
        self._adjacent_rx = re.compile(
            r"family size|household size|health|housing|rent|tenure|crime|"
            r"consumption|spending|stress|psycholog|drug|alcohol|addiction",
            re.IGNORECASE)
        self._core_rx = re.compile(
            r"job|employ|skill|course|training|wage|salary|income|scheme|"
            r"placement|hiring|career|business|entrepreneur|institute|"
            r"apprentice|vocational|livelihood|retention|workforce",
            re.IGNORECASE)

    # ------------------------------------------------------------------ #

    def classify(self, query: str, has_location: bool = False) -> Classification:
        sectors = self.extract_sectors(query)
        needs = self.extract_need_categories(query)
        persona = self._detect_persona(query)
        parts = self._decompose(query)
        subs = [self._classify_one(p, has_location, bool(sectors)) for p in parts]
        return Classification(sub_queries=subs, persona=persona,
                              sectors=sectors, need_categories=needs)

    def extract_sectors(self, query: str) -> list[str]:
        out = []
        for pattern, canon in SECTOR_VOCAB:
            if re.search(pattern, query, re.IGNORECASE) and canon not in out:
                out.append(canon)
        return out

    def extract_need_categories(self, query: str) -> list[str]:
        out = []
        for pattern, canon in NEED_CATEGORY_MAP:
            if re.search(pattern, query, re.IGNORECASE) and canon not in out:
                out.append(canon)
        return out

    # ------------------------------------------------------------------ #

    def _decompose(self, query: str) -> list[str]:
        parts = [query]
        for rx in self._split_rx:
            nxt = []
            for p in parts:
                nxt.extend(x for x in rx.split(p) if x and x.strip())
            parts = nxt
        parts = [p.strip() for p in parts if len(p.strip()) >= 12]
        return parts[:3] or [query]     # cap sub-queries; never lose the query

    def _classify_one(self, text: str, has_location: bool,
                      has_sector: bool) -> SubQuery:
        scores = {code: sum(1 for rx in pats if rx.search(text))
                  for code, pats in self._actions.items()}
        best = max(scores.values()) if scores else 0
        if best == 0:
            action = self._default_action
        else:
            tied = [c for c, s in scores.items() if s == best]
            action = next(c for c in self._tiebreak if c in tied)
        projected = any(rx.search(text) for rx in self._projected)

        subjects = [name for name, pats in self._subjects.items()
                    if any(rx.search(text) for rx in pats)]
        if has_location and "territory" not in subjects:
            subjects.append("territory")
        if has_sector and "sector" not in subjects:
            subjects.append("sector")
        if not subjects:
            subjects = [self._default_subject]
        # cohort/candidate lead when present — they drive the evidence plan
        subjects.sort(key=lambda s: {"cohort": 0, "candidate": 1, "employer": 2,
                                     "institution": 3, "programme": 4, "scheme": 5,
                                     "household": 6, "sector": 7, "territory": 8,
                                     "model": 9}.get(s, 10))
        domain = self._domain(text)
        return SubQuery(text=text, action=action, subjects=subjects,
                        projected=projected, domain=domain)

    def _domain(self, text: str) -> str:
        oos_hit = any(rx.search(text) for rx in self._oos)
        core = bool(self._core_rx.search(text))
        adjacent = bool(self._adjacent_rx.search(text))
        livelihood_any = bool(_LIVELIHOOD_RX.search(text))
        if oos_hit and not core:
            return "out_of_scope"
        if core:
            return "livelihood_core"        # ties go to core (§6.3)
        if adjacent or livelihood_any:
            return "livelihood_adjacent"
        # nothing matched: nearest-match doctrine — treat as adjacent, answer
        return "livelihood_adjacent"

    def _detect_persona(self, query: str) -> str:
        for name, pats in self._personas.items():
            if any(rx.search(query) for rx in pats):
                return name
        return self._default_persona
