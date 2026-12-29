"""The full flow against a fake API: real SDK, invented responses."""

import base64
import csv
import json
from dataclasses import replace

import httpx2
import pytest
from conftest import make_png
from google import genai
from google.genai import types

from helpdesk import service
from helpdesk.config import Settings
from helpdesk.errors import BillImageError, ConfigError, HelpdeskError, ModelError
from helpdesk.export import generate
from helpdesk.llm import Gemini, plain_schema
from helpdesk.models import BillFacts, BillRead, Charge, HistoryMonth
from helpdesk.service import BillService, _history_summary
from helpdesk.store import Store


class FakeAPI:
    """Returns queued replies in order and records each request.

    The request for other details runs at the same time as the bill's, so it has its own reply.
    """

    def __init__(self, tmp_path):
        self.replies, self.requests, self.models, self.waits = [], [], [], []
        self.facts, self.facts_requests = None, []
        self.settings = Settings(
            "k", ("reader", "backup"), ("answerer",), "high", "medium", 2, tmp_path / "t.db", tmp_path / "log.jsonl")
        http = httpx2.Client(transport=httpx2.MockTransport(self._handle))
        client = genai.Client(api_key="secret-key", http_options=types.HttpOptions(httpx_client=http))
        gemini = Gemini(self.settings, client, sleep=self.waits.append)
        self.service = BillService(lambda: gemini, Store(self.settings.database_path), self.settings)

    def _handle(self, request):
        body = json.loads(request.content)
        if "history" in body["generationConfig"].get("responseJsonSchema", {}).get("properties", {}):
            self.facts_requests.append(body)
            return self._response(self.facts)
        self.requests.append(body)
        self.models.append(request.url.path.split("/models/")[1].split(":")[0])
        reply = self.replies.pop(0) if isinstance(self.replies, list) else self.replies(body)
        return self._response(reply)

    def _response(self, reply):
        if isinstance(reply, int):
            reply = reply, {"message": "x"}
        if isinstance(reply[0], int):
            return httpx2.Response(reply[0], json={"error": {"code": reply[0], "status": "X", **reply[1]}})
        parts, reason = reply
        return httpx2.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": reason}],
            "usageMetadata": {"promptTokenCount": 1}})


def limit(quota, delay="20s"):
    return 429, {"message": "quota", "details": [{"violations": [{"quotaId": quota}]}, {"retryDelay": delay}]}


PER_DAY = limit("GenerateRequestsPerDayPerProjectPerModel-FreeTier")
PER_MINUTE = limit("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")


def text(value, reason="STOP"):
    return [{"text": value if isinstance(value, str) else json.dumps(value)}], reason


def bill_read(e, supported=True, problem=""):
    return text({"is_supported_bill": supported, "problem": problem, "bill": e.bill.model_dump()})


def facts_read(e):
    return text(e.facts.model_dump())


def tool(expression):
    signature = base64.b64encode(b"signed").decode()
    call = {"id": "c1", "name": "calculate", "args": {"expression": expression}}
    return [{"functionCall": call, "thoughtSignature": signature}], "STOP"


@pytest.fixture
def api(tmp_path, extraction, monkeypatch):
    monkeypatch.setattr(service, "READS", 1)
    fake = FakeAPI(tmp_path)
    fake.facts = facts_read(extraction)
    return fake


def test_extract_reads_three_times_and_saves(api, extraction, png, monkeypatch):
    monkeypatch.setattr(service, "READS", 3)
    api.replies = [bill_read(extraction)] * 3
    assert api.service.extract(png) == extraction
    assert api.service.extract(png) == extraction
    assert len(api.requests) == 3 and len(api.facts_requests) == 1
    config = api.requests[0]["generationConfig"]
    assert config["thinkingConfig"]["thinking_level"] == "HIGH" and "bill" in config["responseJsonSchema"]["properties"]
    assert api.models == ["reader"] * 3


def test_majority_of_readings_wins(api, extraction, png, monkeypatch):
    monkeypatch.setattr(service, "READS", 3)
    wrong = extraction.model_copy(deep=True)
    wrong.bill.total_taxes, wrong.bill.tariff = 900, "A1-r"
    wrong.bill.charges.append(Charge(type="subsidy", amount=0))
    api.replies = [bill_read(wrong), bill_read(extraction), bill_read(extraction)]
    assert api.service.extract(png) == extraction


