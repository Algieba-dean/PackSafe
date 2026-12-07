"""Schema validation for PackSafe evaluation cases (data/eval_cases.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

VALID_BAG_TYPES = frozenset({"carry_on", "checked"})
VALID_TRANSIT_MODES = frozenset({"airside", "landside"})
VALID_ACTIONS = frozenset(
    {
        "allow",
        "airline_approval",
        "pre_approval_required",
        "ban",
        "VERIFY_OFFICIAL_PORTAL",
    }
)
VALID_SCOPES = frozenset({"security_airside", "customs_landside"})


class EvalSchemaError(ValueError):
    """Raised when eval_cases.json fails schema validation."""


def _require_keys(obj: dict[str, Any], keys: tuple[str, ...], ctx: str) -> None:
    for key in keys:
        if key not in obj:
            raise EvalSchemaError(f"{ctx}: missing required key '{key}'")


def _validate_non_empty_str(val: Any, ctx: str) -> str:
    if not isinstance(val, str) or not val.strip():
        raise EvalSchemaError(f"{ctx}: must be a non-empty string")
    return val


def validate_case(case: Any, index: int) -> None:
    """Validate a single evaluation case dictionary."""
    ctx = f"cases[{index}]"
    if not isinstance(case, dict):
        raise EvalSchemaError(f"{ctx}: must be an object")

    _require_keys(
        case,
        (
            "case_id",
            "description",
            "itinerary",
            "bags",
            "items",
            "expected_decisions",
            "expected_triggered_scopes",
            "expected_source",
        ),
        ctx,
    )

    case_id = _validate_non_empty_str(case["case_id"], f"{ctx}.case_id")
    ctx = f"cases[{index}]({case_id})"
    _validate_non_empty_str(case["description"], f"{ctx}.description")

    # Validate itinerary
    itinerary = case["itinerary"]
    if not isinstance(itinerary, dict):
        raise EvalSchemaError(f"{ctx}.itinerary: must be an object")
    _require_keys(itinerary, ("id", "name", "legs"), f"{ctx}.itinerary")
    _validate_non_empty_str(itinerary["id"], f"{ctx}.itinerary.id")
    _validate_non_empty_str(itinerary["name"], f"{ctx}.itinerary.name")

    legs = itinerary["legs"]
    if not isinstance(legs, list) or not legs:
        raise EvalSchemaError(f"{ctx}.itinerary.legs: must be a non-empty list")
    for leg_idx, leg in enumerate(legs):
        lctx = f"{ctx}.itinerary.legs[{leg_idx}]"
        if not isinstance(leg, dict):
            raise EvalSchemaError(f"{lctx}: must be an object")
        _require_keys(
            leg, ("leg_order", "flight_no", "origin", "destination", "airline"), lctx
        )
        if not isinstance(leg["leg_order"], int) or leg["leg_order"] < 1:
            raise EvalSchemaError(f"{lctx}.leg_order: must be a positive integer")
        _validate_non_empty_str(leg["flight_no"], f"{lctx}.flight_no")
        _validate_non_empty_str(leg["origin"], f"{lctx}.origin")
        _validate_non_empty_str(leg["destination"], f"{lctx}.destination")
        _validate_non_empty_str(leg["airline"], f"{lctx}.airline")
        if "transit_to_next" in leg and leg["transit_to_next"] is not None:
            transit = leg["transit_to_next"]
            if not isinstance(transit, dict):
                raise EvalSchemaError(f"{lctx}.transit_to_next: must be an object")
            _require_keys(
                transit, ("mode", "recheck_baggage"), f"{lctx}.transit_to_next"
            )
            if transit["mode"] not in VALID_TRANSIT_MODES:
                raise EvalSchemaError(
                    f"{lctx}.transit_to_next.mode: invalid '{transit['mode']}'"
                )
            if not isinstance(transit["recheck_baggage"], bool):
                raise EvalSchemaError(
                    f"{lctx}.transit_to_next.recheck_baggage: must be a boolean"
                )

    # Validate bags
    bags = case["bags"]
    if not isinstance(bags, list) or not bags:
        raise EvalSchemaError(f"{ctx}.bags: must be a non-empty list")
    bag_ids: set[str] = set()
    for bag_idx, bag in enumerate(bags):
        bctx = f"{ctx}.bags[{bag_idx}]"
        if not isinstance(bag, dict):
            raise EvalSchemaError(f"{bctx}: must be an object")
        _require_keys(bag, ("id", "bag_type"), bctx)
        bid = _validate_non_empty_str(bag["id"], f"{bctx}.id")
        if bid in bag_ids:
            raise EvalSchemaError(f"{bctx}.id: duplicate bag id '{bid}'")
        bag_ids.add(bid)
        if bag["bag_type"] not in VALID_BAG_TYPES:
            raise EvalSchemaError(
                f"{bctx}.bag_type: invalid '{bag['bag_type']}'"
            )

    # Validate items
    items = case["items"]
    if not isinstance(items, list) or not items:
        raise EvalSchemaError(f"{ctx}.items: must be a non-empty list")
    for item_idx, item in enumerate(items):
        ictx = f"{ctx}.items[{item_idx}]"
        if not isinstance(item, dict):
            raise EvalSchemaError(f"{ictx}: must be an object")
        _require_keys(item, ("item_query", "qty", "unit_value", "bag_id"), ictx)
        _validate_non_empty_str(item["item_query"], f"{ictx}.item_query")
        if not isinstance(item["qty"], int) or item["qty"] < 1:
            raise EvalSchemaError(f"{ictx}.qty: must be an integer >= 1")
        if item["unit_value"] is not None and not isinstance(
            item["unit_value"], (int, float)
        ):
            raise EvalSchemaError(f"{ictx}.unit_value: must be number or null")
        if item["bag_id"] not in bag_ids:
            raise EvalSchemaError(
                f"{ictx}.bag_id: '{item['bag_id']}' does not match any bag in bags"
            )

    # Validate expected_decisions
    decisions = case["expected_decisions"]
    if not isinstance(decisions, list) or not decisions:
        raise EvalSchemaError(f"{ctx}.expected_decisions: must be a non-empty list")
    for dec_idx, dec in enumerate(decisions):
        dctx = f"{ctx}.expected_decisions[{dec_idx}]"
        if not isinstance(dec, dict):
            raise EvalSchemaError(f"{dctx}: must be an object")
        _require_keys(dec, ("item_query", "bag_type", "action"), dctx)
        _validate_non_empty_str(dec["item_query"], f"{dctx}.item_query")
        if dec["bag_type"] not in VALID_BAG_TYPES:
            raise EvalSchemaError(f"{dctx}.bag_type: invalid '{dec['bag_type']}'")
        if dec["action"] not in VALID_ACTIONS:
            raise EvalSchemaError(f"{dctx}.action: invalid '{dec['action']}'")

    # Validate expected_triggered_scopes
    scopes = case["expected_triggered_scopes"]
    if not isinstance(scopes, list):
        raise EvalSchemaError(f"{ctx}.expected_triggered_scopes: must be a list")
    for sc_idx, sc in enumerate(scopes):
        sctx = f"{ctx}.expected_triggered_scopes[{sc_idx}]"
        if not isinstance(sc, dict):
            raise EvalSchemaError(f"{sctx}: must be an object")
        _require_keys(sc, ("leg_order", "airport", "bag_type", "scopes"), sctx)
        if not isinstance(sc["leg_order"], int) or sc["leg_order"] < 1:
            raise EvalSchemaError(f"{sctx}.leg_order: must be a positive integer")
        _validate_non_empty_str(sc["airport"], f"{sctx}.airport")
        if sc["bag_type"] not in VALID_BAG_TYPES:
            raise EvalSchemaError(f"{sctx}.bag_type: invalid '{sc['bag_type']}'")
        if not isinstance(sc["scopes"], list):
            raise EvalSchemaError(f"{sctx}.scopes: must be a list")
        for s in sc["scopes"]:
            if s not in VALID_SCOPES:
                raise EvalSchemaError(f"{sctx}.scopes: invalid scope '{s}'")

    # Validate expected_source
    expected_source = case["expected_source"]
    if not isinstance(expected_source, list):
        raise EvalSchemaError(f"{ctx}.expected_source: must be a list")
    for src_idx, src in enumerate(expected_source):
        _validate_non_empty_str(src, f"{ctx}.expected_source[{src_idx}]")


def load_and_validate_cases(path: str | Path) -> list[dict[str, Any]]:
    """Load eval cases from JSON file and validate against the PackSafe schema."""
    file_path = Path(path)
    if not file_path.exists():
        raise EvalSchemaError(f"Evaluation cases file not found: {file_path}")

    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvalSchemaError(f"Invalid JSON in {file_path}: {exc}") from exc

    if isinstance(raw, dict):
        if "cases" not in raw or not isinstance(raw["cases"], list):
            raise EvalSchemaError("Top-level object must contain a 'cases' list")
        cases = raw["cases"]
    elif isinstance(raw, list):
        cases = raw
    else:
        raise EvalSchemaError("Top-level JSON must be an object with 'cases' or a list")

    if not cases:
        raise EvalSchemaError("Evaluation cases list must not be empty")

    seen_ids: set[str] = set()
    for idx, case in enumerate(cases):
        validate_case(case, idx)
        cid = case["case_id"]
        if cid in seen_ids:
            raise EvalSchemaError(f"Duplicate case_id '{cid}'")
        seen_ids.add(cid)

    return cases
