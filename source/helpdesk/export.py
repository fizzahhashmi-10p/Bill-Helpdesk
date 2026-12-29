"""Fills in the challenge's CSV templates."""

import csv
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .errors import HelpdeskError
from .models import Extraction, plain_numbers
from .service import Answer, BillService

LEVEL1_COLUMNS = ["bill_id", "json"]
LEVEL2_COLUMNS = ["bill_id", "question_id", "question", "answer"]
IMAGE_TYPES = (".png", ".jpg", ".jpeg")


def read_template(path: Path, columns: list[str]) -> list[dict]:
    if not path.is_file():
        raise HelpdeskError(f"Template not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != columns:
            raise HelpdeskError(f"{path.name} should have the columns {', '.join(columns)}, not {reader.fieldnames}.")
        rows = list(reader)
    if not rows:
        raise HelpdeskError(f"{path.name} has no rows.")
    return rows


def find_images(folder: Path, bill_ids: list[str]) -> dict[str, Path]:
    if not folder.is_dir():
        raise HelpdeskError(f"Bills folder not found: {folder}")
    available = {p.stem: p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES}
    if missing := [b for b in bill_ids if b not in available]:
        raise HelpdeskError(f"No image in {folder} for: {', '.join(missing)}")
    return {b: available[b] for b in bill_ids}


def level1_json(extraction: Extraction) -> str:
    return json.dumps(plain_numbers(extraction.bill.model_dump()), ensure_ascii=False, separators=(",", ":"))


def _write(path: Path, columns: list[str], rows: list[dict]) -> None:
    """Write through a temporary file, so a failure never leaves half a CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def generate(
    service: BillService,
    bills_dir: Path,
    templates_dir: Path,
    output_dir: Path,
    workers: int,
    fresh: bool = False,
    report: Callable[[str], None] = print,
) -> list[str]:
    """Create both CSV files. Returns warnings for staff to look at.

    Nothing is written unless every row has a result. Finished work is saved, so running
    again after a failure only repeats what is missing.
    """
    level1 = read_template(templates_dir / "level1.csv", LEVEL1_COLUMNS)
    level2 = read_template(templates_dir / "level2.csv", LEVEL2_COLUMNS)
    bill_ids = list(dict.fromkeys(r["bill_id"] for r in level1 + level2))
    images = {b: p.read_bytes() for b, p in find_images(bills_dir, bill_ids).items()}
    failures: list[str] = []

    def attempt(label: str, task):
        try:
            result = task()
            report(f"Done: {label}")
            return result
        except HelpdeskError as e:
            failures.append(f"{label}: {e}")
            report(f"Failed: {label}: {e}")
            return None

    with ThreadPoolExecutor(workers) as pool:
        read = pool.map(lambda b: attempt(b, lambda: service.extract(images[b], fresh)), bill_ids)
        extractions = {b: e for b, e in zip(bill_ids, read, strict=True) if e}

        def answer(row: dict) -> Answer | None:
            b = row["bill_id"]
            if b not in extractions:
                return None
            return attempt(
                f"{b} {row['question_id']}", lambda: service.answer(images[b], extractions[b], row["question"], fresh)
            )

        answers = list(pool.map(answer, level2))

    if failures:
        raise HelpdeskError(
            "The CSV files were not written because some results failed:\n  "
            + "\n  ".join(failures)
            + "\nRun the command again to retry only these."
        )
    _write(output_dir / "level1.csv", LEVEL1_COLUMNS,
           [row | {"json": level1_json(extractions[row["bill_id"]])} for row in level1])
    _write(output_dir / "level2.csv", LEVEL2_COLUMNS,
           [row | {"answer": answers[i].text} for i, row in enumerate(level2)])
    return [
        f"{row['bill_id']} {row['question_id']}: couldn't trace {', '.join(answers[i].untraced)}"
        for i, row in enumerate(level2)
        if answers[i].untraced
    ]
