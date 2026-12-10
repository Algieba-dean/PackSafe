"""Tests for Phase 2 & 3: Minimal Packing Fix Solver, Temporal Rules, LearningBatch,
TravelerFeedback, Claim Checker Guardrails, and Keyless HTTP Mock OpenAI Tool-Call E2E."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    list_traveler_feedback,
    open_store,
    register_rule_with_evidence,
    reset_session,
    resolve_items,
    review_traveler_feedback,
    rollback_learning_batch,
    setup_trip_baggage,
    solve_minimal_packing_fix,
    submit_traveler_feedback,
)
from src.engine.guardrails import verify_agent_claims

SEED_DB = Path("store/packsafe.seed.rl")


@pytest.fixture()
def temp_conn(tmp_path: Path):
    db_file = tmp_path / "test_packsafe.rl"
    shutil.copy2(SEED_DB, db_file)
    conn = open_store(db_file)
    try:
        yield conn
    finally:
        conn.close()


def test_minimal_packing_fix_solver_rollback_and_apply(temp_conn) -> None:
    # Put a 20000mAh power bank (74Wh) in checked bag -> BAN under IATA.
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_fix_1",
            "name": "PEK -> SIN",
            "legs": [
                {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
            ],
            "transits": [],
        },
        traveler={"id": "trav_fix_1", "name": "Test Traveler"},
        bags=[
            {"id": "bag_carry", "bag_type": "carry_on"},
            {"id": "bag_checked", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_pb", "bag_id": "bag_checked", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0}
        ],
    )

    plan = solve_minimal_packing_fix(temp_conn, "itin_fix_1", "trav_fix_1", apply=False)
    assert plan["found"] is True
    assert plan["before_overall_action"] == "ban"
    assert plan["after_overall_action"] == "allow"
    assert plan["verified_via_rollback"] is True
    assert len(plan["steps"]) == 1
    assert plan["steps"][0]["mode"] == "move"
    assert plan["steps"][0]["target_bag_id"] == "bag_carry"

    # Verify rollback did NOT mutate the DB
    still_ban = check_itinerary_compliance(temp_conn, "itin_fix_1", "trav_fix_1")
    assert still_ban["overall_action"] == "ban"

    # Now apply=True and verify it becomes ALLOW
    applied_plan = solve_minimal_packing_fix(temp_conn, "itin_fix_1", "trav_fix_1", apply=True)
    assert applied_plan["applied"] is True
    after = check_itinerary_compliance(temp_conn, "itin_fix_1", "trav_fix_1")
    assert after["overall_action"] == "allow"


def test_temporal_rule_filtering_and_learning_batch_rollback(temp_conn) -> None:
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_time_1",
            "name": "PEK -> SIN",
            "legs": [
                {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
            ],
            "transits": [],
        },
        traveler={"id": "trav_time_1", "name": "Time Traveler"},
        bags=[{"id": "bag_carry", "bag_type": "carry_on"}],
        items=[
            {"packed_unit_id": "pu_pb", "bag_id": "bag_carry", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0}
        ],
    )

    # dry_run should NOT persist
    dry_res = register_rule_with_evidence(
        temp_conn,
        evidence={
            "source_url": "https://www.singaporeair.com/future-rule",
            "quote": "Future ban on >50Wh batteries effective 2027-06-01.",
            "effective_date": "2027-06-01",
        },
        verify=True,
        batch_id="batch_test_1",
        dry_run=True,
        rule_spec={
            "jurisdiction_code": "SQ",
            "reg_category": "lithium_battery",
            "enforces_scope": "security_airside",
            "placement": "carry_on",
            "agg_scope": "per_leg_person",
            "min_val": 50.0,
            "max_val": 100.0,
            "action": "ban",
        },
    )
    assert dry_res["status"] == "dry_run"
    assert check_itinerary_compliance(temp_conn, "itin_time_1", "trav_time_1")["overall_action"] == "allow"

    # Real register with effective_date in 2027
    reg_res = register_rule_with_evidence(
        temp_conn,
        evidence={
            "source_url": "https://www.singaporeair.com/future-rule",
            "quote": "Future ban on >50Wh batteries effective 2027-06-01.",
            "effective_date": "2027-06-01",
        },
        verify=True,
        batch_id="batch_test_1",
        dry_run=False,
        rule_spec={
            "jurisdiction_code": "SQ",
            "reg_category": "lithium_battery",
            "enforces_scope": "security_airside",
            "placement": "carry_on",
            "agg_scope": "per_leg_person",
            "min_val": 50.0,
            "max_val": 100.0,
            "action": "ban",
        },
    )
    assert reg_res["status"] == "ok"

    # Trip in 2026-12-15 -> future rule ignored -> allow
    rep_2026 = check_itinerary_compliance(temp_conn, "itin_time_1", "trav_time_1", trip_date="2026-12-15")
    assert rep_2026["overall_action"] == "allow"

    # Trip in 2027-07-01 -> future rule active -> ban
    rep_2027 = check_itinerary_compliance(temp_conn, "itin_time_1", "trav_time_1", trip_date="2027-07-01")
    assert rep_2027["overall_action"] == "ban"

    # Rollback entire batch
    rb = rollback_learning_batch(temp_conn, "batch_test_1")
    assert rb["deleted_nodes"] >= 2
    rep_after_rb = check_itinerary_compliance(temp_conn, "itin_time_1", "trav_time_1", trip_date="2027-07-01")
    assert rep_after_rb["overall_action"] == "allow"


def test_traveler_feedback_and_claim_checker(temp_conn) -> None:
    fb = submit_traveler_feedback(
        temp_conn,
        airport="SIN",
        passed=True,
        note="Cleared Changi T3 transit security with 74Wh power bank in carry-on.",
        rule_id="iata_li_carry_0_100",
    )
    assert fb["status"] == "pending"
    rev = review_traveler_feedback(temp_conn, fb["feedback_id"], "confirm")
    assert rev["status"] == "confirmed"
    all_fb = list_traveler_feedback(temp_conn)
    assert any(r["feedback_id"] == fb["feedback_id"] and r["status"] == "confirmed" for r in all_fb)

    # Claim checker test
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_guard",
            "name": "PEK -> SIN",
            "legs": [
                {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
            ],
            "transits": [],
        },
        traveler={"id": "trav_guard", "name": "Guard Traveler"},
        bags=[{"id": "bag_carry", "bag_type": "carry_on"}],
        items=[
            {"packed_unit_id": "pu_pb", "bag_id": "bag_carry", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0}
        ],
    )
    rep = check_itinerary_compliance(temp_conn, "itin_guard", "trav_guard")
    ok_check = verify_agent_claims(
        temp_conn,
        "Your 74Wh power bank is allowed in carry-on under sq_pb_carry_0_100 (up to 100Wh).",
        rep,
    )
    assert ok_check["passed"] is True

    bad_num_check = verify_agent_claims(
        temp_conn,
        "Your 74Wh power bank is allowed up to 250Wh in carry-on.",
        rep,
    )
    assert bad_num_check["passed"] is False
    assert any(i["type"] == "numeric_mismatch" for i in bad_num_check["issues"])


def test_keyless_http_mock_openai_tool_call_e2e(temp_conn) -> None:
    """Spin up a local loopback HTTP server mimicking OpenAI /v1/chat/completions
    to test the full tool-call -> MCP/Engine -> solver -> verify_agent_claims loop."""
    turn_counter = {"n": 0}

    class MockOpenAIHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            turn_counter["n"] += 1
            n = turn_counter["n"]

            if n == 1:
                payload = {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "resolve_items",
                                            "arguments": json.dumps({"items": [{"item_query": "20k power bank", "qty": 1}]}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            elif n == 2:
                payload = {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "tool_calls": [
                                    {
                                        "id": "call_2",
                                        "type": "function",
                                        "function": {
                                            "name": "solve_minimal_packing_fix",
                                            "arguments": json.dumps(
                                                {"itinerary_id": "itin_e2e", "traveler_id": "trav_e2e", "apply": True}
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            else:
                payload = {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "Moved your 74Wh power bank to carry-on; itinerary is now allow under sq_pb_carry_0_100.",
                            }
                        }
                    ]
                }

            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{port}/v1/chat/completions"

        def _post_chat(messages: list[dict[str, Any]]) -> dict[str, Any]:
            req = urllib.request.Request(
                url,
                data=json.dumps({"model": "mock-gpt", "messages": messages}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        # Turn 1: resolve item
        r1 = _post_chat([{"role": "user", "content": "Check 20k power bank in checked bag PEK->SIN"}])
        tc1 = r1["choices"][0]["message"]["tool_calls"][0]["function"]
        resolved = resolve_items(temp_conn, **json.loads(tc1["arguments"]))
        item_id = resolved["resolved"][0]["item_id"]

        setup_trip_baggage(
            temp_conn,
            itinerary={
                "id": "itin_e2e",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
                "transits": [],
            },
            traveler={"id": "trav_e2e", "name": "E2E Traveler"},
            bags=[
                {"id": "bag_carry", "bag_type": "carry_on"},
                {"id": "bag_checked", "bag_type": "checked"},
            ],
            items=[{"packed_unit_id": "pu_1", "bag_id": "bag_checked", "item_id": item_id, "qty": 1, "unit_value": 74.0}],
        )
        initial = check_itinerary_compliance(temp_conn, "itin_e2e", "trav_e2e")
        assert initial["overall_action"] == "ban"

        # Turn 2: solver tool call
        r2 = _post_chat([{"role": "tool", "content": json.dumps(initial)}])
        tc2 = r2["choices"][0]["message"]["tool_calls"][0]["function"]
        fix_res = solve_minimal_packing_fix(temp_conn, **json.loads(tc2["arguments"]))
        assert fix_res["found"] is True and fix_res["applied"] is True

        final_rep = check_itinerary_compliance(temp_conn, "itin_e2e", "trav_e2e")
        assert final_rep["overall_action"] == "allow"

        # Turn 3: final assistant text + claim checker
        r3 = _post_chat([{"role": "tool", "content": json.dumps(final_rep)}])
        final_text = r3["choices"][0]["message"]["content"]
        guard = verify_agent_claims(temp_conn, final_text, final_rep)
        assert guard["passed"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_claim_checker_effective_date_and_audit_categories(temp_conn) -> None:
    from src.ingest.audit import audit_rules

    reg_res = register_rule_with_evidence(
        temp_conn,
        evidence={
            "source_url": "https://www.singaporeair.com/future-rule",
            "quote": "Future 50Wh limit effective 2027-06-01.",
            "effective_date": "2027-06-01",
        },
        verify=True,
        rule_spec={
            "jurisdiction_code": "SQ",
            "reg_category": "lithium_battery",
            "enforces_scope": "security_airside",
            "placement": "carry_on",
            "agg_scope": "per_leg_person",
            "min_val": 50.0,
            "max_val": 100.0,
            "action": "ban",
        },
    )
    rid = reg_res["created_rule_id"]
    rep = {"overall_action": "ban", "decisions": [{"rule_id": rid, "reg_category": "lithium_battery", "unit_value": 50.0}]}
    chk = verify_agent_claims(
        temp_conn,
        f"Rule {rid} bans 50Wh batteries.",
        rep,
        trip_date="2026-05-01",
    )
    assert chk["passed"] is False
    assert any(i["type"] == "future_effective_date" for i in chk["issues"])

    audit = audit_rules(SEED_DB)
    assert "categories_without_rules_count" in audit
    assert audit["categories_without_rules_count"] == 0


def test_solver_skips_split_for_qty_gt_1_and_guardrail_all_countries(temp_conn) -> None:
    # Pack a drone with qty=2 directly via Cypher so PackedUnit.qty == 2 (cannot be split)
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_qty2",
            "name": "PEK -> SIN",
            "legs": [
                {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
            ],
        },
        traveler={"id": "trav_qty2", "name": "Qty2 Traveler"},
        bags=[
            {"id": "bag_co_q2", "bag_type": "carry_on"},
            {"id": "bag_ch_q2", "bag_type": "checked"},
        ],
        items=[],
    )
    temp_conn.execute(
        "MATCH (b:TravelerBag {id: 'bag_ch_q2'}), (i:Item {id: 'drone_dji_mini'}) "
        "CREATE (b)-[:HOLDS]->(u:PackedUnit {id: 'pu_drone_q2', qty: 2, unit_value: null, unresolved_query: null})-[:INSTANCE_OF]->(i)"
    )
    temp_conn.commit()

    plan = solve_minimal_packing_fix(temp_conn, "itin_qty2", "trav_qty2", apply=False)
    assert plan["found"] is True
    assert all(step["mode"] != "split" for step in plan["steps"])

    # Guardrail: catch fabricated rule IDs for non-hardcoded countries/airlines (e.g. br_, qf_, ac_)
    # without false-positiving on normal snake_case words like in_stock, up_to, carry_on.
    rep = check_itinerary_compliance(temp_conn, "itin_qty2", "trav_qty2")
    clean_prose = verify_agent_claims(
        temp_conn,
        "Your drone is in_stock and up_to standard for carry_on bag_type.",
        rep,
    )
    assert clean_prose["cited_rule_ids"] == []

    fake_br = verify_agent_claims(
        temp_conn,
        "Under br_li_carry_ban and qf_li_carry_100_160, 74Wh is banned.",
        rep,
    )
    assert fake_br["passed"] is False
    assert "br_li_carry_ban" in fake_br["cited_rule_ids"]
    assert "qf_li_carry_100_160" in fake_br["cited_rule_ids"]
    assert any(i["type"] == "unknown_rule_id" and i["rule_id"] == "br_li_carry_ban" for i in fake_br["issues"])


def test_continental_customs_and_carrier_coverage(temp_conn) -> None:
    """Unreviewed customs leads remain visible but cannot produce a binding ruling."""
    scenarios = [
        ("NZ", "SYD", "AKL", "NZ", "controlled_painkiller", "pre_approval_required", "nz_med_carry"),
        ("IN", "SIN", "DEL", "AI", "vape_device", "ban", "in_ecig_carry"),
        ("BR", "MIA", "GRU", "AA", "vape_device", "ban", "br_ecig_carry"),
        ("ZA", "LHR", "JNB", "BA", "controlled_painkiller", "pre_approval_required", "za_med_carry"),
        ("MX", "LAX", "MEX", "AM", "vape_device", "ban", "mx_ecig_carry"),
        ("HK", "NRT", "HKG", "NH", "vape_device", "ban", "hk_ecig_carry"),
        ("VN", "BKK", "HAN", "TG", "vape_device", "ban", "vn_ecig_carry"),
        ("SA", "DOH", "RUH", "QR", "controlled_painkiller", "pre_approval_required", "sa_med_carry"),
        ("ID", "SIN", "CGK", "SQ", "controlled_painkiller", "pre_approval_required", "id_med_carry"),
        ("MY", "SIN", "KUL", "SQ", "controlled_painkiller", "pre_approval_required", "my_med_carry"),
        ("AR", "MIA", "EZE", "AA", "controlled_painkiller", "pre_approval_required", "ar_med_carry"),
        ("CL", "BOG", "SCL", "AV", "controlled_painkiller", "pre_approval_required", "cl_med_carry"),
        ("EG", "LHR", "CAI", "BA", "controlled_painkiller", "pre_approval_required", "eg_med_carry"),
        ("KE", "DXB", "NBO", "EK", "controlled_painkiller", "pre_approval_required", "ke_med_carry"),
        ("NG", "LHR", "LOS", "BA", "controlled_painkiller", "pre_approval_required", "ng_med_carry"),
        ("TR", "FRA", "IST", "LH", "controlled_painkiller", "pre_approval_required", "tr_med_carry"),
    ]
    for idx, (tag, orig, dest, airline, item_id, expected_action, expected_rule) in enumerate(scenarios):
        itin_id = f"itin_cont_{idx}_{tag}"
        trav_id = f"trav_cont_{idx}_{tag}"
        setup_trip_baggage(
            temp_conn,
            itinerary={
                "id": itin_id,
                "name": f"{orig} -> {dest}",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": f"{airline}10{idx}",
                        "origin": orig,
                        "destination": dest,
                        "airline": airline,
                    }
                ],
            },
            traveler={"id": trav_id, "name": f"Continental Tester {tag}"},
            bags=[
                {"id": f"bag_co_{idx}_{tag}", "bag_type": "carry_on"},
                {"id": f"bag_ch_{idx}_{tag}", "bag_type": "checked"},
            ],
            items=[{"item_id": item_id, "bag_id": f"bag_co_{idx}_{tag}", "qty": 1,
                    "substance_class": "controlled_psychotropic" if item_id == "controlled_painkiller" else None}],
        )
        rep = check_itinerary_compliance(temp_conn, itin_id, trav_id)
        assert rep["overall_action"] == "VERIFY_OFFICIAL_PORTAL", f"{tag}: got {rep['overall_action']}"
        rule_ids = {d["rule_id"] for d in rep["decisions"] if d.get("rule_id")}
        assert expected_rule not in rule_ids, f"{tag}: unreviewed rule governed a decision"
        assert any(a["rule_id"] == expected_rule and a["advisory_kind"] == "candidate_pending"
                   for a in rep["advisories"]), f"{tag}: missing candidate lead"


def test_new_carrier_100_160wh_overrides_and_evidence(temp_conn) -> None:
    """Neither an unreviewed carrier claim nor a generic baseline proves adoption."""
    carrier_routes = [
        ("BA", "LHR", "JFK", "ba_li_carry_100_160"),
        ("NH", "NRT", "LAX", "nh_li_carry_100_160"),
        ("NZ", "AKL", "SYD", "nz_li_carry_100_160"),
        ("AI", "DEL", "LHR", "ai_li_carry_100_160"),
        ("OZ", "ICN", "SFO", "oz_li_carry_100_160"),
        ("AM", "MEX", "LAX", "am_li_carry_100_160"),
        ("AV", "BOG", "MIA", "av_li_carry_100_160"),
        ("CM", "PTY", "MIA", "cm_li_carry_100_160"),
        ("LX", "ZRH", "JFK", "lx_li_carry_100_160"),
        ("TG", "BKK", "NRT", "tg_li_carry_100_160"),
    ]
    for idx, (airline, orig, dest, expected_rule) in enumerate(carrier_routes):
        itin_id = f"itin_car_{idx}_{airline}"
        trav_id = f"trav_car_{idx}_{airline}"
        setup_trip_baggage(
            temp_conn,
            itinerary={
                "id": itin_id,
                "name": f"{orig} -> {dest} ({airline})",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": f"{airline}20{idx}",
                        "origin": orig,
                        "destination": dest,
                        "airline": airline,
                    }
                ],
            },
            traveler={"id": trav_id, "name": f"Carrier Tester {airline}"},
            bags=[{"id": f"bag_co_car_{idx}", "bag_type": "carry_on"}],
            items=[{"item_id": "pb_20000mah_65w", "bag_id": f"bag_co_car_{idx}", "qty": 1, "unit_value": 130.0}],
        )
        rep = check_itinerary_compliance(temp_conn, itin_id, trav_id)
        expected_action = "ban" if airline == "NZ" else "VERIFY_OFFICIAL_PORTAL"
        assert rep["overall_action"] == expected_action, f"{airline}: got {rep['overall_action']}"
        rule_ids = {d["rule_id"] for d in rep["decisions"] if d.get("rule_id")}
        if airline == "NZ":
            assert "nz_power_bank_carry_gt100" in rule_ids
        assert expected_rule not in rule_ids, f"{airline}: candidate rule became binding"
        assert "iata_li_carry_100_160" not in rule_ids
        assert any(a["rule_id"] == "iata_li_carry_100_160"
                   for d in rep["decisions"] for a in d["advisories"])


def test_multileg_transit_split_pack_and_carrier_conflict(temp_conn) -> None:
    """Boundary case: 2-leg landside transit + Split-Pack + 130Wh carrier rule + dual-country customs."""
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_pek_hkg_del",
            "name": "PEK -> HKG -> DEL",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "SQ-test",
                    "origin": "PEK",
                    "destination": "HKG",
                    "airline": "SQ",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                },
                {"leg_order": 2, "flight_no": "AI315", "origin": "HKG", "destination": "DEL", "airline": "AI"},
            ],
        },
        traveler={"id": "trav_pek_hkg_del", "name": "Multi-Leg Boundary Traveler"},
        bags=[
            {"id": "bag_co_phd", "bag_type": "carry_on"},
            {"id": "bag_ch_phd", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_drone_phd", "item_id": "spare_drone_bat_77wh", "bag_id": "bag_ch_phd", "qty": 1, "unit_value": 77.0},
            {"item_id": "pb_20000mah_65w", "bag_id": "bag_co_phd", "qty": 1, "unit_value": 130.0},
            {"item_id": "controlled_painkiller", "bag_id": "bag_co_phd", "qty": 1},
        ],
    )
    before = check_itinerary_compliance(temp_conn, "itin_pek_hkg_del", "trav_pek_hkg_del")
    assert before["overall_action"] == "ban"
    before_rules = {d["rule_id"] for d in before["decisions"] if d.get("rule_id")}
    assert "hk_med_carry" not in before_rules and "in_med_carry" not in before_rules
    assert "sq_spare_lithium_checked" in before_rules
    assert "iata_li_carry_100_160" not in before_rules
    assert any(d["reg_category"] == "controlled_medication" and d["action"] == "VERIFY_OFFICIAL_PORTAL"
               for d in before["decisions"])

    # Moving the battery resolves its ban but cannot validate the customs leads.
    apply_split_pack(
        temp_conn,
        "move",
        "pu_drone_phd",
        "bag_co_phd",
    )

    after = check_itinerary_compliance(temp_conn, "itin_pek_hkg_del", "trav_pek_hkg_del")
    assert after["overall_action"] == "VERIFY_OFFICIAL_PORTAL"


def test_airside_vs_landside_transit_e_cigarette_hk(temp_conn) -> None:
    """A landside HK customs checkpoint must not promote an unreviewed e-cigarette lead."""
    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_syd_hkg_lhr_air",
            "name": "SYD -> HKG (airside) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CX110",
                    "origin": "SYD",
                    "destination": "HKG",
                    "airline": "CX",
                    "transit_to_next": {"mode": "airside", "recheck_baggage": False},
                },
                {"leg_order": 2, "flight_no": "BA028", "origin": "HKG", "destination": "LHR", "airline": "BA"},
            ],
        },
        traveler={"id": "trav_syd_hkg_lhr_air", "name": "Airside Transit Traveler"},
        bags=[{"id": "bag_co_shl_air", "bag_type": "carry_on"}],
        items=[{"item_id": "vape_device", "bag_id": "bag_co_shl_air", "qty": 1}],
    )
    rep_air = check_itinerary_compliance(temp_conn, "itin_syd_hkg_lhr_air", "trav_syd_hkg_lhr_air")
    air_rules = {d["rule_id"] for d in rep_air["decisions"] if d.get("rule_id")}
    assert "hk_ecig_carry" not in air_rules

    setup_trip_baggage(
        temp_conn,
        itinerary={
            "id": "itin_syd_hkg_lhr_land",
            "name": "SYD -> HKG (landside) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CX110",
                    "origin": "SYD",
                    "destination": "HKG",
                    "airline": "CX",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                },
                {"leg_order": 2, "flight_no": "BA028", "origin": "HKG", "destination": "LHR", "airline": "BA"},
            ],
        },
        traveler={"id": "trav_syd_hkg_lhr_land", "name": "Landside Transit Traveler"},
        bags=[{"id": "bag_co_shl_land", "bag_type": "carry_on"}],
        items=[{"item_id": "vape_device", "bag_id": "bag_co_shl_land", "qty": 1}],
    )
    rep_land = check_itinerary_compliance(temp_conn, "itin_syd_hkg_lhr_land", "trav_syd_hkg_lhr_land")
    assert rep_land["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
    land_rules = {d["rule_id"] for d in rep_land["decisions"] if d.get("rule_id")}
    assert "hk_ecig_carry" not in land_rules
    assert any(a["rule_id"] == "hk_ecig_carry" and a["advisory_kind"] == "candidate_pending"
               for a in rep_land["advisories"])
