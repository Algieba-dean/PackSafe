"""Exercise Relate's read-only MCP and PackSafe's route-comparison MCP over stdio."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


ROOT = Path(__file__).resolve().parents[1]
QUERY = (
    "MATCH (a:Airline {code:$airline})-[:ENFORCES]->(r:RuleTier {id:$rule})"
    "-[:BACKED_BY]->(e:Evidence) RETURN a.code AS airline, r.id AS rule_id, "
    "r.max_qty_per_person AS max_qty, e.source_url AS source, e.exact_quote AS quote"
)


def payload(result: Any) -> dict[str, Any]:
    if result.is_error:
        raise RuntimeError(f"MCP tool failed: {result.content}")
    if isinstance(result.structured_content, dict):
        return result.structured_content
    return json.loads(result.content[0].text)


async def run(relate_bin: str) -> dict[str, Any]:
    case = json.loads((ROOT / "data/demo_route_diff.json").read_text(encoding="utf-8"))
    discovery_case = json.loads((ROOT / "data/demo_discover_routes.json").read_text(encoding="utf-8"))
    env = {**os.environ, "DO_NOT_TRACK": "1", "PYTHONUNBUFFERED": "1"}
    with tempfile.TemporaryDirectory(prefix="packsafe-mcp-") as tmp:
        db_path = Path(tmp) / "seed.rl"
        shutil.copyfile(ROOT / "store/packsafe.seed.rl", db_path)
        native = StdioServerParameters(
            command=relate_bin, args=["serve", "--mcp", "stdio", "--read-only", "--database", str(db_path)],
            env=env, cwd=ROOT,
        )
        async with stdio_client(native) as (read, write), ClientSession(read, write) as session:
            info = await session.initialize()
            native_tools = [tool.name for tool in (await session.list_tools()).tools]
            result = payload(await session.call_tool("read_cypher", arguments={
                "statement": QUERY, "parameters": {"airline": "SQ", "rule": "sq_pb_carry_0_100"},
            }))
            if result.get("error") or len(result.get("rows", [])) != 1:
                raise RuntimeError(f"Native query returned an unexpected result: {result}")
            native_row = result["rows"][0]

        domain = StdioServerParameters(
            command=sys.executable, args=["-m", "src.mcp_server", "--db", str(db_path), "--no-hybrid", "--extended"],
            env=env, cwd=ROOT,
        )
        async with stdio_client(domain) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            domain_tools = [tool.name for tool in (await session.list_tools()).tools]
            report = payload(await session.call_tool("compare_routes", arguments=case))
            discovery = payload(await session.call_tool("discover_routes", arguments=discovery_case))
            actions = [route["report"]["overall_action"] for route in report["routes"]]
            path = report["routes"][0]["report"]["aggregation_violations"][0]["graph_path"]

    return {
        "native_mcp": {"server_version": info.server_info.version, "tools": native_tools, "rule": native_row},
        "packsafe_mcp": {
            "tools": domain_tools, "route_actions": actions,
            "checkpoint_differences": len(report["checkpoint_differences"]),
            "path_relationships": [edge["type"] for edge in path["relationships"]],
            "discovery": {
                "not_excluded": len(discovery["candidates"]),
                "excluded": len(discovery["excluded"]),
                "excluded_route": discovery["excluded"][0]["route"]["name"] if discovery["excluded"] else None,
                "note": discovery["note"],
            },
            "note": "VERIFY_OFFICIAL_PORTAL is not clearance; candidate flights are illustrative.",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relate", default=shutil.which("relate"), help="Path to Relate CLI 1.6.0")
    args = parser.parse_args()
    if not args.relate:
        parser.error("Relate CLI 1.6.0 not found; install it or pass --relate PATH.")
    print(json.dumps(asyncio.run(run(args.relate)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
