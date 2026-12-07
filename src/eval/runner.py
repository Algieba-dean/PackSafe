"""Automated evaluation runner for PackSafe regression suite."""

from __future__ import annotations

import importlib
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Protocol

from src.eval.metrics import CaseResult, EvalMetrics, compute_metrics, evaluate_case_output
from src.eval.schema import load_and_validate_cases


class EngineUnavailableError(RuntimeError):
    """Raised when the PackSafe Cypher engine (src.engine) cannot be loaded."""


class EngineAdapter(Protocol):
    """Protocol for executing the PackSafe 3-step compliance pipeline."""

    def reset_session(self) -> None:
        """Clear transient session nodes while preserving baseline & learned rules."""

    def resolve_items(
        self, items: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]] | list[dict[str, Any]]:
        """Resolve item queries to catalog items or explicit unresolved entries."""

    def setup_trip_baggage(
        self,
        itinerary: dict[str, Any],
        traveler: dict[str, Any],
        bags: list[dict[str, Any]],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Idempotently create Itinerary, FlightLeg, Transit, TravelerBag, PackedUnit."""

    def check_itinerary_compliance(
        self, itinerary_id: str, traveler_id: str
    ) -> dict[str, Any]:
        """Run dual-domain compliance and transit scope evaluation."""


class RealEngineAdapter:
    """Adapter that delegates to Role 2's src.engine implementation."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else Path("store/packsafe.work.rl")
        try:
            self._engine = importlib.import_module("src.engine")
        except ImportError as exc:
            raise EngineUnavailableError(
                "Could not import 'src.engine'. Ensure Role 2's engine module is "
                "implemented, or run with --mock to validate the eval harness."
            ) from exc

        required = (
            "resolve_items",
            "setup_trip_baggage",
            "check_itinerary_compliance",
        )
        missing = [fn for fn in required if not hasattr(self._engine, fn)]
        if missing:
            raise EngineUnavailableError(
                f"'src.engine' is missing required functions: {', '.join(missing)}"
            )
        self._conn = (
            self._engine.open_store(self.db_path)
            if hasattr(self._engine, "open_store")
            else None
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "RealEngineAdapter":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def reset_session(self) -> None:
        if hasattr(self._engine, "reset_session"):
            if self._conn is not None:
                self._engine.reset_session(self._conn)
            else:
                self._engine.reset_session(db_path=str(self.db_path))

    def resolve_items(
        self, items: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]] | list[dict[str, Any]]:
        if self._conn is not None:
            return self._engine.resolve_items(self._conn, items)
        return self._engine.resolve_items(items, db_path=str(self.db_path))

    def setup_trip_baggage(
        self,
        itinerary: dict[str, Any],
        traveler: dict[str, Any],
        bags: list[dict[str, Any]],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if self._conn is not None:
            return self._engine.setup_trip_baggage(
                self._conn,
                itinerary=itinerary,
                traveler=traveler,
                bags=bags,
                items=items,
            )
        return self._engine.setup_trip_baggage(
            itinerary=itinerary,
            traveler=traveler,
            bags=bags,
            items=items,
            db_path=str(self.db_path),
        )

    def check_itinerary_compliance(
        self, itinerary_id: str, traveler_id: str
    ) -> dict[str, Any]:
        if self._conn is not None:
            return self._engine.check_itinerary_compliance(
                self._conn,
                itinerary_id=itinerary_id,
                traveler_id=traveler_id,
            )
        return self._engine.check_itinerary_compliance(
            itinerary_id=itinerary_id,
            traveler_id=traveler_id,
            db_path=str(self.db_path),
        )


class MockEngineAdapter:
    """Deterministic in-memory mock implementing the frozen Day 1 MCP contract.

    Intended strictly for validating the evaluation harness and CI smoke tests
    when the live Relate graph engine is not mounted.
    """

    _AIRPORT_COUNTRY = {"PEK": "CN", "SIN": "SG", "LHR": "UK"}
    _KNOWN_ITEMS = {
        "120ml liquid": "shampoo_120ml",
        "shampoo": "shampoo_120ml",
        "travel liquid": "facial_cleanser_80ml",
        "80ml liquid": "facial_cleanser_80ml",
        "power bank": "power_bank_20000",
        "prescription painkiller": "controlled_painkiller",
        "painkiller": "controlled_painkiller",
        "drone": "drone_dji_mini",
    }
    _LIQUID_IDS = {"shampoo_120ml", "facial_cleanser_80ml"}
    _POWER_BANK_IDS = {"power_bank_20000"}
    _MED_IDS = {"controlled_painkiller"}

    def __init__(self) -> None:
        self._itinerary: dict[str, Any] = {}
        self._bags: dict[str, dict[str, Any]] = {}
        self._packed: list[dict[str, Any]] = []

    def reset_session(self) -> None:
        self._itinerary = {}
        self._bags = {}
        self._packed = []

    def resolve_items(
        self, items: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        resolved: list[dict[str, Any]] = []
        unresolved: list[dict[str, Any]] = []
        for item in items:
            q = item["item_query"]
            q_norm = q.strip().lower()
            if q_norm in self._KNOWN_ITEMS:
                resolved.append(
                    {
                        "status": "resolved",
                        "item_id": self._KNOWN_ITEMS[q_norm],
                        "item_query": q,
                        "name": q,
                        "qty": item["qty"],
                        "unit_value": item.get("unit_value"),
                        "match_method": "exact_alias",
                        "score": 1.0,
                    }
                )
            else:
                unresolved.append(
                    {
                        "status": "unresolved",
                        "item_id": None,
                        "item_query": q,
                        "name": None,
                        "qty": item["qty"],
                        "unit_value": item.get("unit_value"),
                        "match_method": "none",
                        "score": 0.0,
                    }
                )
        return {"resolved": resolved, "unresolved": unresolved}

    def setup_trip_baggage(
        self,
        itinerary: dict[str, Any],
        traveler: dict[str, Any],
        bags: list[dict[str, Any]],
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        self._itinerary = itinerary
        self._bags = {b["id"]: b for b in bags}
        self._packed = items
        return {
            "itinerary_id": itinerary["id"],
            "traveler_id": traveler["id"],
            "packed_count": len(items),
        }

    def check_itinerary_compliance(
        self, itinerary_id: str, traveler_id: str
    ) -> dict[str, Any]:
        legs = self._itinerary.get("legs", [])
        bag_types = [b["bag_type"] for b in self._bags.values()]

        triggered_scopes: list[dict[str, Any]] = []
        customs_countries: set[str] = set()

        for idx, leg in enumerate(legs):
            leg_order = leg["leg_order"]
            if idx == 0:
                for bt in bag_types:
                    triggered_scopes.append(
                        {
                            "leg_order": leg_order,
                            "airport": leg["origin"],
                            "bag_type": bt,
                            "scopes": ["security_airside"],
                        }
                    )
            transit = leg.get("transit_to_next")
            if transit is not None:
                mode = transit["mode"]
                recheck = transit["recheck_baggage"]
                for bt in bag_types:
                    scopes: list[str] = []
                    if bt == "carry_on":
                        scopes.append("security_airside")
                    elif recheck:
                        scopes.append("security_airside")
                    if mode == "landside":
                        scopes.append("customs_landside")
                        customs_countries.add(
                            self._AIRPORT_COUNTRY.get(leg["destination"], leg["destination"])
                        )
                    triggered_scopes.append(
                        {
                            "leg_order": leg_order,
                            "airport": leg["destination"],
                            "bag_type": bt,
                            "scopes": scopes,
                        }
                    )
            if idx == len(legs) - 1:
                customs_countries.add(
                    self._AIRPORT_COUNTRY.get(leg["destination"], leg["destination"])
                )
                for bt in bag_types:
                    triggered_scopes.append(
                        {
                            "leg_order": leg_order,
                            "airport": leg["destination"],
                            "bag_type": bt,
                            "scopes": ["customs_landside"],
                        }
                    )

        # Aggregate carry-on liquids
        carry_on_liquid_totals: dict[str, float] = defaultdict(float)
        for item in self._packed:
            bag_type = self._bags[item["bag_id"]]["bag_type"]
            item_id = item.get("item_id")
            if item_id in self._LIQUID_IDS and bag_type == "carry_on":
                carry_on_liquid_totals[item["bag_id"]] += (
                    float(item["qty"]) * float(item.get("unit_value") or 0)
                )

        airlines = {leg.get("airline") for leg in legs if leg.get("airline")}
        decisions: list[dict[str, Any]] = []
        for item in self._packed:
            bag_type = self._bags[item["bag_id"]]["bag_type"]
            item_id = item.get("item_id")
            unresolved_q = item.get("unresolved_query")
            val = item.get("unit_value")

            if unresolved_q or not item_id:
                decisions.append(
                    {
                        "item_id": None,
                        "unresolved_query": unresolved_q,
                        "item_query": unresolved_q,
                        "bag_type": bag_type,
                        "placement": bag_type,
                        "action": "VERIFY_OFFICIAL_PORTAL",
                        "source": None,
                        "reason": "Unresolved item requires official portal verification.",
                    }
                )
            elif item_id in self._LIQUID_IDS:
                if bag_type == "carry_on":
                    if val is not None and val > 100:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "ban",
                                "source": "IATA",
                                "reason": "Carry-on liquid container exceeds 100ml limit.",
                            }
                        )
                    elif carry_on_liquid_totals[item["bag_id"]] > 1000:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "ban",
                                "source": "IATA",
                                "reason": "Total carry-on liquids exceed 1000ml per_leg_bag limit.",
                            }
                        )
                    else:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "allow",
                                "source": "IATA",
                                "reason": "Within carry-on liquid limits.",
                            }
                        )
                else:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "allow",
                            "source": "IATA",
                            "reason": "Liquids allowed in checked baggage.",
                        }
                    )
            elif item_id in self._POWER_BANK_IDS:
                wh = float(val or 0)
                if wh <= 100:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "allow",
                            "source": "IATA",
                            "reason": "Lithium battery <=100Wh allowed via IATA baseline.",
                        }
                    )
                elif wh <= 160:
                    src = "SG" if "SQ" in airlines else ("CAAC" if "CA" in airlines else "IATA")
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "airline_approval",
                            "source": src,
                            "reason": "Lithium battery 100-160Wh requires airline approval.",
                        }
                    )
                else:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "ban",
                            "source": "IATA",
                            "reason": "Lithium battery >160Wh is banned.",
                        }
                    )
            elif item_id in self._MED_IDS:
                src = "SG" if "SG" in customs_countries else ("UK" if "UK" in customs_countries else "IATA")
                decisions.append(
                    {
                        "item_id": item_id,
                        "bag_type": bag_type,
                        "placement": bag_type,
                        "action": "pre_approval_required",
                        "source": src,
                        "reason": f"Controlled medication requires pre-approval for {src} customs.",
                    }
                )

        return {
            "itinerary_id": itinerary_id,
            "traveler_id": traveler_id,
            "decisions": decisions,
            "triggered_scopes": triggered_scopes,
        }


