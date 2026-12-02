"""Local Ollama implementation of ``LLMProvider``.

Uses the local ``/api/chat`` endpoint with JSON format mode. No key is required.
Not exercised by CI; included to make the provider abstraction inspectable.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from pydantic import BaseModel

from app.llm.base import ProviderError, SchemaGateFailure, parse_structured


class OllamaProvider:
    def __init__(self, *, model: str = "llama3.1", host: str | None = None):
        self._model = model
        self._host = (host or os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")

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
                "stream": False,
                "format": "json",
                "options": {"temperature": temperature},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self._host}/api/chat",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read()
        except (urllib.error.URLError, OSError) as exc:
            raise ProviderError(f"ollama request failed: {exc}") from exc

        try:
            envelope = json.loads(raw)
            text = envelope["message"]["content"]
        except (ValueError, KeyError, TypeError) as exc:
            raise SchemaGateFailure(f"unexpected ollama envelope: {exc}") from exc
        return parse_structured(text, response_model)
