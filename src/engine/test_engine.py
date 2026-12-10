"""Comprehensive unit and integration tests for PackSafe Core Cypher Engine."""

from __future__ import annotations

import tempfile
import pytest
from pathlib import Path

import relate

from src.engine.contracts import (
    ACTION_ADVISORY,
    ACTION_AIRLINE_APPROVAL,
    ACTION_ALLOW,
    ACTION_BAN,
    ACTION_PRE_APPROVAL_REQUIRED,
    ACTION_VERIFY_OFFICIAL_PORTAL,
)
from src.engine.db import reset_session
from src.engine.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    register_rule_with_evidence,
    resolve_items,
    setup_trip_baggage,
)


def _seed_test_graph(conn: relate.Connection) -> None:
    """Create a minimal but complete dual-domain test graph in Relate."""
    conn.execute(
        """
        CREATE
          // Jurisdictions: Geography
          (pek:Airport:Jurisdiction {code: 'PEK', name: 'Beijing Capital'}),
          (sin:Airport:Jurisdiction {code: 'SIN', name: 'Singapore Changi'}),
          (lhr:Airport:Jurisdiction {code: 'LHR', name: 'London Heathrow'}),
          (cn:Country:Jurisdiction {code: 'CN', name: 'China'}),
          (sg:Country:Jurisdiction {code: 'SG', name: 'Singapore'}),
          (uk:Country:Jurisdiction {code: 'UK', name: 'United Kingdom'}),
          (pek)-[:IN_COUNTRY]->(cn),
          (sin)-[:IN_COUNTRY]->(sg),
          (lhr)-[:IN_COUNTRY]->(uk),

          // Jurisdictions: Aviation Security
          (iata:RegBody:Jurisdiction {code: 'IATA', name: 'IATA DGR'}),
          (ca:Airline:Jurisdiction {code: 'CA', name: 'Air China'}),
          (sq:Airline:Jurisdiction {code: 'SQ', name: 'Singapore Airlines'}),
          (ba:Airline:Jurisdiction {code: 'BA', name: 'British Airways'}),
          (ca)-[:FOLLOWS_BASELINE]->(iata),
          (sq)-[:FOLLOWS_BASELINE]->(iata),
          (ba)-[:FOLLOWS_BASELINE]->(iata),

          // Regulatory Categories
          (rc_li:RegCategory {code: 'LI_BATTERY', name: 'Lithium Batteries'}),
          (rc_liq:RegCategory {code: 'LIQUID', name: 'Liquids Aerosols Gels'}),
          (rc_med:RegCategory {code: 'CONTROLLED_MED', name: 'Controlled Medication'}),
          (rc_customs:RegCategory {code: 'DUTY_GOODS', name: 'Dutiable Goods'}),

          // IATA Baseline Rules: Lithium Batteries (carry_on & checked)
          (r_iata_li_co_1:RuleTier {
            id: 'iata_li_co_0_100', placement: 'carry_on', agg_scope: 'per_leg_person',
            min_val: 0.0, max_val: 100.0, is_catch_all: false, action: 'allow',
            max_qty_per_person: 20, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'IATA 0-100Wh carry-on allowed'
          }),
          (r_iata_li_co_2:RuleTier {
            id: 'iata_li_co_100_160', placement: 'carry_on', agg_scope: 'per_leg_person',
            min_val: 100.0, max_val: 160.0, is_catch_all: false, action: 'airline_approval',
            max_qty_per_person: 2, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'IATA 100-160Wh carry-on max 2 with airline approval'
          }),
          (r_iata_li_co_3:RuleTier {
            id: 'iata_li_co_gt160', placement: 'carry_on', agg_scope: 'per_leg_person',
            min_val: 160.0, max_val: null, is_catch_all: false, action: 'ban',
            max_qty_per_person: null, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'IATA >160Wh banned'
          }),
          (r_iata_li_ch_all:RuleTier {
            id: 'iata_li_ch_ban', placement: 'checked', agg_scope: 'per_leg_bag',
            min_val: 0.0, max_val: null, is_catch_all: false, action: 'ban',
            max_qty_per_person: null, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'Loose lithium batteries banned in checked baggage'
          }),

          // SQ Airline overrides ONLY 100-160Wh carry-on to ban (leaving 0-100Wh fallback to IATA!)
          (r_sq_li_co_2:RuleTier {
            id: 'sq_li_co_100_160', placement: 'carry_on', agg_scope: 'per_leg_person',
            min_val: 100.0, max_val: 160.0, is_catch_all: false, action: 'ban',
            max_qty_per_person: null, max_agg_val: null, source: 'SQ', verified: true, override_mode: null,
            notes: 'SQ stricter rule on 100-160Wh'
          }),

          // IATA Liquids: carry_on <=100ml (max_agg_val 1000ml), >100ml ban; checked allow
          (r_iata_liq_co_1:RuleTier {
            id: 'iata_liq_co_0_100', placement: 'carry_on', agg_scope: 'per_leg_bag',
            min_val: 0.0, max_val: 100.0, is_catch_all: false, action: 'allow',
            max_qty_per_person: null, max_agg_val: 1000.0, source: 'IATA', verified: true, override_mode: null,
            notes: 'LAGs <=100ml max 1000ml per bag'
          }),
          (r_iata_liq_co_2:RuleTier {
            id: 'iata_liq_co_gt100', placement: 'carry_on', agg_scope: 'per_leg_bag',
            min_val: 100.0, max_val: null, is_catch_all: false, action: 'ban',
            max_qty_per_person: null, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'LAGs >100ml banned in carry-on'
          }),
          (r_iata_liq_ch:RuleTier {
            id: 'iata_liq_ch_allow', placement: 'checked', agg_scope: 'per_leg_bag',
            min_val: 0.0, max_val: null, is_catch_all: false, action: 'allow',
            max_qty_per_person: null, max_agg_val: null, source: 'IATA', verified: true, override_mode: null,
            notes: 'Liquids allowed in checked baggage'
          }),

          // SG Customs: Controlled Med (both carry_on & checked!)
          (r_sg_med_co:RuleTier {
            id: 'sg_med_co', placement: 'carry_on', agg_scope: 'per_customs_entry',
            min_val: null, max_val: null, is_catch_all: true, action: 'pre_approval_required',
            max_qty_per_person: null, max_agg_val: null, source: 'SG', verified: true, override_mode: null,
            notes: 'HSA approval required in Singapore'
          }),
          (r_sg_med_ch:RuleTier {
            id: 'sg_med_ch', placement: 'checked', agg_scope: 'per_customs_entry',
            min_val: null, max_val: null, is_catch_all: true, action: 'pre_approval_required',
            max_qty_per_person: null, max_agg_val: null, source: 'SG', verified: true, override_mode: null,
            notes: 'HSA approval required in Singapore'
          }),

          // UK Customs: Controlled Med & Duty Goods (per_trip / per_customs_entry)
          (r_uk_med_co:RuleTier {
            id: 'uk_med_co', placement: 'carry_on', agg_scope: 'per_customs_entry',
            min_val: null, max_val: null, is_catch_all: true, action: 'allow',
            max_qty_per_person: null, max_agg_val: null, source: 'UK', verified: true, override_mode: null,
            notes: 'UK personal med allowance'
          }),
          (r_uk_med_ch:RuleTier {
            id: 'uk_med_ch', placement: 'checked', agg_scope: 'per_customs_entry',
            min_val: null, max_val: null, is_catch_all: true, action: 'allow',
            max_qty_per_person: null, max_agg_val: null, source: 'UK', verified: true, override_mode: null,
            notes: 'UK personal med allowance'
          }),
          (r_uk_duty_co:RuleTier {
            id: 'uk_duty_co', placement: 'carry_on', agg_scope: 'per_trip',
            min_val: 0.0, max_val: null, is_catch_all: false, action: 'allow',
            max_qty_per_person: null, max_agg_val: 200.0, source: 'UK', verified: true, override_mode: null,
            notes: 'UK duty free limit 200 units per trip'
          }),

          // ENFORCES, APPLIES_TO & primary_excerpt Evidence
          (ev_seed:Evidence {
            id: 'ev_seed_test',
            source_url: 'https://www.iata.org/en/programs/cargo/dgr/',
            quote: 'Primary excerpt fixture for engine unit tests',
            effective_date: '2026-01-01',
            provenance_tier: 'primary_excerpt'
          }),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_li_co_1)-[:APPLIES_TO]->(rc_li),
          (r_iata_li_co_1)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_li_co_2)-[:APPLIES_TO]->(rc_li),
          (r_iata_li_co_2)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_li_co_3)-[:APPLIES_TO]->(rc_li),
          (r_iata_li_co_3)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_li_ch_all)-[:APPLIES_TO]->(rc_li),
          (r_iata_li_ch_all)-[:BACKED_BY]->(ev_seed),
          (sq)-[:ENFORCES {scope: 'security_airside'}]->(r_sq_li_co_2)-[:APPLIES_TO]->(rc_li),
          (r_sq_li_co_2)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_liq_co_1)-[:APPLIES_TO]->(rc_liq),
          (r_iata_liq_co_1)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_liq_co_2)-[:APPLIES_TO]->(rc_liq),
          (r_iata_liq_co_2)-[:BACKED_BY]->(ev_seed),
          (iata)-[:ENFORCES {scope: 'security_airside'}]->(r_iata_liq_ch)-[:APPLIES_TO]->(rc_liq),
          (r_iata_liq_ch)-[:BACKED_BY]->(ev_seed),
          (sg)-[:ENFORCES {scope: 'customs_landside'}]->(r_sg_med_co)-[:APPLIES_TO]->(rc_med),
          (r_sg_med_co)-[:BACKED_BY]->(ev_seed),
          (sg)-[:ENFORCES {scope: 'customs_landside'}]->(r_sg_med_ch)-[:APPLIES_TO]->(rc_med),
          (r_sg_med_ch)-[:BACKED_BY]->(ev_seed),
          (uk)-[:ENFORCES {scope: 'customs_landside'}]->(r_uk_med_co)-[:APPLIES_TO]->(rc_med),
          (r_uk_med_co)-[:BACKED_BY]->(ev_seed),
          (uk)-[:ENFORCES {scope: 'customs_landside'}]->(r_uk_med_ch)-[:APPLIES_TO]->(rc_med),
          (r_uk_med_ch)-[:BACKED_BY]->(ev_seed),
          (uk)-[:ENFORCES {scope: 'customs_landside'}]->(r_uk_duty_co)-[:APPLIES_TO]->(rc_customs),
          (r_uk_duty_co)-[:BACKED_BY]->(ev_seed),

          // Items & Components
          (c_drone_bat:Component {id: 'comp_drone_bat', name: 'Drone LiPo Battery 30Wh', unit_type: 'Wh'}),
          (c_sealed_bat:Component {id: 'comp_sealed_bat', name: 'Sealed Battery 50Wh', unit_type: 'Wh'}),
          (c_drone_bat)-[:TRIGGERS_CATEGORY]->(rc_li),
          (c_sealed_bat)-[:TRIGGERS_CATEGORY]->(rc_li),

          (it_drone:Item {
            id: 'item_drone', name: 'DJI Mini Drone', category: 'electronics',
            description: 'Foldable camera drone with removable batteries',
            aliases: ['drone', 'uav', 'quadcopter'], source: 'IATA', verified: true
          }),
          (it_drone)-[:CONTAINS_COMPONENT {removable: true, qty: 2, unit_value: 30.0}]->(c_drone_bat),

          (it_sealed:Item {
            id: 'item_sealed_device', name: 'Sealed Power Tool', category: 'electronics',
            description: 'Device with non-removable internal battery',
            aliases: ['sealed tool'], source: 'IATA', verified: true
          }),
          (it_sealed)-[:CONTAINS_COMPONENT {removable: false, qty: 1, unit_value: 50.0}]->(c_sealed_bat),

          (it_pb:Item {
            id: 'item_powerbank', name: 'Portable Power Bank', category: 'battery',
            description: 'Standalone USB lithium-ion power bank',
            aliases: ['power bank', 'battery pack'], source: 'IATA', verified: true
          }),
          (it_pb)-[:TRIGGERS_CATEGORY]->(rc_li),

          (it_liq:Item {
            id: 'item_liquid', name: 'Toiletries Liquid Bottle', category: 'liquid',
            description: 'Liquid gel or aerosol container',
            aliases: ['shampoo', 'sunscreen', 'liquid bottle'], source: 'IATA', verified: true
          }),
          (it_liq)-[:TRIGGERS_CATEGORY]->(rc_liq),

          (it_med:Item {
            id: 'item_painkiller', name: 'Controlled Prescription Painkiller', category: 'medication',
            description: 'Codeine or tramadol prescription medication',
            aliases: ['painkiller', 'codeine'], source: 'SG', verified: true
          }),
          (it_med)-[:TRIGGERS_CATEGORY]->(rc_med),

          (it_duty:Item {
            id: 'item_duty', name: 'Duty Free Spirits', category: 'customs',
            description: 'Alcoholic beverage subject to customs allowance',
            aliases: ['whisky'], source: 'UK', verified: true
          }),
          (it_duty)-[:TRIGGERS_CATEGORY]->(rc_customs)
        """
    )
    conn.execute(
        """
        MATCH (a:Airline), (:RegBody {code:'IATA'})-[:ENFORCES]->(r:RuleTier)
        WHERE a.code IN ['CA', 'SQ', 'BA']
          AND NOT (a.code = 'SQ' AND r.id = 'iata_li_co_100_160')
        CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)
        """
    )
    # The test-only direct links above simulate carrier-specific policies.
    # They are not evidence of real carrier adoption.
    conn.execute(
        "CREATE FULLTEXT INDEX item_ft IF NOT EXISTS FOR (i:Item) ON EACH [i.name, i.description]"
    )
    conn.commit()


