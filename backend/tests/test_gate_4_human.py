"""Gate 4: the human gate is unconditional and has no bypass.

Even a clean case where Gates 1, 2 and 3 all pass must stop for a human when it
affects net pay, a statutory filing or worker classification. The validator
never emits COMMITTED; only POST /cases/{id}/review can.
"""

from pathlib import Path

from fastapi.testclient import TestClient

from app.agents.validator import GATE_4_AUTHORITY, validate
from app.audit.chain import AuditChain
from app.config import load_settings
from app.main import create_app
from app.pipeline import Pipeline
from app.schemas import (
    AnalyserOutput,
    AnomalyType,
    Citation,
    Disposition,
    GateOutcome,
    ProcessorOutput,
    StatutoryRegime,
    WorkerClassification,
    DecomposedQuestion,
)
from conftest import (
    ScriptedProvider,
    build_case,
    citation_for,
    interpretive_analysis,
    make_determination,
    wage_analysis,
    write_synthetic_rules,
)


def test_scenario_1_clean_case_still_awaits_human(tmp_path: Path, table_2025):
    chain = AuditChain(tmp_path / "audit.db")
    chain.initialize()
    provider = ScriptedProvider([wage_analysis()])
    pipeline = Pipeline(
        provider=provider,
        chain=chain,
        # Deliberately hostile: threshold zero, the lowest configuration allows.
        confidence_threshold=0.0,
    )
    case_file = pipeline.run(build_case(), rule_table=table_2025)

    assert [gate.outcome for gate in case_file.gate_results] == [
        GateOutcome.PASS,
        GateOutcome.PASS,
        GateOutcome.PASS,
        GateOutcome.FAIL,
    ]
    assert case_file.gate_results[3].gate == GATE_4_AUTHORITY
    assert case_file.disposition is Disposition.AWAITING_HUMAN_REVIEW
    assert chain.verify_chain() is None


def test_regime_forces_gate_4_even_if_flags_are_false(table_2025):
    case = build_case()
    analysis = AnalyserOutput(
        anomaly_type=AnomalyType.NET_PAY_VARIANCE,
        regimes_engaged=[StatutoryRegime.LOONHEFFING],
        decomposed_questions=[
            DecomposedQuestion(
                regime=StatutoryRegime.LOONHEFFING,
                question="Is the treatment correct?",
                is_deterministic=False,
            )
        ],
    )
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=1.0,
        affects_net_pay=False,
        affects_statutory_filing=False,
        affects_worker_classification=False,
    )
    outcome = validate(
        case=case,
        analysis=analysis,
        processor_output=ProcessorOutput(determinations=[determination]),
        table=table_2025,
        threshold=0.85,
    )
    assert outcome.gate_results[3].outcome is GateOutcome.FAIL
    assert outcome.disposition is Disposition.AWAITING_HUMAN_REVIEW


def test_validator_never_commits_even_without_sensitive_effects(table_2025):
    case = build_case(worker_classification=WorkerClassification.CONTRACTOR)
    analysis = AnalyserOutput(
        anomaly_type=AnomalyType.UNCLASSIFIED,
        regimes_engaged=[StatutoryRegime.GDPR],
        decomposed_questions=[
            DecomposedQuestion(
                regime=StatutoryRegime.GDPR,
                question="Is the record-keeping lawful?",
                is_deterministic=False,
            )
        ],
    )
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=1.0,
        affects_net_pay=False,
        affects_statutory_filing=False,
        affects_worker_classification=False,
    )
    outcome = validate(
        case=case,
        analysis=analysis,
        processor_output=ProcessorOutput(determinations=[determination]),
        table=table_2025,
        threshold=0.85,
    )
    assert outcome.gate_results[3].outcome is GateOutcome.PASS
    # Conservative strengthening: even a non-sensitive case is not auto-committed.
    assert outcome.disposition is Disposition.AWAITING_HUMAN_REVIEW
    assert outcome.disposition is not Disposition.COMMITTED


