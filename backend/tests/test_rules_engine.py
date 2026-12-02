"""Control: the language model never performs arithmetic.

These tests exercise the pure engine directly. No provider, no network and no
model is involved anywhere in this module. The expected values are computed by
hand from the synthetic fixture table in conftest.py.
"""

from decimal import Decimal

import pytest

from app.rules.engine import (
    CalculationError,
    PeriodOutOfRange,
    PlaceholderValueError,
    UnknownPensionScheme,
    compute_employer_levies,
    compute_payroll_tax_credit,
    compute_pension_contribution,
    compute_wage_tax,
)
from app.schemas import Period
from conftest import build_table

PERIOD_2025 = Period(year=2025)
PERIOD_2026 = Period(year=2026)


def test_progressive_wage_tax_two_brackets(table_2025):
    # 40,000 * 0.30 + 10,000 * 0.40 = 12,000 + 4,000 = 16,000
    result = compute_wage_tax(table_2025, Decimal("50000"), PERIOD_2025)
    assert result.value == Decimal("16000.00")
    assert result.used_rule_ids == ["lh.bracket.1", "lh.bracket.2"]


def test_wage_tax_inside_first_bracket(table_2025):
    result = compute_wage_tax(table_2025, Decimal("10000"), PERIOD_2025)
    assert result.value == Decimal("3000.00")
    assert result.used_rule_ids == ["lh.bracket.1"]


def test_wage_tax_zero_payment_still_cites_first_bracket(table_2025):
    result = compute_wage_tax(table_2025, Decimal("0"), PERIOD_2025)
    assert result.value == Decimal("0.00")
    assert result.used_rule_ids == ["lh.bracket.1"]


def test_wage_tax_rounds_only_at_the_end_with_table_rule(table_2025):
    # 33,333.33 * 0.30 = 9,999.999 -> 10,000.00 under ROUND_HALF_UP/2.
    result = compute_wage_tax(table_2025, Decimal("33333.33"), PERIOD_2025)
    assert result.value == Decimal("10000.00")
    assert isinstance(result.value, Decimal)


def test_values_are_decimal_not_float(table_2025):
    result = compute_wage_tax(table_2025, Decimal("12345.67"), PERIOD_2025)
    assert isinstance(result.value, Decimal)
    assert not isinstance(result.value, float)


def test_payroll_tax_credit(table_2025):
    result = compute_payroll_tax_credit(table_2025, PERIOD_2025)
    assert result.value == Decimal("3000.00")
    assert result.used_rule_ids == ["lh.heffingskorting"]


def test_employer_levies(table_2025):
    result = compute_employer_levies(table_2025, Decimal("50000"), PERIOD_2025)
    assert result.value == Decimal("2500.00")
    assert result.components["lh.zvw"] == Decimal("2500.00")
    assert result.used_rule_ids == ["lh.zvw"]


def test_pension_contribution(table_2025):
    # pensionable = 60,000 - 15,000 = 45,000
    # employee = 2,250 ; employer = 4,500 ; total = 6,750
    result = compute_pension_contribution(
        table_2025, Decimal("60000"), "SYN.PENSION", PERIOD_2025
    )
    assert result.value == Decimal("6750.00")
    assert result.components["employee_contribution"] == Decimal("2250.00")
    assert result.components["employer_contribution"] == Decimal("4500.00")
    assert result.used_rule_ids == ["SYN.PENSION"]


def test_pension_below_franchise_contributes_nothing(table_2025):
    result = compute_pension_contribution(
        table_2025, Decimal("10000"), "SYN.PENSION", PERIOD_2025
    )
    assert result.value == Decimal("0.00")
    assert result.components["pensionable_base"] == Decimal("0.00")


def test_unknown_pension_scheme_is_rejected(table_2025):
    with pytest.raises(UnknownPensionScheme):
        compute_pension_contribution(
            table_2025, Decimal("60000"), "DOES.NOT.EXIST", PERIOD_2025
        )


def test_two_rule_versions_produce_different_results(table_2025, table_2026):
    """The determinism control: the table, not the model, decides the answer."""

    five = compute_wage_tax(table_2025, Decimal("50000"), PERIOD_2025)
    six = compute_wage_tax(table_2026, Decimal("50000"), PERIOD_2026)
    # 2025: 12,000 + 4,000 = 16,000
    # 2026: 40,000*0.35 + 10,000*0.45 = 14,000 + 4,500 = 18,500
    assert five.value == Decimal("16000.00")
    assert six.value == Decimal("18500.00")
    assert five.value != six.value


def test_same_input_same_result(table_2025):
    first = compute_wage_tax(table_2025, Decimal("51234.56"), PERIOD_2025)
    second = compute_wage_tax(table_2025, Decimal("51234.56"), PERIOD_2025)
    assert first.model_dump() == second.model_dump()


def test_period_outside_table_is_rejected(table_2025):
    with pytest.raises(PeriodOutOfRange):
        compute_wage_tax(table_2025, Decimal("50000"), PERIOD_2026)


def test_placeholder_rate_is_rejected_not_treated_as_zero():
    table = build_table(rate_none=True)
    with pytest.raises(PlaceholderValueError):
        compute_wage_tax(table, Decimal("50000"), PERIOD_2025)


def test_negative_pay_is_rejected(table_2025):
    with pytest.raises(CalculationError):
        compute_wage_tax(table_2025, Decimal("-1"), PERIOD_2025)