def test_history_summary_leaves_out_the_current_month(extraction):
    extraction.facts.history += [
        HistoryMonth(month="2025-04", units=100, bill_amount=None, payment=None),
        HistoryMonth(month="2026-03", units=150, bill_amount=3000.5, payment=None)]
    summary = _history_summary(extraction)
    assert summary["average_units"] == 150 and summary["average_bill_amount"] == 4100
    assert summary["months_in_average_units"] == "2 months, 2025-03 to 2025-04"
    assert list(summary["latest_units"])[-1] == extraction.bill.bill_month


def test_other_images_are_refused(api, extraction, png):
    api.replies = [bill_read(extraction, False, "This is a gas bill.")]
    with pytest.raises(BillImageError, match="gas bill"):
        api.service.extract(png)


def test_bad_format_is_retried(api, extraction, png):
    api.replies = [text('{"is_supp'), text("{}")]
    with pytest.raises(ModelError):
        api.service.extract(png)
    api.replies = [text('{"is_supp'), bill_read(extraction)]
    assert api.service.extract(png) == extraction


@pytest.mark.parametrize(("status", "message"), [
    (401, "key was rejected"), ((400, {"message": "API key not valid."}), "key was rejected"), (404, "'reader' wasn't found"),
    (400, "rejected the request")])
def test_api_errors_are_explained(api, png, status, message):
    api.replies = [status]
    with pytest.raises(ModelError, match=message):
        api.service.extract(png)


def test_short_limits_and_outages_are_waited_out(api, extraction, png):
    api.replies = [PER_MINUTE, 503, bill_read(extraction)]
    assert api.service.extract(png) == extraction
    assert api.waits == [21, 2] and set(api.models) == {"reader"}


def test_next_model_takes_over_when_daily_quota_ends(api, extraction, png):
    api.replies = [PER_DAY, bill_read(extraction)]
    assert api.service.extract(png) == extraction
    assert api.models == ["reader", "backup"] and api.waits == []


@pytest.mark.parametrize("problem", [504, "timeout"])
def test_next_model_takes_over_when_one_is_slow(api, extraction, png, problem):
    def reply(_):
        if len(api.requests) > 1:
            return bill_read(extraction)
        if problem == "timeout":
            raise httpx2.ReadTimeout("slow")
        return problem
    api.replies = reply
    assert api.service.extract(png) == extraction
    assert api.models == ["reader", "backup"] and api.waits == []


def test_used_up_quota_is_explained(api, extraction, png):
    api.replies = [PER_DAY]
    for _ in range(2):  # The second time, the API isn't asked at all.
        with pytest.raises(ModelError, match="free quota"):
            api.service.answer(png, extraction, "q")
    assert len(api.requests) == 1


def test_busy_api_gives_up_in_the_end(api):
    api.replies = lambda _: 503
    with pytest.raises(ModelError, match="busy"):
        api.service.draft_reply("q", "a")
    assert len(api.requests) == 2


@pytest.mark.parametrize("model", [BillRead, BillFacts])
def test_schema_uses_only_documented_keywords(model):
    schema = json.dumps(plain_schema(model))
    assert not any(f'"{k}":' in schema for k in ("$ref", "$defs", "pattern"))


def test_missing_key_is_explained(api):
    settings = replace(api.settings, api_key="your-api-key-here")
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        Gemini(settings)


def test_answer_uses_calculator(api, extraction, png):
    api.replies = [tool("200 - 150"), text("You used 50 fewer units: 150 against 200.")]
    answer = api.service.answer(png, extraction, "Compare with last year")
    assert answer.untraced == []
    call, result = api.requests[1]["contents"][-2:]
    assert call["parts"][0]["thoughtSignature"]
    assert result["parts"][0]["functionResponse"] == {"id": "c1", "name": "calculate", "response": {"result": "50"}}
    api.service.answer(png, extraction, "Compare with last year")
    assert len(api.requests) == 2


def test_urdu_is_sent_back(api, extraction, png):
    api.replies = [text("The note says جولائی 26."), text("The note says July 26.")]
    assert api.service.answer(png, extraction, "q").text == "The note says July 26."


