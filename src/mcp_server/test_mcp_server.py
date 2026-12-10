"""Integration tests for the PackSafe 5-tool MCP Server."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import pytest
from pathlib import Path
from typing import Any

import relate

from src.engine.test_engine import _base_itinerary, _seed_test_graph
from src.mcp_server.server import create_server


def _extract_json_payload(result: Any) -> dict[str, Any]:
    """Extract JSON dict from MCPServer.call_tool return value."""
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if isinstance(result, dict):
        return result
    content = getattr(result, "content", None)
    if content is None:
        content = result[0] if isinstance(result, tuple) else result
    if isinstance(content, list) and content:
        text = getattr(content[0], "text", None)
        if isinstance(text, str):
            return json.loads(text)
    raise AssertionError(f"Unexpected call_tool result format: {type(result)} -> {result}")


def test_mcp_prohibited_substance_whitespace_cannot_bypass_singapore_rule(tmp_path: Path) -> None:
    import shutil

    db_path = tmp_path / "mcp-sg.rl"
    shutil.copyfile("store/packsafe.seed.rl", db_path)
    server = create_server(db_path=db_path, hybrid=False)

    async def run() -> dict[str, Any]:
        return _extract_json_payload(await server.call_tool("check_itinerary_compliance", {
            "itinerary_id": "mcp_sg_itin", "traveler_id": "mcp_sg_trav", "trip_date": "2026-12-10",
            "trip_payload": {
                "itinerary": {"id": "mcp_sg_itin", "name": "Transit", "legs": [
                    {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                     "transit_to_next": {"mode": "airside", "recheck_baggage": False,
                                         "traveler_enters_country": False, "medication_enters_country": False}},
                    {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
                ]},
                "traveler": {"id": "mcp_sg_trav", "name": "Tester", "residency_status": "non_uk_resident"},
                "bags": [{"id": "mcp_sg_bag", "bag_type": "carry_on"}],
                "items": [{"bag_id": "mcp_sg_bag", "item_id": "med_tramadol", "qty": 1,
                           "unit_value": 14, "drug_schedule": "schedule_3", "substance_class": " Prohibited "}],
            },
        }))

    report = asyncio.run(run())
    singapore = [d for d in report["decisions"] if d["airport"] == "SIN" and d["reg_category"] == "controlled_medication"]
    assert singapore and all(d["action"] == "ban" and d["rule_id"] == "sg_med_prohibited_carry" for d in singapore)


def test_route_diff_cli_and_extended_mcp_agree(tmp_path: Path) -> None:
    db_path = tmp_path / "route_diff.rl"
    shutil.copyfile("store/packsafe.seed.rl", db_path)
    payload = json.loads(Path("data/demo_route_diff.json").read_text(encoding="utf-8"))
    cli = subprocess.run(
        [sys.executable, "-m", "src.cli", "route-diff", "--db", str(db_path), "--input", "data/demo_route_diff.json"],
        check=True, capture_output=True, text=True,
    )
    cli_report = json.loads(cli.stdout)
    server = create_server(db_path=db_path, hybrid=False, extended_tools=True)

    async def run() -> dict[str, Any]:
        return _extract_json_payload(await server.call_tool("compare_routes", payload))

    mcp_report = asyncio.run(run())
    actions = lambda result: [route["report"]["overall_action"] for route in result["routes"]]
    assert actions(cli_report) == actions(mcp_report) == ["ban", "VERIFY_OFFICIAL_PORTAL"]
    cli_path = cli_report["routes"][0]["report"]["aggregation_violations"][0]["graph_path"]
    mcp_path = mcp_report["routes"][0]["report"]["aggregation_violations"][0]["graph_path"]
    assert [edge["type"] for edge in cli_path["relationships"]] == [edge["type"] for edge in mcp_path["relationships"]]


def test_rule_impact_cli_and_extended_mcp_are_read_only(tmp_path: Path) -> None:
    import hashlib

    from src.engine import open_store, setup_trip_baggage

    db_path = tmp_path / "saved_trips.rl"
    shutil.copyfile("store/packsafe.seed.rl", db_path)
    conn = open_store(db_path)
    try:
        setup_trip_baggage(
            conn,
            {"id": "impact_itin", "legs": [
                {"leg_order": 1, "origin": "SYD", "destination": "SIN", "airline": "QF"}
            ]},
            {"id": "impact_traveler"},
            [{"id": "impact_bag", "bag_type": "carry_on"}],
            [{"bag_id": "impact_bag", "item_id": "power_bank_120wh", "qty": 1, "unit_value": 120}],
        )
    finally:
        conn.close()
    before = hashlib.sha256(db_path.read_bytes()).hexdigest()
    arguments = {
        "rule_id": "qf_power_bank_carry_gt100_2027",
        "before_date": "2026-12-31",
        "after_date": "2027-01-01",
    }
    cli = subprocess.run(
        [sys.executable, "-m", "src.cli", "rule-impact", "--db", str(db_path),
         "--rule-id", arguments["rule_id"], "--before", arguments["before_date"],
         "--after", arguments["after_date"]],
        check=True, capture_output=True, text=True,
    )
    cli_report = json.loads(cli.stdout)
    server = create_server(db_path=db_path, hybrid=False, extended_tools=True)

    async def run() -> dict[str, Any]:
        return _extract_json_payload(await server.call_tool("rule_impact", arguments))

    mcp_report = asyncio.run(run())
    assert cli_report == mcp_report
    assert [(i["before_overall"], i["after_overall"]) for i in cli_report["impacts"]] == [
        ("VERIFY_OFFICIAL_PORTAL", "ban"),
    ]
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before


def test_route_discovery_cli_and_extended_mcp_agree(tmp_path: Path) -> None:
    db_path = tmp_path / "discovery.rl"
    shutil.copyfile("store/packsafe.seed.rl", db_path)
    payload = json.loads(Path("data/demo_discover_routes.json").read_text(encoding="utf-8"))
    cli = subprocess.run(
        [sys.executable, "-m", "src.cli", "discover-routes", "--db", str(db_path),
         "--input", "data/demo_discover_routes.json"],
        check=True, capture_output=True, text=True,
    )
    cli_report = json.loads(cli.stdout)
    server = create_server(db_path=db_path, hybrid=False, extended_tools=True)

    async def run() -> dict[str, Any]:
        return _extract_json_payload(await server.call_tool("discover_routes", payload))

    mcp_report = asyncio.run(run())
    assert not cli_report["candidates"] and not mcp_report["candidates"]
    assert cli_report["excluded"][0]["route"] == mcp_report["excluded"][0]["route"]
    assert cli_report["excluded"][0]["report"]["overall_action"] == mcp_report["excluded"][0]["report"]["overall_action"] == "ban"
    assert cli_report["note"] == mcp_report["note"] and "not flight schedules" in cli_report["note"]


def test_native_and_domain_mcp_stdio() -> None:
    executable = os.environ.get("RELATE_BIN") or shutil.which("relate")
    if not executable:
        pytest.skip("Relate CLI 1.6.0 is not installed")
    version = subprocess.run([executable, "--version"], capture_output=True, text=True, check=True)
    if "v1.6.0" not in version.stdout:
        pytest.skip("Native MCP integration requires Relate CLI 1.6.0")
    result = subprocess.run(
        [sys.executable, "scripts/mcp_route_demo.py", "--relate", executable],
        capture_output=True, text=True, check=True, timeout=60,
    )
    report = json.loads(result.stdout)
    assert report["native_mcp"]["server_version"] == "1.6.0"
    assert "read_cypher" in report["native_mcp"]["tools"]
    assert report["native_mcp"]["rule"]["max_qty"] == 2
    assert "Maximum of 2 power banks per passenger" in report["native_mcp"]["rule"]["quote"]
    assert report["packsafe_mcp"]["route_actions"] == ["ban", "VERIFY_OFFICIAL_PORTAL"]
    assert report["packsafe_mcp"]["path_relationships"] == ["ENFORCES", "BACKED_BY"]
    assert report["packsafe_mcp"]["discovery"]["excluded_route"] == "SIN -> SYD"
    assert "not flight schedules" in report["packsafe_mcp"]["discovery"]["note"]


class TestPackSafeMCPServer:
    def setup_method(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "mcp_test.rl"
        conn = relate.connect(str(self.db_path))
        try:
            _seed_test_graph(conn)
        finally:
            conn.close()
        self.server = create_server(db_path=self.db_path, hybrid=False)

    def teardown_method(self) -> None:
        self._tmpdir.cleanup()

    def test_five_tools_registered_and_end_to_end_pipeline(self) -> None:
        async def _run() -> None:
            tools = await self.server.list_tools()
            tool_names = {t.name for t in tools}
            assert tool_names == {
                    "resolve_items",
                    "setup_trip_baggage",
                    "check_itinerary_compliance",
                    "apply_split_pack",
                    "register_rule_with_evidence",
                }

            # 1. resolve_items
            r1 = _extract_json_payload(
                await self.server.call_tool(
                    "resolve_items",
                    {
                        "items": [
                            {"item_query": "drone", "qty": 1},
                            {"item_query": "shampoo", "qty": 1, "unit_value": 120.0},
                            {"item_query": "painkiller", "qty": 1},
                        ]
                    },
                )
            )
            assert len(r1["resolved"]) == 3
            by_q = {entry["item_query"]: entry for entry in r1["resolved"]}

            # 2. setup_trip_baggage
            r2 = _extract_json_payload(
                await self.server.call_tool(
                    "setup_trip_baggage",
                    {
                        "itinerary": _base_itinerary(transit_mode="landside", recheck_baggage=True),
                        "traveler": {"id": "tr_mcp", "name": "MCP Traveler"},
                        "bags": [
                            {"id": "bag_co_mcp", "bag_type": "carry_on"},
                            {"id": "bag_ch_mcp", "bag_type": "checked"},
                        ],
                        "items": [
                            {
                                "packed_unit_id": "pu_mcp_drone",
                                "bag_id": "bag_ch_mcp",
                                "item_id": by_q["drone"]["item_id"],
                                "qty": 1,
                            },
                            {
                                "packed_unit_id": "pu_mcp_liq",
                                "bag_id": "bag_co_mcp",
                                "item_id": by_q["shampoo"]["item_id"],
                                "qty": 1,
                                "unit_value": 120.0,
                            },
                            {
                                "packed_unit_id": "pu_mcp_med",
                                "bag_id": "bag_co_mcp",
                                "item_id": by_q["painkiller"]["item_id"],
                                "qty": 1,
                            },
                        ],
                    },
                )
            )
            assert r2["status"] == "ok"
            assert len(r2["packed_units_created"]) == 3

            # 3. check_itinerary_compliance
            r3 = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            assert r3["overall_action"] == "ban"

            # 4. apply_split_pack (split 2 drone batteries + move 120ml liquid)
            r4_split = _extract_json_payload(
                await self.server.call_tool(
                    "apply_split_pack",
                    {
                        "mode": "split",
                        "packed_unit_id": "pu_mcp_drone",
                        "target_bag_id": "bag_co_mcp",
                        "component_id": "comp_drone_bat",
                        "split_qty": 2,
                    },
                )
            )
            assert r4_split["status"] == "ok"
            assert r4_split["remaining_qty"] == 0
            assert r4_split["compliance_delta"] is not None

            r4_move = _extract_json_payload(
                await self.server.call_tool(
                    "apply_split_pack",
                    {
                        "mode": "move",
                        "packed_unit_id": "pu_mcp_liq",
                        "target_bag_id": "bag_ch_mcp",
                    },
                )
            )
            assert r4_move["status"] == "ok"
            assert r4_move["compliance_delta"]["after_overall_action"] == "pre_approval_required"
            assert r4_move["compliance_delta"]["improved"]

            # 5. register_rule_with_evidence (verify=false -> ADVISORY only, then verify=true)
            r5_adv = _extract_json_payload(
                await self.server.call_tool(
                    "register_rule_with_evidence",
                    {
                        "evidence": {
                            "source_url": "https://forum.example.org/sg",
                            "quote": "Unverified tip",
                        },
                        "verify": False,
                        "rule_spec": {
                            "jurisdiction_code": "SG",
                            "enforces_scope": "customs_landside",
                            "reg_category": "CONTROLLED_MED",
                            "placement": "carry_on",
                            "agg_scope": "per_customs_entry",
                            "is_catch_all": True,
                            "action": "allow",
                        },
                    },
                )
            )
            assert not r5_adv["verified"]
            assert r5_adv["override_mode"] is None

            r3_after_adv = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            assert r3_after_adv["overall_action"] == "pre_approval_required"

            # Even if MCP caller requests verify=True, MCP cannot self-promote to authoritative exception
            r5_ver = _extract_json_payload(
                await self.server.call_tool(
                    "register_rule_with_evidence",
                    {
                        "evidence": {
                            "source_url": "https://hsa.gov.sg/permit",
                            "quote": "Official HSA permit",
                        },
                        "verify": True,
                        "rule_spec": {
                            "jurisdiction_code": "SG",
                            "enforces_scope": "customs_landside",
                            "reg_category": "CONTROLLED_MED",
                            "placement": "carry_on",
                            "agg_scope": "per_customs_entry",
                            "is_catch_all": True,
                            "action": "allow",
                        },
                    },
                )
            )
            assert not r5_ver["verified"]
            assert r5_ver["override_mode"] is None
            assert r5_ver["provenance_tier"] == "candidate_submission"
            assert r5_ver["promotion_blocked"] is True

            r3_final = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            assert r3_final["overall_action"] == "pre_approval_required"

            r3_compact = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {
                        "itinerary_id": "trip_pek_sin_lhr",
                        "traveler_id": "tr_mcp",
                        "compact": True,
                    },
                )
            )
            assert r3_compact["overall_action"] == "pre_approval_required"
            assert len(r3_compact["decisions"]) == 1
            assert r3_compact["decisions"][0]["action"] == "pre_approval_required"
            assert r3_compact["compact_stats"]["stripped_allow_count"] > 0
            assert r3_compact["compact_stats"]["reduction_pct"] > 0.0
            assert r3_compact["compact_stats"]["compact_bytes"] < r3_compact["compact_stats"]["full_bytes"]
            # Compact mode must preserve bag_constraint_violations, requires_violations, advisories, triggered_scopes
            for key in (
                "bag_constraint_violations",
                "requires_violations",
                "advisories",
                "triggered_scopes",
            ):
                assert key in r3_compact
            assert len(r3_compact["triggered_scopes"]) > 0
            assert len(r3_compact["advisories"]) > 0

        asyncio.run(_run())

    def test_extended_tools_trip_date_and_cli_setup_flags(self) -> None:
        from src.cli import main as cli_main
        from src.mcp_server.__main__ import main as mcp_main
        import io
        from contextlib import redirect_stdout
        from unittest.mock import patch

        ext_server = create_server(db_path=self.db_path, hybrid=False, extended_tools=True)

        async def _run() -> None:
            tools = await ext_server.list_tools()
            assert len(tools) == 13
            assert "compare_routes" in {tool.name for tool in tools}
            assert "discover_routes" in {tool.name for tool in tools}
            assert "rule_impact" in {tool.name for tool in tools}

            # Seed a reviewed future-dated rule (2027-06-01) directly in store and verify trip_date passthrough via MCP
            from src.engine import open_store, register_rule_with_evidence as engine_register_rule
            seed_conn = open_store(self.db_path)
            try:
                reg = engine_register_rule(
                    seed_conn,
                    evidence={
                        "source_url": "https://sq.example.com/future",
                        "quote": "Future ban effective 2027-06-01",
                        "effective_date": "2027-06-01",
                    },
                    verify=True,
                    rule_spec={
                        "jurisdiction_code": "SQ",
                        "enforces_scope": "security_airside",
                        "reg_category": "LI_BATTERY",
                        "placement": "carry_on",
                        "agg_scope": "per_leg_person",
                        "min_val": 50.0,
                        "max_val": 100.0,
                        "action": "ban",
                    },
                    allow_verified_promotion=True,
                )
            finally:
                seed_conn.close()
            rid = reg["created_rule_id"]

            await ext_server.call_tool(
                "setup_trip_baggage",
                {
                    "itinerary": {
                        "id": "trip_date_mcp",
                        "name": "PEK -> SIN",
                        "legs": [
                            {"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}
                        ],
                    },
                    "traveler": {"id": "tr_date_mcp", "name": "Date Traveler"},
                    "bags": [{"id": "bag_co_date", "bag_type": "carry_on"}],
                    "items": [
                        {
                            "packed_unit_id": "pu_pb_date",
                            "bag_id": "bag_co_date",
                            "item_id": "item_powerbank",
                            "qty": 1,
                            "unit_value": 74.0,
                            "battery_state": "spare",
                        }
                    ],
                },
            )

            # Before effective date -> allow
            rep_2026 = _extract_json_payload(
                await ext_server.call_tool(
                    "check_itinerary_compliance",
                    {
                        "itinerary_id": "trip_date_mcp",
                        "traveler_id": "tr_date_mcp",
                        "trip_date": "2026-12-01",
                    },
                )
            )
            assert rep_2026["overall_action"] == "allow"

            # After effective date -> ban
            rep_2027 = _extract_json_payload(
                await ext_server.call_tool(
                    "check_itinerary_compliance",
                    {
                        "itinerary_id": "trip_date_mcp",
                        "traveler_id": "tr_date_mcp",
                        "trip_date": "2027-07-01",
                    },
                )
            )
            assert rep_2027["overall_action"] == "ban"

            # verify_agent_claims passes through trip_date
            claim_check = _extract_json_payload(
                await ext_server.call_tool(
                    "verify_agent_claims",
                    {
                        "response_text": f"Rule {rid} bans 74Wh batteries.",
                        "compliance_report": rep_2027,
                        "trip_date": "2026-12-01",
                    },
                )
            )
            assert not claim_check["passed"]
            assert any(i["type"] == "future_effective_date" for i in claim_check["issues"])

        asyncio.run(_run())

        # Verify __main__.py --extended flag passes extended_tools=True
        with patch("src.mcp_server.__main__.create_server") as mock_create:
            mock_server = mock_create.return_value
            mcp_main(["--db", str(self.db_path), "--no-hybrid", "--extended"])
            mock_create.assert_called_once_with(
                db_path=str(self.db_path), hybrid=False, extended_tools=True
            )
            mock_server.run.assert_called_once_with(transport="stdio")

        # Verify packsafe setup --extended emits --extended in args
        buf = io.StringIO()
        with patch("sys.argv", ["packsafe", "setup", "--extended"]), redirect_stdout(buf):
            try:
                cli_main()
            except SystemExit as exc:
                assert exc.code == 0
        setup_out = json.loads(buf.getvalue())
        assert "--extended" in setup_out["mcp_config"]["mcpServers"]["packsafe"]["args"]

    def test_stdio_session_same_airport_same_scope_claim_checker(self) -> None:
        """Real MCP stdio session: verify_agent_claims distinguishes two same-airport same-scope checkpoints via cited_checkpoint_ids."""
        import shutil
        import sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        report = {
            "overall_action": "VERIFY_OFFICIAL_PORTAL",
            "decisions": [
                {
                    "decision_id": "dec:sin1",
                    "checkpoint_id": "cp:leg1:SIN:transit_security:security_airside",
                    "airport": "SIN",
                    "checkpoint_type": "transit_security",
                    "enforces_scope": "security_airside",
                    "action": "VERIFY_OFFICIAL_PORTAL",
                    "rule_id": None,
                    "evidence": [],
                    "missing_facts": {"missing_fields": ["primary_excerpt_rule_tier"]},
                },
                {
                    "decision_id": "dec:sin2",
                    "checkpoint_id": "cp:leg2:SIN:origin_security:security_airside",
                    "airport": "SIN",
                    "checkpoint_type": "origin_security",
                    "enforces_scope": "security_airside",
                    "action": "VERIFY_OFFICIAL_PORTAL",
                    "rule_id": None,
                    "evidence": [],
                    "missing_facts": {"missing_fields": ["primary_excerpt_rule_tier"]},
                },
            ],
            "aggregation_violations": [],
        }

        async def _run_stdio() -> tuple[dict[str, Any], dict[str, Any]]:
            server_params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "src.mcp_server",
                    "--db",
                    str(self.db_path),
                    "--no-hybrid",
                    "--extended",
                ],
            )
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    one_res = _extract_json_payload(
                        await session.call_tool(
                            "verify_agent_claims",
                            {
                                "response_text": "Verify SIN transit security before departure.",
                                "compliance_report": report,
                                "cited_checkpoint_ids": [
                                    "cp:leg1:SIN:transit_security:security_airside"
                                ],
                            },
                        )
                    )
                    both_res = _extract_json_payload(
                        await session.call_tool(
                            "verify_agent_claims",
                            {
                                "response_text": "Verify SIN transit security and SIN origin security before departure.",
                                "compliance_report": report,
                                "cited_checkpoint_ids": [
                                    "cp:leg1:SIN:transit_security:security_airside",
                                    "cp:leg2:SIN:origin_security:security_airside",
                                ],
                            },
                        )
                    )
                    return one_res, both_res

        one_res, both_res = asyncio.run(_run_stdio())
        assert one_res["passed"] is False
        assert any(
            "cp:leg2:SIN:origin_security:security_airside" in (i.get("checkpoint_ids") or [])
            for i in one_res.get("issues", [])
        ), f"Expected missing leg2 SIN checkpoint_id in issues: {one_res}"
        assert both_res["passed"] is True

    def test_stdio_session_uk_resident_foreign_rx_and_invalid_enums(self) -> None:
        """Real MCP stdio session: UK resident foreign Rx and invalid residency_status/drug_schedule return VERIFY_OFFICIAL_PORTAL."""
        import shutil
        import sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        seed_copy = Path(self._tmpdir.name) / "stdio_seed_uk.rl"
        shutil.copy2(Path("store/packsafe.seed.rl"), seed_copy)

        async def _run_stdio() -> tuple[dict[str, Any], dict[str, Any]]:
            server_params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "src.mcp_server", "--db", str(seed_copy), "--no-hybrid"],
            )
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    uk_res_foreign = _extract_json_payload(
                        await session.call_tool(
                            "check_itinerary_compliance",
                            {
                                "itinerary_id": "itin_mcp_uk_rf",
                                "traveler_id": "trav_mcp_uk_rf",
                                "trip_payload": {
                                    "itinerary": {
                                        "id": "itin_mcp_uk_rf",
                                        "name": "JFK -> LHR",
                                        "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
                                    },
                                    "traveler": {
                                        "id": "trav_mcp_uk_rf",
                                        "name": "UK Res Foreign Rx",
                                        "residency_status": "uk_resident",
                                        "prescription_origin": "foreign_prescriber",
                                    },
                                    "bags": [{"id": "bag_mcp_rf", "bag_type": "carry_on"}],
                                    "items": [{"bag_id": "bag_mcp_rf", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": "schedule_3"}],
                                },
                            },
                        )
                    )
                    bad_enum = _extract_json_payload(
                        await session.call_tool(
                            "check_itinerary_compliance",
                            {
                                "itinerary_id": "itin_mcp_bad_enum",
                                "traveler_id": "trav_mcp_bad_enum",
                                "trip_payload": {
                                    "itinerary": {
                                        "id": "itin_mcp_bad_enum",
                                        "name": "JFK -> LHR",
                                        "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
                                    },
                                    "traveler": {
                                        "id": "trav_mcp_bad_enum",
                                        "name": "Bad Enum",
                                        "residency_status": "anything",
                                    },
                                    "bags": [{"id": "bag_mcp_be", "bag_type": "carry_on"}],
                                    "items": [{"bag_id": "bag_mcp_be", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": "nonsense"}],
                                },
                            },
                        )
                    )
                    return uk_res_foreign, bad_enum

        uk_res_foreign, bad_enum = asyncio.run(_run_stdio())
        assert uk_res_foreign["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        assert "dflu_contact_required_for_uk_resident_foreign_rx" in uk_res_foreign["decisions"][0]["missing_facts"]["missing_fields"]
        assert bad_enum["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
        bad_fields = bad_enum["decisions"][0]["missing_facts"]["missing_fields"]
        assert "invalid_residency_status" in bad_fields
        assert "invalid_drug_schedule" in bad_fields
