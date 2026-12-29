import io
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from helpdesk.models import BillFacts, Extraction, Level1Bill


@pytest.fixture
def extraction() -> Extraction:
    """An invented bill whose numbers all agree."""
    return Extraction(
        bill=Level1Bill(
            provider="KE", tariff="A1-R", sanctioned_load_kw=3, bill_month="2026-03", reading_date="2026-03-10",
            issue_date="2026-03-14", due_date="2026-03-28", previous_reading=1000, current_reading=1150,
            units_consumed=150,
            charges=[{"type": "energy", "amount": 3000.5}, {"type": "subsidy", "amount": -500}],
            total_charges=2500.5, taxes=[{"type": "gst", "amount": 450}, {"type": "electricity_duty", "amount": 50}],
            total_taxes=500, current_bill=3000.5, arrears=None, payable_within_due_date=3001,
            payable_after_due_date=3251,
        ),
        facts=BillFacts(
            multiplying_factor=None, fuel_adjustment_month=None,
            history=[{"month": "2025-03", "units": 200, "bill_amount": 4100, "payment": 4100}],
            late_payment=[], charge_and_tax_lines=[], other_lines=[], unreadable=[],
        ),
    )


@pytest.fixture
def png() -> bytes:
    return make_png()


def make_png(size=(600, 800), color="white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()
