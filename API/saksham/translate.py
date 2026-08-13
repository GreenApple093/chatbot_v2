# translate.py
# Saksham translate-at-the-edge module — Step 4 (Sarvam AI edition)
# Detects Marathi/Hindi input, translates to English for the RAG pipeline,
# then translates the answer back. English input passes through untouched.
#
# Provider: Sarvam AI Translate (https://api.sarvam.ai/translate)
# Model:    sarvam-translate:v1 (all 22 scheduled languages, formal mode)
# Required env var:
#   SARVAM_API_KEY  — API subscription key from dashboard.sarvam.ai
#
# If the env var is absent, the module runs in PASSTHROUGH mode (English only).
# A translation outage never crashes a chat turn — always falls back to
# returning the original text.

import os
import logging

import requests
from dotenv import load_dotenv
from langdetect import detect, DetectorFactory

load_dotenv()

DetectorFactory.seed = 42  # deterministic langdetect

log = logging.getLogger("saksham.translate")

SARVAM_URL = "https://api.sarvam.ai/translate"
SARVAM_MODEL = "sarvam-translate:v1"
MAX_CHARS = 1900  # API limit is 2000; keep headroom

# langdetect code -> Sarvam language code
LANG_MAP = {
    "mr": "mr-IN",
    "hi": "hi-IN",
    "en": "en-IN",
}

SUPPORTED_INPUT_LANGS = {"mr", "hi"}  # everything else passes through as English


def _api_key() -> str | None:
    return os.getenv("SARVAM_API_KEY")


def _sarvam_translate(text: str, source: str, target: str) -> str:
    """Single Sarvam translate call. Raises on HTTP error."""
    resp = requests.post(
        SARVAM_URL,
        headers={
            "api-subscription-key": _api_key(),
            "Content-Type": "application/json",
        },
        json={
            "input": text,
            "source_language_code": source,
            "target_language_code": target,
            "model": SARVAM_MODEL,
        },
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["translated_text"]


def _translate_chunked(text: str, source: str, target: str) -> str:
    """Translate text, splitting by paragraph if it exceeds the 2000-char limit."""
    if len(text) <= MAX_CHARS:
        return _sarvam_translate(text, source, target)

    chunks, current = [], ""
    for para in text.split("\n"):
        if len(current) + len(para) + 1 > MAX_CHARS:
            if current:
                chunks.append(current)
            current = para
        else:
            current = f"{current}\n{para}" if current else para
    if current:
        chunks.append(current)

    return "\n".join(_sarvam_translate(c, source, target) for c in chunks)


def detect_language(text: str) -> str:
    """Return 'mr', 'hi', or 'en'. Romanised Indic and failures -> 'en'."""
    try:
        lang = detect(text)
        return lang if lang in SUPPORTED_INPUT_LANGS else "en"
    except Exception:
        return "en"


def to_english(text: str) -> tuple[str, str]:
    """
    Translate user input to English for the RAG pipeline.
    Returns (english_text, detected_lang). detected_lang is 'en', 'hi', or 'mr'.
    """
    lang = detect_language(text)
    if lang == "en":
        return text, "en"
    if not _api_key():
        log.warning("SARVAM_API_KEY not set — passthrough mode, input kept as-is.")
        return text, "en"
    try:
        english = _translate_chunked(text, LANG_MAP[lang], "en-IN")
        return english, lang
    except Exception as e:
        log.warning("Sarvam translate-in failed (%s) — passing through.", e)
        return text, "en"


def from_english(text: str, target_lang: str) -> str:
    """
    Translate the English answer back to the user's language.
    target_lang is the detected_lang returned by to_english().
    """
    if target_lang == "en" or not _api_key():
        return text
    try:
        return _translate_chunked(text, "en-IN", LANG_MAP[target_lang])
    except Exception as e:
        log.warning("Sarvam translate-out failed (%s) — returning English.", e)
        return text