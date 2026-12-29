"""The only module that talks to the Gemini API.

The free tier limits each model per minute and per day. A per-minute limit is waited out. When a
model is slow, overloaded or out of daily quota, the next model in the list takes over.
"""

import hashlib
import json
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

import httpx2
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from .calculator import CalculationError, calculate
from .config import Settings
from .errors import ModelError
from .grounding import redact

T = TypeVar("T", bound=BaseModel)
Part = str | bytes
"""Text, or a JPEG image."""

MAX_OUTPUT_TOKENS = 32000
MAX_TOOL_ROUNDS = 10
TIMEOUT_MS = 30_000
ATTEMPTS = 6
OUTAGE_ATTEMPTS = 2
OUTAGE_WAIT = 2.0
DEFAULT_WAIT = 15.0
MAX_WAIT = 90.0
QUOTA_RECHECK_SECONDS = 3600
BUSY_MESSAGE = "The Gemini API is busy. Wait a few minutes, or lower MAX_WORKERS."
QUOTA_MESSAGE = (
    "Today's free quota is used up for every model. It resets at midnight Pacific time "
    "(noon or 1 PM in Pakistan). Finished work is saved."
)

CALCULATE_TOOL = types.Tool(function_declarations=[types.FunctionDeclaration(
    name="calculate",
    description=(
        "Work out an arithmetic expression exactly. Supports + - * / and parentheses, lists in square "
        "brackets, and sum(list), average(list), min(list), max(list), count(list), "
        "count_if(list, '>', number), abs(x), round(x, places) and "
        "days_between('YYYY-MM-DD', 'YYYY-MM-DD'). Write numbers without commas. "
        "Example: (239 - 151) / 239 * 100"
    ),
    parameters_json_schema={
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    },
)])


class _Unavailable(Exception):
    """This model can't be used now, but another one might work."""


class Gemini:
    def __init__(
        self, settings: Settings, client: genai.Client | None = None, sleep: Callable[[float], None] = time.sleep
    ):
        self._client = client or genai.Client(
            api_key=settings.require_api_key(), http_options=types.HttpOptions(timeout=TIMEOUT_MS)
        )
        self._sleep = sleep
        self._log = _CallLog(settings.llm_log_path)
        self._used_up: dict[str, float] = {}

    def read(
        self, purpose: str, system: str, content: list[Part], output: type[T], effort: str, models: tuple[str, ...]
    ) -> T:
        """Ask for structured output. Badly formed output is retried once."""
        config = _config(system, effort)
        config.response_mime_type = "application/json"
        config.response_json_schema = plain_schema(output)

        def attempt(model: str) -> T:
            for _ in range(2):
                response = self._send(purpose, model, [_user_turn(content)], config)
                text = _text(response)
                if _finish_reason(response) == "STOP" and text:
                    try:
                        return output.model_validate_json(text)
                    except ValidationError:
                        continue
                raise ModelError(_stop_message(response))
            raise ModelError("The model's response wasn't in the right format. Try again.")

        return self._first_available(models, attempt)

    def converse(
        self, purpose: str, system: str, history: list[types.Content], content: list[Part], effort: str,
        models: tuple[str, ...], use_calculator: bool = True,
    ) -> tuple[str, list[tuple[str, float]]]:
        """Get a text answer, running calculator calls on the way.

        Adds the finished exchange to history, so the caller can continue the conversation.
        Returns the text and every (expression, result) the model used.
        """
        config = _config(system, effort)
        if use_calculator:
            config.tools = [CALCULATE_TOOL]

        def attempt(model: str) -> tuple[str, list[tuple[str, float]]]:
            # A new model starts the exchange again, so nothing half finished is carried over.
            turns = [*history, _user_turn(content)]
            calculations: list[tuple[str, float]] = []
            for _ in range(MAX_TOOL_ROUNDS):
                response = self._send(purpose, model, turns, config)
                if calls := response.function_calls:
                    # The model's turn goes back unchanged: it carries signatures the API needs.
                    turns.append(response.candidates[0].content)
                    turns.append(types.Content(role="user", parts=[_run_tool(c, calculations) for c in calls]))
                    continue
                text = _text(response)
                if _finish_reason(response) == "MALFORMED_FUNCTION_CALL":
                    continue
                if _finish_reason(response) != "STOP" or not text:
                    raise ModelError(_stop_message(response))
                history[:] = [*turns, response.candidates[0].content]
                return text, calculations
            raise ModelError("The model needed too many steps to answer. Try rephrasing the question.")

        return self._first_available(models, attempt)

    def _first_available(self, models: tuple[str, ...], attempt: Callable[[str], T]) -> T:
        problem = QUOTA_MESSAGE
        for model in models:
            if time.monotonic() < self._used_up.get(model, 0):
                continue
            try:
                return attempt(model)
            except _Unavailable as e:
                problem = str(e)
        raise ModelError(problem)

    def _send(
        self, purpose: str, model: str, contents: list[types.Content], config: types.GenerateContentConfig
    ) -> types.GenerateContentResponse:
        outages = 0
        for attempt in range(1, ATTEMPTS + 1):
            try:
                response = self._client.models.generate_content(model=model, contents=contents, config=config)
            except errors.APIError as e:
                outages += e.code >= 500
                wait = self._wait_after(e, model, outages)
            except httpx2.TimeoutException as e:
                raise _Unavailable(BUSY_MESSAGE) from e
            except httpx2.TransportError as e:
                raise ModelError("Can't reach the Gemini API. Check your internet connection.") from e
            else:
                self._log.write(purpose, model, contents, config, response)
                return response
            if attempt < ATTEMPTS:
                self._sleep(wait)
        raise _Unavailable(BUSY_MESSAGE)

    def _wait_after(self, e: errors.APIError, model: str, outages: int) -> float:
        """How long to wait before trying again, or raise if waiting won't help."""
        details = json.dumps(e.details) if isinstance(e.details, (dict, list)) else str(e.details)
        if e.code == 429:
            if "PerDay" in details:
                self._used_up[model] = time.monotonic() + QUOTA_RECHECK_SECONDS
                raise _Unavailable(QUOTA_MESSAGE) from e
            return min(_retry_delay(e.details) + 1, MAX_WAIT)
        if e.code >= 500:
            # A 504 already took a full timeout, so trying the same model again is too slow.
            if e.code == 504 or outages >= OUTAGE_ATTEMPTS:
                raise _Unavailable(BUSY_MESSAGE) from e
            return OUTAGE_WAIT
        if e.code == 401 or "API_KEY_INVALID" in details or "API key not valid" in details:
            raise ModelError("The API key was rejected. Check GEMINI_API_KEY in source/.env.") from e
        if e.code == 404:
            raise ModelError(f"The model '{model}' wasn't found. Check the model names in source/.env.") from e
        raise ModelError(f"The Gemini API rejected the request: {e.message}") from e


