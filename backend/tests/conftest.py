"""Shared test support.

The specification requires faulty LLM output to be stubbed deterministically
and forbids those stubs from living in application code. All stubs therefore
live here, under tests/. The helper table below is a *synthetic* rule table:
it deliberately uses round numbers so the arithmetic in test_rules_engine.py
can be checked by hand. It is not, and must never be presented as, Dutch
statutory data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

import pytest
import yaml

from app.schemas import (
    AnalyserOutput,
    AnomalyType,
    CaseInput,
    Citation,
    ComputationResult,
    DecomposedQuestion,
    Determination,
    Period,
    RuleTable,
    StatutoryRegime,
    WorkerClassification,
)
from app.rules.loader import rule_index

SYNTHETIC_SOURCE = "SYNTHETIC TEST FIXTURE - NOT DUTCH STATUTORY DATA"
SYNTHETIC_URL = "https://example.invalid/synthetic-rule-table"


def build_table(
    *,
    version: str = "nl-2025.1",
    year: int = 2025,
    bracket1_rate: str = "0.30",
    bracket2_rate: str = "0.40",
    credit_amount: str = "3000",
    levy_rate: str = "0.05",
    franchise: str = "15000",
    employee_share: str = "0.05",
    employer_share: str = "0.10",
    rate_none: bool = False,
) -> RuleTable:
    return RuleTable.model_validate(
        {
            "version": version,
            "jurisdiction": "NL",
            "effective_from": date(year, 1, 1),
            "effective_to": date(year, 12, 31),
            "source": SYNTHETIC_SOURCE,
            "source_url": SYNTHETIC_URL,
            "rounding": {"mode": "ROUND_HALF_UP", "places": 2},
            "wage_tax": {
                "brackets": [
                    {
                        "id": "lh.bracket.1",
                        "upper_bound": Decimal("40000"),
                        "rate": None if rate_none else Decimal(bracket1_rate),
                        "provision": "Synthetic Art. 1 bracket one",
                    },
                    {
                        "id": "lh.bracket.2",
                        "upper_bound": None,
                        "rate": None if rate_none else Decimal(bracket2_rate),
                        "provision": "Synthetic Art. 2 bracket two",
                    },
                ],
                "payroll_tax_credit": {
                    "id": "lh.heffingskorting",
                    "amount": Decimal(credit_amount),
                    "provision": "Synthetic Art. 3 heffingskorting",
                },
            },
            "employer_levies": [
                {
                    "id": "lh.zvw",
                    "rate": Decimal(levy_rate),
                    "provision": "Synthetic Art. 4 ZVW",
                }
            ],
            "sector_pension_schemes": [
                {
                    "code": "SYN.PENSION",
                    "name": "Synthetic Pension Scheme",
                    "franchise": Decimal(franchise),
                    "employee_share": Decimal(employee_share),
                    "employer_share": Decimal(employer_share),
                    "provision": "Synthetic Art. 5 pension scheme",
                }
            ],
        }
    )


@pytest.fixture
def table_2025() -> RuleTable:
    return build_table()


@pytest.fixture
def table_2026() -> RuleTable:
    return build_table(
        version="nl-2026.1",
        year=2026,
        bracket1_rate="0.35",
        bracket2_rate="0.45",
        credit_amount="3200",
        levy_rate="0.06",
        franchise="16000",
        employee_share="0.06",
        employer_share="0.11",
    )


def write_synthetic_rules(directory: Path) -> Path:
    """Write populated, synthetic rule tables for API-level tests.

    These are test fixtures, not statutory data. They let the review route be
    exercised without depending on whether the repository owner has populated
    rules_data/ yet.
    """

    base = directory / "nl"
    base.mkdir(parents=True, exist_ok=True)
    for table in (
        build_table(),
        build_table(
            version="nl-2026.1",
            year=2026,
            bracket1_rate="0.35",
            bracket2_rate="0.45",
            credit_amount="3200",
            levy_rate="0.06",
            franchise="16000",
            employee_share="0.06",
            employer_share="0.11",
        ),
    ):
        payload = table.model_dump(mode="json")
        (base / f"{table.effective_from.year}.yaml").write_text(
            yaml.safe_dump(payload, sort_keys=False), encoding="utf-8"
        )
    return directory


def build_case(**overrides: Any) -> CaseInput:
    data: dict[str, Any] = {
        "anomaly_description": (
            "The worker reports net pay lower than the previous period."
        ),
        "worker_classification": WorkerClassification.EMPLOYEE,
        "jurisdiction": "NL",
        "period": {"year": 2025},
        "gross_amount": Decimal("50000"),
        "rule_version": "nl-2025.1",
        "metadata": {},
    }
    data.update(overrides)
    return CaseInput.model_validate(data)


def wage_analysis() -> AnalyserOutput:
    return AnalyserOutput(
        anomaly_type=AnomalyType.NET_PAY_VARIANCE,
        regimes_engaged=[StatutoryRegime.LOONHEFFING],
        decomposed_questions=[
            DecomposedQuestion(
                regime=StatutoryRegime.LOONHEFFING,
                question="What wage tax applies to the taxable pay?",
                is_deterministic=True,
                computation="wage_tax",
                affects_net_pay=True,
            ),
            DecomposedQuestion(
                regime=StatutoryRegime.LOONHEFFING,
                question="What payroll tax credit applies?",
                is_deterministic=True,
                computation="payroll_tax_credit",
                affects_net_pay=True,
            ),
        ],
    )


def interpretive_analysis(
    *, confidence_regime: StatutoryRegime = StatutoryRegime.SECTOR_PENSION
) -> AnalyserOutput:
    return AnalyserOutput(
        anomaly_type=AnomalyType.MISSING_PENSION_CONTRIBUTION,
        regimes_engaged=[confidence_regime],
        decomposed_questions=[
            DecomposedQuestion(
                regime=confidence_regime,
                question="Does the sector pension scheme apply to this worker?",
                is_deterministic=False,
                affects_net_pay=True,
                affects_statutory_filing=True,
            )
        ],
    )


def citation_for(table: RuleTable, rule_id: str) -> Citation:
    index = rule_index(table)
    return Citation(
        rule_id=rule_id,
        rule_version=table.version,
        provision=index[rule_id],
    )


def make_determination(
    *,
    question: str = "Does the scheme apply?",
    answer: str = "Yes, on the retrieved provision.",
    citations: Optional[list[Citation]] = None,
    confidence: float = 0.99,
    affects_net_pay: bool = False,
    affects_statutory_filing: bool = False,
    affects_worker_classification: bool = False,
) -> Determination:
    return Determination(
        question=question,
        answer=answer,
        citations=citations or [],
        computed_values={},
        confidence=confidence,
        affects_net_pay=affects_net_pay,
        affects_statutory_filing=affects_statutory_filing,
        affects_worker_classification=affects_worker_classification,
    )


class ScriptedProvider:
    """Deterministic LLMProvider used by tests.

    Each call consumes the next scripted response. A scripted item is either a
    Pydantic model instance (returned as is) or a string (fed through the
    response model's parser, which lets a test prove malformed JSON raises
    SchemaGateFailure). Once the script is exhausted the test is authoritative:
    raising makes an unexpected model call visible instead of hiding it.
    """

    def __init__(self, script: list[Any]):
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    def complete_structured(
        self,
        *,
        system: str,
        user: str,
        response_model: type,
        temperature: float,
    ):
        self.calls.append(
            {
                "system": system,
                "user": user,
                "response_model": response_model,
                "temperature": temperature,
            }
        )
        if not self.script:
            raise AssertionError("ScriptedProvider exhausted: unexpected model call")
        item = self.script.pop(0)
        if isinstance(item, str):
            from app.llm.base import parse_structured

            return parse_structured(item, response_model)
        if not isinstance(item, response_model):
            raise AssertionError(
                f"scripted item {type(item).__name__} is not {response_model.__name__}"
            )
        return item
