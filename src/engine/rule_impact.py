"""Compare saved itineraries across a directly sourced airline rule's start date."""

from __future__ import annotations

from datetime import date
from typing import Any

import relate

from src.engine.db import run_query
from src.engine.engine import check_itinerary_compliance


def _date(value: str, field: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid YYYY-MM-DD date.") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a valid YYYY-MM-DD date.")
    return parsed


def rule_date_impact(
    conn: relate.Connection,
    *,
    rule_id: str,
    before_date: str,
    after_date: str,
    max_candidates: int = 50,
) -> dict[str, Any]:
    """Find saved trips selecting a direct airline rule after its stated start.

    This is a read-only date comparison, not a rule-version diff or proof that
    every change to the overall result is attributable solely to this rule.
    """
    before = _date(before_date, "before_date")
    after = _date(after_date, "after_date")
    if before >= after:
        raise ValueError("before_date must precede after_date.")
    if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or not 1 <= max_candidates <= 200:
        raise ValueError("max_candidates must be an integer between 1 and 200.")

    rows = run_query(conn, "rule_impact_rule", {"rule_id": rule_id})
    if len(rows) != 1:
        raise ValueError("Rule must have exactly one direct airline and one evidence record.")
    rule = rows[0]
    if (
        not rule["verified"]
        or rule["scope"] not in {"security_airside", "all"}
        or rule["provenance_tier"] != "primary_excerpt"
        or rule["verification_status"] != "verbatim_verified"
        or rule["date_basis"] != "stated_effective"
        or not rule["exact_quote"]
        or not rule["source_url"]
    ):
        raise ValueError("Rule must have verified direct airline evidence with a stated effective date.")
    effective_text = rule["effective_from"] or rule["effective_date"]
    effective = _date(effective_text, "effective_date")
    if effective_text != rule["effective_date"]:
        raise ValueError("Rule and evidence effective dates must agree.")
    if not before < effective <= after:
        raise ValueError("The dates must straddle the rule's stated effective date.")

    candidates = run_query(
        conn, "rule_impact_candidates", {"rule_id": rule_id, "limit": max_candidates + 1}
    )
    truncated = len(candidates) > max_candidates
    candidates = candidates[:max_candidates]
    impacts: list[dict[str, Any]] = []
    for candidate in candidates:
        itinerary_id = candidate["itinerary_id"]
        traveler_id = candidate["traveler_id"]
        earlier = check_itinerary_compliance(conn, itinerary_id, traveler_id, trip_date=before_date)
        later = check_itinerary_compliance(conn, itinerary_id, traveler_id, trip_date=after_date)
        before_by_id = {d["decision_id"]: d for d in earlier["decisions"]}
        observations = []
        for decision in later["decisions"]:
            if decision.get("rule_id") != rule_id:
                continue
            prior = before_by_id.get(decision["decision_id"])
            observations.append({
                "kind": "checkpoint",
                "checkpoint_id": decision["checkpoint_id"],
                "packed_unit_id": decision["packed_unit_id"],
                "item_id": decision.get("item_id"),
                "leg_order": decision.get("leg_order"),
                "airport": decision.get("airport"),
                "checkpoint_type": decision.get("checkpoint_type"),
                "placement": decision.get("placement"),
                "before_action": prior["action"] if prior else None,
                "before_rule_id": prior.get("rule_id") if prior else None,
                "after_action": decision["action"],
                "after_rule_id": rule_id,
            })
        for violation in later["aggregation_violations"]:
            if violation.get("rule_id") == rule_id:
                observations.append({
                    "kind": "aggregate",
                    "leg_order": (violation.get("group_key") or [None])[0],
                    "placement": violation.get("placement"),
                    "after_action": violation["action"],
                    "after_rule_id": rule_id,
                    "total_qty": violation.get("total_qty"),
                })
        if not observations:
            continue
        paths = run_query(conn, "rule_impact_paths", {
            "rule_id": rule_id, "itinerary_id": itinerary_id, "traveler_id": traveler_id,
        })
        impacts.append({
            "itinerary_id": itinerary_id,
            "itinerary_name": candidate["itinerary_name"],
            "traveler_id": traveler_id,
            "traveler_name": candidate["traveler_name"],
            "before_overall": earlier["overall_action"],
            "after_overall": later["overall_action"],
            "overall_changed": earlier["overall_action"] != later["overall_action"],
            "rule_observations": observations,
            "candidate_paths": [
                {"leg_order": row["leg_order"], "graph_path": row["p"].to_dict()}
                for row in paths
            ],
        })

    return {
        "rule_id": rule_id,
        "airline": rule["airline"],
        "effective_date": effective_text,
        "evidence": {
            "id": rule["evidence_id"],
            "source_url": rule["source_url"],
            "exact_quote": rule["exact_quote"],
        },
        "before_date": before_date,
        "after_date": after_date,
        "evaluated_candidates": len(candidates),
        "truncated": truncated,
        "impacts": impacts,
        "note": (
            "Read-only comparison of two dates for saved trips using this airline. "
            "Only trips where the rule is selected after its start are listed. "
            "Other date-sensitive rules may also change the overall outcome; "
            "verification before the start is not proof of prior permission. "
            "The supplied dates are scenarios, not stored travel dates. "
            "This is not a complete policy-version history or travel clearance."
        ),
    }
