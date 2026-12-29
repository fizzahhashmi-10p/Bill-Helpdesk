"""Data read from a bill.

Level1Bill is exactly the JSON the challenge asks for. BillFacts holds the rest of
what is printed (usage history, late-payment amounts, ...), which customers ask about
but which never goes into level1.csv.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ISO_DATE = r"^\d{4}-\d{2}-\d{2}$"
ISO_MONTH = r"^\d{4}-\d{2}$"

ChargeType = Literal[
    "energy", "fixed", "fpa", "quarterly_adjustment", "surcharge", "meter_rent", "subsidy", "other"
]
TaxType = Literal["gst", "electricity_duty", "income_tax", "municipal_tax", "other_tax"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Charge(Strict):
    type: ChargeType
    amount: float | None


class Tax(Strict):
    type: TaxType
    amount: float | None


class Level1Bill(Strict):
    provider: Literal["KE", "LESCO", "IESCO"]
    tariff: str | None
    sanctioned_load_kw: float | None
    bill_month: str | None = Field(pattern=ISO_MONTH)
    reading_date: str | None = Field(pattern=ISO_DATE)
    issue_date: str | None = Field(pattern=ISO_DATE)
    due_date: str | None = Field(pattern=ISO_DATE)
    previous_reading: float | None
    current_reading: float | None
    units_consumed: float | None
    charges: list[Charge]
    total_charges: float | None
    taxes: list[Tax]
    total_taxes: float | None
    current_bill: float | None
    arrears: float | None
    payable_within_due_date: float | None
    payable_after_due_date: float | None

    @field_validator("charges", "taxes")
    @classmethod
    def skip_zero_lines(cls, lines):
        return [line for line in lines if line.amount != 0]


class BillRead(Strict):
    """What the model returns for Level 1, including whether this is a bill at all."""

    is_supported_bill: bool
    problem: str
    bill: Level1Bill


class HistoryMonth(Strict):
    month: str = Field(pattern=ISO_MONTH)
    units: float | None
    bill_amount: float | None
    payment: float | None


class PrintedLine(Strict):
    section: str
    label: str
    value: str


class BillFacts(Strict):
    multiplying_factor: float | None
    fuel_adjustment_month: str | None = Field(pattern=ISO_MONTH)
    history: list[HistoryMonth]
    late_payment: list[PrintedLine]
    charge_and_tax_lines: list[PrintedLine]
    other_lines: list[PrintedLine]
    unreadable: list[str]

    @field_validator("fuel_adjustment_month", mode="before")
    @classmethod
    def accept_printed_month(cls, value):
        """Models sometimes copy the month as printed: "Jul-26" is 2026-07."""
        try:
            return datetime.strptime(value, "%b-%y").strftime("%Y-%m")
        except (TypeError, ValueError):
            return value


class Extraction(Strict):
    """Everything known about one bill."""

    bill: Level1Bill
    facts: BillFacts


def plain_numbers(value):
    """Turn 19964.0 into 19964 so JSON shows amounts the way the bill does."""
    if isinstance(value, dict):
        return {k: plain_numbers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain_numbers(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value
