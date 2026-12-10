"""PackSafe MCP Server (5 core tools and optional extended tools)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from src.engine import (
    DEFAULT_DB_PATH,
    apply_split_pack as engine_apply_split_pack,
    check_itinerary_compliance as engine_check_itinerary_compliance,
    compare_routes as engine_compare_routes,
    discover_routes as engine_discover_routes,
    open_store,
    register_rule_with_evidence as engine_register_rule_with_evidence,
    resolve_items as engine_resolve_items,
    review_traveler_feedback as engine_review_traveler_feedback,
    rule_date_impact as engine_rule_date_impact,
    rollback_learning_batch as engine_rollback_learning_batch,
    setup_trip_baggage as engine_setup_trip_baggage,
    solve_minimal_packing_fix as engine_solve_minimal_packing_fix,
    submit_traveler_feedback as engine_submit_traveler_feedback,
)
from src.engine.guardrails import verify_agent_claims as engine_verify_agent_claims


def ensure_work_db(db_path: str | Path, seed_path: str | Path = "store/packsafe.seed.rl") -> Path:
    """Ensure the target .rl store exists, auto-copying from seed if using the default work DB."""
    target = Path(db_path)
    if not target.exists():
        seed = Path(seed_path)
        if seed.exists() and target.name == Path(DEFAULT_DB_PATH).name:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed, target)
    return target


def create_server(
    db_path: str | Path = DEFAULT_DB_PATH,
    hybrid: bool = True,
    extended_tools: bool = False,
) -> MCPServer:
    """Create and configure the PackSafe MCPServer."""
    resolved_db = ensure_work_db(db_path)
    default_hybrid = bool(hybrid)

    mcp = MCPServer(
        name="packsafe",
        title="PackSafe Cross-Border Travel Compliance Engine",
        description=(
            "Offline-capable Relate (.rl) graph engine for multi-leg airline/customs "
            "baggage compliance, anti-ghost Split-Pack, and evidence-backed rule learning."
        ),
        instructions=(
            "Normalize non-English item descriptions into English item_query strings before "
            "calling resolve_items. Always verify user confirmation before setting verify=true "
            "in register_rule_with_evidence."
        ),
        version="0.1.0",
    )

    @mcp.tool()
    def resolve_items(
        items: list[dict[str, Any]],
        use_hybrid: bool | None = None,
    ) -> dict[str, Any]:
        """Resolve structured English item queries [{item_query, qty, unit_value}] to catalog items."""
        conn = open_store(resolved_db, read_only=True)
        try:
            hybrid_flag = default_hybrid if use_hybrid is None else bool(use_hybrid)
            return dict(engine_resolve_items(conn, items, hybrid=hybrid_flag))
        finally:
            conn.close()

    @mcp.tool()
    def setup_trip_baggage(
        itinerary: dict[str, Any],
        traveler: dict[str, Any],
        bags: list[dict[str, Any]],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create a trip and baggage.

        Put transit facts on the preceding leg as
        transit_to_next={mode, recheck_baggage}, or in itinerary.transits as
        {from_leg_order, to_leg_order, mode, recheck_baggage}. Conflicting
        facts are rejected; null means unknown.

        A directly packed item may specify battery_state as installed, spare,
        detached, or unknown; an omitted/null value uses the catalog default.
        For devices with components, do not set this on the whole item: use
        Split-Pack to represent a removed component.
        """
        conn = open_store(resolved_db)
        try:
            return dict(
                engine_setup_trip_baggage(
                    conn,
                    itinerary=itinerary,
                    traveler=traveler,
                    bags=bags,
                    items=items,
                )
            )
        finally:
            conn.close()

    @mcp.tool()
    def check_itinerary_compliance(
        itinerary_id: str,
        traveler_id: str,
        trip_payload: dict[str, Any] | None = None,
        compact: bool = False,
        trip_date: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate dual-domain (Airline + Geography) compliance across all legs and transits."""
        conn = open_store(resolved_db, read_only=(trip_payload is None))
        try:
            res = dict(
                engine_check_itinerary_compliance(
                    conn,
                    itinerary_id=itinerary_id,
                    traveler_id=traveler_id,
                    trip_payload=trip_payload,
                    trip_date=trip_date,
                )
            )
            if not compact:
                return res

            full_bytes = len(json.dumps(res, separators=(",", ":")).encode("utf-8"))
            all_decisions = res.get("decisions", [])
            non_allow = [d for d in all_decisions if d.get("action") != "allow"]
            stripped_allow_count = len(all_decisions) - len(non_allow)

            compact_keys = (
                "decision_id",
                "checkpoint_id",
                "packed_unit_id",
                "name",
                "placement",
                "reg_category",
                "unit_value",
                "leg_order",
                "airport",
                "airline",
                "checkpoint_type",
                "enforces_scope",
                "domain",
                "action",
                "rule_id",
                "evidence_id",
                "source",
                "selection_reason",
                "triggered_facts",
                "missing_evidence_reasons",
                "decisive_edges",
                "evidence",
                "missing_facts",
                "official_portals",
            )
            compact_decisions = [
                {k: d[k] for k in compact_keys if k in d and d[k] not in (None, [], {})}
                for d in non_allow
            ]
            compact_res: dict[str, Any] = {
                "itinerary_id": res["itinerary_id"],
                "traveler_id": res["traveler_id"],
                "overall_action": res["overall_action"],
                "decisions": compact_decisions,
                "pending_approvals": res.get("pending_approvals", []),
                "pending_verifications": res.get("pending_verifications", []),
                "unresolved_obligations": res.get("unresolved_obligations", []),
                "decisive_edges": res.get("decisive_edges", []),
                "triggered_scopes": res.get("triggered_scopes", []),
                "aggregation_violations": res.get("aggregation_violations", []),
                "bag_constraint_violations": res.get("bag_constraint_violations", []),
                "requires_violations": res.get("requires_violations", []),
                "advisories": res.get("advisories", []),
                "unresolved_items": res.get("unresolved_items", []),
                "elapsed_ms": res.get("elapsed_ms"),
            }
            compact_bytes = len(
                json.dumps(compact_res, separators=(",", ":")).encode("utf-8")
            )
            reduction_pct = (
                round((1.0 - compact_bytes / full_bytes) * 100.0, 1)
                if full_bytes > 0
                else 0.0
            )
            compact_res["compact_stats"] = {
                "full_bytes": full_bytes,
                "compact_bytes": compact_bytes,
                "reduction_pct": reduction_pct,
                "stripped_allow_count": stripped_allow_count,
            }
            return compact_res
        finally:
            conn.close()

    @mcp.tool()
    def apply_split_pack(
        mode: str,
        packed_unit_id: str,
        target_bag_id: str,
        component_id: str | None = None,
        split_qty: int | None = None,
    ) -> dict[str, Any]:
        """Split a removable component or move a PackedUnit across bags, returning compliance delta."""
        conn = open_store(resolved_db)
        try:
            return dict(
                engine_apply_split_pack(
                    conn,
                    mode=mode,
                    packed_unit_id=packed_unit_id,
                    target_bag_id=target_bag_id,
                    component_id=component_id,
                    split_qty=split_qty,
                )
            )
        finally:
            conn.close()

    @mcp.tool()
    def register_rule_with_evidence(
        evidence: dict[str, Any],
        verify: bool = False,
        rule_spec: dict[str, Any] | None = None,
        item_spec: dict[str, Any] | None = None,
        batch_id: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Record a candidate Evidence-backed RuleTier and/or Item for review. Generic MCP callers cannot self-promote to verified exceptions."""
        conn = open_store(resolved_db)
        try:
            return dict(
                engine_register_rule_with_evidence(
                    conn,
                    evidence=evidence,
                    verify=verify,
                    rule_spec=rule_spec,
                    item_spec=item_spec,
                    batch_id=batch_id,
                    dry_run=dry_run,
                    allow_verified_promotion=False,
                )
            )
        finally:
            conn.close()

    if extended_tools:
        @mcp.tool()
        def rule_impact(
            rule_id: str,
            before_date: str,
            after_date: str,
            max_candidates: int = 50,
        ) -> dict[str, Any]:
            """Compare saved trips around a sourced airline rule's start date, without writing."""
            conn = open_store(resolved_db, read_only=True)
            try:
                return engine_rule_date_impact(
                    conn, rule_id=rule_id, before_date=before_date, after_date=after_date,
                    max_candidates=max_candidates,
                )
            finally:
                conn.close()

        @mcp.tool()
        def discover_routes(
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
            """Evaluate invented example connections, not actual flights or clearance."""
            conn = open_store(resolved_db)
            try:
                return engine_discover_routes(
                    conn, origin=origin, destination=destination, traveler=traveler, bags=bags, items=items,
                    trip_date=trip_date, existing_traveler_id=existing_traveler_id,
                    max_legs=max_legs, max_candidates=max_candidates,
                )
            finally:
                conn.close()

        @mcp.tool()
        def compare_routes(
            traveler: dict[str, Any],
            bags: list[dict[str, Any]],
            items: list[dict[str, Any]],
            routes: list[dict[str, Any]],
            trip_date: str | None = None,
            existing_traveler_id: str | None = None,
        ) -> dict[str, Any]:
            """Compare baggage across routes with rollback; verification is not clearance."""
            conn = open_store(resolved_db)
            try:
                return engine_compare_routes(
                    conn, traveler=traveler, bags=bags, items=items, routes=routes, trip_date=trip_date,
                    existing_traveler_id=existing_traveler_id,
                )
            finally:
                conn.close()

        @mcp.tool()
        def solve_minimal_packing_fix(
            itinerary_id: str,
            traveler_id: str,
            max_depth: int = 2,
            allow_drop: bool = True,
            apply: bool = False,
            trip_date: str | None = None,
            expected_state_digest: str | None = None,
            expected_state_snapshot: dict[str, Any] | None = None,
            plan_option: str | None = None,
        ) -> dict[str, Any]:
            """Find minimum-step split/move/drop plan verified via Relate transaction rollback."""
            conn = open_store(resolved_db)
            try:
                return dict(
                    engine_solve_minimal_packing_fix(
                        conn,
                        itinerary_id=itinerary_id,
                        traveler_id=traveler_id,
                        max_depth=max_depth,
                        allow_drop=allow_drop,
                        apply=apply,
                        trip_date=trip_date,
                        expected_state_digest=expected_state_digest,
                        expected_state_snapshot=expected_state_snapshot,
                        plan_option=plan_option,
                    )
                )
            finally:
                conn.close()

        @mcp.tool()
        def rollback_learning_batch(batch_id: str) -> dict[str, Any]:
            """Rollback all nodes registered under a LearningBatch ID."""
            conn = open_store(resolved_db)
            try:
                return dict(engine_rollback_learning_batch(conn, batch_id=batch_id))
            finally:
                conn.close()

        @mcp.tool()
        def submit_traveler_feedback(
            airport: str, passed: bool, note: str, rule_id: str
        ) -> dict[str, Any]:
            """Record a (:TravelerFeedback)-[:VERIFIES]->(:RuleTier) observation."""
            conn = open_store(resolved_db)
            try:
                return dict(
                    engine_submit_traveler_feedback(
                        conn, airport=airport, passed=passed, note=note, rule_id=rule_id
                    )
                )
            finally:
                conn.close()

        @mcp.tool()
        def review_traveler_feedback(feedback_id: str, decision: str) -> dict[str, Any]:
            """Confirm or reject a pending TravelerFeedback observation."""
            conn = open_store(resolved_db)
            try:
                return dict(
                    engine_review_traveler_feedback(conn, feedback_id=feedback_id, decision=decision)
                )
            finally:
                conn.close()

        @mcp.tool()
        def verify_agent_claims(
            response_text: str,
            compliance_report: dict[str, Any],
            trip_date: str | None = None,
            cited_decision_ids: list[str] | None = None,
            cited_checkpoint_ids: list[str] | None = None,
        ) -> dict[str, Any]:
            """Re-verify structured decision/checkpoint IDs, RuleTier IDs, and numeric limits in an agent response."""
            conn = open_store(resolved_db, read_only=True)
            try:
                return dict(
                    engine_verify_agent_claims(
                        conn,
                        response_text,
                        compliance_report,
                        trip_date=trip_date,
                        cited_decision_ids=cited_decision_ids,
                        cited_checkpoint_ids=cited_checkpoint_ids,
                    )
                )
            finally:
                conn.close()

    return mcp
