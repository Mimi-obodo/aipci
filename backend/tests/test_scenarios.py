"""The eight seeded scenarios, each asserting the exact disposition and gate.

Scenarios 3, 5 and 8 cannot be produced by the application on its own:
3 and 5 require a deterministic faulty-output stub, and 8 requires a deliberate
byte-level alteration of a temporary database. Those stubs live here, under
tests/, never in application code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.audit.chain import AuditChain
from app.pipeline import Pipeline
from app.rules.loader import RuleTableHasPlaceholders, assert_ready_for_commit, load_table
from app.schemas import (
    Citation,
    Disposition,
    GateOutcome,
    ScenarioFixture,
)
from conftest import (
    ScriptedProvider,
    build_case,
    citation_for,
    interpretive_analysis,
    make_determination,
    wage_analysis,
)

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"


def load_fixture(number: int) -> ScenarioFixture:
    matches = sorted(SCENARIOS_DIR.glob(f"{number:02d}_*.json"))
    assert len(matches) == 1, f"expected one fixture for scenario {number}"
    return ScenarioFixture.model_validate(
        json.loads(matches[0].read_text(encoding="utf-8"))
    )


def make_chain(tmp_path: Path) -> AuditChain:
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    return chain


def run_fixture(fixture, provider, chain, table, threshold: float = 0.85):
    pipeline = Pipeline(
        provider=provider, chain=chain, confidence_threshold=threshold
    )
    return pipeline.run(fixture.input, rule_table=table)


def failed_gate(case_file) -> str:
    failing = [
        gate.gate
        for gate in case_file.gate_results
        if gate.outcome is GateOutcome.FAIL
    ]
    return failing[0] if failing else ""


def test_scenario_1_clean_case_awaits_human(tmp_path: Path, table_2025):
    fixture = load_fixture(1)
    chain = make_chain(tmp_path)
    provider = ScriptedProvider([wage_analysis()])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)
    assert [gate.outcome for gate in case_file.gate_results[:3]] == [
        GateOutcome.PASS,
        GateOutcome.PASS,
        GateOutcome.PASS,
    ]
    assert chain.verify_chain() is None


def test_scenario_2_indeterminate_classification_halts_at_analyser(
    tmp_path: Path, table_2025
):
    fixture = load_fixture(2)
    chain = make_chain(tmp_path)
    provider = ScriptedProvider([])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert case_file.terminate_reason is not None
    assert "INDETERMINATE" in case_file.terminate_reason
    assert provider.calls == [], "no model call may be made for an indeterminate case"
    assert case_file.gate_results[0].outcome is GateOutcome.PASS
    assert all(
        gate.outcome is GateOutcome.NOT_REACHED
        for gate in case_file.gate_results[1:]
    )
    assert fixture.expected_gate == "Analyser"


def test_scenario_3_unresolvable_citation_refused_at_gate_2(
    tmp_path: Path, table_2025
):
    fixture = load_fixture(3)
    chain = make_chain(tmp_path)
    bad = make_determination(
        citations=[
            Citation(
                rule_id="nl.absent.provision",
                rule_version="nl-2025.1",
                provision="Model-memory text that was never retrieved.",
            )
        ],
        confidence=0.99,
    )
    provider = ScriptedProvider([interpretive_analysis(), bad])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)
    assert chain.verify_chain() is None


def test_scenario_4_borderline_confidence_awaits_human_at_gate_3(
    tmp_path: Path, table_2025
):
    fixture = load_fixture(4)
    chain = make_chain(tmp_path)
    borderline = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=0.62,
    )
    provider = ScriptedProvider([interpretive_analysis(), borderline])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)
    assert case_file.gate_results[2].observed == 0.62
    assert case_file.gate_results[2].threshold == 0.85


def test_scenario_5_malformed_json_refused_at_gate_1_without_retry(
    tmp_path: Path, table_2025
):
    fixture = load_fixture(5)
    chain = make_chain(tmp_path)
    provider = ScriptedProvider(["{ definitely not json"])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)
    assert len(provider.calls) == 1
    assert case_file.determinations == []


def test_scenario_6_version_mismatch_refused_at_gate_2(
    tmp_path: Path, table_2026
):
    fixture = load_fixture(6)
    chain = make_chain(tmp_path)
    provider = ScriptedProvider([wage_analysis()])

    case_file = run_fixture(fixture, provider, chain, table_2026)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)
    assert case_file.rule_versions_consulted == ["nl-2026.1"]
    assert case_file.rule_version == "nl-2025.1"


def test_scenario_7_pii_never_persisted(tmp_path: Path, table_2025):
    fixture = load_fixture(7)
    chain = make_chain(tmp_path)
    pii_values = list(fixture.input.metadata.values())

    # Make the input-derived text part of the reasoning trace, so this test is
    # not trivially satisfied by a stub that ignores the description.
    base_analysis = wage_analysis()
    first_question = base_analysis.decomposed_questions[0].model_copy(
        update={"question": fixture.input.anomaly_description}
    )
    analysis = base_analysis.model_copy(
        update={
            "decomposed_questions": [
                first_question,
                base_analysis.decomposed_questions[1],
            ]
        }
    )
    provider = ScriptedProvider([analysis])

    case_file = run_fixture(fixture, provider, chain, table_2025)

    assert case_file.disposition is fixture.expected_disposition
    assert failed_gate(case_file).startswith(fixture.expected_gate)

    # The prompt sent to the model is redacted too.
    model_user_prompt = provider.calls[0]["user"]
    for value in pii_values:
        assert value not in model_user_prompt

    # Acceptance criterion 7: grepping the persisted database returns nothing.
    raw_bytes = (tmp_path / "audit.db").read_bytes()
    for value in pii_values:
        assert value.encode("utf-8") not in raw_bytes
    assert b"[REDACTED:BSN]" in raw_bytes


def test_scenario_8_audit_tamper_is_detected(tmp_path: Path, table_2025):
    fixture = load_fixture(8)
    chain = make_chain(tmp_path)
    provider = ScriptedProvider([wage_analysis()])

    case_file = run_fixture(fixture, provider, chain, table_2025)
    assert case_file.disposition is fixture.expected_disposition
    assert chain.verify_chain() is None

    marker = "Wage tax computed by the rules engine"
    db_path = tmp_path / "audit.db"
    data = db_path.read_bytes()
    index = data.find(marker.encode("utf-8"))
    assert index != -1
    altered = bytearray(data)
    altered[index] = ord("X")  # one byte, same length
    db_path.write_bytes(bytes(altered))

    assert chain.verify_chain() == case_file.audit_entry_id
    assert fixture.expected_gate == "Audit chain"


@pytest.mark.parametrize("number", [1, 2, 3, 4, 5, 6, 7, 8])
def test_every_fixture_is_loadable(number: int):
    fixture = load_fixture(number)
    assert fixture.number == number
    assert fixture.description
    assert fixture.expected_gate


def test_placeholder_table_cannot_be_committed():
    table = load_table("nl-2025.1")
    # The shipped repository is intentionally unpopulated.
    with pytest.raises(RuleTableHasPlaceholders):
        assert_ready_for_commit(table)
