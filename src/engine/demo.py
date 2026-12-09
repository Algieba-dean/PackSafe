"""Standalone 3-act CLI compliance demo for PackSafe (`make demo` / `python -m src.engine.demo`)."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from src.engine import DEFAULT_DB_PATH, open_store, reset_session
from src.engine.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    register_rule_with_evidence,
    resolve_items,
    setup_trip_baggage,
)


def _ensure_work_db(db_path: str | Path, seed_path: str | Path = "store/packsafe.seed.rl") -> Path:
    """Auto-copy store/packsafe.seed.rl to store/packsafe.work.rl if missing."""
    target = Path(db_path)
    if not target.exists():
        seed = Path(seed_path)
        if seed.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed, target)
        else:
            raise FileNotFoundError(
                f"Missing '{target}' and seed '{seed}'. Run 'make ingest' first."
            )
    return target


def run_demo(
    db_path: str | Path = DEFAULT_DB_PATH,
    *,
    hybrid: bool = False,
) -> dict[str, Any]:
    """Run the full 3-act PackSafe compliance, Split-Pack, and Evidence-learning demo."""
    resolved_path = _ensure_work_db(db_path)
    conn = open_store(resolved_path)
    try:
        reset_session(conn)
        # Keep demo idempotent by clearing any prior demo-specific learned rules
        conn.execute(
            "MATCH (r:RuleTier) WHERE r.id IN ['demo_rule_unverified', 'demo_rule_verified'] "
            "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) DETACH DELETE r, ev"
        )
        conn.commit()

        # ------------------------------------------------------------------
        # Act 1: Resolve structured items & evaluate multi-leg compliance
        # ------------------------------------------------------------------
        resolved = resolve_items(
            conn,
            [
                {"item_query": "spare drone battery", "qty": 1, "unit_value": 77.0},
                {"item_query": "120ml liquid", "qty": 1, "unit_value": 120.0},
                {"item_query": "power bank", "qty": 1, "unit_value": 74.0},
                {"item_query": "prescription painkiller", "qty": 1, "unit_value": 14.0},
            ],
            hybrid=hybrid,
        )

        by_query = {entry["item_query"]: entry for entry in resolved["resolved"]}
        itinerary = {
            "id": "itin_demo_pek_sin_lhr",
            "name": "Beijing -> Singapore (Landside Recheck) -> London",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA975",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {
                        "mode": "landside",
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
                "bag_id": "bag_demo_checked",
                "item_id": by_query["spare drone battery"]["item_id"],
                "qty": 1,
                "unit_value": 77.0,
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
                "unit_value": 14.0,
                "drug_schedule": "schedule_2",
            },
        ]

        setup_result = setup_trip_baggage(conn, itinerary, traveler, bags, packed_items)
        act1_before = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])

        # ------------------------------------------------------------------
        # Act 2: Transactional Pack Fix (move spare battery to carry-on + move 120ml liquid to checked)
        # ------------------------------------------------------------------
        units_by_item = {
            u["item_id"]: u["packed_unit_id"] for u in setup_result["packed_units_created"]
        }
        split_battery = apply_split_pack(
            conn,
            mode="move",
            packed_unit_id=units_by_item[by_query["spare drone battery"]["item_id"]],
            target_bag_id="bag_demo_carry",
        )
        move_liquid = apply_split_pack(
            conn,
            mode="move",
            packed_unit_id=units_by_item[by_query["120ml liquid"]["item_id"]],
            target_bag_id="bag_demo_checked",
        )
        act2_after = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])

        # ------------------------------------------------------------------
        # Act 3: Evidence-backed rule learning (unverified ADVISORY vs verified exception)
        # ------------------------------------------------------------------
        reg_unverified = register_rule_with_evidence(
            conn,
            evidence={
                "source_url": "https://community.example.org/travel-tips/sg-meds",
                "quote": "Forum users report bringing personal painkillers through Changi without checks.",
            },
            verify=False,
            rule_spec={
                "id": "demo_rule_unverified",
                "jurisdiction_code": "SG",
                "enforces_scope": "customs_landside",
                "reg_category": "controlled_medication",
                "placement": "carry_on",
                "agg_scope": "per_customs_entry",
                "is_catch_all": True,
                "action": "allow",
                "notes": "Unverified community claim (must remain ADVISORY only).",
            },
        )
        act3_unverified = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])

        reg_verified = register_rule_with_evidence(
            conn,
            evidence={
                "source_url": "https://www.hsa.gov.sg/personal-medication-approval/demo-permit",
                "quote": "Approved HSA personal medication import permit for traveler prescription.",
            },
            verify=True,
            rule_spec={
                "id": "demo_rule_verified",
                "jurisdiction_code": "SG",
                "enforces_scope": "customs_landside",
                "reg_category": "controlled_medication",
                "placement": "carry_on",
                "agg_scope": "per_customs_entry",
                "is_catch_all": True,
                "action": "allow",
                "notes": "Verified HSA permit exception for this traveler.",
            },
        )
        act3_verified = check_itinerary_compliance(conn, itinerary["id"], traveler["id"])
        sg_med_after_unverified = [
            d["action"]
            for d in act3_unverified["decisions"]
            if d.get("airport") == "SIN" and d.get("reg_category") == "controlled_medication"
        ]
        sg_med_after_verified = [
            d["action"]
            for d in act3_verified["decisions"]
            if d.get("airport") == "SIN" and d.get("reg_category") == "controlled_medication"
        ]

        return {
            "db_path": str(resolved_path),
            "itinerary_id": itinerary["id"],
            "act1_before_overall": act1_before["overall_action"],
            "act1_decisions_count": len(act1_before["decisions"]),
            "split_battery": split_battery,
            "move_liquid": move_liquid,
            "act2_after_overall": act2_after["overall_action"],
            "act2_decisions_count": len(act2_after["decisions"]),
            "act3_unverified_reg": reg_unverified,
            "act3_unverified_overall": act3_unverified["overall_action"],
            "act3_unverified_sg_med": sg_med_after_unverified[0] if sg_med_after_unverified else None,
            "act3_unverified_advisories_count": len(act3_unverified["advisories"]),
            "act3_verified_reg": reg_verified,
            "act3_verified_overall": act3_verified["overall_action"],
            "act3_verified_sg_med": sg_med_after_verified[0] if sg_med_after_verified else None,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run PackSafe 3-act CLI compliance demo.")
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to PackSafe .rl store (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Enable fastembed vector + Fulltext fusion in resolve_items.",
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON payload.")
    args = parser.parse_args(argv)

    result = run_demo(args.db, hybrid=args.hybrid)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("=== PackSafe 3-Act CLI Compliance Demo ===")
        print(f"Store                     : {result['db_path']}")
        print(f"Itinerary                 : {result['itinerary_id']}")
        print(
            f"[Act 1] Initial Check     : {result['act1_before_overall']} "
            f"({result['act1_decisions_count']} decisions)"
        )
        print(
            f"[Act 2] Split Battery     : {result['split_battery']['mode']} -> "
            f"{result['split_battery']['target_bag_id']} "
            f"(unit={result['split_battery'].get('child_packed_unit_id')}, "
            f"remaining={result['split_battery'].get('remaining_qty')})"
        )
        print(
            f"[Act 2] Move Liquid       : {result['move_liquid']['mode']} -> "
            f"{result['move_liquid']['target_bag_id']} "
            f"(unit={result['move_liquid']['packed_unit_id']})"
        )
        print(
            f"[Act 2] After Split-Pack  : {result['act2_after_overall']} "
            f"({result['act2_decisions_count']} decisions)"
        )
        print(
            f"[Act 3a] Unverified Rule  : SG_med={result['act3_unverified_sg_med']}, "
            f"overall={result['act3_unverified_overall']} "
            f"(advisories={result['act3_unverified_advisories_count']}, "
            f"override_mode={result['act3_unverified_reg']['override_mode']})"
        )
        print(
            f"[Act 3b] Verified Permit  : SG_med={result['act3_verified_sg_med']}, "
            f"overall={result['act3_verified_overall']} "
            f"(override_mode={result['act3_verified_reg']['override_mode']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
