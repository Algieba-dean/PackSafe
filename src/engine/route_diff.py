"""Compare the same baggage on alternative routes without persisting trips."""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import uuid4

import relate

from src.engine.db import run_query
from src.engine.engine import check_itinerary_compliance, setup_trip_baggage


def _rule_path(
    conn: relate.Connection, *, airline: str, airport: str, rule_id: str, domain: str | None
) -> dict[str, Any] | None:
    if domain == "geography":
        query = "route_diff_geography_rule_path"
        code = airport
    else:
        query = "route_diff_aviation_rule_path"
        code = airline
    rows = run_query(conn, query, {"code": code, "rule_id": rule_id})
    return rows[0]["p"].to_dict() if rows else None


def compare_routes(
    conn: relate.Connection,
    *,
    traveler: dict[str, Any],
    bags: list[dict[str, Any]],
    items: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    trip_date: str | None = None,
    existing_traveler_id: str | None = None,
    _allow_single: bool = False,
) -> dict[str, Any]:
    """Evaluate candidate itineraries in isolated rolled-back transactions.

    The connection must be in autocommit mode: rolling back a transaction owned
    by a caller would otherwise discard unrelated work.
    """
    if not bool(getattr(conn, "autocommit", True)):
        raise ValueError("Route comparison requires an autocommit connection.")
    if not routes or (len(routes) < 2 and not _allow_single):
        raise ValueError("Route comparison requires at least two routes.")
    if existing_traveler_id:
        if bags or items:
            raise ValueError("Use existing traveler baggage or a supplied baggage specification, not both.")
        if not list(conn.execute("MATCH (t:Traveler {id:$id}) RETURN t.id AS id", {"id": existing_traveler_id})):
            raise ValueError(f"Unknown traveler {existing_traveler_id!r}.")
    prefix = f"route_diff_{uuid4().hex}"
    traveler_copy = {**deepcopy(traveler), "id": f"{prefix}_traveler", "name": traveler.get("name") or "Route comparison"}
    bag_ids = {str(b["id"]): f"{prefix}_bag_{i}" for i, b in enumerate(bags)}
    if len(bag_ids) != len(bags):
        raise ValueError("Bag IDs must be unique.")
    bags_copy = [{**deepcopy(b), "id": bag_ids[str(b["id"])]} for b in bags]
    items_copy = []
    for i, item in enumerate(items):
        if str(item.get("bag_id")) not in bag_ids:
            raise ValueError(f"Unknown bag_id {item.get('bag_id')!r}.")
        items_copy.append({
            **deepcopy(item), "bag_id": bag_ids[str(item["bag_id"])],
            "packed_unit_id": f"{prefix}_item_{i}",
        })

    results: list[dict[str, Any]] = []
    for idx, route in enumerate(routes):
        itinerary = {**deepcopy(route), "id": f"{prefix}_itinerary"}
        conn.autocommit = False
        try:
            setup_trip_baggage(conn, itinerary=itinerary, traveler=traveler_copy, bags=bags_copy, items=items_copy)
            report = check_itinerary_compliance(
                conn, itinerary["id"], existing_traveler_id or traveler_copy["id"], trip_date=trip_date,
            )
            for decision in report["decisions"]:
                if decision.get("rule_id") and decision.get("airline") and decision.get("airport"):
                    decision["graph_path"] = _rule_path(
                        conn, airline=decision["airline"], airport=decision["airport"],
                        rule_id=decision["rule_id"], domain=decision.get("domain"),
                    )
            for violation in report["aggregation_violations"]:
                leg_order = violation.get("group_key", [None])[0]
                leg = next((leg for leg in itinerary["legs"] if leg.get("leg_order") == leg_order), None)
                if leg and violation.get("rule_id"):
                    violation["graph_path"] = _rule_path(
                        conn, airline=leg["airline"], airport=leg["origin"],
                        rule_id=violation["rule_id"], domain="aviation",
                    )
            results.append({"name": route.get("name") or f"Route {idx + 1}", "report": report})
        finally:
            conn.rollback()
            conn.autocommit = True

    grouped: list[dict[tuple[Any, ...], list[dict[str, Any]]]] = []
    for result in results:
        checkpoints: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for decision in result["report"]["decisions"]:
            key = (
                "checkpoint", decision.get("leg_order"), decision.get("airport"),
                decision.get("checkpoint_type"), decision.get("placement"),
                decision.get("item_id"), decision.get("component_id"), decision.get("reg_category"),
            )
            checkpoints.setdefault(key, []).append({
                "action": decision["action"], "rule_id": decision.get("rule_id"),
                "graph_path": decision.get("graph_path"), "missing_facts": decision.get("missing_facts"),
            })
        for violation in result["report"]["aggregation_violations"]:
            key = (
                "aggregate", violation.get("group_key", [None])[0], None, violation.get("agg_scope"),
                violation.get("placement"), None, None, violation.get("reg_category"),
            )
            checkpoints.setdefault(key, []).append({
                "action": violation["action"], "rule_id": violation.get("rule_id"),
                "graph_path": violation.get("graph_path"), "total_qty": violation.get("total_qty"),
            })
        grouped.append(checkpoints)
    differences = []
    for key in sorted(set().union(*(set(group) for group in grouped)), key=str):
        observations = [group.get(key, []) for group in grouped]
        signatures = [
            sorted((str(entry["action"]), str(entry.get("rule_id"))) for entry in entries)
            for entries in observations
        ]
        if any(signature != signatures[0] for signature in signatures[1:]):
            differences.append({
                "kind": key[0], "leg_order": key[1], "airport": key[2], "checkpoint_type": key[3],
                "placement": key[4], "item_id": key[5], "component_id": key[6], "reg_category": key[7],
                "routes": [
                    {"name": result["name"], "observations": entries}
                    for result, entries in zip(results, observations)
                ],
            })
    return {
        "routes": results,
        "overall_actions_differ": len({result["report"]["overall_action"] for result in results}) > 1,
        "checkpoint_differences": differences,
        "note": (
            "Temporary trip identifiers are rolled back. An empty observation means no matching "
            "checkpoint outcome, not clearance. Verification is not clearance; a missing path "
            "means no selected source-backed rule was found."
        ),
    }
