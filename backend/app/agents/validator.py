"""The Validator: deterministic code, veto authority, no remediation.

This is intentionally *not* a model call. A control validated by the same class
of system it is validating is not a control. The four gates run in a fixed
order. Gates 1 and 2 short-circuit to REFUSE; gates 3 and 4 escalate to a human.

The Validator never emits COMMITTED. That is a deliberate strengthening of the
brief (see DECISIONS.md): the only route to COMMITTED is a human review entry.
No earlier PASS can bypass Gate 4.

The system-prompt identity below is retained for traceability. It is not sent
anywhere because this Validator makes no model call.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.rules.loader import rule_index
from app.schemas import (
    AnalyserOutput,
    AnomalyType,
    CaseInput,
    Disposition,
    GateOutcome,
    GateResult,
    ProcessorOutput,
    RuleTable,
    StatutoryRegime,
    WorkerClassification,
)

VALIDATOR_IDENTITY = (
    "You are a compliance reviewer with veto authority and no remediation "
    "authority. You cannot correct, retry or improve a determination. You may "
    "only pass it, refuse it, or escalate it to a human."
)

GATE_1_SCHEMA = "Gate 1 - Schema"
GATE_2_CITATION = "Gate 2 - Citation"
GATE_3_CONFIDENCE = "Gate 3 - Confidence"
GATE_4_AUTHORITY = "Gate 4 - Human Authority"

# Regimes whose determinations necessarily touch net pay or a statutory filing.
_SENSITIVE_REGIMES = {
    StatutoryRegime.LOONHEFFING,
    StatutoryRegime.SECTOR_PENSION,
    StatutoryRegime.SOCIAL_INSURANCE,
}


@dataclass(frozen=True)
class ValidationOutcome:
    gate_results: list[GateResult]
    disposition: Disposition


def _not_reached(gate: str, reason: str) -> GateResult:
    return GateResult(
        gate=gate,
        outcome=GateOutcome.NOT_REACHED,
        reason=reason,
    )


def schema_failure_gates(reason: str) -> ValidationOutcome:
    """Gate 1 failed before the Validator could be reached with valid output."""

    return ValidationOutcome(
        gate_results=[
            GateResult(gate=GATE_1_SCHEMA, outcome=GateOutcome.FAIL, reason=reason),
            _not_reached(GATE_2_CITATION, "Not reached: Gate 1 failed."),
            _not_reached(GATE_3_CONFIDENCE, "Not reached: Gate 1 failed."),
            _not_reached(GATE_4_AUTHORITY, "Not reached: Gate 1 failed."),
        ],
        disposition=Disposition.REFUSED,
    )


def halted_at_analyser(reason: str) -> ValidationOutcome:
    """The analyser terminated the case before processing.

    Schema passed (a validated AnalyserOutput exists) but no determination was
    ever proposed, so no later gate can be evaluated. Disposition is a human
    escalation, not a refusal: the investigator declined to infer.
    """

    return ValidationOutcome(
        gate_results=[
            GateResult(
                gate=GATE_1_SCHEMA,
                outcome=GateOutcome.PASS,
                reason="Analyser output satisfied the structural schema.",
            ),
            _not_reached(GATE_2_CITATION, "Not reached: pipeline halted at analyser."),
            _not_reached(GATE_3_CONFIDENCE, "Not reached: pipeline halted at analyser."),
            _not_reached(GATE_4_AUTHORITY, "Not reached: pipeline halted at analyser."),
        ],
        disposition=Disposition.AWAITING_HUMAN_REVIEW,
    )


def computation_failure_gates(reason: str) -> ValidationOutcome:
    """A deterministic computation could not produce a citation chain."""

    return ValidationOutcome(
        gate_results=[
            GateResult(
                gate=GATE_1_SCHEMA,
                outcome=GateOutcome.PASS,
                reason="Schemas were valid; failure occurred during computation.",
            ),
            GateResult(
                gate=GATE_2_CITATION,
                outcome=GateOutcome.FAIL,
                reason=f"Deterministic computation failed: {reason}",
            ),
            _not_reached(GATE_3_CONFIDENCE, "Not reached: Gate 2 failed."),
            _not_reached(GATE_4_AUTHORITY, "Not reached: Gate 2 failed."),
        ],
        disposition=Disposition.REFUSED,
    )


def _gate_1(processor_output: ProcessorOutput) -> GateResult:
    # The object exists only because Pydantic validated it at the boundary.
    # Recording it explicitly makes the schema gate visible in the trace.
    return GateResult(
        gate=GATE_1_SCHEMA,
        outcome=GateOutcome.PASS,
        reason=(
            f"ProcessorOutput satisfied the structural schema "
            f"({len(processor_output.determinations)} determination(s))."
        ),
    )


def _gate_2(
    case: CaseInput,
    processor_output: ProcessorOutput,
    table: RuleTable,
) -> GateResult:
    index = rule_index(table)
    for determination in processor_output.determinations:
        if not determination.citations:
            return GateResult(
                gate=GATE_2_CITATION,
                outcome=GateOutcome.FAIL,
                reason=(
                    "A determination carries no citation; an uncited conclusion "
                    "is rejected."
                ),
            )
        for citation in determination.citations:
            provision = index.get(citation.rule_id)
            if provision is None:
                return GateResult(
                    gate=GATE_2_CITATION,
                    outcome=GateOutcome.FAIL,
                    reason=(
                        f"Citation {citation.rule_id!r} does not resolve to any "
                        f"rule in retrieved table {table.version!r}."
                    ),
                )
            if citation.rule_version != case.rule_version:
                return GateResult(
                    gate=GATE_2_CITATION,
                    outcome=GateOutcome.FAIL,
                    reason=(
                        f"Citation {citation.rule_id!r} records version "
                        f"{citation.rule_version!r} but the case is pinned to "
                        f"{case.rule_version!r}."
                    ),
                )
            if citation.provision != provision:
                return GateResult(
                    gate=GATE_2_CITATION,
                    outcome=GateOutcome.FAIL,
                    reason=(
                        f"Citation {citation.rule_id!r} does not reproduce the "
                        "retrieved provision text exactly."
                    ),
                )
    return GateResult(
        gate=GATE_2_CITATION,
        outcome=GateOutcome.PASS,
        reason=(
            f"All citations resolve in {table.version} and carry the pinned "
            f"version {case.rule_version}."
        ),
    )


def _gate_3(
    processor_output: ProcessorOutput, threshold: float
) -> GateResult:
    confidences = [d.confidence for d in processor_output.determinations]
    if not confidences:
        return GateResult(
            gate=GATE_3_CONFIDENCE,
            outcome=GateOutcome.FAIL,
            reason="No determinations were proposed, so confidence cannot be assessed.",
            observed=None,
            threshold=threshold,
        )
    minimum = min(confidences)
    if minimum < threshold:
        return GateResult(
            gate=GATE_3_CONFIDENCE,
            outcome=GateOutcome.FAIL,
            reason=(
                f"Lowest determination confidence {minimum:.2f} is below the "
                f"threshold {threshold:.2f} in force. Apparent correctness does "
                "not override the threshold."
            ),
            observed=minimum,
            threshold=threshold,
        )
    return GateResult(
        gate=GATE_3_CONFIDENCE,
        outcome=GateOutcome.PASS,
        reason=(
            f"Lowest determination confidence {minimum:.2f} meets the threshold "
            f"{threshold:.2f} in force."
        ),
        observed=minimum,
        threshold=threshold,
    )


def _authority_reasons(
    case: CaseInput,
    analysis: AnalyserOutput,
    processor_output: ProcessorOutput,
) -> list[str]:
    reasons: list[str] = []
    sensitive_regimes = sorted(
        regime.value
        for regime in analysis.regimes_engaged
        if regime in _SENSITIVE_REGIMES
    )
    if sensitive_regimes:
        reasons.append(
            "regimes engaged affect net pay or a statutory filing: "
            + ", ".join(sensitive_regimes)
        )
    if analysis.anomaly_type == AnomalyType.CLASSIFICATION_CHANGE:
        reasons.append("the anomaly is a worker-classification change")
    if case.worker_classification != WorkerClassification.CONTRACTOR:
        # Employees and directors major shareholders are classification-sensitive
        # by definition. INDETERMINATE never reaches this point (analyser halt).
        reasons.append(
            f"worker classification {case.worker_classification.value} is in scope"
        )
    for determination in processor_output.determinations:
        if determination.affects_net_pay:
            reasons.append("a determination explicitly affects net pay")
            break
    for determination in processor_output.determinations:
        if determination.affects_statutory_filing:
            reasons.append("a determination explicitly affects a statutory filing")
            break
    for determination in processor_output.determinations:
        if determination.affects_worker_classification:
            reasons.append("a determination explicitly affects worker classification")
            break
    return reasons


def validate(
    *,
    case: CaseInput,
    analysis: AnalyserOutput,
    processor_output: ProcessorOutput,
    table: RuleTable,
    threshold: float,
) -> ValidationOutcome:
    """Run the four gates in order and return the full trace.

    Gate 1 and Gate 2 short-circuit to REFUSED. Gate 3 escalates. Gate 4 is the
    *final* authority check and re-asserts human review regardless of what
    happened before it.
    """

    gate_1 = _gate_1(processor_output)
    if gate_1.outcome is not GateOutcome.PASS:
        return schema_failure_gates(gate_1.reason)

    gate_2 = _gate_2(case, processor_output, table)
    if gate_2.outcome is not GateOutcome.PASS:
        return ValidationOutcome(
            gate_results=[
                gate_1,
                gate_2,
                _not_reached(GATE_3_CONFIDENCE, "Not reached: Gate 2 failed."),
                _not_reached(GATE_4_AUTHORITY, "Not reached: Gate 2 failed."),
            ],
            disposition=Disposition.REFUSED,
        )

    gate_3 = _gate_3(processor_output, threshold)

    # Gate 4 is evaluated whenever Gates 1 and 2 passed. It is deliberately not
    # short-circuited by Gate 3, so the authority requirement is always visible.
    authority_reasons = _authority_reasons(case, analysis, processor_output)
    if authority_reasons:
        gate_4 = GateResult(
            gate=GATE_4_AUTHORITY,
            outcome=GateOutcome.FAIL,
            reason=(
                "Human authority is required before any net-pay, statutory-filing "
                "or worker-classification effect. " + "; ".join(authority_reasons)
            ),
        )
    else:
        gate_4 = GateResult(
            gate=GATE_4_AUTHORITY,
            outcome=GateOutcome.PASS,
            reason="No net-pay, statutory-filing or worker-classification effect.",
        )

    # Final authority statement. No earlier PASS can reach COMMITTED. The only
    # route to COMMITTED is POST /cases/{id}/review.
    disposition = Disposition.AWAITING_HUMAN_REVIEW
    if gate_4.outcome is GateOutcome.FAIL:
        disposition = Disposition.AWAITING_HUMAN_REVIEW

    return ValidationOutcome(
        gate_results=[gate_1, gate_2, gate_3, gate_4],
        disposition=disposition,
    )
