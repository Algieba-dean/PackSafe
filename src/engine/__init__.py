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
    list_traveler_feedback as _list_traveler_feedback_conn,
    register_rule_with_evidence as _register_rule_with_evidence_conn,
    resolve_items as _resolve_items_conn,
    review_traveler_feedback as _review_traveler_feedback_conn,
    rollback_learning_batch as _rollback_learning_batch_conn,
    setup_trip_baggage as _setup_trip_baggage_conn,
    solve_minimal_packing_fix as _solve_minimal_packing_fix_conn,
    submit_traveler_feedback as _submit_traveler_feedback_conn,
)
from src.engine.route_diff import compare_routes as _compare_routes_conn
from src.engine.route_discovery import discover_routes as _discover_routes_conn
from src.engine.rule_impact import rule_date_impact as _rule_date_impact_conn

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


def compare_routes(*args: Any, **kwargs: Any) -> Any:
    """Compare routes in rolled-back transactions."""
    return _call_with_conn(_compare_routes_conn, args, kwargs)


def discover_routes(*args: Any, **kwargs: Any) -> Any:
    """Evaluate invented example connections, not actual flight schedules."""
    return _call_with_conn(_discover_routes_conn, args, kwargs)


def rule_date_impact(*args: Any, **kwargs: Any) -> Any:
    """Compare saved trips around a directly sourced airline rule's start date."""
    db_path = kwargs.pop("db_path", None)
    if args and isinstance(args[0], relate.Connection):
        return _rule_date_impact_conn(*args, **kwargs)
    if "conn" in kwargs and isinstance(kwargs["conn"], relate.Connection):
        return _rule_date_impact_conn(*args, **kwargs)
    conn = open_store(db_path or DEFAULT_DB_PATH, read_only=True)
    try:
        return _rule_date_impact_conn(conn, *args, **kwargs)
    finally:
        conn.close()


def apply_split_pack(*args: Any, **kwargs: Any) -> Any:
    """Split or move a packed unit using an existing connection or db_path."""
    return _call_with_conn(_apply_split_pack_conn, args, kwargs)


def register_rule_with_evidence(*args: Any, **kwargs: Any) -> Any:
    """Register a learned rule/item with evidence using an existing connection or db_path."""
    return _call_with_conn(_register_rule_with_evidence_conn, args, kwargs)


def solve_minimal_packing_fix(*args: Any, **kwargs: Any) -> Any:
    """Find minimum-step packing fix using Relate transaction rollback search."""
    return _call_with_conn(_solve_minimal_packing_fix_conn, args, kwargs)


def rollback_learning_batch(*args: Any, **kwargs: Any) -> Any:
    """Rollback a LearningBatch by ID."""
    return _call_with_conn(_rollback_learning_batch_conn, args, kwargs)


def submit_traveler_feedback(*args: Any, **kwargs: Any) -> Any:
    """Record a TravelerFeedback observation verifying a RuleTier."""
    return _call_with_conn(_submit_traveler_feedback_conn, args, kwargs)


def review_traveler_feedback(*args: Any, **kwargs: Any) -> Any:
    """Confirm or reject a TravelerFeedback observation."""
    return _call_with_conn(_review_traveler_feedback_conn, args, kwargs)


def list_traveler_feedback(*args: Any, **kwargs: Any) -> Any:
    """List TravelerFeedback observations."""
    return _call_with_conn(_list_traveler_feedback_conn, args, kwargs)


__all__ = [
    "DEFAULT_DB_PATH",
    "apply_split_pack",
    "check_itinerary_compliance",
    "compare_routes",
    "list_traveler_feedback",
    "load_queries",
    "open_store",
    "register_rule_with_evidence",
    "reset_session",
    "resolve_items",
    "rule_date_impact",
    "review_traveler_feedback",
    "rollback_learning_batch",
    "setup_trip_baggage",
    "solve_minimal_packing_fix",
    "submit_traveler_feedback",
]
