"""Checks, calculator, grounding and images."""

import io

import pytest

from conftest import make_png
from PIL import Image

from helpdesk import charts
from helpdesk.calculator import CalculationError, calculate
from helpdesk.checks import CANT_CHECK, MATCH, MISMATCH, NEEDS_REVIEW, READY, case_status, run_checks
from helpdesk.errors import BillImageError
from helpdesk.grounding import redact, untraced_numbers, without_urdu_labels
from helpdesk.images import MAX_EDGE, image_parts, open_bill
from helpdesk.models import BillFacts


def results(e):
    return {c.name: c.result for c in run_checks(e)}


def test_agreeing_bill_is_ready(extraction):
    assert set(results(extraction).values()) == {MATCH}
    assert case_status(extraction) == (READY, [])


def test_one_rupee_difference_matches_but_more_does_not(extraction):
    extraction.bill.total_taxes = 501
    assert results(extraction)["Taxes"] == MATCH
    extraction.bill.total_taxes = 501.01
    assert results(extraction)["Taxes"] == MISMATCH
    assert case_status(extraction)[0] == NEEDS_REVIEW


def test_multiplying_factor_is_applied(extraction):
    extraction.bill.units_consumed = 6000
    assert results(extraction)["Units"] == MISMATCH
    extraction.facts.multiplying_factor = 40
    assert results(extraction)["Units"] == MATCH


@pytest.mark.parametrize(
    ("field", "value", "check"),
    [
        ("previous_reading", None, "Units"),
        ("charges", [], "Charges"),
        ("total_charges", None, "Charges"),
        ("taxes", [], "Taxes"),
        ("current_bill", None, "Current bill"),
    ],
)
def test_missing_values_cannot_be_checked(extraction, field, value, check):
    setattr(extraction.bill, field, value)
    assert results(extraction)[check] == CANT_CHECK


def test_unreadable_line_cannot_be_checked(extraction):
    extraction.bill.charges[0].amount = None
    assert results(extraction)["Charges"] == CANT_CHECK


@pytest.mark.parametrize("field", ["due_date", "payable_within_due_date"])
def test_missing_payment_details_need_review(extraction, field):
    setattr(extraction.bill, field, None)
    assert case_status(extraction)[0] == NEEDS_REVIEW


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("(239 - 151) / 239 * 100", 36.820084),
        ("average([10, 20, 60])", 30),
        ("count_if([100, 250, 300], '>', 200)", 2),
        ("days_between('2026-03-14', '2026-03-28')", 14),
        ("-5 + sum([1.5, 2])", -1.5),
    ],
)
def test_calculate(expression, expected):
    assert calculate(expression) == pytest.approx(expected)


@pytest.mark.parametrize(
    "expression",
    ["__import__('os')", "1 / 0", "2 ** 99", "(1).real", "[1, 2]", "1 +", "'a' * 3", "average([])", "sum(5)"],
)
def test_calculate_rejects(expression):
    with pytest.raises(CalculationError):
        calculate(expression)


def test_untraced_numbers():
    text = "You used 151 units, down 36.8%, for PKR 3,430.24 in July 2025. It could be PKR 9,999."
    assert untraced_numbers(text, [151, 36.820084, 3430.24]) == ["9,999"]


def test_numbers_after_a_currency_label_are_found():
    assert untraced_numbers("Rs.1,234.50 and PKR5,678", []) == ["1,234.50", "5,678"]


def test_rounding_must_be_right():
    assert untraced_numbers("PKR 18.95", [18.944]) == ["18.95"]


def test_urdu_labels_are_dropped():
    assert without_urdu_labels("Surcharge (سرچارج) of PKR 5 (late).") == "Surcharge of PKR 5 (late)."


def test_redact_hides_ids_but_not_amounts():
    assert redact({"a": ["42101-1234567-1", "0400012345678", "S-1234567", "PKR 1,234,567.89"]}) == {
        "a": ["[hidden]", "[hidden]", "[hidden]", "PKR 1,234,567.89"]
    }


@pytest.mark.parametrize("data", [b"", b"not an image", make_png()[:80], make_png((100, 100))])
def test_bad_images_are_rejected(data):
    with pytest.raises(BillImageError):
        open_bill(data)


@pytest.mark.parametrize("size", [(3000, 4000), (800, 6000), (600, 800), (5000, 400)])
def test_images_are_limited_and_get_close_ups(size):
    pictures = [Image.open(io.BytesIO(p)) for p in image_parts(make_png(size), detail=True) if isinstance(p, bytes)]
    assert len(pictures) == 4
    assert all(max(p.size) <= MAX_EDGE for p in pictures)
    assert sum(isinstance(p, bytes) for p in image_parts(make_png(size), detail=False)) == 1


@pytest.mark.parametrize(("printed", "month"), [("Jul-26", "2026-07"), ("2026-07", "2026-07"), (None, None)])
def test_fuel_adjustment_month_accepts_the_printed_form(extraction, printed, month):
    details = extraction.facts.model_dump() | {"fuel_adjustment_month": printed}
    assert BillFacts.model_validate(details).fuel_adjustment_month == month


def test_pie_groups_charges_with_taxes_and_leaves_out_credits(extraction):
    slices, credits = charts.breakdown(extraction)
    assert {s["part"]: s["amount"] for s in slices} == {"Energy": 3000.5, "GST and taxes": 450, "Other": 50}
    assert credits == -500
    assert sum(s["share"] for s in slices) == pytest.approx(1)


def test_history_ends_with_this_month(extraction):
    assert [(p["month"], p["value"]) for p in charts.history(extraction, charts.UNITS)] == [
        ("Mar 25", 200), ("Mar 26", 150)]
