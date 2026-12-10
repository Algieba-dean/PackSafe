"""Tests for cross-item/cross-bag graph constraints (REQUIRES, INCOMPATIBLE_WITH, cross-bag aggregation)
and multi-step transactional rollback solver behavior."""

from __future__ import annotations

import shutil
import tempfile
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


class TestGraphConstraints:
    def setup_method(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_constraints.rl"
        shutil.copy2(SEED_DB, self.db_path)
        self.conn = open_store(self.db_path)

    def teardown_method(self) -> None:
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
                    "unit_value": 80.0,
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

        # Unbacked aerosol + power bank co-pack must NOT emit an official ban
        rep_unbacked = check_itinerary_compliance(self.conn, "itin_inc_1", "trav_inc_1")
        assert rep_unbacked["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert rep_unbacked["bag_constraint_violations"] == []

        # Explicit user_preference INCOMPATIBLE_WITH -> packing_preference_conflict advisory (not ban)
        self.conn.execute(
            "MATCH (i:Item {id: 'aerosol_deodorant_150ml'}), (rc:RegCategory {code: 'lithium_battery'}) "
            "MERGE (i)-[inc:INCOMPATIBLE_WITH]->(rc) "
            "SET inc.constraint_type = 'user_preference', inc.reason = 'Traveler preference: keep spray away from battery.'"
        )
        self.conn.commit()
        rep_pref = check_itinerary_compliance(self.conn, "itin_inc_1", "trav_inc_1")
        assert rep_pref["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert rep_pref["bag_constraint_violations"] == []
        assert any(a["action"] == "packing_preference_conflict" for a in rep_pref["bag_constraint_advisories"])

        # Explicit official_rule INCOMPATIBLE_WITH with evidence fields -> emits ban and solver resolves in 1 move
        self.conn.execute(
            "MATCH (i:Item {id: 'aerosol_deodorant_150ml'})-[inc:INCOMPATIBLE_WITH]->(rc:RegCategory {code: 'lithium_battery'}) "
            "SET inc.constraint_type = 'official_rule', inc.evidence_id = 'ev_test_inc', "
            "inc.source_url = 'https://example.invalid/rule', inc.jurisdiction_code = 'IATA', "
            "inc.effective_date = '2026-01-01', inc.reason = 'Backed official co-pack prohibition.'"
        )
        self.conn.commit()
        rep = check_itinerary_compliance(self.conn, "itin_inc_1", "trav_inc_1")
        assert rep["overall_action"] == "ban"
        assert len(rep["bag_constraint_violations"]) >= 1
        assert any(e["edge_type"] == "INCOMPATIBLE_WITH" for e in rep["decisive_edges"])

        fix = solve_minimal_packing_fix(
            self.conn, "itin_inc_1", "trav_inc_1", allow_drop=False, apply=True
        )
        assert not fix["found"] and fix["applied"]
        assert fix["after_overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert fix["verified_via_rollback"]
        assert len(fix["steps"]) == 1
        assert fix["steps"][0]["mode"] == "move"
        assert fix["steps"][0]["packed_unit_id"] == "pu_aero"
        assert fix["steps"][0]["target_bag_type"] == "checked"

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
                        "flight_no": "SQ-test",
                        "origin": "PEK",
                        "destination": "NRT",
                        "airline": "SQ",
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
                    "item_id": "spare_drone_bat_77wh",
                    "qty": 1,
                    "unit_value": 77.0,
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

        # Register an explicit backed official_rule INCOMPATIBLE_WITH edge to test depth-2 solver conflict avoidance
        self.conn.execute(
            "MATCH (i:Item {id: 'aerosol_deodorant_150ml'}), (rc:RegCategory {code: 'lithium_battery'}) "
            "MERGE (i)-[inc:INCOMPATIBLE_WITH]->(rc) "
            "SET inc.constraint_type = 'official_rule', inc.evidence_id = 'ev_test_d2', "
            "inc.source_url = 'https://example.invalid/d2', inc.jurisdiction_code = 'IATA', "
            "inc.effective_date = '2026-01-01', inc.reason = 'Backed official co-pack prohibition.'"
        )
        self.conn.commit()
        before_rep = check_itinerary_compliance(self.conn, "itin_d2_1", "trav_d2_1")
        assert before_rep["overall_action"] == "ban"

        fix = solve_minimal_packing_fix(
            self.conn, "itin_d2_1", "trav_d2_1", max_depth=2, allow_drop=False, apply=True
        )
        assert not fix["found"] and fix["applied"]
        assert fix["after_overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert len(fix["steps"]) == 2
        modes = {s["mode"] for s in fix["steps"]}
        assert modes == {"move"}

        after_rep = check_itinerary_compliance(self.conn, "itin_d2_1", "trav_d2_1")
        assert after_rep["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert after_rep["bag_constraint_violations"] == []
        assert after_rep["requires_violations"] == []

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
        assert split_res["status"] == "ok"
        child_id = split_res["child_packed_unit_id"]

        # With battery split into carry_on, drone still has its battery -> no REQUIRES violation
        rep_split = check_itinerary_compliance(self.conn, "itin_req_1", "trav_req_1")
        assert rep_split["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert rep_split["requires_violations"] == []

        # Now drop the detached battery -> REQUIRES violation fires!
        run_query(self.conn, "execute_drop_packed_unit", {"packed_unit_id": child_id})
        self.conn.commit()
        rep_dropped = check_itinerary_compliance(self.conn, "itin_req_1", "trav_req_1")
        assert len(rep_dropped["requires_violations"]) >= 1
        assert rep_dropped["requires_violations"][0]["item_id"] == "drone_dji_mini"
        assert any(e["edge_type"] == "REQUIRES" for e in rep_dropped["decisive_edges"])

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
                        "flight_no": "SQ-test",
                        "origin": "PEK",
                        "destination": "NRT",
                        "airline": "SQ",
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
        assert rep["overall_action"] == "ban"
        assert len(rep["aggregation_violations"]) >= 1
        assert rep["aggregation_violations"][0]["total_qty"] == 3

    def test_schema_cypher_constraints_active(self) -> None:
        """Verify schema.cypher exists and all declared constraints are active in the store."""
        import re

        schema_path = Path("schema.cypher")
        assert schema_path.exists(), "schema.cypher must exist at repository root"
        schema_text = schema_path.read_text(encoding="utf-8")
        declared = set(re.findall(r"CREATE CONSTRAINT\s+([a-zA-Z0-9_]+)\s+IF NOT EXISTS", schema_text))
        assert len(declared) >= 20

        active_rows = list(self.conn.execute("SHOW CONSTRAINTS"))
        active_names = {str(r.get("name")) for r in active_rows if r.get("name")}
        missing = declared - active_names
        assert not missing, f"Constraints from schema.cypher missing in store: {sorted(missing)}"

    def test_ontology_constraints_reject_invalid_evidence_and_enforces(self) -> None:
        """Verify schema.cypher NOT NULL / NODE KEY constraints reject invalid ontology writes."""
        import pytest
        import relate

        with pytest.raises(relate.exceptions.IntegrityError):
            self.conn.execute(
                "CREATE (ev:Evidence {id: 'ev_bad_1', source_url: 'https://example.com', quote: 'Missing tier'})"
            )
        self.conn.rollback()

        with pytest.raises(relate.exceptions.IntegrityError):
            self.conn.execute(
                "MATCH (j:RegBody {code: 'IATA'}), (rc:RegCategory {code: 'lithium_battery'}) "
                "CREATE (r:RuleTier {id: 'r_bad_1', placement: 'carry_on', action: 'allow'}), "
                "(j)-[:ENFORCES]->(r), (r)-[:APPLIES_TO]->(rc)"
            )
        self.conn.rollback()
