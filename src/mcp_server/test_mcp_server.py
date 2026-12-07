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

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
