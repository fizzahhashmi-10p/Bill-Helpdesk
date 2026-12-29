"""Compare Level 1 results with values you typed from the bills yourself.

Put one <bill_id>.json per bill in the labels folder, in the Level 1 format.
"""

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from helpdesk.config import load_settings
from helpdesk.errors import HelpdeskError
from helpdesk.export import find_images
from helpdesk.models import Level1Bill
from helpdesk.service import build


def differences(expected: dict, actual: dict) -> dict[str, tuple]:
    """Fields that differ. The order of charge and tax lines doesn't matter."""
    def comparable(value):
        return Counter((v["type"], v["amount"]) for v in value) if isinstance(value, list) else value

    return {k: (expected[k], actual[k]) for k in expected if comparable(expected[k]) != comparable(actual[k])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bills", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    args = parser.parse_args()
    try:
        labels = {p.stem: Level1Bill.model_validate_json(p.read_text(encoding="utf-8")).model_dump()
                  for p in sorted(args.labels.glob("*.json"))}
        if not labels:
            raise HelpdeskError(f"No label files in {args.labels}")
        images = find_images(args.bills, list(labels))
        settings = load_settings()
        service, _ = build(settings)
        with ThreadPoolExecutor(settings.max_workers) as pool:
            results = dict(zip(labels, pool.map(lambda b: service.extract(images[b].read_bytes()), labels), strict=True))
    except (HelpdeskError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    wrong = 0
    for bill_id, expected in labels.items():
        found = differences(expected, results[bill_id].bill.model_dump())
        wrong += len(found)
        print(f"{bill_id}: {len(expected) - len(found)}/{len(expected)} fields correct")
        for field, (want, got) in found.items():
            print(f"  {field}: expected {want}, got {got}")
    total = sum(len(v) for v in labels.values())
    print(f"Overall: {total - wrong}/{total} ({(total - wrong) / total:.1%})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