def _base_itinerary(transit_mode: str = "airside", recheck_baggage: bool = False) -> dict:
    return {
        "id": "trip_pek_sin_lhr",
        "name": "PEK -> SIN -> LHR",
        "legs": [
            {
                "leg_order": 1,
                "flight_no": "CA969",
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
    }


class TestPackSafeEngine:
    def setup_method(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmpdir.name) / "test.rl")
        self.conn = relate.connect(self.db_path)
        _seed_test_graph(self.conn)

    def teardown_method(self) -> None:
        self.conn.close()
        self._tmpdir.cleanup()

    def test_resolve_items_exact_alias_fulltext_and_unresolved(self) -> None:
        res = resolve_items(
            self.conn,
            [
                {"item_query": "item_drone", "qty": 1},
                {"item_query": "Power Bank", "qty": 1, "unit_value": 80.0},
                {"item_query": "foldable camera", "qty": 1},
                {"item_query": "mystery gadget (x-1)", "qty": 1, "unit_value": 50.0},
            ],
        )
        assert len(res["resolved"]) == 3
        assert res["resolved"][0]["match_method"] == "exact_id"
        assert res["resolved"][0]["has_removable_components"]
        assert res["resolved"][1]["match_method"] == "exact_alias"
        assert res["resolved"][2]["match_method"] == "fulltext"
        assert len(res["unresolved"]) == 1
        assert res["unresolved"][0]["status"] == "unresolved"
        assert res["unresolved"][0]["item_query"] == "mystery gadget (x-1)"

    def test_setup_trip_idempotency_and_removable_device_splitting(self) -> None:
        traveler = {"id": "tr_1", "name": "Alice"}
        bags = [
            {"id": "bag_co", "bag_type": "carry_on"},
            {"id": "bag_ch", "bag_type": "checked"},
        ]
        items = [
            {"bag_id": "bag_ch", "item_id": "item_drone", "qty": 2},
            {"bag_id": "bag_co", "unresolved_query": "unknown powder", "qty": 1},
        ]
        out1 = setup_trip_baggage(self.conn, _base_itinerary(), traveler, bags, items)
        assert len(out1["packed_units_created"]) == 3  # 2 drones (qty=1 each) + 1 unresolved

        # Re-run setup with different items -> old PackedUnits & TAKES edges must be cleaned up
        out2 = setup_trip_baggage(
            self.conn,
            _base_itinerary(),
            traveler,
            bags,
            [{"bag_id": "bag_co", "item_id": "item_powerbank", "qty": 1, "unit_value": 80.0}],
        )
        assert len(out2["packed_units_created"]) == 1
        count_units = list(self.conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"]
        assert count_units == 1

    def test_airline_specific_interval_variations(self) -> None:
        # Synthetic CA and SQ rules allow 80Wh; SQ has a different 100-160Wh rule.
        report = check_itinerary_compliance(
            self.conn,
            itinerary_id="trip_pek_sin_lhr",
            traveler_id="tr_1",
            trip_payload={
                "itinerary": _base_itinerary(),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
                "items": [
                    {"bag_id": "bag_co", "item_id": "item_powerbank", "qty": 1, "unit_value": 80.0, "battery_state": "spare"}
                ],
            },
        )
        assert report["overall_action"] == ACTION_ALLOW
        assert report["elapsed_ms"] < 2000.0

        # Synthetic CA requires approval at 120Wh while SQ bans it.
        report_120 = check_itinerary_compliance(
            self.conn,
            itinerary_id="trip_pek_sin_lhr",
            traveler_id="tr_1",
            trip_payload={
                "itinerary": _base_itinerary(),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
                "items": [
                    {"bag_id": "bag_co", "item_id": "item_powerbank", "qty": 1, "unit_value": 120.0, "battery_state": "spare"}
                ],
            },
        )
        assert report_120["overall_action"] == ACTION_BAN
        leg1_actions = [d["action"] for d in report_120["decisions"] if d["leg_order"] == 1]
        leg2_actions = [d["action"] for d in report_120["decisions"] if d["leg_order"] == 2]
        assert ACTION_AIRLINE_APPROVAL in leg1_actions
        assert ACTION_BAN in leg2_actions

    def test_transit_matrix_three_control_cases(self) -> None:
        # Controlled med in checked bag:
        # 1. airside + recheck=False -> checked skips SIN transit security & customs; UK allows -> allow!
        rep_a = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(transit_mode="airside", recheck_baggage=False),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_ch", "bag_type": "checked"}],
                "items": [
                    {"bag_id": "bag_ch", "item_id": "item_painkiller", "qty": 1, "unit_value": None}
                ],
            },
        )
        assert rep_a["overall_action"] == ACTION_ALLOW

        # 2. airside + recheck=True -> checked triggers SIN security_airside (but not SG customs_landside)
        # Put 120ml liquid in checked (allowed), and painkiller in checked (still allow since customs_landside not triggered at SIN)
        # Put drone (checked) -> triggers SIN security_airside -> ban!
        rep_b = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(transit_mode="airside", recheck_baggage=True),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_ch", "bag_type": "checked"}],
                "items": [{"bag_id": "bag_ch", "item_id": "item_drone", "qty": 1}],
            },
        )
        sin_sec_decisions = [
            d for d in rep_b["decisions"] if d["airport"] == "SIN" and d["enforces_scope"] == "security_airside"
        ]
        assert len(sin_sec_decisions) >= 1
        assert rep_b["overall_action"] == ACTION_BAN

        # 3. landside + recheck=True -> checked triggers SG customs_landside at SIN -> pre_approval_required!
        rep_c = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(transit_mode="landside", recheck_baggage=True),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_ch", "bag_type": "checked"}],
                "items": [
                    {"bag_id": "bag_ch", "item_id": "item_painkiller", "qty": 1, "unit_value": None}
                ],
            },
        )
        assert rep_c["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED
        sin_customs = [
            d for d in rep_c["decisions"] if d["airport"] == "SIN" and d["enforces_scope"] == "customs_landside"
        ]
        assert len(sin_customs) >= 1

    def test_aggregation_scopes_and_unresolved_portal(self) -> None:
        # 11 x 100ml liquids in carry_on = 1100ml > 1000ml (per_leg_bag)
        # plus 1 x 250 unit DUTY_GOODS in carry_on > 200 (per_trip)
        # plus 1 unresolved item -> VERIFY_OFFICIAL_PORTAL
        rep = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
                "items": [
                    {"bag_id": "bag_co", "item_id": "item_liquid", "qty": 11, "unit_value": 100.0},
                    {"bag_id": "bag_co", "item_id": "item_duty", "qty": 1, "unit_value": 250.0},
                    {"bag_id": "bag_co", "unresolved_query": "mystery item", "qty": 1},
                ],
            },
        )
        scopes = {v["agg_scope"] for v in rep["aggregation_violations"]}
        assert "per_leg_bag" in scopes
        assert "per_trip" in scopes
        assert len(rep["unresolved_items"]) == 1
        assert rep["unresolved_items"][0]["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
        assert rep["overall_action"] == ACTION_BAN

    def test_split_pack_split_and_move_and_guards(self) -> None:
        setup_trip_baggage(
            self.conn,
            _base_itinerary(),
            {"id": "tr_1", "name": "Alice"},
            [
                {"id": "bag_co", "bag_type": "carry_on"},
                {"id": "bag_ch", "bag_type": "checked"},
            ],
            [
                {"packed_unit_id": "pu_drone", "bag_id": "bag_ch", "item_id": "item_drone", "qty": 1},
                {"packed_unit_id": "pu_sealed", "bag_id": "bag_ch", "item_id": "item_sealed_device", "qty": 1},
                {"packed_unit_id": "pu_liq", "bag_id": "bag_co", "item_id": "item_liquid", "qty": 1, "unit_value": 120.0},
            ],
        )

        # Split 1 of 2 drone batteries (default split_qty=1) -> remaining_qty = 1, compliance_delta present
        s1 = apply_split_pack(
            self.conn, mode="split", packed_unit_id="pu_drone", target_bag_id="bag_co",
            component_id="comp_drone_bat",
        )
        assert s1["status"] == "ok"
        assert s1["split_qty"] == 1
        assert s1["remaining_qty"] == 1
        assert s1["source_bag_id"] == "bag_ch"
        assert s1["compliance_delta"] is not None
        assert s1["compliance_delta"]["before_overall_action"] == ACTION_BAN

        # Splitting 2 when remaining_qty=1 must fail
        s_bad_qty = apply_split_pack(
            self.conn, mode="split", packed_unit_id="pu_drone", target_bag_id="bag_co",
            component_id="comp_drone_bat", split_qty=2,
        )
        assert s_bad_qty["status"] == "error"

        # Split remaining 1 battery -> now all batteries are in carry_on (allowed!)
        s2 = apply_split_pack(
            self.conn, mode="split", packed_unit_id="pu_drone", target_bag_id="bag_co",
            component_id="comp_drone_bat", split_qty=1,
        )
        assert s2["status"] == "ok"
        assert s2["remaining_qty"] == 0

        # Reject split on non-removable component
        s_non_rem = apply_split_pack(
            self.conn, mode="split", packed_unit_id="pu_sealed", target_bag_id="bag_co",
            component_id="comp_sealed_bat", split_qty=1,
        )
        assert s_non_rem["status"] == "error"

        # Move 120ml liquid from carry_on to checked
        m1 = apply_split_pack(
            self.conn, mode="move", packed_unit_id="pu_liq", target_bag_id="bag_ch",
        )
        assert m1["status"] == "ok"

        # Reject moving to a non-existent / other traveler's bag
        m_bad = apply_split_pack(
            self.conn, mode="move", packed_unit_id="pu_liq", target_bag_id="other_traveler_bag",
        )
        assert m_bad["status"] == "error"

    def test_register_rule_with_evidence_advisory_vs_verified_exception(self) -> None:
        # 1. verify=False -> ADVISORY only, does NOT override SG pre_approval_required
        reg_adv = register_rule_with_evidence(
            self.conn,
            evidence={"source_url": "https://example.com/forum", "quote": "Travellers say ok"},
            verify=False,
            rule_spec={
                "jurisdiction_code": "SG",
                "enforces_scope": "customs_landside",
                "reg_category": "CONTROLLED_MED",
                "placement": "carry_on",
                "agg_scope": "per_customs_entry",
                "is_catch_all": True,
                "action": "allow",
                "notes": "Unverified forum claim",
            },
        )
        assert not reg_adv["verified"]
        assert reg_adv["override_mode"] is None

        rep_adv = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(transit_mode="landside", recheck_baggage=True),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [{"id": "bag_co", "bag_type": "carry_on"}],
                "items": [{"bag_id": "bag_co", "item_id": "item_painkiller", "qty": 1}],
            },
        )
        assert rep_adv["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED
        assert any(a["action"] == ACTION_ADVISORY for a in rep_adv["advisories"])

        # 2. verify=True -> override_mode='exception' on SG overrides SG baseline!
        reg_exc = register_rule_with_evidence(
            self.conn,
            evidence={"source_url": "https://hsa.gov.sg/permit/123", "quote": "HSA permit approved", "effective_date": "2026-01-01"},
            verify=True,
            rule_spec={
                "jurisdiction_code": "SG",
                "enforces_scope": "customs_landside",
                "reg_category": "CONTROLLED_MED",
                "placement": "carry_on",
                "agg_scope": "per_customs_entry",
                "is_catch_all": True,
                "action": "allow",
                "notes": "Verified HSA permit exception",
            },
        )
        assert reg_exc["verified"]
        assert reg_exc["override_mode"] == "exception"

        rep_exc = check_itinerary_compliance(self.conn, "trip_pek_sin_lhr", "tr_1")
        assert rep_exc["overall_action"] == ACTION_ALLOW

        # 3. reset_session preserves agent_learned rules & Evidence!
        reset_session(self.conn)
        learned_count = list(
            self.conn.execute("MATCH (r:RuleTier {source: 'agent_learned'}) RETURN count(r) AS c")
        )[0]["c"]
        assert learned_count == 2

    def test_package_exports_agg_promotion_and_triggered_scopes(self) -> None:
        import src.engine as pkg_engine

        # Close self.conn temporarily or use db_path on a separate file
        from pathlib import Path
        import shutil

        db_file = Path(self.db_path).parent / "pkg_api.rl"

        self.conn.close()
        shutil.copy(self.db_path, db_file)
        self.conn = pkg_engine.open_store(self.db_path)

        res = pkg_engine.resolve_items(
            [{"item_query": "travel liquid", "qty": 11, "unit_value": 100.0}],
            db_path=str(db_file),
        )
        assert len(res["resolved"]) == 1
        item_id = res["resolved"][0]["item_id"]

        pkg_engine.setup_trip_baggage(
            itinerary=_base_itinerary(transit_mode="airside", recheck_baggage=False),
            traveler={"id": "tr_pkg", "name": "Pkg Traveler"},
            bags=[
                {"id": "bag_co_pkg", "bag_type": "carry_on"},
                {"id": "bag_ch_pkg", "bag_type": "checked"},
            ],
            items=[{"bag_id": "bag_co_pkg", "item_id": item_id, "qty": 11, "unit_value": 100.0}],
            db_path=str(db_file),
        )
        rep = pkg_engine.check_itinerary_compliance(
            itinerary_id="trip_pek_sin_lhr",
            traveler_id="tr_pkg",
            db_path=str(db_file),
        )
        assert rep["overall_action"] == ACTION_BAN
        assert any(d["action"] == ACTION_BAN and "1000" in (d.get("notes") or "") for d in rep["decisions"])
        sin_checked = [
            s for s in rep["triggered_scopes"]
            if s["leg_order"] == 1 and s["airport"] == "SIN" and s["bag_type"] == "checked"
        ]
        assert len(sin_checked) == 1
        assert sin_checked[0]["scopes"] == []

        pkg_engine.reset_session(db_path=str(db_file))

    def test_split_pack_qty_invariant_and_hybrid_retrieval_and_item_spec(self) -> None:
        # 1. Enforce qty = 1 invariant on split
        setup_trip_baggage(
            self.conn,
            _base_itinerary(),
            {"id": "tr_inv", "name": "Invariant Traveler"},
            [
                {"id": "bag_co_inv", "bag_type": "carry_on"},
                {"id": "bag_ch_inv", "bag_type": "checked"},
            ],
            [],
        )
        self.conn.execute(
            "MATCH (b:TravelerBag {id: 'bag_ch_inv'}), (i:Item {id: 'item_drone'}) "
            "CREATE (u:PackedUnit {id: 'pu_bad_qty', qty: 2, unit_value: null}), "
            "(b)-[:HOLDS]->(u), (u)-[:INSTANCE_OF]->(i)"
        )
        self.conn.commit()
        bad_split = apply_split_pack(
            self.conn,
            mode="split",
            packed_unit_id="pu_bad_qty",
            target_bag_id="bag_co_inv",
            component_id="comp_drone_bat",
            split_qty=1,
        )
        assert bad_split["status"] == "error"
        assert "qty = 1" in bad_split["error"]

        # 2. Hybrid retrieval with Item.embedding + threshold for unknown queries
        import src.engine.engine as eng_mod

        self.conn.execute(
            "MATCH (i:Item {id: 'item_powerbank'}) SET i.embedding = [1.0, 0.0, 0.0]"
        )
        self.conn.execute(
            "MATCH (i:Item {id: 'item_liquid'}) SET i.embedding = [0.0, 1.0, 0.0]"
        )
        self.conn.commit()

        orig_embed = eng_mod._embed_query
        try:
            # 0.78 Relate vector.similarity.cosine score ((1 + cos) / 2) represents realistic bge-small-en-v1.5 noise
            eng_mod._embed_query = lambda q: (
                [0.98, 0.05, 0.0] if "portable charger" in q.lower() else [0.56, 0.0, 0.828]
            )
            res_hyb = resolve_items(
                self.conn,
                [
                    {"item_query": "portable charger", "qty": None, "unit_value": 50.0},
                    {"item_query": "alien artifact xyz", "qty": 1},
                ],
                hybrid=True,
            )
            assert len(res_hyb["resolved"]) == 1
            assert res_hyb["resolved"][0]["item_id"] == "item_powerbank"
            assert res_hyb["resolved"][0]["qty"] == 1
            assert res_hyb["resolved"][0]["match_method"] == "hybrid"
            assert len(res_hyb["unresolved"]) == 1
            assert res_hyb["unresolved"][0]["item_query"] == "alien artifact xyz"
        finally:
            eng_mod._embed_query = orig_embed

        with pytest.raises(ValueError):
            setup_trip_baggage(
                self.conn,
                _base_itinerary(),
                {"id": "tr_bad_item", "name": "Bad Item Traveler"},
                [{"id": "bag_co_bad", "bag_type": "carry_on"}],
                [{"bag_id": "bag_co_bad", "item_id": "nonexistent_item_id", "qty": 1}],
            )

        # 3. register_rule_with_evidence with item_spec and invalid jurisdiction guard
        reg_item = register_rule_with_evidence(
            self.conn,
            evidence={"source_url": "https://example.org/med", "quote": "Listed controlled med"},
            verify=True,
            item_spec={
                "id": "item_learned_oxy",
                "name": "Oxycodone Tablet",
                "reg_category": "CONTROLLED_MED",
                "aliases": ["oxycodone"],
            },
        )
        assert reg_item["created_item_id"] == "item_learned_oxy"
        assert reg_item["created_rule_id"] is None

        with pytest.raises(ValueError):
            register_rule_with_evidence(
                self.conn,
                evidence={"source_url": "https://example.org", "quote": "Invalid"},
                verify=False,
                rule_spec={
                    "jurisdiction_code": "NONEXISTENT",
                    "enforces_scope": "customs_landside",
                    "reg_category": "CONTROLLED_MED",
                    "placement": "carry_on",
                    "agg_scope": "per_customs_entry",
                    "is_catch_all": True,
                    "action": "allow",
                },
            )

    def test_decisive_edges_and_refusal_cards(self) -> None:
        # 1. Transit recheck=True + ban -> emits decisive_edges including CONNECTS_VIA Recheck=True
        rep = check_itinerary_compliance(
            self.conn,
            "trip_pek_sin_lhr",
            "tr_1",
            trip_payload={
                "itinerary": _base_itinerary(transit_mode="airside", recheck_baggage=True),
                "traveler": {"id": "tr_1", "name": "Alice"},
                "bags": [
                    {"id": "bag_co", "bag_type": "carry_on"},
                    {"id": "bag_ch", "bag_type": "checked"},
                ],
                "items": [
                    {"bag_id": "bag_ch", "item_id": "item_drone", "qty": 1},
                    {"bag_id": "bag_ch", "item_id": "item_liquid", "qty": 1, "unit_value": 120.0},
                    {"bag_id": "bag_co", "unresolved_query": "mystery gadget", "qty": 1},
                ],
            },
        )
        assert len(rep["decisive_edges"]) >= 1
        ban_decs = [d for d in rep["decisions"] if d["action"] == ACTION_BAN]
        assert len(ban_decs) >= 1
        for d in ban_decs:
            assert "unit_value" in d
            assert "jurisdiction_code" in d
            assert "depth" in d
            assert "checkpoint_type" in d
            assert "recheck_baggage" in d
            assert len(d["decisive_edges"]) in (1, 2)
        assert any(
                e["edge_type"] == "CONNECTS_VIA" and "Recheck=True" in e["label"]
                for d in ban_decs
                for e in d["decisive_edges"]
            )
        allow_decs = [d for d in rep["decisions"] if d["action"] == ACTION_ALLOW]
        for d in allow_decs:
            assert d["decisive_edges"] == []

        # 2. Unresolved item carries missing_facts + official_portals
        assert len(rep["unresolved_items"]) == 1
        u = rep["unresolved_items"][0]
        assert "missing_facts" in u
        assert "catalog_item_match" in u["missing_facts"]["missing_fields"]
        assert u["missing_facts"]["airports"] == ["LHR", "PEK", "SIN"]
        assert len(u["official_portals"]) >= 2

    def test_all_topology_airports_have_official_portals(self) -> None:
        import json

        from src.engine.engine import AIRPORT_PORTAL_MAP, OFFICIAL_PORTAL_LINKS

        topology = json.loads(Path("data/rules/topology.json").read_text(encoding="utf-8"))
        for ap in topology["airports"]:
            code = ap["code"]
            assert code in AIRPORT_PORTAL_MAP, f"Missing {code} in AIRPORT_PORTAL_MAP"
            portal_key = AIRPORT_PORTAL_MAP[code]
            assert portal_key in OFFICIAL_PORTAL_LINKS, f"Missing {portal_key} in OFFICIAL_PORTAL_LINKS"
