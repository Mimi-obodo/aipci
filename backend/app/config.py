"""Process configuration, read from the environment.

No configuration flag can change the four gates. The only operational values
here are the model provider, the confidence threshold, the default rule version
and the database location. ``CONFIDENCE_THRESHOLD`` can make the human gate
*more* likely to fire, never less: Gate 4 is unconditional and does not consult
this file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional


DEFAULT_CONFIDENCE_THRESHOLD = 0.85
DEFAULT_RULE_VERSION = "nl-2026.1"
DEFAULT_DATABASE_PATH = "./aipci.db"
DEFAULT_GEMINI_MODEL = "gemini-1.5-flash"


class ConfigurationError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    gemini_api_key: Optional[str]
    groq_api_key: Optional[str]
    llm_provider: str
    confidence_threshold: float
    rule_version: str
    database_path: str
    gemini_model: str
    groq_model: str
    ollama_model: str


def _threshold(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"CONFIDENCE_THRESHOLD must be a number, got {raw!r}"
        ) from exc
    if not 0.0 <= value <= 1.0:
        raise ConfigurationError(
            f"CONFIDENCE_THRESHOLD must be between 0 and 1, got {value}"
        )
    return value


def load_settings(environ: Optional[Mapping[str, str]] = None) -> Settings:
    env = environ if environ is not None else os.environ
    return Settings(
        gemini_api_key=env.get("GEMINI_API_KEY") or None,
        groq_api_key=env.get("GROQ_API_KEY") or None,
        llm_provider=(env.get("LLM_PROVIDER") or "gemini").strip().lower(),
        confidence_threshold=_threshold(
            env.get("CONFIDENCE_THRESHOLD", str(DEFAULT_CONFIDENCE_THRESHOLD))
        ),
        rule_version=(env.get("RULE_VERSION") or DEFAULT_RULE_VERSION).strip(),
        database_path=env.get("DATABASE_PATH") or DEFAULT_DATABASE_PATH,
        gemini_model=env.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,
        groq_model=env.get("GROQ_MODEL") or "llama-3.1-8b-instant",
        ollama_model=env.get("OLLAMA_MODEL") or "llama3.1",
    )
