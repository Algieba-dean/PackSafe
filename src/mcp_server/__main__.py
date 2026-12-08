"""CLI entrypoint for the PackSafe MCP Server."""

from __future__ import annotations

import argparse
from typing import Literal

from src.engine import DEFAULT_DB_PATH
from src.mcp_server.server import create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the PackSafe MCP Server.")
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to PackSafe .rl store (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--hybrid",
        dest="hybrid",
        action="store_true",
        default=True,
        help="Enable fastembed vector + Fulltext fusion in resolve_items (enabled by default).",
    )
    parser.add_argument(
        "--no-hybrid",
        dest="hybrid",
        action="store_false",
        help="Disable fastembed vector retrieval and use 0s cold-start Fulltext + exact matching only.",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio).",
    )
    parser.add_argument(
        "--extended",
        action="store_true",
        default=False,
        help="Enable extended MCP tools (solver, batch rollback, traveler feedback, claim checker).",
    )
    args = parser.parse_args(argv)

    server = create_server(db_path=args.db, hybrid=args.hybrid, extended_tools=args.extended)
    transport: Literal["stdio", "sse", "streamable-http"] = args.transport
    server.run(transport=transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
