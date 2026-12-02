"""Version-pinned rule-table loading.

The rule table is the only source of statutory parameters in the system. It is
loaded from versioned, human-readable YAML so that an examiner can diff it and
so that a case can record exactly which file it was decided against.

No model output is ever permitted to supply a parameter. The loader is the only
route into the engine's numeric inputs.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from app.schemas import RuleTable

logger = logging.getLogger(__name__)

# Token used by the repository owner when a statutory figure is not yet known.
# It is deliberately a literal that cannot be mistaken for a real parameter.
PLACEHOLDER_TOKEN = "FILL IN"

# backend/app/rules/loader.py -> parents[0]=rules, [1]=app, [2]=backend
_DEFAULT_RULES_DIR = Path(__file__).resolve().parents[2] / "rules_data"


class RuleTableError(Exception):
    """Base class for rule-table failures."""


class RuleTableNotFound(RuleTableError):
    pass


class RuleTableLoadError(RuleTableError):
    pass


class RuleVersionMismatch(RuleTableError):
    pass


class RuleTableHasPlaceholders(RuleTableError):
    pass


def rules_dir() -> Path:
    return _DEFAULT_RULES_DIR


def _iter_yaml_files(directory: Path) -> list[Path]:
    if not directory.exists():
        raise RuleTableNotFound(f"rules directory not found: {directory}")
    files = sorted(p for p in directory.rglob("*.yaml") if p.is_file())
    if not files:
        raise RuleTableNotFound(f"no YAML rule tables under {directory}")
    return files


def load_table_file(path: Path) -> RuleTable:
    """Parse one YAML file into the structural gate.

    Any unknown YAML key is rejected because ``RuleTable`` forbids extras. A
    typo in a rule file is therefore a load failure, not a silently ignored
    parameter.
    """

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RuleTableLoadError(f"could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise RuleTableLoadError(f"{path} does not contain a mapping")
    try:
        table = RuleTable.model_validate(raw)
    except Exception as exc:  # pydantic.ValidationError
        raise RuleTableLoadError(f"invalid rule table {path}: {exc}") from exc
    if table.version in (PLACEHOLDER_TOKEN, ""):
        raise RuleTableLoadError(f"{path} has no usable version")
    return table


def load_table(version: str, directory: Optional[Path] = None) -> RuleTable:
    """Load the exact table whose ``version`` equals ``version``.

    There is no fallback, no "closest year" and no default. A case pinned to a
    version that is not present is a hard failure.
    """

    base = directory or rules_dir()
    matches: list[RuleTable] = []
    for path in _iter_yaml_files(base):
        table = load_table_file(path)
        if table.version == version:
            matches.append(table)
    if not matches:
        raise RuleTableNotFound(f"no rule table with version {version!r} under {base}")
    if len(matches) > 1:
        raise RuleTableLoadError(
            f"version {version!r} is declared by {len(matches)} rule tables; "
            "versions must be unique"
        )
    return matches[0]


def load_all_tables(directory: Optional[Path] = None) -> list[RuleTable]:
    base = directory or rules_dir()
    return [load_table_file(path) for path in _iter_yaml_files(base)]


def assert_version(table: RuleTable, expected_version: str) -> None:
    """Pinned-version check.

    Gate 2 applies the same check to every citation; this helper exists so the
    pipeline can also assert the loaded table matches its pin before any
    arithmetic happens.
    """

    if table.version != expected_version:
        raise RuleVersionMismatch(
            f"loaded rule table version {table.version!r} does not match "
            f"pinned version {expected_version!r}"
        )


# ---------------------------------------------------------------------------
# Placeholder detection
# ---------------------------------------------------------------------------


def _is_placeholder_text(value: str) -> bool:
    return PLACEHOLDER_TOKEN in value


def table_placeholders(table: RuleTable) -> list[str]:
    """Return a list of unfilled parameters in ``table``.

    ``upper_bound: null`` is *not* reported for the final bracket, because an
    unbounded top bracket is a legitimate statutory shape. It is reported if a
    non-final bracket has no upper bound, which would make the table
    uncomputable. Every actual numeric parameter must be non-null.
    """

    problems: list[str] = []

    if not table.source or _is_placeholder_text(table.source):
        problems.append("source")
    if not table.source_url or _is_placeholder_text(table.source_url):
        problems.append("source_url")

    if not table.wage_tax.brackets:
        problems.append("wage_tax.brackets")

    last_index = len(table.wage_tax.brackets) - 1
    for index, bracket in enumerate(table.wage_tax.brackets):
        if bracket.rate is None:
            problems.append(f"wage_tax.brackets[{bracket.id}].rate")
        if _is_placeholder_text(bracket.provision):
            problems.append(f"wage_tax.brackets[{bracket.id}].provision")
        if bracket.upper_bound is None and index != last_index:
            problems.append(
                f"wage_tax.brackets[{bracket.id}].upper_bound "
                "(only the final bracket may be unbounded)"
            )

    credit = table.wage_tax.payroll_tax_credit
    if credit.amount is None:
        problems.append(f"wage_tax.payroll_tax_credit[{credit.id}].amount")
    if _is_placeholder_text(credit.provision):
        problems.append(f"wage_tax.payroll_tax_credit[{credit.id}].provision")

    if not table.employer_levies:
        problems.append("employer_levies")
    for levy in table.employer_levies:
        if levy.rate is None:
            problems.append(f"employer_levies[{levy.id}].rate")
        if _is_placeholder_text(levy.provision):
            problems.append(f"employer_levies[{levy.id}].provision")

    if not table.sector_pension_schemes:
        problems.append("sector_pension_schemes")
    for scheme in table.sector_pension_schemes:
        for field_name in ("franchise", "employee_share", "employer_share"):
            if getattr(scheme, field_name) is None:
                problems.append(
                    f"sector_pension_schemes[{scheme.code}].{field_name}"
                )
        if _is_placeholder_text(scheme.provision):
            problems.append(
                f"sector_pension_schemes[{scheme.code}].provision"
            )
        if _is_placeholder_text(scheme.name):
            problems.append(f"sector_pension_schemes[{scheme.code}].name")

    return problems


def has_placeholders(table: RuleTable) -> bool:
    return bool(table_placeholders(table))


def assert_ready_for_commit(table: RuleTable) -> None:
    """Refuse to record a COMMITTED determination against placeholders.

    A case may still be investigated and escalated while figures are pending,
    but it can never be marked committed. This is the runtime expression of the
    "no COMMITTED while placeholders remain" control.
    """

    problems = table_placeholders(table)
    if problems:
        raise RuleTableHasPlaceholders(
            f"rule table {table.version!r} still contains placeholders: "
            + ", ".join(problems)
        )


def startup_rule_table_report(directory: Optional[Path] = None) -> list[str]:
    """Load every table and return prominent warnings for unfinished data.

    Called at application startup. It never raises for placeholders: the
    repository ships with placeholders by design until the owner populates the
    published figures.
    """

    warnings: list[str] = []
    for table in load_all_tables(directory):
        problems = table_placeholders(table)
        if problems:
            warnings.append(
                f"RULE TABLE {table.version} ({table.jurisdiction}) IS NOT READY: "
                + ", ".join(problems)
            )
    return warnings


# ---------------------------------------------------------------------------
# Citation resolution
# ---------------------------------------------------------------------------


def rule_index(table: RuleTable) -> dict[str, str]:
    """Map every rule identifier in ``table`` to its exact provision text.

    Gate 2 resolves citations only through this index. A rule that is not in
    the index does not exist as far as the Validator is concerned, regardless of
    what a model might know about Dutch tax law.
    """

    index: dict[str, str] = {}
    for bracket in table.wage_tax.brackets:
        if bracket.id in index:
            raise RuleTableLoadError(f"duplicate rule id {bracket.id!r}")
        index[bracket.id] = bracket.provision
    credit = table.wage_tax.payroll_tax_credit
    if credit.id in index:
        raise RuleTableLoadError(f"duplicate rule id {credit.id!r}")
    index[credit.id] = credit.provision
    for levy in table.employer_levies:
        if levy.id in index:
            raise RuleTableLoadError(f"duplicate rule id {levy.id!r}")
        index[levy.id] = levy.provision
    for scheme in table.sector_pension_schemes:
        if scheme.code in index:
            raise RuleTableLoadError(f"duplicate rule id {scheme.code!r}")
        index[scheme.code] = scheme.provision
    return index


def resolve_rule(table: RuleTable, rule_id: str) -> Optional[str]:
    """Return the provision for ``rule_id`` in ``table``, or ``None``."""

    return rule_index(table).get(rule_id)


def table_covers_year(table: RuleTable, year: int) -> bool:
    start = table.effective_from
    end = table.effective_to
    candidate = date(year, 1, 1)
    return start <= candidate <= end
