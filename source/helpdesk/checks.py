"""The four bill checks and the case status. Plain arithmetic, no model involved."""

from dataclasses import dataclass
from decimal import Decimal

from .models import Extraction

MATCH = "Match"
MISMATCH = "Doesn't match"
CANT_CHECK = "Can't check"
READY = "Ready"
NEEDS_REVIEW = "Needs review"

TOLERANCE = Decimal(1)
REVIEW_NOTE = "Please review: a value may be misread, or a line may be printed elsewhere on the bill."


@dataclass(frozen=True)
class CheckResult:
    name: str
    result: str
    detail: str


def _d(value: float) -> Decimal:
    return Decimal(str(value))


def _n(value: Decimal | float) -> str:
    text = f"{_d(value) if isinstance(value, float) else value:,.2f}"
    return text.removesuffix(".00")


def _compare(name: str, calculated: Decimal, working: str, printed: float, label: str) -> CheckResult:
    difference = calculated - _d(printed)
    detail = f"{working} = {_n(calculated)}; {label} is {_n(printed)}."
    if abs(difference) <= TOLERANCE:
        return CheckResult(name, MATCH, detail)
    return CheckResult(name, MISMATCH, f"{detail} Difference: {_n(abs(difference))}. {REVIEW_NOTE}")


def _missing(name: str, values: dict[str, float | None]) -> CheckResult | None:
    absent = [label for label, value in values.items() if value is None]
    if absent:
        return CheckResult(name, CANT_CHECK, f"Not available on the bill: {', '.join(absent)}.")
    return None


def _check_units(e: Extraction) -> CheckResult:
    b = e.bill
    missing = _missing(
        "Units",
        {
            "previous reading": b.previous_reading,
            "current reading": b.current_reading,
            "units consumed": b.units_consumed,
        },
    )
    if missing:
        return missing
    calculated = _d(b.current_reading) - _d(b.previous_reading)
    working = f"{_n(b.current_reading)} - {_n(b.previous_reading)}"
    factor = e.facts.multiplying_factor
    if factor is not None:
        calculated *= _d(factor)
        working = f"({working}) x MF {_n(factor)}"
    return _compare("Units", calculated, working, b.units_consumed, "units consumed")


def _check_lines(name: str, lines: list, total: float | None, label: str) -> CheckResult:
    if not lines:
        return CheckResult(name, CANT_CHECK, f"No breakdown of {name.lower()} is printed on the bill.")
    missing = _missing(name, {label: total})
    if missing:
        return missing
    if any(line.amount is None for line in lines):
        return CheckResult(name, CANT_CHECK, f"At least one line under {name.lower()} is unreadable.")
    amounts = [_d(line.amount) for line in lines]
    working = " + ".join(f"({_n(a)})" if a < 0 else _n(a) for a in amounts)
    return _compare(name, sum(amounts, Decimal(0)), working, total, label)


def _check_current_bill(e: Extraction) -> CheckResult:
    b = e.bill
    missing = _missing(
        "Current bill",
        {"total charges": b.total_charges, "total taxes": b.total_taxes, "current bill": b.current_bill},
    )
    if missing:
        return missing
    return _compare(
        "Current bill",
        _d(b.total_charges) + _d(b.total_taxes),
        f"{_n(b.total_charges)} + {_n(b.total_taxes)}",
        b.current_bill,
        "current bill",
    )


def run_checks(e: Extraction) -> list[CheckResult]:
    return [
        _check_units(e),
        _check_lines("Charges", e.bill.charges, e.bill.total_charges, "total charges"),
        _check_lines("Taxes", e.bill.taxes, e.bill.total_taxes, "total taxes"),
        _check_current_bill(e),
    ]


def case_status(e: Extraction) -> tuple[str, list[str]]:
    """The status and the reasons behind it."""
    reasons = [f"{c.name} check doesn't match" for c in run_checks(e) if c.result == MISMATCH]
    if e.bill.due_date is None:
        reasons.append("Due date is missing")
    if e.bill.payable_within_due_date is None:
        reasons.append("Amount payable by the due date is missing")
    return (NEEDS_REVIEW if reasons else READY), reasons
