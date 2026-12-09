"""Core Cypher reasoning engine for PackSafe (Track 2)."""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import relate

from src.engine.contracts import (
    ACTION_ADVISORY,
    ACTION_AIRLINE_APPROVAL,
    ACTION_ALLOW,
    ACTION_BAN,
    ACTION_PRE_APPROVAL_REQUIRED,
    ACTION_SEVERITY,
    ACTION_VERIFY_OFFICIAL_PORTAL,
    AGENT_LEARNED_SOURCE,
    OVERRIDE_MODE_BASELINE,
    OVERRIDE_MODE_EXCEPTION,
    ApplySplitPackOutput,
    CheckItineraryComplianceOutput,
    ComplianceDecision,
    RegisterRuleWithEvidenceOutput,
    ResolveItemsOutput,
    SetupTripBaggageOutput,
    validate_agg_scope,
    validate_enforces_scope,
    validate_evidence,
    validate_placement,
    validate_rule_action,
    validate_split_pack_request,
)
from src.engine.db import run_query

_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/])')


def _sanitize_fulltext_query(raw: str) -> str:
    """Escape Lucene special characters and join non-empty tokens for Relate fulltext."""
    cleaned = _LUCENE_SPECIAL.sub(" ", raw).strip()
    tokens = [t for t in cleaned.split() if t]
    return " ".join(tokens)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


_OVERALL_ACTION_RANK: dict[str, int] = {
    ACTION_ALLOW: 1,
    ACTION_AIRLINE_APPROVAL: 2,
    ACTION_PRE_APPROVAL_REQUIRED: 3,
    ACTION_VERIFY_OFFICIAL_PORTAL: 4,
    ACTION_BAN: 5,
}


def _max_action(actions: list[str]) -> str:
    if not actions:
        return ACTION_ALLOW
    return max(actions, key=lambda a: _OVERALL_ACTION_RANK.get(a, 0))


_HYBRID_VECTOR_MIN_SCORE = 0.81


@lru_cache(maxsize=1)
def _get_embedding_model() -> Any:
    """Lazy-load fastembed TextEmbedding model only when hybrid mode is requested."""
    from fastembed import TextEmbedding

    return TextEmbedding(model_name="BAAI/bge-small-en-v1.5")


def _embed_query(text: str) -> list[float] | None:
    """Compute a normalized query embedding vector, returning None if unavailable/offline."""
    try:
        model = _get_embedding_model()
        vec = next(iter(model.embed([text])), None)
        if vec is None:
            return None
        return [float(x) for x in vec]
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Tool 1: resolve_items
# ---------------------------------------------------------------------------


def resolve_items(
    conn: relate.Connection,
    items: list[dict[str, Any]],
    hybrid: bool = False,
) -> ResolveItemsOutput:
    """Resolve structured item queries using exact/alias match then Fulltext (or hybrid)."""
    resolved: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []

    for entry in items:
        query_str = str(entry.get("item_query", "")).strip()
        raw_qty = entry.get("qty")
        qty = int(raw_qty) if raw_qty is not None else 1
        unit_value = entry.get("unit_value")

        if not query_str:
            unresolved.append(
                {
                    "item_query": query_str,
                    "status": "unresolved",
                    "item_id": None,
                    "name": None,
                    "category": None,
                    "qty": qty,
                    "unit_value": unit_value,
                    "match_method": "none",
                    "score": 0.0,
                    "has_removable_components": False,
                    "components": [],
                }
            )
            continue

        match_row: dict[str, Any] | None = None
        match_method = "none"
        score = 0.0

        exact_rows = run_query(conn, "resolve_item_exact", {"query": query_str})
        if exact_rows:
            match_row = exact_rows[0]
            match_method = str(match_row["match_method"])
            score = 1.0
        else:
            ft_query = _sanitize_fulltext_query(query_str)
            q_vec = _embed_query(query_str) if hybrid else None

            if hybrid and q_vec is not None and ft_query:
                try:
                    hybrid_rows = run_query(
                        conn,
                        "resolve_item_hybrid",
                        {
                            "query": ft_query,
                            "embedding": q_vec,
                            "limit": 5,
                            "vec_min_score": _HYBRID_VECTOR_MIN_SCORE,
                        },
                    )
                except relate.RelateError:
                    # Fallback when item_vec index is absent (e.g. minimal unit-test stores)
                    try:
                        hybrid_rows = [
                            dict(r)
                            for r in conn.execute(
                                "CALL () { "
                                "CALL db.index.fulltext.queryNodes('item_ft', $query) YIELD node, score "
                                "WITH node, score ORDER BY score DESC LIMIT $limit "
                                "WITH collect({node: node, score: score}) AS ft_list "
                                "UNWIND range(0, size(ft_list) - 1) AS idx "
                                "WITH ft_list[idx].node AS node, idx AS rank, ft_list[idx].score AS raw_score "
                                "RETURN node, 0.4 * (1.0 / (60.0 + rank + 1.0)) AS rrf_score, raw_score AS ft_score, 0.0 AS vec_score "
                                "UNION ALL "
                                "MATCH (node:Item) WHERE node.embedding IS NOT NULL "
                                "WITH node, vector.similarity.cosine(node.embedding, $embedding) AS score "
                                "ORDER BY score DESC LIMIT $limit "
                                "WITH collect({node: node, score: score}) AS vec_list "
                                "UNWIND range(0, size(vec_list) - 1) AS idx "
                                "WITH vec_list[idx].node AS node, idx AS rank, vec_list[idx].score AS raw_score "
                                "RETURN node, 0.6 * (1.0 / (60.0 + rank + 1.0)) AS rrf_score, 0.0 AS ft_score, raw_score AS vec_score "
                                "} WITH node, SUM(rrf_score) AS fused_score, MAX(ft_score) AS ft_score, MAX(vec_score) AS vec_score "
                                "WHERE ft_score > 0.0 OR vec_score >= $vec_min_score "
                                "RETURN node.id AS item_id, node.name AS name, node.category AS category, "
                                "fused_score AS score, ft_score, vec_score "
                                "ORDER BY fused_score DESC LIMIT $limit",
                                {
                                    "query": ft_query,
                                    "embedding": q_vec,
                                    "limit": 5,
                                    "vec_min_score": _HYBRID_VECTOR_MIN_SCORE,
                                },
                            )
                        ]
                    except relate.RelateError:
                        hybrid_rows = []
                if hybrid_rows:
                    match_row = hybrid_rows[0]
                    vec_s = float(match_row.get("vec_score") or 0.0)
                    match_method = "hybrid" if vec_s > 0.0 else "fulltext"
                    score = round(float(match_row.get("score") or 0.0), 4)

            if match_row is None and hybrid and q_vec is not None and not ft_query:
                try:
                    vec_rows = run_query(
                        conn,
                        "resolve_item_vector",
                        {"embedding": q_vec, "limit": 5},
                    )
                    for r in vec_rows:
                        v_s = float(r.get("score") or 0.0)
                        if v_s >= _HYBRID_VECTOR_MIN_SCORE:
                            match_row = r
                            match_method = "hybrid"
                            score = round(v_s, 4)
                            break
                except relate.RelateError:
                    match_row = None

            if match_row is None and ft_query:
                try:
                    ft_rows = run_query(
                        conn,
                        "resolve_item_fulltext",
                        {"query": ft_query, "limit": 1},
                    )
                    if ft_rows:
                        match_row = ft_rows[0]
                        match_method = "fulltext"
                        score = float(match_row.get("score", 0.0))
                except relate.RelateError:
                    ft_rows = []

        if match_row is not None:
            comp_rows = run_query(
                conn, "get_item_components", {"item_id": match_row["item_id"]}
            )
            has_removable = any(bool(c.get("removable")) for c in comp_rows)
            resolved.append(
                {
                    "item_query": query_str,
                    "status": "resolved",
                    "item_id": match_row["item_id"],
                    "name": match_row["name"],
                    "category": match_row["category"],
                    "qty": qty,
                    "unit_value": unit_value,
                    "match_method": match_method,
                    "score": score,
                    "has_removable_components": has_removable,
                    "components": comp_rows,
                }
            )
        else:
            unresolved.append(
                {
                    "item_query": query_str,
                    "status": "unresolved",
                    "item_id": None,
                    "name": None,
                    "category": None,
                    "qty": qty,
                    "unit_value": unit_value,
                    "match_method": "none",
                    "score": 0.0,
                    "has_removable_components": False,
                    "components": [],
                }
            )

    return {"resolved": resolved, "unresolved": unresolved}


# ---------------------------------------------------------------------------
# Tool 2: setup_trip_baggage
# ---------------------------------------------------------------------------


