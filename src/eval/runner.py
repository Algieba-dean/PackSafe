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

    def apply_split_pack(
        self,
        mode: str,
        packed_unit_id: str,
        target_bag_id: str,
        component_id: str | None = None,
        split_qty: int | None = None,
    ) -> dict[str, Any]:
        """Split a removable component or move a PackedUnit across bags."""

    def register_rule_with_evidence(
        self,
        evidence: dict[str, Any],
        verify: bool = False,
        rule_spec: dict[str, Any] | None = None,
        item_spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register a learned rule and/or item backed by Evidence."""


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

    def apply_split_pack(
        self,
        mode: str,
        packed_unit_id: str,
        target_bag_id: str,
        component_id: str | None = None,
        split_qty: int | None = None,
    ) -> dict[str, Any]:
        if self._conn is not None:
            return self._engine.apply_split_pack(
                self._conn,
                mode=mode,
                packed_unit_id=packed_unit_id,
                target_bag_id=target_bag_id,
                component_id=component_id,
                split_qty=split_qty,
            )
        return self._engine.apply_split_pack(
            mode=mode,
            packed_unit_id=packed_unit_id,
            target_bag_id=target_bag_id,
            component_id=component_id,
            split_qty=split_qty,
            db_path=str(self.db_path),
        )

    def register_rule_with_evidence(
        self,
        evidence: dict[str, Any],
        verify: bool = False,
        rule_spec: dict[str, Any] | None = None,
        item_spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self._conn is not None:
            return self._engine.register_rule_with_evidence(
                self._conn,
                evidence=evidence,
                verify=verify,
                rule_spec=rule_spec,
                item_spec=item_spec,
            )
        return self._engine.register_rule_with_evidence(
            evidence=evidence,
            verify=verify,
            rule_spec=rule_spec,
            item_spec=item_spec,
            db_path=str(self.db_path),
        )

    def cleanup_learned_rules(self) -> None:
        """Remove agent_learned RuleTier/Item/Evidence nodes for case isolation."""
        if self._conn is None:
            return
        self._conn.execute(
            "MATCH (r:RuleTier {source: 'agent_learned'}) "
            "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
            "DETACH DELETE r, ev"
        )
        self._conn.execute(
            "MATCH (i:Item {source: 'agent_learned'}) "
            "OPTIONAL MATCH (i)-[:BACKED_BY]->(ev:Evidence) "
            "DETACH DELETE i, ev"
        )
        self._conn.commit()

    def verify_session_reset(self, expect_learned: bool = True) -> list[str]:
        """Verify session nodes are 0 while agent_learned rules + Evidence persist."""
        if self._conn is None:
            return []
        errors: list[str] = []
        sess_rows = list(
            self._conn.execute(
                "MATCH (n) WHERE n:Itinerary OR n:FlightLeg OR n:Transit "
                "OR n:Traveler OR n:TravelerBag OR n:PackedUnit "
                "RETURN count(n) AS c"
            )
        )
        sess_count = int(sess_rows[0]["c"]) if sess_rows else 0
        if sess_count != 0:
            errors.append(
                f"Expected 0 session nodes after reset_session, found {sess_count}"
            )
        if expect_learned:
            learned_rows = list(
                self._conn.execute(
                    "MATCH (r:RuleTier {source: 'agent_learned'})-[:BACKED_BY]->(ev:Evidence) "
                    "RETURN count(r) AS c"
                )
            )
            learned_count = int(learned_rows[0]["c"]) if learned_rows else 0
            if learned_count < 1:
                errors.append(
                    "Expected >= 1 agent_learned RuleTier with Evidence preserved after reset_session"
                )
        return errors


class MockEngineAdapter:
    """Deterministic in-memory mock implementing the frozen Day 1 MCP contract.

    Intended strictly for validating the evaluation harness and CI smoke tests
    when the live Relate graph engine is not mounted.
    """

    _AIRPORT_COUNTRY = {"PEK": "CN", "SIN": "SG", "LHR": "UK", "FRA": "DE"}
    _COUNTRY_BLOC = {"DE": "EU"}
    _KNOWN_ITEMS = {
        "120ml liquid": "shampoo_120ml",
        "shampoo": "shampoo_120ml",
        "travel liquid": "facial_cleanser_80ml",
        "80ml liquid": "facial_cleanser_80ml",
        "power bank": "power_bank_20000",
        "120wh power bank": "power_bank_120wh",
        "prescription painkiller": "controlled_painkiller",
        "painkiller": "controlled_painkiller",
        "drone": "drone_dji_mini",
        "vape": "vape_device",
        "e-cigarette": "vape_device",
    }
    _LIQUID_IDS = {"shampoo_120ml", "facial_cleanser_80ml"}
    _POWER_BANK_IDS = {"power_bank_20000", "power_bank_120wh"}
    _MED_IDS = {"controlled_painkiller"}
    _VAPE_IDS = {"vape_device"}
    _DRONE_COMPONENTS = {
        "drone_dji_mini": {
            "component_id": "comp_drone_mini_battery_18wh",
            "name": "Drone Intelligent Flight Battery (18.9Wh)",
            "reg_category": "lithium_battery",
            "qty": 1,
            "unit_value": 18.9,
            "removable": True,
        }
    }

    def __init__(self) -> None:
        self._itinerary: dict[str, Any] = {}
        self._bags: dict[str, dict[str, Any]] = {}
        self._packed: list[dict[str, Any]] = []
        self._learned_rules: list[dict[str, Any]] = []
        self._unit_seq = 0

    def reset_session(self) -> None:
        self._itinerary = {}
        self._bags = {}
        self._packed = []
        self._unit_seq = 0

    def cleanup_learned_rules(self) -> None:
        self._learned_rules = []

    def verify_session_reset(self, expect_learned: bool = True) -> list[str]:
        if self._itinerary or self._bags or self._packed:
            return ["Expected mock session state to be cleared after reset_session"]
        if expect_learned and not self._learned_rules:
            return ["Expected learned rules to be preserved after reset_session"]
        return []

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
        self._packed = []
        created: list[dict[str, Any]] = []
        for item in items:
            item_id = item.get("item_id")
            qty = int(item.get("qty", 1))
            if item_id in self._DRONE_COMPONENTS:
                for _ in range(qty):
                    self._unit_seq += 1
                    pu_id = f"{traveler['id']}_pu_{self._unit_seq}"
                    comp = dict(self._DRONE_COMPONENTS[item_id])
                    self._packed.append(
                        {
                            "packed_unit_id": pu_id,
                            "bag_id": item["bag_id"],
                            "item_id": item_id,
                            "unresolved_query": None,
                            "qty": 1,
                            "unit_value": None,
                            "attached_components": [comp],
                        }
                    )
                    created.append(
                        {
                            "packed_unit_id": pu_id,
                            "bag_id": item["bag_id"],
                            "item_id": item_id,
                            "qty": 1,
                        }
                    )
            else:
                self._unit_seq += 1
                pu_id = f"{traveler['id']}_pu_{self._unit_seq}"
                entry = dict(item)
                entry["packed_unit_id"] = pu_id
                self._packed.append(entry)
                created.append(
                    {
                        "packed_unit_id": pu_id,
                        "bag_id": item["bag_id"],
                        "item_id": item_id,
                        "qty": qty,
                    }
                )
        return {
            "status": "ok",
            "itinerary_id": itinerary["id"],
            "traveler_id": traveler["id"],
            "bags_created": len(bags),
            "packed_units_created": created,
        }

    def apply_split_pack(
        self,
        mode: str,
        packed_unit_id: str,
        target_bag_id: str,
        component_id: str | None = None,
        split_qty: int | None = None,
    ) -> dict[str, Any]:
        if target_bag_id not in self._bags:
            return {"status": "error", "error": f"Unknown target_bag_id {target_bag_id}"}
        target_unit = next(
            (u for u in self._packed if u.get("packed_unit_id") == packed_unit_id),
            None,
        )
        if target_unit is None:
            return {"status": "error", "error": f"Unknown packed_unit_id {packed_unit_id}"}

        if mode == "move":
            target_unit["bag_id"] = target_bag_id
            return {
                "status": "ok",
                "mode": "move",
                "packed_unit_id": packed_unit_id,
                "target_bag_id": target_bag_id,
            }

        sq = int(split_qty or 1)
        for comp in target_unit.get("attached_components", []):
            if comp["component_id"] == component_id:
                if not comp.get("removable", True):
                    return {"status": "error", "error": "Component not removable"}
                if sq < 1 or sq > comp["qty"]:
                    return {"status": "error", "error": "Invalid split_qty"}
                comp["qty"] -= sq
                self._unit_seq += 1
                child_id = f"{packed_unit_id}_sub_{self._unit_seq}"
                self._packed.append(
                    {
                        "packed_unit_id": child_id,
                        "bag_id": target_bag_id,
                        "item_id": None,
                        "component_id": component_id,
                        "name": comp["name"],
                        "reg_category": comp["reg_category"],
                        "qty": sq,
                        "unit_value": comp["unit_value"],
                        "battery_state": "detached",
                    }
                )
                return {
                    "status": "ok",
                    "mode": "split",
                    "packed_unit_id": packed_unit_id,
                    "target_bag_id": target_bag_id,
                    "child_packed_unit_id": child_id,
                    "component_id": component_id,
                    "split_qty": sq,
                    "remaining_qty": comp["qty"],
                }
        return {"status": "error", "error": f"Component {component_id} not found"}

    def register_rule_with_evidence(
        self,
        evidence: dict[str, Any],
        verify: bool = False,
        rule_spec: dict[str, Any] | None = None,
        item_spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ev_id = f"ev_mock_{len(self._learned_rules) + 1}"
        rule_id = f"rule_mock_{len(self._learned_rules) + 1}"
        if rule_spec is not None:
            self._learned_rules.append(
                {
                    "rule_id": rule_id,
                    "verify": bool(verify),
                    "override_mode": "exception" if verify else None,
                    "evidence": {
                        "evidence_id": ev_id,
                        "source_url": evidence["source_url"],
                        "quote": evidence["quote"],
                    },
                    "rule_spec": dict(rule_spec),
                }
            )
        return {
            "status": "ok",
            "evidence_id": ev_id,
            "verified": bool(verify),
            "override_mode": "exception" if verify else None,
            "created_rule_id": rule_id if rule_spec else None,
            "created_item_id": None,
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

        # Collect exposures (atomic + detached components + remaining attached components)
        exposures: list[dict[str, Any]] = []
        for item in self._packed:
            bag_type = self._bags[item["bag_id"]]["bag_type"]
            if item.get("attached_components") is not None:
                for comp in item["attached_components"]:
                    if comp["qty"] > 0:
                        exposures.append(
                            {
                                "packed_unit_id": item["packed_unit_id"],
                                "bag_id": item["bag_id"],
                                "bag_type": bag_type,
                                "item_id": item.get("item_id"),
                                "component_id": comp["component_id"],
                                "name": comp["name"],
                                "reg_category": comp["reg_category"],
                                "qty": comp["qty"],
                                "unit_value": comp["unit_value"],
                                "battery_state": comp.get("battery_state", "installed"),
                                "unresolved_query": None,
                            }
                        )
            else:
                item_id = item.get("item_id")
                reg_cat = item.get("reg_category")
                if not reg_cat:
                    if item_id in self._LIQUID_IDS:
                        reg_cat = "liquid_aerosol_gel"
                    elif item_id in self._POWER_BANK_IDS:
                        reg_cat = "lithium_battery"
                    elif item_id in self._MED_IDS:
                        reg_cat = "controlled_medication"
                    elif item_id in self._VAPE_IDS:
                        reg_cat = "e_cigarette"
                exposures.append(
                    {
                        "packed_unit_id": item.get("packed_unit_id"),
                        "bag_id": item["bag_id"],
                        "bag_type": bag_type,
                        "item_id": item_id,
                        "component_id": item.get("component_id"),
                        "name": item.get("name"),
                        "reg_category": reg_cat,
                        "qty": int(item.get("qty", 1)),
                        "unit_value": item.get("unit_value"),
                        "battery_state": item.get("battery_state") or ("spare" if item_id in self._POWER_BANK_IDS else None),
                        "unresolved_query": item.get("unresolved_query"),
                    }
                )

        # Aggregate carry-on liquids
        carry_on_liquid_totals: dict[str, float] = defaultdict(float)
        for exp in exposures:
            if exp["reg_category"] == "liquid_aerosol_gel" and exp["bag_type"] == "carry_on":
                carry_on_liquid_totals[exp["bag_id"]] += (
                    float(exp["qty"]) * float(exp.get("unit_value") or 0)
                )

        airlines = {leg.get("airline") for leg in legs if leg.get("airline")}
        airports = {leg.get("origin") for leg in legs} | {leg.get("destination") for leg in legs}
        countries = {self._AIRPORT_COUNTRY.get(ap, ap) for ap in airports}
        blocs = {self._COUNTRY_BLOC[c] for c in countries if c in self._COUNTRY_BLOC}
        all_jurisdictions = airlines | airports | countries | blocs

        advisories: list[dict[str, Any]] = []
        for lr in self._learned_rules:
            if not lr["verify"]:
                advisories.append(
                    {
                        "action": "ADVISORY",
                        "rule_id": lr["rule_id"],
                        "source": "agent_learned",
                        "notes": lr["rule_spec"].get("notes"),
                        "evidence": lr["evidence"],
                    }
                )

        aggregation_violations: list[dict[str, Any]] = []
        for bag_id, total_ml in carry_on_liquid_totals.items():
            if total_ml > 1000.0:
                aggregation_violations.append(
                    {
                        "agg_scope": "per_leg_bag",
                        "reg_category": "liquid_aerosol_gel",
                        "placement": "carry_on",
                        "bag_id": bag_id,
                        "total_val": total_ml,
                        "max_agg_val": 1000.0,
                        "action": "ban",
                        "notes": f"Aggregate liquid_aerosol_gel value {total_ml:g} exceeds per_leg_bag limit 1000.0.",
                    }
                )
        for lr in self._learned_rules:
            if lr["verify"]:
                rs = lr["rule_spec"]
                if rs.get("agg_scope") == "per_trip" and rs.get("max_agg_val") is not None:
                    total_val = sum(
                        float(e["qty"]) * float(e.get("unit_value") or 0)
                        for e in exposures
                        if e["reg_category"] == rs["reg_category"]
                        and e["bag_type"] == rs["placement"]
                    )
                    if total_val > float(rs["max_agg_val"]):
                        aggregation_violations.append(
                            {
                                "agg_scope": "per_trip",
                                "reg_category": rs["reg_category"],
                                "placement": rs["placement"],
                                "total_val": total_val,
                                "max_agg_val": rs["max_agg_val"],
                                "action": "ban",
                                "notes": f"Aggregate value {total_val:g} exceeds per_trip limit {rs['max_agg_val']}.",
                            }
                        )

        decisions: list[dict[str, Any]] = []
        for exp in exposures:
            bag_type = exp["bag_type"]
            item_id = exp["item_id"]
            component_id = exp["component_id"]
            reg_cat = exp["reg_category"]
            unresolved_q = exp["unresolved_query"]
            val = exp["unit_value"]

            if unresolved_q or (not item_id and not component_id):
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
                        "evidence": [],
                    }
                )
                continue

            # Check verified learned exception rules first
            matched_exception = None
            for lr in self._learned_rules:
                if not lr["verify"]:
                    continue
                rs = lr["rule_spec"]
                if (
                    rs["jurisdiction_code"] in all_jurisdictions
                    and rs["reg_category"] == reg_cat
                    and rs["placement"] == bag_type
                ):
                    if rs.get("is_catch_all") or (
                        val is not None
                        and (rs.get("min_val") is None or float(val) > float(rs["min_val"]))
                        and (rs.get("max_val") is None or float(val) <= float(rs["max_val"]))
                    ):
                        matched_exception = lr
                        break

            if matched_exception is not None:
                rs = matched_exception["rule_spec"]
                act = rs["action"]
                if any(
                    v["reg_category"] == reg_cat and v["placement"] == bag_type
                    for v in aggregation_violations
                ):
                    act = "ban"
                decisions.append(
                    {
                        "item_id": item_id,
                        "component_id": component_id,
                        "name": exp.get("name"),
                        "bag_type": bag_type,
                        "placement": bag_type,
                        "action": act,
                        "source": "agent_learned",
                        "agg_scope": rs.get("agg_scope"),
                        "override_mode": "exception",
                        "reason": rs.get("notes") or "Matched verified learned exception.",
                        "evidence": [matched_exception["evidence"]],
                    }
                )
                continue

            if reg_cat == "liquid_aerosol_gel":
                if bag_type == "carry_on":
                    if val is not None and val > 100:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "ban",
                                "source": "IATA",
                                "agg_scope": "per_leg_bag",
                                "reason": "Carry-on liquid container exceeds 100ml limit.",
                                "evidence": [],
                            }
                        )
                    elif carry_on_liquid_totals[exp["bag_id"]] > 1000:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "ban",
                                "source": "IATA",
                                "agg_scope": "per_leg_bag",
                                "reason": "Total carry-on liquids exceed 1000ml per_leg_bag limit.",
                                "evidence": [],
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
                                "agg_scope": "per_leg_bag",
                                "reason": "Within carry-on liquid limits.",
                                "evidence": [],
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
                            "agg_scope": "per_leg_bag",
                            "reason": "Liquids allowed in checked baggage.",
                            "evidence": [],
                        }
                    )
            elif reg_cat == "lithium_battery":
                wh = float(val or 0)
                bstate = exp.get("battery_state")
                if bstate not in {"installed", "spare", "detached"}:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "VERIFY_OFFICIAL_PORTAL",
                            "source": "VERIFY_OFFICIAL_PORTAL",
                            "reason": "Battery state is unknown; verify the applicable rule.",
                            "evidence": [],
                        }
                    )
                    continue
                if bag_type == "checked":
                    if bstate == "installed":
                        decisions.append(
                            {
                                "item_id": item_id,
                                "component_id": component_id,
                                "name": exp.get("name"),
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "VERIFY_OFFICIAL_PORTAL",
                                "source": "VERIFY_OFFICIAL_PORTAL",
                                "agg_scope": "per_leg_bag",
                                "reason": "No primary-source rule for installed lithium battery in checked baggage; verify official portal.",
                                "evidence": [],
                            }
                        )
                    else:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "component_id": component_id,
                                "name": exp.get("name"),
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "ban",
                                "source": "IATA",
                                "agg_scope": "per_leg_bag",
                                "reason": "Spare lithium batteries banned in checked baggage.",
                                "evidence": [],
                            }
                        )
                elif wh <= 100:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "component_id": component_id,
                            "name": exp.get("name"),
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "allow",
                            "source": "IATA",
                            "agg_scope": "per_leg_person",
                            "reason": "Lithium battery <=100Wh allowed via IATA baseline.",
                            "evidence": [],
                        }
                    )
                elif wh <= 160:
                    src = "SG" if "SQ" in airlines else ("CAAC" if "CA" in airlines else "IATA")
                    decisions.append(
                        {
                            "item_id": item_id,
                            "component_id": component_id,
                            "name": exp.get("name"),
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "airline_approval",
                            "source": src,
                            "agg_scope": "per_leg_person",
                            "reason": "Lithium battery 100-160Wh requires airline approval.",
                            "evidence": [],
                        }
                    )
                else:
                    decisions.append(
                        {
                            "item_id": item_id,
                            "component_id": component_id,
                            "name": exp.get("name"),
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "ban",
                            "source": "IATA",
                            "agg_scope": "per_leg_person",
                            "reason": "Lithium battery >160Wh is banned.",
                            "evidence": [],
                        }
                    )
            elif reg_cat == "controlled_medication":
                if "EU" in blocs:
                    src = "EU"
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "pre_approval_required",
                            "source": src,
                            "agg_scope": "per_customs_entry",
                            "reason": f"Controlled medication requires pre-approval for {src} customs.",
                            "evidence": [],
                        }
                    )
                else:
                    if "SG" in customs_countries:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "pre_approval_required",
                                "source": "SG",
                                "agg_scope": "per_customs_entry",
                                "reason": "Controlled medication requires pre-approval for SG customs.",
                                "evidence": [],
                            }
                        )
                    if "UK" in customs_countries:
                        if bag_type == "checked":
                            decisions.append(
                                {
                                    "item_id": item_id,
                                    "bag_type": bag_type,
                                    "placement": bag_type,
                                    "action": "ban",
                                    "source": "UK",
                                    "agg_scope": "per_customs_entry",
                                    "reason": "Controlled drugs must be carried in hand luggage (carry-on), not checked baggage.",
                                    "evidence": [],
                                }
                            )
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "VERIFY_OFFICIAL_PORTAL",
                                "source": "UK",
                                "agg_scope": "per_customs_entry",
                                "reason": "UK controlled medication verification required (supply_days / drug_schedule / residency_status).",
                                "evidence": [],
                            }
                        )
                    if "SG" not in customs_countries and "UK" not in customs_countries:
                        decisions.append(
                            {
                                "item_id": item_id,
                                "bag_type": bag_type,
                                "placement": bag_type,
                                "action": "pre_approval_required",
                                "source": "IATA",
                                "agg_scope": "per_customs_entry",
                                "reason": "Controlled medication requires pre-approval for IATA customs.",
                                "evidence": [],
                            }
                        )
            elif reg_cat == "e_cigarette":
                if bag_type == "checked" or "SG" in customs_countries:
                    src = "SG" if "SG" in customs_countries else "IATA"
                    decisions.append(
                        {
                            "item_id": item_id,
                            "bag_type": bag_type,
                            "placement": bag_type,
                            "action": "ban",
                            "source": src,
                            "agg_scope": "per_leg_person",
                            "reason": "E-cigarettes prohibited.",
                            "evidence": [],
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
                            "agg_scope": "per_leg_person",
                            "reason": "E-cigarettes allowed in carry-on.",
                            "evidence": [],
                        }
                    )

        all_actions = [d["action"] for d in decisions]
        all_actions.extend(v["action"] for v in aggregation_violations)
        severity = {
            "allow": 1,
            "airline_approval": 2,
            "pre_approval_required": 3,
            "ban": 4,
            "VERIFY_OFFICIAL_PORTAL": 5,
        }
        overall_action = (
            max(all_actions, key=lambda a: severity.get(a, 0)) if all_actions else "allow"
        )

        return {
            "itinerary_id": itinerary_id,
            "traveler_id": traveler_id,
            "overall_action": overall_action,
            "decisions": decisions,
            "triggered_scopes": triggered_scopes,
            "aggregation_violations": aggregation_violations,
            "advisories": advisories,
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


def _setup_case_trip(
    adapter: EngineAdapter,
    itinerary: dict[str, Any],
    traveler: dict[str, Any],
    bags: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> tuple[str, str, list[dict[str, Any]], dict[str, set[str]]]:
    raw_items = [
        {
            "item_query": item["item_query"],
            "qty": item["qty"],
            "unit_value": item["unit_value"],
            "bag_id": item["bag_id"],
        }
        for item in items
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
    setup_out = adapter.setup_trip_baggage(
        itinerary=itinerary,
        traveler=traveler,
        bags=bags,
        items=packed_items,
    )
    packed_units_created = list(setup_out.get("packed_units_created", []))
    return (
        str(itinerary["id"]),
        str(traveler["id"]),
        packed_units_created,
        query_item_ids,
    )


def _find_packed_unit_id(
    packed_units_created: list[dict[str, Any]],
    query_item_ids: dict[str, set[str]],
    item_query: str,
    item_index: int = 0,
) -> str | None:
    q_norm = item_query.strip().lower()
    target_ids = query_item_ids.get(q_norm, set())
    matches = [
        pu
        for pu in packed_units_created
        if pu.get("item_id") in target_ids
    ]
    if 0 <= item_index < len(matches):
        return str(matches[item_index]["packed_unit_id"])
    return None


def run_eval(
    cases_path: str | Path = "data/eval_cases.json",
    adapter: EngineAdapter | None = None,
    db_path: str | Path | None = None,
    use_mock: bool = False,
) -> EvalMetrics:
    """Load cases, run the compliance & mutation pipeline per case, and compute metrics."""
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
            if hasattr(adapter, "cleanup_learned_rules"):
                adapter.cleanup_learned_rules()

            traveler = case.get(
                "traveler",
                {"id": f"traveler_{case['case_id']}", "name": "Eval Traveler"},
            )
            action_errors: list[str] = []
            has_learned_rule = False
            query_item_ids: dict[str, set[str]] = {}
            try:
                itin_id, trav_id, packed_units, query_item_ids = _setup_case_trip(
                    adapter,
                    itinerary=case["itinerary"],
                    traveler=traveler,
                    bags=case["bags"],
                    items=case["items"],
                )

                for act in case.get("actions", []):
                    atype = act["type"]
                    if atype == "apply_split_pack":
                        pu_id = act.get("packed_unit_id") or _find_packed_unit_id(
                            packed_units,
                            query_item_ids,
                            act["item_query"],
                            int(act.get("item_index", 0)),
                        )
                        if not pu_id:
                            action_errors.append(
                                f"Could not resolve packed_unit_id for item_query='{act['item_query']}' index={act.get('item_index', 0)}"
                            )
                            continue
                        sp_out = adapter.apply_split_pack(
                            mode=act["mode"],
                            packed_unit_id=pu_id,
                            target_bag_id=act["target_bag_id"],
                            component_id=act.get("component_id"),
                            split_qty=act.get("split_qty"),
                        )
                        if sp_out.get("status") != "ok":
                            action_errors.append(
                                f"apply_split_pack({act['mode']}) failed: {sp_out.get('error', sp_out)}"
                            )
                    elif atype == "register_rule_with_evidence":
                        adapter.register_rule_with_evidence(
                            evidence=act["evidence"],
                            verify=bool(act["verify"]),
                            rule_spec=act.get("rule_spec"),
                            item_spec=act.get("item_spec"),
                        )
                        has_learned_rule = True
                    elif atype == "reset_session":
                        adapter.reset_session()
                        query_item_ids = {}
                        if hasattr(adapter, "verify_session_reset"):
                            action_errors.extend(
                                adapter.verify_session_reset(expect_learned=has_learned_rule)
                            )
                        then_setup = act.get("then_setup")
                        if then_setup:
                            next_traveler = then_setup.get("traveler", traveler)
                            itin_id, trav_id, packed_units, query_item_ids = _setup_case_trip(
                                adapter,
                                itinerary=then_setup["itinerary"],
                                traveler=next_traveler,
                                bags=then_setup["bags"],
                                items=then_setup["items"],
                            )

                compliance = adapter.check_itinerary_compliance(
                    itinerary_id=itin_id,
                    traveler_id=trav_id,
                )
            except Exception as exc:
                action_errors.append(f"Case execution error: {exc}")
                compliance = {"decisions": [], "triggered_scopes": []}

            duration_ms = (time.perf_counter() - case_start) * 1000.0
            results.append(
                evaluate_case_output(
                    case,
                    compliance,
                    duration_ms=duration_ms,
                    query_item_ids=query_item_ids,
                    action_errors=action_errors,
                )
            )
    finally:
        if hasattr(adapter, "cleanup_learned_rules"):
            adapter.cleanup_learned_rules()
        if own_adapter and hasattr(adapter, "close"):
            adapter.close()

    elapsed = time.perf_counter() - suite_start
    return compute_metrics(results, elapsed_seconds=elapsed)


def format_report(metrics: EvalMetrics) -> str:
    """Format a human-readable structured summary and failure diagnostics."""
    gate_label = (
        f"Day 2 Gate Status  : {'PASS' if metrics.meets_day2_gate else 'FAIL'}"
        if metrics.total_cases >= 20
        else f"Day 1 Gate Status  : {'PASS' if metrics.meets_day1_gate else 'FAIL'}"
    )
    lines = [
        "=== PackSafe Evaluation Report ===",
        f"Cases Passed       : {metrics.passed_cases}/{metrics.total_cases} ({metrics.pass_rate * 100:.1f}%)",
        f"False Negative Rate: {metrics.false_negatives}/{metrics.hazard_cases} ({metrics.false_negative_rate * 100:.1f}%)",
        f"False Positive Rate: {metrics.false_positive_rate * 100:.1f}% ({metrics.false_positives} false positives)",
        f"Source Traceability: {metrics.source_traceable_cases}/{metrics.total_cases} ({metrics.source_traceability_rate * 100:.1f}%)",
        f"Scope Matrix Match : {metrics.scope_matched_cases}/{metrics.total_cases} ({metrics.scope_match_rate * 100:.1f}%)",
        f"Elapsed Time       : {metrics.elapsed_seconds:.3f}s",
        gate_label,
        "",
        "--- Per-Case Breakdown ---",
    ]
    for res in metrics.results:
        status = "PASS" if res.passed else "FAIL"
        lines.append(f"[{status}] {res.case_id}: {res.title} ({res.duration_ms:.1f}ms)")
        for diag in res.diagnostics:
            lines.append(f"       - {diag}")
    return "\n".join(lines)
