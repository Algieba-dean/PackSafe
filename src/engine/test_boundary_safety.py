"""Boundary safety tests: SUB_UNIT_OF cycle guard, transaction ROLLBACK recovery,
and read-only database write protection."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    register_rule_with_evidence,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)
from src.engine.db import run_query

SEED_DB = Path("store/packsafe.seed.rl")


@pytest.fixture()
def temp_db_path(tmp_path: Path) -> Path:
    db_file = tmp_path / "boundary_packsafe.rl"
    shutil.copy2(SEED_DB, db_file)
    return db_file


def test_sub_unit_of_cycle_prevention(temp_db_path: Path) -> None:
    """Splitting an already-detached SUB_UNIT_OF child must be rejected cleanly,
    and check_sub_unit_cycle must detect any ancestor chain."""
    conn = open_store(temp_db_path)
    try:
        setup_trip_baggage(
            conn,
            itinerary={
                "id": "itin_cyc",
                "name": "PEK -> SIN",
                "legs": [
                    {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
                ],
                "transits": [],
            },
            traveler={"id": "trav_cyc", "name": "Cycle Guard"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[
                {"packed_unit_id": "pu_drone", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1}
            ],
        )

        # First split: detach battery from drone into carry-on -> OK
        res1 = apply_split_pack(
            conn,
            mode="split",
            packed_unit_id="pu_drone",
            target_bag_id="bag_carry",
            component_id="comp_drone_mini_battery_18wh",
            split_qty=1,
        )
        assert res1["status"] == "ok"
        child_id = res1["child_packed_unit_id"]

        # Verify check_sub_unit_cycle reports pu_drone as ancestor of child_id
        cyc_rows = run_query(conn, "check_sub_unit_cycle", {"packed_unit_id": child_id})
        assert cyc_rows[0]["ancestor_ids"] == ["pu_drone"]

        # Attempt to split the detached child again -> must fail with status="error"
        res2 = apply_split_pack(
            conn,
            mode="split",
            packed_unit_id=child_id,
            target_bag_id="bag_checked",
            component_id="comp_drone_mini_battery_18wh",
            split_qty=1,
        )
        assert res2["status"] == "error"
        assert "SUB_UNIT_OF" in res2["error"]
    finally:
        conn.close()


def test_transaction_rollback_exception_recovery(temp_db_path: Path) -> None:
    """When an exception occurs mid-transaction (autocommit=False), conn.rollback()
    must restore the exact pre-transaction graph state without partial writes."""
    conn = open_store(temp_db_path)
    try:
        setup_trip_baggage(
            conn,
            itinerary={
                "id": "itin_rb",
                "name": "PEK -> SIN",
                "legs": [
                    {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
                ],
                "transits": [],
            },
            traveler={"id": "trav_rb", "name": "Rollback Traveler"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[
                {"packed_unit_id": "pu_pb", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0}
            ],
        )

        before = check_itinerary_compliance(conn, "itin_rb", "trav_rb")
        assert before["overall_action"] == "ban"

        # Simulate a multi-step transaction that mutates the graph and then raises
        conn.autocommit = False
        try:
            run_query(
                conn,
                "execute_move_packed_unit",
                {"packed_unit_id": "pu_pb", "target_bag_id": "bag_carry"},
            )
            # Inside the uncommitted transaction, compliance temporarily flips to allow
            mid = check_itinerary_compliance(conn, "itin_rb", "trav_rb")
            assert mid["overall_action"] == "allow"
            raise RuntimeError("Simulated mid-transaction crash")
        except RuntimeError:
            conn.rollback()
        finally:
            conn.autocommit = True

        # After rollback, the graph must be back to its exact pre-transaction state (ban)
        after = check_itinerary_compliance(conn, "itin_rb", "trav_rb")
        assert after["overall_action"] == "ban"

        # And solve_minimal_packing_fix(apply=False) must also leave state intact
        plan = solve_minimal_packing_fix(conn, "itin_rb", "trav_rb", apply=False)
        assert plan["found"] is True and plan["verified_via_rollback"] is True
        assert check_itinerary_compliance(conn, "itin_rb", "trav_rb")["overall_action"] == "ban"
    finally:
        conn.close()


def test_readonly_db_write_protection(temp_db_path: Path) -> None:
    """Opening a store with read_only=True must reject write mutations without
    modifying the underlying .rl file."""
    before_bytes = temp_db_path.read_bytes()
    ro_conn = open_store(temp_db_path, read_only=True)
    try:
        # Read queries succeed on read_only=True
        rows = list(ro_conn.execute("MATCH (r:RuleTier) RETURN count(r) AS c"))
        assert rows[0]["c"] >= 167

        # Write mutation must raise an exception on read_only=True
        with pytest.raises(Exception):
            register_rule_with_evidence(
                ro_conn,
                evidence={
                    "source_url": "https://example.com/ro-test",
                    "quote": "Should not write to read-only store.",
                    "effective_date": "2026-12-08",
                },
                verify=False,
                rule_spec={
                    "jurisdiction_code": "SQ",
                    "reg_category": "lithium_battery",
                    "enforces_scope": "security_airside",
                    "placement": "carry_on",
                    "agg_scope": "per_leg_person",
                    "min_val": 0.0,
                    "max_val": 100.0,
                    "action": "ban",
                },
            )
    finally:
        ro_conn.close()

    after_bytes = temp_db_path.read_bytes()
    assert before_bytes == after_bytes
