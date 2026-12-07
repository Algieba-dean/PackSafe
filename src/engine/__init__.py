"""PackSafe Core Cypher Engine package."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import relate

from src.engine.db import load_queries, open_store
from src.engine.db import reset_session as _reset_session_conn
from src.engine.engine import (
    apply_split_pack as _apply_split_pack_conn,
    check_itinerary_compliance as _check_itinerary_compliance_conn,
    register_rule_with_evidence as _register_rule_with_evidence_conn,
    resolve_items as _resolve_items_conn,
    setup_trip_baggage as _setup_trip_baggage_conn,
)

DEFAULT_DB_PATH = "store/packsafe.work.rl"


def _call_with_conn(fn: Any, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    db_path = kwargs.pop("db_path", None)
    if args and isinstance(args[0], relate.Connection):
        return fn(*args, **kwargs)
    if "conn" in kwargs and isinstance(kwargs["conn"], relate.Connection):
        return fn(*args, **kwargs)
    conn = open_store(db_path or DEFAULT_DB_PATH)
    try:
        return fn(conn, *args, **kwargs)
    finally:
        conn.close()


def reset_session(
    conn: relate.Connection | None = None, *, db_path: str | Path | None = None
) -> None:
    """Reset session-layer nodes via an existing connection or db_path."""
    if conn is not None:
        _reset_session_conn(conn)
        return
    c = open_store(db_path or DEFAULT_DB_PATH)
    try:
        _reset_session_conn(c)
    finally:
        c.close()


def resolve_items(*args: Any, **kwargs: Any) -> Any:
    """Resolve item queries using an existing connection or db_path."""
    return _call_with_conn(_resolve_items_conn, args, kwargs)


def setup_trip_baggage(*args: Any, **kwargs: Any) -> Any:
    """Idempotently set up trip baggage using an existing connection or db_path."""
    return _call_with_conn(_setup_trip_baggage_conn, args, kwargs)


def check_itinerary_compliance(*args: Any, **kwargs: Any) -> Any:
    """Evaluate itinerary compliance using an existing connection or db_path."""
    return _call_with_conn(_check_itinerary_compliance_conn, args, kwargs)


def apply_split_pack(*args: Any, **kwargs: Any) -> Any:
    """Split or move a packed unit using an existing connection or db_path."""
    return _call_with_conn(_apply_split_pack_conn, args, kwargs)


def register_rule_with_evidence(*args: Any, **kwargs: Any) -> Any:
    """Register a learned rule/item with evidence using an existing connection or db_path."""
    return _call_with_conn(_register_rule_with_evidence_conn, args, kwargs)


__all__ = [
    "DEFAULT_DB_PATH",
    "apply_split_pack",
    "check_itinerary_compliance",
    "load_queries",
    "open_store",
    "register_rule_with_evidence",
    "reset_session",
    "resolve_items",
    "setup_trip_baggage",
]
