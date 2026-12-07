"""Evaluation metrics and per-case diagnostic comparison for PackSafe."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

ACTION_SEVERITY: dict[str, int] = {
    "allow": 1,
    "airline_approval": 2,
    "pre_approval_required": 3,
    "ban": 4,
    "VERIFY_OFFICIAL_PORTAL": 5,
}


@dataclass
class CaseResult:
    """Outcome and diagnostics for a single evaluation case."""

    case_id: str
    title: str
    passed: bool
    is_hazard_or_controlled: bool
    false_negative: bool = False
    false_positive: bool = False
    source_traceable: bool = True
    scope_matched: bool = True
    diagnostics: list[str] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "passed": self.passed,
            "is_hazard_or_controlled": self.is_hazard_or_controlled,
            "false_negative": self.false_negative,
            "false_positive": self.false_positive,
            "source_traceable": self.source_traceable,
            "scope_matched": self.scope_matched,
            "diagnostics": self.diagnostics,
            "duration_ms": round(self.duration_ms, 2),
        }


@dataclass
class EvalMetrics:
    """Aggregate evaluation metrics across all executed cases."""

    total_cases: int
    passed_cases: int
    hazard_cases: int
    false_negatives: int
    false_positives: int
    source_traceable_cases: int
    scope_matched_cases: int
    elapsed_seconds: float
    results: list[CaseResult]

    @property
    def pass_rate(self) -> float:
        return self.passed_cases / self.total_cases if self.total_cases else 0.0

    @property
    def false_negative_rate(self) -> float:
        return self.false_negatives / self.hazard_cases if self.hazard_cases else 0.0

    @property
    def false_positive_rate(self) -> float:
        non_hazard = sum(
            1
            for r in self.results
            if not r.is_hazard_or_controlled
        )
        return self.false_positives / non_hazard if non_hazard else 0.0

    @property
    def source_traceability_rate(self) -> float:
        return (
            self.source_traceable_cases / self.total_cases if self.total_cases else 0.0
        )

    @property
    def scope_match_rate(self) -> float:
        return self.scope_matched_cases / self.total_cases if self.total_cases else 0.0

    @property
    def meets_day1_gate(self) -> bool:
        return (
            self.total_cases > 0
            and self.false_negatives == 0
            and self.pass_rate >= 0.80
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_cases": self.total_cases,
            "passed_cases": self.passed_cases,
            "pass_rate": round(self.pass_rate, 4),
            "hazard_cases": self.hazard_cases,
            "false_negatives": self.false_negatives,
            "false_negative_rate": round(self.false_negative_rate, 4),
            "false_positives": self.false_positives,
            "false_positive_rate": round(self.false_positive_rate, 4),
            "source_traceable_cases": self.source_traceable_cases,
            "source_traceability_rate": round(self.source_traceability_rate, 4),
            "scope_matched_cases": self.scope_matched_cases,
            "scope_match_rate": round(self.scope_match_rate, 4),
            "elapsed_seconds": round(self.elapsed_seconds, 4),
            "meets_day1_gate": self.meets_day1_gate,
            "results": [r.to_dict() for r in self.results],
        }


def _decision_matches_query(
    dec: dict[str, Any],
    q_norm: str,
    bag_type: str,
    alias_item_ids: set[str] | None = None,
) -> bool:
    dec_bag = dec.get("bag_type") or dec.get("placement")
    if dec_bag != bag_type:
        return False

    candidates = [
        dec.get("item_query"),
        dec.get("unresolved_query"),
        dec.get("name"),
        dec.get("item_id"),
    ]
    for raw in candidates:
        if not raw:
            continue
        val = str(raw).strip().lower()
        if val == q_norm or q_norm in val or val in q_norm:
            return True

    if alias_item_ids and dec.get("item_id") in alias_item_ids:
        return True
    return False


def _find_matching_decision(
    actual_decisions: list[dict[str, Any]],
    item_query: str,
    bag_type: str,
    alias_item_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    q_norm = item_query.strip().lower()
    matches = [
        dec
        for dec in actual_decisions
        if _decision_matches_query(dec, q_norm, bag_type, alias_item_ids)
    ]
    if not matches:
        return None
    return max(
        matches,
        key=lambda d: ACTION_SEVERITY.get(str(d.get("action", "")), 0),
    )


def _build_actual_scope_map(
    compliance_output: dict[str, Any],
) -> tuple[dict[tuple[int, str, str], set[str]], bool]:
    """Return ((leg_order, airport, bag_type) -> scopes, has_explicit_scopes)."""
    if "triggered_scopes" in compliance_output:
        scope_map: dict[tuple[int, str, str], set[str]] = {}
        for sc in compliance_output.get("triggered_scopes", []):
            key = (int(sc["leg_order"]), str(sc["airport"]), str(sc["bag_type"]))
            scope_map[key] = set(sc.get("scopes", []))
        return scope_map, True

    derived: dict[tuple[int, str, str], set[str]] = defaultdict(set)
    for dec in compliance_output.get("decisions", []):
        leg_order = dec.get("leg_order")
        airport = dec.get("airport")
        bag_type = dec.get("bag_type") or dec.get("placement")
        enforces_scope = dec.get("enforces_scope")
        if leg_order is not None and airport and bag_type and enforces_scope:
            if enforces_scope == "all":
                derived[(int(leg_order), str(airport), str(bag_type))].update(
                    {"security_airside", "customs_landside"}
                )
            else:
                derived[(int(leg_order), str(airport), str(bag_type))].add(
                    str(enforces_scope)
                )
    return dict(derived), False


def evaluate_case_output(
    case: dict[str, Any],
    compliance_output: dict[str, Any],
    duration_ms: float = 0.0,
    query_item_ids: dict[str, set[str]] | None = None,
) -> CaseResult:
    """Compare actual compliance output against a case's expected outcomes."""
    case_id = case["case_id"]
    title = case.get("title", case_id)
    is_hazard = bool(case.get("is_hazard_or_controlled", False))
    diagnostics: list[str] = []

    actual_decisions: list[dict[str, Any]] = list(compliance_output.get("decisions", []))
    # Normalize unresolved_items from T0.2 CheckItineraryComplianceOutput if not already in decisions
    for uitem in compliance_output.get("unresolved_items", []):
        if isinstance(uitem, dict):
            actual_decisions.append(
                {
                    "item_query": uitem.get("unresolved_query") or uitem.get("item_query"),
                    "bag_type": uitem.get("bag_type") or uitem.get("placement"),
                    "action": uitem.get("action", "VERIFY_OFFICIAL_PORTAL"),
                    "source": uitem.get("source"),
                    "notes": uitem.get("notes") or uitem.get("reason") or "",
                }
            )

    agg_notes = " ".join(
        str(v.get("notes") or v.get("reason") or v.get("message") or "")
        for v in compliance_output.get("aggregation_violations", [])
        if isinstance(v, dict)
    )

    false_negative = False
    false_positive = False

    # 1. Decision checks
    for exp in case["expected_decisions"]:
        exp_query = exp["item_query"]
        exp_bag = exp["bag_type"]
        exp_action = exp["action"]
        alias_ids = (query_item_ids or {}).get(exp_query.strip().lower())
        matched = _find_matching_decision(actual_decisions, exp_query, exp_bag, alias_ids)
        if matched is None:
            diagnostics.append(
                f"Missing decision for item='{exp_query}' bag_type='{exp_bag}' "
                f"(expected action='{exp_action}')"
            )
            if exp_action != "allow":
                false_negative = True
            continue

        act_action = matched.get("action")
        if act_action != exp_action:
            diagnostics.append(
                f"Action mismatch for item='{exp_query}' bag_type='{exp_bag}': "
                f"expected '{exp_action}', got '{act_action}'"
            )
            exp_sev = ACTION_SEVERITY.get(exp_action, 0)
            act_sev = ACTION_SEVERITY.get(str(act_action), 0)
            if exp_action != "allow" and (act_action == "allow" or act_sev < exp_sev):
                false_negative = True
            elif exp_action == "allow" and act_sev > exp_sev:
                false_positive = True

        for kw in exp.get("reason_contains", []):
            reason_text = " ".join(
                part
                for part in (
                    str(matched.get("reason") or ""),
                    str(matched.get("notes") or ""),
                    agg_notes,
                )
                if part
            ).strip()
            if kw.lower() not in reason_text.lower():
                diagnostics.append(
                    f"Reason for item='{exp_query}' missing keyword '{kw}' "
                    f"(got '{reason_text}')"
                )

    # 2. Scope matrix checks
    scope_matched = True
    actual_scope_map, has_explicit_scopes = _build_actual_scope_map(compliance_output)

    for exp_sc in case.get("expected_triggered_scopes", []):
        key = (
            int(exp_sc["leg_order"]),
            str(exp_sc["airport"]),
            str(exp_sc["bag_type"]),
        )
        exp_set = set(exp_sc.get("scopes", []))
        if key not in actual_scope_map:
            if not has_explicit_scopes and not exp_set:
                continue
            scope_matched = False
            diagnostics.append(
                f"Missing triggered scope entry for leg={key[0]} airport={key[1]} "
                f"bag={key[2]} (expected {sorted(exp_set)})"
            )
        elif actual_scope_map[key] != exp_set:
            scope_matched = False
            diagnostics.append(
                f"Scope mismatch for leg={key[0]} airport={key[1]} bag={key[2]}: "
                f"expected {sorted(exp_set)}, got {sorted(actual_scope_map[key])}"
            )

    # 3. Source traceability checks
    source_traceable = True
    expected_sources = set(case.get("expected_source", []))
    observed_sources: set[str] = set()
    for dec in actual_decisions:
        if dec.get("action") == "VERIFY_OFFICIAL_PORTAL":
            continue
        src = dec.get("source") or dec.get("rule_source")
        if not src:
            source_traceable = False
            diagnostics.append(
                f"Missing rule source on decision for item='{dec.get('item_query') or dec.get('name') or dec.get('item_id')}'"
            )
        else:
            observed_sources.add(str(src))

    if expected_sources and not expected_sources.issubset(observed_sources):
        source_traceable = False
        diagnostics.append(
            f"Expected sources {sorted(expected_sources)} not all present in "
            f"observed sources {sorted(observed_sources)}"
        )

    passed = len(diagnostics) == 0
    return CaseResult(
        case_id=case_id,
        title=title,
        passed=passed,
        is_hazard_or_controlled=is_hazard,
        false_negative=false_negative,
        false_positive=false_positive,
        source_traceable=source_traceable,
        scope_matched=scope_matched,
        diagnostics=diagnostics,
        duration_ms=duration_ms,
    )


def compute_metrics(
    results: list[CaseResult], elapsed_seconds: float
) -> EvalMetrics:
    """Aggregate per-case results into summary metrics."""
    return EvalMetrics(
        total_cases=len(results),
        passed_cases=sum(1 for r in results if r.passed),
        hazard_cases=sum(1 for r in results if r.is_hazard_or_controlled),
        false_negatives=sum(1 for r in results if r.false_negative),
        false_positives=sum(1 for r in results if r.false_positive),
        source_traceable_cases=sum(1 for r in results if r.source_traceable),
        scope_matched_cases=sum(1 for r in results if r.scope_matched),
        elapsed_seconds=elapsed_seconds,
        results=results,
    )