def plain_schema(output: type[BaseModel]) -> dict:
    """The model's JSON schema with references filled in, and without keywords Gemini doesn't document.

    Pydantic still checks the full rules, including date patterns, when the response arrives.
    """
    schema = output.model_json_schema()
    definitions = schema.pop("$defs", {})

    def simplify(node, is_properties: bool = False):
        if isinstance(node, list):
            return [simplify(n) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return simplify(definitions[node["$ref"].rsplit("/", 1)[-1]])
        return {
            k: simplify(v, k == "properties" and not is_properties)
            for k, v in node.items()
            if is_properties or k not in ("title", "pattern")
        }

    return simplify(schema)


def _config(system: str, effort: str) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=system,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel(effort.upper())),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def _user_turn(content: list[Part]) -> types.Content:
    return types.Content(role="user", parts=[
        types.Part.from_bytes(data=p, mime_type="image/jpeg") if isinstance(p, bytes) else types.Part(text=p)
        for p in content
    ])


def _text(response: types.GenerateContentResponse) -> str:
    content = response.candidates[0].content if response.candidates else None
    return "".join(p.text for p in (content and content.parts) or [] if p.text and not p.thought).strip()


def _finish_reason(response: types.GenerateContentResponse) -> str:
    reason = response.candidates[0].finish_reason if response.candidates else None
    return reason.value if reason else ""


def _stop_message(response: types.GenerateContentResponse) -> str:
    reason = _finish_reason(response)
    if reason == "MAX_TOKENS":
        return "The model's response was cut off. Try again."
    if not response.candidates or reason in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"):
        return "The model declined this request."
    return "The model returned an empty response. Try again."


def _retry_delay(details) -> float:
    """The wait the API asks for, such as "retryDelay": "34s"."""
    try:
        for detail in details["error"]["details"]:
            if "retryDelay" in detail:
                return float(detail["retryDelay"].rstrip("s"))
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return DEFAULT_WAIT


def _run_tool(call: types.FunctionCall, calculations: list[tuple[str, float]]) -> types.Part:
    try:
        expression = str(call.args["expression"])
        value = calculate(expression)
        calculations.append((expression, value))
        result = {"result": f"{value:.6f}".rstrip("0").rstrip(".")}
    except (CalculationError, KeyError, TypeError) as e:
        result = {"error": str(e)}
    return types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result))


class _CallLog:
    """Appends each prompt and response to a JSON Lines file, without image data or IDs."""

    _lock = threading.Lock()

    def __init__(self, path: Path):
        self._path = path

    def write(self, purpose: str, model: str, contents, config, response: types.GenerateContentResponse) -> None:
        usage = response.usage_metadata
        entry = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "purpose": purpose,
            "model": model,
            "request": {"config": _loggable(config), "contents": _loggable(contents)},
            "response": {
                "finish_reason": _finish_reason(response),
                "content": _loggable(response.candidates[0].content if response.candidates else None),
                "usage": usage.model_dump(exclude_none=True, mode="json") if usage else None,
            },
        }
        line = json.dumps(redact(entry), ensure_ascii=False, default=str)
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")


def _loggable(value):
    if isinstance(value, BaseModel):
        value = value.model_dump(exclude_none=True)
    if isinstance(value, bytes):
        return f"<image {hashlib.sha256(value).hexdigest()[:16]}>"
    if isinstance(value, dict):
        return {k: _loggable(v) for k, v in value.items() if k != "thought_signature"}
    if isinstance(value, (list, tuple)):
        return [_loggable(v) for v in value]
    return value