def _build_packed_items(
    raw_items: list[dict[str, Any]],
    resolve_output: dict[str, Any] | list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, set[str]]]:
    """Map T0.2 ResolveItemsOutput (or flat list) to PackedItemInput + query->item_ids."""
    bag_queues: dict[tuple[str, int, Any], list[str]] = defaultdict(list)
    fallback_queues: dict[str, list[str]] = defaultdict(list)
    for item in raw_items:
        q_norm = item["item_query"].strip().lower()
        bag_queues[(q_norm, int(item["qty"]), item.get("unit_value"))].append(item["bag_id"])
        fallback_queues[q_norm].append(item["bag_id"])

    def _pop_bag_id(entry: dict[str, Any]) -> str:
        if entry.get("bag_id"):
            return str(entry["bag_id"])
        q_norm = str(entry.get("item_query", "")).strip().lower()
        key = (q_norm, int(entry.get("qty", 1)), entry.get("unit_value"))
        if bag_queues[key]:
            bid = bag_queues[key].pop(0)
            if bid in fallback_queues[q_norm]:
                fallback_queues[q_norm].remove(bid)
            return bid
        if fallback_queues[q_norm]:
            return fallback_queues[q_norm].pop(0)
        raise ValueError(f"Could not map resolved entry back to bag_id: {entry}")

    if isinstance(resolve_output, dict):
        resolved_entries = list(resolve_output.get("resolved", []))
        unresolved_entries = list(resolve_output.get("unresolved", []))
    else:
        resolved_entries = [e for e in resolve_output if e.get("status") != "unresolved"]
        unresolved_entries = [e for e in resolve_output if e.get("status") == "unresolved"]

    packed: list[dict[str, Any]] = []
    query_item_ids: dict[str, set[str]] = defaultdict(set)

    for entry in resolved_entries:
        q_norm = str(entry.get("item_query", "")).strip().lower()
        item_id = entry.get("item_id")
        if q_norm and item_id:
            query_item_ids[q_norm].add(str(item_id))
        packed.append(
            {
                "bag_id": _pop_bag_id(entry),
                "item_id": item_id,
                "unresolved_query": None,
                "qty": int(entry.get("qty", 1)),
                "unit_value": entry.get("unit_value"),
            }
        )

    for entry in unresolved_entries:
        packed.append(
            {
                "bag_id": _pop_bag_id(entry),
                "item_id": None,
                "unresolved_query": entry.get("item_query"),
                "qty": int(entry.get("qty", 1)),
                "unit_value": entry.get("unit_value"),
            }
        )

    return packed, dict(query_item_ids)


