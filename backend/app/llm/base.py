"""Provider-agnostic structured-completion boundary.

The contract is deliberately narrow: one call in, one fully validated Pydantic
model out, or an exception. There is no retry, no JSON repair and no fallback to
a looser parse, because retrying is a remediation path and remediation is what
the architecture forbids.

A parse failure is a ``SchemaGateFailure``. The pipeline records it as a Gate 1
failure and refuses the case.
"""

from __future__ import annotations

import json
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ValidationError


class SchemaGateFailure(Exception):
    """The model response did not satisfy the structural gate."""


class ProviderError(Exception):
    """Transport/configuration failure — distinct from a schema failure."""


@runtime_checkable
class LLMProvider(Protocol):
    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> BaseModel:
        ...


def parse_structured(payload: str, response_model: type[BaseModel]) -> BaseModel:
    """Parse one JSON payload into ``response_model``; never repair.

    ``json.loads`` plus ``model_validate`` is intentionally the whole
    implementation. If the payload is not exactly the requested shape, the
    caller gets a SchemaGateFailure.
    """

    if not isinstance(payload, str) or not payload.strip():
        raise SchemaGateFailure("model returned an empty response")
    try:
        data: Any = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise SchemaGateFailure(f"model response is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemaGateFailure(
            f"model response must be a JSON object, got {type(data).__name__}"
        )
    try:
        return response_model.model_validate(data)
    except ValidationError as exc:
        raise SchemaGateFailure(
            f"model response does not satisfy {response_model.__name__}: {exc}"
        ) from exc


def build_provider(settings) -> LLMProvider:
    """Instantiate the configured provider.

    Imports are local so that selecting Ollama does not require the Gemini SDK
    to be configured, and so that a missing key is reported when a provider is
    actually requested.
    """

    provider = settings.llm_provider
    if provider == "gemini":
        from app.llm.gemini import GeminiProvider

        return GeminiProvider(
            api_key=settings.gemini_api_key, model=settings.gemini_model
        )
    if provider == "groq":
        from app.llm.groq import GroqProvider

        return GroqProvider(api_key=settings.groq_api_key, model=settings.groq_model)
    if provider == "ollama":
        from app.llm.ollama import OllamaProvider

        return OllamaProvider(model=settings.ollama_model)
    raise ProviderError(f"unknown LLM_PROVIDER {provider!r}")
