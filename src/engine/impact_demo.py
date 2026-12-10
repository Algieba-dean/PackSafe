"""Reproduce a saved-trip impact scan on an isolated temporary graph."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from src.engine import open_store, rule_date_impact, setup_trip_baggage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", default="store/packsafe.seed.rl")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="packsafe-impact-demo-") as tmp:
        db_path = Path(tmp) / "demo.rl"
        shutil.copyfile(args.seed, db_path)
        conn = open_store(db_path)
        try:
            for name, airline, wh in [
                ("qantas_120wh", "QF", 120),
                ("qantas_74wh", "QF", 74),
                ("singapore_120wh", "SQ", 120),
            ]:
                setup_trip_baggage(
                    conn,
                    {"id": f"demo_{name}", "name": f"Illustrative {name}", "legs": [
                        {"leg_order": 1, "origin": "SYD", "destination": "SIN", "airline": airline}
                    ]},
                    {"id": f"traveler_{name}", "name": "Example traveler"},
                    [{"id": f"bag_{name}", "bag_type": "carry_on"}],
                    [{"bag_id": f"bag_{name}", "item_id": "power_bank_120wh", "qty": 1, "unit_value": wh}],
                )
        finally:
            conn.close()
        conn = open_store(db_path, read_only=True)
        try:
            report = rule_date_impact(
                conn, rule_id="qf_power_bank_carry_gt100_2027",
                before_date="2026-12-31", after_date="2027-01-01",
            )
        finally:
            conn.close()
        print(json.dumps({
            "example": "Hypothetical trips saved in a temporary copy, not flight schedules.",
            "report": report,
        }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
