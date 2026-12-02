"""Google Gemini implementation of ``LLMProvider``.

Only this provider is required to work for the demonstration. The API key is
read from GEMINI_API_KEY (via Settings) and is never logged, serialised or
included in an audit entry.
"""

from __future__ import annotations

import logging
from typing import Optional

from pydantic import BaseModel

from app.llm.base import ProviderError, SchemaGateFailure, parse_structured

logger = logging.getLogger(__name__)


class GeminiProvider:
    def __init__(self, *, api_key: Optional[str], model: str = "gemini-1.5-flash"):
        if not api_key:
            raise ProviderError(
                "GEMINI_API_KEY is not set; Gemini provider cannot be constructed"
            )
        # Imported lazily so that the rest of the application (and CI) can run
        # without constructing a provider at all.
        from google import genai

        self._model = model
        self._client = genai.Client(api_key=api_key)

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> BaseModel:
        from google.genai import types

        logger.info(
            "gemini structured completion model=%s response_model=%s temperature=%s",
            self._model,
            response_model.__name__,
            temperature,
        )
        config = types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json",
        )
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=user,
                config=config,
            )
        except Exception as exc:  # network/SDK failure, not a schema failure
            raise ProviderError(f"gemini request failed: {exc}") from exc

        text = getattr(response, "text", None)
        if not text:
            raise SchemaGateFailure("gemini returned an empty response body")
        # No retry and no repair: a bad payload is a Gate 1 refusal.
        return parse_structured(text, response_model)
