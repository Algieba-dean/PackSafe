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
        "Your 74Wh power bank is allowed in carry-on under iata_li_carry_0_100 (up to 100Wh).",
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
                                "content": "Moved your 74Wh power bank to carry-on; itinerary is now allow under iata_li_carry_0_100.",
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
