"""Runs the real app screen with saved cases and a fake model."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from helpdesk.service import Answer, BillService
from helpdesk.store import Store

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch, extraction, png):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("LLM_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    store = Store(tmp_path / "app.db")
    test = AppTest.from_file(APP, default_timeout=30)
    test.add = lambda e=extraction, error=None: store.save_case("bill.png", png, e, error)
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
    monkeypatch.setattr(BillService, "answer", lambda *a: Answer("You owe PKR 3,001.", ["3,001"]))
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
