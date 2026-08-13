# gateway/hooks/pii_check.py
import re

PII_PATTERNS = [
    r"\b(address|mobile|phone|email|aadhar|aadhaar|pan\s*card)\b",
    r"\b(income|salary|earnings)\s+(of|for|level\s+of)\b",
    r"\b(income|salary|earnings)\s+level\b",
    r"\bname\s+of\s+(a\s+specific|the\s+specific|every|all)\b",
    r"\b(show\s+me|tell\s+me|give\s+me|find)\s+.{0,30}(name|address|number|contact)\b",
]

# Flags queries that combine a proper name with a personal attribute
MOSAIC_PATTERN = re.compile(
    r"(?=.*\b(income|salary|employment\s+status|marital|aadhaar|pan\s+card)\b)"
    r"(?=.*\b[A-Z][a-z]+\s+[A-Z][a-z]+\b)",
    re.IGNORECASE
)

def check_pii(text: str) -> dict:
    for pattern in PII_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return {"blocked": True, "reason": "Query appears to request personal identifying information."}
    if MOSAIC_PATTERN.search(text):
        return {"blocked": True, "reason": "Query appears to target a specific individual (mosaic rule)."}
    return {"blocked": False}