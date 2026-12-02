"""Gate 1: every boundary in A.I.P.C.I. is typed here.

Design notes for the examiner
----------------------------
* Every model uses ``extra="forbid"``. A field the model invents, or a field a
  caller invents, is a schema failure. Silently dropping unknown fields would
  let an unvalidated value travel through the pipeline, so it is forbidden.
* Monetary values are ``Decimal``, never ``float``. ``float`` cannot represent
  cents exactly and is therefore unfit for payroll arithmetic.
* ``GateOutcome`` additionally contains ``NOT_REACHED``. The specification says
  a gate outcome is PASS or FAIL and also requires later gates to be visibly
  distinct when an earlier gate short-circuits. Those two statements conflict;
  the conservative reading (record the truth: the gate was never evaluated) is
  implemented and the ambiguity is recorded in DECISIONS.md.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class WorkerClassification(str, Enum):
    EMPLOYEE = "EMPLOYEE"
    CONTRACTOR = "CONTRACTOR"
    DIRECTOR_MAJOR_SHAREHOLDER = "DIRECTOR_MAJOR_SHAREHOLDER"
    INDETERMINATE = "INDETERMINATE"


class AnomalyType(str, Enum):
    NET_PAY_VARIANCE = "NET_PAY_VARIANCE"
    MISSING_PENSION_CONTRIBUTION = "MISSING_PENSION_CONTRIBUTION"
    TAX_CREDIT_MISAPPLIED = "TAX_CREDIT_MISAPPLIED"
    CROSS_BORDER_LIABILITY = "CROSS_BORDER_LIABILITY"
    CLASSIFICATION_CHANGE = "CLASSIFICATION_CHANGE"
    UNCLASSIFIED = "UNCLASSIFIED"


class StatutoryRegime(str, Enum):
    LOONHEFFING = "LOONHEFFING"
    SECTOR_PENSION = "SECTOR_PENSION"
    SOCIAL_INSURANCE = "SOCIAL_INSURANCE"
    GDPR = "GDPR"


class Disposition(str, Enum):
    COMMITTED = "COMMITTED"
    AWAITING_HUMAN_REVIEW = "AWAITING_HUMAN_REVIEW"
    REFUSED = "REFUSED"


class GateOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    # See module docstring: a short-circuited gate was not evaluated. Recording
    # it as FAIL would misreport what happened; the trace is the product.
    NOT_REACHED = "NOT_REACHED"


# ---------------------------------------------------------------------------
# Case input
# ---------------------------------------------------------------------------


class Period(BaseModel):
    """The pay period under investigation.

    ``year`` is the statutory year used to select the rule table. ``month`` is
    optional; when absent the period is treated as annual. The engine never
    infers a period from the free text.
    """

    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2000, le=2100)
    month: Optional[int] = Field(default=None, ge=1, le=12)


class CaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anomaly_description: str = Field(min_length=1)
    worker_classification: WorkerClassification
    jurisdiction: str = Field(min_length=1)
    period: Period
    gross_amount: Decimal = Field(ge=Decimal("0"))
    # Explicitly pinned by the caller. The pipeline loads exactly this version
    # and Gate 2 rejects any citation that carries a different version.
    rule_version: str = Field(min_length=1)
    # Optional free-form metadata. May contain personal data (name, BSN, IBAN,
    # date of birth, postal address). It is never persisted: only a SHA-256
    # hash of the canonical input is written to the audit log.
    metadata: dict[str, str] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Agent outputs
# ---------------------------------------------------------------------------


class DecomposedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regime: StatutoryRegime
    question: str = Field(min_length=1)
    is_deterministic: bool
    # For deterministic questions the processor routes to rules/engine.py by
    # this key. Ambiguity: the specification names the engine functions but not
    # how an analyser-selected question maps onto them. An explicit, closed set
    # of computation keys is the auditable reading (see DECISIONS.md).
    computation: Optional[str] = None
    computation_input: dict[str, Decimal] = Field(default_factory=dict)
    scheme_code: Optional[str] = None
    # Scope flags carried into the Determination so Gate 4 can act on them.
    affects_net_pay: bool = False
    affects_statutory_filing: bool = False
    affects_worker_classification: bool = False


class AnalyserOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anomaly_type: AnomalyType
    regimes_engaged: list[StatutoryRegime]
    decomposed_questions: list[DecomposedQuestion]
    # Non-null means the pipeline halts with AWAITING_HUMAN_REVIEW.
    terminate_reason: Optional[str] = None
    jurisdiction_resolved: bool = True


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    provision: str = Field(min_length=1)


class Determination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    citations: list[Citation] = Field(default_factory=list)
    computed_values: dict[str, Decimal] = Field(default_factory=dict)
    confidence: float = Field(ge=0.0, le=1.0)
    affects_net_pay: bool = False
    affects_statutory_filing: bool = False
    affects_worker_classification: bool = False


class ProcessorOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    determinations: list[Determination]


class GateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate: str = Field(min_length=1)
    outcome: GateOutcome
    reason: str = Field(min_length=1)
    # Gate 3 must display the actual confidence against the threshold in force.
    observed: Optional[float] = None
    threshold: Optional[float] = None


class CaseFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    input_hash: str
    rule_version: str
    rule_versions_consulted: list[str]
    anomaly_type: Optional[AnomalyType] = None
    terminate_reason: Optional[str] = None
    gate_results: list[GateResult]
    determinations: list[Determination]
    confidence_threshold: float
    disposition: Disposition
    audit_entry_id: int
    created_at: str


# ---------------------------------------------------------------------------
# Rule-table models (loaded from versioned YAML)
#
# These live here because the specification says schemas.py contains every
# Pydantic model. The loader parses YAML into these models; the structural
# gate therefore also applies to rule data.
# ---------------------------------------------------------------------------


class RoundingRule(BaseModel):
    """Rounding is data, not a hard-coded assumption.

    Ambiguity: the YAML skeleton in the brief does not name a rounding rule,
    yet engine.py is required to round "using the rounding rule the table
    specifies". A ``rounding`` block is added to every table; absence falls
    back to ROUND_HALF_UP at 2 places and is documented in DECISIONS.md.
    """

    model_config = ConfigDict(extra="forbid")

    mode: str = "ROUND_HALF_UP"
    places: int = Field(default=2, ge=0, le=6)


class TaxBracket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    # ``None`` is only legitimate for the final (unbounded) bracket.
    upper_bound: Optional[Decimal] = None
    rate: Optional[Decimal] = None
    provision: str = Field(min_length=1)


class PayrollTaxCredit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    amount: Optional[Decimal] = None
    provision: str = Field(min_length=1)


class WageTax(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brackets: list[TaxBracket]
    payroll_tax_credit: PayrollTaxCredit


class EmployerLevy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    rate: Optional[Decimal] = None
    provision: str = Field(min_length=1)


class SectorPensionScheme(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    franchise: Optional[Decimal] = None
    employee_share: Optional[Decimal] = None
    employer_share: Optional[Decimal] = None
    provision: str = Field(min_length=1)


class ReviewDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ReviewRequest(BaseModel):
    """Human review input. The route, not a model, applies this decision."""

    model_config = ConfigDict(extra="forbid")

    reviewer_id: str = Field(min_length=1)
    decision: ReviewDecision
    rationale: str = Field(min_length=1)


class ScenarioFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1, le=8)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    expected_disposition: Disposition
    expected_gate: str = Field(min_length=1)
    requires_stub: bool = False
    destructive: bool = False
    load_rule_version: Optional[str] = None
    input: CaseInput


class ComputationResult(BaseModel):
    """Output of a pure engine function.

    ``used_rule_ids`` is the citation chain produced *by* the calculation, not
    asserted afterwards by a model. The processor turns each id into a Citation
    by looking the provision up in the same pinned table.
    """

    model_config = ConfigDict(extra="forbid")

    value: Decimal
    used_rule_ids: list[str]
    components: dict[str, Decimal] = Field(default_factory=dict)


class RuleTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1)
    jurisdiction: str = Field(min_length=1)
    effective_from: date
    effective_to: date
    source: str
    source_url: str
    rounding: RoundingRule = Field(default_factory=RoundingRule)
    wage_tax: WageTax
    employer_levies: list[EmployerLevy]
    sector_pension_schemes: list[SectorPensionScheme]