def run_eval(
    cases_path: str | Path = "data/eval_cases.json",
    adapter: EngineAdapter | None = None,
    db_path: str | Path | None = None,
    use_mock: bool = False,
) -> EvalMetrics:
    """Load cases, run the 3-step pipeline per case, and compute aggregate metrics."""
    cases = load_and_validate_cases(cases_path)
    own_adapter = adapter is None
    if adapter is None:
        adapter = MockEngineAdapter() if use_mock else RealEngineAdapter(db_path=db_path)

    results: list[CaseResult] = []
    suite_start = time.perf_counter()

    try:
        for case in cases:
            case_start = time.perf_counter()
            adapter.reset_session()

            raw_items = [
                {
                    "item_query": item["item_query"],
                    "qty": item["qty"],
                    "unit_value": item["unit_value"],
                    "bag_id": item["bag_id"],
                }
                for item in case["items"]
            ]
            resolve_queries = [
                {
                    "item_query": item["item_query"],
                    "qty": item["qty"],
                    "unit_value": item["unit_value"],
                }
                for item in raw_items
            ]
            resolve_output = adapter.resolve_items(resolve_queries)
            packed_items, query_item_ids = _build_packed_items(raw_items, resolve_output)

            traveler = case.get(
                "traveler",
                {"id": f"traveler_{case['case_id']}", "name": "Eval Traveler"},
            )
            adapter.setup_trip_baggage(
                itinerary=case["itinerary"],
                traveler=traveler,
                bags=case["bags"],
                items=packed_items,
            )
            compliance = adapter.check_itinerary_compliance(
                itinerary_id=case["itinerary"]["id"],
                traveler_id=traveler["id"],
            )

            duration_ms = (time.perf_counter() - case_start) * 1000.0
            results.append(
                evaluate_case_output(
                    case,
                    compliance,
                    duration_ms=duration_ms,
                    query_item_ids=query_item_ids,
                )
            )
    finally:
        if own_adapter and hasattr(adapter, "close"):
            adapter.close()

    elapsed = time.perf_counter() - suite_start
    return compute_metrics(results, elapsed_seconds=elapsed)


