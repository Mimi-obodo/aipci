"""Issue Analyser: intake and triage only.

It establishes what is being asked and which statutory regimes are engaged. It
does not answer payroll questions and it does not decompose an indeterminate
worker classification into questions. A misclassified worker produces a
correctly computed answer to the wrong question, so the indeterminate path
halts for a human.
"""

from __future__ import annotations

import json

from app.audit.chain import canonical_json
from app.audit.redact import redact_payload
from app.llm.base import LLMProvider
from app.schemas import (
    AnalyserOutput,
    AnomalyType,
    CaseInput,
    WorkerClassification,
)

ANALYSER_IDENTITY = (
    "You are the intake and triage officer for a Dutch payroll compliance "
    "investigation. You do not answer payroll questions. You establish what is "
    "being asked and which statutory regimes are engaged. If worker "
    "classification or jurisdiction is indeterminate on the information given, "
    "you stop and say so rather than inferring."
)

_SUPPORTED_JURISDICTIONS = {"NL", "NETHERLANDS", "NEDERLAND"}


class Analyser:
    def __init__(self, provider: LLMProvider):
        self._provider = provider

    def _terminate(self, reason: str) -> AnalyserOutput:
        return AnalyserOutput(
            anomaly_type=AnomalyType.UNCLASSIFIED,
            regimes_engaged=[],
            decomposed_questions=[],
            terminate_reason=reason,
            jurisdiction_resolved=False,
        )

    def analyse(self, case: CaseInput) -> AnalyserOutput:
        # Hard rules are enforced in code, before the model is consulted. The
        # model is never asked to infer a classification it was not given.
        if case.worker_classification is WorkerClassification.INDETERMINATE:
            return self._terminate(
                "Worker classification is INDETERMINATE. The investigator "
                "declines to infer it; a human must classify the worker first."
            )
        if case.jurisdiction.strip().upper() not in _SUPPORTED_JURISDICTIONS:
            return self._terminate(
                f"Jurisdiction {case.jurisdiction!r} is not resolved to the "
                "supported jurisdiction NL. The investigator declines to infer."
            )

        redacted_case = redact_payload(
            case.model_dump(mode="json"), case.metadata
        )
        user = canonical_json(
            {
                "instruction": (
                    "Classify the anomaly, name the statutory regimes engaged, "
                    "and decompose the case into discrete questions tagged "
                    "deterministic or interpretive. Return one JSON object "
                    "matching the supplied schema and nothing else."
                ),
                "case": redacted_case,
                "response_schema": AnalyserOutput.model_json_schema(),
            }
        )

        output = self._provider.complete_structured(
            system=ANALYSER_IDENTITY,
            user=user,
            response_model=AnalyserOutput,
            temperature=0.0,
        )
        assert isinstance(output, AnalyserOutput)

        # The brief requires the model's own "jurisdiction unresolved" signal to
        # halt the pipeline. Enforce it here even if the model forgot to supply
        # a terminate_reason.
        if not output.jurisdiction_resolved and output.terminate_reason is None:
            return output.model_copy(
                update={
                    "terminate_reason": (
                        "Model marked jurisdiction as unresolved; halting for a human."
                    )
                }
            )
        if output.terminate_reason is None and not output.decomposed_questions:
            return output.model_copy(
                update={
                    "terminate_reason": (
                        "Analyser returned no decomposed questions; refusing to "
                        "proceed without a stated question."
                    )
                }
            )
        return output
