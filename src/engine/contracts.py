"""T0.2 Frozen Graph Schema & 5-Tool MCP JSON Contracts for PackSafe."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

# ---------------------------------------------------------------------------
# Graph Schema Constants
# ---------------------------------------------------------------------------

NODE_LABELS = (
    "Itinerary",
    "FlightLeg",
    "Transit",
    "Jurisdiction",
    "Airport",
    "Country",
    "Bloc",
    "Airline",
    "RegBody",
    "RuleTier",
    "Evidence",
    "Item",
    "Component",
    "RegCategory",
    "Traveler",
    "TravelerBag",
    "PackedUnit",
)

SESSION_NODE_LABELS = (
    "Itinerary",
    "FlightLeg",
    "Transit",
    "Traveler",
    "TravelerBag",
    "PackedUnit",
)

RELATIONSHIP_TYPES = (
    "HAS_LEG",
    "DEPARTS",
    "ARRIVES",
    "OPERATED_BY",
    "CONNECTS_VIA",
    "NEXT_LEG",
    "IN_COUNTRY",
    "IN_BLOC",
    "FOLLOWS_BASELINE",
    "ENFORCES",
    "APPLIES_TO",
    "BACKED_BY",
    "CONTAINS_COMPONENT",
    "TRIGGERS_CATEGORY",
    "TAKES",
    "OWNS",
    "HOLDS",
    "INSTANCE_OF",
    "SUB_UNIT_OF",
)

PLACEMENT_VALUES = ("carry_on", "checked")
AGG_SCOPE_VALUES = ("per_leg_bag", "per_leg_person", "per_customs_entry", "per_trip")
ENFORCES_SCOPE_VALUES = ("security_airside", "customs_landside", "all")
TRANSIT_MODE_VALUES = ("airside", "landside")
SPLIT_PACK_MODES = ("split", "move")

OVERRIDE_MODE_BASELINE = None
OVERRIDE_MODE_EXCEPTION = "exception"
OVERRIDE_MODE_VALUES = (OVERRIDE_MODE_BASELINE, OVERRIDE_MODE_EXCEPTION)

OFFICIAL_SOURCES = ("IATA", "CAAC", "SG", "JP", "EU", "UK", "US")
AGENT_LEARNED_SOURCE = "agent_learned"

ACTION_ALLOW = "allow"
ACTION_DOCUMENTATION_REQUIRED = "documentation_required"
ACTION_AIRLINE_APPROVAL = "airline_approval"
ACTION_PRE_APPROVAL_REQUIRED = "pre_approval_required"
ACTION_BAN = "ban"
ACTION_VERIFY_OFFICIAL_PORTAL = "VERIFY_OFFICIAL_PORTAL"
ACTION_ADVISORY = "ADVISORY"

BATTERY_STATES = ("installed", "detached", "spare", "any")
VALID_UK_RESIDENCY_STATUSES = ("uk_resident", "non_uk_resident")
VALID_UK_DRUG_SCHEDULES = ("schedule_1", "schedule_2", "schedule_3", "schedule_4", "schedule_5", "schedule_2_to_4")
VALID_PRESCRIPTION_ORIGINS = ("uk_prescriber", "foreign_prescriber")

ACTION_SEVERITY: dict[str, int] = {
    ACTION_ALLOW: 1,
    ACTION_DOCUMENTATION_REQUIRED: 2,
    ACTION_AIRLINE_APPROVAL: 3,
    ACTION_PRE_APPROVAL_REQUIRED: 4,
    ACTION_BAN: 5,
    ACTION_VERIFY_OFFICIAL_PORTAL: 6,
}

# ---------------------------------------------------------------------------
# 5-Tool MCP JSON Contracts
# ---------------------------------------------------------------------------


class ItemQueryInput(TypedDict, total=False):
    item_query: str  # required
    qty: int  # default 1
    unit_value: float | None  # optional override (e.g. 120.0 ml or 99.0 Wh)


class ResolvedItemMatch(TypedDict, total=False):
    item_query: str
    status: Literal["resolved", "unresolved"]
    item_id: str | None
    name: str | None
    category: str | None
    qty: int
    unit_value: float | None
    match_method: Literal["exact_id", "exact_name", "exact_alias", "fulltext", "hybrid", "none"]
    score: float
    has_removable_components: bool
    components: list[dict[str, Any]]


class ResolveItemsOutput(TypedDict):
    resolved: list[ResolvedItemMatch]
    unresolved: list[ResolvedItemMatch]


class FlightLegInput(TypedDict, total=False):
    leg_order: int
    flight_no: str
    origin: str  # Airport IATA code, e.g. "PEK"
    destination: str  # Airport IATA code, e.g. "SIN"
    airline: str  # Airline IATA code, e.g. "SQ"
    origin_terminal: str | None  # Explicit security terminal, e.g. "2".
    transit_to_next: dict[str, Any] | None  # {mode: "airside"|"landside", recheck_baggage: bool}


class TransitInput(TypedDict, total=False):
    from_leg_order: int
    to_leg_order: int
    mode: str | None
    recheck_baggage: bool | None
    traveler_enters_country: bool | None
    medication_enters_country: bool | None


class ItineraryInput(TypedDict):
    id: str
    name: str
    legs: list[FlightLegInput]
    transits: list[TransitInput]


class TravelerInput(TypedDict):
    id: str
    name: str


class BagInput(TypedDict):
    id: str
    bag_type: Literal["carry_on", "checked"]


class PackedItemInput(TypedDict, total=False):
    packed_unit_id: str | None
    bag_id: str
    item_id: str | None
    unresolved_query: str | None
    qty: int
    unit_value: float | None
    liquid_profile: str | None
    liquid_container_type: str | None
    liquid_capacity_ml: float | None  # Container capacity, not contents volume.


class SetupTripBaggageOutput(TypedDict):
    status: Literal["ok"]
    itinerary_id: str
    traveler_id: str
    legs_created: int
    transits_created: int
    bags_created: int
    packed_units_created: list[dict[str, Any]]


def normalize_itinerary(itinerary: dict[str, Any]) -> dict[str, Any]:
    """Normalize supported transit representations without modifying caller input."""
    legs = [dict(leg) for leg in itinerary.get("legs", [])]
    if not legs:
        raise ValueError("Itinerary must contain at least one FlightLeg.")
    leg_fields = {
        "leg_order", "flight_no", "origin", "destination", "airline", "origin_terminal",
        "transit_to_next", "transit_mode", "recheck_baggage",
        "traveler_enters_country", "medication_enters_country",
    }
    for index, leg in enumerate(legs, 1):
        unknown = set(leg) - leg_fields
        if unknown:
            key = sorted(unknown)[0]
            hint = "; did you mean 'transit_to_next'?" if key == "transit" else "."
            raise ValueError(f"Unknown key {key!r} in leg {index}{hint}")
    legs.sort(key=lambda leg: int(leg["leg_order"]))
    orders = [int(leg["leg_order"]) for leg in legs]
    if orders != list(range(1, len(legs) + 1)):
        raise ValueError(f"FlightLeg leg_order must be sequential 1..{len(legs)} without gaps/duplicates; got {orders}.")
    for index in range(len(legs) - 1):
        destination = str(legs[index]["destination"]).strip().upper()
        origin = str(legs[index + 1]["origin"]).strip().upper()
        if destination != origin:
            raise ValueError(
                f"Discontinuous itinerary: leg {index + 1} arrives at {destination}, "
                f"but leg {index + 2} departs from {origin}."
            )

    fields = {"mode", "recheck_baggage", "traveler_enters_country", "medication_enters_country"}
    transits: dict[int, dict[str, Any]] = {}

    def add_transit(order: int, facts: dict[str, Any]) -> None:
        if not 1 <= order < len(legs):
            raise ValueError(f"Transit must connect adjacent legs; invalid from_leg_order {order}.")
        unknown = set(facts) - fields
        if unknown:
            raise ValueError(f"Unknown transit fields for leg {order}: {', '.join(sorted(unknown))}.")
        if facts.get("mode") not in (None, "unknown", *TRANSIT_MODE_VALUES):
            raise ValueError(f"Invalid transit mode for leg {order}: {facts['mode']!r}.")
        for field in fields - {"mode"}:
            if facts.get(field) is not None and not isinstance(facts[field], bool):
                raise ValueError(f"Transit {field} for leg {order} must be true, false, or null.")
        existing = transits.setdefault(order, {})
        for key, value in facts.items():
            if key in existing and existing[key] != value:
                raise ValueError(f"Conflicting transit facts for leg {order}: {key}.")
            existing[key] = value

    for leg in legs:
        order = int(leg["leg_order"])
        transit = leg.get("transit_to_next")
        if transit is not None:
            if not isinstance(transit, dict):
                raise ValueError(f"transit_to_next for leg {order} must be an object.")
            add_transit(order, transit)
        legacy = {}
        if "transit_mode" in leg:
            legacy["mode"] = leg["transit_mode"]
        if "recheck_baggage" in leg:
            legacy["recheck_baggage"] = leg["recheck_baggage"]
        for key in ("traveler_enters_country", "medication_enters_country"):
            if key in leg:
                legacy[key] = leg[key]
        if legacy:
            add_transit(order, legacy)

    seen_orders: set[int] = set()
    for transit in itinerary.get("transits", []):
        if not isinstance(transit, dict) or "from_leg_order" not in transit or "to_leg_order" not in transit:
            raise ValueError("Each itinerary transit needs from_leg_order and to_leg_order.")
        order = int(transit["from_leg_order"])
        if int(transit["to_leg_order"]) != order + 1 or order in seen_orders:
            raise ValueError(f"Transit for leg {order} must connect to the next leg and must not be duplicated.")
        seen_orders.add(order)
        add_transit(order, {key: value for key, value in transit.items() if key not in {"from_leg_order", "to_leg_order"}})

    for order, facts in transits.items():
        legs[order - 1]["transit_to_next"] = facts
    return {**itinerary, "legs": legs}


class ComplianceDecision(TypedDict, total=False):
    decision_id: str
    checkpoint_id: str
    packed_unit_id: str | None
    item_id: str | None
    component_id: str | None
    name: str
    bag_id: str | None
    placement: Literal["carry_on", "checked"]
    reg_category: str | None
    unit_value: float | None
    leg_order: int | None
    airport: str | None
    airline: str | None
    flight_no: str | None
    checkpoint_type: str | None
    transit_mode: str | None
    recheck_baggage: bool | None
    enforces_scope: str
    domain: str
    jurisdiction_code: str | None
    depth: int | None
    agg_scope: str
    action: str
    rule_id: str | None
    evidence_id: str | None
    source: str | None
    override_mode: str | None
    notes: str | None
    evidence: list[dict[str, Any]]
    advisories: list[dict[str, Any]]
    decisive_edges: list[dict[str, Any]]
    triggered_facts: dict[str, Any]
    matched_rule: dict[str, Any] | None
    candidate_rules_compared: list[dict[str, Any]]
    selection_reason: str | None
    missing_evidence_reasons: list[str]
    provenance_trace: dict[str, Any] | None
    missing_facts: dict[str, Any] | None
    official_portals: list[dict[str, str]]


class CheckItineraryComplianceOutput(TypedDict, total=False):
    itinerary_id: str
    traveler_id: str
    overall_action: str
    decisions: list[ComplianceDecision]
    pending_approvals: list[dict[str, Any]]
    pending_verifications: list[dict[str, Any]]
    unresolved_obligations: list[dict[str, Any]]
    decisive_edges: list[dict[str, Any]]
    triggered_scopes: list[dict[str, Any]]
    aggregation_violations: list[dict[str, Any]]
    bag_constraint_violations: list[dict[str, Any]]
    requires_violations: list[dict[str, Any]]
    advisories: list[dict[str, Any]]
    unresolved_items: list[dict[str, Any]]
    elapsed_ms: float


class ApplySplitPackOutput(TypedDict, total=False):
    status: Literal["ok", "error"]
    mode: Literal["split", "move"]
    packed_unit_id: str
    source_bag_id: str | None
    target_bag_id: str
    child_packed_unit_id: str | None
    component_id: str | None
    split_qty: int | None
    remaining_qty: int | None
    compliance_delta: dict[str, Any] | None
    error: str | None


class EvidenceInput(TypedDict, total=False):
    source_url: str
    quote: str
    effective_date: str


class RuleSpecInput(TypedDict, total=False):
    id: str
    jurisdiction_label: str  # e.g. "Airline", "Airport", "Country"
    jurisdiction_code: str  # e.g. "SQ", "SIN", "SG"
    enforces_scope: Literal["security_airside", "customs_landside", "all"]
    reg_category: str  # e.g. "LI_BATTERY", "LIQUID", "CONTROLLED_MED"
    placement: Literal["carry_on", "checked"]
    agg_scope: Literal["per_leg_bag", "per_leg_person", "per_customs_entry", "per_trip"]
    min_val: float | None
    max_val: float | None
    is_catch_all: bool
    action: Literal["allow", "airline_approval", "pre_approval_required", "ban"]
    max_qty_per_person: int | None
    max_agg_val: float | None
    notes: str | None


class ItemSpecInput(TypedDict, total=False):
    id: str
    name: str
    category: str
    description: str
    aliases: list[str]
    reg_category: str


class RegisterRuleWithEvidenceOutput(TypedDict):
    status: Literal["ok"]
    evidence_id: str
    verified: bool
    override_mode: str | None
    created_rule_id: str | None
    created_item_id: str | None


# ---------------------------------------------------------------------------
# Lightweight Contract Validation Helpers
# ---------------------------------------------------------------------------


def validate_placement(placement: str) -> None:
    if placement not in PLACEMENT_VALUES:
        raise ValueError(f"Invalid placement '{placement}'. Expected one of {PLACEMENT_VALUES}.")


def validate_agg_scope(agg_scope: str) -> None:
    if agg_scope not in AGG_SCOPE_VALUES:
        raise ValueError(f"Invalid agg_scope '{agg_scope}'. Expected one of {AGG_SCOPE_VALUES}.")


def validate_enforces_scope(scope: str) -> None:
    if scope not in ENFORCES_SCOPE_VALUES:
        raise ValueError(f"Invalid enforces_scope '{scope}'. Expected one of {ENFORCES_SCOPE_VALUES}.")


def validate_rule_action(action: str) -> None:
    valid_actions = (
        ACTION_ALLOW,
        ACTION_AIRLINE_APPROVAL,
        ACTION_PRE_APPROVAL_REQUIRED,
        ACTION_BAN,
    )
    if action not in valid_actions:
        raise ValueError(f"Invalid rule action '{action}'. Expected one of {valid_actions}.")


def validate_split_pack_request(
    mode: str,
    packed_unit_id: str,
    target_bag_id: str,
    component_id: str | None = None,
    split_qty: int | None = None,
) -> None:
    if mode not in SPLIT_PACK_MODES:
        raise ValueError(f"Invalid mode '{mode}'. Expected 'split' or 'move'.")
    if not packed_unit_id:
        raise ValueError("packed_unit_id is required.")
    if not target_bag_id:
        raise ValueError("target_bag_id is required.")
    if mode == "split":
        if not component_id:
            raise ValueError("component_id is required when mode='split'.")
        if (
            split_qty is None
            or isinstance(split_qty, bool)
            or not isinstance(split_qty, int)
            or split_qty < 1
        ):
            raise ValueError("split_qty must be an integer >= 1 when mode='split'.")


def validate_evidence(evidence: dict[str, Any]) -> None:
    if not evidence or not evidence.get("source_url") or not evidence.get("quote"):
        raise ValueError("evidence must include non-empty 'source_url' and 'quote'.")
