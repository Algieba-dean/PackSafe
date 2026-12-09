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


class ItineraryInput(TypedDict):
    id: str
    name: str
    legs: list[FlightLegInput]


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
    bags_created: int
    packed_units_created: list[dict[str, Any]]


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
