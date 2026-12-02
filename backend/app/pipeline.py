"""The orchestrator: one fixed sequence, one pass, no loops and no retries.

Sequence
--------
1. hash the input and pin the rule table version;
2. redact personal data for the trace;
3. analyse (halt for a human if the analyser terminates);
4. process (deterministic engine or interpretive model);
5. validate (four deterministic gates);
6. redact the complete trace, write one audit entry, return one CaseFile.

``rule_table`` is injectable so that the scenario harness can demonstrate a
version mismatch (scenario 6) and so that tests can use synthetic tables. It
cannot bypass Gate 4 or any other gate: the injected table is still checked
against the case pin by Gate 2.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.agents.analyser import Analyser
from app.agents.processor import Processor, ProcessorError
from app.agents.validator import (
    ValidationOutcome,
    computation_failure_gates,
    halted_at_analyser,
    schema_failure_gates,
    validate,
)
from app.audit.chain import AuditChain, canonical_json
from app.audit.redact import redact_payload
from app.llm.base import LLMProvider, ProviderError, SchemaGateFailure
from app.rules.engine import CalculationError
from app.rules.loader import RuleTableError, load_table
from app.schemas import (
    AnalyserOutput,
    AnomalyType,
    CaseFile,
    CaseInput,
    Determination,
    Disposition,
    GateResult,
    ProcessorOutput,
    RuleTable,
)


def hash_input(case: CaseInput) -> str:
    payload = canonical_json(case.model_dump(mode="python"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _minimum_confidence(processor_output: Optional[ProcessorOutput]) -> Optional[float]:
    if processor_output is None or not processor_output.determinations:
        return None
    return min(d.confidence for d in processor_output.determinations)


class Pipeline:
    def __init__(
        self,
        *,
        provider: LLMProvider,
        chain: AuditChain,
        confidence_threshold: float,
        rules_directory: Optional[Path] = None,
    ):
        self._provider = provider
        self._chain = chain
        self._threshold = confidence_threshold
        self._rules_directory = rules_directory

    def run(
        self, case: CaseInput, *, rule_table: Optional[RuleTable] = None
    ) -> CaseFile:
        case_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat()
        input_hash = hash_input(case)

        try:
            table = rule_table or load_table(
                case.rule_version, self._rules_directory
            )
        except RuleTableError as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=[],
                analysis=None,
                processor_output=None,
                outcome=computation_failure_gates(str(exc)),
                terminate_reason=None,
            )

        consulted = [table.version]
        analyser = Analyser(self._provider)
        try:
            analysis = analyser.analyse(case)
        except SchemaGateFailure as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=None,
                processor_output=None,
                outcome=schema_failure_gates(
                    f"Gate 1 rejected analyser output: {exc}"
                ),
                terminate_reason=None,
            )
        except ProviderError as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=None,
                processor_output=None,
                outcome=schema_failure_gates(
                    f"Gate 1: no valid structured model output was produced: {exc}"
                ),
                terminate_reason=None,
            )

        if analysis.terminate_reason is not None:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=analysis,
                processor_output=None,
                outcome=halted_at_analyser(analysis.terminate_reason),
                terminate_reason=analysis.terminate_reason,
            )

        processor = Processor(self._provider, table)
        try:
            processor_output = processor.process(case, analysis)
        except SchemaGateFailure as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=analysis,
                processor_output=None,
                outcome=schema_failure_gates(
                    f"Gate 1 rejected processor output: {exc}"
                ),
                terminate_reason=None,
            )
        except ProviderError as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=analysis,
                processor_output=None,
                outcome=schema_failure_gates(
                    f"Gate 1: processor produced no valid structured output: {exc}"
                ),
                terminate_reason=None,
            )
        except (ProcessorError, CalculationError) as exc:
            return self._finish(
                case=case,
                case_id=case_id,
                input_hash=input_hash,
                timestamp=timestamp,
                consulted=consulted,
                analysis=analysis,
                processor_output=None,
                outcome=computation_failure_gates(str(exc)),
                terminate_reason=None,
            )

        outcome = validate(
            case=case,
            analysis=analysis,
            processor_output=processor_output,
            table=table,
            threshold=self._threshold,
        )
        return self._finish(
            case=case,
            case_id=case_id,
            input_hash=input_hash,
            timestamp=timestamp,
            consulted=consulted,
            analysis=analysis,
            processor_output=processor_output,
            outcome=outcome,
            terminate_reason=None,
        )

    # -- single write path --------------------------------------------------

    def _finish(
        self,
        *,
        case: CaseInput,
        case_id: str,
        input_hash: str,
        timestamp: str,
        consulted: list[str],
        analysis: Optional[AnalyserOutput],
        processor_output: Optional[ProcessorOutput],
        outcome: ValidationOutcome,
        terminate_reason: Optional[str],
    ) -> CaseFile:
        determinations = (
            processor_output.determinations if processor_output is not None else []
        )
        gate_results = outcome.gate_results

        trace_payload = {
            "analysis": analysis.model_dump(mode="json") if analysis else None,
            "determinations": [
                determination.model_dump(mode="json")
                for determination in determinations
            ],
            "gate_results": [gate.model_dump(mode="json") for gate in gate_results],
            "terminate_reason": terminate_reason,
            "rule_version": case.rule_version,
            "rule_versions_consulted": consulted,
            "anomaly_type": (
                analysis.anomaly_type.value if analysis is not None else None
            ),
        }

        # Redaction is a property of the write path, not a later cleanup. The
        # same redacted object feeds both the audit row and the returned case.
        redacted_trace = redact_payload(trace_payload, case.metadata)
        redacted_gate_results = [
            GateResult.model_validate(item)
            for item in redacted_trace["gate_results"]
        ]
        redacted_determinations = [
            Determination.model_validate(item)
            for item in redacted_trace["determinations"]
        ]
        redacted_terminate_reason = redacted_trace["terminate_reason"]

        confidence = _minimum_confidence(processor_output)
        audit_entry_id = self._chain.append(
            case_id=case_id,
            timestamp=timestamp,
            input_hash=input_hash,
            rule_versions={
                "pinned": case.rule_version,
                "consulted": consulted,
            },
            agent_traces=canonical_json(redacted_trace),
            confidence=confidence,
            threshold=self._threshold,
            gate_results=[
                gate.model_dump(mode="json") for gate in redacted_gate_results
            ],
            disposition=outcome.disposition.value,
        )

        return CaseFile(
            case_id=case_id,
            input_hash=input_hash,
            rule_version=case.rule_version,
            rule_versions_consulted=consulted,
            anomaly_type=analysis.anomaly_type if analysis is not None else None,
            terminate_reason=redacted_terminate_reason,
            gate_results=redacted_gate_results,
            determinations=redacted_determinations,
            confidence_threshold=self._threshold,
            disposition=outcome.disposition,
            audit_entry_id=audit_entry_id,
            created_at=timestamp,
        )


def casefile_from_entry(entry: dict) -> CaseFile:
    """Reconstruct a CaseFile from an audit entry (latest entry wins)."""

    traces = json.loads(entry["agent_traces"])
    versions = json.loads(entry["rule_versions"])
    anomaly_type = traces.get("anomaly_type")
    return CaseFile(
        case_id=entry["case_id"],
        input_hash=entry["input_hash"],
        rule_version=versions.get("pinned", ""),
        rule_versions_consulted=versions.get("consulted", []),
        anomaly_type=AnomalyType(anomaly_type) if anomaly_type else None,
        terminate_reason=traces.get("terminate_reason"),
        gate_results=[
            GateResult.model_validate(item) for item in traces.get("gate_results", [])
        ],
        determinations=[
            Determination.model_validate(item)
            for item in traces.get("determinations", [])
        ],
        confidence_threshold=(
            entry["threshold"]
            if entry["threshold"] is not None
            else 0.0
        ),
        disposition=Disposition(entry["disposition"]),
        audit_entry_id=entry["id"],
        created_at=entry["timestamp"],
    )
