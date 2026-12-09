"""Deterministic preload script for PackSafe demo cartridge (store/packsafe.rl)."""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

from src.engine import (
    apply_split_pack,
    open_store,
    register_rule_with_evidence,
    reset_session,
    setup_trip_baggage,
)


DEFAULT_SEED_PATH = Path("store/packsafe.seed.rl")
DEFAULT_DEMO_PATH = Path("store/packsafe.rl")


def preload_demo(
    seed_path: Path = DEFAULT_SEED_PATH,
    output_path: Path = DEFAULT_DEMO_PATH,
) -> dict[str, Any]:
    """Clone seed .rl store and populate deterministic demo state via src.engine APIs."""
    t0 = time.perf_counter()
    if not seed_path.exists():
        raise FileNotFoundError(f"Seed database not found: {seed_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed_path, output_path)

    conn = open_store(output_path)
    try:
        reset_session(conn)

        itinerary = {
            "id": "itin_demo_pek_sin_lhr",
            "name": "Beijing (PEK) -> Singapore (SIN) -> London (LHR)",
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
        traveler = {
            "id": "trav_demo",
            "name": "Demo Traveler",
            "residency_status": "non_uk_resident",
            "prescription_origin": "foreign_prescriber",
        }
        bags = [
            {"id": "bag_demo_carry", "bag_type": "carry_on"},
            {"id": "bag_demo_checked", "bag_type": "checked"},
        ]
        packed_items = [
            {
                "packed_unit_id": "demo_pu_spare_bat",
                "bag_id": "bag_demo_checked",
                "item_id": "spare_drone_bat_77wh",
                "qty": 1,
                "unit_value": 77.0,
            },
            {
                "packed_unit_id": "demo_pu_drone",
                "bag_id": "bag_demo_carry",
                "item_id": "drone_dji_mini",
                "qty": 1,
            },
            {
                "packed_unit_id": "demo_pu_powerbank",
                "bag_id": "bag_demo_carry",
                "item_id": "power_bank_20000",
                "qty": 1,
                "unit_value": 74.0,
            },
            {
                "packed_unit_id": "demo_pu_shampoo",
                "bag_id": "bag_demo_carry",
                "item_id": "shampoo_120ml",
                "qty": 1,
                "unit_value": 120.0,
            },
            {
                "packed_unit_id": "demo_pu_meds",
                "bag_id": "bag_demo_carry",
                "item_id": "controlled_painkiller",
                "qty": 1,
                "unit_value": 14.0,
                "drug_schedule": "schedule_2",
                "substance_class": "controlled_psychotropic",
            },
        ]

        setup_result = setup_trip_baggage(
            conn,
            itinerary=itinerary,
            traveler=traveler,
            bags=bags,
            items=packed_items,
        )

        split_result = apply_split_pack(
            conn,
            mode="split",
            packed_unit_id="demo_pu_drone",
            target_bag_id="bag_demo_carry",
            component_id="comp_drone_mini_battery_18wh",
            split_qty=1,
        )
        if split_result.get("status") != "ok":
            raise RuntimeError(f"Demo Split-Pack failed: {split_result}")

        advisory_rule = register_rule_with_evidence(
            conn,
            evidence={
                "source_url": "https://example.invalid/synthetic-battery-candidate",
                "quote": "Synthetic example only: a traveler asks about spare battery screening. This is not a reported event.",
            },
            verify=False,
            rule_spec={
                "id": "learned_adv_sq_li_forum",
                "jurisdiction_code": "SQ",
                "enforces_scope": "security_airside",
                "reg_category": "lithium_battery",
                "placement": "carry_on",
                "agg_scope": "per_leg_person",
                "min_val": 50.0,
                "max_val": 100.0,
                "is_catch_all": False,
                "action": "allow",
                "notes": "Synthetic unverified advisory for demonstration only; not a reported event.",
            },
        )

        synthetic_candidate = register_rule_with_evidence(
            conn,
            evidence={
                "source_url": "https://example.invalid/synthetic-liquid-candidate",
                "quote": "Synthetic example only: a traveler asks about a medical liquid exception. This is not an airline policy.",
                "effective_date": "Unknown",
            },
            verify=False,
            rule_spec={
                "id": "learned_exc_sq_medical_liquid",
                "jurisdiction_code": "SQ",
                "enforces_scope": "security_airside",
                "reg_category": "liquid_aerosol_gel",
                "placement": "carry_on",
                "agg_scope": "per_leg_bag",
                "min_val": 200.0,
                "max_val": 500.0,
                "is_catch_all": False,
                "action": "airline_approval",
                "notes": "Synthetic unverified candidate for demonstration only; not an airline policy.",
            },
        )
    finally:
        conn.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "status": "ok",
        "seed_path": str(seed_path),
        "output_path": str(output_path),
        "elapsed_ms": elapsed_ms,
        "itinerary_id": itinerary["id"],
        "packed_units_created": len(setup_result["packed_units_created"]),
        "split_pack": split_result,
        "learned_rules": [advisory_rule, synthetic_candidate],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministically preload store/packsafe.rl from store/packsafe.seed.rl."
    )
    parser.add_argument(
        "--seed",
        type=Path,
        default=DEFAULT_SEED_PATH,
        help=f"Path to seed .rl store (default: {DEFAULT_SEED_PATH})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_DEMO_PATH,
        help=f"Path to output demo .rl store (default: {DEFAULT_DEMO_PATH})",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON summary.")
    args = parser.parse_args(argv)

    summary = preload_demo(seed_path=args.seed, output_path=args.output)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Preloaded {summary['output_path']} from {summary['seed_path']} "
            f"in {summary['elapsed_ms']} ms (itinerary={summary['itinerary_id']})."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
