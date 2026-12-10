"""Discover illustrative graph paths, then evaluate each with the full engine."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import relate

from src.engine.db import run_query
from src.engine.route_diff import compare_routes

DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "illustrative_routes.json"

def discover_routes(
    conn: relate.Connection,
    *,
    origin: str,
    destination: str,
    traveler: dict[str, Any],
    bags: list[dict[str, Any]],
    items: list[dict[str, Any]],
    trip_date: str | None = None,
    existing_traveler_id: str | None = None,
    max_legs: int = 2,
    max_candidates: int = 20,
) -> dict[str, Any]:
    """Explore an invented network; none of its links establish real service."""
    if not bool(getattr(conn, "autocommit", True)):
        raise ValueError("Route discovery requires an autocommit connection.")
    if not isinstance(max_legs, int) or isinstance(max_legs, bool) or not 1 <= max_legs <= 3:
        raise ValueError("max_legs must be an integer from 1 to 3.")
    if not isinstance(max_candidates, int) or isinstance(max_candidates, bool) or not 1 <= max_candidates <= 50:
        raise ValueError("max_candidates must be an integer from 1 to 50.")
    if not isinstance(origin, str) or not isinstance(destination, str):
        raise ValueError("Origin and destination must be airport codes.")
    origin, destination = origin.strip().upper(), destination.strip().upper()
    if not origin or not destination or origin == destination:
        raise ValueError("Specify distinct origin and destination airport codes.")

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    batch_id = uuid4().hex
    conn.autocommit = False
    try:
        for link in data["connections"]:
            rows = run_query(conn, "create_illustrative_connection", {**link, "batch_id": batch_id})
            if len(rows) != 1:
                raise ValueError(f"Illustrative connection references unknown topology: {link!r}")
        rows = run_query(conn, "discover_illustrative_routes", {
            "origin": origin, "destination": destination, "batch_id": batch_id,
            "max_legs": max_legs, "limit": max_candidates + 1,
        })
        paths = [(list(row["codes"]), list(row["airlines"])) for row in rows]
    finally:
        conn.rollback()
        conn.autocommit = True

    truncated = len(paths) > max_candidates
    routes = []
    for codes, airlines in paths[:max_candidates]:
        if len(set(codes)) != len(codes):
            continue
        legs = [
            {"leg_order": i + 1, "origin": codes[i], "destination": codes[i + 1], "airline": airline}
            for i, airline in enumerate(airlines)
        ]
        routes.append({"name": " -> ".join(codes), "legs": legs})

    if routes:
        results = compare_routes(
            conn, traveler=traveler, bags=bags, items=items, routes=routes,
            trip_date=trip_date, existing_traveler_id=existing_traveler_id,
            _allow_single=True,
        )["routes"]
    else:
        results = []
    candidates, excluded = [], []
    for route, result in zip(routes, results):
        report = result["report"]
        bans = [d for d in report["decisions"] if d["action"] == "ban"]
        aggregate_bans = [v for v in report["aggregation_violations"] if v["action"] == "ban"]
        entry = {
            "route": route, "report": report,
            "classification": "modeled_ban" if bans or aggregate_bans else "not_excluded_by_modeled_ban",
        }
        (excluded if bans or aggregate_bans else candidates).append(entry)
    return {
        "origin": origin, "destination": destination,
        "max_legs": max_legs, "truncated": truncated,
        "candidates": candidates, "excluded": excluded,
        "note": (
            "Invented example connections only: not flight schedules, actual operating airlines, "
            "bookable journeys or travel clearance. Transit mode and recheck facts are unspecified. "
            "No modeled ban does not mean safe or permitted; inspect every verification and obligation. "
            "The network is incomplete and temporary graph edges and itineraries are rolled back."
        ),
    }