def test_employee_classification_alone_forces_human(table_2025):
    case = build_case(worker_classification=WorkerClassification.EMPLOYEE)
    analysis = AnalyserOutput(
        anomaly_type=AnomalyType.UNCLASSIFIED,
        regimes_engaged=[StatutoryRegime.GDPR],
        decomposed_questions=[
            DecomposedQuestion(
                regime=StatutoryRegime.GDPR,
                question="Is the record-keeping lawful?",
                is_deterministic=False,
            )
        ],
    )
    determination = make_determination(
        citations=[citation_for(table_2025, "lh.bracket.1")],
        confidence=1.0,
    )
    outcome = validate(
        case=case,
        analysis=analysis,
        processor_output=ProcessorOutput(determinations=[determination]),
        table=table_2025,
        threshold=0.0,
    )
    assert outcome.gate_results[3].outcome is GateOutcome.FAIL
    assert outcome.disposition is Disposition.AWAITING_HUMAN_REVIEW

def _api_app(tmp_path: Path, provider, rules_directory):
    chain = AuditChain(tmp_path / "audit.db")
    settings = load_settings(
        {
            "DATABASE_PATH": str(tmp_path / "aipci.db"),
            "CONFIDENCE_THRESHOLD": "0.85",
            "RULE_VERSION": "nl-2025.1",
        }
    )
    return create_app(
        provider=provider,
        chain=chain,
        settings=settings,
        rules_directory=rules_directory,
    )


def test_committed_only_through_review_route(tmp_path: Path):
    rules_directory = write_synthetic_rules(tmp_path / "rules")
    provider = ScriptedProvider([wage_analysis()])
    app = _api_app(tmp_path, provider, rules_directory)

    with TestClient(app) as client:
        response = client.post(
            "/cases", json=build_case().model_dump(mode="json")
        )
        assert response.status_code == 200
        body = response.json()
        case_id = body["case_id"]
        assert body["disposition"] == "AWAITING_HUMAN_REVIEW"

        # No review: the case cannot become COMMITTED.
        fetched = client.get(f"/cases/{case_id}")
        assert fetched.status_code == 200
        assert fetched.json()["disposition"] == "AWAITING_HUMAN_REVIEW"

        reviewed = client.post(
            f"/cases/{case_id}/review",
            json={
                "reviewer_id": "reviewer-1",
                "decision": "APPROVE",
                "rationale": "Checked against the retrieved provision.",
            },
        )
        assert reviewed.status_code == 200
        assert reviewed.json()["disposition"] == "COMMITTED"

        verify = client.get("/audit/verify").json()
        assert verify["intact"] is True
        assert verify["entries"] == 2


def test_refused_case_cannot_be_reviewed(tmp_path: Path):
    rules_directory = write_synthetic_rules(tmp_path / "rules")
    provider = ScriptedProvider(["{ malformed"])
    app = _api_app(tmp_path, provider, rules_directory)

    with TestClient(app) as client:
        response = client.post(
            "/cases", json=build_case().model_dump(mode="json")
        )
        assert response.json()["disposition"] == "REFUSED"
        case_id = response.json()["case_id"]
        reviewed = client.post(
            f"/cases/{case_id}/review",
            json={
                "reviewer_id": "reviewer-1",
                "decision": "APPROVE",
                "rationale": "Attempt to bypass",
            },
        )
        assert reviewed.status_code == 409


def test_placeholder_rule_table_blocks_commit(tmp_path: Path):
    # Uses the shipped, deliberately unpopulated rules_data/ tables.
    provider = ScriptedProvider(
        [
            interpretive_analysis(),
            make_determination(
                citations=[
                    Citation(
                        rule_id="lh.bracket.1",
                        rule_version="nl-2025.1",
                        provision="FILL IN",
                    )
                ],
                confidence=0.99,
            ),
        ]
    )
    chain = AuditChain(tmp_path / "audit.db")
    settings = load_settings(
        {
            "DATABASE_PATH": str(tmp_path / "aipci.db"),
            "CONFIDENCE_THRESHOLD": "0.85",
            "RULE_VERSION": "nl-2025.1",
        }
    )
    app = create_app(provider=provider, chain=chain, settings=settings)
    with TestClient(app) as client:
        response = client.post(
            "/cases", json=build_case().model_dump(mode="json")
        )
        assert response.json()["disposition"] == "AWAITING_HUMAN_REVIEW"
        case_id = response.json()["case_id"]
        reviewed = client.post(
            f"/cases/{case_id}/review",
            json={
                "reviewer_id": "reviewer-1",
                "decision": "APPROVE",
                "rationale": "Attempt to commit against placeholders",
            },
        )
        assert reviewed.status_code == 409
        assert "placeholder" in reviewed.json()["detail"].lower()
