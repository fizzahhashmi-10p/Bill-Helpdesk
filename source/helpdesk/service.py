"""Reading bills, answering questions and drafting replies.

Both the app and generate.py go through BillService, so they always give the same results.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .config import Settings
from .errors import BillImageError
from .grounding import has_urdu, numbers_in, redact, untraced_numbers, without_urdu_labels
from .images import image_parts
from .llm import Gemini
from .models import BillFacts, BillRead, Extraction, Level1Bill, plain_numbers
from .store import Store

PROMPTS = Path(__file__).parent / "prompts"
READS = 3
FRIENDLY_TONE = (
    "You are talking with the customer directly. Be warm and friendly, like a helpful person at a desk, "
    "while following every rule above."
)


def _prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()


@dataclass(frozen=True)
class Answer:
    text: str
    untraced: list[str]
    """Figures in the text that weren't found on the bill or in a calculation."""


class BillService:
    def __init__(self, get_client: Callable[[], Gemini], store: Store, settings: Settings):
        # The client is created on first use, so saved cases open without an API key.
        self._get_client = get_client
        self._store = store
        self._read_models = settings.read_models
        self._answer_models = settings.answer_models
        self._extract_effort = settings.extract_effort
        self._answer_effort = settings.answer_effort

    def extract(self, image: bytes, fresh: bool = False) -> Extraction:
        prompts = [_prompt(n) for n in ("read_bill", "read_facts")]
        schemas = [json.dumps(m.model_json_schema(), sort_keys=True) for m in (BillRead, BillFacts)]
        key = self._key("extract", image, *self._read_models, self._extract_effort, str(READS), *prompts, *schemas)
        if not fresh and (saved := self._store.get_result(key)):
            return Extraction.model_validate(saved)

        content = image_parts(image, detail=True)
        client = self._get_client()
        options = {"effort": self._extract_effort, "models": self._read_models}
        with ThreadPoolExecutor(READS + 1) as pool:
            other = pool.submit(client.read, "read other details", prompts[1], content, BillFacts, **options)
            readings = [
                pool.submit(client.read, "read bill", prompts[0], content, BillRead, **options) for _ in range(READS)
            ]
            bill = _agreed([r.result() for r in readings])
            facts = BillFacts.model_validate(redact(other.result().model_dump()))
        extraction = Extraction(bill=bill, facts=facts)
        self._store.save_result(key, extraction.model_dump())
        return extraction

    def answer(
        self, image: bytes, extraction: Extraction, question: str, fresh: bool = False, friendly: bool = False
    ) -> Answer:
        question = question.strip()
        system = _prompt("answer")
        if friendly:
            system = f"{system}\n\n{FRIENDLY_TONE}"
        details = _json(extraction.model_dump() | {"history_summary": _history_summary(extraction)})
        key = self._key("answer", image, *self._answer_models, self._answer_effort, system, details, question)
        if not fresh and (saved := self._store.get_result(key)):
            return Answer(**saved)

        content = [
            *image_parts(image, detail=False),
            f"Details read from the bill:\n{details}",
            f"Customer's question: {question}",
        ]
        history = []
        client = self._get_client()
        options = {"effort": self._answer_effort, "models": self._answer_models}
        text, calculations = client.converse("answer question", system, history, content, **options)
        printed = [value for _, value, _ in numbers_in(details + "\n" + question)]
        text = without_urdu_labels(text)
        untraced = _untraced(text, calculations, printed)

        problems = []
        if untraced:
            problems.append(
                f"These figures weren't found in the bill's details or your calculations: {', '.join(untraced)}. "
                "Check them against the image and use the calculate tool where needed. Keep a figure only if it is "
                "clearly printed on the bill."
            )
        if has_urdu(text):
            problems.append("The answer contains Urdu. Write it only in English.")
        if problems:
            request = " ".join([*problems, "Give the full corrected answer and nothing else."])
            text, more = client.converse("check answer", system, history, [request], **options)
            untraced = _untraced(text, calculations + more, printed)

        answer = Answer(redact(without_urdu_labels(text)), untraced)
        self._store.save_result(key, {"text": answer.text, "untraced": answer.untraced})
        return answer

    def draft_reply(self, question: str, answer: str) -> Answer:
        content = f"Customer's question: {question}\n\nChecked answer: {answer}"
        text, _ = self._get_client().converse(
            "draft reply", _prompt("reply"), [], [content], "low", self._answer_models, use_calculator=False
        )
        return Answer(redact(text), untraced_numbers(text, [v for _, v, _ in numbers_in(content)]))

    def _key(self, kind: str, image: bytes, *parts: str) -> str:
        digest = hashlib.sha256(image)
        for part in (kind, *parts):
            digest.update(b"\0" + part.encode("utf-8"))
        return digest.hexdigest()


def build(settings: Settings) -> tuple[BillService, Store]:
    store = Store(settings.database_path)
    return BillService(cache(lambda: Gemini(settings)), store, settings), store


def _json(value: dict) -> str:
    return json.dumps(plain_numbers(value), ensure_ascii=False, indent=1)


def _agreed(readings: list[BillRead]) -> Level1Bill:
    """The value most readings agree on, field by field. The first reading decides a tie."""
    supported = [r.bill.model_dump() for r in readings if r.is_supported_bill]
    if len(supported) * 2 <= len(readings):
        problem = next(r.problem for r in readings if not r.is_supported_bill)
        raise BillImageError(problem.strip() or "This doesn't look like a K-Electric, LESCO or IESCO bill.")
    return Level1Bill(**{
        field: json.loads(Counter(json.dumps(b[field]) for b in supported).most_common(1)[0][0])
        for field in Level1Bill.model_fields
    })


def _history_summary(e: Extraction) -> dict:
    """Recent units and past averages, so the model doesn't have to work them out."""
    past = [h for h in e.facts.history if not e.bill.bill_month or h.month < e.bill.bill_month]
    summary = {}
    for name in ("units", "bill_amount"):
        values = {h.month: getattr(h, name) for h in past if getattr(h, name) is not None}
        if values:
            summary[f"average_{name}"] = round(sum(values.values()) / len(values), 2)
            summary[f"months_in_average_{name}"] = f"{len(values)} months, {min(values)} to {max(values)}"
    units = {h.month: h.units for h in past}
    if e.bill.bill_month:
        units[e.bill.bill_month] = e.bill.units_consumed
    summary["latest_units"] = {month: units[month] for month in sorted(units)[-4:]}
    return summary


def _untraced(text: str, calculations: list[tuple[str, float]], printed: list[float]) -> list[str]:
    """Figures with no source, including any that were fed into a calculation."""
    results = [value for _, value in calculations]
    problems = untraced_numbers(text, printed + results)
    for expression, _ in calculations:
        problems += [n for n in untraced_numbers(expression, printed + results) if n not in problems]
    return problems