def format_report(metrics: EvalMetrics) -> str:
    """Format a human-readable structured summary and failure diagnostics."""
    lines = [
        "=== PackSafe Evaluation Report ===",
        f"Cases Passed       : {metrics.passed_cases}/{metrics.total_cases} ({metrics.pass_rate * 100:.1f}%)",
        f"False Negative Rate: {metrics.false_negatives}/{metrics.hazard_cases} ({metrics.false_negative_rate * 100:.1f}%)",
        f"False Positive Rate: {metrics.false_positive_rate * 100:.1f}% ({metrics.false_positives} false positives)",
        f"Source Traceability: {metrics.source_traceable_cases}/{metrics.total_cases} ({metrics.source_traceability_rate * 100:.1f}%)",
        f"Scope Matrix Match : {metrics.scope_matched_cases}/{metrics.total_cases} ({metrics.scope_match_rate * 100:.1f}%)",
        f"Elapsed Time       : {metrics.elapsed_seconds:.3f}s",
        f"Day 1 Gate Status  : {'PASS' if metrics.meets_day1_gate else 'FAIL'}",
        "",
        "--- Per-Case Breakdown ---",
    ]
    for res in metrics.results:
        status = "PASS" if res.passed else "FAIL"
        lines.append(f"[{status}] {res.case_id}: {res.title} ({res.duration_ms:.1f}ms)")
        for diag in res.diagnostics:
            lines.append(f"       - {diag}")
    return "\n".join(lines)
