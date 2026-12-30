"""Runs the real app screen with saved cases and a fake model."""

import io
from pathlib import Path

import pytest
from conftest import make_png
from PIL import Image
from streamlit.testing.v1 import AppTest

from helpdesk import tickets
from helpdesk.config import load_settings
from helpdesk.service import Answer, BillService
from helpdesk.store import Store

EMAIL = "customer@example.com"

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch, extraction, png):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("LLM_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    store = Store(tmp_path / "app.db")
    test = AppTest.from_file(APP, default_timeout=30)
    monkeypatch.setenv("SMTP_HOST", "")
    test.session_state["email"] = EMAIL
    test.add = lambda e=extraction, error=None: store.save_case("bill.png", png, e, error, EMAIL)
    test.store = store
    return test


def texts(elements):
    return " | ".join(str(e.value) for e in elements)


def click(app, label):
    next(b for b in app.button if b.label == label).click()
    app.run()
    assert not app.exception


def test_empty_app_explains_missing_key(app):
    app.run()
    assert not app.exception
    assert "GEMINI_API_KEY" in texts(app.warning)
    assert "No cases yet" in texts(app.info)


def test_case_shows_details_and_checks(app):
    app.add()
    app.run()
    assert not app.exception
    assert "Ready" in texts(app.success)
    assert "PKR 3,001" in texts(app.metric)
    assert texts(app.markdown).count("Match") == 4


def test_filters_choose_the_cases_shown(app):
    app.add()
    app.run()
    assert len(app.dataframe[0].value) == 1
    app.selectbox[0].select("Needs review").run()
    assert "No cases match" in texts(app.info)
    app.selectbox[0].select("Ready").run()
    app.selectbox[1].select("LESCO").run()
    assert "No cases match" in texts(app.info)


def test_question_and_editable_reply(app, monkeypatch):
    monkeypatch.setattr(BillService, "answer", lambda *a, **k: Answer("You owe PKR 3,001.", ["3,001"]))
    monkeypatch.setattr(BillService, "draft_reply", lambda *a: Answer("Dear customer, PKR 3,001.", []))
    app.add()
    app.run()
    app.text_input[0].input("How much?")
    click(app, "Get answer")
    assert "You owe PKR 3,001." in texts(app.text)
    assert "Check these figures" in texts(app.warning)
    click(app, "Draft a reply")
    app.text_area[0].input("Edited").run()
    assert app.code[0].value == "Edited"


def test_missing_key_when_asking(app):
    app.add()
    app.run()
    app.text_input[0].input("How much?")
    click(app, "Get answer")
    assert "No API key found" in texts(app.error)


def test_unread_case_shows_reason_and_can_be_removed(app):
    app.add(None, "This is a gas bill.")
    app.run()
    assert not app.exception
    assert "gas bill" in texts(app.error)
    click(app, "Remove this case")
    assert "No cases yet" in texts(app.info)


def test_unread_case_can_be_tried_again(app, monkeypatch, extraction):
    monkeypatch.setattr(BillService, "extract", lambda *a, **k: extraction)
    app.add(None, "The Gemini API is busy.")
    app.run()
    click(app, "Try again")
    assert "Ready" in texts(app.success)
    assert not app.error


def test_uploaded_bill_is_opened(app, monkeypatch, extraction):
    monkeypatch.setattr(BillService, "extract", lambda *a, **k: extraction)
    app.add()
    app.run()
    app.file_uploader[0].upload("new.png", make_png(color="gray"), "image/png")
    click(app, "Read bills")
    assert app.header[0].value == "new.png"


def test_phone_jpeg_is_attached_as_jpeg(app):
    photo, frame = io.BytesIO(), Image.new("RGB", (600, 800))
    frame.save(photo, "MPO", save_all=True, append_images=[frame.copy()])
    ticket = app.store.create_ticket("one", EMAIL, "Title", "Text", photo.getvalue())
    [bill] = tickets.message(ticket, load_settings()).iter_attachments()
    assert (bill.get_content_type(), bill.get_filename()) == ("image/jpeg", "TKT-00001-bill.jpeg")


def test_asks_for_email_first(app):
    del app.session_state["email"]
    app.run()
    app.text_input[0].input("not-an-email")
    click(app, "Let's get started")
    assert "doesn't look like an email" in texts(app.error)
    app.text_input[0].input("Someone@Example.com")
    click(app, "Let's get started")
    assert app.session_state["email"] == "someone@example.com"


def test_cases_belong_to_their_email(app):
    app.add()
    app.session_state["email"] = "other@example.com"
    app.run()
    assert "No cases yet" in texts(app.info)


def test_ticket_for_a_bill_that_needs_review(app, extraction):
    wrong = extraction.model_copy(deep=True)
    wrong.bill.units_consumed = 999
    app.add(wrong)
    app.run()
    assert "Units check doesn't match" in app.text_area[0].value
    click(app, "Create ticket")
    [ticket] = app.store.list_tickets(EMAIL)
    assert not ticket.sent
    assert "TKT-00001" in texts(app.info)
    mail = tickets.message(ticket, load_settings())
    assert mail["To"] == "billing-review@authority.example"
    assert mail["Reply-To"] == EMAIL
    assert [a.get_content_type() for a in mail.iter_attachments()] == ["image/png"]


def test_no_ticket_offered_for_a_good_bill(app):
    app.add()
    app.run()
    assert "Create ticket" not in [b.label for b in app.button]


def test_ticket_history_and_switching(app, png):
    first = app.store.create_ticket("one", EMAIL, "First bill", "Units are wrong.", png)
    app.store.create_ticket("two", EMAIL, "Second bill", "Taxes are wrong.", png)
    app.store.create_ticket("three", "other@example.com", "Not mine", "x", png)
    app.run()
    app.segmented_control(key="view").set_value("My tickets").run()
    assert not app.exception
    assert list(app.dataframe[0].value["Title"]) == ["Second bill", "First bill"]
    assert "Taxes are wrong." in texts(app.text)
    app.selectbox(key="ticket").select(first.number).run()
    assert "Units are wrong." in texts(app.text)
    click(app, "Mark as resolved")
    assert "Marked resolved" in texts(app.text)
    assert "Open tickets: 1" in texts(app.markdown)
    click(app, "Reopen ticket")
    assert [e for e, _ in app.store.list_tickets(EMAIL)[1].history] == ["Created", "Marked resolved", "Reopened"]


def test_suggested_question_is_asked_in_one_click(app, monkeypatch):
    monkeypatch.setattr(BillService, "answer", lambda *a, **k: Answer("On the 28th.", []))
    app.add()
    app.run()
    click(app, "When is my due date?")
    assert "On the 28th." in texts(app.text)


def test_no_second_ticket_for_the_same_bill(app, extraction):
    wrong = extraction.model_copy(deep=True)
    wrong.bill.units_consumed = 999
    app.add(wrong)
    app.run()
    click(app, "Create ticket")
    again = app.store.save_case("again.png", make_png(color="gray"), wrong, None, EMAIL)
    app.run()
    app.selectbox(key="selected").select(again).run()
    assert app.header[0].value == "again.png"
    assert "TKT-00001" in texts(app.markdown)
    assert "Create ticket" not in [b.label for b in app.button]
    click(app, "View ticket")
    assert app.segmented_control(key="view").value == "My tickets"
    assert len(app.store.list_tickets(EMAIL)) == 1
