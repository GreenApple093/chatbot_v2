"""
Saksham Ontology - resolver.py
==============================
Locality resolution per Intelligence Ontology v0.2 §3.3 (Territory Grammar)
and the Hyperlocal Territory Context spec (Workflows A and C, Fallback
Cases 1-3, confidence bands).

Pure logic - no HTTP. The engine (Step 4) executes the binding plans this
module produces. The Gateway's _extract_locality_candidate() is superseded
by Resolver.resolve_all().

Usage:
    from ontology.resolver import Resolver
    R = Resolver()                       # loads ontology/data/gazetteer.json
    hits = R.resolve_all("skilling programme in Gazdher Bandh area")
    plan = R.binding_plan(hits[0])

Dependency: rapidfuzz (pip install rapidfuzz). Falls back to difflib if
rapidfuzz is unavailable, with slightly weaker fuzzy matching.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

try:
    from rapidfuzz import fuzz, process as _rf_process
    _HAVE_RAPIDFUZZ = True
except ImportError:  # graceful degradation
    import difflib
    _HAVE_RAPIDFUZZ = False

_GAZETTEER_DEFAULT = Path(__file__).resolve().parent / "data" / "gazetteer.json"

# Places adjacent to but OUTSIDE the H/West footprint. If one of these is the
# only location in the query, resolution returns an out-of-footprint result
# (Hyperlocal Case 3: do not guess, do not fabricate).
_OUT_OF_FOOTPRINT = [
    "bandra east", "khar east", "santacruz east", "santa cruz east",
    "vile parle", "andheri", "dharavi", "mahim", "worli", "goregaon",
    "jogeshwari", "kurla", "bandra kurla complex", "bkc", "powai",
]

_HIGH, _MEDIUM = "high", "medium"


def _norm(s: str) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"[\(\)\[\],\.\-_/']+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


@dataclass
class Resolution:
    canonical: str
    level: str                       # ward|region|master_locality|territory|sub_locality|landmark
    region: str | None
    confidence: float
    confidence_band: str             # high | medium
    match_type: str                  # exact_alias | fuzzy | phrase_fuzzy
    matched_text: str
    bindings: dict
    note: str | None = None
    out_of_footprint: bool = False
    disclosures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in
                ("canonical", "level", "region", "confidence", "confidence_band",
                 "match_type", "matched_text", "bindings", "note",
                 "out_of_footprint", "disclosures")}


class Resolver:
    def __init__(self, gazetteer_path: str | Path = _GAZETTEER_DEFAULT):
        g = json.load(open(gazetteer_path, encoding="utf-8"))
        self.version = g.get("version")
        self.entries: list[dict] = g["entries"]
        # alias -> entry index; longest aliases matched first
        self._alias_index: list[tuple[str, dict]] = []
        for e in self.entries:
            for a in set(e.get("aliases", []) + [_norm(e["canonical"])]):
                if a:
                    self._alias_index.append((a, e))
        self._alias_index.sort(key=lambda t: -len(t[0]))
        self._alias_strings = [a for a, _ in self._alias_index]

    # ------------------------------------------------------------------ #
    # public API
    # ------------------------------------------------------------------ #

    def resolve_all(self, text: str) -> list[Resolution]:
        """All distinct locations in the text (Hyperlocal Workflow C:
        identify every territory independently; never merge)."""
        ntext = _norm(text)
        results = self._exact_alias_matches(ntext)
        if not results:
            # OOF check BEFORE fuzzy: 'Bandra East' must never fuzz to 'Bandra West'
            if self._out_of_footprint_hit(ntext):
                return [self._oof_result(ntext)]
            fz = self._fuzzy_match(text, ntext)
            if fz:
                results = [fz]
        # even with in-footprint hits, note co-mentioned outside places
        if results and self._out_of_footprint_hit(ntext):
            for r in results:
                r.disclosures.append(
                    "The query also mentions a place outside H/West Ward; "
                    "answers cover the H/West portion only.")
        return results

    def resolve(self, text: str) -> Resolution | None:
        hits = self.resolve_all(text)
        if not hits:
            return None
        rank = {"master_locality": 0, "sub_locality": 1, "territory": 2,
                "landmark": 3, "region": 4, "ward": 5}
        hits.sort(key=lambda r: (-r.confidence, rank.get(r.level, 9)))
        return hits[0]

    def binding_plan(self, res: Resolution) -> list[dict]:
        """Ordered, concrete Intelligence-API calls for this location -
        implements Hyperlocal retrieval priority + Fallback Case 1 (parent)
        and Case 2 (ward aggregate). The engine executes these in order and
        keeps every non-empty result as evidence."""
        if res.out_of_footprint:
            return []
        plan: list[dict] = []
        b = res.bindings or {}

        if res.level == "ward":
            plan.append({"endpoint": "db_candidate_agg", "params": {},
                         "tier": "G1", "disclosure": None,
                         "note": "ward-wide candidate aggregate"})
            return plan

        if b.get("area_locality"):
            plan.append({"endpoint": "db_area",
                         "params": {"locality": b["area_locality"]},
                         "tier": "C_G1", "disclosure": None})
        for tv in (b.get("candidate_territory_values") or [])[:3]:
            plan.append({"endpoint": "db_candidate_agg",
                         "params": {"territory": tv},
                         "tier": "G1", "disclosure": None,
                         "note": "exact territory match"})
        if b.get("candidate_street_like"):
            plan.append({"endpoint": "db_candidate_agg",
                         "params": {"territory": b["candidate_street_like"]},
                         "tier": "G1",
                         "disclosure": None,
                         "note": "street-level free-text match"})
        for code in (b.get("territory_codes") or [])[:2]:
            plan.append({"endpoint": "territory", "params": {"code": code},
                         "tier": "C_G1", "disclosure": None})
        # Hyperlocal Case 1 - parent-region fallback, marked as inferred
        if not b.get("area_locality") and res.region:
            plan.append({"endpoint": "db_area",
                         "params": {"locality": res.region},
                         "tier": "C_G1",
                         "disclosure": (f"'{res.canonical}' has no dedicated area "
                                        f"profile; the {res.region} region profile "
                                        f"is used as an inferred parent match.")})
        # Case 2 - ward aggregate as final anchor
        if not plan:
            plan.append({"endpoint": "db_candidate_agg", "params": {},
                         "tier": "G1",
                         "disclosure": (f"'{res.canonical}' could not be bound to a "
                                        "specific territory; H/West ward-level "
                                        "aggregate used instead.")})
        return plan

    # ------------------------------------------------------------------ #
    # matching internals
    # ------------------------------------------------------------------ #

    def _oof_spans(self, ntext: str) -> list[tuple[int, int]]:
        spans = []
        for place in _OUT_OF_FOOTPRINT:
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(place)}(?![a-z0-9])", ntext):
                spans.append((m.start(), m.end()))
        return spans

    def _exact_alias_matches(self, ntext: str) -> list[Resolution]:
        found: list[tuple[int, int, dict, str]] = []   # (start, end, entry, alias)
        claimed: list[tuple[int, int]] = list(self._oof_spans(ntext))
        for alias, entry in self._alias_index:          # longest first
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", ntext):
                span = (m.start(), m.end())
                if any(s <= span[0] and span[1] <= e for s, e in claimed):
                    continue                             # inside a longer match
                claimed.append(span)
                found.append((span[0], span[1], entry, alias))
        seen, out = set(), []
        for start, _end, entry, alias in sorted(found):
            if entry["canonical"] in seen:
                continue
            seen.add(entry["canonical"])
            out.append(Resolution(
                canonical=entry["canonical"], level=entry["level"],
                region=entry.get("region"), confidence=1.0,
                confidence_band=_HIGH, match_type="exact_alias",
                matched_text=alias, bindings=entry.get("bindings", {}),
                note=entry.get("note")))
        return out

    _PHRASE_RX = re.compile(
        r"\b(?:in|near|around|at|of)\s+([A-Za-z][\w'\-\.]*(?:\s+[A-Za-z][\w'\-\.]*){0,3})"
        r"(?:\s+(?:area|ward|locality|colony|chawl|society|village|nagar|road))?",
        re.IGNORECASE)

    def _candidate_phrases(self, original: str, ntext: str) -> list[str]:
        phrases = []
        for m in self._PHRASE_RX.finditer(original):
            phrases.append(m.group(1))
            # also with the trailing area-word, since names like
            # "Gazdhar Bandh" end in a generic word
            phrases.append(m.group(0).split(None, 1)[1] if " " in m.group(0) else m.group(1))
        # capitalised runs of 2-4 tokens
        for m in re.finditer(r"\b([A-Z][\w'\-]+(?:\s+[A-Z][\w'\-]+){1,3})\b", original):
            phrases.append(m.group(1))
        if len(ntext.split()) <= 5:
            phrases.append(ntext)
        return [p for p in dict.fromkeys(_norm(p) for p in phrases) if len(p) >= 4]

    def _fuzzy_one(self, phrase: str) -> tuple[str, float] | None:
        if _HAVE_RAPIDFUZZ:
            hit = _rf_process.extractOne(phrase, self._alias_strings,
                                         scorer=fuzz.WRatio, score_cutoff=78)
            return (hit[0], float(hit[1])) if hit else None
        best, best_score = None, 0.0
        for a in self._alias_strings:
            s = difflib.SequenceMatcher(None, phrase, a).ratio() * 100
            if s > best_score:
                best, best_score = a, s
        return (best, best_score) if best and best_score >= 78 else None

    def _fuzzy_match(self, original: str, ntext: str) -> Resolution | None:
        best = None
        for phrase in self._candidate_phrases(original, ntext):
            hit = self._fuzzy_one(phrase)
            if hit and (best is None or hit[1] > best[1][1]):
                best = (phrase, hit)
        if best is None:
            return None
        phrase, (alias, score) = best
        entry = next(e for a, e in self._alias_index if a == alias)
        high = score >= 90
        res = Resolution(
            canonical=entry["canonical"], level=entry["level"],
            region=entry.get("region"),
            confidence=0.9 if high else 0.8,
            confidence_band=_HIGH if high else _MEDIUM,
            match_type="fuzzy", matched_text=phrase,
            bindings=entry.get("bindings", {}), note=entry.get("note"))
        if not high:
            res.disclosures.append(
                f"'{phrase}' was matched to '{entry['canonical']}' by approximate "
                f"spelling (medium confidence).")
        return res

    def _out_of_footprint_hit(self, ntext: str) -> str | None:
        for place in _OUT_OF_FOOTPRINT:
            if re.search(rf"(?<![a-z0-9]){re.escape(place)}(?![a-z0-9])", ntext):
                return place
        return None

    def _oof_result(self, ntext: str) -> Resolution:
        place = self._out_of_footprint_hit(ntext) or "the named place"
        return Resolution(
            canonical=place.title(), level="out_of_footprint", region=None,
            confidence=1.0, confidence_band=_HIGH, match_type="exact_alias",
            matched_text=place, bindings={}, out_of_footprint=True,
            disclosures=[f"'{place.title()}' is outside the H/West Ward survey "
                         "footprint; Saksham holds no verified data for it."])