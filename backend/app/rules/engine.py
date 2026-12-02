"""Deterministic statutory computation.

Hard rule: nothing in this module may call a language model, touch the network
or perform I/O. Each function is a pure function of ``(rule_table, explicit
inputs)``. Monetary values are ``Decimal`` throughout; rounding happens exactly
once, at the end, using the rule declared by the table.

The functions return the identifiers of the rules they actually applied. The
citation chain therefore originates in the arithmetic rather than being
asserted by an agent afterwards.
"""

from __future__ import annotations

import decimal
from decimal import Decimal, InvalidOperation
from typing import Optional

from app.rules.loader import table_covers_year
from app.schemas import ComputationResult, Period, RuleTable

_ROUNDING_MODES = {
    "ROUND_HALF_UP": decimal.ROUND_HALF_UP,
    "ROUND_HALF_EVEN": decimal.ROUND_HALF_EVEN,
    "ROUND_DOWN": decimal.ROUND_DOWN,
}


class CalculationError(Exception):
    """Base class for deterministic calculation failures."""


class PlaceholderValueError(CalculationError):
    """A required statutory parameter is still a placeholder."""


class UnknownPensionScheme(CalculationError):
    pass


class PeriodOutOfRange(CalculationError):
    pass


def _quantize(value: Decimal, table: RuleTable) -> Decimal:
    mode = _ROUNDING_MODES.get(table.rounding.mode)
    if mode is None:
        raise CalculationError(
            f"unsupported rounding mode {table.rounding.mode!r} in "
            f"rule table {table.version!r}"
        )
    exponent = Decimal(1).scaleb(-table.rounding.places)
    try:
        return value.quantize(exponent, rounding=mode)
    except InvalidOperation as exc:  # pragma: no cover - defensive
        raise CalculationError(f"could not round {value}: {exc}") from exc


def _require(value: Optional[Decimal], description: str) -> Decimal:
    if value is None:
        raise PlaceholderValueError(
            f"required statutory parameter is unset: {description}"
        )
    return value


def _check_period(table: RuleTable, period: Period) -> None:
    if not table_covers_year(table, period.year):
        raise PeriodOutOfRange(
            f"rule table {table.version!r} is effective "
            f"{table.effective_from.isoformat()}..{table.effective_to.isoformat()} "
            f"and does not cover period year {period.year}"
        )


def compute_wage_tax(
    table: RuleTable, taxable_pay: Decimal, period: Period
) -> ComputationResult:
    """Progressive wage tax (loonheffing) over the table's brackets."""

    if taxable_pay < 0:
        raise CalculationError("taxable_pay must be non-negative")
    _check_period(table, period)

    tax = Decimal("0")
    used: list[str] = []
    lower = Decimal("0")

    for bracket in table.wage_tax.brackets:
        rate = _require(bracket.rate, f"wage_tax.brackets[{bracket.id}].rate")
        if bracket.upper_bound is None:
            portion = max(taxable_pay - lower, Decimal("0"))
            tax += portion * rate
            if portion > 0:
                used.append(bracket.id)
            break

        upper = bracket.upper_bound
        portion = max(min(taxable_pay, upper) - lower, Decimal("0"))
        tax += portion * rate
        if portion > 0:
            used.append(bracket.id)
        if taxable_pay <= upper:
            break
        lower = upper

    # A zero payment still belongs to the first bracket. Recording it keeps the
    # citation chain non-empty and makes the determination traceable.
    if not used and table.wage_tax.brackets:
        used.append(table.wage_tax.brackets[0].id)

    result = _quantize(tax, table)
    return ComputationResult(
        value=result,
        used_rule_ids=used,
        components={"wage_tax": result},
    )


def compute_payroll_tax_credit(table: RuleTable, period: Period) -> ComputationResult:
    """Annual payroll tax credit (heffingskorting)."""

    _check_period(table, period)
    credit = table.wage_tax.payroll_tax_credit
    amount = _require(credit.amount, f"payroll tax credit[{credit.id}].amount")
    result = _quantize(amount, table)
    return ComputationResult(
        value=result,
        used_rule_ids=[credit.id],
        components={"payroll_tax_credit": result},
    )


def compute_employer_levies(
    table: RuleTable, gross_pay: Decimal, period: Period
) -> ComputationResult:
    """Employer levies (e.g. ZVW) as a sum of gross * rate."""

    if gross_pay < 0:
        raise CalculationError("gross_pay must be non-negative")
    _check_period(table, period)

    total = Decimal("0")
    used: list[str] = []
    components: dict[str, Decimal] = {}
    for levy in table.employer_levies:
        rate = _require(levy.rate, f"employer_levies[{levy.id}].rate")
        component = _quantize(gross_pay * rate, table)
        components[levy.id] = component
        total += component
        used.append(levy.id)

    result = _quantize(total, table)
    return ComputationResult(
        value=result,
        used_rule_ids=used,
        components=components,
    )


def compute_pension_contribution(
    table: RuleTable,
    pensionable_salary: Decimal,
    scheme_code: str,
    period: Period,
) -> ComputationResult:
    """Employee + employer pension contribution for one sector scheme."""

    if pensionable_salary < 0:
        raise CalculationError("pensionable_salary must be non-negative")
    _check_period(table, period)

    scheme = next(
        (s for s in table.sector_pension_schemes if s.code == scheme_code), None
    )
    if scheme is None:
        raise UnknownPensionScheme(
            f"scheme {scheme_code!r} is not present in rule table "
            f"{table.version!r}"
        )

    franchise = _require(
        scheme.franchise, f"sector_pension_schemes[{scheme.code}].franchise"
    )
    employee_share = _require(
        scheme.employee_share,
        f"sector_pension_schemes[{scheme.code}].employee_share",
    )
    employer_share = _require(
        scheme.employer_share,
        f"sector_pension_schemes[{scheme.code}].employer_share",
    )

    pensionable = max(pensionable_salary - franchise, Decimal("0"))
    employee = _quantize(pensionable * employee_share, table)
    employer = _quantize(pensionable * employer_share, table)
    total = _quantize(employee + employer, table)

    return ComputationResult(
        value=total,
        used_rule_ids=[scheme.code],
        components={
            "employee_contribution": employee,
            "employer_contribution": employer,
            "pensionable_base": _quantize(pensionable, table),
        },
    )
