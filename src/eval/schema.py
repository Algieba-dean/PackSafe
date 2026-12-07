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
VALID_ACTION_TYPES = frozenset(
    {"apply_split_pack", "register_rule_with_evidence", "reset_session"}
)
VALID_SPLIT_MODES = frozenset({"split", "move"})
VALID_ENFORCES_SCOPES = frozenset({"security_airside", "customs_landside", "all"})
VALID_AGG_SCOPES = frozenset(
    {"per_leg_bag", "per_leg_person", "per_customs_entry", "per_trip"}
)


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


def _validate_itinerary(itinerary: Any, ctx: str) -> None:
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


def _validate_bags(bags: Any, ctx: str) -> set[str]:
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
    return bag_ids


def _validate_items(items: Any, bag_ids: set[str], ctx: str) -> None:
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

    _validate_itinerary(case["itinerary"], ctx)
    bag_ids = _validate_bags(case["bags"], ctx)
    _validate_items(case["items"], bag_ids, ctx)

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
        if "agg_scope" in dec and dec["agg_scope"] is not None:
            if dec["agg_scope"] not in VALID_AGG_SCOPES:
                raise EvalSchemaError(
                    f"{dctx}.agg_scope: invalid '{dec['agg_scope']}'"
                )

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

    # Validate optional Day 2 multi-step actions
    if "actions" in case and case["actions"] is not None:
        actions = case["actions"]
        if not isinstance(actions, list):
            raise EvalSchemaError(f"{ctx}.actions: must be a list")
        for act_idx, act in enumerate(actions):
            actx = f"{ctx}.actions[{act_idx}]"
            if not isinstance(act, dict):
                raise EvalSchemaError(f"{actx}: must be an object")
            _require_keys(act, ("type",), actx)
            atype = act["type"]
            if atype not in VALID_ACTION_TYPES:
                raise EvalSchemaError(f"{actx}.type: invalid '{atype}'")
            if atype == "apply_split_pack":
                _require_keys(act, ("mode", "item_query", "target_bag_id"), actx)
                if act["mode"] not in VALID_SPLIT_MODES:
                    raise EvalSchemaError(f"{actx}.mode: invalid '{act['mode']}'")
                _validate_non_empty_str(act["item_query"], f"{actx}.item_query")
                _validate_non_empty_str(act["target_bag_id"], f"{actx}.target_bag_id")
                if act["mode"] == "split":
                    _require_keys(act, ("component_id",), actx)
                    _validate_non_empty_str(
                        act["component_id"], f"{actx}.component_id"
                    )
                    sq = act.get("split_qty", 1)
                    if not isinstance(sq, int) or sq < 1:
                        raise EvalSchemaError(
                            f"{actx}.split_qty: must be an integer >= 1"
                        )
            elif atype == "register_rule_with_evidence":
                _require_keys(act, ("evidence", "verify"), actx)
                if not isinstance(act["verify"], bool):
                    raise EvalSchemaError(f"{actx}.verify: must be a boolean")
                ev = act["evidence"]
                if not isinstance(ev, dict):
                    raise EvalSchemaError(f"{actx}.evidence: must be an object")
                _require_keys(ev, ("source_url", "quote"), f"{actx}.evidence")
                _validate_non_empty_str(ev["source_url"], f"{actx}.evidence.source_url")
                _validate_non_empty_str(ev["quote"], f"{actx}.evidence.quote")
                if act.get("rule_spec") is None and act.get("item_spec") is None:
                    raise EvalSchemaError(
                        f"{actx}: must provide at least one of 'rule_spec' or 'item_spec'"
                    )
                if act.get("rule_spec") is not None:
                    rs = act["rule_spec"]
                    rctx = f"{actx}.rule_spec"
                    if not isinstance(rs, dict):
                        raise EvalSchemaError(f"{rctx}: must be an object")
                    _require_keys(
                        rs,
                        (
                            "jurisdiction_code",
                            "enforces_scope",
                            "reg_category",
                            "placement",
                            "agg_scope",
                            "action",
                        ),
                        rctx,
                    )
                    if rs["enforces_scope"] not in VALID_ENFORCES_SCOPES:
                        raise EvalSchemaError(
                            f"{rctx}.enforces_scope: invalid '{rs['enforces_scope']}'"
                        )
                    if rs["placement"] not in VALID_BAG_TYPES:
                        raise EvalSchemaError(
                            f"{rctx}.placement: invalid '{rs['placement']}'"
                        )
                    if rs["agg_scope"] not in VALID_AGG_SCOPES:
                        raise EvalSchemaError(
                            f"{rctx}.agg_scope: invalid '{rs['agg_scope']}'"
                        )
                    if rs["action"] not in VALID_ACTIONS:
                        raise EvalSchemaError(
                            f"{rctx}.action: invalid '{rs['action']}'"
                        )
            elif atype == "reset_session":
                if "then_setup" in act and act["then_setup"] is not None:
                    ts = act["then_setup"]
                    tctx = f"{actx}.then_setup"
                    if not isinstance(ts, dict):
                        raise EvalSchemaError(f"{tctx}: must be an object")
                    _require_keys(ts, ("itinerary", "bags", "items"), tctx)
                    _validate_itinerary(ts["itinerary"], tctx)
                    ts_bag_ids = _validate_bags(ts["bags"], tctx)
                    _validate_items(ts["items"], ts_bag_ids, tctx)

    # Validate optional expected_absent_decisions
    if "expected_absent_decisions" in case and case["expected_absent_decisions"] is not None:
        absent = case["expected_absent_decisions"]
        if not isinstance(absent, list):
            raise EvalSchemaError(f"{ctx}.expected_absent_decisions: must be a list")
        for idx_a, ab in enumerate(absent):
            actx = f"{ctx}.expected_absent_decisions[{idx_a}]"
            if not isinstance(ab, dict):
                raise EvalSchemaError(f"{actx}: must be an object")
            _require_keys(ab, ("bag_type", "action"), actx)
            if ab["bag_type"] not in VALID_BAG_TYPES:
                raise EvalSchemaError(f"{actx}.bag_type: invalid '{ab['bag_type']}'")
            if ab["action"] not in VALID_ACTIONS:
                raise EvalSchemaError(f"{actx}.action: invalid '{ab['action']}'")

    # Validate optional expected_advisories
    if "expected_advisories" in case and case["expected_advisories"] is not None:
        advs = case["expected_advisories"]
        if not isinstance(advs, list):
            raise EvalSchemaError(f"{ctx}.expected_advisories: must be a list")
        for idx_v, adv in enumerate(advs):
            vctx = f"{ctx}.expected_advisories[{idx_v}]"
            if not isinstance(adv, dict):
                raise EvalSchemaError(f"{vctx}: must be an object")
            _require_keys(adv, ("action",), vctx)
            _validate_non_empty_str(adv["action"], f"{vctx}.action")

    # Validate optional expected_agg_scopes
    if "expected_agg_scopes" in case and case["expected_agg_scopes"] is not None:
        aggs = case["expected_agg_scopes"]
        if not isinstance(aggs, list):
            raise EvalSchemaError(f"{ctx}.expected_agg_scopes: must be a list")
        for ag_idx, ag in enumerate(aggs):
            if ag not in VALID_AGG_SCOPES:
                raise EvalSchemaError(
                    f"{ctx}.expected_agg_scopes[{ag_idx}]: invalid '{ag}'"
                )

    # Validate optional expected_overall_action
    if "expected_overall_action" in case and case["expected_overall_action"] is not None:
        if case["expected_overall_action"] not in VALID_ACTIONS:
            raise EvalSchemaError(
                f"{ctx}.expected_overall_action: invalid '{case['expected_overall_action']}'"
            )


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
