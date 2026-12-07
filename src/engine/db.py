"""Relate single-file (.rl) connection and query loader for PackSafe."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import relate

QUERIES_PATH = Path(__file__).with_name("queries.json")


@lru_cache(maxsize=1)
def load_queries() -> dict[str, str]:
    """Load the single-source-of-truth Cypher queries from queries.json."""
    with QUERIES_PATH.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("queries.json must be a JSON object mapping query names to Cypher strings.")
    return {str(k): str(v) for k, v in data.items()}


def open_store(db_path: str | Path, read_only: bool = False) -> relate.Connection:
    """Open a Relate .rl connection."""
    return relate.connect(str(db_path), read_only=read_only)


def run_cypher(
    conn: relate.Connection, cypher: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Execute a parameterized Cypher query and return rows as dictionaries."""
    result = conn.execute(cypher, params or {})
    return [dict(row) for row in result]


def run_query(
    conn: relate.Connection, query_name: str, params: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Execute a named query from queries.json."""
    queries = load_queries()
    if query_name not in queries:
        raise KeyError(f"Unknown query '{query_name}' in queries.json.")
    return run_cypher(conn, queries[query_name], params)


def reset_session(conn: relate.Connection) -> None:
    """Delete all session-layer nodes while preserving static rules and learned knowledge."""
    run_query(conn, "reset_session_nodes")
    conn.commit()
