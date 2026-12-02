"""Gate 1: a model response that does not parse is rejected without retry."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.audit.chain import AuditChain
from app.llm.base import SchemaGateFailure, parse_structured
from app.pipeline import Pipeline
from app.schemas import (
    AnalyserOutput,
    CaseInput,
    Determination,
    Disposition,
    GateOutcome,
)
from conftest import ScriptedProvider, build_case


def test_case_input_forbids_extra_fields():
    with pytest.raises(ValidationError):
        CaseInput.model_validate(
            {
                "anomaly_description": "x",
                "worker_classification": "EMPLOYEE",
                "jurisdiction": "NL",
                "period": {"year": 2025},
                "gross_amount": "1000",
                "rule_version": "nl-2025.1",
                "rogue_field": "should be rejected",
            }
        )


def test_analyser_output_forbids_extra_fields():
    with pytest.raises(ValidationError):
        AnalyserOutput.model_validate(
            {
                "anomaly_type": "UNCLASSIFIED",
                "regimes_engaged": [],
                "decomposed_questions": [],
                "unexpected": True,
            }
        )


def test_confidence_outside_range_is_rejected():
    with pytest.raises(ValidationError):
        Determination(
            question="q",
            answer="a",
            citations=[],
            computed_values={},
            confidence=1.5,
        )


def test_malformed_json_raises_schema_gate_failure():
    with pytest.raises(SchemaGateFailure):
        parse_structured("{not json", AnalyserOutput)


def test_extra_field_from_model_raises_schema_gate_failure():
    payload = (
        '{"anomaly_type":"UNCLASSIFIED","regimes_engaged":[],'
        '"decomposed_questions":[],"invented":1}'
    )
    with pytest.raises(SchemaGateFailure):
        parse_structured(payload, AnalyserOutput)


def test_valid_payload_parses():
    payload = (
        '{"anomaly_type":"UNCLASSIFIED","regimes_engaged":[],'
        '"decomposed_questions":[],"terminate_reason":null,'
        '"jurisdiction_resolved":true}'
    )
    result = parse_structured(payload, AnalyserOutput)
    assert isinstance(result, AnalyserOutput)


def test_malformed_model_output_refuses_at_gate_1_without_retry(
    tmp_path: Path, table_2025
):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    provider = ScriptedProvider(["{this is not valid json"])
    pipeline = Pipeline(
        provider=provider, chain=chain, confidence_threshold=0.85
    )

    case_file = pipeline.run(build_case(), rule_table=table_2025)

    assert case_file.disposition is Disposition.REFUSED
    assert case_file.gate_results[0].outcome is GateOutcome.FAIL
    assert [gate.outcome for gate in case_file.gate_results[1:]] == [
        GateOutcome.NOT_REACHED,
        GateOutcome.NOT_REACHED,
        GateOutcome.NOT_REACHED,
    ]
    assert len(provider.calls) == 1, "a schema failure must not be retried"
    assert case_file.determinations == []
    assert chain.verify_chain() is None
    assert chain.count() == 1
