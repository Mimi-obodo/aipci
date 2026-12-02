"""Gate 2: an interpretive determination must cite a rule that resolves.

The gate is stronger than the minimum in the brief: every citation on every
determination is checked for existence, pinned version and exact provision text.
That is what makes scenario 6 (a deterministic computation against the wrong
table) fail at Gate 2 rather than in the model.
"""

from pathlib import Path

from app.agents.validator import GATE_2_CITATION, validate
from app.audit.chain import AuditChain
from app.pipeline import Pipeline
from app.rules.loader import rule_index
from app.schemas import (
    Citation,
    Disposition,
    GateOutcome,
    ProcessorOutput,
    StatutoryRegime,
)
from conftest import (
    ScriptedProvider,
    build_case,
    citation_for,
    interpretive_analysis,
    make_determination,
    wage_analysis,
)


def run_validate(case, analysis, determinations, table, threshold=0.85):
    return validate(
        case=case,
        analysis=analysis,
        processor_output=ProcessorOutput(determinations=determinations),
        table=table,
        threshold=threshold,
    )


def test_resolving_citation_passes_gate_2(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.95,
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    gate_2 = outcome.gate_results[1]
    assert gate_2.gate == GATE_2_CITATION
    assert gate_2.outcome is GateOutcome.PASS


def test_unresolvable_rule_id_refuses(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[
            Citation(
                rule_id="nl.rule.does.not.exist",
                rule_version="nl-2025.1",
                provision="Invented provision text",
            )
        ]
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    assert outcome.disposition is Disposition.REFUSED
    assert outcome.gate_results[1].outcome is GateOutcome.FAIL
    assert "does not resolve" in outcome.gate_results[1].reason


def test_version_mismatch_refuses(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    provision = rule_index(table_2025)["lh.bracket.1"]
    determination = make_determination(
        citations=[
            Citation(
                rule_id="lh.bracket.1",
                rule_version="nl-2026.1",
                provision=provision,
            )
        ]
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    assert outcome.disposition is Disposition.REFUSED
    assert outcome.gate_results[1].outcome is GateOutcome.FAIL
    assert "pinned" in outcome.gate_results[1].reason


def test_provision_text_must_match_exactly(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(
        citations=[
            Citation(
                rule_id="lh.bracket.1",
                rule_version="nl-2025.1",
                provision="A plausible but not retrieved provision",
            )
        ]
    )
    outcome = run_validate(case, analysis, [determination], table_2025)
    assert outcome.disposition is Disposition.REFUSED
    assert outcome.gate_results[1].outcome is GateOutcome.FAIL
    assert "exactly" in outcome.gate_results[1].reason


def test_uncited_determination_refuses(table_2025):
    case = build_case()
    analysis = interpretive_analysis()
    determination = make_determination(citations=[])
    outcome = run_validate(case, analysis, [determination], table_2025)
    assert outcome.disposition is Disposition.REFUSED
    assert outcome.gate_results[1].outcome is GateOutcome.FAIL
    assert "no citation" in outcome.gate_results[1].reason


def test_scenario_3_unresolvable_model_citation_at_gate_2(
    tmp_path: Path, table_2025
):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    bad_determination = make_determination(
        citations=[
            Citation(
                rule_id="nl.fabricated.provision",
                rule_version="nl-2025.1",
                provision="Text the model produced from memory, not retrieval.",
            )
        ],
        confidence=0.97,
    )
    provider = ScriptedProvider([interpretive_analysis(), bad_determination])
    pipeline = Pipeline(
        provider=provider, chain=chain, confidence_threshold=0.85
    )
    case_file = pipeline.run(build_case(), rule_table=table_2025)

    assert case_file.disposition is Disposition.REFUSED
    assert case_file.gate_results[1].outcome is GateOutcome.FAIL
    assert case_file.gate_results[2].outcome is GateOutcome.NOT_REACHED
    assert chain.verify_chain() is None


def test_scenario_6_version_mismatch_at_gate_2(tmp_path: Path, table_2026):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    provider = ScriptedProvider([wage_analysis()])
    pipeline = Pipeline(
        provider=provider, chain=chain, confidence_threshold=0.85
    )
    # Case is pinned to nl-2025.1 but the harness supplies the 2026 table.
    case = build_case(rule_version="nl-2025.1", period={"year": 2026})
    case_file = pipeline.run(case, rule_table=table_2026)

    assert case_file.disposition is Disposition.REFUSED
    assert case_file.gate_results[1].outcome is GateOutcome.FAIL
    assert "pinned" in case_file.gate_results[1].reason
    assert case_file.rule_versions_consulted == ["nl-2026.1"]
    assert chain.verify_chain() is None
