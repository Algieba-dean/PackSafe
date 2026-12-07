"""CLI entry point for `python -m src.eval`."""

from __future__ import annotations

import argparse
import json
import sys

from src.eval.runner import EngineUnavailableError, format_report, run_eval
from src.eval.schema import EvalSchemaError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.eval",
        description="Run PackSafe compliance regression evaluation suite.",
    )
    parser.add_argument(
        "--cases",
        default="data/eval_cases.json",
        help="Path to evaluation cases JSON file (default: data/eval_cases.json).",
    )
    parser.add_argument(
        "--db",
        default="store/packsafe.work.rl",
        help="Path to Relate .rl database file (default: store/packsafe.work.rl).",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use deterministic mock engine (for harness verification without src.engine).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Print machine-readable JSON report instead of text summary.",
    )
    parser.add_argument(
        "--no-gate",
        action="store_true",
        help="Exit 0 even if Day 1 gate criteria are not met.",
    )
    args = parser.parse_args(argv)

    try:
        metrics = run_eval(
            cases_path=args.cases,
            db_path=args.db,
            use_mock=args.mock,
        )
    except (EvalSchemaError, EngineUnavailableError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json_output:
        print(json.dumps(metrics.to_dict(), indent=2))
    else:
        print(format_report(metrics))

    gate_passed = (
        metrics.meets_day2_gate if metrics.total_cases >= 20 else metrics.meets_day1_gate
    )
    if not args.no_gate and not gate_passed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