def setup_trip_baggage(
    conn: relate.Connection,
    itinerary: dict[str, Any],
    traveler: dict[str, Any],
    bags: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> SetupTripBaggageOutput:
    """Idempotently set up itinerary legs, transits, traveler bags, and packed units."""
    itinerary_id = str(itinerary["id"])
    itinerary_name = str(itinerary.get("name", itinerary_id))
    traveler_id = str(traveler["id"])
    traveler_name = str(traveler.get("name", traveler_id))

    prev_autocommit = bool(getattr(conn, "autocommit", True))
    if prev_autocommit:
        conn.autocommit = False
    try:
        # Scoped idempotent cleanup: remove prior legs/transits for itinerary_id and bags/units for traveler_id
        run_query(conn, "cleanup_itinerary_legs", {"itinerary_id": itinerary_id})
        run_query(conn, "cleanup_traveler_scope", {"traveler_id": traveler_id})

        run_query(
            conn,
            "upsert_itinerary_and_traveler",
            {
                "itinerary_id": itinerary_id,
                "itinerary_name": itinerary_name,
                "traveler_id": traveler_id,
                "traveler_name": traveler_name,
            },
        )

        legs = sorted(itinerary.get("legs", []), key=lambda l: int(l["leg_order"]))
        leg_ids: list[str] = []
        for leg in legs:
            leg_order = int(leg["leg_order"])
            leg_id = f"{itinerary_id}_leg_{leg_order}"
            leg_rows = run_query(
                conn,
                "create_flight_leg",
                {
                    "itinerary_id": itinerary_id,
                    "leg_id": leg_id,
                    "leg_order": leg_order,
                    "flight_no": str(leg.get("flight_no", f"FL{leg_order}")),
                    "origin": str(leg["origin"]),
                    "destination": str(leg["destination"]),
                    "airline": str(leg["airline"]),
                },
            )
            if not leg_rows:
                raise ValueError(
                    f"Failed to create FlightLeg {leg_order}: unknown airport or airline "
                    f"({leg['origin']} -> {leg['destination']} on {leg['airline']})."
                )
            leg_ids.append(leg_id)

        for idx, leg in enumerate(legs[:-1]):
            transit = leg.get("transit_to_next")
            if transit is None and ("transit_mode" in leg or "recheck_baggage" in leg):
                transit = {
                    "mode": leg.get("transit_mode"),
                    "recheck_baggage": leg.get("recheck_baggage"),
                }
            if transit is not None:
                mode = str(transit.get("mode") or "unknown")
                raw_recheck = transit.get("recheck_baggage")
                recheck_unknown = raw_recheck is None
                recheck = False if recheck_unknown else bool(raw_recheck)
                run_query(
                    conn,
                    "create_transit",
                    {
                        "from_leg_id": leg_ids[idx],
                        "to_leg_id": leg_ids[idx + 1],
                        "transit_id": f"{itinerary_id}_tr_{idx + 1}",
                        "mode": mode,
                        "recheck_baggage": recheck,
                        "recheck_unknown": recheck_unknown,
                    },
                )

        for bag in bags:
            bag_type = str(bag["bag_type"])
            validate_placement(bag_type)
            run_query(
                conn,
                "create_bag",
                {
                    "traveler_id": traveler_id,
                    "bag_id": str(bag["id"]),
                    "bag_type": bag_type,
                },
            )

        packed_units_created: list[dict[str, Any]] = []
        item_removable_cache: dict[str, bool] = {}
        unit_seq = 0
        for item in items:
            bag_id = str(item["bag_id"])
            raw_qty = item.get("qty")
            qty = int(raw_qty) if raw_qty is not None else 1
            unit_value = item.get("unit_value")
            item_id = item.get("item_id")
            unresolved_query = item.get("unresolved_query")
            explicit_unit_id = item.get("packed_unit_id")

            if unresolved_query or not item_id:
                unit_seq += 1
                pu_id = str(explicit_unit_id or f"{traveler_id}_pu_{unit_seq}")
                pu_rows = run_query(
                    conn,
                    "create_packed_unit_unresolved",
                    {
                        "bag_id": bag_id,
                        "packed_unit_id": pu_id,
                        "qty": qty,
                        "unit_value": unit_value,
                        "unresolved_query": str(unresolved_query or item.get("item_query", "unknown")),
                    },
                )
                if not pu_rows:
                    raise ValueError(f"Unknown bag_id '{bag_id}' for unresolved item.")
                packed_units_created.append(
                    {"packed_unit_id": pu_id, "bag_id": bag_id, "qty": qty, "unresolved": True}
                )
                continue

            item_id_str = str(item_id)
            if item_id_str not in item_removable_cache:
                comp_rows = run_query(conn, "get_item_components", {"item_id": item_id_str})
                item_removable_cache[item_id_str] = any(bool(c.get("removable")) for c in comp_rows)
            has_removable = item_removable_cache[item_id_str]

            if has_removable:
                # Instantiate one PackedUnit (qty=1, unit_value=null) per physical device
                for device_idx in range(qty):
                    unit_seq += 1
                    pu_id = (
                        f"{explicit_unit_id}_{device_idx + 1}"
                        if explicit_unit_id and qty > 1
                        else str(explicit_unit_id or f"{traveler_id}_pu_{unit_seq}")
                    )
                    pu_rows = run_query(
                        conn,
                        "create_packed_unit_item",
                        {
                            "bag_id": bag_id,
                            "item_id": item_id_str,
                            "packed_unit_id": pu_id,
                            "qty": 1,
                            "unit_value": None,
                        },
                    )
                    if not pu_rows:
                        raise ValueError(
                            f"Failed to pack item '{item_id_str}' into bag '{bag_id}'."
                        )
                    packed_units_created.append(
                        {"packed_unit_id": pu_id, "bag_id": bag_id, "item_id": item_id, "qty": 1}
                    )
            else:
                unit_seq += 1
                pu_id = str(explicit_unit_id or f"{traveler_id}_pu_{unit_seq}")
                pu_rows = run_query(
                    conn,
                    "create_packed_unit_item",
                    {
                        "bag_id": bag_id,
                        "item_id": item_id_str,
                        "packed_unit_id": pu_id,
                        "qty": qty,
                        "unit_value": unit_value,
                    },
                )
                if not pu_rows:
                    raise ValueError(
                        f"Failed to pack item '{item_id_str}' into bag '{bag_id}'."
                    )
                packed_units_created.append(
                    {"packed_unit_id": pu_id, "bag_id": bag_id, "item_id": item_id, "qty": qty}
                )

        conn.commit()
    except Exception:
        if prev_autocommit:
            conn.rollback()
        raise
    finally:
        if prev_autocommit:
            conn.autocommit = True

    return {
        "status": "ok",
        "itinerary_id": itinerary_id,
        "traveler_id": traveler_id,
        "bags_created": len(bags),
        "packed_units_created": packed_units_created,
    }


# ---------------------------------------------------------------------------
# Tool 3: check_itinerary_compliance
# ---------------------------------------------------------------------------


_AUTHORITATIVE_TIERS = frozenset({"primary_excerpt", "verified_exception"})
_NON_AUTHORITATIVE_TIERS = frozenset({"baseline_template", "candidate_submission"})
_AIRSIDE_ONLY_CATEGORIES = frozenset({"lithium_battery", "li_battery", "liquid_aerosol_gel", "liquid_aerosol", "liquid"})
_CUSTOMS_ONLY_CATEGORIES = frozenset({"controlled_medication", "controlled_med"})


def _is_authoritative_rule_row(row: dict[str, Any]) -> bool:
    """Only verified rules with an actual Evidence node and approved provenance_tier govern rulings."""
    if not row.get("verified"):
        return False
    if not row.get("evidence_id"):
        return False
    tier = row.get("provenance_tier")
    return isinstance(tier, str) and tier in _AUTHORITATIVE_TIERS


def _is_category_applicable_to_scopes(reg_category: str, cp_scopes: list[str]) -> bool:
    """Return True if reg_category is regulated under any of the checkpoint's enforces_scopes."""
    cat = str(reg_category or "").strip().lower()
    if "security_airside" in cp_scopes and cat not in _CUSTOMS_ONLY_CATEGORIES:
        return True
    if "customs_landside" in cp_scopes and cat not in _AIRSIDE_ONLY_CATEGORIES:
        return True
    if "all" in cp_scopes and "security_airside" not in cp_scopes and "customs_landside" not in cp_scopes:
        return True
    return False


def _rule_rank_key(row: dict[str, Any]) -> tuple[int, int, int]:
    return (
        int(row["depth"]),
        0 if row.get("override_mode") == "exception" else 1,
        1 if row.get("is_catch_all") else 0,
    )


def _pick_domain_winner(
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Pick the most specific authoritative rule, collect advisories/templates, and flag ties with conflicting actions."""
    advisories: list[dict[str, Any]] = []
    verified_rows: list[dict[str, Any]] = []

    for row in rows:
        if _is_authoritative_rule_row(row):
            verified_rows.append(row)
        else:
            tier = row.get("provenance_tier")
            advisory_kind = (
                "template_lead"
                if tier == "baseline_template"
                else ("candidate_pending" if tier == "candidate_submission" else "unverified_advisory")
            )
            advisories.append(
                {
                    "action": ACTION_ADVISORY,
                    "advisory_kind": advisory_kind,
                    "rule_id": row.get("rule_id"),
                    "jurisdiction_code": row.get("jurisdiction_code"),
                    "source": row.get("source"),
                    "notes": row.get("notes"),
                    "evidence": (
                        {
                            "evidence_id": row.get("evidence_id"),
                            "source_url": row.get("source_url"),
                            "quote": row.get("quote"),
                            "effective_date": row.get("effective_date"),
                            "provenance_tier": tier,
                        }
                        if row.get("evidence_id")
                        else None
                    ),
                }
            )

    if not verified_rows:
        return None, advisories, []

    best_rank = min(_rule_rank_key(r) for r in verified_rows)
    top_rows = [r for r in verified_rows if _rule_rank_key(r) == best_rank]
    distinct_actions = {str(r.get("action")) for r in top_rows}
    if len(distinct_actions) > 1:
        return None, advisories, top_rows

    return top_rows[0], advisories, []


def _collect_exposures(conn: relate.Connection, traveler_id: str) -> list[dict[str, Any]]:
    exposures: list[dict[str, Any]] = []

    for row in run_query(
        conn, "get_atomic_and_detached_exposures", {"traveler_id": traveler_id}
    ):
        labels = set(row.get("target_labels") or [])
        is_component = "Component" in labels
        exposures.append(
            {
                "packed_unit_id": row["packed_unit_id"],
                "bag_id": row["bag_id"],
                "placement": row["placement"],
                "item_id": None if is_component else row["target_id"],
                "component_id": row["target_id"] if is_component else None,
                "name": row["name"],
                "reg_category": row["reg_category"],
                "qty": int(row["qty"]),
                "unit_value": row["unit_value"],
            }
        )

    for row in run_query(
        conn, "get_attached_component_exposures", {"traveler_id": traveler_id}
    ):
        exposures.append(
            {
                "packed_unit_id": row["packed_unit_id"],
                "bag_id": row["bag_id"],
                "placement": row["placement"],
                "item_id": row["item_id"],
                "component_id": row["component_id"],
                "name": f"{row['item_name']} -> {row['component_name']}",
                "reg_category": row["reg_category"],
                "qty": int(row["qty"]),
                "unit_value": row["unit_value"],
            }
        )

    return exposures


def _build_trigger_checkpoints(legs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build the 3 leg types x 2 bag types ENFORCES.scope trigger checkpoints."""
    checkpoints: list[dict[str, Any]] = []
    for idx, leg in enumerate(legs):
        leg_order = int(leg["leg_order"])
        airline = str(leg["airline"])
        flight_no = str(leg.get("flight_no") or airline)
        origin = str(leg["origin"])
        dest = str(leg["destination"])

        # 1. Origin airport: both carry_on and checked trigger security_airside
        for placement in ("carry_on", "checked"):
            checkpoints.append(
                {
                    "leg_order": leg_order,
                    "airport": origin,
                    "airline": airline,
                    "flight_no": flight_no,
                    "placement": placement,
                    "enforces_scopes": ["security_airside", "all"],
                    "checkpoint_type": "origin_security",
                    "transit_mode": None,
                    "recheck_baggage": False,
                    "customs_entry_airport": None,
                }
            )

        # 2. Transit at leg destination (if connected to next leg)
        transit_mode = leg.get("transit_mode")
        if transit_mode is not None:
            recheck = bool(leg.get("recheck_baggage"))
            next_leg = legs[idx + 1] if idx + 1 < len(legs) else leg
            next_airline = str(next_leg["airline"])
            next_flight_no = str(next_leg.get("flight_no") or next_airline)
            # carry_on always triggers transit security_airside
            checkpoints.append(
                {
                    "leg_order": leg_order,
                    "airport": dest,
                    "airline": next_airline,
                    "flight_no": next_flight_no,
                    "placement": "carry_on",
                    "enforces_scopes": ["security_airside", "all"],
                    "checkpoint_type": "transit_security",
                    "transit_mode": str(transit_mode),
                    "recheck_baggage": recheck,
                    "customs_entry_airport": None,
                }
            )
            # checked triggers transit security_airside ONLY if recheck_baggage = true
            if recheck:
                checkpoints.append(
                    {
                        "leg_order": leg_order,
                        "airport": dest,
                        "airline": next_airline,
                        "flight_no": next_flight_no,
                        "placement": "checked",
                        "enforces_scopes": ["security_airside", "all"],
                        "checkpoint_type": "transit_security",
                        "transit_mode": str(transit_mode),
                        "recheck_baggage": True,
                        "customs_entry_airport": None,
                    }
                )
            # landside transit triggers customs_landside for BOTH carry_on and checked
            if transit_mode == "landside":
                for placement in ("carry_on", "checked"):
                    checkpoints.append(
                        {
                            "leg_order": leg_order,
                            "airport": dest,
                            "airline": next_airline,
                            "flight_no": next_flight_no,
                            "placement": placement,
                            "enforces_scopes": ["customs_landside", "all"],
                            "checkpoint_type": "transit_customs",
                            "transit_mode": str(transit_mode),
                            "recheck_baggage": recheck,
                            "customs_entry_airport": dest,
                        }
                    )

        # 3. Final destination airport: both carry_on and checked trigger customs_landside
        if idx == len(legs) - 1:
            for placement in ("carry_on", "checked"):
                checkpoints.append(
                    {
                        "leg_order": leg_order,
                        "airport": dest,
                        "airline": airline,
                        "flight_no": flight_no,
                        "placement": placement,
                        "enforces_scopes": ["customs_landside", "all"],
                        "checkpoint_type": "destination_customs",
                        "transit_mode": None,
                        "recheck_baggage": False,
                        "customs_entry_airport": dest,
                    }
                )

    return checkpoints


def _build_triggered_scopes(
    legs: list[dict[str, Any]], bag_types: list[str]
) -> list[dict[str, Any]]:
    """Build explicit per-(leg_order, airport, bag_type) triggered scope entries."""
    entries: list[dict[str, Any]] = []
    for idx, leg in enumerate(legs):
        leg_order = int(leg["leg_order"])
        origin = str(leg["origin"])
        dest = str(leg["destination"])

        for bt in bag_types:
            entries.append(
                {
                    "leg_order": leg_order,
                    "airport": origin,
                    "bag_type": bt,
                    "scopes": ["security_airside"],
                }
            )

        transit_mode = leg.get("transit_mode")
        if transit_mode is not None:
            recheck = bool(leg.get("recheck_baggage"))
            for bt in bag_types:
                scopes: list[str] = []
                if bt == "carry_on" or recheck:
                    scopes.append("security_airside")
                if transit_mode == "landside":
                    scopes.append("customs_landside")
                entries.append(
                    {
                        "leg_order": leg_order,
                        "airport": dest,
                        "bag_type": bt,
                        "scopes": scopes,
                    }
                )

        if idx == len(legs) - 1:
            for bt in bag_types:
                entries.append(
                    {
                        "leg_order": leg_order,
                        "airport": dest,
                        "bag_type": bt,
                        "scopes": ["customs_landside"],
                    }
                )

    return entries


OFFICIAL_PORTAL_LINKS: dict[str, dict[str, str]] = {
    "IATA": {"label": "IATA Dangerous Goods & Travel Centre", "url": "https://www.iata.org/en/programs/cargo/dgr/"},
    "US": {"label": "TSA What Can I Bring / FAA PackSafe", "url": "https://www.tsa.gov/travel/security-screening/whatcanibring/all"},
    "CN": {"label": "CAAC Aviation Security", "url": "https://www.caac.gov.cn/"},
    "SG": {"label": "Singapore ICA / CAAS", "url": "https://www.ica.gov.sg/enter-transit-depart/entering-singapore/what-you-can-bring"},
    "UK": {"label": "UK Gov Hand Luggage & Customs", "url": "https://www.gov.uk/hand-luggage-restrictions"},
    "EU": {"label": "EU Air Passenger Security", "url": "https://transport.ec.europa.eu/transport-modes/air/aviation-security_en"},
    "JP": {"label": "Japan MLIT & Customs", "url": "https://www.mlit.go.jp/en/koku/index.html"},
    "AU": {"label": "Australia Home Affairs / CASA", "url": "https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in"},
    "CA": {"label": "CATSA What Can I Bring", "url": "https://www.catsa-acsta.gc.ca/en/what-can-bring"},
    "KR": {"label": "Korea MOLIT / Customs", "url": "https://www.customs.go.kr/english/main.do"},
    "AE": {"label": "UAE GCAA / Dubai Customs", "url": "https://www.dubaicustoms.gov.ae/en/Passengers/Pages/Restricted-and-Prohibited-Items.aspx"},
    "CH": {"label": "Switzerland FOCA / Swissmedic", "url": "https://www.bazl.admin.ch/bazl/en/home/passagiere/flugreise-vorbereiten/handgepaeck.html"},
    "TH": {"label": "Thailand CAAT / Thai Customs", "url": "https://www.customs.go.th/cont_strc_simple.php?ini_content=individual_F01_160930_01&lang=en"},
    "QA": {"label": "Qatar General Authority of Customs", "url": "https://www.customs.gov.qa/English/Travellers/Pages/Restricted-and-Prohibited-Goods.aspx"},
    "SQ": {"label": "Singapore Airlines Baggage", "url": "https://www.singaporeair.com/en_UK/us/travel-info/baggage/"},
    "CA_AL": {"label": "Air China Baggage", "url": "https://www.airchina.com/"},
}

def _load_airport_portal_map() -> dict[str, str]:
    base: dict[str, str] = {
        "PEK": "CN", "PVG": "CN", "CAN": "CN", "PKX": "CN",
        "SIN": "SG", "LHR": "UK", "LGW": "UK",
        "FRA": "EU", "CDG": "EU", "AMS": "EU", "MUC": "EU", "MAD": "EU", "FCO": "EU",
        "JFK": "US", "LAX": "US", "SFO": "US", "ORD": "US",
        "NRT": "JP", "HND": "JP", "KIX": "JP",
        "SYD": "AU", "MEL": "AU", "YYZ": "CA", "YVR": "CA",
        "ICN": "KR", "DXB": "AE", "AUH": "AE",
        "ZRH": "CH", "BKK": "TH", "DOH": "QA",
    }
    topo_path = Path(__file__).resolve().parents[2] / "data" / "rules" / "topology.json"
    if topo_path.exists():
        try:
            topo = json.loads(topo_path.read_text(encoding="utf-8"))
            country_to_bloc = {
                c["code"]: c["bloc_code"]
                for c in topo.get("countries", [])
                if c.get("bloc_code")
            }
            for ap in topo.get("airports", []):
                code = ap.get("code")
                cc = ap.get("country_code")
                if code and code not in base and cc:
                    candidate = country_to_bloc.get(cc, cc)
                    base[code] = candidate if candidate in OFFICIAL_PORTAL_LINKS else "IATA"
        except Exception:
            pass
    return base


AIRPORT_PORTAL_MAP: dict[str, str] = _load_airport_portal_map()


def _build_official_portals(airports: list[str], airlines: list[str]) -> list[dict[str, str]]:
    portals: list[dict[str, str]] = [OFFICIAL_PORTAL_LINKS["IATA"]]
    seen_urls: set[str] = {OFFICIAL_PORTAL_LINKS["IATA"]["url"]}
    for ap in airports:
        code = AIRPORT_PORTAL_MAP.get(ap)
        if code and code in OFFICIAL_PORTAL_LINKS:
            entry = OFFICIAL_PORTAL_LINKS[code]
            if entry["url"] not in seen_urls:
                seen_urls.add(entry["url"])
                portals.append(entry)
    for al in airlines:
        key = "CA_AL" if al == "CA" else al
        if key in OFFICIAL_PORTAL_LINKS:
            entry = OFFICIAL_PORTAL_LINKS[key]
            if entry["url"] not in seen_urls:
                seen_urls.add(entry["url"])
                portals.append(entry)
    return portals


def _build_decisive_edges(
    cp: dict[str, Any],
    winner: dict[str, Any],
    winner_domain: str,
) -> list[dict[str, Any]]:
    """Return the 1-2 minimal graph edges responsible for a non-allow decision."""
    edges: list[dict[str, Any]] = []
    cp_type = str(cp.get("checkpoint_type") or "")
    recheck = bool(cp.get("recheck_baggage", False))
    transit_mode = cp.get("transit_mode")

    if cp_type in ("transit_security", "transit_customs"):
        recheck_str = "Recheck=True" if recheck else "Recheck=False"
        mode_str = ", Landside" if transit_mode == "landside" else ""
        edges.append(
            {
                "edge_type": "CONNECTS_VIA",
                "label": f"{cp['airport']} ({recheck_str}{mode_str})",
                "airport": cp["airport"],
                "transit_mode": transit_mode,
                "recheck_baggage": recheck,
            }
        )
    else:
        edge_type = "DEPARTS" if cp_type == "origin_security" else "ARRIVES"
        edges.append(
            {
                "edge_type": edge_type,
                "label": f"{cp['airport']} ({cp_type.replace('_', ' ')})",
                "airport": cp["airport"],
                "checkpoint_type": cp_type,
            }
        )

    j_code = str(winner.get("jurisdiction_code") or "")
    if winner_domain == "aviation":
        flight_label = str(cp.get("flight_no") or cp["airline"])
        edges.append(
            {
                "edge_type": "OPERATED_BY+ENFORCES",
                "label": f"{flight_label} ({j_code})" if j_code else flight_label,
                "airline": cp["airline"],
                "flight_no": cp.get("flight_no"),
                "jurisdiction_code": j_code or None,
                "rule_id": str(winner.get("rule_id") or ""),
                "domain": winner_domain,
            }
        )
    else:
        edges.append(
            {
                "edge_type": "ENFORCES",
                "label": f"{j_code} ({winner.get('enforces_scope', 'all')})",
                "jurisdiction_code": j_code or None,
                "rule_id": str(winner.get("rule_id") or ""),
                "domain": winner_domain,
            }
        )
    return edges


def check_itinerary_compliance(
    conn: relate.Connection,
    itinerary_id: str,
    traveler_id: str,
    trip_payload: dict[str, Any] | None = None,
    trip_date: str | None = None,
) -> CheckItineraryComplianceOutput:
    """Evaluate dual-domain compliance, depth override, transit matrix, and 4 agg_scopes."""
    t0 = time.perf_counter()

    if trip_payload is not None:
        setup_trip_baggage(
            conn,
            itinerary=trip_payload["itinerary"],
            traveler=trip_payload["traveler"],
            bags=trip_payload["bags"],
            items=trip_payload["items"],
        )

    legs = run_query(conn, "get_itinerary_legs", {"itinerary_id": itinerary_id})
    bag_type_rows = run_query(
        conn, "get_traveler_bag_types", {"traveler_id": traveler_id}
    )
    bag_types = [str(r["bag_type"]) for r in bag_type_rows]
    exposures = _collect_exposures(conn, traveler_id)
    unresolved_rows = run_query(
        conn, "get_unresolved_units", {"traveler_id": traveler_id}
    )

    itinerary_airports = sorted(
        {str(leg["origin"]) for leg in legs} | {str(leg["destination"]) for leg in legs}
    )
    itinerary_airlines = sorted({str(leg["airline"]) for leg in legs})
    portals_for_trip = _build_official_portals(itinerary_airports, itinerary_airlines)

    unresolved_items: list[dict[str, Any]] = []
    for r in unresolved_rows:
        missing_fields = ["catalog_item_match", "reg_category"]
        if r["unit_value"] is None:
            missing_fields.append("unit_value")
        unresolved_items.append(
            {
                "packed_unit_id": r["packed_unit_id"],
                "bag_id": r["bag_id"],
                "placement": r["placement"],
                "unresolved_query": r["unresolved_query"],
                "qty": int(r["qty"]),
                "unit_value": r["unit_value"],
                "action": ACTION_VERIFY_OFFICIAL_PORTAL,
                "missing_facts": {
                    "missing_fields": missing_fields,
                    "airports": itinerary_airports,
                    "airlines": itinerary_airlines,
                    "reg_category": None,
                    "placement": r["placement"],
                    "unit_value": r["unit_value"],
                    "reason": (
                        f"Item query '{r['unresolved_query']}' is not mapped to any catalog "
                        "Item or RegCategory in the PackSafe graph."
                    ),
                },
                "official_portals": portals_for_trip,
            }
        )

    checkpoints = _build_trigger_checkpoints(legs)
    triggered_scopes = _build_triggered_scopes(legs, bag_types)
    decisions: list[ComplianceDecision] = []
    all_advisories: list[dict[str, Any]] = []
    matrix_counts = {
        "applicable": 0,
        "decided": 0,
        "needs_verification": 0,
        "conflict": 0,
        "not_applicable": 0,
    }

    # Check for unknown transit facts (unknown/missing transit_mode or recheck_baggage=None on a transit leg)
    for idx, leg in enumerate(legs):
        if idx >= len(legs) - 1:
            continue
        t_mode = leg.get("transit_mode")
        recheck_val = leg.get("recheck_baggage")
        recheck_unknown = bool(leg.get("recheck_unknown"))
        if t_mode is None or t_mode in ("unknown", "") or recheck_val is None or recheck_unknown:
            dest_ap = str(leg["destination"])
            leg_ord = int(leg["leg_order"])
            missing_fact_keys: list[str] = []
            if t_mode is None or t_mode in ("unknown", ""):
                missing_fact_keys.append("transit_mode")
            if recheck_val is None or recheck_unknown:
                missing_fact_keys.append("recheck_baggage")
            matrix_counts["needs_verification"] += 1
            decisions.append(
                {
                    "packed_unit_id": None,
                    "item_id": None,
                    "component_id": None,
                    "name": f"Transit fact at {dest_ap}",
                    "bag_id": None,
                    "placement": "checked",
                    "reg_category": "transit_fact",
                    "unit_value": None,
                    "leg_order": leg_ord,
                    "airport": dest_ap,
                    "airline": str(leg["airline"]),
                    "flight_no": str(leg.get("flight_no") or leg["airline"]),
                    "checkpoint_type": "transit_fact_missing",
                    "transit_mode": str(t_mode) if t_mode is not None else None,
                    "recheck_baggage": None if recheck_unknown else recheck_val,
                    "enforces_scope": "all",
                    "domain": "none",
                    "jurisdiction_code": None,
                    "depth": None,
                    "agg_scope": "per_leg_bag",
                    "action": ACTION_VERIFY_OFFICIAL_PORTAL,
                    "rule_id": None,
                    "source": None,
                    "override_mode": None,
                    "notes": (
                        f"Transit configuration at {dest_ap} (Leg {leg_ord}) is incomplete: "
                        f"missing {', '.join(missing_fact_keys)}. Confirm whether transit is airside/landside "
                        f"and whether checked baggage is rechecked (recheck_baggage=true/false)."
                    ),
                    "evidence": [],
                    "advisories": [],
                    "decisive_edges": [],
                    "missing_facts": {
                        "missing_fields": missing_fact_keys,
                        "airports": [dest_ap],
                        "airlines": [str(leg["airline"])],
                        "question": (
                            f"At {dest_ap}, do you clear customs/recheck checked baggage (recheck_baggage) "
                            f"and is transit airside or landside?"
                        ),
                    },
                    "official_portals": portals_for_trip,
                }
            )

    # Aggregation buckets keyed by (agg_scope, group_key_tuple, rule_id)
    agg_buckets: dict[tuple[str, tuple[Any, ...], str], dict[str, Any]] = {}

    # Execute unified end-to-end Cypher query (legs + transit recheck_baggage +
    # 3-hop Airport->Country->Bloc + Airline->RegBody + SUB_UNIT_OF subtraction + Evidence).
    av_by_key: dict[tuple[int, str, str, str, str, str], list[dict[str, Any]]] = {}
    geo_by_key: dict[tuple[int, str, str, str, str, str], list[dict[str, Any]]] = {}
    if checkpoints and exposures:
        graph_rows = run_query(
            conn,
            "evaluate_itinerary_compliance_graph",
            {
                "itinerary_id": itinerary_id,
                "traveler_id": traveler_id,
                "trip_date": str(trip_date)[:10] if trip_date is not None else None,
            },
        )
        for row in graph_rows:
            leg_ord = int(row["leg_order"])
            rc_code = str(row["reg_category"])
            pl = str(row["placement"])
            pu_id = str(row["packed_unit_id"])
            subj_id = str(row["subject_id"])
            if row.get("av_depth") is not None and row["enforces_scope"] in ("security_airside", "all"):
                av_row = {**row, "depth": int(row["av_depth"])}
                av_by_key.setdefault(
                    (leg_ord, str(row["airline"]), rc_code, pl, pu_id, subj_id), []
                ).append(av_row)
            if (
                row.get("av_next_depth") is not None
                and row.get("next_airline")
                and row["enforces_scope"] in ("security_airside", "all")
            ):
                av_next_row = {**row, "depth": int(row["av_next_depth"])}
                av_by_key.setdefault(
                    (leg_ord, str(row["next_airline"]), rc_code, pl, pu_id, subj_id), []
                ).append(av_next_row)
            if row.get("orig_depth") is not None and row["enforces_scope"] in ("security_airside", "all"):
                orig_row = {**row, "depth": int(row["orig_depth"])}
                geo_by_key.setdefault(
                    (leg_ord, str(row["origin"]), rc_code, pl, pu_id, subj_id), []
                ).append(orig_row)
            if row.get("dest_depth") is not None:
                dest_row = {**row, "depth": int(row["dest_depth"])}
                geo_by_key.setdefault(
                    (leg_ord, str(row["destination"]), rc_code, pl, pu_id, subj_id), []
                ).append(dest_row)

    for cp in checkpoints:
        cp_placement = cp["placement"]
        cp_scopes = cp["enforces_scopes"]
        cp_leg = int(cp["leg_order"])
        for exp in exposures:
            if exp["placement"] != cp_placement:
                continue
            subj_id = str(exp["component_id"] or exp["item_id"])
            av_rows = [
                r
                for r in av_by_key.get(
                    (cp_leg, cp["airline"], exp["reg_category"], cp_placement, exp["packed_unit_id"], subj_id),
                    (),
                )
                if r["enforces_scope"] in cp_scopes
            ]
            geo_rows = [
                r
                for r in geo_by_key.get(
                    (cp_leg, cp["airport"], exp["reg_category"], cp_placement, exp["packed_unit_id"], subj_id),
                    (),
                )
                if r["enforces_scope"] in cp_scopes
            ]

            av_win, av_adv, av_conflict = _pick_domain_winner(av_rows)
            geo_win, geo_adv, geo_conflict = _pick_domain_winner(geo_rows)
            cp_advisories = av_adv + geo_adv
            all_advisories.extend(cp_advisories)

            if not _is_category_applicable_to_scopes(exp["reg_category"], cp_scopes):
                matrix_counts["not_applicable"] += 1
                continue

            matrix_counts["applicable"] += 1
            scope_label = (
                "customs_landside"
                if "customs_landside" in cp_scopes
                else "security_airside"
            )

            conflicts = av_conflict + geo_conflict
            candidates = [w for w in (av_win, geo_win) if w is not None]
            if conflicts:
                matrix_counts["conflict"] += 1
                conflict_evidences = [
                    {
                        "rule_id": str(c.get("rule_id")),
                        "jurisdiction_code": c.get("jurisdiction_code"),
                        "action": str(c.get("action")),
                        "depth": int(c["depth"]) if c.get("depth") is not None else None,
                        "override_mode": c.get("override_mode"),
                        "evidence_id": c.get("evidence_id"),
                        "source_url": c.get("source_url"),
                        "quote": c.get("quote"),
                        "effective_date": c.get("effective_date"),
                        "provenance_tier": c.get("provenance_tier"),
                    }
                    for c in conflicts
                ]
                decisions.append(
                    {
                        "packed_unit_id": exp["packed_unit_id"],
                        "item_id": exp["item_id"],
                        "component_id": exp["component_id"],
                        "name": exp["name"],
                        "bag_id": exp["bag_id"],
                        "placement": cp_placement,
                        "reg_category": exp["reg_category"],
                        "unit_value": exp["unit_value"],
                        "leg_order": cp["leg_order"],
                        "airport": cp["airport"],
                        "airline": cp["airline"],
                        "flight_no": cp.get("flight_no"),
                        "checkpoint_type": cp.get("checkpoint_type"),
                        "transit_mode": cp.get("transit_mode"),
                        "recheck_baggage": cp.get("recheck_baggage"),
                        "enforces_scope": scope_label,
                        "domain": "conflict",
                        "jurisdiction_code": None,
                        "depth": None,
                        "agg_scope": "per_leg_bag",
                        "action": ACTION_VERIFY_OFFICIAL_PORTAL,
                        "rule_id": None,
                        "source": None,
                        "override_mode": None,
                        "notes": (
                            f"Conflicting authoritative rules at {cp['airport']} ({cp.get('checkpoint_type')}) "
                            f"cannot be auto-resolved by priority; manual verification required."
                        ),
                        "evidence": [],
                        "conflict_evidences": conflict_evidences,
                        "advisories": cp_advisories,
                        "decisive_edges": [],
                        "missing_facts": {
                            "missing_fields": ["rule_priority_confirmation"],
                            "airports": [cp["airport"]],
                            "airlines": [cp["airline"]],
                            "reg_category": exp["reg_category"],
                            "placement": cp_placement,
                            "unit_value": exp["unit_value"],
                            "reason": "Equal-priority rules specify conflicting actions at this checkpoint.",
                        },
                        "official_portals": portals_for_trip,
                    }
                )
                if not candidates:
                    continue
            if not candidates:
                matrix_counts["needs_verification"] += 1
                missing_fields = ["primary_excerpt_rule_tier"]
                if exp["unit_value"] is None:
                    missing_fields.append("unit_value")
                template_leads = [
                    a for a in cp_advisories if a.get("advisory_kind") == "template_lead"
                ]
                lead_hint = (
                    f" ({len(template_leads)} baseline template lead(s) available as verification hint)"
                    if template_leads
                    else ""
                )
                decisions.append(
                    {
                        "packed_unit_id": exp["packed_unit_id"],
                        "item_id": exp["item_id"],
                        "component_id": exp["component_id"],
                        "name": exp["name"],
                        "bag_id": exp["bag_id"],
                        "placement": cp_placement,
                        "reg_category": exp["reg_category"],
                        "unit_value": exp["unit_value"],
                        "leg_order": cp["leg_order"],
                        "airport": cp["airport"],
                        "airline": cp["airline"],
                        "flight_no": cp.get("flight_no"),
                        "checkpoint_type": cp.get("checkpoint_type"),
                        "transit_mode": cp.get("transit_mode"),
                        "recheck_baggage": cp.get("recheck_baggage"),
                        "enforces_scope": scope_label,
                        "domain": "none",
                        "jurisdiction_code": None,
                        "depth": None,
                        "agg_scope": "per_leg_bag",
                        "action": ACTION_VERIFY_OFFICIAL_PORTAL,
                        "rule_id": None,
                        "source": None,
                        "override_mode": None,
                        "notes": (
                            f"No primary-source rule covers {exp['reg_category']} in {cp_placement} at "
                            f"Leg {cp['leg_order']} {cp['airport']} ({cp.get('checkpoint_type')}, {scope_label}){lead_hint}."
                        ),
                        "evidence": [],
                        "advisories": cp_advisories,
                        "decisive_edges": [],
                        "missing_facts": {
                            "missing_fields": missing_fields,
                            "leg_order": cp["leg_order"],
                            "checkpoint_type": cp.get("checkpoint_type"),
                            "scope": scope_label,
                            "airports": [cp["airport"]],
                            "airlines": [cp["airline"]],
                            "reg_category": exp["reg_category"],
                            "placement": cp_placement,
                            "unit_value": exp["unit_value"],
                            "reason": (
                                f"Missing authoritative primary_excerpt RuleTier at Leg {cp['leg_order']} "
                                f"{cp['airport']} ({cp['airline']}, {cp.get('checkpoint_type')}, scope={scope_label}) "
                                f"for category={exp['reg_category']}, placement={cp_placement}."
                            ),
                        },
                        "official_portals": portals_for_trip,
                    }
                )
                continue

            matrix_counts["decided"] += 1

            # Strictest intersection across the two independent domains
            winner = max(
                candidates,
                key=lambda r: ACTION_SEVERITY.get(str(r["action"]), 0),
            )
            winner_domain = "aviation" if winner is av_win else "geography"
            evidence_list = (
                [
                    {
                        "evidence_id": winner["evidence_id"],
                        "source_url": winner["source_url"],
                        "quote": winner["quote"],
                        "effective_date": winner.get("effective_date"),
                        "provenance_tier": winner.get("provenance_tier"),
                    }
                ]
                if winner.get("evidence_id")
                else []
            )

            dec_idx = len(decisions)
            action_str = str(winner["action"])
            decisive_edges = (
                _build_decisive_edges(cp, winner, winner_domain)
                if action_str != ACTION_ALLOW
                else []
            )
            decisions.append(
                {
                    "packed_unit_id": exp["packed_unit_id"],
                    "item_id": exp["item_id"],
                    "component_id": exp["component_id"],
                    "name": exp["name"],
                    "bag_id": exp["bag_id"],
                    "placement": cp_placement,
                    "reg_category": exp["reg_category"],
                    "unit_value": exp["unit_value"],
                    "leg_order": cp["leg_order"],
                    "airport": cp["airport"],
                    "airline": cp["airline"],
                    "flight_no": cp.get("flight_no"),
                    "checkpoint_type": cp.get("checkpoint_type"),
                    "transit_mode": cp.get("transit_mode"),
                    "recheck_baggage": cp.get("recheck_baggage"),
                    "enforces_scope": str(winner["enforces_scope"]),
                    "domain": winner_domain,
                    "jurisdiction_code": (
                        str(winner["jurisdiction_code"])
                        if winner.get("jurisdiction_code")
                        else None
                    ),
                    "depth": (
                        int(winner["depth"])
                        if winner.get("depth") is not None
                        else None
                    ),
                    "agg_scope": str(winner["agg_scope"]),
                    "action": action_str,
                    "rule_id": str(winner["rule_id"]),
                    "source": str(winner["source"]),
                    "override_mode": winner.get("override_mode"),
                    "notes": winner.get("notes"),
                    "evidence": evidence_list,
                    "advisories": cp_advisories,
                    "decisive_edges": decisive_edges,
                    "_cp": cp,
                    "_winner": winner,
                }
            )

            # Register into aggregation buckets if max_agg_val or max_qty_per_person is set
            for dom_win in candidates:
                max_agg_val = dom_win.get("max_agg_val")
                max_qty = dom_win.get("max_qty_per_person")
                if max_agg_val is None and max_qty is None:
                    continue

                agg_scope = str(dom_win["agg_scope"])
                if agg_scope == "per_leg_bag":
                    gkey = (cp["leg_order"], exp["bag_id"], exp["reg_category"], cp_placement)
                elif agg_scope == "per_leg_person":
                    gkey = (cp["leg_order"], traveler_id, exp["reg_category"], cp_placement)
                elif agg_scope == "per_customs_entry":
                    entry_ap = cp["customs_entry_airport"] or cp["airport"]
                    gkey = (entry_ap, traveler_id, exp["reg_category"], cp_placement)
                else:  # per_trip
                    gkey = (itinerary_id, traveler_id, exp["reg_category"], cp_placement)

                rule_id_str = str(dom_win["rule_id"])
                bkey = (agg_scope, gkey, rule_id_str)
                if bkey not in agg_buckets:
                    agg_buckets[bkey] = {
                        "agg_scope": agg_scope,
                        "group_key": gkey,
                        "reg_category": exp["reg_category"],
                        "placement": cp_placement,
                        "rule_id": rule_id_str,
                        "source": dom_win["source"],
                        "max_agg_val": max_agg_val,
                        "max_qty_per_person": max_qty,
                        "seen_units": set(),
                        "decision_indices": [],
                        "total_qty": 0,
                        "total_val": 0.0,
                    }

                bucket = agg_buckets[bkey]
                bucket["decision_indices"].append(dec_idx)
                # Deduplicate by (packed_unit_id, component_id) within a single bucket
                unit_sig = (exp["packed_unit_id"], exp["component_id"])
                if unit_sig not in bucket["seen_units"]:
                    bucket["seen_units"].add(unit_sig)
                    bucket["total_qty"] += exp["qty"]
                    if exp["unit_value"] is not None:
                        bucket["total_val"] += exp["qty"] * float(exp["unit_value"])

    # Edge case: 0-leg itinerary fallback
    if not checkpoints:
        for exp in exposures:
            decisions.append(
                {
                    "packed_unit_id": exp["packed_unit_id"],
                    "item_id": exp["item_id"],
                    "component_id": exp["component_id"],
                    "name": exp["name"],
                    "bag_id": exp["bag_id"],
                    "placement": exp["placement"],
                    "reg_category": exp["reg_category"],
                    "unit_value": exp["unit_value"],
                    "leg_order": None,
                    "airport": None,
                    "airline": None,
                    "flight_no": None,
                    "checkpoint_type": None,
                    "transit_mode": None,
                    "recheck_baggage": None,
                    "enforces_scope": "all",
                    "domain": "none",
                    "jurisdiction_code": None,
                    "depth": None,
                    "agg_scope": "per_leg_bag",
                    "action": ACTION_VERIFY_OFFICIAL_PORTAL,
                    "rule_id": None,
                    "source": None,
                    "override_mode": None,
                    "notes": "Itinerary has no flight legs; official verification required.",
                    "evidence": [],
                    "advisories": [],
                    "decisive_edges": [],
                    "missing_facts": {
                        "missing_fields": ["flight_legs"],
                        "airports": itinerary_airports,
                        "airlines": itinerary_airlines,
                        "reg_category": exp["reg_category"],
                        "placement": exp["placement"],
                        "unit_value": exp["unit_value"],
                        "reason": "No flight legs configured in itinerary.",
                    },
                    "official_portals": portals_for_trip,
                }
            )

    aggregation_violations: list[dict[str, Any]] = []
    for bucket in agg_buckets.values():
        max_qty = bucket["max_qty_per_person"]
        max_val = bucket["max_agg_val"]
        qty_exceeded = max_qty is not None and bucket["total_qty"] > int(max_qty)
        val_exceeded = max_val is not None and bucket["total_val"] > float(max_val)
        if qty_exceeded or val_exceeded:
            parts: list[str] = []
            if val_exceeded:
                parts.append(
                    f"Aggregate {bucket['reg_category']} value {bucket['total_val']:g} "
                    f"exceeds {bucket['agg_scope']} limit {max_val}."
                )
            if qty_exceeded:
                parts.append(
                    f"Aggregate {bucket['reg_category']} quantity {bucket['total_qty']} "
                    f"exceeds {bucket['agg_scope']} limit {max_qty}."
                )
            violation_note = " ".join(parts)

            for idx in bucket["decision_indices"]:
                dec = decisions[idx]
                if ACTION_SEVERITY[ACTION_BAN] > ACTION_SEVERITY.get(str(dec["action"]), 0):
                    dec["action"] = ACTION_BAN
                    if not dec.get("decisive_edges") and dec.get("_cp") and dec.get("_winner"):
                        dec["decisive_edges"] = _build_decisive_edges(
                            dec["_cp"], dec["_winner"], str(dec["domain"])
                        )
                existing_note = dec.get("notes")
                dec["notes"] = (
                    f"{existing_note} {violation_note}".strip()
                    if existing_note
                    else violation_note
                )

            aggregation_violations.append(
                {
                    "agg_scope": bucket["agg_scope"],
                    "group_key": list(bucket["group_key"]),
                    "reg_category": bucket["reg_category"],
                    "placement": bucket["placement"],
                    "rule_id": bucket["rule_id"],
                    "source": bucket["source"],
                    "total_qty": bucket["total_qty"],
                    "max_qty_per_person": max_qty,
                    "total_val": bucket["total_val"],
                    "max_agg_val": max_val,
                    "action": ACTION_BAN,
                    "notes": violation_note,
                }
            )

    # Graph-level cross-item / cross-bag constraint checks (INCOMPATIBLE_WITH & REQUIRES)
    incompat_rows = run_query(
        conn, "check_bag_incompatibilities", {"traveler_id": traveler_id}
    )
    bag_constraint_violations: list[dict[str, Any]] = []
    for row in incompat_rows:
        bag_constraint_violations.append(
            {
                "bag_id": row["bag_id"],
                "bag_type": row["bag_type"],
                "unit_1_id": row["unit_1_id"],
                "item_1_id": row["item_1_id"],
                "item_1_name": row["item_1_name"],
                "unit_2_id": row["unit_2_id"],
                "item_2_id": row["item_2_id"],
                "item_2_name": row["item_2_name"],
                "incompatible_reg_category": row["incompatible_reg_category"],
                "action": ACTION_BAN,
                "reason": row["reason"],
            }
        )

    requires_rows = run_query(
        conn, "check_requires_dependencies", {"traveler_id": traveler_id}
    )
    requires_violations: list[dict[str, Any]] = []
    for row in requires_rows:
        requires_violations.append(
            {
                "bag_id": row["bag_id"],
                "packed_unit_id": row["packed_unit_id"],
                "item_id": row["item_id"],
                "item_name": row["item_name"],
                "required_id": row["required_id"],
                "required_name": row["required_name"],
                "action": "inoperable_dependency",
                "reason": row["reason"],
            }
        )

    top_decisive_edges: list[dict[str, Any]] = []
    seen_edge_keys: set[tuple[str, str]] = set()
    for dec in decisions:
        dec.pop("_cp", None)
        dec.pop("_winner", None)
        for edge in dec.get("decisive_edges") or []:
            ek = (str(edge.get("edge_type", "")), str(edge.get("label", "")))
            if ek not in seen_edge_keys:
                seen_edge_keys.add(ek)
                top_decisive_edges.append(edge)
    for bcv in bag_constraint_violations:
        lbl = f"({bcv['item_1_name']}) -[:INCOMPATIBLE_WITH]-> ({bcv['incompatible_reg_category']} in {bcv['bag_type']})"
        ek = ("INCOMPATIBLE_WITH", lbl)
        if ek not in seen_edge_keys:
            seen_edge_keys.add(ek)
            top_decisive_edges.append({"edge_type": "INCOMPATIBLE_WITH", "label": lbl})
    for rv in requires_violations:
        lbl = f"({rv['item_name']}) -[:REQUIRES]-> ({rv['required_name']}) [MISSING]"
        ek = ("REQUIRES", lbl)
        if ek not in seen_edge_keys:
            seen_edge_keys.add(ek)
            top_decisive_edges.append({"edge_type": "REQUIRES", "label": lbl})

    all_actions = [d["action"] for d in decisions]
    all_actions.extend(v["action"] for v in aggregation_violations)
    all_actions.extend(v["action"] for v in bag_constraint_violations)
    all_actions.extend(u["action"] for u in unresolved_items)
    overall_action = _max_action(all_actions)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "itinerary_id": itinerary_id,
        "traveler_id": traveler_id,
        "overall_action": overall_action,
        "decisions": decisions,
        "decisive_edges": top_decisive_edges,
        "triggered_scopes": triggered_scopes,
        "aggregation_violations": aggregation_violations,
        "bag_constraint_violations": bag_constraint_violations,
        "requires_violations": requires_violations,
        "advisories": all_advisories,
        "checkpoint_matrix": matrix_counts,
        "unresolved_items": unresolved_items,
        "elapsed_ms": elapsed_ms,
    }


# ---------------------------------------------------------------------------
# Tool 4: apply_split_pack
# ---------------------------------------------------------------------------


def apply_split_pack(
    conn: relate.Connection,
    mode: str,
    packed_unit_id: str,
    target_bag_id: str,
    component_id: str | None = None,
    split_qty: int | None = None,
) -> ApplySplitPackOutput:
    """Split a removable component or move a whole PackedUnit across traveler bags."""
    if mode == "split" and split_qty is None:
        split_qty = 1
    validate_split_pack_request(mode, packed_unit_id, target_bag_id, component_id, split_qty)

    ctx_rows = run_query(
        conn,
        "check_split_pack_context",
        {"packed_unit_id": packed_unit_id, "target_bag_id": target_bag_id},
    )
    if not ctx_rows:
        return {
            "status": "error",
            "mode": mode,  # type: ignore[typeddict-item]
            "packed_unit_id": packed_unit_id,
            "target_bag_id": target_bag_id,
            "error": "packed_unit_id or target_bag_id not found for the same traveler.",
        }

    ctx = ctx_rows[0]
    traveler_id = str(ctx["traveler_id"])
    source_bag_id = str(ctx["source_bag_id"])
    unit_qty = int(ctx["unit_qty"])

    itin_rows = run_query(conn, "get_traveler_itinerary_id", {"traveler_id": traveler_id})
    itinerary_id = str(itin_rows[0]["itinerary_id"]) if itin_rows else None
    before_rep = (
        check_itinerary_compliance(conn, itinerary_id, traveler_id)
        if itinerary_id is not None
        else None
    )

    def _build_delta(after_rep: dict[str, Any] | None) -> dict[str, Any] | None:
        if before_rep is None or after_rep is None or itinerary_id is None:
            return None
        return {
            "itinerary_id": itinerary_id,
            "before_overall_action": before_rep["overall_action"],
            "after_overall_action": after_rep["overall_action"],
            "improved": (
                ACTION_SEVERITY.get(after_rep["overall_action"], 0)
                < ACTION_SEVERITY.get(before_rep["overall_action"], 0)
            ),
            "before_decisions_count": len(before_rep["decisions"]),
            "after_decisions_count": len(after_rep["decisions"]),
            "before_aggregation_violations": len(before_rep["aggregation_violations"]),
            "after_aggregation_violations": len(after_rep["aggregation_violations"]),
        }

    if mode == "move":
        prev_autocommit = bool(getattr(conn, "autocommit", True))
        if prev_autocommit:
            conn.autocommit = False
        try:
            run_query(
                conn,
                "execute_move_packed_unit",
                {"packed_unit_id": packed_unit_id, "target_bag_id": target_bag_id},
            )
            conn.commit()
        except Exception:
            if prev_autocommit:
                conn.rollback()
            raise
        finally:
            if prev_autocommit:
                conn.autocommit = True

        after_rep = (
            check_itinerary_compliance(conn, itinerary_id, traveler_id)
            if itinerary_id is not None
            else None
        )
        return {
            "status": "ok",
            "mode": "move",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "compliance_delta": _build_delta(after_rep),
        }

    # mode == "split"
    # Guard against SUB_UNIT_OF cycles or splitting an already-detached child unit.
    cyc_rows = run_query(conn, "check_sub_unit_cycle", {"packed_unit_id": packed_unit_id})
    if cyc_rows and cyc_rows[0].get("ancestor_ids"):
        return {
            "status": "error",
            "mode": "split",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "component_id": component_id,
            "error": (
                f"Cannot split '{packed_unit_id}': it is already a detached SUB_UNIT_OF child "
                f"(ancestors={cyc_rows[0]['ancestor_ids']}); splitting would risk a SUB_UNIT_OF hierarchy violation."
            ),
        }

    if unit_qty != 1:
        return {
            "status": "error",
            "mode": "split",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "component_id": component_id,
            "error": f"split mode requires PackedUnit qty = 1; found qty={unit_qty}.",
        }

    assert component_id is not None and split_qty is not None
    comp_rows = run_query(
        conn,
        "get_component_for_split",
        {"packed_unit_id": packed_unit_id, "component_id": component_id},
    )
    if not comp_rows:
        return {
            "status": "error",
            "mode": "split",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "component_id": component_id,
            "error": f"Component '{component_id}' not found on packed_unit '{packed_unit_id}'.",
        }

    comp = comp_rows[0]
    if not comp.get("removable"):
        return {
            "status": "error",
            "mode": "split",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "component_id": component_id,
            "error": f"Component '{component_id}' is not removable; use mode='move' instead.",
        }

    remaining_qty = int(comp["remaining_qty"])
    if split_qty < 1 or split_qty > remaining_qty:
        return {
            "status": "error",
            "mode": "split",
            "packed_unit_id": packed_unit_id,
            "source_bag_id": source_bag_id,
            "target_bag_id": target_bag_id,
            "component_id": component_id,
            "error": f"split_qty ({split_qty}) must be between 1 and remaining_qty ({remaining_qty}).",
        }

    child_id = _new_id(f"{packed_unit_id}_sub")
    prev_autocommit = bool(getattr(conn, "autocommit", True))
    if prev_autocommit:
        conn.autocommit = False
    try:
        run_query(
            conn,
            "execute_split_component",
            {
                "packed_unit_id": packed_unit_id,
                "component_id": component_id,
                "target_bag_id": target_bag_id,
                "child_id": child_id,
                "split_qty": split_qty,
                "unit_value": comp.get("unit_value"),
            },
        )
        conn.commit()
    except Exception:
        if prev_autocommit:
            conn.rollback()
        raise
    finally:
        if prev_autocommit:
            conn.autocommit = True

    after_rep = (
        check_itinerary_compliance(conn, itinerary_id, traveler_id)
        if itinerary_id is not None
        else None
    )
    return {
        "status": "ok",
        "mode": "split",
        "packed_unit_id": packed_unit_id,
        "source_bag_id": source_bag_id,
        "target_bag_id": target_bag_id,
        "child_packed_unit_id": child_id,
        "component_id": component_id,
        "split_qty": split_qty,
        "remaining_qty": remaining_qty - split_qty,
        "compliance_delta": _build_delta(after_rep),
    }


# ---------------------------------------------------------------------------
# Tool 5: register_rule_with_evidence
# ---------------------------------------------------------------------------


def register_rule_with_evidence(
    conn: relate.Connection,
    evidence: dict[str, Any],
    verify: bool = False,
    rule_spec: dict[str, Any] | None = None,
    item_spec: dict[str, Any] | None = None,
    batch_id: str | None = None,
    dry_run: bool = False,
    *,
    allow_verified_promotion: bool = True,
) -> RegisterRuleWithEvidenceOutput:
    """Register a learned RuleTier and/or Item backed by an Evidence node (supports batch_id & dry_run)."""
    validate_evidence(evidence)
    if rule_spec is None and item_spec is None:
        raise ValueError("At least one of rule_spec or item_spec must be provided.")

    promotion_blocked = bool(verify) and not allow_verified_promotion
    effective_verify = bool(verify) and bool(allow_verified_promotion)

    evidence_id = _new_id("ev")
    effective_batch_id = batch_id or _new_id("batch")
    now_utc = datetime.now(timezone.utc)
    learned_at = now_utc.isoformat()
    effective_date = str(evidence.get("effective_date") or now_utc.strftime("%Y-%m-%d"))
    override_mode = OVERRIDE_MODE_EXCEPTION if effective_verify else OVERRIDE_MODE_BASELINE
    if not allow_verified_promotion:
        provenance_tier = "candidate_submission"
    elif evidence.get("provenance_tier"):
        provenance_tier = str(evidence["provenance_tier"])
    else:
        provenance_tier = "primary_excerpt" if effective_verify else "candidate_submission"
    created_rule_id: str | None = None
    created_item_id: str | None = None

    prev_autocommit = bool(getattr(conn, "autocommit", True))
    if prev_autocommit:
        conn.autocommit = False
    try:
        run_query(
            conn,
            "create_learning_batch",
            {"batch_id": effective_batch_id, "created_at": learned_at, "note": str(evidence.get("quote", ""))[:120]},
        )
        run_query(
            conn,
            "create_evidence",
            {
                "evidence_id": evidence_id,
                "source_url": str(evidence["source_url"]),
                "quote": str(evidence["quote"]),
                "effective_date": effective_date,
                "provenance_tier": provenance_tier,
                "learned_at": learned_at,
            },
        )
        conn.execute(
            "MATCH (ev:Evidence {id: $ev_id}), (lb:LearningBatch {id: $bid}) MERGE (ev)-[:IN_BATCH]->(lb)",
            {"ev_id": evidence_id, "bid": effective_batch_id},
        )

        if rule_spec is not None:
            placement = str(rule_spec["placement"])
            agg_scope = str(rule_spec["agg_scope"])
            enforces_scope = str(rule_spec["enforces_scope"])
            action = str(rule_spec["action"])
            validate_placement(placement)
            validate_agg_scope(agg_scope)
            validate_enforces_scope(enforces_scope)
            validate_rule_action(action)

            created_rule_id = str(rule_spec.get("id") or _new_id("rule_learned"))
            rule_rows = run_query(
                conn,
                "create_learned_rule",
                {
                    "jurisdiction_code": str(rule_spec["jurisdiction_code"]),
                    "reg_category": str(rule_spec["reg_category"]),
                    "evidence_id": evidence_id,
                    "rule_id": created_rule_id,
                    "placement": placement,
                    "agg_scope": agg_scope,
                    "min_val": rule_spec.get("min_val"),
                    "max_val": rule_spec.get("max_val"),
                    "is_catch_all": bool(rule_spec.get("is_catch_all", False)),
                    "action": action,
                    "max_qty_per_person": rule_spec.get("max_qty_per_person"),
                    "max_agg_val": rule_spec.get("max_agg_val"),
                    "source": AGENT_LEARNED_SOURCE,
                    "verified": effective_verify,
                    "override_mode": override_mode,
                    "notes": rule_spec.get("notes"),
                    "enforces_scope": enforces_scope,
                },
            )
            if not rule_rows:
                raise ValueError(
                    f"Jurisdiction '{rule_spec['jurisdiction_code']}' or RegCategory "
                    f"'{rule_spec['reg_category']}' not found."
                )
            conn.execute(
                "MATCH (r:RuleTier {id: $rid}), (lb:LearningBatch {id: $bid}) MERGE (r)-[:IN_BATCH]->(lb)",
                {"rid": created_rule_id, "bid": effective_batch_id},
            )

        if item_spec is not None:
            created_item_id = str(item_spec.get("id") or _new_id("item_learned"))
            item_rows = run_query(
                conn,
                "create_learned_item",
                {
                    "reg_category": str(item_spec["reg_category"]),
                    "evidence_id": evidence_id,
                    "item_id": created_item_id,
                    "name": str(item_spec["name"]),
                    "category": str(item_spec.get("category", "learned")),
                    "description": str(item_spec.get("description", item_spec["name"])),
                    "aliases": list(item_spec.get("aliases", [])),
                    "source": AGENT_LEARNED_SOURCE,
                    "verified": effective_verify,
                },
            )
            if not item_rows:
                raise ValueError(
                    f"RegCategory '{item_spec['reg_category']}' not found for item_spec."
                )
            conn.execute(
                "MATCH (i:Item {id: $iid}), (lb:LearningBatch {id: $bid}) MERGE (i)-[:IN_BATCH]->(lb)",
                {"iid": created_item_id, "bid": effective_batch_id},
            )

        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    except Exception:
        if prev_autocommit:
            conn.rollback()
        raise
    finally:
        if prev_autocommit:
            conn.autocommit = True
    return {
        "status": "dry_run" if dry_run else ("candidate_recorded_pending_review" if not effective_verify else "ok"),
        "batch_id": effective_batch_id,
        "dry_run": dry_run,
        "evidence_id": evidence_id,
        "verified": effective_verify,
        "override_mode": override_mode,
        "provenance_tier": provenance_tier,
        "promotion_blocked": promotion_blocked,
        "created_rule_id": created_rule_id,
        "created_item_id": created_item_id,
    }


def rollback_learning_batch(conn: relate.Connection, batch_id: str) -> dict[str, Any]:
    """Delete all nodes (RuleTier, Evidence, Item) associated with a LearningBatch."""
    count_rows = list(
        conn.execute(
            "MATCH (n)-[:IN_BATCH]->(lb:LearningBatch {id: $batch_id}) RETURN count(n) AS cnt",
            {"batch_id": batch_id},
        )
    )
    deleted_nodes = int(count_rows[0]["cnt"]) if count_rows else 0
    run_query(conn, "rollback_learning_batch", {"batch_id": batch_id})
    conn.commit()
    return {"status": "rolled_back", "batch_id": batch_id, "deleted_nodes": deleted_nodes}


# ---------------------------------------------------------------------------
# Tool 6: Minimal Packing Fix Solver (Relate Transaction Rollback Search)
# ---------------------------------------------------------------------------


def _apply_candidate_step(conn: relate.Connection, step: dict[str, Any]) -> None:
    mode = step["mode"]
    if mode == "move":
        run_query(
            conn,
            "execute_move_packed_unit",
            {"packed_unit_id": step["packed_unit_id"], "target_bag_id": step["target_bag_id"]},
        )
    elif mode == "split":
        run_query(
            conn,
            "execute_split_component",
            {
                "packed_unit_id": step["packed_unit_id"],
                "component_id": step["component_id"],
                "target_bag_id": step["target_bag_id"],
                "child_id": _new_id("fix_sub"),
                "split_qty": int(step.get("split_qty", 1)),
                "unit_value": step.get("unit_value"),
            },
        )
    elif mode == "drop":
        run_query(
            conn,
            "execute_drop_packed_unit",
            {"packed_unit_id": step["packed_unit_id"]},
        )


def solve_minimal_packing_fix(
    conn: relate.Connection,
    itinerary_id: str,
    traveler_id: str,
    *,
    max_depth: int = 2,
    allow_drop: bool = True,
    apply: bool = False,
    trip_date: str | None = None,
) -> dict[str, Any]:
    """Enumerate split/move/drop sequences inside Relate transactions (BEGIN..ROLLBACK)
    to find the minimum-step all-green (allow) packing plan."""
    t0 = time.perf_counter()
    before_rep = check_itinerary_compliance(conn, itinerary_id, traveler_id, trip_date=trip_date)
    before_action = before_rep["overall_action"]
    if before_action == ACTION_ALLOW:
        return {
            "found": True,
            "already_compliant": True,
            "before_overall_action": before_action,
            "after_overall_action": before_action,
            "steps": [],
            "verified_via_rollback": True,
            "candidates_tested": 0,
            "applied": False,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    bags = list(
        conn.execute(
            "MATCH (t:Traveler {id: $tid})-[:OWNS]->(b:TravelerBag) "
            "RETURN b.id AS bag_id, b.bag_type AS bag_type ORDER BY b.bag_type",
            {"tid": traveler_id},
        )
    )
    units = run_query(conn, "get_traveler_packed_units", {"traveler_id": traveler_id})
    attached = run_query(conn, "get_attached_component_exposures", {"traveler_id": traveler_id})

    # Identify problematic packed_unit_ids from current compliance decisions + bag constraints
    non_allow_units = {
        str(d.get("packed_unit_id"))
        for d in before_rep.get("decisions", [])
        if d.get("action") != ACTION_ALLOW and d.get("packed_unit_id")
    }
    for bcv in before_rep.get("bag_constraint_violations", []):
        if bcv.get("unit_1_id"):
            non_allow_units.add(str(bcv["unit_1_id"]))
        if bcv.get("unit_2_id"):
            non_allow_units.add(str(bcv["unit_2_id"]))

    # Generate atomic candidate actions (split & move first, drop last)
    unit_qty_by_id = {str(u["packed_unit_id"]): int(u["qty"]) for u in units}
    atomic_actions: list[dict[str, Any]] = []
    # 1. Split removable components (requires PackedUnit qty == 1)
    seen_splits: set[tuple[str, str, str]] = set()
    for comp in attached:
        pu_id = str(comp["packed_unit_id"])
        if unit_qty_by_id.get(pu_id, 0) != 1:
            continue
        cid = str(comp["component_id"])
        src_bag_id = str(comp["bag_id"])
        for b in bags:
            dst_bag_id = str(b["bag_id"])
            if dst_bag_id == src_bag_id:
                continue
            key = (pu_id, cid, dst_bag_id)
            if key in seen_splits:
                continue
            seen_splits.add(key)
            atomic_actions.append(
                {
                    "mode": "split",
                    "packed_unit_id": pu_id,
                    "component_id": cid,
                    "component_name": comp.get("component_name"),
                    "item_name": comp.get("item_name"),
                    "split_qty": 1,
                    "unit_value": comp.get("unit_value"),
                    "source_bag_id": src_bag_id,
                    "source_bag_type": comp.get("placement"),
                    "target_bag_id": dst_bag_id,
                    "target_bag_type": b["bag_type"],
                    "cost": 1 if pu_id in non_allow_units else 2,
                }
            )

    # 2. Move whole PackedUnit between bags
    for u in units:
        pu_id = str(u["packed_unit_id"])
        src_bag_id = str(u["bag_id"])
        for b in bags:
            dst_bag_id = str(b["bag_id"])
            if dst_bag_id == src_bag_id:
                continue
            atomic_actions.append(
                {
                    "mode": "move",
                    "packed_unit_id": pu_id,
                    "item_name": u.get("target_name") or pu_id,
                    "source_bag_id": src_bag_id,
                    "source_bag_type": u.get("bag_type"),
                    "target_bag_id": dst_bag_id,
                    "target_bag_type": b["bag_type"],
                    "cost": 1 if pu_id in non_allow_units else 2,
                }
            )

    # 3. Drop problematic unit (last resort)
    if allow_drop:
        for u in units:
            pu_id = str(u["packed_unit_id"])
            if non_allow_units and pu_id not in non_allow_units:
                continue
            atomic_actions.append(
                {
                    "mode": "drop",
                    "packed_unit_id": pu_id,
                    "item_name": u.get("target_name") or pu_id,
                    "source_bag_id": str(u["bag_id"]),
                    "source_bag_type": u.get("bag_type"),
                    "target_bag_id": None,
                    "target_bag_type": "dropped",
                    "cost": 5,
                }
            )

    # Sort so problematic-unit split/move come first, drops last
    atomic_actions.sort(key=lambda a: (a["cost"], 0 if a["mode"] == "split" else (1 if a["mode"] == "move" else 2)))

    # BFS over action sequences up to max_depth, testing each inside a Relate transaction + rollback
    candidates_tested = 0
    best_plan: list[dict[str, Any]] | None = None
    best_rep: dict[str, Any] = before_rep
    best_after_action = before_action
    best_severity = ACTION_SEVERITY.get(before_action, 99)

    def _test_sequence(seq: list[dict[str, Any]]) -> dict[str, Any]:
        nonlocal candidates_tested
        candidates_tested += 1
        prev_ac = bool(getattr(conn, "autocommit", True))
        if prev_ac:
            conn.autocommit = False
        try:
            for step in seq:
                _apply_candidate_step(conn, step)
            rep = check_itinerary_compliance(conn, itinerary_id, traveler_id, trip_date=trip_date)
            return rep
        finally:
            conn.rollback()
            if prev_ac:
                conn.autocommit = True

    # Separate non-drop (split/move) from drop (last resort) so Depth 1 & Depth 2
    # non-destructive fixes are always preferred over dropping an item.
    non_drop_actions = [a for a in atomic_actions if a["mode"] != "drop"]
    drop_actions = [a for a in atomic_actions if a["mode"] == "drop"]

    # Depth 1 (non-drop)
    for a1 in non_drop_actions:
        rep = _test_sequence([a1])
        act = rep["overall_action"]
        req_viols = len(rep.get("requires_violations", []))
        sev = ACTION_SEVERITY.get(act, 99) + (10 * req_viols)
        if act == ACTION_ALLOW and req_viols == 0:
            best_plan = [a1]
            best_rep = rep
            best_after_action = act
            best_severity = sev
            break
        if sev < best_severity:
            best_severity = sev
            best_after_action = act
            best_plan = [a1]
            best_rep = rep

    # Depth 2 (non-drop, only if no depth-1 ALLOW found)
    if (best_after_action != ACTION_ALLOW or best_severity > ACTION_SEVERITY[ACTION_ALLOW]) and max_depth >= 2:
        non_drop_d2 = non_drop_actions[:18]
        found_d2 = False
        for a1 in non_drop_d2:
            for a2 in non_drop_d2:
                if a1["packed_unit_id"] == a2["packed_unit_id"] and a1["mode"] == a2["mode"] == "move":
                    continue
                rep = _test_sequence([a1, a2])
                act = rep["overall_action"]
                req_viols = len(rep.get("requires_violations", []))
                sev = ACTION_SEVERITY.get(act, 99) + (10 * req_viols)
                if act == ACTION_ALLOW and req_viols == 0:
                    best_plan = [a1, a2]
                    best_rep = rep
                    best_after_action = act
                    best_severity = sev
                    found_d2 = True
                    break
                if sev < best_severity:
                    best_severity = sev
                    best_after_action = act
                    best_plan = [a1, a2]
                    best_rep = rep
            if found_d2:
                break

    # Last resort: drop (Depth 1 drop, then Depth 2 non-drop + drop) only if non-drop failed to reach ALLOW
    if (best_after_action != ACTION_ALLOW or best_severity > ACTION_SEVERITY[ACTION_ALLOW]) and drop_actions:
        found_drop = False
        for d1 in drop_actions:
            rep = _test_sequence([d1])
            act = rep["overall_action"]
            req_viols = len(rep.get("requires_violations", []))
            sev = ACTION_SEVERITY.get(act, 99) + (10 * req_viols)
            if act == ACTION_ALLOW and req_viols == 0:
                best_plan = [d1]
                best_rep = rep
                best_after_action = act
                best_severity = sev
                found_drop = True
                break
            if sev < best_severity:
                best_severity = sev
                best_after_action = act
                best_plan = [d1]
                best_rep = rep

        if not found_drop and max_depth >= 2:
            for a1 in non_drop_actions[:12]:
                for d2 in drop_actions:
                    if a1["packed_unit_id"] == d2["packed_unit_id"]:
                        continue
                    rep = _test_sequence([a1, d2])
                    act = rep["overall_action"]
                    req_viols = len(rep.get("requires_violations", []))
                    sev = ACTION_SEVERITY.get(act, 99) + (10 * req_viols)
                    if act == ACTION_ALLOW and req_viols == 0:
                        best_plan = [a1, d2]
                        best_rep = rep
                        best_after_action = act
                        best_severity = sev
                        found_drop = True
                        break
                    if sev < best_severity:
                        best_severity = sev
                        best_after_action = act
                        best_plan = [a1, d2]
                        best_rep = rep
                if found_drop:
                    break

    applied = False
    if apply and best_plan:
        prev_ac = bool(getattr(conn, "autocommit", True))
        if prev_ac:
            conn.autocommit = False
        try:
            for step in best_plan:
                _apply_candidate_step(conn, step)
            conn.commit()
            applied = True
        except Exception:
            conn.rollback()
            raise
        finally:
            if prev_ac:
                conn.autocommit = True

    clean_steps = [
        {k: v for k, v in step.items() if k != "cost"}
        for step in (best_plan or [])
    ]
    residual_reqs: list[str] = []
    seen_res: set[str] = set()
    for d in best_rep.get("decisions", []):
        if d.get("action") != ACTION_ALLOW:
            msg = f"{d.get('action')}: {d.get('name')} at {d.get('airport') or 'trip'} ({d.get('checkpoint_type') or d.get('enforces_scope')})"
            if msg not in seen_res:
                seen_res.add(msg)
                residual_reqs.append(msg)
    for rv in best_rep.get("requires_violations", []):
        msg = f"inoperable_dependency: {rv.get('item_name')} requires {rv.get('required_name')}"
        if msg not in seen_res:
            seen_res.add(msg)
            residual_reqs.append(msg)

    best_req_viols = len(best_rep.get("requires_violations", []))
    if not clean_steps:
        resolution_status = "no_reliable_plan"
        plan_summary = "No reliable bag-move/split plan found within bounded search."
    elif best_after_action == ACTION_ALLOW and best_req_viols == 0:
        resolution_status = "resolved"
        plan_summary = "All flagged violations resolved."
    elif before_action == ACTION_BAN and best_after_action in (ACTION_AIRLINE_APPROVAL, ACTION_PRE_APPROVAL_REQUIRED):
        resolution_status = "ban_resolved_with_residual_steps"
        plan_summary = "Ban cleared; residual airline or customs approval still required."
    elif ACTION_SEVERITY.get(best_after_action, 99) < ACTION_SEVERITY.get(before_action, 99):
        resolution_status = "improved_with_verification_or_residual"
        plan_summary = "Risk reduced; verification or residual requirements remain."
    else:
        resolution_status = "no_reliable_plan"
        plan_summary = "No reliable bag-move/split plan found within bounded search."

    return {
        "found": best_after_action == ACTION_ALLOW and best_req_viols == 0,
        "already_compliant": False,
        "before_overall_action": before_action,
        "after_overall_action": best_after_action,
        "resolution_status": resolution_status,
        "plan_summary": plan_summary,
        "residual_requirements": residual_reqs,
        "search_bounds": {
            "max_depth": max_depth,
            "allow_drop": allow_drop,
            "depth2_candidate_cap": 18,
            "candidates_truncated": len(non_drop_actions) > 18 and max_depth >= 2,
        },
        "steps": clean_steps,
        "verified_via_rollback": True,
        "candidates_tested": candidates_tested,
        "applied": applied,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }


# ---------------------------------------------------------------------------
# Tool 7: Traveler Feedback Loop (VERIFIES RuleTier + confirm/reject)
# ---------------------------------------------------------------------------


def submit_traveler_feedback(
    conn: relate.Connection,
    airport: str,
    passed: bool,
    note: str,
    rule_id: str,
) -> dict[str, Any]:
    """Record a (:TravelerFeedback)-[:VERIFIES]->(:RuleTier) observation."""
    fb_id = _new_id("fb")
    created_at = datetime.now(timezone.utc).isoformat()
    rows = run_query(
        conn,
        "submit_traveler_feedback",
        {
            "feedback_id": fb_id,
            "airport": str(airport).upper(),
            "passed": bool(passed),
            "note": str(note),
            "rule_id": str(rule_id),
            "created_at": created_at,
        },
    )
    if not rows:
        raise ValueError(f"RuleTier '{rule_id}' not found.")
    conn.commit()
    return {
        "status": "pending",
        "feedback_id": fb_id,
        "airport": str(airport).upper(),
        "passed": bool(passed),
        "rule_id": rule_id,
        "created_at": created_at,
    }


def review_traveler_feedback(
    conn: relate.Connection,
    feedback_id: str,
    decision: str,
) -> dict[str, Any]:
    """Confirm or reject a pending TravelerFeedback node."""
    norm = decision.strip().lower()
    if norm not in {"confirm", "confirmed", "reject", "rejected"}:
        raise ValueError("decision must be 'confirm' or 'reject'")
    status = "confirmed" if norm.startswith("confirm") else "rejected"
    reviewed_at = datetime.now(timezone.utc).isoformat()
    rows = run_query(
        conn,
        "review_traveler_feedback",
        {"feedback_id": feedback_id, "status": status, "reviewed_at": reviewed_at},
    )
    if not rows:
        raise ValueError(f"TravelerFeedback '{feedback_id}' not found.")
    conn.commit()
    return {"feedback_id": feedback_id, "status": status, "reviewed_at": reviewed_at}


def list_traveler_feedback(conn: relate.Connection) -> list[dict[str, Any]]:
    """List all TravelerFeedback nodes linked to RuleTiers."""
    return run_query(conn, "list_traveler_feedback")
