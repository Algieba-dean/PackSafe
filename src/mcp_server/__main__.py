"""CLI entrypoint for the PackSafe 5-tool MCP Server."""

from __future__ import annotations

import argparse
from typing import Literal

from src.engine import DEFAULT_DB_PATH
from src.mcp_server.server import create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the PackSafe 5-tool MCP Server.")
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to PackSafe .rl store (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Enable fastembed vector + Fulltext fusion in resolve_items.",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio).",
    )
    args = parser.parse_args(argv)

    server = create_server(db_path=args.db, hybrid=args.hybrid)
    transport: Literal["stdio", "sse", "streamable-http"] = args.transport
    server.run(transport=transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
