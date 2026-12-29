"""Read a folder of bills and create level1.csv and level2.csv."""

import argparse
import sys
from pathlib import Path

from helpdesk.config import load_settings
from helpdesk.errors import HelpdeskError
from helpdesk.export import generate
from helpdesk.service import build


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bills", type=Path, required=True, help="folder of bill images")
    parser.add_argument("--templates", type=Path, required=True, help="folder with the level1.csv and level2.csv templates")
    parser.add_argument("--output", type=Path, default=Path("../output"), help="where to write the results")
    parser.add_argument("--fresh", action="store_true", help="ignore saved results and ask the model again")
    args = parser.parse_args()
    try:
        settings = load_settings()
        service, _ = build(settings)
        warnings = generate(service, args.bills, args.templates, args.output, settings.max_workers, args.fresh)
    except HelpdeskError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Created level1.csv and level2.csv in {args.output.resolve()}")
    for warning in warnings:
        print(f"Check: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
