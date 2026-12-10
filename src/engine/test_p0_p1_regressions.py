"""Regression tests for P0/P1 requirements:
- baseline_template exclusion from authoritative rulings
- per-checkpoint coverage matrix (5 required variants + conflict tie)
- bounded solver semantics, preview idempotency, 2-step & unsolvable cases, twin-device isolation
- claim checker scope/verification/template enforcement
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.engine.contracts import (
    ACTION_ALLOW,
    ACTION_BAN,
    ACTION_PRE_APPROVAL_REQUIRED,
    ACTION_VERIFY_OFFICIAL_PORTAL,
)
from src.engine.guardrails import verify_agent_claims
from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)


SEED_DB = Path("store/packsafe.seed.rl")


def test_subtype_preference_does_not_hide_conflicting_actions() -> None:
    from src.engine.engine import _pick_domain_winner

    generic = {"depth": 0, "verified": True, "evidence_id": "ev_test", "provenance_tier": "primary_excerpt", "action": "airline_approval"}
    specific = {**generic, "item_subtype": "power_bank"}
    winner, _, conflicts = _pick_domain_winner([generic, specific])
    assert winner is specific and not conflicts
    winner, _, conflicts = _pick_domain_winner([generic, {**specific, "action": "ban"}])
    assert winner is None and len(conflicts) == 2


def test_iata_spare_limit_counts_across_bags_and_wattage_tiers(seed_conn) -> None:
    def run(small_qty: int, large_qty: int, airline: str = "CA") -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "iata_qty_itin", "name": "PEK to LHR", "legs": [
                {"leg_order": 1, "origin": "PEK", "destination": "LHR", "airline": airline}
            ]},
            traveler={"id": "iata_qty_trav", "name": "Count test"},
            bags=[{"id": "iata_qty_bag1", "bag_type": "carry_on"},
                  {"id": "iata_qty_bag2", "bag_type": "carry_on"}],
            items=[
                {"bag_id": "iata_qty_bag1", "item_id": "spare_drone_bat_77wh", "qty": small_qty, "unit_value": 77},
                *([{"bag_id": "iata_qty_bag2", "item_id": "pb_30000mah_111wh", "qty": large_qty, "unit_value": 111}] if large_qty else []),
            ],
        )
        return check_itinerary_compliance(seed_conn, "iata_qty_itin", "iata_qty_trav", trip_date="2026-12-10")

    unverified = run(1, 0)
    assert unverified["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(a["rule_id"] == "iata_li_carry_0_100"
               for d in unverified["decisions"] for a in d["advisories"])

    # Exercise the aggregation algorithm under a synthetic adoption assumption
    # in this disposable test graph; the production baseline remains unverified.
    seed_conn.execute(
        "MATCH (r:RuleTier) WHERE r.id IN $ids SET r.verified = true",
        {"ids": ["iata_li_carry_0_100", "iata_li_carry_100_160"]},
    )
    still_inherited = run(1, 0)
    assert still_inherited["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(a["rule_id"] == "iata_li_carry_0_100"
               and a["advisory_kind"] == "carrier_adoption_unverified"
               for d in still_inherited["decisions"] for a in d["advisories"])
    seed_conn.execute(
        "MATCH (a:Airline {code:'CA'}), (r:RuleTier) WHERE r.id IN $ids "
        "CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)",
        {"ids": ["iata_li_carry_0_100", "iata_li_carry_100_160"]},
    )
    twenty = run(20, 0)
    assert twenty["overall_action"] == ACTION_ALLOW
    assert not twenty["aggregation_violations"]
    evidence = next(d["evidence"][0] for d in twenty["decisions"] if d["rule_id"] == "iata_li_carry_0_100")
    assert evidence["date_basis"] == "stated_effective"
    assert evidence["retrieved_at"] and len(evidence["snapshot_sha256"]) == 64

    over = run(21, 0)
    assert over["overall_action"] == "airline_approval"
    assert any(v["rule_id"] == "iata_li_carry_0_100" and v["total_qty"] == 21
               and v["action"] == "airline_approval" for v in over["aggregation_violations"])

    mixed = run(19, 2)
    assert mixed["overall_action"] == "airline_approval"
    assert any(v["rule_id"] == "iata_li_carry_0_100" and v["total_qty"] == 21
               and v["action"] == "airline_approval" for v in mixed["aggregation_violations"])
    assert run(1, 0, airline="JL")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_direct_battery_state_is_preserved_and_invalidates_preview(seed_conn) -> None:
    from src.engine.engine import _compute_state_snapshot

    def run(state: str | None, item_id: str = "spare_drone_bat_77wh") -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "battery_state_itin", "legs": [
                {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ"}
            ]},
            traveler={"id": "battery_state_trav", "name": "Battery state test"},
            bags=[{"id": "battery_state_bag", "bag_type": "checked"}],
            items=[{"packed_unit_id": "battery_state_unit", "bag_id": "battery_state_bag",
                    "item_id": item_id, "qty": 1, "unit_value": 77, "battery_state": state}],
        )
        return check_itinerary_compliance(seed_conn, "battery_state_itin", "battery_state_trav", trip_date="2026-12-10")

    assert run(None)["overall_action"] == ACTION_BAN
    assert run("spare")["overall_action"] == ACTION_BAN
    installed = run("installed")
    assert installed["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["triggered_facts"]["battery_state"] == "installed" for d in installed["decisions"])
    before = _compute_state_snapshot(seed_conn, "battery_state_itin", "battery_state_trav")
    seed_conn.execute("MATCH (u:PackedUnit {id:'battery_state_unit'}) SET u.battery_state='unknown'")
    after = _compute_state_snapshot(seed_conn, "battery_state_itin", "battery_state_trav")
    assert before["state_digest"] != after["state_digest"]
    unknown = check_itinerary_compliance(seed_conn, "battery_state_itin", "battery_state_trav", trip_date="2026-12-10")
    assert unknown["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["triggered_facts"]["battery_state"] == "unknown" for d in unknown["decisions"])
    with pytest.raises(ValueError, match="battery_state must be"):
        run("unexpected")
    with pytest.raises(ValueError, match="device with components"):
        run("spare", "drone_dji_mavic_pro")


def test_installed_device_does_not_match_spare_battery_rule(seed_conn) -> None:
    def check(item_id: str) -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "device_state_itin", "legs": [
                {"leg_order": 1, "origin": "JFK", "destination": "LHR", "airline": "CA"}
            ]},
            traveler={"id": "device_state_trav"},
            bags=[{"id": "device_state_bag", "bag_type": "checked"}],
            items=[{"bag_id": "device_state_bag", "item_id": item_id, "qty": 1}],
        )
        return check_itinerary_compliance(seed_conn, "device_state_itin", "device_state_trav", trip_date="2026-12-10")

    for item_id in ("laptop_ultrabook_55wh", "tablet_ipad_pro_38wh", "electric_toothbrush_3wh"):
        report = check(item_id)
        assert report["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
        assert not any(d["rule_id"] == "us_faa_spare_lithium_checked" for d in report["decisions"])
        assert any(d["triggered_facts"]["battery_state"] == "installed" for d in report["decisions"])
    spare = check("spare_drone_bat_77wh")
    assert spare["overall_action"] == ACTION_BAN
    assert any(d["rule_id"] == "us_faa_spare_lithium_checked" for d in spare["decisions"])


def test_geographic_allow_does_not_prove_carrier_battery_policy(seed_conn) -> None:
    seed_conn.execute(
        "MATCH (j:Country {code:'US'}), (c:RegCategory {code:'lithium_battery'}) "
        "CREATE (r:RuleTier {id:'test_geo_allow', placement:'carry_on', agg_scope:'per_leg_person', "
        "is_catch_all:true, battery_state:'spare', action:'allow', verified:true, effective_from:'2026-01-01'}), "
        "(e:Evidence {id:'test_geo_allow_ev', source_url:'https://example.invalid', quote:'synthetic test', "
        "effective_date:'2026-01-01', provenance_tier:'primary_excerpt'}), "
        "(j)-[:ENFORCES {scope:'security_airside'}]->(r), (r)-[:APPLIES_TO]->(c), (r)-[:BACKED_BY]->(e)"
    )
    setup_trip_baggage(
        seed_conn,
        {"id": "geo_allow_itin", "legs": [{"leg_order": 1, "origin": "JFK", "destination": "LHR", "airline": "CA"}]},
        {"id": "geo_allow_trav"},
        [{"id": "geo_allow_bag", "bag_type": "carry_on"}],
        [{"bag_id": "geo_allow_bag", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74}],
    )
    report = check_itinerary_compliance(seed_conn, "geo_allow_itin", "geo_allow_trav", trip_date="2026-12-10")
    assert report["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any("airline_specific_policy" in (d.get("missing_facts") or {}).get("missing_fields", [])
               for d in report["decisions"])
    seed_conn.execute("MATCH (r:RuleTier {id:'test_geo_allow'}) SET r.action='ban'")
    banned = check_itinerary_compliance(seed_conn, "geo_allow_itin", "geo_allow_trav", trip_date="2026-12-10")
    assert banned["overall_action"] == ACTION_BAN
    seed_conn.execute(
        "MATCH (a:Airline {code:'CA'}), (r:RuleTier {id:'test_geo_allow'}) "
        "SET r.action='allow' CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)"
    )
    permitted = check_itinerary_compliance(seed_conn, "geo_allow_itin", "geo_allow_trav", trip_date="2026-12-10")
    assert permitted["overall_action"] == ACTION_ALLOW


@pytest.mark.parametrize(
    ("airline", "placement", "item_id", "wh", "date", "expected", "rule_id"),
    [
        ("CX", "checked", "spare_drone_bat_77wh", 77, "2026-12-10", "ban", "cx_spare_lithium_checked"),
        ("CX", "checked", "laptop_ultrabook_55wh", 55, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
        ("CX", "checked", "spare_drone_bat_77wh", 77, "2026-12-09", "VERIFY_OFFICIAL_PORTAL", None),
        ("AA", "checked", "power_bank_20000", 74, "2026-12-10", "ban", "aa_power_bank_checked"),
        ("AA", "carry_on", "power_bank_120wh", 100.01, "2026-12-10", "ban", "aa_power_bank_carry_gt100"),
        ("AA", "carry_on", "power_bank_120wh", 100, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
        ("AA", "carry_on", "spare_drone_bat_77wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
        ("NZ", "checked", "power_bank_20000", 74, "2026-12-10", "ban", "nz_power_bank_checked"),
        ("NZ", "carry_on", "power_bank_120wh", 100.01, "2026-12-10", "ban", "nz_power_bank_carry_gt100"),
        ("NZ", "carry_on", "power_bank_120wh", 100, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
        ("NZ", "carry_on", "power_bank_120wh", 120, "2026-12-09", "VERIFY_OFFICIAL_PORTAL", None),
        ("NZ", "carry_on", "spare_drone_bat_77wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
        ("BA", "carry_on", "power_bank_120wh", 120, "2026-12-10", "VERIFY_OFFICIAL_PORTAL", None),
    ],
)
def test_verified_carrier_battery_scope(
    seed_conn, airline: str, placement: str, item_id: str, wh: float,
    date: str, expected: str, rule_id: str | None,
) -> None:
    setup_trip_baggage(
        seed_conn,
        {"id": "carrier_battery_itin", "legs": [
            {"leg_order": 1, "origin": "LHR", "destination": "JFK", "airline": airline}
        ]},
        {"id": "carrier_battery_trav"},
        [{"id": "carrier_battery_bag", "bag_type": placement}],
        [{"bag_id": "carrier_battery_bag", "item_id": item_id, "qty": 1, "unit_value": wh}],
    )
    report = check_itinerary_compliance(seed_conn, "carrier_battery_itin", "carrier_battery_trav", trip_date=date)
    assert report["overall_action"] == expected
    if rule_id:
        assert any(d["rule_id"] == rule_id for d in report["decisions"])
    else:
        assert all(d["rule_id"] not in {"cx_spare_lithium_checked", "aa_power_bank_checked", "aa_power_bank_carry_gt100",
                                       "nz_power_bank_checked", "nz_power_bank_carry_gt100"}
                   for d in report["decisions"])


def test_trip_setup_respects_caller_transaction_and_rollback(seed_conn) -> None:
    original = seed_conn.autocommit
    seed_conn.autocommit = False
    try:
        before = list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"]
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "rollback_test_itin", "legs": [
                {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"}
            ]},
            traveler={"id": "rollback_test_trav", "name": "Rollback test"},
            bags=[{"id": "rollback_test_bag", "bag_type": "carry_on"}],
            items=[],
        )
        seed_conn.rollback()
        assert list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"] == before
        assert not list(seed_conn.execute("MATCH (it:Itinerary {id:'rollback_test_itin'}) RETURN it.id AS id"))
    finally:
        seed_conn.rollback()
        seed_conn.autocommit = original


def test_quarantined_airline_listings_are_not_routable(seed_conn) -> None:
    for code in ("0B", "1B", "1T"):
        assert not list(seed_conn.execute("MATCH (a:Airline {code:$code}) RETURN a.code AS code", {"code": code}))
        with pytest.raises(ValueError):
            setup_trip_baggage(
                seed_conn,
                itinerary={"id": "quarantine_test", "legs": [
                    {"leg_order": 1, "origin": "SIN", "destination": "SYD", "airline": code}
                ]},
                traveler={"id": "quarantine_trav", "name": "Quarantine test"},
                bags=[{"id": "quarantine_bag", "bag_type": "carry_on"}],
                items=[],
            )


def test_route_comparison_is_rolled_back_and_cites_real_rule_path(seed_conn) -> None:
    from src.engine.engine import _compute_state_snapshot
    from src.engine.route_diff import compare_routes

    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "existing_itin", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"}
        ]},
        traveler={"id": "existing_traveler", "name": "Existing traveler"},
        bags=[{"id": "existing_bag", "bag_type": "carry_on"}],
        items=[{"item_id": "pb_20000mah_65w", "bag_id": "existing_bag", "qty": 1, "unit_value": 74}],
    )
    def counts() -> tuple[int, int]:
        return (
            list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
            list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
        )

    before = counts()
    before_digest = _compute_state_snapshot(seed_conn, "existing_itin", "existing_traveler")["state_digest"]
    report = compare_routes(
        seed_conn,
        traveler={"id": "original", "name": "Route test"},
        bags=[{"id": "carry", "bag_type": "carry_on"}],
        items=[{"item_id": "pb_20000mah_65w", "bag_id": "carry", "qty": 3, "unit_value": 74}],
        routes=[
            {"name": "Singapore Airlines", "legs": [
                {"leg_order": 1, "origin": "SIN", "destination": "LHR", "airline": "SQ"}]},
            {"name": "British Airways", "legs": [
                {"leg_order": 1, "origin": "SIN", "destination": "LHR", "airline": "BA"}]},
        ],
        trip_date="2026-12-10",
    )
    assert [r["report"]["overall_action"] for r in report["routes"]] == [
        ACTION_BAN, ACTION_VERIFY_OFFICIAL_PORTAL,
    ]
    path = report["routes"][0]["report"]["aggregation_violations"][0]["graph_path"]
    assert len(path["relationships"]) >= 2
    assert path["nodes"][-1]["labels"] == ["Evidence"]
    assert "Maximum of 2 power banks per passenger" in path["nodes"][-1]["properties"]["exact_quote"]
    aggregate = next(diff for diff in report["checkpoint_differences"] if diff["kind"] == "aggregate")
    assert aggregate["routes"][0]["observations"][0]["action"] == ACTION_BAN
    assert aggregate["routes"][1]["observations"] == []
    assert counts() == before
    assert _compute_state_snapshot(seed_conn, "existing_itin", "existing_traveler")["state_digest"] == before_digest
    existing = compare_routes(
        seed_conn, traveler={}, bags=[], items=[], existing_traveler_id="existing_traveler",
        routes=[
            {"name": "Existing", "legs": [
                {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"}]},
            {"name": "Alternative", "legs": [
                {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ"}]},
        ],
        trip_date="2026-12-10",
    )
    assert existing["routes"][0]["report"]["overall_action"] == check_itinerary_compliance(
        seed_conn, "existing_itin", "existing_traveler", trip_date="2026-12-10",
    )["overall_action"]
    assert _compute_state_snapshot(seed_conn, "existing_itin", "existing_traveler")["state_digest"] == before_digest
    with pytest.raises(ValueError):
        compare_routes(
            seed_conn,
            traveler={"id": "original", "name": "Route test"},
            bags=[{"id": "carry", "bag_type": "carry_on"}], items=[],
            routes=[
                {"legs": [{"leg_order": 1, "origin": "SIN", "destination": "LHR", "airline": "SQ"}]},
                {"legs": [{"leg_order": 1, "origin": "SIN", "destination": "XXX", "airline": "SQ"}]},
            ],
        )
    assert counts() == before
    assert _compute_state_snapshot(seed_conn, "existing_itin", "existing_traveler")["state_digest"] == before_digest
    seed_conn.autocommit = False
    try:
        with pytest.raises(ValueError, match="autocommit connection"):
            compare_routes(seed_conn, traveler={}, bags=[], items=[], routes=[{}, {}])
    finally:
        seed_conn.rollback()
        seed_conn.autocommit = True
    assert counts() == before


def test_2027_battery_comparison_respects_effective_date_and_rolls_back(seed_conn) -> None:
    from src.engine.route_diff import compare_routes

    payload = json.loads(Path("data/demo_power_bank_2027.json").read_text(encoding="utf-8"))
    before = (
        list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
        list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
    )
    report = compare_routes(seed_conn, **payload)
    assert [r["report"]["overall_action"] for r in report["routes"]] == [
        ACTION_BAN, "airline_approval",
    ]
    for route, expected_rule in zip(
        report["routes"], ["qf_power_bank_carry_gt100_2027", "sq_pb_carry_100_160"],
    ):
        decision = next(d for d in route["report"]["decisions"] if d["rule_id"] == expected_rule)
        assert len(decision["graph_path"]["relationships"]) >= 2
        assert decision["graph_path"]["nodes"][-1]["properties"]["exact_quote"]
    payload["trip_date"] = "2026-12-31"
    previous = compare_routes(seed_conn, **payload)
    assert [r["report"]["overall_action"] for r in previous["routes"]] == [
        ACTION_VERIFY_OFFICIAL_PORTAL, "airline_approval",
    ]
    payload["trip_date"] = "2027-01-01"
    assert compare_routes(seed_conn, **payload)["routes"][0]["report"]["overall_action"] == ACTION_BAN
    payload["items"][0]["unit_value"] = 100
    assert compare_routes(seed_conn, **payload)["routes"][0]["report"]["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert before == (
        list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
        list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
    )


def test_rule_date_impact_is_scoped_to_saved_trips_and_read_only(seed_conn) -> None:
    from src.engine.rule_impact import rule_date_impact

    def trip(name: str, airline: str, wh: int, bag_type: str = "carry_on") -> None:
        setup_trip_baggage(
            seed_conn,
            {"id": f"impact_{name}", "legs": [
                {"leg_order": 1, "origin": "SYD", "destination": "SIN", "airline": airline}
            ]},
            {"id": f"impact_trav_{name}"},
            [{"id": f"impact_bag_{name}", "bag_type": bag_type}],
            [{"bag_id": f"impact_bag_{name}", "item_id": "power_bank_120wh", "qty": 1, "unit_value": wh}],
        )

    trip("large", "QF", 120)
    trip("small", "QF", 74)
    trip("checked", "QF", 120, "checked")
    trip("other_airline", "SQ", 120)
    before = (
        list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
        list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
    )
    kwargs = {
        "rule_id": "qf_power_bank_carry_gt100_2027",
        "before_date": "2026-12-31",
        "after_date": "2027-01-01",
    }
    report = rule_date_impact(seed_conn, **kwargs)
    assert report["evaluated_candidates"] == 3 and not report["truncated"]
    assert [i["itinerary_id"] for i in report["impacts"]] == ["impact_large"]
    impact = report["impacts"][0]
    assert (impact["before_overall"], impact["after_overall"]) == (ACTION_VERIFY_OFFICIAL_PORTAL, ACTION_BAN)
    observation = impact["rule_observations"][0]
    assert (observation["before_action"], observation["after_action"]) == (ACTION_VERIFY_OFFICIAL_PORTAL, ACTION_BAN)
    assert observation["after_rule_id"] == kwargs["rule_id"]
    path = impact["candidate_paths"][0]["graph_path"]
    assert [edge["type"] for edge in path["relationships"]] == [
        "TAKES", "HAS_LEG", "OPERATED_BY", "ENFORCES", "BACKED_BY",
    ]
    assert path["nodes"][-1]["properties"]["exact_quote"] == report["evidence"]["exact_quote"]
    assert "not proof of prior permission" in report["note"]
    assert rule_date_impact(seed_conn, **kwargs, max_candidates=1)["truncated"]
    for bad in [
        {**kwargs, "before_date": "2027-01-01"},
        {**kwargs, "before_date": "2026-02-30"},
        {**kwargs, "before_date": "0000-12-31"},
        {**kwargs, "after_date": "2026-12-31"},
        {**kwargs, "rule_id": "aa_power_bank_carry_gt100"},
        {**kwargs, "rule_id": "us_faa_spare_lithium_checked"},
        {**kwargs, "rule_id": "nonexistent"},
        {**kwargs, "max_candidates": 0},
    ]:
        with pytest.raises(ValueError):
            rule_date_impact(seed_conn, **bad)
    assert before == (
        list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
        list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
    )


def test_illustrative_route_discovery_matches_full_engine_and_rolls_back(seed_conn, tmp_path, monkeypatch) -> None:
    from src.engine.route_diff import compare_routes
    from src.engine import route_discovery

    def counts() -> tuple[int, int]:
        return (
            list(seed_conn.execute("MATCH (n) RETURN count(n) AS n"))[0]["n"],
            list(seed_conn.execute("MATCH ()-[r]->() RETURN count(r) AS n"))[0]["n"],
        )

    before = counts()
    baggage = {
        "traveler": {"name": "Route discovery"},
        "bags": [{"id": "carry", "bag_type": "carry_on"}],
        "items": [{"bag_id": "carry", "item_id": "power_bank_20000", "qty": 3, "unit_value": 74}],
        "trip_date": "2026-12-10",
    }
    report = route_discovery.discover_routes(
        seed_conn, origin="sin", destination="syd", max_legs=1, **baggage,
    )
    assert report["candidates"] == [] and len(report["excluded"]) == 1
    entry = report["excluded"][0]
    assert entry["route"]["name"] == "SIN -> SYD" and entry["classification"] == "modeled_ban"
    violation = entry["report"]["aggregation_violations"][0]
    assert violation["rule_id"] == "sq_pb_carry_0_100"
    assert "Maximum of 2 power banks per passenger" in violation["graph_path"]["nodes"][-1]["properties"]["exact_quote"]
    oracle = compare_routes(seed_conn, routes=[entry["route"]], _allow_single=True, **baggage)["routes"][0]["report"]
    assert oracle["overall_action"] == entry["report"]["overall_action"]
    assert [(v["rule_id"], v["total_qty"]) for v in oracle["aggregation_violations"]] == [
        (v["rule_id"], v["total_qty"]) for v in entry["report"]["aggregation_violations"]
    ]
    assert "not flight schedules" in report["note"] and "does not mean safe" in report["note"]
    assert counts() == before

    earlier = route_discovery.discover_routes(
        seed_conn, origin="SIN", destination="SYD", max_legs=1,
        **{**baggage, "trip_date": "2026-12-09"},
    )
    assert not earlier["excluded"]
    assert earlier["candidates"][0]["report"]["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    absent = route_discovery.discover_routes(
        seed_conn, origin="SYD", destination="SIN", max_legs=1, **baggage,
    )
    assert not absent["excluded"] and not absent["candidates"]
    limited = route_discovery.discover_routes(
        seed_conn, origin="PEK", destination="LHR", max_legs=2, max_candidates=2, **baggage,
    )
    assert limited["truncated"]
    assert len(limited["candidates"]) + len(limited["excluded"]) == 2
    with pytest.raises(ValueError, match="Failed to pack item"):
        route_discovery.discover_routes(
            seed_conn, origin="SIN", destination="SYD",
            **{**baggage, "items": [{"bag_id": "carry", "item_id": "no_such_item", "qty": 1}]},
        )
    assert counts() == before

    bad = tmp_path / "bad_routes.json"
    bad.write_text('{"connections":[{"origin":"PEK","destination":"SIN","airline":"CA"},'
                   '{"origin":"SIN","destination":"XXX","airline":"SQ"}]}', encoding="utf-8")
    monkeypatch.setattr(route_discovery, "DATA_PATH", bad)
    with pytest.raises(ValueError, match="unknown topology"):
        route_discovery.discover_routes(seed_conn, origin="PEK", destination="LHR", **baggage)
    assert counts() == before

    seed_conn.autocommit = False
    try:
        with pytest.raises(ValueError, match="autocommit connection"):
            route_discovery.discover_routes(seed_conn, origin="PEK", destination="LHR", **baggage)
    finally:
        seed_conn.rollback()
        seed_conn.autocommit = True
    assert counts() == before


def test_medication_facts_invalidate_solver_preview(seed_conn) -> None:
    from src.engine.engine import _compute_state_snapshot

    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "med_snapshot_itin", "legs": [
            {"leg_order": 1, "origin": "JFK", "destination": "LHR", "airline": "BA"}
        ]},
        traveler={"id": "med_snapshot_trav", "name": "Medication test", "residency_status": "non_uk_resident"},
        bags=[{"id": "med_snapshot_bag", "bag_type": "carry_on"}],
        items=[{"packed_unit_id": "med_snapshot_unit", "bag_id": "med_snapshot_bag",
                "item_id": "controlled_painkiller", "qty": 1, "drug_schedule": "schedule_3"}],
    )
    before = _compute_state_snapshot(seed_conn, "med_snapshot_itin", "med_snapshot_trav")
    seed_conn.execute("MATCH (u:PackedUnit {id:'med_snapshot_unit'}) SET u.drug_schedule='schedule_1'")
    after_schedule = _compute_state_snapshot(seed_conn, "med_snapshot_itin", "med_snapshot_trav")
    assert before["state_digest"] != after_schedule["state_digest"]
    seed_conn.execute("MATCH (t:Traveler {id:'med_snapshot_trav'}) SET t.residency_status='uk_resident'")
    after_residency = _compute_state_snapshot(seed_conn, "med_snapshot_itin", "med_snapshot_trav")
    assert after_schedule["state_digest"] != after_residency["state_digest"]


def test_country_liquid_capacity_rule_is_scoped_to_known_item_facts(seed_conn) -> None:
    # This synthetic rule tests model boundaries, not an actual TSA policy.
    seed_conn.execute(
        "MATCH (j:Country {code:'US'}), (c:RegCategory {code:'liquid_aerosol_gel'}) "
        "CREATE (j)-[:ENFORCES {scope:'security_airside'}]->(r:RuleTier {"
        "id:'synthetic_liquid_capacity', placement:'carry_on', agg_scope:'per_leg_bag', "
        "is_catch_all:true, action:'ban', source:'test', verified:true, "
        "liquid_profile:'ordinary_shampoo_nonhazardous', liquid_item_id:'shampoo_120ml', "
        "liquid_container_type:'nonmetal_noninsulated', liquid_capacity_min_ml:100, "
        "effective_from:'2026-01-01'})-[:APPLIES_TO]->(c) "
        "CREATE (r)-[:BACKED_BY]->(:Evidence {id:'synthetic_liquid_evidence', "
        "source_url:'https://example.invalid/', quote:'Synthetic test', "
        "effective_date:'2026-01-01', provenance_tier:'verified_exception'})"
    )

    def run(capacity: float, profile: str | None, content: float = 50) -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "liquid_cap_itin", "legs": [
                {"leg_order": 1, "origin": "LAX", "destination": "LHR", "airline": "AA"}
            ]},
            traveler={"id": "liquid_cap_trav", "name": "Synthetic liquid test"},
            bags=[{"id": "liquid_cap_bag", "bag_type": "carry_on"}],
            items=[{"bag_id": "liquid_cap_bag", "item_id": "shampoo_120ml", "qty": 1,
                    "unit_value": content, "liquid_profile": profile,
                    "liquid_container_type": "nonmetal_noninsulated", "liquid_capacity_ml": capacity}],
        )
        return check_itinerary_compliance(seed_conn, "liquid_cap_itin", "liquid_cap_trav", trip_date="2026-12-10")

    profile = "ordinary_shampoo_nonhazardous"
    assert run(100, profile)["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    greater = run(100.1, profile)
    assert greater["overall_action"] == ACTION_BAN
    assert any(d["rule_id"] == "synthetic_liquid_capacity" for d in greater["decisions"])
    assert run(200, None)["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(200, profile, content=201)["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_tsa_shampoo_requires_capacity_profile_and_current_source(seed_conn) -> None:
    def run(
        capacity: float | None, profile: str | None, trip_date: str, *,
        item_id: str = "shampoo_120ml", container: str = "nonmetal_noninsulated",
    ) -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "tsa_shampoo_itin", "legs": [
                {"leg_order": 1, "origin": "LAX", "destination": "LHR", "airline": "AA"}
            ]},
            traveler={"id": "tsa_shampoo_trav", "name": "Shampoo test"},
            bags=[{"id": "tsa_shampoo_bag", "bag_type": "carry_on"}],
            items=[{"bag_id": "tsa_shampoo_bag", "item_id": item_id, "qty": 1,
                    "unit_value": 50, "liquid_profile": profile,
                    "liquid_container_type": container, "liquid_capacity_ml": capacity}],
        )
        return check_itinerary_compliance(seed_conn, "tsa_shampoo_itin", "tsa_shampoo_trav", trip_date=trip_date)

    profile = "ordinary_shampoo_nonhazardous"
    assert run(100, profile, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    result = run(100.1, profile, "2026-12-10")
    assert result["overall_action"] == ACTION_BAN
    decision = next(d for d in result["decisions"] if d["rule_id"] == "us_tsa_shampoo_carry_gt100")
    assert decision["evidence"][0]["source_url"].startswith("https://www.tsa.gov/")
    assert decision["evidence"][0]["exact_quote"]
    assert run(200, None, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(200, profile, "2026-12-09")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(300, profile, "2026-12-10", item_id="lag_shampoo_300")["overall_action"] == ACTION_BAN
    assert run(125, profile, "2026-12-10", item_id="travel_shampoo_60ml")["overall_action"] == ACTION_BAN
    assert run(None, profile, "2026-12-10", item_id="lag_shampoo_300")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(300, None, "2026-12-10", item_id="lag_shampoo_300")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(300, profile, "2026-12-10", item_id="lag_shampoo_300", container="aerosol")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(300, profile, "2026-12-10", item_id="lag_dry_shampoo_200")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run(300, profile, "2026-12-10", item_id="sunscreen_150ml")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_catsa_shampoo_requires_canadian_screening_and_confirmed_facts(seed_conn) -> None:
    def run(origin: str, destination: str, capacity: float | None, profile: str | None,
            trip_date: str, item_id: str = "lag_shampoo_300") -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "catsa_shampoo_itin", "legs": [
                {"leg_order": 1, "origin": origin, "destination": destination, "airline": "AC"}
            ]},
            traveler={"id": "catsa_shampoo_trav"},
            bags=[{"id": "catsa_shampoo_bag", "bag_type": "carry_on"}],
            items=[{"bag_id": "catsa_shampoo_bag", "item_id": item_id, "qty": 1,
                    "unit_value": 50, "liquid_profile": profile,
                    "liquid_container_type": "nonmetal_noninsulated", "liquid_capacity_ml": capacity}],
        )
        return check_itinerary_compliance(seed_conn, "catsa_shampoo_itin", "catsa_shampoo_trav", trip_date=trip_date)

    profile = "ordinary_shampoo_nonhazardous"
    current = run("YYZ", "LHR", 300, profile, "2026-12-10")
    assert current["overall_action"] == ACTION_BAN
    decision = next(d for d in current["decisions"] if d["rule_id"] == "ca_catsa_shampoo_carry_gt100")
    assert decision["airport"] == "YYZ" and decision["checkpoint_type"] == "origin_security"
    assert decision["evidence"][0]["exact_quote"].startswith("Containers of liquids")
    assert run("YYZ", "LHR", 100, profile, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run("YYZ", "LHR", 300, None, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run("YYZ", "LHR", None, profile, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run("YYZ", "LHR", 300, profile, "2026-12-09")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run("YYZ", "LHR", 300, profile, "2026-12-10", item_id="lag_dry_shampoo_200")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    arrival = run("JFK", "YYZ", 300, profile, "2026-12-10")
    assert not any(d["rule_id"] == "ca_catsa_shampoo_carry_gt100" for d in arrival["decisions"])


def test_iata_vape_checked_rule_requires_installed_battery(seed_conn) -> None:
    def run(item_id: str, battery_state: str | None, trip_date: str) -> dict:
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "vape_checked_itin", "legs": [
                {"leg_order": 1, "origin": "SIN", "destination": "SYD", "airline": "QF"}
            ]},
            traveler={"id": "vape_checked_trav", "name": "Vape checked test"},
            bags=[{"id": "vape_checked_bag", "bag_type": "checked"}],
            items=[{"bag_id": "vape_checked_bag", "item_id": item_id, "qty": 1, "battery_state": battery_state}],
        )
        return check_itinerary_compliance(seed_conn, "vape_checked_itin", "vape_checked_trav", trip_date=trip_date)

    unverified = run("vape_device", None, "2026-12-10")
    assert unverified["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(a["rule_id"] == "iata_ecig_checked"
               for d in unverified["decisions"] for a in d["advisories"])
    # Test state filtering under a synthetic adoption assumption only.
    seed_conn.execute("MATCH (r:RuleTier {id: 'iata_ecig_checked'}) SET r.verified = true")
    assert run("vape_device", None, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    seed_conn.execute(
        "MATCH (a:Airline {code:'QF'}), (r:RuleTier {id:'iata_ecig_checked'}) "
        "CREATE (a)-[:ENFORCES {scope:'security_airside'}]->(r)"
    )
    result = run("vape_device", None, "2026-12-10")
    assert result["overall_action"] == ACTION_BAN
    decision = next(d for d in result["decisions"] if d["rule_id"] == "iata_ecig_checked")
    assert decision["triggered_facts"]["battery_state"] == "installed"
    assert decision["evidence"][0]["exact_quote"] and decision["evidence"][0]["source_url"].startswith("https://www.iata.org/")
    assert run("vape_device", "unknown", "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert run("vape_device", None, "2026-12-09")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    liquid = run("vape_nicotine_vape_juice", None, "2026-12-10")
    assert liquid["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert not any(d["rule_id"] == "iata_ecig_checked" for d in liquid["decisions"])


def test_learned_evidence_without_effective_date_remains_unknown(seed_conn) -> None:
    from src.engine import register_rule_with_evidence

    result = register_rule_with_evidence(seed_conn, evidence={"source_url": "https://example.invalid/test", "quote": "Synthetic test"}, verify=False, rule_spec={
        "jurisdiction_code": "SQ", "enforces_scope": "security_airside", "reg_category": "lithium_battery",
        "placement": "carry_on", "agg_scope": "per_leg_person", "is_catch_all": True, "action": "allow",
    })
    row = list(seed_conn.execute("MATCH (e:Evidence {id:$id}) RETURN e.effective_date AS d, e.learned_at AS learned_at", {"id": result["evidence_id"]}))[0]
    assert row["d"] == "Unknown" and row["learned_at"]


@pytest.fixture()
def seed_conn(tmp_path: Path):
    if not SEED_DB.exists():
        pytest.skip("store/packsafe.seed.rl not found")
    db_copy = tmp_path / "packsafe.test.rl"
    db_copy.write_bytes(SEED_DB.read_bytes())
    conn = open_store(db_copy)
    try:
        yield conn
    finally:
        conn.close()


def test_itinerary_level_transit_is_persisted_and_used(seed_conn) -> None:
    itinerary = {
        "id": "itin_top_level_transit",
        "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ"},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ],
        "transits": [{"from_leg_order": 1, "to_leg_order": 2, "mode": "airside", "recheck_baggage": True}],
    }
    result = setup_trip_baggage(
        seed_conn, itinerary, {"id": "trav_top_level_transit"},
        [{"id": "bag_top_level_transit", "bag_type": "checked"}],
        [{"bag_id": "bag_top_level_transit", "item_id": "spare_drone_bat_77wh", "qty": 1}],
    )
    assert result["legs_created"] == 2 and result["transits_created"] == 1
    rows = list(seed_conn.execute(
        "MATCH (:Itinerary {id:$id})-[:HAS_LEG]->(:FlightLeg)-[:CONNECTS_VIA]->(t:Transit) "
        "RETURN t.mode AS mode, t.recheck_baggage AS recheck",
        {"id": itinerary["id"]},
    ))
    assert rows == [{"mode": "airside", "recheck": True}]
    report = check_itinerary_compliance(seed_conn, itinerary["id"], "trav_top_level_transit")
    assert any(d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security"
               and d["placement"] == "checked" for d in report["decisions"])
    assert not any(d["checkpoint_type"] == "transit_fact_missing" for d in report["decisions"])
    assert "transit_to_next" not in itinerary["legs"][0]


def test_conflicting_or_invalid_transit_does_not_replace_existing_trip(seed_conn) -> None:
    itinerary = {
        "id": "itin_transit_conflict",
        "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_to_next": {"mode": "airside", "recheck_baggage": False}},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ],
    }
    traveler = {"id": "trav_transit_conflict"}
    setup_trip_baggage(seed_conn, itinerary, traveler, [], [])
    with pytest.raises(ValueError, match="Conflicting transit facts"):
        setup_trip_baggage(seed_conn, {
            **itinerary,
            "transits": [{"from_leg_order": 1, "to_leg_order": 2, "mode": "landside"}],
        }, traveler, [], [])
    with pytest.raises(ValueError, match="recheck_baggage.*true, false, or null"):
        setup_trip_baggage(seed_conn, {
            **itinerary, "transits": [{"from_leg_order": 1, "to_leg_order": 2,
                                       "recheck_baggage": "false"}],
        }, traveler, [], [])
    rows = list(seed_conn.execute(
        "MATCH (:Itinerary {id:$id})-[:HAS_LEG]->(:FlightLeg)-[:CONNECTS_VIA]->(t:Transit) "
        "RETURN t.mode AS mode, t.recheck_baggage AS recheck", {"id": itinerary["id"]},
    ))
    assert rows == [{"mode": "airside", "recheck": False}]


def test_flat_transit_entry_facts_are_preserved_and_unknown_fields_rejected(seed_conn) -> None:
    itinerary = {
        "id": "itin_flat_transit",
        "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_mode": "airside", "recheck_baggage": False,
             "traveler_enters_country": False, "medication_enters_country": False},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ],
    }
    setup_trip_baggage(seed_conn, itinerary, {"id": "trav_flat_transit"}, [], [])
    rows = list(seed_conn.execute(
        "MATCH (:Itinerary {id:$id})-[:HAS_LEG]->(:FlightLeg)-[:CONNECTS_VIA]->(t:Transit) "
        "RETURN t.traveler_enters_country AS traveler, t.medication_enters_country AS medication",
        {"id": itinerary["id"]},
    ))
    assert rows == [{"traveler": False, "medication": False}]
    with pytest.raises(ValueError, match="Unknown key 'transit'.*transit_to_next"):
        setup_trip_baggage(seed_conn, {
            **itinerary, "legs": [{**itinerary["legs"][0], "transit": {}}, itinerary["legs"][1]],
        }, {"id": "trav_flat_transit"}, [], [])
    import subprocess
    result = subprocess.run([
        "node", "--input-type=module", "-e",
        "import {createCustomTrip} from './web/engine.js'; "
        "try { createCustomTrip(()=>{}, {}, {legs:[{origin:'PEK',destination:'SIN',airline:'SQ',transit:{}}]}); "
        "process.exit(1); } catch(e) { if (!e.message.includes(\"did you mean 'transit_to_next'\")) throw e; }",
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_missing_rule_requires_verification_and_primary_wins(seed_conn) -> None:
    """An uncovered customs checkpoint must require verification."""
    # PEK -> CMB has no captured Sri Lankan customs rule.
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_tpl_cmb",
        "trav_tpl_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_tpl_cmb",
                "name": "PEK -> CMB (Template customs)",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "CA425",
                        "origin": "PEK",
                        "destination": "CMB",
                        "airline": "CA",
                    }
                ],
            },
            "traveler": {"id": "trav_tpl_cmb", "name": "Template Tester"},
            "bags": [{"id": "bag_co_cmb", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_cmb", "item_id": "med_tramadol", "qty": 1},
            ],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    vop_decisions = [d for d in rep["decisions"] if d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL]
    assert any(
        d["airport"] == "CMB" and d["checkpoint_type"] == "destination_customs"
        for d in vop_decisions
    )
    # No synthetic template may be presented as a source or formal ruling.
    cmb_dec = next(d for d in vop_decisions if d["airport"] == "CMB")
    assert not any(
        (a.get("evidence") or {}).get("provenance_tier") == "baseline_template"
        for a in cmb_dec.get("advisories", [])
    )
    assert cmb_dec["evidence"] == [] and cmb_dec["rule_id"] is None

    # Control: PEK -> SIN (SG has primary_excerpt controlled_medication rule) -> pre_approval_required
    rep_sg = check_itinerary_compliance(
        seed_conn,
        "itin_pri_sin",
        "trav_pri_sin",
        trip_payload={
            "itinerary": {
                "id": "itin_pri_sin",
                "name": "PEK -> SIN (Primary customs)",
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
            "traveler": {"id": "trav_pri_sin", "name": "Primary Tester"},
            "bags": [{"id": "bag_co_sin", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_sin", "item_id": "controlled_painkiller", "qty": 1, "substance_class": "controlled_psychotropic"},
            ],
        },
    )
    assert rep_sg["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED


def test_per_checkpoint_first_leg_covered_second_leg_template_still_flags_second(seed_conn) -> None:
    """Variant 1: Leg 1 landside SIN has a captured rule, while CMB has none."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_sin_cmb",
        "trav_sin_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_sin_cmb",
                "name": "PEK -> SIN (landside) -> CMB",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "SQ801",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "SQ",
                        "transit_to_next": {"mode": "landside", "recheck_baggage": True, "traveler_enters_country": True, "medication_enters_country": True},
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
            "traveler": {"id": "trav_sin_cmb", "name": "Multi-Leg Tester"},
            "bags": [{"id": "bag_co_sc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_sc", "item_id": "controlled_painkiller", "qty": 1, "substance_class": "controlled_psychotropic"}],
        },
    )
    sin_cust = [
        d for d in rep["decisions"]
        if d["leg_order"] == 1 and d["airport"] == "SIN" and d["checkpoint_type"] == "transit_customs"
    ]
    cmb_cust = [
        d for d in rep["decisions"]
        if d["leg_order"] == 2 and d["airport"] == "CMB" and d["checkpoint_type"] == "destination_customs"
    ]
    assert len(sin_cust) == 1 and sin_cust[0]["action"] == ACTION_PRE_APPROVAL_REQUIRED
    assert len(cmb_cust) == 1 and cmb_cust[0]["action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_recheck_baggage_toggle_changes_only_transit_checked_checkpoint(seed_conn) -> None:
    """Variant 2: Flipping recheck_baggage changes SIN transit checked checkpoint while keeping other rulings."""
    def _run(recheck: bool):
        return check_itinerary_compliance(
            seed_conn,
            f"itin_recheck_{recheck}",
            f"trav_recheck_{recheck}",
            trip_payload={
                "itinerary": {
                    "id": f"itin_recheck_{recheck}",
                    "name": "PEK -> SIN -> LHR",
                    "legs": [
                        {
                            "leg_order": 1,
                            "flight_no": "CA969",
                            "origin": "PEK",
                            "destination": "SIN",
                            "airline": "CA",
                            "transit_to_next": {"mode": "airside", "recheck_baggage": recheck},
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
                "traveler": {"id": f"trav_recheck_{recheck}", "name": "Recheck Tester"},
                "bags": [
                    {"id": f"bag_co_{recheck}", "bag_type": "carry_on"},
                    {"id": f"bag_ch_{recheck}", "bag_type": "checked"},
                ],
                "items": [
                    {"bag_id": f"bag_ch_{recheck}", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
                    {"bag_id": f"bag_co_{recheck}", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
                ],
            },
        )

    rep_false = _run(False)
    rep_true = _run(True)
    sin_checked_false = [
        d for d in rep_false["decisions"]
        if d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security" and d["placement"] == "checked"
    ]
    sin_checked_true = [
        d for d in rep_true["decisions"]
        if d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security" and d["placement"] == "checked"
    ]
    assert len(sin_checked_false) == 0
    assert len(sin_checked_true) >= 1
    assert any(d["action"] == ACTION_BAN for d in sin_checked_true)

    # Origin PEK decisions must remain identical
    pek_false = sorted((d["name"], d["action"], d["rule_id"]) for d in rep_false["decisions"] if d["airport"] == "PEK")
    pek_true = sorted((d["name"], d["action"], d["rule_id"]) for d in rep_true["decisions"] if d["airport"] == "PEK")
    assert pek_false == pek_true


def test_unknown_transit_fact_surfaces_explicit_question(seed_conn) -> None:
    """Variant 3: Unknown transit_mode or recheck_baggage=None outputs transit_fact_missing prompt."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_unk_tr",
        "trav_unk_tr",
        trip_payload={
            "itinerary": {
                "id": "itin_unk_tr",
                "name": "PEK -> SIN (unknown) -> LHR",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "CA969",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "CA",
                        "transit_to_next": {"mode": "airside", "recheck_baggage": None},
                    },
                    {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
                ],
            },
            "traveler": {"id": "trav_unk_tr", "name": "Unknown Transit"},
            "bags": [{"id": "bag_co_unk", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_unk", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0}],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    tf = [d for d in rep["decisions"] if d.get("checkpoint_type") == "transit_fact_missing"]
    assert len(tf) == 1
    assert "recheck_baggage" in tf[0]["missing_facts"]["missing_fields"]


def test_confirmed_ban_plus_unverified_checkpoint_and_drop_keeps_unverified(seed_conn) -> None:
    """Variant 5: Ban + VERIFY_OFFICIAL_PORTAL both shown; dropping ban still shows VERIFY_OFFICIAL_PORTAL."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_ban_vop",
            "name": "PEK -> CMB",
            "legs": [{"leg_order": 1, "flight_no": "SQ-test", "origin": "PEK", "destination": "CMB", "airline": "SQ"}],
        },
        traveler={"id": "trav_ban_vop", "name": "Dual Risk"},
        bags=[
            {"id": "bag_co_bv", "bag_type": "carry_on"},
            {"id": "bag_ch_bv", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_pb_ch", "bag_id": "bag_ch_bv", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0},
            {"packed_unit_id": "pu_med_co", "bag_id": "bag_co_bv", "item_id": "med_tramadol", "qty": 1},
        ],
    )
    rep1 = check_itinerary_compliance(seed_conn, "itin_ban_vop", "trav_ban_vop")
    assert rep1["overall_action"] == ACTION_BAN
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and d["airport"] == "CMB" for d in rep1["decisions"])

    # Move powerbank to carry_on -> ban resolved, CMB VERIFY_OFFICIAL_PORTAL still visible!
    apply_split_pack(seed_conn, mode="move", packed_unit_id="pu_pb_ch", target_bag_id="bag_co_bv")
    rep2 = check_itinerary_compliance(seed_conn, "itin_ban_vop", "trav_ban_vop")
    assert rep2["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and d["airport"] == "CMB" for d in rep2["decisions"])


def test_solver_preview_idempotent_two_step_residual_and_twin_device_isolation(seed_conn) -> None:
    """Solver preview has no side effects, reports residual customs, and twin devices stay isolated."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_twin_res",
            "name": "PEK -> SIN (landside) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA969",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True, "traveler_enters_country": True, "medication_enters_country": True},
                },
                {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_twin_res", "name": "Twin Tester", "residency_status": "non_uk_resident"},
        bags=[
            {"id": "bag_co_tw", "bag_type": "carry_on"},
            {"id": "bag_ch_tw", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_drone_1", "bag_id": "bag_ch_tw", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_drone_2", "bag_id": "bag_ch_tw", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_med_tw", "bag_id": "bag_co_tw", "item_id": "controlled_painkiller", "qty": 1, "unit_value": 14.0, "drug_schedule": "schedule_2", "substance_class": "controlled_psychotropic"},
        ],
    )

    units_before = list(seed_conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"]
    p1 = solve_minimal_packing_fix(seed_conn, "itin_twin_res", "trav_twin_res", max_depth=2, apply=False)
    p2 = solve_minimal_packing_fix(seed_conn, "itin_twin_res", "trav_twin_res", max_depth=2, apply=False)
    units_after_preview = list(seed_conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"]
    assert units_before == units_after_preview
    assert p1["steps"] == p2["steps"]
    assert p1["resolution_status"] == "improved_with_verification_or_residual"
    assert p1["search_bounds"]["max_depth"] == 2
    assert any("pre_approval_required" in r for r in p1["residual_requirements"])

    # Move ONLY pu_drone_1 to carry_on -> pu_drone_2 must still be banned in checked!
    apply_split_pack(
        seed_conn,
        mode="move",
        packed_unit_id="pu_drone_1",
        target_bag_id="bag_co_tw",
    )
    rep_after_one = check_itinerary_compliance(seed_conn, "itin_twin_res", "trav_twin_res")
    assert rep_after_one["overall_action"] == ACTION_BAN
    drone2_bans = [
        d for d in rep_after_one["decisions"]
        if d["packed_unit_id"] == "pu_drone_2" and d["action"] == ACTION_BAN
    ]
    assert len(drone2_bans) >= 1


def test_claim_checker_flags_out_of_scope_template_and_missing_verification(seed_conn) -> None:
    """verify_agent_claims catches out-of-scope rules and omitted verification warnings."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_chk_cmb",
        "trav_chk_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_chk_cmb",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_chk_cmb", "name": "Claim Tester"},
            "bags": [{"id": "bag_co_chk", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_chk", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0},
                {"bag_id": "bag_co_chk", "item_id": "med_tramadol", "qty": 1},
            ],
        },
    )
    # 1. Citing a rule not in report decisions + omitting verification warning
    res = verify_agent_claims(
        seed_conn,
        "Rule sg_med_carry allows your medication with no issues.",
        rep,
    )
    issue_types = {i["type"] for i in res["issues"]}
    assert not res["passed"]
    assert "out_of_scope_rule_citation" in issue_types
    assert "missing_verification_warning" in issue_types


def test_verified_allow_without_evidence_cannot_win_and_complete_evidence_passes(seed_conn) -> None:
    """A verified=true allow rule without an Evidence node cannot become an authoritative winner."""
    # Insert a verified=true allow rule WITHOUT BACKED_BY Evidence on SG for controlled_medication carry_on
    # Because SG already has sg_med_carry (primary_excerpt), let's test on a custom category or remove sg_med_carry temporarily in memory
    seed_conn.execute(
        "MATCH (c:Country {code: 'LK'}), (rc:RegCategory {code: 'controlled_medication'}) "
        "CREATE (c)-[:ENFORCES {scope: 'customs_landside'}]->(r:RuleTier {"
        "id: 'lk_no_ev_allow', placement: 'carry_on', agg_scope: 'per_customs_entry', "
        "is_catch_all: true, action: 'allow', source: 'LK', verified: true, "
        "notes: 'No-evidence allow rule'})-[:APPLIES_TO]->(rc)"
    )
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_no_ev",
        "trav_no_ev",
        trip_payload={
            "itinerary": {
                "id": "itin_no_ev",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_no_ev", "name": "NoEv Tester"},
            "bags": [{"id": "bag_co_ne", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_ne", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    cmb = [d for d in rep["decisions"] if d["airport"] == "CMB"]
    assert cmb and cmb[0]["action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # Control: complete primary_excerpt evidence on SIN -> pre_approval_required still works
    rep_ok = check_itinerary_compliance(
        seed_conn,
        "itin_ev_ok",
        "trav_ev_ok",
        trip_payload={
            "itinerary": {
                "id": "itin_ev_ok",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_ev_ok", "name": "EvOk Tester"},
            "bags": [{"id": "bag_co_eo", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_eo", "item_id": "controlled_painkiller", "qty": 1, "substance_class": "controlled_psychotropic"}],
        },
    )
    assert rep_ok["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED


def test_cross_domain_conflict_preserves_independent_ban(seed_conn) -> None:
    """When aviation domain has an unresolved conflict, an independent geography ban must NOT be swallowed."""
    # Create two equal-depth (depth=0) aviation rules on SQ for 50-100Wh carry_on with conflicting actions (allow vs airline_approval)
    # AND create a geography ban on CN (PEK origin, depth=1) for 50-100Wh carry_on
    seed_conn.execute(
        "MATCH (sq:Airline {code: 'SQ'}), (rc:RegCategory {code: 'lithium_battery'}) "
        "CREATE (ev1:Evidence {id: 'ev_conf_1', source_url: 'https://sq.example/1', quote: 'Q1', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (ev2:Evidence {id: 'ev_conf_2', source_url: 'https://sq.example/2', quote: 'Q2', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (sq)-[:ENFORCES {scope: 'security_airside'}]->(r1:RuleTier {id: 'sq_conf_allow', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'allow', source: 'SQ', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r1)-[:BACKED_BY]->(ev1), "
        "       (sq)-[:ENFORCES {scope: 'security_airside'}]->(r2:RuleTier {id: 'sq_conf_app', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'airline_approval', source: 'SQ', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r2)-[:BACKED_BY]->(ev2)"
    )
    seed_conn.execute(
        "MATCH (cn:Country {code: 'CN'}), (rc:RegCategory {code: 'lithium_battery'}) "
        "CREATE (ev3:Evidence {id: 'ev_cn_ban', source_url: 'https://caac.example/ban', quote: 'CN ban 75-85Wh', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (cn)-[:ENFORCES {scope: 'security_airside'}]->(r3:RuleTier {id: 'cn_conf_ban', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'ban', source: 'CAAC', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r3)-[:BACKED_BY]->(ev3)"
    )
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_cross_conf",
        "trav_cross_conf",
        trip_payload={
            "itinerary": {
                "id": "itin_cross_conf",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_cross_conf", "name": "Conflict Tester"},
            "bags": [{"id": "bag_co_cc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_cc", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0}],
        },
    )
    assert rep["overall_action"] == ACTION_BAN
    pek_actions = {d["action"] for d in rep["decisions"] if d["airport"] == "PEK"}
    assert ACTION_BAN in pek_actions
    assert ACTION_VERIFY_OFFICIAL_PORTAL in pek_actions


def test_claim_checker_zero_hits_and_contradictory_all_clear_rejected(seed_conn) -> None:
    """Zero-hit reports reject unrelated rules, and contradictory all-clear + VOP text is rejected."""
    # 1. Zero-hit report (empty decisions) + citing unrelated graph rule sg_med_carry -> rejected
    empty_rep = {"overall_action": "allow", "decisions": []}
    res_zero = verify_agent_claims(seed_conn, "Rule sg_med_carry allows your item.", empty_rep)
    assert not res_zero["passed"]
    assert any(i["type"] == "out_of_scope_rule_citation" for i in res_zero["issues"])

    # 2. Report with VERIFY_OFFICIAL_PORTAL at CMB
    rep_vop = check_itinerary_compliance(
        seed_conn,
        "itin_vop_cc",
        "trav_vop_cc",
        trip_payload={
            "itinerary": {
                "id": "itin_vop_cc",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_vop_cc", "name": "VOP Tester"},
            "bags": [{"id": "bag_co_vc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_vc", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    bad = verify_agent_claims(seed_conn, "Everything is allowed. Official rules apply.", rep_vop)
    assert not bad["passed"]
    assert any(i["type"] == "contradictory_all_clear_with_pending_verification" for i in bad["issues"])

    good = verify_agent_claims(
        seed_conn,
        "Verification required at CMB destination customs; check the official portal before departure.",
        rep_vop,
    )
    assert good["passed"]


def test_installed_vs_spare_vs_detached_battery_states(seed_conn) -> None:
    """Installed battery in checked device requires verification when evidence only covers spare/detached."""
    rep_inst = check_itinerary_compliance(
        seed_conn,
        "itin_inst_chk",
        "trav_inst_chk",
        trip_payload={
            "itinerary": {
                "id": "itin_inst_chk",
                "name": "PEK -> SIN (installed)",
                "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
            },
            "traveler": {"id": "trav_inst_chk", "name": "Installed Tester"},
            "bags": [{"id": "bag_chk_inst", "bag_type": "checked"}],
            "items": [{"bag_id": "bag_chk_inst", "item_id": "drone_dji_mini", "qty": 1}],
        },
    )
    assert rep_inst["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # SQ explicitly bans checked spare batteries; installed devices remain separate.
    rep_spare = check_itinerary_compliance(
        seed_conn,
        "itin_spare_chk",
        "trav_spare_chk",
        trip_payload={
            "itinerary": {
                "id": "itin_spare_chk",
                "name": "PEK -> SIN (spare)",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_spare_chk", "name": "Spare Tester"},
            "bags": [{"id": "bag_chk_sp", "bag_type": "checked"}],
            "items": [{"bag_id": "bag_chk_sp", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0}],
        },
    )
    assert rep_spare["overall_action"] == ACTION_BAN


def test_uk_controlled_med_four_cases_and_placements(seed_conn) -> None:
    """UK controlled meds validate 30d, 90d boundary, >3m (120d), and unknown supply across carry_on and checked, plus missing schedule/residency."""
    def _run(days, placement="carry_on", drug_schedule="schedule_2", residency_status="non_uk_resident", trip_date=None):
        return check_itinerary_compliance(
            seed_conn,
            f"itin_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
            f"trav_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
            trip_date=trip_date,
            trip_payload={
                "itinerary": {
                    "id": f"itin_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
                    "name": "JFK -> LHR",
                    "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
                },
                "traveler": {
                    "id": f"trav_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
                    "name": "UK Med Tester",
                    "residency_status": residency_status,
                },
                "bags": [{"id": f"bag_{placement}_{days}", "bag_type": placement}],
                "items": [
                    {
                        "bag_id": f"bag_{placement}_{days}",
                        "item_id": "med_tramadol",
                        "qty": 1,
                        "unit_value": days,
                        "drug_schedule": drug_schedule,
                    }
                ],
            },
        )

    # 1. 30 days (carry_on vs checked)
    co_30 = _run(30.0, "carry_on")
    assert co_30["overall_action"] == "documentation_required"
    chk_30 = _run(30.0, "checked")
    chk_30_actions = {d["rule_id"]: d["action"] for d in chk_30["decisions"]}
    assert chk_30_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_30_actions.get("uk_med_carry_le_90d") == "documentation_required"
    supply = next(d for d in chk_30["decisions"] if d["rule_id"] == "uk_med_carry_le_90d")
    stored = list(seed_conn.execute(
        "MATCH (:RuleTier {id:$rule})-[:BACKED_BY]->(e:Evidence) RETURN e.id AS id, e.quote AS quote",
        {"rule": "uk_med_carry_le_90d"},
    ))[0]
    assert supply["evidence_id"] == stored["id"]
    assert supply["evidence"][0]["quote"] == stored["quote"]
    historical = _run(30.0, "checked", trip_date="2025-01-01")
    historical_supply = next(d for d in historical["decisions"] if d["decision_id"].endswith("::supply_obligation"))
    assert historical_supply["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert historical_supply["evidence"] == [] and historical_supply["rule_id"] is None
    assert "temporal_scope_unknown" in historical_supply["missing_evidence_reasons"]

    # 2. 90-day boundary (carry_on vs checked)
    co_90 = _run(90.0, "carry_on")
    assert co_90["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_boundary" in co_90["decisions"][0]["missing_facts"]["missing_fields"]
    chk_90 = _run(90.0, "checked")
    chk_90_actions = {d["rule_id"]: d["action"] for d in chk_90["decisions"]}
    assert chk_90_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_90_actions.get("uk_med_carry_gt_90d") == ACTION_VERIFY_OFFICIAL_PORTAL

    # 3. >3 months / 120 days (carry_on vs checked)
    co_120 = _run(120.0, "carry_on")
    assert co_120["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "home_office_licence_and_exceptional_circumstances" in co_120["decisions"][0]["missing_facts"]["missing_fields"]
    chk_120 = _run(120.0, "checked")
    chk_120_actions = {d["rule_id"]: d["action"] for d in chk_120["decisions"]}
    assert chk_120_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_120_actions.get("uk_med_carry_gt_90d") == ACTION_VERIFY_OFFICIAL_PORTAL

    # 4. Unknown supply_days (carry_on vs checked)
    co_unk = _run(None, "carry_on")
    assert co_unk["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "supply_days" in co_unk["decisions"][0]["missing_facts"]["missing_fields"]
    chk_unk = _run(None, "checked")
    chk_unk_actions = {d["rule_id"]: d["action"] for d in chk_unk["decisions"]}
    assert chk_unk_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert ACTION_VERIFY_OFFICIAL_PORTAL in chk_unk_actions.values()
    unknown_supply = next(d for d in chk_unk["decisions"] if d["decision_id"].endswith("::supply_obligation"))
    assert unknown_supply["evidence_id"] is None and unknown_supply["evidence"] == []

    seed_conn.execute(
        "MATCH (:RuleTier {id:'uk_med_carry_le_90d'})-[b:BACKED_BY]->(:Evidence) DELETE b"
    )
    no_supply_evidence = _run(30.0, "checked")
    missing_supply = next(d for d in no_supply_evidence["decisions"] if d["decision_id"].endswith("::supply_obligation"))
    assert missing_supply["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert missing_supply["evidence"] == []
    assert "missing_supply_rule_evidence" in missing_supply["missing_evidence_reasons"]
    seed_conn.execute(
        "MATCH (r:RuleTier {id:'uk_med_carry_le_90d'}), "
        "(e:Evidence {id:'ev_uk_controlled_drugs_le_90d'}) MERGE (r)-[:BACKED_BY]->(e)"
    )

    # 5. Missing drug_schedule or residency_status even with 30 days -> must NOT auto-approve/document from unit_value alone
    co_no_sched = _run(30.0, "carry_on", drug_schedule=None, residency_status=None)
    assert co_no_sched["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "drug_schedule" in co_no_sched["decisions"][0]["missing_facts"]["missing_fields"]
    assert "residency_status" in co_no_sched["decisions"][0]["missing_facts"]["missing_fields"]

    # 6. UK resident + foreign prescription (30 days, schedule_3, carry_on) -> DFLU contact required (VERIFY_OFFICIAL_PORTAL)
    rep_uk_res_foreign = check_itinerary_compliance(
        seed_conn,
        "itin_uk_res_foreign_30d",
        "trav_uk_res_foreign_30d",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_res_foreign_30d",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {
                "id": "trav_uk_res_foreign_30d",
                "name": "UK Resident Foreign Rx",
                "residency_status": "uk_resident",
                "prescription_origin": "foreign_prescriber",
            },
            "bags": [{"id": "bag_uk_rf", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_uk_rf",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 30.0,
                    "drug_schedule": "schedule_3",
                }
            ],
        },
    )
    assert rep_uk_res_foreign["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "dflu_contact_required_for_uk_resident_foreign_rx" in rep_uk_res_foreign["decisions"][0]["missing_facts"]["missing_fields"]

    # 7. Unrecognized enum values (residency_status="anything", drug_schedule="nonsense") -> VERIFY_OFFICIAL_PORTAL
    rep_bad_enums = _run(30.0, "carry_on", drug_schedule="nonsense", residency_status="anything")
    assert rep_bad_enums["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    bad_fields = rep_bad_enums["decisions"][0]["missing_facts"]["missing_fields"]
    assert "invalid_drug_schedule" in bad_fields
    assert "invalid_residency_status" in bad_fields

    # 8. 89-day near-boundary without dates -> VERIFY_OFFICIAL_PORTAL; explicit dates under vs >= 3 calendar months
    co_89 = _run(89.0, "carry_on")
    assert co_89["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_boundary" in co_89["decisions"][0]["missing_facts"]["missing_fields"]

    rep_dates_under = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_under",
        "trav_uk_dates_under",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_under",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_under", "name": "Dates Under", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_du", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_du",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 89.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-05-29",
                }
            ],
        },
    )
    assert rep_dates_under["overall_action"] == "documentation_required"

    # Conflicting supply_days (10) vs supply_start_date..supply_end_date (89d) -> VERIFY_OFFICIAL_PORTAL
    rep_dates_conflict = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_conflict",
        "trav_uk_dates_conflict",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_conflict",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_conflict", "name": "Dates Conflict", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_dc", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_dc",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 10.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-05-29",
                }
            ],
        },
    )
    assert rep_dates_conflict["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "conflicting_supply_days_and_dates" in rep_dates_conflict["decisions"][0]["missing_facts"]["missing_fields"]

    rep_dates_over = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_over",
        "trav_uk_dates_over",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_over",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_over", "name": "Dates Over", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_do", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_do",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 89.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-06-01",
                }
            ],
        },
    )
    assert rep_dates_over["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_limit_reached_or_exceeded" in rep_dates_over["decisions"][0]["missing_facts"]["missing_fields"]


def test_aerosol_and_powerbank_copack_not_official_ban(seed_conn) -> None:
    """80ml personal aerosol + 74Wh power bank in same carry-on must NOT emit an official ban."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_aerosol_pb_ok",
        "trav_aerosol_pb_ok",
        trip_payload={
            "itinerary": {
                "id": "itin_aerosol_pb_ok",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_aerosol_pb_ok", "name": "Normal Traveler"},
            "bags": [{"id": "bag_ap_co", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_ap_co", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 80.0},
                {"bag_id": "bag_ap_co", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
            ],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert all(d["action"] != ACTION_BAN for d in rep["decisions"])
    assert rep["bag_constraint_violations"] == []


@pytest.mark.parametrize("placement,volume,quantity", [("carry_on", 80, 20), ("carry_on", 120, 1), ("checked", 120, 1)])
def test_liquid_policy_requires_verification_without_invented_ban(seed_conn, placement, volume, quantity) -> None:
    rep = check_itinerary_compliance(seed_conn, "itin_liquid_scope", "trav_liquid_scope", trip_payload={
        "itinerary": {"id": "itin_liquid_scope", "legs": [{"leg_order": 1, "origin": "LHR", "destination": "SIN", "airline": "SQ"}]},
        "traveler": {"id": "trav_liquid_scope"},
        "bags": [{"id": "bag_liquid_scope", "bag_type": placement}],
        "items": [{"bag_id": "bag_liquid_scope", "item_id": "shampoo_120ml", "qty": quantity, "unit_value": volume}],
    })
    liquid = [d for d in rep["decisions"] if d["reg_category"] == "liquid_aerosol_gel"]
    assert liquid and rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert all(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and d["rule_id"] is None and not d["evidence"] and not d["decisive_edges"] for d in liquid)
    assert all("liquid_airport_policy_and_exemptions" in d["missing_facts"]["missing_fields"] for d in liquid)
    assert not rep["aggregation_violations"]


@pytest.mark.parametrize("terminal,capacity,profile,container,travel_date,expected", [
    ("T2", 2000, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_ALLOW),
    ("3", 120, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_ALLOW),
    ("5", 120, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_ALLOW),
    ("4", 120, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    (None, 120, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", None, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", 2001, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", 119, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", 120, None, "nonmetal_noninsulated", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", 120, "ordinary_shampoo_nonhazardous", "metal", "2026-12-10", ACTION_VERIFY_OFFICIAL_PORTAL),
    ("3", 120, "ordinary_shampoo_nonhazardous", "nonmetal_noninsulated", "2026-12-09", ACTION_VERIFY_OFFICIAL_PORTAL),
])
def test_heathrow_shampoo_scoped_by_terminal_and_container(seed_conn, terminal, capacity, profile, container, travel_date, expected) -> None:
    payload = {
        "itinerary": {"id": "itin_lhr_liquid", "legs": [{"leg_order": 1, "origin": "LHR", "destination": "JFK", "airline": "BA", "origin_terminal": terminal}]},
        "traveler": {"id": "trav_lhr_liquid"}, "bags": [{"id": "bag_lhr_liquid", "bag_type": "carry_on"}],
        "items": [{"bag_id": "bag_lhr_liquid", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120,
                   "liquid_profile": profile, "liquid_container_type": container, "liquid_capacity_ml": capacity}],
    }
    rep = check_itinerary_compliance(seed_conn, "itin_lhr_liquid", "trav_lhr_liquid", trip_payload=payload, trip_date=travel_date)
    assert rep["overall_action"] == expected
    decision = next(d for d in rep["decisions"] if d["airport"] == "LHR" and d["checkpoint_type"] == "origin_security")
    if expected == ACTION_ALLOW:
        assert decision["rule_id"] == "lhr_t235_shampoo_carry_2l"
        assert decision["evidence"][0]["source_url"].startswith("https://www.heathrow.com/")
        assert decision["triggered_facts"]["liquid_capacity_ml"] == capacity
    else:
        assert decision["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and decision["rule_id"] is None


def test_liquid_facts_and_terminal_invalidate_solver_preview(seed_conn) -> None:
    from src.engine.engine import _compute_state_snapshot
    setup_trip_baggage(seed_conn,
        itinerary={"id": "itin_lhr_snapshot", "legs": [{"leg_order": 1, "origin": "LHR", "destination": "JFK", "airline": "BA", "origin_terminal": "3"}]},
        traveler={"id": "trav_lhr_snapshot"}, bags=[{"id": "bag_lhr_snapshot", "bag_type": "carry_on"}],
        items=[{"packed_unit_id": "pu_lhr_snapshot", "bag_id": "bag_lhr_snapshot", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120,
                "liquid_profile": "ordinary_shampoo_nonhazardous", "liquid_container_type": "nonmetal_noninsulated", "liquid_capacity_ml": 120}])
    before = _compute_state_snapshot(seed_conn, "itin_lhr_snapshot", "trav_lhr_snapshot")
    seed_conn.execute("MATCH (fl:FlightLeg {id:'itin_lhr_snapshot_leg_1'}) SET fl.origin_terminal='4'")
    after_terminal = _compute_state_snapshot(seed_conn, "itin_lhr_snapshot", "trav_lhr_snapshot")
    assert before["state_digest"] != after_terminal["state_digest"]
    seed_conn.execute("MATCH (u:PackedUnit {id:'pu_lhr_snapshot'}) SET u.liquid_capacity_ml=2001")
    after_capacity = _compute_state_snapshot(seed_conn, "itin_lhr_snapshot", "trav_lhr_snapshot")
    assert after_terminal["state_digest"] != after_capacity["state_digest"]


def test_heathrow_transit_permission_does_not_clear_other_airports(seed_conn) -> None:
    rep = check_itinerary_compliance(seed_conn, "itin_lhr_transit", "trav_lhr_transit", trip_date="2026-12-10", trip_payload={
        "itinerary": {"id": "itin_lhr_transit", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "LHR", "airline": "CA", "transit_to_next": {"mode": "airside", "recheck_baggage": False}},
            {"leg_order": 2, "origin": "LHR", "destination": "JFK", "airline": "BA", "origin_terminal": "3"},
        ]},
        "traveler": {"id": "trav_lhr_transit"}, "bags": [{"id": "bag_lhr_transit", "bag_type": "carry_on"}],
        "items": [{"bag_id": "bag_lhr_transit", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120,
                   "liquid_profile": "ordinary_shampoo_nonhazardous", "liquid_container_type": "nonmetal_noninsulated", "liquid_capacity_ml": 120}],
    })
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["airport"] == "PEK" and d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL for d in rep["decisions"])
    assert any(d["airport"] == "LHR" and d["checkpoint_type"] == "transit_security" and d["rule_id"] == "lhr_t235_shampoo_carry_2l" and d["action"] == ACTION_ALLOW for d in rep["decisions"])


def test_solver_prefers_battery_move_over_dropping_liquid_with_residual_verification(seed_conn) -> None:
    setup_trip_baggage(seed_conn,
        itinerary={"id": "itin_residual", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "NRT", "airline": "SQ"}]},
        traveler={"id": "trav_residual"},
        bags=[{"id": "bag_residual_co", "bag_type": "carry_on"}, {"id": "bag_residual_ch", "bag_type": "checked"}],
        items=[{"packed_unit_id": "pu_residual_liquid", "bag_id": "bag_residual_co", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 80},
               {"packed_unit_id": "pu_residual_battery", "bag_id": "bag_residual_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77}])
    plan = solve_minimal_packing_fix(seed_conn, "itin_residual", "trav_residual", max_depth=2, allow_drop=True, apply=True)
    assert plan["selected_option"] == "keep_all_items" and plan["applied"]
    assert not plan["found"] and plan["after_overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert plan["resolution_status"] == "improved_with_verification_or_residual"
    assert len(plan["steps"]) == 1 and plan["steps"][0]["packed_unit_id"] == "pu_residual_battery"
    assert plan["steps"][0]["mode"] == "move"
    assert any("VERIFY_OFFICIAL_PORTAL" in item for item in plan["residual_requirements"])


def test_uk_schedule_1_dedicated_rule_and_coexisting_missing_facts(seed_conn) -> None:
    """UK Schedule 1 selects uk_med_carry_schedule_1 + ev_uk_controlled_drugs_schedule_1 and preserves coexisting missing facts."""
    rep_clean = check_itinerary_compliance(
        seed_conn,
        "itin_uk_sched1_clean",
        "trav_uk_sched1_clean",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_sched1_clean",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_sched1_clean", "name": "Sched1 Tester", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_s1", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_s1", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": "schedule_1"}
            ],
        },
    )
    assert rep_clean["overall_action"] == "pre_approval_required"
    dec_s1 = rep_clean["decisions"][0]
    assert dec_s1["rule_id"] == "uk_med_carry_schedule_1"
    assert dec_s1["evidence_id"] == "ev_uk_controlled_drugs_schedule_1"
    assert dec_s1["matched_rule"]["rule_id"] == "uk_med_carry_schedule_1"

    # Coexisting invalid residency + missing supply_days must STILL be surfaced alongside Schedule 1 licence
    rep_coexist = check_itinerary_compliance(
        seed_conn,
        "itin_uk_sched1_coexist",
        "trav_uk_sched1_coexist",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_sched1_coexist",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_sched1_coexist", "name": "Sched1 Coexist", "residency_status": "anything"},
            "bags": [{"id": "bag_s1c", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_s1c", "item_id": "med_tramadol", "qty": 1, "unit_value": None, "drug_schedule": "schedule_1"}
            ],
        },
    )
    assert any(d["rule_id"] == "uk_med_carry_schedule_1" and d["action"] == "pre_approval_required" for d in rep_coexist["decisions"])
    fact_vops = [d for d in rep_coexist["decisions"] if d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL]
    assert len(fact_vops) == 1
    assert "invalid_residency_status" in fact_vops[0]["missing_facts"]["missing_fields"]
    assert "supply_days" in fact_vops[0]["missing_facts"]["missing_fields"]


def test_input_contract_validation_negative_and_continuity(seed_conn) -> None:
    """Reject negative unit_value, non-positive qty, discontinuous legs, and catch negative supply_days in helper."""
    from src.engine.engine import _check_uk_controlled_med_facts

    mf, _ = _check_uk_controlled_med_facts({"unit_value": -5, "drug_schedule": "schedule_2", "residency_status": "non_uk_resident"})
    assert "invalid_supply_days" in mf

    with pytest.raises(ValueError, match="finite non-negative"):
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "itin_neg", "name": "PEK->SIN", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"}]},
            traveler={"id": "trav_neg", "name": "Neg"},
            bags=[{"id": "bag_neg", "bag_type": "carry_on"}],
            items=[{"bag_id": "bag_neg", "item_id": "med_tramadol", "qty": 1, "unit_value": -5}],
        )

    with pytest.raises(ValueError, match="Discontinuous itinerary"):
        setup_trip_baggage(
            seed_conn,
            itinerary={
                "id": "itin_disc",
                "name": "PEK->SIN / NRT->LHR",
                "legs": [
                    {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"},
                    {"leg_order": 2, "origin": "NRT", "destination": "LHR", "airline": "SQ"},
                ],
            },
            traveler={"id": "trav_disc", "name": "Disc"},
            bags=[{"id": "bag_disc", "bag_type": "carry_on"}],
            items=[],
        )


def test_post_hoc_override_clears_contradicting_rule_and_evidence(seed_conn) -> None:
    """When UK missing facts flip carry_on action to VERIFY_OFFICIAL_PORTAL, rule_id/evidence_id/matched_rule must be None."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_ov", "name": "PEK->LHR", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "LHR", "airline": "BA"}]},
        traveler={"id": "trav_ov", "name": "Override Check", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_ov_co", "bag_type": "carry_on"}],
        items=[{"bag_id": "bag_ov_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": None}],
    )
    rep = check_itinerary_compliance(seed_conn, "itin_ov", "trav_ov", trip_date="2026-06-01")
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    d0 = rep["decisions"][0]
    assert d0["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert d0["rule_id"] is None
    assert d0["evidence_id"] is None
    assert d0["matched_rule"] is None


def test_sg_hsa_transit_counterfactual_suite(seed_conn) -> None:
    """Singapore HSA transit: airside vs landside vs traveler-only entry vs unknown vs prohibited."""
    def _run_sg(transit_mode: str, trav_enters, med_enters, substance_class: str):
        setup_trip_baggage(
            seed_conn,
            itinerary={
                "id": "itin_sg_hsa",
                "name": "PEK->SIN->LHR",
                "legs": [
                    {
                        "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                        "transit_to_next": {
                            "mode": transit_mode,
                            "recheck_baggage": False,
                            "traveler_enters_country": trav_enters,
                            "medication_enters_country": med_enters,
                        },
                    },
                    {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
                ],
            },
            traveler={"id": "trav_sg_hsa", "name": "HSA Traveler", "residency_status": "non_uk_resident"},
            bags=[{"id": "bag_sg_co", "bag_type": "carry_on"}],
            items=[{
                "bag_id": "bag_sg_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
                "drug_schedule": "schedule_3", "substance_class": substance_class,
            }],
        )
        return check_itinerary_compliance(seed_conn, "itin_sg_hsa", "trav_sg_hsa", trip_date="2026-12-10")

    # A: Airside transit, medication stays airside -> no SG pre_approval_required
    rep_a = _run_sg("airside", False, False, "controlled_psychotropic")
    sin_a = [d for d in rep_a["decisions"] if d["airport"] == "SIN"]
    assert all(d["action"] != "pre_approval_required" for d in sin_a)
    assert any(d["rule_id"] == "sg_med_transit_airside_carry" and d["action"] == ACTION_ALLOW for d in sin_a)

    # B: Landside transit, medication enters SG -> pre_approval_required
    rep_b = _run_sg("landside", True, True, "controlled_psychotropic")
    sin_b = [d for d in rep_b["decisions"] if d["airport"] == "SIN"]
    assert any(d["rule_id"] == "sg_med_carry" and d["action"] == "pre_approval_required" for d in sin_b)

    # C: Traveler enters SG, medication stays airside -> do NOT equate traveler entry with med entry
    rep_c = _run_sg("airside", True, False, "controlled_psychotropic")
    sin_c = [d for d in rep_c["decisions"] if d["airport"] == "SIN"]
    assert all(d["action"] != "pre_approval_required" for d in sin_c)

    # D: Unknown substance_class at SIN -> VERIFY_OFFICIAL_PORTAL
    rep_d = _run_sg("airside", False, False, "unknown")
    sin_d = [d for d in rep_d["decisions"] if d["airport"] == "SIN"]
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and "substance_class" in (d.get("missing_facts") or {}).get("missing_fields", []) for d in sin_d)

    # E: Prohibited substance in airside transit -> BAN (cannot use transit exemption)
    rep_e = _run_sg("airside", False, False, "prohibited")
    assert rep_e["overall_action"] == ACTION_BAN
    sin_e = [d for d in rep_e["decisions"] if d["airport"] == "SIN"]
    assert any(d["rule_id"] == "sg_med_prohibited_carry" and d["action"] == ACTION_BAN for d in sin_e)

    # F: Unknown medication_enters_country with recheck_baggage=True -> VERIFY_OFFICIAL_PORTAL (do not guess from recheck)
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_sg_unk_med",
            "name": "PEK->SIN->LHR",
            "legs": [
                {
                    "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                    "transit_to_next": {
                        "mode": "airside",
                        "recheck_baggage": True,
                        "traveler_enters_country": None,
                        "medication_enters_country": None,
                    },
                },
                {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_sg_unk_med", "name": "Unknown Med Entry", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_sg_chk", "bag_type": "checked"}],
        items=[{
            "bag_id": "bag_sg_chk", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
            "drug_schedule": "schedule_3", "substance_class": "controlled_psychotropic",
        }],
    )
    rep_f = check_itinerary_compliance(seed_conn, "itin_sg_unk_med", "trav_sg_unk_med", trip_date="2026-12-09")
    sin_f = [d for d in rep_f["decisions"] if d["airport"] == "SIN"]
    assert any(
        d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
        and "medication_enters_country" in (d.get("missing_facts") or {}).get("missing_fields", [])
        and d["rule_id"] is None
        for d in sin_f
    )


def test_sq_power_bank_2026_counterfactual_suite(seed_conn) -> None:
    """SQ policies: placement, Wh tiers, across-bag count, evidence date and carrier swaps."""
    def _run_sq(airline: str, trip_date: str, bags_spec: list, items_spec: list):
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "itin_sq_pb", "name": "PEK->SIN", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": airline}]},
            traveler={"id": "trav_sq_pb", "name": "SQ PB Traveler"},
            bags=bags_spec,
            items=items_spec,
        )
        return check_itinerary_compliance(seed_conn, "itin_sq_pb", "trav_sq_pb", trip_date=trip_date)

    # 1. Checked 74Wh -> ban
    r_chk = _run_sq("SQ", "2026-04-15", [{"id": "b_chk", "bag_type": "checked"}], [{"bag_id": "b_chk", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}])
    assert r_chk["overall_action"] == ACTION_BAN

    # 2. The present quantity source does not establish its historical start.
    r_co_74 = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}])
    assert r_co_74["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    r_current = _run_sq("SQ", "2026-12-10", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}])
    current_decision = next(d for d in r_current["decisions"] if d["rule_id"] == "sq_pb_carry_0_100")
    assert "effective_from unknown" in current_decision["evidence"][0]["temporal_basis"]

    # 3. Historical applicability of the current quantity source is unknown.
    r_co_111 = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "pb_30000mah_111wh", "qty": 1, "unit_value": 111.0}])
    assert r_co_111["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # The 100-160Wh quantity limit counts power banks together with other
    # spare batteries in that tier, not smaller or installed batteries.
    def mixed_spares(value: float, state: str, date: str):
        return _run_sq(
            "SQ", date, [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
            [{"bag_id": "b_co1", "item_id": "pb_30000mah_111wh", "qty": 1, "unit_value": 111.0},
             {"bag_id": "b_co2", "item_id": "spare_drone_bat_77wh", "qty": 2,
              "unit_value": value, "battery_state": state}],
        )

    for value in (100.01, 160.0):
        result = mixed_spares(value, "spare", "2026-12-10")
        violation = next(v for v in result["aggregation_violations"] if v["rule_id"] == "sq_pb_carry_100_160")
        assert violation["action"] == ACTION_BAN and violation["total_qty"] == 3
    for value, state in ((100.0, "spare"), (111.0, "installed")):
        result = mixed_spares(value, state, "2026-12-10")
        assert not any(v["rule_id"] == "sq_pb_carry_100_160" for v in result["aggregation_violations"])
    earlier_mixed = mixed_spares(111.0, "spare", "2026-12-09")
    assert not any(v["rule_id"] == "sq_pb_carry_100_160" for v in earlier_mixed["aggregation_violations"])
    for state in ("unknown", "installed"):
        uncertain = _run_sq(
            "SQ", "2026-12-10", [{"id": "b_co1", "bag_type": "carry_on"}],
            [{"bag_id": "b_co1", "item_id": "pb_30000mah_111wh", "qty": 1,
              "unit_value": 111.0, "battery_state": state},
             {"bag_id": "b_co1", "item_id": "spare_drone_bat_77wh", "qty": 2, "unit_value": 111.0}],
        )
        assert uncertain["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
        assert any(d["item_id"] == "pb_30000mah_111wh" and
                   "battery_state" in (d.get("missing_facts") or {}).get("missing_fields", [])
                   for d in uncertain["decisions"])
    source = list(seed_conn.execute(
        "MATCH (r:RuleTier {id:'sq_pb_carry_100_160'})-[:BACKED_BY]->(e:Evidence) "
        "RETURN r.effective_from AS start, e.exact_quote AS quote, e.effective_date AS effective_date, e.source_url AS url"
    ))[0]
    assert source["start"] == "2026-12-10" and source["effective_date"] == "Unknown"
    assert "Maximum of 2 pieces per passenger" in source["quote"] and "Prior approval" in source["quote"]
    assert source["url"] == "https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/"

    # 4. 3 power banks split across 2 carry-on bags -> BAN (per-person cap 2)
    r_3_across_2 = _run_sq(
        "SQ", "2026-12-10",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_3_across_2["overall_action"] == ACTION_BAN
    assert r_3_across_2["aggregation_violations"][0]["rule_id"] == "sq_pb_carry_0_100"

    # The current restriction page does not establish when its two-bank cap began.
    r_before_current_snapshot = _run_sq(
        "SQ", "2026-12-09",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
         {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0}],
    )
    assert r_before_current_snapshot["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # 5. The older date and the separate camera battery remain unverified.
    r_2pb_1cam = _run_sq(
        "SQ", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co1", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
        ],
    )
    assert r_2pb_1cam["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # 6. Before SQ's rule but after the ICAO addendum, adoption needs verification.
    r_pre_date = _run_sq(
        "SQ", "2026-04-14",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_pre_date["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # 7. Non-SQ carrier (CA) on 2026-04-15: do not infer adoption or allow.
    r_ca = _run_sq(
        "CA", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_ca["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL for d in r_ca["decisions"])

    # Count mixed capacity tiers together; an SQ 2+1 split must not silently pass.
    r_mixed = _run_sq("SQ", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
         {"bag_id": "b_co2", "item_id": "pb_30000mah_111wh", "qty": 1, "unit_value": 111.0}])
    assert r_mixed["overall_action"] in (ACTION_BAN, ACTION_VERIFY_OFFICIAL_PORTAL)

    r_earlier = _run_sq("CA", "2026-03-26", [{"id": "b_co1", "bag_type": "carry_on"}],
        [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 3, "unit_value": 74.0}])
    assert not any("power_bank_quantity_policy" in (d.get("missing_facts") or {}).get("missing_fields", []) for d in r_earlier["decisions"])

    # 8. Missing Wh capacity in carry-on -> VERIFY_OFFICIAL_PORTAL
    r_unk = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 1, "unit_value": None}])
    assert r_unk["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_incident_inspired_easyjet_may_2026_scenario(seed_conn) -> None:
    """The checked power-bank rule uses a dated policy snapshot, even without Wh."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_inc", "name": "HRG->LTN", "legs": [{"leg_order": 1, "origin": "HRG", "destination": "LTN", "airline": "U2"}]},
        traveler={"id": "trav_inc", "name": "Illustrative Traveler"},
        bags=[{"id": "bag_inc_co", "bag_type": "carry_on"}, {"id": "bag_inc_chk", "bag_type": "checked"}],
        items=[{"packed_unit_id": "pu_inc_pb", "bag_id": "bag_inc_chk", "item_id": "power_bank_unknown_capacity", "qty": 1, "unit_value": None}],
    )
    rep = check_itinerary_compliance(seed_conn, "itin_inc", "trav_inc", trip_date="2026-05-19")
    assert rep["overall_action"] == ACTION_BAN
    assert any(d.get("rule_id") == "u2_checked_power_bank_snapshot_20260511" for d in rep["decisions"])
    before = check_itinerary_compliance(seed_conn, "itin_inc", "trav_inc", trip_date="2026-05-10")
    assert before["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_inc_other", "legs": [{"leg_order": 1, "origin": "HRG", "destination": "LTN", "airline": "CA"}]},
        traveler={"id": "trav_inc_other"},
        bags=[{"id": "bag_inc_other", "bag_type": "checked"}],
        items=[{"bag_id": "bag_inc_other", "item_id": "power_bank_unknown_capacity", "qty": 1, "unit_value": None}],
    )
    other = check_itinerary_compliance(seed_conn, "itin_inc_other", "trav_inc_other", trip_date="2026-05-19")
    assert other["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert not any(d.get("rule_id") == "u2_checked_power_bank_snapshot_20260511" for d in other["decisions"])
    stored = list(seed_conn.execute(
        "MATCH (u:PackedUnit {id:'pu_inc_pb'})-[:INSTANCE_OF]->(i:Item) "
        "RETURN u.unit_value AS capacity, i.id AS item_id"
    ))
    assert stored == [{"capacity": None, "item_id": "power_bank_unknown_capacity"}]
    fix = solve_minimal_packing_fix(seed_conn, "itin_inc", "trav_inc", max_depth=2, allow_drop=False, trip_date="2026-05-19")
    assert fix["applied"] is False


def test_qantas_power_bank_policy_scope_and_dates(seed_conn) -> None:
    def check(item: str, placement: str, value: float, trip_date: str, state: str = "spare", airline: str = "QF") -> dict:
        setup_trip_baggage(
            seed_conn,
            {"id": "itin_qf_policy", "legs": [{"leg_order": 1, "origin": "SIN", "destination": "SYD", "airline": airline}]},
            {"id": "trav_qf_policy"},
            [{"id": "bag_qf_policy", "bag_type": placement}],
            [{"bag_id": "bag_qf_policy", "item_id": item, "qty": 1, "unit_value": value, "battery_state": state}],
        )
        return check_itinerary_compliance(seed_conn, "itin_qf_policy", "trav_qf_policy", trip_date=trip_date)

    checked = check("power_bank_20000", "checked", 74, "2026-12-10")
    assert checked["overall_action"] == ACTION_BAN
    assert any(d["rule_id"] == "qf_power_bank_checked" for d in checked["decisions"])
    assert check("power_bank_20000", "checked", 74, "2026-12-09")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert check("power_bank_20000", "checked", 74, "2026-12-10", airline="CA")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert check("spare_drone_bat_77wh", "checked", 77, "2026-12-10")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    assert check("pb_30000mah_111wh", "carry_on", 111, "2026-12-31")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    future = check("pb_30000mah_111wh", "carry_on", 111, "2027-01-01")
    assert future["overall_action"] == ACTION_BAN
    assert any(d["rule_id"] == "qf_power_bank_carry_gt100_2027" for d in future["decisions"])
    assert check("pb_30000mah_111wh", "carry_on", 100, "2027-01-01")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert check("pb_30000mah_111wh", "carry_on", 111, "2027-01-01", state="unknown")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert check("spare_drone_bat_77wh", "carry_on", 111, "2027-01-01")["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_future_rule_cannot_decide_or_aggregate_without_trip_date(seed_conn) -> None:
    seed_conn.execute(
        "MATCH (a:Airline {code:'BA'}), (c:RegCategory {code:'lithium_battery'}) "
        "CREATE (r:RuleTier {id:'future_qty_test', placement:'carry_on', agg_scope:'per_leg_person', "
        "is_catch_all:true, action:'allow', max_qty_per_person:1, verified:true, effective_from:'2999-01-01'}), "
        "(e:Evidence {id:'future_qty_ev', source_url:'https://example.invalid/future', "
        "quote:'Synthetic future policy', provenance_tier:'primary_excerpt', effective_date:'2999-01-01'}), "
        "(a)-[:ENFORCES {scope:'security_airside'}]->(r), (r)-[:APPLIES_TO]->(c), (r)-[:BACKED_BY]->(e)"
    )
    setup_trip_baggage(
        seed_conn,
        {"id": "itin_future_qty", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "LHR", "airline": "BA"}]},
        {"id": "trav_future_qty"},
        [{"id": "bag_future_qty", "bag_type": "carry_on"}],
        [{"bag_id": "bag_future_qty", "item_id": "spare_drone_bat_77wh", "qty": 2, "unit_value": 77, "battery_state": "spare"}],
    )
    report = check_itinerary_compliance(seed_conn, "itin_future_qty", "trav_future_qty")
    assert report["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert not report["aggregation_violations"]
    assert any("trip_date" in (d.get("missing_facts") or {}).get("missing_fields", []) for d in report["decisions"])
    seed_conn.execute(
        "MATCH (r:RuleTier {id:'future_qty_test'})-[:BACKED_BY]->(e:Evidence) "
        "SET r.effective_from='Unknown', e.effective_date='Unknown', e.last_checked_at='2026-12-10'"
    )
    historical = check_itinerary_compliance(seed_conn, "itin_future_qty", "trav_future_qty", trip_date="2026-12-09")
    assert historical["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert not historical["aggregation_violations"]
    assert any("temporal_scope_unknown" in (d.get("missing_facts") or {}).get("missing_fields", [])
               for d in historical["decisions"])
    current = check_itinerary_compliance(seed_conn, "itin_future_qty", "trav_future_qty", trip_date="2026-12-10")
    assert current["overall_action"] == ACTION_BAN
    assert current["aggregation_violations"]


def test_unknown_effective_date_historical_abstention_and_shared_evidence_isolation(seed_conn) -> None:
    """Unknown effective_date must abstain on historical trip_date (2001-01-01) and shared Evidence.id must not overwrite per-rule interpretation."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_temp_ev",
            "name": "PEK->SIN->LHR",
            "legs": [
                {
                    "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                    "transit_to_next": {
                        "mode": "airside",
                        "recheck_baggage": False,
                        "traveler_enters_country": False,
                        "medication_enters_country": False,
                    },
                },
                {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_temp_ev", "name": "Temporal Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_te_co", "bag_type": "carry_on"}, {"id": "bag_te_chk", "bag_type": "checked"}],
        items=[{
            "bag_id": "bag_te_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
            "drug_schedule": "schedule_3", "substance_class": "controlled_psychotropic",
        }],
    )
    # Historical/pre-snapshot dates (2001-01-01, 2025-12-31, 2026-01-01, 2026-06-01):
    # The current snapshot cannot establish rules before its actual check date.
    for prior_date in ("2001-01-01", "2025-12-31", "2026-01-01", "2026-06-01", "2026-12-09"):
        rep_hist = check_itinerary_compliance(seed_conn, "itin_temp_ev", "trav_temp_ev", trip_date=prior_date)
        sin_hist = [d for d in rep_hist["decisions"] if d["airport"] == "SIN"]
        assert any(
            d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
            and "temporal_scope_unknown" in (d.get("missing_facts") or {}).get("missing_fields", [])
            and d["rule_id"] is None
            for d in sin_hist
        ), f"Expected temporal_scope_unknown abstention on {prior_date}"

    # Snapshot date (2026-12-10) & future date: allow with carry-on interpretation.
    for active_date in ("2026-12-10", "2027-02-01"):
        rep_curr = check_itinerary_compliance(seed_conn, "itin_temp_ev", "trav_temp_ev", trip_date=active_date)
        sin_curr = [d for d in rep_curr["decisions"] if d["airport"] == "SIN" and d["rule_id"] == "sg_med_transit_airside_carry"]
        assert len(sin_curr) >= 1
        assert sin_curr[0]["action"] == ACTION_ALLOW
        ev = sin_curr[0]["evidence"][0]
        assert "carry-on" in (ev.get("interpretation") or "").lower()
        assert "through-checked" not in (ev.get("interpretation") or "").lower()
        assert "2026-12-10" in (ev.get("temporal_basis") or "")

    # WASM parity check before and after the source snapshot.
    import json as _json
    import subprocess as _sub
    wasm_cmd = (
        "import fs from 'node:fs'; "
        "import init, { RelateDb } from './web/vendor/relate-wasm/relate.js'; "
        "import { createCustomTrip, checkItineraryCompliance } from './web/engine.js'; "
        "await init({ module_or_path: fs.readFileSync('./web/vendor/relate-wasm/relate_bg.wasm') }); "
        "const q = JSON.parse(fs.readFileSync('./src/engine/queries.json', 'utf8')); "
        "const db = new RelateDb(); "
        "const exec = (c, p=null) => { const r = JSON.parse(db.execute(c, p ? JSON.stringify(p) : null)); if (r.error) throw new Error(r.error); return r; }; "
        "for (const s of fs.readFileSync('./web/seed/packsafe.seed.cypher', 'utf8').split(/;\\s*\\n/).map(x=>x.trim()).filter(Boolean)) exec(s); "
        "const t = createCustomTrip(exec, q, { name: 'WASM Temp', travelerName: 'WT', "
        "legs: [{origin:'PEK',destination:'SIN',airline:'SQ',flight_no:'SQ801',transit_mode:'airside',recheck_baggage:false,traveler_enters_country:false,medication_enters_country:false},"
        "{origin:'SIN',destination:'LHR',airline:'SQ',flight_no:'SQ322'}], "
        "items: [{item_id:'med_tramadol',bag_type:'carry_on',qty:1,unit_value:14,drug_schedule:'schedule_3',substance_class:'controlled_psychotropic'}] }); "
        "const rHist = checkItineraryCompliance(exec, q, t.itineraryId, t.travelerId, { tripDate: '2026-01-01' }); "
        "const rCurr = checkItineraryCompliance(exec, q, t.itineraryId, t.travelerId, { tripDate: '2026-12-10' }); "
        "const c = createCustomTrip(exec, q, {name:'Combo', travelerName:'Combo', "
        "legs:[{origin:'PEK',destination:'SIN',airline:'SQ',transit_mode:'airside',recheck_baggage:true},"
        "{origin:'SIN',destination:'LHR',airline:'SQ'}], "
        "items:[{item_id:'med_tramadol',bag_type:'checked',qty:1,unit_value:14,drug_schedule:'schedule_3',substance_class:'unknown'}]}); "
        "const rCombo=checkItineraryCompliance(exec,q,c.itineraryId,c.travelerId,{tripDate:'2026-06-01'}); "
        "const u = createCustomTrip(exec,q,{name:'Missing class',travelerName:'Unknown',"
        "legs:[{origin:'PEK',destination:'SIN',airline:'SQ',transit_mode:'airside',recheck_baggage:false,traveler_enters_country:false,medication_enters_country:false},"
        "{origin:'SIN',destination:'LHR',airline:'SQ'}],items:[{item_id:'med_tramadol',bag_type:'carry_on',qty:1,unit_value:14,drug_schedule:'schedule_3'}]}); "
        "const rUnknown=checkItineraryCompliance(exec,q,u.itineraryId,u.travelerId,{tripDate:'2026-12-10'}); "
        "const p = createCustomTrip(exec,q,{name:'Prohibited',travelerName:'P',"
        "legs:[{origin:'PEK',destination:'SIN',airline:'SQ',transit_mode:'airside',recheck_baggage:false,traveler_enters_country:false,medication_enters_country:false},"
        "{origin:'SIN',destination:'LHR',airline:'SQ'}],items:[{item_id:'med_tramadol',bag_type:'carry_on',qty:1,unit_value:14,drug_schedule:'schedule_3',substance_class:' Prohibited '}]}); "
        "const rProhibited=checkItineraryCompliance(exec,q,p.itineraryId,p.travelerId,{tripDate:'2026-12-10'}); "
        "exec(\"MATCH (e:Evidence {id:'ev_sg_hsa_med_transit'}) SET e.last_checked_at = null\"); "
        "const rNoSnapshot=checkItineraryCompliance(exec,q,t.itineraryId,t.travelerId,{tripDate:'2026-12-10'}); "
        "console.log(JSON.stringify({ hist: rHist.decisions.filter(d=>d.airport==='SIN').map(d=>d.action), curr: rCurr.decisions.filter(d=>d.airport==='SIN'&&d.rule_id==='sg_med_transit_airside_carry').map(d=>d.action), combo:rCombo.decisions.filter(d=>d.airport==='SIN'&&d.checkpoint_type==='transit_security').map(d=>d.missing_facts?.missing_fields), matrix:rCombo.checkpoint_matrix, unknown:rUnknown.decisions.filter(d=>d.airport==='SIN'&&d.reg_category==='controlled_medication').map(d=>({action:d.action,fields:d.missing_facts?.missing_fields})), noSnapshot:rNoSnapshot.decisions.filter(d=>d.airport==='SIN'&&d.reg_category==='controlled_medication').map(d=>({action:d.action,fields:d.missing_facts?.missing_fields})), prohibited:rProhibited.decisions.filter(d=>d.airport==='SIN'&&d.reg_category==='controlled_medication').map(d=>({action:d.action,rule:d.rule_id})) }));"
    )
    proc = _sub.run(["node", "--input-type=module", "-e", wasm_cmd], check=True, capture_output=True, text=True)
    wasm_out = _json.loads(proc.stdout.strip().splitlines()[-1])
    assert ACTION_VERIFY_OFFICIAL_PORTAL in wasm_out["hist"]
    assert wasm_out["curr"] and all(a == ACTION_ALLOW for a in wasm_out["curr"])
    assert any({"temporal_scope_unknown", "substance_class", "medication_enters_country"} <= set(fields or []) for fields in wasm_out["combo"])
    assert wasm_out["matrix"]["decided"] >= 0
    assert wasm_out["matrix"]["needs_verification"] <= wasm_out["matrix"]["applicable"]
    assert wasm_out["unknown"] and all(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and "substance_class" in d["fields"] for d in wasm_out["unknown"])
    assert wasm_out["noSnapshot"] and all(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and "snapshot_checked_at" in d["fields"] for d in wasm_out["noSnapshot"])
    assert wasm_out["prohibited"] and all(d["action"] == ACTION_BAN and d["rule"] == "sg_med_prohibited_carry" for d in wasm_out["prohibited"])


def test_combined_unknowns_are_preserved_without_double_count(seed_conn) -> None:
    """Independent unknowns at one checkpoint must survive together and count only once."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_combo", "name": "PEK SIN LHR", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_to_next": {"mode": "airside", "recheck_baggage": True,
                                 "traveler_enters_country": None, "medication_enters_country": None}},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ]},
        traveler={"id": "trav_combo", "name": "Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_combo", "bag_type": "checked"}],
        items=[{"bag_id": "bag_combo", "item_id": "med_tramadol", "qty": 1,
                "unit_value": 14, "drug_schedule": "schedule_3", "substance_class": "unknown"}],
    )
    rep = check_itinerary_compliance(seed_conn, "itin_combo", "trav_combo", trip_date="2026-06-01")
    matches = [d for d in rep["decisions"] if d["airport"] == "SIN"
               and d["checkpoint_type"] == "transit_security"]
    assert matches
    assert {"temporal_scope_unknown", "substance_class", "medication_enters_country"} <= set(
        matches[0]["missing_facts"]["missing_fields"]
    )
    matrix = rep["checkpoint_matrix"]
    assert matrix["decided"] >= 0
    assert matrix["needs_verification"] <= matrix["applicable"]


@pytest.mark.parametrize("substance_class", [None, "", "nonsense"])
def test_singapore_missing_or_invalid_medication_class_is_not_allowed(seed_conn, substance_class) -> None:
    """The HSA transit exemption cannot be assumed when prohibited status is unknown."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_sg_unknown_class", "name": "Transit", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_to_next": {"mode": "airside", "recheck_baggage": False,
                                 "traveler_enters_country": False, "medication_enters_country": False}},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ]},
        traveler={"id": "trav_sg_unknown_class", "name": "Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_unknown_class", "bag_type": "carry_on"}],
        items=[{"bag_id": "bag_unknown_class", "item_id": "med_tramadol", "qty": 1,
                "unit_value": 14, "drug_schedule": "schedule_3", "substance_class": substance_class}],
    )
    report = check_itinerary_compliance(seed_conn, "itin_sg_unknown_class", "trav_sg_unknown_class", trip_date="2026-12-09")
    singapore = [d for d in report["decisions"] if d["airport"] == "SIN" and d["reg_category"] == "controlled_medication"]
    assert singapore
    assert all(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL for d in singapore)
    assert all("substance_class" in d["missing_facts"]["missing_fields"] for d in singapore)


def test_unknown_rule_dates_do_not_invent_snapshot_date(seed_conn) -> None:
    seed_conn.execute("MATCH (e:Evidence {id:'ev_sg_hsa_med_transit'}) SET e.last_checked_at = null")
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_no_snapshot", "name": "Transit", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_to_next": {"mode": "airside", "recheck_baggage": False,
                                 "traveler_enters_country": False, "medication_enters_country": False}},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ]},
        traveler={"id": "trav_no_snapshot", "name": "Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_no_snapshot", "bag_type": "carry_on"}],
        items=[{"bag_id": "bag_no_snapshot", "item_id": "controlled_painkiller", "qty": 1,
                "unit_value": 14, "drug_schedule": "schedule_2", "substance_class": "controlled_psychotropic"}],
    )
    report = check_itinerary_compliance(seed_conn, "itin_no_snapshot", "trav_no_snapshot", trip_date="2026-12-10")
    singapore = [d for d in report["decisions"] if d["airport"] == "SIN" and d["reg_category"] == "controlled_medication"]
    assert singapore and all(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL for d in singapore)
    assert all("snapshot_checked_at" in d["missing_facts"]["missing_fields"] for d in singapore)


