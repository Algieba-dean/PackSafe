"""Minimal CLI compliance demo for PackSafe (`make demo`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from src.engine import DEFAULT_DB_PATH, open_store, reset_session
from src.engine.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    resolve_items,
    setup_trip_baggage,
)


def run_demo(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Run an end-to-end PEK -> SIN (recheck) -> LHR compliance and Split-Pack demo."""
    conn = open_store(db_path)
    try:
        reset_session(conn)

        resolved = resolve_items(
            conn,
            [
                {"item_query": "drone", "qty": 1},
                {"item_query": "120ml liquid", "qty": 1, "unit_value": 120.0},
                {"item_query": "power bank", "qty": 1, "unit_value": 74.0},
                {"item_query": "prescription painkiller", "qty": 1},
            ],
        )

        by_query = {entry["item_query"]: entry for entry in resolved["resolved"]}
        itinerary = {
            "id": "itin_demo_pek_sin_lhr",
            "name": "Beijing -> Singapore (Recheck) -> London",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA975",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {
                        "mode": "airside",
                        "recheck_baggage": True,
                    },
                },
                {
                    "leg_order": 2,
                    "flight_no": "SQ322",
                    "origin": "SIN",
                    "destination": "LHR",
                    "airline": "SQ",
                },
            ],
        }
        traveler = {"id": "trav_demo", "name": "Demo Traveler"}
        bags = [
            {"id": "bag_demo_carry", "bag_type": "carry_on"},
            {"id": "bag_demo_checked", "bag_type": "checked"},
        ]
        packed_items = [
            {
                "bag_id": "bag_demo_checked",
                "item_id": by_query["drone"]["item_id"],
                "qty": 1,
            },
            {
                "bag_id": "bag_demo_carry",
                "item_id": by_query["120ml liquid"]["item_id"],
                "qty": 1,
                "unit_value": 120.0,
            },
            {
                "bag_id": "bag_demo_carry",
                "item_id": by_query["power bank"]["item_id"],
                "qty": 1,
                "unit_value": 74.0,
            },
            {
                "bag_id": "bag_demo_carry",
                "item_id": by_query["prescription painkiller"]["item_id"],
                "qty": 1,
            },
        ]

        setup_result = setup_trip_baggage(conn, itinerary, traveler, bags, packed_items)
        before = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])

        units_by_item = {
            u["item_id"]: u["packed_unit_id"] for u in setup_result["packed_units_created"]
        }
        split_battery = apply_split_pack(
            conn,
            mode="split",
            packed_unit_id=units_by_item[by_query["drone"]["item_id"]],
            target_bag_id="bag_demo_carry",
            component_id="comp_drone_mini_battery_18wh",
            split_qty=1,
        )
        move_liquid = apply_split_pack(
            conn,
            mode="move",
            packed_unit_id=units_by_item[by_query["120ml liquid"]["item_id"]],
            target_bag_id="bag_demo_checked",
        )

        after = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])
        return {
            "db_path": str(db_path),
            "itinerary_id": itinerary["id"],
            "before_overall": before["overall_action"],
            "before_decisions_count": len(before["decisions"]),
            "split_battery": split_battery,
            "move_liquid": move_liquid,
            "after_overall": after["overall_action"],
            "after_decisions_count": len(after["decisions"]),
            "after_decisions": after["decisions"],
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run PackSafe minimal CLI compliance demo.")
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to PackSafe .rl store (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON payload.")
    args = parser.parse_args(argv)

    result = run_demo(args.db)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("=== PackSafe CLI Compliance Demo ===")
        print(f"Store           : {result['db_path']}")
        print(f"Itinerary       : {result['itinerary_id']}")
        print(
            f"Before SplitPack: {result['before_overall']} "
            f"({result['before_decisions_count']} decisions)"
        )
        print(
            f"Split Battery   : {result['split_battery']['mode']} -> "
            f"{result['split_battery']['target_bag_id']} "
            f"(unit={result['split_battery'].get('child_packed_unit_id')})"
        )
        print(
            f"Move Liquid     : {result['move_liquid']['mode']} -> "
            f"{result['move_liquid']['target_bag_id']} "
            f"(unit={result['move_liquid']['packed_unit_id']})"
        )
        print(
            f"After SplitPack : {result['after_overall']} "
            f"({result['after_decisions_count']} decisions)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
