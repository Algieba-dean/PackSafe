"""Tests for cross-item/cross-bag graph constraints (REQUIRES, INCOMPATIBLE_WITH, cross-bag aggregation)
and multi-step transactional rollback solver behavior."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)
from src.engine.engine import run_query

SEED_DB = Path("store/packsafe.seed.rl")


class TestGraphConstraints(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_constraints.rl"
        shutil.copy2(SEED_DB, self.db_path)
        self.conn = open_store(self.db_path)

    def tearDown(self) -> None:
        self.conn.close()
        self.tmpdir.cleanup()

    def test_incompatible_with_aerosol_and_powerbank_same_bag(self) -> None:
        """Aerosol spray co-packed in carry-on with lithium power bank triggers INCOMPATIBLE_WITH ban."""
        setup_trip_baggage(
            self.conn,
            itinerary={
                "id": "itin_inc_1",
                "name": "PEK -> SIN",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "SQ801",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "SQ",
                    }
                ],
            },
            traveler={"id": "trav_inc_1", "name": "Constraint Traveler"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[
                {
                    "packed_unit_id": "pu_aero",
                    "bag_id": "bag_carry",
                    "item_id": "aerosol_deodorant_150ml",
                    "qty": 1,
                    "unit_value": 150.0,
                },
                {
                    "packed_unit_id": "pu_pb",
                    "bag_id": "bag_carry",
                    "item_id": "pb_20000mah_65w",
                    "qty": 1,
                    "unit_value": 74.0,
                },
            ],
        )

        rep = check_itinerary_compliance(self.conn, "itin_inc_1", "trav_inc_1")
        self.assertEqual(rep["overall_action"], "ban")
        self.assertGreaterEqual(len(rep["bag_constraint_violations"]), 1)
        self.assertTrue(
            any(e["edge_type"] == "INCOMPATIBLE_WITH" for e in rep["decisive_edges"])
        )

        # Solver moves aerosol to checked -> both LAG (>100ml) and INCOMPATIBLE_WITH are resolved!
        fix = solve_minimal_packing_fix(
            self.conn, "itin_inc_1", "trav_inc_1", allow_drop=False, apply=True
        )
        self.assertTrue(fix["found"])
        self.assertEqual(fix["after_overall_action"], "allow")
        self.assertTrue(fix["verified_via_rollback"])
        self.assertEqual(len(fix["steps"]), 1)
        self.assertEqual(fix["steps"][0]["mode"], "move")
        self.assertEqual(fix["steps"][0]["packed_unit_id"], "pu_aero")
        self.assertEqual(fix["steps"][0]["target_bag_type"], "checked")

    def test_depth2_drone_split_avoids_incompatible_aerosol_in_carryon(self) -> None:
        """Drone in checked + aerosol (80ml) in carry-on:
        1-step split puts drone battery into carry-on -> triggers INCOMPATIBLE_WITH with aerosol!
        Solver must find 2-step global fix via Relate rollback: move aerosol to checked + split battery to carry-on."""
        setup_trip_baggage(
            self.conn,
            itinerary={
                "id": "itin_d2_1",
                "name": "PEK -> NRT",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "NH956",
                        "origin": "PEK",
                        "destination": "NRT",
                        "airline": "NH",
                    }
                ],
            },
            traveler={"id": "trav_d2_1", "name": "Depth2 Traveler"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[
                {
                    "packed_unit_id": "pu_drone",
                    "bag_id": "bag_checked",
                    "item_id": "drone_dji_mini",
                    "qty": 1,
                },
                {
                    "packed_unit_id": "pu_aero",
                    "bag_id": "bag_carry",
                    "item_id": "aerosol_deodorant_150ml",
                    "qty": 1,
                    "unit_value": 80.0,
                },
            ],
        )

        # Verify naive 1-step split causes INCOMPATIBLE_WITH in carry_on
        before_rep = check_itinerary_compliance(self.conn, "itin_d2_1", "trav_d2_1")
        self.assertEqual(before_rep["overall_action"], "ban")

        fix = solve_minimal_packing_fix(
            self.conn, "itin_d2_1", "trav_d2_1", max_depth=2, allow_drop=False, apply=True
        )
        self.assertTrue(fix["found"])
        self.assertEqual(fix["after_overall_action"], "allow")
        self.assertEqual(len(fix["steps"]), 2)
        modes = {s["mode"] for s in fix["steps"]}
        self.assertEqual(modes, {"split", "move"})

        after_rep = check_itinerary_compliance(self.conn, "itin_d2_1", "trav_d2_1")
        self.assertEqual(after_rep["overall_action"], "allow")
        self.assertEqual(after_rep["bag_constraint_violations"], [])
        self.assertEqual(after_rep["requires_violations"], [])

    def test_requires_edge_flags_inoperable_drone_when_battery_dropped(self) -> None:
        """Splitting drone battery then dropping the detached battery triggers REQUIRES violation."""
        setup_trip_baggage(
            self.conn,
            itinerary={
                "id": "itin_req_1",
                "name": "PEK -> NRT",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "NH956",
                        "origin": "PEK",
                        "destination": "NRT",
                        "airline": "NH",
                    }
                ],
            },
            traveler={"id": "trav_req_1", "name": "Requires Traveler"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[
                {
                    "packed_unit_id": "pu_drone",
                    "bag_id": "bag_checked",
                    "item_id": "drone_dji_mini",
                    "qty": 1,
                }
            ],
        )

        split_res = apply_split_pack(
            self.conn,
            mode="split",
            packed_unit_id="pu_drone",
            target_bag_id="bag_carry",
            component_id="comp_drone_mini_battery_18wh",
            split_qty=1,
        )
        self.assertEqual(split_res["status"], "ok")
        child_id = split_res["child_packed_unit_id"]

        # With battery split into carry_on, drone still has its battery -> no REQUIRES violation
        rep_split = check_itinerary_compliance(self.conn, "itin_req_1", "trav_req_1")
        self.assertEqual(rep_split["overall_action"], "allow")
        self.assertEqual(rep_split["requires_violations"], [])

        # Now drop the detached battery -> REQUIRES violation fires!
        run_query(self.conn, "execute_drop_packed_unit", {"packed_unit_id": child_id})
        self.conn.commit()
        rep_dropped = check_itinerary_compliance(self.conn, "itin_req_1", "trav_req_1")
        self.assertGreaterEqual(len(rep_dropped["requires_violations"]), 1)
        self.assertEqual(
            rep_dropped["requires_violations"][0]["item_id"], "drone_dji_mini"
        )
        self.assertTrue(
            any(e["edge_type"] == "REQUIRES" for e in rep_dropped["decisive_edges"])
        )

    def test_cross_bag_aggregation_across_two_carryon_bags(self) -> None:
        """Two carry-on bags owned by the same traveler aggregate per_leg_person limits."""
        setup_trip_baggage(
            self.conn,
            itinerary={
                "id": "itin_agg_1",
                "name": "PEK -> NRT",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "NH956",
                        "origin": "PEK",
                        "destination": "NRT",
                        "airline": "NH",
                    }
                ],
            },
            traveler={"id": "trav_agg_1", "name": "Multi-Bag Traveler"},
            bags=[
                {"id": "bag_carry_1", "bag_type": "carry_on"},
                {"id": "bag_carry_2", "bag_type": "carry_on"},
            ],
            items=[
                {
                    "packed_unit_id": "pu_pb_1",
                    "bag_id": "bag_carry_1",
                    "item_id": "pb_30000mah_111wh",
                    "qty": 2,
                    "unit_value": 111.0,
                },
                {
                    "packed_unit_id": "pu_pb_2",
                    "bag_id": "bag_carry_2",
                    "item_id": "pb_30000mah_111wh",
                    "qty": 1,
                    "unit_value": 111.0,
                },
            ],
        )

        rep = check_itinerary_compliance(self.conn, "itin_agg_1", "trav_agg_1")
        self.assertEqual(rep["overall_action"], "ban")
        self.assertGreaterEqual(len(rep["aggregation_violations"]), 1)
        self.assertEqual(rep["aggregation_violations"][0]["total_qty"], 3)


if __name__ == "__main__":
    unittest.main()
