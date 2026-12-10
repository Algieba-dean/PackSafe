"""Property-based tests using Hypothesis to cross-check PackSafe graph engine
against PurePythonOracle across random multi-leg itineraries, bag placements,
interval boundary values, and split-pack/reset invariants.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    reset_session,
)
from src.engine.contracts import ACTION_SEVERITY
from src.eval.oracle import PurePythonOracle

SEED_DB = Path("store/packsafe.seed.rl")
TOPO = json.loads(Path("data/rules/topology.json").read_text(encoding="utf-8"))
CATALOG = json.loads(Path("data/items_catalog.json").read_text(encoding="utf-8"))

# Sample a small topology subset; generated combinations are not flight schedules.
_AIRPORTS = [ap["code"] for ap in TOPO["airports"][:40]]
_AIRLINES = [al["code"] for al in TOPO["airlines"][:30]]
_ITEMS = [
    it
    for it in CATALOG["items"]
    if it["id"]
    in {
        "drone_dji_mini",
        "power_bank_10000",
        "power_bank_20000",
        "power_bank_120wh",
        "ebike_battery_250wh",
        "perfume_100ml",
        "facial_cleanser_80ml",
        "aerosol_deodorant_150ml",
        "vape_device",
        "adhd_stimulant_med",
        "kitchen_knife",
        "laptop_macbook_pro",
    }
]
_BOUNDARY_VALUES = [None, 0.0, 50.0, 99.9, 100.0, 100.1, 160.0, 160.1, 250.0]


@st.composite
def random_trip_strategy(draw: st.DrawFn) -> dict[str, Any]:
    num_legs = draw(st.integers(min_value=1, max_value=3))
    legs: list[dict[str, Any]] = []
    prev_dest = draw(st.sampled_from(_AIRPORTS))
    for i in range(1, num_legs + 1):
        orig = prev_dest
        dest = draw(st.sampled_from([a for a in _AIRPORTS if a != orig]))
        airline = draw(st.sampled_from(_AIRLINES))
        leg: dict[str, Any] = {
            "leg_order": i,
            "flight_no": f"{airline}{100 + i}",
            "origin": orig,
            "destination": dest,
            "airline": airline,
        }
        if i < num_legs:
            leg["transit_mode"] = draw(st.sampled_from(["airside", "landside"]))
            leg["recheck_baggage"] = draw(st.booleans())
        legs.append(leg)
        prev_dest = dest

    bag_choices = draw(
        st.sampled_from(
            [
                [{"id": "bag_co", "bag_type": "carry_on"}],
                [{"id": "bag_ch", "bag_type": "checked"}],
                [
                    {"id": "bag_co", "bag_type": "carry_on"},
                    {"id": "bag_ch", "bag_type": "checked"},
                ],
            ]
        )
    )

    num_items = draw(st.integers(min_value=1, max_value=3))
    items: list[dict[str, Any]] = []
    for idx in range(num_items):
        bag = draw(st.sampled_from(bag_choices))
        include_unknown = draw(st.booleans()) and idx == num_items - 1 and num_items > 1
        if include_unknown:
            items.append(
                {
                    "id": f"u_{idx}",
                    "bag_id": bag["id"],
                    "unresolved_query": "unknown mystery gadget",
                    "qty": 1,
                }
            )
        else:
            item_spec = draw(st.sampled_from(_ITEMS))
            qty = draw(st.integers(min_value=1, max_value=4))
            uv = draw(st.sampled_from(_BOUNDARY_VALUES))
            entry: dict[str, Any] = {
                "id": f"u_{idx}",
                "bag_id": bag["id"],
                "item_id": item_spec["id"],
                "qty": qty,
            }
            effective_uv = uv if uv is not None else item_spec.get("default_unit_value")
            if effective_uv is not None and not item_spec.get("components"):
                entry["unit_value"] = effective_uv
            items.append(entry)

    return {"legs": legs, "bags": bag_choices, "items": items}


@pytest.fixture(scope="module")
def oracle_and_conn():
    oracle = PurePythonOracle()
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "hypothesis_oracle.rl"
        shutil.copy2(SEED_DB, db_path)
        conn = open_store(db_path)
        try:
            yield oracle, conn
        finally:
            conn.close()


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(trip=random_trip_strategy())
def test_graph_engine_matches_pure_python_oracle(oracle_and_conn, trip: dict[str, Any]) -> None:
    oracle, conn = oracle_and_conn
    itin_id = "itin_hyp"
    trav_id = "trav_hyp"

    graph_out = check_itinerary_compliance(
        conn,
        itin_id,
        trav_id,
        trip_payload={
            "itinerary": {"id": itin_id, "name": "Hypothesis Trip", "legs": trip["legs"]},
            "traveler": {"id": trav_id, "name": "Hypothesis Traveler"},
            "bags": trip["bags"],
            "items": trip["items"],
        },
    )
    oracle_out = oracle.evaluate(
        itin_id,
        trav_id,
        trip["legs"],
        {b["id"]: b["bag_type"] for b in trip["bags"]},
        trip["items"],
    )

    assert graph_out["overall_action"] in ACTION_SEVERITY

    # PurePythonOracle models rule/interval/transit/aggregation semantics, while
    # graph_out also enforces bag-level INCOMPATIBLE_WITH / REQUIRES constraints.
    if graph_out["bag_constraint_violations"] or graph_out["requires_violations"]:
        assert ACTION_SEVERITY[graph_out["overall_action"]] >= ACTION_SEVERITY["ban"]
    else:
        assert graph_out["overall_action"] == oracle_out["overall_action"], (
            f"Mismatch on legs={trip['legs']} items={trip['items']}: "
            f"graph={graph_out['overall_action']} oracle={oracle_out['overall_action']}"
        )


@pytest.mark.parametrize(("item_id", "placement", "value", "trip_date"), [
    ("power_bank_20000", "checked", 74, "2026-12-10"),
    ("spare_drone_bat_77wh", "checked", 77, "2026-12-10"),
    ("power_bank_120wh", "carry_on", 120, "2026-12-31"),
    ("power_bank_120wh", "carry_on", 120, "2027-01-01"),
])
def test_oracle_respects_carrier_subtype_and_rule_date(
    oracle_and_conn, item_id: str, placement: str, value: float, trip_date: str,
) -> None:
    oracle, conn = oracle_and_conn
    legs = [{"leg_order": 1, "origin": "SIN", "destination": "SYD", "airline": "QF"}]
    bags = [{"id": "bag_oracle_qf", "bag_type": placement}]
    items = [{"id": "unit_oracle_qf", "bag_id": "bag_oracle_qf", "item_id": item_id,
              "qty": 1, "unit_value": value, "battery_state": "spare"}]
    graph = check_itinerary_compliance(conn, "itin_oracle_qf", "trav_oracle_qf", trip_date=trip_date,
        trip_payload={"itinerary": {"id": "itin_oracle_qf", "legs": legs},
                      "traveler": {"id": "trav_oracle_qf"}, "bags": bags, "items": items})
    reference = oracle.evaluate("itin_oracle_qf", "trav_oracle_qf", legs,
                                {"bag_oracle_qf": placement}, items, trip_date=trip_date)
    assert graph["overall_action"] == reference["overall_action"]


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    airline=st.sampled_from(["CA", "SQ", "NH", "LH", "UA", "EK"]),
    origin=st.sampled_from(["PEK", "PVG", "SIN", "LHR", "FRA", "SFO"]),
    dest=st.sampled_from(["NRT", "ICN", "SYD", "DXB", "YYZ", "ZRH"]),
)
def test_split_pack_and_reset_session_invariants(
    oracle_and_conn, airline: str, origin: str, dest: str
) -> None:
    if origin == dest:
        return
    _, conn = oracle_and_conn
    itin_id = "itin_hyp_split"
    trav_id = "trav_hyp_split"
    before = check_itinerary_compliance(
        conn,
        itin_id,
        trav_id,
        trip_payload={
            "itinerary": {
                "id": itin_id,
                "name": f"{origin}->{dest}",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": f"{airline}101",
                        "origin": origin,
                        "destination": dest,
                        "airline": airline,
                    }
                ],
            },
            "traveler": {"id": trav_id, "name": "Split Traveler"},
            "bags": [
                {"id": "bag_co", "bag_type": "carry_on"},
                {"id": "bag_ch", "bag_type": "checked"},
            ],
            "items": [
                {"packed_unit_id": "pu_drone", "bag_id": "bag_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0}
            ],
        },
    )
    assert before["overall_action"] in {"ban", "VERIFY_OFFICIAL_PORTAL"}

    split_res = apply_split_pack(
        conn,
        mode="move",
        packed_unit_id="pu_drone",
        target_bag_id="bag_co",
    )
    assert split_res["status"] == "ok"

    after = check_itinerary_compliance(conn, itin_id, trav_id)
    # Removing a checked spare can replace a sourced ban with an unresolved
    # carrier check; that is not an independently established new ban.
    assert not any(d["action"] == "ban" for d in after["decisions"])

    reset_session(conn)
    cnt = int(list(conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"])
    assert cnt == 0
