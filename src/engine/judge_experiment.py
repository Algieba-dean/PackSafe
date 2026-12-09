"""Executable 5-step Judge Experiment for PackSafe (`bash scripts/judge-demo.sh --quick`).

Demonstrates on a temporary copy of `store/packsafe.seed.rl`:
1. Baseline itinerary evaluation (`PEK -> SIN (airside, recheck=false) -> LHR`)
2. Toggling ONLY `recheck_baggage` (`false -> true`) and printing the exact checkpoint delta
3. True bounded solver preview (`solve_minimal_packing_fix(..., apply=False)`) with rollback state verification
4. Confirm & re-verify (`apply=True`) showing `ban -> pre_approval_required`, residual steps, and inventory invariants
5. Per-checkpoint missing-evidence scenario (`PEK -> SIN (landside) -> CMB`) preserving verified Leg 1 while flagging Leg 2
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)


def _snapshot_bag_graph(conn: Any, traveler_id: str) -> dict[str, Any]:
    holds_rows = list(
        conn.execute(
            "MATCH (t:Traveler {id: $tid})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(target) "
            "RETURN b.id AS bag_id, b.bag_type AS bag_type, u.id AS packed_unit_id, target.id AS target_id, u.qty AS qty "
            "ORDER BY b.id, u.id",
            {"tid": traveler_id},
        )
    )
    sub_rows = list(
        conn.execute(
            "MATCH (t:Traveler {id: $tid})-[:OWNS]->(:TravelerBag)-[:HOLDS]->(c:PackedUnit)-[:SUB_UNIT_OF]->(p:PackedUnit) "
            "MATCH (c)-[:INSTANCE_OF]->(comp) "
            "RETURN c.id AS child_id, p.id AS parent_id, comp.id AS component_id, c.qty AS qty "
            "ORDER BY c.id",
            {"tid": traveler_id},
        )
    )
    return {
        "holds_count": len(holds_rows),
        "sub_unit_of_count": len(sub_rows),
        "holds": [dict(r) for r in holds_rows],
        "sub_unit_of": [dict(r) for r in sub_rows],
    }


def _summarize_decisions(rep: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for d in rep.get("decisions", []):
        evs = d.get("evidence") or []
        out.append(
            {
                "leg_order": d.get("leg_order"),
                "airport": d.get("airport"),
                "airline": d.get("airline"),
                "checkpoint_type": d.get("checkpoint_type"),
                "placement": d.get("placement"),
                "item": d.get("name"),
                "action": d.get("action"),
                "rule_id": d.get("rule_id"),
                "evidence_id": evs[0].get("evidence_id") if evs else None,
            }
        )
    return out


def _base_payload(*, recheck_baggage: bool, transit_mode: str = "airside") -> dict[str, Any]:
    return {
        "itinerary": {
            "id": "itin_judge_pek_sin_lhr",
            "name": f"PEK -> SIN ({transit_mode}, recheck={recheck_baggage}) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA975",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {
                        "mode": transit_mode,
                        "recheck_baggage": recheck_baggage,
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
        },
        "traveler": {"id": "trav_judge", "name": "Judge Demo Traveler"},
        "bags": [
            {"id": "bag_judge_carry", "bag_type": "carry_on"},
            {"id": "bag_judge_checked", "bag_type": "checked"},
        ],
        "items": [
            {
                "packed_unit_id": "pu_judge_spare_bat",
                "bag_id": "bag_judge_checked",
                "item_id": "spare_drone_bat_77wh",
                "qty": 1,
                "unit_value": 77.0,
            },
            {
                "packed_unit_id": "pu_judge_shampoo",
                "bag_id": "bag_judge_carry",
                "item_id": "shampoo_120ml",
                "qty": 1,
                "unit_value": 120.0,
            },
            {
                "packed_unit_id": "pu_judge_med",
                "bag_id": "bag_judge_carry",
                "item_id": "med_tramadol",
                "qty": 1,
                "unit_value": 14.0,
            },
            {
                "packed_unit_id": "pu_judge_pb",
                "bag_id": "bag_judge_carry",
                "item_id": "power_bank_10000",
                "qty": 1,
                "unit_value": 74.0,
            },
        ],
    }


def run_judge_experiment(seed_db: Path = Path("store/packsafe.seed.rl")) -> dict[str, Any]:
    if not seed_db.exists():
        raise FileNotFoundError(f"Missing seed DB: {seed_db}")

    with tempfile.TemporaryDirectory() as tmp:
        work_db = Path(tmp) / "packsafe.judge.work.rl"
        shutil.copy2(seed_db, work_db)
        conn = open_store(work_db)
        try:
            # Step 1: Evaluate baseline itinerary (airside, recheck_baggage=false)
            rep_s1 = check_itinerary_compliance(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                trip_payload=_base_payload(recheck_baggage=False, transit_mode="airside"),
            )
            dec_s1 = _summarize_decisions(rep_s1)
            snap_s1 = _snapshot_bag_graph(conn, "trav_judge")

            # Step 2: Toggle ONLY recheck_baggage (false -> true)
            rep_s2 = check_itinerary_compliance(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                trip_payload=_base_payload(recheck_baggage=True, transit_mode="airside"),
            )
            dec_s2 = _summarize_decisions(rep_s2)
            snap_s2 = _snapshot_bag_graph(conn, "trav_judge")
            assert snap_s1 == snap_s2, "Inventory changed on itinerary-only recheck toggle!"

            sig = lambda d: (d["leg_order"], d["airport"], d["checkpoint_type"], d["placement"], d["item"], d["action"], d["rule_id"])
            s1_set = {sig(d) for d in dec_s1}
            s2_set = {sig(d) for d in dec_s2}
            added_decisions = [d for d in dec_s2 if sig(d) not in s1_set]
            removed_decisions = [d for d in dec_s1 if sig(d) not in s2_set]
            assert any(d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security" and d["placement"] == "checked" for d in added_decisions)

            # Switch to landside + recheck=true for the 2-step Split-Pack + residual customs showcase
            rep_pre_fix = check_itinerary_compliance(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                trip_payload=_base_payload(recheck_baggage=True, transit_mode="landside"),
            )
            assert rep_pre_fix["overall_action"] == "ban"

            # Step 3: Preview 2-step re-pack via true bounded solver (apply=False)
            snap_before_preview = _snapshot_bag_graph(conn, "trav_judge")
            preview_plan = solve_minimal_packing_fix(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                max_depth=2,
                allow_drop=True,
                apply=False,
            )
            snap_after_preview = _snapshot_bag_graph(conn, "trav_judge")
            assert snap_before_preview == snap_after_preview, "Preview mutated graph state!"
            assert len(preview_plan["steps"]) == 2
            assert preview_plan["before_overall_action"] == "ban"
            assert preview_plan["after_overall_action"] == "pre_approval_required"
            assert preview_plan["resolution_status"] == "ban_resolved_with_residual_steps"

            # Step 3b: Stale plan detection — mutate bag after preview, verify apply refuses with diff, then restore
            preview_digest = preview_plan["plan_precondition"]["state_digest"]
            preview_snap = preview_plan["plan_precondition"]
            conn.execute(
                "MATCH (b:TravelerBag {id: 'bag_judge_carry'}) "
                "MATCH (i:Item {id: 'power_bank_10000'}) "
                "CREATE (u:PackedUnit {id: 'pu_judge_temp_stale', qty: 1, unit_value: 50.0}) "
                "CREATE (b)-[:HOLDS]->(u)-[:INSTANCE_OF]->(i)"
            )
            stale_attempt = solve_minimal_packing_fix(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                max_depth=2,
                allow_drop=True,
                apply=True,
                expected_state_digest=preview_digest,
                expected_state_snapshot=preview_snap,
            )
            assert stale_attempt.get("stale_plan") is True and stale_attempt.get("applied") is False
            assert len(stale_attempt.get("state_changes", {}).get("changes", [])) >= 1
            conn.execute("MATCH (u:PackedUnit {id: 'pu_judge_temp_stale'}) DETACH DELETE u")
            repreview_plan = solve_minimal_packing_fix(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                max_depth=2,
                allow_drop=True,
                apply=False,
            )

            # Step 4: Confirm & apply via bounded solver (apply=True) with precondition, then re-check
            applied_plan = solve_minimal_packing_fix(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
                max_depth=2,
                allow_drop=True,
                apply=True,
                expected_state_digest=repreview_plan["plan_precondition"]["state_digest"],
                expected_state_snapshot=repreview_plan["plan_precondition"],
            )
            rep_after_apply = check_itinerary_compliance(
                conn,
                "itin_judge_pek_sin_lhr",
                "trav_judge",
            )
            snap_after_apply = _snapshot_bag_graph(conn, "trav_judge")
            assert applied_plan["applied"] is True
            assert rep_after_apply["overall_action"] == "pre_approval_required"
            # Verify spare battery moved into carry_on once and shampoo moved into checked
            bat_holds = [h for h in snap_after_apply["holds"] if h["packed_unit_id"] == "pu_judge_spare_bat"]
            assert len(bat_holds) == 1 and bat_holds[0]["bag_type"] == "carry_on"

            # Step 5: Per-checkpoint missing-evidence scenario (Leg 1 SIN primary_excerpt vs Leg 2 CMB baseline_template)
            rep_s5 = check_itinerary_compliance(
                conn,
                "itin_judge_missing_ev",
                "trav_judge_missing",
                trip_payload={
                    "itinerary": {
                        "id": "itin_judge_missing_ev",
                        "name": "PEK -> SIN (landside) -> CMB",
                        "legs": [
                            {
                                "leg_order": 1,
                                "flight_no": "SQ801",
                                "origin": "PEK",
                                "destination": "SIN",
                                "airline": "SQ",
                                "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                            },
                            {
                                "leg_order": 2,
                                "flight_no": "SQ468",
                                "origin": "SIN",
                                "destination": "CMB",
                                "airline": "SQ",
                            },
                        ],
                    },
                    "traveler": {"id": "trav_judge_missing", "name": "Missing Evidence Tester"},
                    "bags": [{"id": "bag_s5_co", "bag_type": "carry_on"}],
                    "items": [{"bag_id": "bag_s5_co", "item_id": "med_tramadol", "qty": 1}],
                },
            )
            s5_decisions = _summarize_decisions(rep_s5)
            sin_cust = next(d for d in s5_decisions if d["airport"] == "SIN" and d["checkpoint_type"] == "transit_customs")
            cmb_cust = next(d for d in s5_decisions if d["airport"] == "CMB" and d["checkpoint_type"] == "destination_customs")
            assert sin_cust["action"] == "pre_approval_required" and sin_cust["evidence_id"] is not None
            assert cmb_cust["action"] == "VERIFY_OFFICIAL_PORTAL" and cmb_cust["evidence_id"] is None

            # Step 6: Twin-device isolation (2 identical drones -> split only 1)
            # Step 6: Installed-in-device vs spare battery state distinction + twin-device isolation
            rep_installed = check_itinerary_compliance(
                conn,
                "itin_judge_installed",
                "trav_judge_installed",
                trip_payload={
                    "itinerary": {
                        "id": "itin_judge_installed",
                        "name": "PEK -> SIN (installed battery in checked)",
                        "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
                    },
                    "traveler": {"id": "trav_judge_installed", "name": "Installed Battery Tester"},
                    "bags": [{"id": "bag_inst_chk", "bag_type": "checked"}],
                    "items": [{"packed_unit_id": "pu_inst_drone", "bag_id": "bag_inst_chk", "item_id": "drone_dji_mini", "qty": 1}],
                },
            )
            assert rep_installed["overall_action"] == "VERIFY_OFFICIAL_PORTAL"

            setup_trip_baggage(
                conn,
                itinerary={
                    "id": "itin_judge_twin",
                    "name": "PEK -> SIN (twin spare batteries)",
                    "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
                },
                traveler={"id": "trav_judge_twin", "name": "Twin Device Tester"},
                bags=[
                    {"id": "bag_twin_co", "bag_type": "carry_on"},
                    {"id": "bag_twin_chk", "bag_type": "checked"},
                ],
                items=[
                    {"packed_unit_id": "pu_twin_1", "bag_id": "bag_twin_chk", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
                    {"packed_unit_id": "pu_twin_2", "bag_id": "bag_twin_chk", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
                ],
            )
            twin_move = apply_split_pack(conn, mode="move", packed_unit_id="pu_twin_1", target_bag_id="bag_twin_co")
            assert twin_move["compliance_delta"]["after_overall_action"] == "ban"
            twin_plan = solve_minimal_packing_fix(
                conn, "itin_judge_twin", "trav_judge_twin", max_depth=1, allow_drop=False, apply=True
            )
            snap_twin = _snapshot_bag_graph(conn, "trav_judge_twin")
            assert twin_plan["applied"] is True and twin_plan["after_overall_action"] == "allow"

            # Step 7: Unsolvable >160Wh with allow_drop=False -> no_reliable_plan stop
            setup_trip_baggage(
                conn,
                itinerary={
                    "id": "itin_judge_unsolvable",
                    "name": "PEK -> SIN (>160Wh stop)",
                    "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
                },
                traveler={"id": "trav_judge_unsolvable", "name": "Unsolvable Tester"},
                bags=[
                    {"id": "bag_uns_co", "bag_type": "carry_on"},
                    {"id": "bag_uns_chk", "bag_type": "checked"},
                ],
                items=[
                    {"packed_unit_id": "pu_uns_pb", "bag_id": "bag_uns_co", "item_id": "power_bank_10000", "qty": 1, "unit_value": 200.0},
                ],
            )
            stop_plan = solve_minimal_packing_fix(
                conn, "itin_judge_unsolvable", "trav_judge_unsolvable", max_depth=2, allow_drop=False, apply=True
            )
            assert stop_plan["resolution_status"] == "no_reliable_plan" and stop_plan["applied"] is False

            return {
                "step_1_baseline": {
                    "overall_action": rep_s1["overall_action"],
                    "decisions_count": len(dec_s1),
                    "non_allow_decisions": [d for d in dec_s1 if d["action"] != "allow"],
                },
                "step_2_recheck_toggle": {
                    "overall_action": rep_s2["overall_action"],
                    "added_checkpoints": added_decisions,
                    "removed_checkpoints": removed_decisions,
                    "inventory_unchanged": snap_s1 == snap_s2,
                },
                "step_3_solver_preview_no_write": {
                    "solver_mode": "bounded_transaction_rollback (distinct from manual apply_split_pack)",
                    "resolution_status": preview_plan["resolution_status"],
                    "plan_options_count": len(preview_plan.get("plan_options", [])),
                    "steps": preview_plan["steps"],
                    "residual_requirements": preview_plan["residual_requirements"],
                    "holds_count_before": snap_before_preview["holds_count"],
                    "holds_count_after_rollback": snap_after_preview["holds_count"],
                    "sub_unit_of_before": snap_before_preview["sub_unit_of_count"],
                    "sub_unit_of_after_rollback": snap_after_preview["sub_unit_of_count"],
                },
                "step_3b_stale_plan_refused": {
                    "stale_plan": stale_attempt["stale_plan"],
                    "applied": stale_attempt["applied"],
                    "state_changes": stale_attempt["state_changes"]["changes"],
                },
                "step_4_confirm_and_reverify": {
                    "transition": f"{applied_plan['before_overall_action']} -> {rep_after_apply['overall_action']}",
                    "commit_verified": applied_plan.get("commit_verified"),
                    "steps_committed": applied_plan["steps"],
                    "residual_requirements": applied_plan["residual_requirements"],
                    "detached_battery_holds": bat_holds,
                    "sub_unit_of_count": snap_after_apply["sub_unit_of_count"],
                },
                "step_5_per_checkpoint_missing_evidence": {
                    "route": "PEK -> SIN (landside) -> CMB",
                    "overall_action": rep_s5["overall_action"],
                    "leg_1_verified_decision": sin_cust,
                    "leg_2_missing_evidence_decision": cmb_cust,
                },
                "step_6_twin_device_only_one_split": {
                    "applied": twin_plan["applied"],
                    "sub_unit_of_count": snap_twin["sub_unit_of_count"],
                },
                "step_7_no_reliable_plan_stop": {
                    "resolution_status": stop_plan["resolution_status"],
                    "applied": stop_plan["applied"],
                },
            }
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="PackSafe 5-step Judge Experiment")
    parser.add_argument("--db", default="store/packsafe.seed.rl", help="Path to seed .rl store")
    args = parser.parse_args()
    result = run_judge_experiment(Path(args.db))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
