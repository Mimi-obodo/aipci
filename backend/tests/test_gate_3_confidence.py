"""Gate 3: confidence below the threshold in force escalates, no exceptions."""

from pathlib import Path

from app.agents.validator import GATE_3_CONFIDENCE, validate
from app.audit.chain import AuditChain
from app.pipeline import Pipeline
from app.schemas import (
    Disposition,
    GateOutcome,
    ProcessorOutput,
)
from conftest import (
    ScriptedProvider,
    build_case,
    citation_for,
    interpretive_analysis,
    make_determination,
)


def run_validate(case, analysis, determinations, table, threshold=0.85):
    return validate(
        case=case,
        analysis=analysis,
        processor_output=ProcessorOutput(determinations=determinations),
        table=table,
        threshold=threshold,
    )


def test_confidence_below_threshold_escalates(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.62,
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    gate_3 = outcome.gate_results[2]
    assert gate_3.gate == GATE_3_CONFIDENCE
    assert gate_3.outcome is GateOutcome.FAIL
    assert gate_3.observed == 0.62
    assert gate_3.threshold == 0.85
    assert "0.62" in gate_3.reason
    assert "0.85" in gate_3.reason
    assert outcome.disposition is Disposition.AWAITING_HUMAN_REVIEW


def test_confidence_at_threshold_passes(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.85,
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    assert outcome.gate_results[2].outcome is GateOutcome.PASS


def test_threshold_in_force_is_used(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.88,
    )
    outcome = run_validate(
        case, analysis, [determination], table_2025, threshold=0.90
    )
    assert outcome.gate_results[2].outcome is GateOutcome.FAIL
    assert outcome.gate_results[2].threshold == 0.90


def test_no_determinations_fails_gate_3(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    outcome = run_validate(case, analysis, [], table_2025)
    assert outcome.gate_results[2].outcome is GateOutcome.FAIL
    assert outcome.disposition is Disposition.AWAITING_HUMAN_REVIEW


def test_scenario_4_borderline_confidence_at_gate_3(
    tmp_path: Path, table_2025
):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    borderline = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.62,
    )
    provider = ScriptedProvider([interpretive_analysis(), borderline])
    pipeline = Pipeline(
        provider=provider, chain=chain, confidence_threshold=0.85
    )
    case_file = pipeline.run(build_case(), rule_table=table_2025)

    assert case_file.disposition is Disposition.AWAITING_HUMAN_REVIEW
    assert case_file.gate_results[0].outcome is GateOutcome.PASS
    assert case_file.gate_results[1].outcome is GateOutcome.PASS
    assert case_file.gate_results[2].outcome is GateOutcome.FAIL
    assert case_file.gate_results[2].observed == 0.62
    assert chain.verify_chain() is None