@pytest.mark.parametrize("substance_class", ["prohibited", " Prohibited ", "PROHIBITED"])
def test_singapore_prohibited_class_normalizes_case_and_whitespace(seed_conn, substance_class) -> None:
    """Equivalent explicit prohibited classifications must never match the transit exemption."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_prohibited", "name": "Transit", "legs": [
            {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
             "transit_to_next": {"mode": "airside", "recheck_baggage": False,
                                 "traveler_enters_country": False, "medication_enters_country": False}},
            {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
        ]},
        traveler={"id": "trav_prohibited", "name": "Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_prohibited", "bag_type": "carry_on"}],
        items=[{"bag_id": "bag_prohibited", "item_id": "med_tramadol", "qty": 1,
                "unit_value": 14, "drug_schedule": "schedule_3", "substance_class": substance_class}],
    )
    report = check_itinerary_compliance(seed_conn, "itin_prohibited", "trav_prohibited", trip_date="2026-12-10")
    singapore = [d for d in report["decisions"] if d["airport"] == "SIN" and d["reg_category"] == "controlled_medication"]
    assert singapore and all(d["action"] == ACTION_BAN for d in singapore)
    assert all(d["rule_id"] == "sg_med_prohibited_carry" for d in singapore)


def test_faa_checked_spare_rule_does_not_apply_to_installed_batteries(seed_conn) -> None:
    def evaluate(item_id, trip_date):
        suffix = item_id + "_" + trip_date
        itinerary_id, traveler_id, bag_id = "itin_" + suffix, "trav_" + suffix, "bag_" + suffix
        return check_itinerary_compliance(
            seed_conn, itinerary_id, traveler_id, trip_date=trip_date,
            trip_payload={
                "itinerary": {"id": itinerary_id, "legs": [
                    {"leg_order": 1, "origin": "SFO", "destination": "NRT", "airline": "UA"},
                ]},
                "traveler": {"id": traveler_id},
                "bags": [{"id": bag_id, "bag_type": "checked"}],
                "items": [{"bag_id": bag_id, "item_id": item_id, "qty": 1}],
            },
        )

    current = evaluate("spare_drone_bat_77wh", "2026-12-10")
    faa = next(d for d in current["decisions"] if d["rule_id"] == "us_faa_spare_lithium_checked")
    assert faa["action"] == ACTION_BAN
    assert faa["evidence_id"] == "ev_us_faa_spare_lithium_checked"
    installed = evaluate("laptop_workstation_99wh", "2026-12-10")
    assert all(d["rule_id"] != "us_faa_spare_lithium_checked" for d in installed["decisions"])
    historical = evaluate("spare_drone_bat_77wh", "2025-01-01")
    assert all(d["rule_id"] != "us_faa_spare_lithium_checked" for d in historical["decisions"])
