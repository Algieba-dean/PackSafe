"""Integration tests for the PackSafe 5-tool MCP Server."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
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


class TestPackSafeMCPServer(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "mcp_test.rl"
        conn = relate.connect(str(self.db_path))
        try:
            _seed_test_graph(conn)
        finally:
            conn.close()
        self.server = create_server(db_path=self.db_path, hybrid=False)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_five_tools_registered_and_end_to_end_pipeline(self) -> None:
        async def _run() -> None:
            tools = await self.server.list_tools()
            tool_names = {t.name for t in tools}
            self.assertEqual(
                tool_names,
                {
                    "resolve_items",
                    "setup_trip_baggage",
                    "check_itinerary_compliance",
                    "apply_split_pack",
                    "register_rule_with_evidence",
                },
            )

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
            self.assertEqual(len(r1["resolved"]), 3)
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
            self.assertEqual(r2["status"], "ok")
            self.assertEqual(len(r2["packed_units_created"]), 3)

            # 3. check_itinerary_compliance
            r3 = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            self.assertEqual(r3["overall_action"], "ban")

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
            self.assertEqual(r4_split["status"], "ok")
            self.assertEqual(r4_split["remaining_qty"], 0)
            self.assertIsNotNone(r4_split["compliance_delta"])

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
            self.assertEqual(r4_move["status"], "ok")
            self.assertEqual(r4_move["compliance_delta"]["after_overall_action"], "pre_approval_required")
            self.assertTrue(r4_move["compliance_delta"]["improved"])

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
            self.assertFalse(r5_adv["verified"])
            self.assertIsNone(r5_adv["override_mode"])

            r3_after_adv = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            self.assertEqual(r3_after_adv["overall_action"], "pre_approval_required")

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
            self.assertTrue(r5_ver["verified"])
            self.assertEqual(r5_ver["override_mode"], "exception")

            r3_final = _extract_json_payload(
                await self.server.call_tool(
                    "check_itinerary_compliance",
                    {"itinerary_id": "trip_pek_sin_lhr", "traveler_id": "tr_mcp"},
                )
            )
            self.assertEqual(r3_final["overall_action"], "allow")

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
            self.assertEqual(r3_compact["overall_action"], "allow")
            self.assertEqual(r3_compact["decisions"], [])
            self.assertGreater(r3_compact["compact_stats"]["stripped_allow_count"], 0)
            self.assertGreater(r3_compact["compact_stats"]["reduction_pct"], 0.0)
            self.assertLess(
                r3_compact["compact_stats"]["compact_bytes"],
                r3_compact["compact_stats"]["full_bytes"],
            )
            # Compact mode must preserve bag_constraint_violations, requires_violations, advisories, triggered_scopes
            for key in (
                "bag_constraint_violations",
                "requires_violations",
                "advisories",
                "triggered_scopes",
            ):
                self.assertIn(key, r3_compact)
            self.assertGreater(len(r3_compact["triggered_scopes"]), 0)
            self.assertGreater(len(r3_compact["advisories"]), 0)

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
            self.assertEqual(len(tools), 10)

            # Register a future-dated rule (2027-06-01) and verify trip_date passthrough
            reg = _extract_json_payload(
                await ext_server.call_tool(
                    "register_rule_with_evidence",
                    {
                        "evidence": {
                            "source_url": "https://sq.example.com/future",
                            "quote": "Future ban effective 2027-06-01",
                            "effective_date": "2027-06-01",
                        },
                        "verify": True,
                        "rule_spec": {
                            "jurisdiction_code": "SQ",
                            "enforces_scope": "security_airside",
                            "reg_category": "LI_BATTERY",
                            "placement": "carry_on",
                            "agg_scope": "per_leg_person",
                            "min_val": 50.0,
                            "max_val": 100.0,
                            "action": "ban",
                        },
                    },
                )
            )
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
            self.assertEqual(rep_2026["overall_action"], "allow")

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
            self.assertEqual(rep_2027["overall_action"], "ban")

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
            self.assertFalse(claim_check["passed"])
            self.assertTrue(any(i["type"] == "future_effective_date" for i in claim_check["issues"]))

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
                self.assertEqual(exc.code, 0)
        setup_out = json.loads(buf.getvalue())
        self.assertIn("--extended", setup_out["mcp_config"]["mcpServers"]["packsafe"]["args"])


if __name__ == "__main__":
    unittest.main()