def test_untraced_figure_is_sent_back_then_reported(api, extraction, png):
    api.replies = [text("It is PKR 7,777."), text("It is PKR 3,001.")]
    assert api.service.answer(png, extraction, "q1").text == "It is PKR 3,001."
    api.replies = [text("It is PKR 7,777."), text("It is PKR 7,777.")]
    assert api.service.answer(png, extraction, "q2").untraced == ["7,777"]


def test_made_up_calculation_input_is_caught(api, extraction, png):
    api.replies = [tool("150 * 47.69"), text("About PKR 7,153.50."), text("The bill doesn't show that rate.")]
    api.service.answer(png, extraction, "q")
    assert "47.69" in api.requests[2]["contents"][-1]["parts"][0]["text"]


def test_reply_keeps_figures(api):
    api.replies = [text("Dear customer, please pay PKR 3,100.")]
    assert api.service.draft_reply("How much?", "PKR 3,001.").untraced == ["3,100"]


def test_log_has_no_key_or_image(api, extraction, png):
    api.replies = [bill_read(extraction)]
    api.service.extract(png)
    log = api.settings.llm_log_path.read_text(encoding="utf-8")
    assert "secret-key" not in log and "<image " in log and len(log.splitlines()) == 2
    assert api.requests[0]["contents"][0]["parts"][1]["inlineData"]["data"] not in log


@pytest.fixture
def challenge(tmp_path):
    bills, templates = tmp_path / "bills", tmp_path / "csv"
    bills.mkdir(), templates.mkdir()
    (bills / "KESC_1.png").write_bytes(make_png(color="white"))
    (bills / "LESCO_2.jpg").write_bytes(make_png(color="gray"))
    (templates / "level1.csv").write_text("bill_id,json\nKESC_1,\nLESCO_2,\n", encoding="utf-8")
    (templates / "level2.csv").write_text(
        'bill_id,question_id,question,answer\nKESC_1,Q1,"Why, so high?",\nKESC_1,Q2,Second?,\nLESCO_2,Q1,"Why, so high?",\n',
        encoding="utf-8")
    return bills, templates, tmp_path / "out"


def responder(extraction, fail_on=None):
    def respond(body):
        schema = body["generationConfig"].get("responseJsonSchema")
        if not schema:
            question = body["contents"][0]["parts"][-1]["text"]
            return 400 if fail_on and fail_on in question else text(f'Answer to "{question}",\nin two lines')
        return bill_read(extraction)
    return respond


def test_generate_fills_templates(api, extraction, challenge):
    bills, templates, out = challenge
    api.replies = responder(extraction)
    assert generate(api.service, bills, templates, out, 2, report=lambda _: None) == []
    level1 = list(csv.DictReader((out / "level1.csv").open(encoding="utf-8", newline="")))
    level2 = list(csv.DictReader((out / "level2.csv").open(encoding="utf-8", newline="")))
    assert [r["bill_id"] for r in level1] == ["KESC_1", "LESCO_2"]
    assert json.loads(level1[0]["json"]) == extraction.bill.model_dump()
    assert '""provider"":""KE""' in (out / "level1.csv").read_text(encoding="utf-8")
    assert [(r["bill_id"], r["question_id"], r["question"]) for r in level2] == [
        ("KESC_1", "Q1", "Why, so high?"), ("KESC_1", "Q2", "Second?"), ("LESCO_2", "Q1", "Why, so high?")]
    assert "Second?" in level2[1]["answer"]


def test_failed_generate_writes_nothing_then_resumes(api, extraction, challenge):
    bills, templates, out = challenge
    api.replies = responder(extraction, fail_on="Second?")
    with pytest.raises(HelpdeskError, match="KESC_1 Q2"):
        generate(api.service, bills, templates, out, 2, report=lambda _: None)
    assert not out.exists()
    api.requests.clear()
    api.replies = responder(extraction)
    generate(api.service, bills, templates, out, 2, report=lambda _: None)
    assert len(api.requests) == 1


def test_generate_reports_missing_image(api, challenge):
    bills, templates, out = challenge
    (bills / "LESCO_2.jpg").unlink()
    with pytest.raises(HelpdeskError, match="LESCO_2"):
        generate(api.service, bills, templates, out, 2)
