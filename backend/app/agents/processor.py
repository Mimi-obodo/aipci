"""Processor: drafts determinations. It never commits anything.

Deterministic questions are answered by rules/engine.py; the model is not called
and the citation comes from the identifiers the computation returned.
Interpretive questions are answered by the model with the retrieved rule set in
context; the model must cite and Gate 2 rejects it if the citation does not
resolve.

No arithmetic on a monetary value occurs in this file. Values are passed to the
engine and formatted for display; they are never added, subtracted, multiplied
or divided here.
"""

from __future__ import annotations

from typing import Optional

from app.audit.chain import canonical_json
from app.audit.redact import redact_payload
from app.llm.base import LLMProvider
from app.rules.engine import (
    compute_employer_levies,
    compute_payroll_tax_credit,
    compute_pension_contribution,
    compute_wage_tax,
)
from app.rules.loader import rule_index
from app.schemas import (
    AnalyserOutput,
    CaseInput,
    Citation,
    DecomposedQuestion,
    Determination,
    ProcessorOutput,
    RuleTable,
    StatutoryRegime,
)

PROCESSOR_IDENTITY = (
    "You are a Dutch payroll specialist drafting determinations for review. "
    "You must cite the provision you relied on for every interpretive "
    "conclusion. You do not calculate; arithmetic is performed by the rules "
    "engine and supplied to you. If no retrieved provision supports a "
    "conclusion, say so rather than relying on your own knowledge."
)

_SENSITIVE_REGIMES = {
    StatutoryRegime.LOONHEFFING,
    StatutoryRegime.SECTOR_PENSION,
    StatutoryRegime.SOCIAL_INSURANCE,
}


class ProcessorError(Exception):
    pass


class Processor:
    def __init__(self, provider: LLMProvider, table: RuleTable):
        self._provider = provider
        self._table = table
        self._index = rule_index(table)

    # -- deterministic path -------------------------------------------------

    def _citation_for(self, rule_id: str) -> Citation:
        provision = self._index.get(rule_id)
        if provision is None:
            raise ProcessorError(
                f"engine returned rule id {rule_id!r} that is absent from "
                f"table {self._table.version!r}"
            )
        return Citation(
            rule_id=rule_id,
            rule_version=self._table.version,
            provision=provision,
        )

    def _flags(self, question: DecomposedQuestion) -> dict[str, bool]:
        regime_sensitive = question.regime in _SENSITIVE_REGIMES
        return {
            "affects_net_pay": question.affects_net_pay or regime_sensitive,
            "affects_statutory_filing": (
                question.affects_statutory_filing or regime_sensitive
            ),
            "affects_worker_classification": question.affects_worker_classification,
        }

    def _deterministic(
        self, case: CaseInput, question: DecomposedQuestion
    ) -> Determination:
        table = self._table
        period = case.period

        if question.computation == "wage_tax":
            taxable_pay = question.computation_input.get(
                "taxable_pay", case.gross_amount
            )
            result = compute_wage_tax(table, taxable_pay, period)
            label = "Wage tax"
        elif question.computation == "payroll_tax_credit":
            result = compute_payroll_tax_credit(table, period)
            label = "Payroll tax credit"
        elif question.computation == "employer_levies":
            gross_pay = question.computation_input.get(
                "gross_pay", case.gross_amount
            )
            result = compute_employer_levies(table, gross_pay, period)
            label = "Employer levies"
        elif question.computation == "pension_contribution":
            salary = question.computation_input.get(
                "pensionable_salary", case.gross_amount
            )
            if not question.scheme_code:
                raise ProcessorError(
                    "pension_contribution question has no scheme_code"
                )
            result = compute_pension_contribution(
                table, salary, question.scheme_code, period
            )
            label = "Pension contribution"
        else:
            raise ProcessorError(
                f"unknown deterministic computation {question.computation!r}"
            )

        if not result.used_rule_ids:
            raise ProcessorError(
                "deterministic computation returned no rule identifiers"
            )
        citations = [self._citation_for(rule_id) for rule_id in result.used_rule_ids]
        computed_values = dict(result.components)
        computed_values["value"] = result.value

        # Display only. No monetary arithmetic is performed on result.value.
        answer = (
            f"{label} computed by the rules engine as {result.value} "
            f"for period {period.year} using rule table {table.version}."
        )

        return Determination(
            question=question.question,
            answer=answer,
            citations=citations,
            computed_values=computed_values,
            confidence=1.0,
            **self._flags(question),
        )

    # -- interpretive path --------------------------------------------------

    def _interpretive(
        self, case: CaseInput, question: DecomposedQuestion
    ) -> Determination:
        retrieved_rules = [
            {
                "rule_id": rule_id,
                "version": self._table.version,
                "provision": provision,
            }
            for rule_id, provision in self._index.items()
        ]
        redacted_case = redact_payload(
            case.model_dump(mode="json"), case.metadata
        )
        user = canonical_json(
            {
                "instruction": (
                    "Draft one Determination for the question below using only "
                    "the retrieved rule set. Every interpretive conclusion must "
                    "carry at least one Citation whose rule_id exists in the "
                    "retrieved set, whose rule_version equals the table version, "
                    "and whose provision is the exact retrieved provision text. "
                    "An uncited conclusion will be rejected by Gate 2. Do not "
                    "perform arithmetic. Return one JSON object and nothing else."
                ),
                "case": redacted_case,
                "question": question.question,
                "regime": question.regime.value,
                "retrieved_rules": retrieved_rules,
                "response_schema": Determination.model_json_schema(),
            }
        )

        determination = self._provider.complete_structured(
            system=PROCESSOR_IDENTITY,
            user=user,
            response_model=Determination,
            temperature=0.0,
        )
        assert isinstance(determination, Determination)

        # Model arithmetic is not admitted into the record. Any computed_values
        # returned by the model are discarded; monetary values only enter through
        # rules/engine.py. The question text is restored from the analyser so the
        # answer cannot silently drift to a different question.
        flags = self._flags(question)
        merged = {
            "question": question.question,
            "computed_values": {},
            "affects_net_pay": flags["affects_net_pay"]
            or determination.affects_net_pay,
            "affects_statutory_filing": flags["affects_statutory_filing"]
            or determination.affects_statutory_filing,
            "affects_worker_classification": flags["affects_worker_classification"]
            or determination.affects_worker_classification,
        }
        return determination.model_copy(update=merged)

    # -- public -------------------------------------------------------------

    def process(self, case: CaseInput, analysis: AnalyserOutput) -> ProcessorOutput:
        determinations: list[Determination] = []
        for question in analysis.decomposed_questions:
            if question.is_deterministic:
                determinations.append(self._deterministic(case, question))
            else:
                determinations.append(self._interpretive(case, question))
        return ProcessorOutput(determinations=determinations)
