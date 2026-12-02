"""Groq implementation of ``LLMProvider``.

Provided to show the architecture is not tied to one vendor. It uses the
OpenAI-compatible chat-completions endpoint with JSON mode. It is not required
for the demonstration and is not exercised by CI (no key).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from pydantic import BaseModel

from app.llm.base import ProviderError, SchemaGateFailure, parse_structured

_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider:
    def __init__(self, *, api_key: Optional[str], model: str = "llama-3.1-8b-instant"):
        if not api_key:
            raise ProviderError(
                "GROQ_API_KEY is not set; Groq provider cannot be constructed"
            )
        self._api_key = api_key
        self._model = model

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> BaseModel:
        body = json.dumps(
            {
                "model": self._model,
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            _ENDPOINT,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read()
        except (urllib.error.URLError, OSError) as exc:
            raise ProviderError(f"groq request failed: {exc}") from exc

        try:
            envelope = json.loads(raw)
            text = envelope["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise SchemaGateFailure(f"unexpected groq envelope: {exc}") from exc
        return parse_structured(text, response_model)
