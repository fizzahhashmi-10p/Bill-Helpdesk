"""Check that figures in an answer come from the bill or a calculation, and hide IDs."""

import re
from collections.abc import Iterable

# CNICs, meter numbers like S-1234567, and digit runs too long to be an amount: account, reference or meter numbers.
_IDENTIFIER = re.compile(r"\b\d{5}-\d{7}-\d\b|\b[A-Z\d]-\d{6,}\b|(?<![\d.,])\d{9,}(?![\d.,]*\d)")
_URDU = re.compile(r"[\u0600-\u06FF]")
_URDU_LABEL = re.compile(r"\s*\([^()]*[\u0600-\u06FF][^()]*\)")
_DATE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
_NUMBER = re.compile(r"(?<!\d)(?<!\d[.,])\d[\d,]*(?:\.\d+)?")

# Counts, days of the month and list numbers are too common to trace usefully.
SMALL = 31
YEARS = range(2000, 2100)


def has_urdu(text: str) -> bool:
    return bool(_URDU.search(text))


def without_urdu_labels(text: str) -> str:
    """Drop Urdu copied from the bill in brackets after its English label."""
    return _URDU_LABEL.sub("", text)


def redact(value):
    """Replace anything that looks like a personal identifier, at any depth."""
    if isinstance(value, str):
        return _IDENTIFIER.sub("[hidden]", value)
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def numbers_in(text: str) -> list[tuple[str, float, int]]:
    """Each number as (text, value, decimal places). Signs and ISO dates are ignored."""
    found = []
    for raw in _NUMBER.findall(_DATE.sub(" ", text)):
        raw = raw.rstrip(",")
        clean = raw.replace(",", "")
        found.append((raw, float(clean), len(clean.partition(".")[2])))
    return found


def _is_trivial(value: float) -> bool:
    return value.is_integer() and (value <= SMALL or value == 100 or int(value) in YEARS)


def untraced_numbers(text: str, sources: Iterable[float]) -> list[str]:
    """Numbers in text that match no source value, allowing for rounding in the text."""
    known = [abs(s) for s in sources]
    missing = []
    for raw, value, places in numbers_in(text):
        if _is_trivial(value):
            continue
        # Half a unit in the last printed place, plus float noise.
        margin = 0.5 * 10**-places + 1e-6
        if not any(abs(value - k) <= margin for k in known) and raw not in missing:
            missing.append(raw)
    return missing
