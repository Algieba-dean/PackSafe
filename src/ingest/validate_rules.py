"""Validation utilities for PackSafe rules and item catalog."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VALID_SCOPES = {"security_airside", "customs_landside", "all"}
VALID_PLACEMENTS = {"carry_on", "checked"}
VALID_AGG_SCOPES = {"per_leg_bag", "per_leg_person", "per_customs_entry", "per_trip"}
VALID_ACTIONS = {"allow", "documentation_required", "airline_approval", "pre_approval_required", "ban", "VERIFY_OFFICIAL_PORTAL"}
VALID_PROVENANCE_TIERS = {"primary_excerpt", "baseline_template", "candidate_submission", "verified_exception"}
_NON_ENGLISH_RE = re.compile(r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")


def _check_english_text(text: Any, context: str, errors: list[str]) -> None:
    """Reject non-English (CJK/Hangul/fullwidth) text to enforce English-only policy."""
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{context} must be a non-empty English string")
        return
    if _NON_ENGLISH_RE.search(text):
        errors.append(f"{context} contains non-English characters: {text!r}")


def _intervals_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if two RuleTier intervals overlap on (min_val, max_val]."""
    if a.get("is_catch_all") or b.get("is_catch_all"):
        return True

    a_min = float("-inf") if a.get("min_val") is None else float(a["min_val"])
    a_max = float("inf") if a.get("max_val") is None else float(a["max_val"])
    b_min = float("-inf") if b.get("min_val") is None else float(b["min_val"])
    b_max = float("inf") if b.get("max_val") is None else float(b["max_val"])

    # Half-open intervals (min_val, max_val] overlap iff max(a_min, b_min) < min(a_max, b_max)
    # Note: if a_max == b_min (e.g. (0, 100] and (100, 160]), they do NOT overlap.
    return max(a_min, b_min) < min(a_max, b_max)


def load_all_rules(rules_dir: Path) -> list[dict[str, Any]]:
    """Load all baseline rule JSON files from data/rules/ (excluding topology.json)."""
    rules: list[dict[str, Any]] = []
    for path in sorted(rules_dir.glob("*.json")):
        if path.name == "topology.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for rule in data.get("rules", []):
            rule["_file"] = path.name
            rules.append(rule)
    return rules


def _valid_jurisdictions_from_topology(topology: dict[str, Any], errors: list[str]) -> set[tuple[str, str]]:
    """Validate topology referential integrity and return valid (label, code) pairs."""
    reg_bodies = {rb["code"] for rb in topology.get("reg_bodies", [])}
    airlines = {al["code"] for al in topology.get("airlines", [])}
    countries = {ct["code"] for ct in topology.get("countries", [])}
    airports = {ap["code"] for ap in topology.get("airports", [])}
    blocs = {bl["code"] for bl in topology.get("blocs", [])}

    quarantined = {al["code"] for al in topology.get("quarantined_airline_listings", [])}
    for code in sorted(airlines & quarantined):
        errors.append(f"Quarantined airline {code} cannot be used in topology")

    for al in topology.get("airlines", []):
        if al.get("baseline") not in reg_bodies:
            errors.append(f"Airline {al.get('code')} references unknown baseline RegBody: {al.get('baseline')}")

    for ct in topology.get("countries", []):
        if ct.get("bloc_code") and ct.get("bloc_code") not in blocs:
            errors.append(f"Country {ct.get('code')} references unknown bloc_code: {ct.get('bloc_code')}")

    for ap in topology.get("airports", []):
        if ap.get("country_code") not in countries:
            errors.append(f"Airport {ap.get('code')} references unknown country_code: {ap.get('country_code')}")

    itin = topology.get("seed_itinerary")
    if itin:
        leg_ids: set[str] = set()
        for leg in itin.get("legs", []):
            leg_ids.add(leg["id"])
            if leg.get("departs") not in airports:
                errors.append(f"Seed leg {leg.get('id')} departs unknown airport: {leg.get('departs')}")
            if leg.get("arrives") not in airports:
                errors.append(f"Seed leg {leg.get('id')} arrives unknown airport: {leg.get('arrives')}")
            if leg.get("airline") not in airlines:
                errors.append(f"Seed leg {leg.get('id')} operated by unknown airline: {leg.get('airline')}")
        for tr in itin.get("transits", []):
            if tr.get("from_leg_id") not in leg_ids or tr.get("to_leg_id") not in leg_ids:
                errors.append(f"Seed transit {tr.get('id')} references unknown leg id")
            if tr.get("airport") not in airports:
                errors.append(f"Seed transit {tr.get('id')} references unknown airport: {tr.get('airport')}")

    valid: set[tuple[str, str]] = set()
    valid.update(("RegBody", c) for c in reg_bodies)
    valid.update(("Airline", c) for c in airlines)
    valid.update(("Country", c) for c in countries)
    valid.update(("Airport", c) for c in airports)
    valid.update(("Bloc", c) for c in blocs)
    return valid


def validate_rules(rules_dir: Path) -> dict[str, Any]:
    """Validate baseline rules for intervals, schema enums, topology refs, evidence uniqueness, and customs dual-placement."""
    topology = json.loads((rules_dir / "topology.json").read_text(encoding="utf-8"))
    valid_categories = {c["code"] for c in topology["reg_categories"]}
    rules = load_all_rules(rules_dir)

    errors: list[str] = []
    valid_jurisdictions = _valid_jurisdictions_from_topology(topology, errors)
    seen_ids: set[str] = set()
    seen_evidence: dict[str, tuple[str, str]] = {}

    # Group baseline rules (override_mode IS NULL) by (jurisdiction_label, jurisdiction_code, reg_category, placement)
    grouped: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    # Track customs_landside / all placements per (jurisdiction_label, jurisdiction_code, reg_category)
    customs_placements: dict[tuple[str, str, str], set[str]] = defaultdict(set)

    for rule in rules:
        rid = rule["id"]
        if rid in seen_ids:
            errors.append(f"Duplicate RuleTier id: {rid}")
        seen_ids.add(rid)

        j_pair = (rule.get("jurisdiction_label", ""), rule.get("jurisdiction_code", ""))
        if j_pair not in valid_jurisdictions:
            errors.append(f"Rule {rid} references unknown jurisdiction {j_pair} (not in topology.json)")

        if rule.get("reg_category") not in valid_categories:
            errors.append(f"Rule {rid} references unknown reg_category: {rule.get('reg_category')}")

        if rule.get("scope") not in VALID_SCOPES:
            errors.append(f"Rule {rid} has invalid scope: {rule.get('scope')}")

        if rule.get("placement") not in VALID_PLACEMENTS:
            errors.append(f"Rule {rid} has invalid placement: {rule.get('placement')}")

        if rule.get("agg_scope") not in VALID_AGG_SCOPES:
            errors.append(f"Rule {rid} has invalid agg_scope: {rule.get('agg_scope')}")

        if rule.get("action") not in VALID_ACTIONS:
            errors.append(f"Rule {rid} has invalid action: {rule.get('action')}")

        if rule.get("qty_exceed_action") not in {None, "ban", "airline_approval", "VERIFY_OFFICIAL_PORTAL"}:
            errors.append(f"Rule {rid} has invalid quantity-exceedance action")
        if rule.get("aggregate_spares_across_tiers"):
            qty = rule.get("max_qty_per_person")
            if (rule.get("reg_category") != "lithium_battery"
                or rule.get("battery_state") != "spare"
                or rule.get("placement") != "carry_on"
                or rule.get("agg_scope") != "per_leg_person"
                or rule.get("item_subtype") is not None
                or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1):
                errors.append(f"Rule {rid} has invalid cross-tier spare-battery aggregation")
        if rule.get("aggregate_spares_in_tier"):
            qty = rule.get("max_qty_per_person")
            lo, hi = rule.get("min_val"), rule.get("max_val")
            if (rule.get("reg_category") != "lithium_battery"
                or rule.get("placement") != "carry_on"
                or rule.get("agg_scope") != "per_leg_person"
                or rule.get("aggregate_spares_across_tiers")
                or rule.get("is_catch_all")
                or isinstance(qty, bool) or not isinstance(qty, int) or qty < 1
                or isinstance(lo, bool) or not isinstance(lo, (int, float))
                or isinstance(hi, bool) or not isinstance(hi, (int, float))
                or lo >= hi):
                errors.append(f"Rule {rid} has invalid in-tier spare-battery aggregation")

        if rule.get("liquid_profile"):
            min_capacity = rule.get("liquid_capacity_min_ml")
            max_capacity = rule.get("liquid_capacity_max_ml")
            terminals = rule.get("allowed_terminals")
            airport = rule.get("jurisdiction_label") == "Airport"
            country = rule.get("jurisdiction_label") == "Country"
            bounds_valid = all(
                val is None or (not isinstance(val, bool) and isinstance(val, (int, float)) and 0 < val < float("inf"))
                for val in (min_capacity, max_capacity)
            )
            if (not (airport or country) or rule.get("reg_category") != "liquid_aerosol_gel"
                or bool(rule.get("liquid_item_id")) == bool(rule.get("liquid_item_group"))
                or (rule.get("liquid_item_group") is not None
                    and not re.fullmatch(r"[a-z][a-z0-9_]*", str(rule["liquid_item_group"])))
                or not rule.get("liquid_container_type")
                or not bounds_valid or (min_capacity is None and max_capacity is None)
                or (bounds_valid and min_capacity is not None and max_capacity is not None and min_capacity >= max_capacity)
                or (airport and (not isinstance(terminals, list) or not terminals or not all(isinstance(t, str) and t for t in terminals)))
                or (country and terminals is not None)):
                errors.append(f"Rule {rid} has incomplete scoped liquid applicability constraints")

        is_catch_all = bool(rule.get("is_catch_all", False))
        min_val = rule.get("min_val")
        max_val = rule.get("max_val")
        if not is_catch_all and min_val is not None and max_val is not None:
            if float(min_val) >= float(max_val):
                errors.append(f"Rule {rid} has invalid half-open interval: ({min_val}, {max_val}]")

        if rule.get("notes"):
            _check_english_text(rule["notes"], f"Rule {rid} notes", errors)

        ev = rule.get("evidence")
        if not ev or not ev.get("id") or not ev.get("source_url") or not (ev.get("quote") or ev.get("policy_summary")):
            errors.append(
                f"Rule {rid} is missing required evidence fields (id, source_url, quote or policy_summary)"
            )
        else:
            if ev.get("quote"):
                _check_english_text(ev["quote"], f"Evidence {ev['id']} quote", errors)
            eff_date = ev.get("effective_date")
            if eff_date is not None and str(eff_date) != "Unknown" and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(eff_date)):
                errors.append(f"Evidence {ev['id']} effective_date must be YYYY-MM-DD or 'Unknown', got {eff_date!r}")
            elif eff_date not in (None, "", "Unknown"):
                try:
                    date.fromisoformat(str(eff_date))
                except ValueError:
                    errors.append(f"Evidence {ev['id']} effective_date is not a valid calendar date")
            prov_tier = ev.get("provenance_tier")
            if prov_tier is not None and prov_tier not in VALID_PROVENANCE_TIERS:
                errors.append(
                    f"Evidence {ev['id']} provenance_tier must be one of {sorted(VALID_PROVENANCE_TIERS)}, got {prov_tier!r}"
                )
            if prov_tier == "candidate_submission" and rule.get("verified") is not False:
                errors.append(f"Rule {rid} has candidate evidence but is not explicitly unverified")
            if prov_tier == "primary_excerpt":
                from src.ingest.verify_evidence import check_cache
                exact = ev.get("exact_quote")
                if (not isinstance(exact, str) or not 30 <= len(exact) <= 400 or ev.get("quote") != exact
                    or ev.get("verification_status") != "verbatim_verified"
                    or not ev.get("publisher") or not ev.get("quote_locator")
                    or ev.get("date_basis") not in {"stated_effective", "page_last_updated", "retrieved"}
                    or not ev.get("retrieved_at") or not ev.get("snapshot_sha256")):
                    errors.append(f"Evidence {ev['id']} lacks required verbatim review metadata")
                else:
                    result = check_cache(ev, rules_dir.parent / "evidence_cache")
                    if (result["status"] != "match"
                        or result.get("snapshot_sha256") != ev["snapshot_sha256"]
                        or result.get("retrieved_at") != ev["retrieved_at"]):
                        errors.append(f"Evidence {ev['id']} has no matching retained source excerpt")
                if ev.get("date_basis") == "stated_effective" and eff_date in (None, "", "Unknown"):
                    errors.append(f"Evidence {ev['id']} states an effective date basis without a date")
                if ev.get("date_basis") == "retrieved" and eff_date not in (None, "", "Unknown"):
                    errors.append(f"Evidence {ev['id']} cannot treat a retrieval date as an effective date")
            ev_sig = (
                ev["source_url"],
                ev["quote"],
                ev.get("exact_quote"),
                ev.get("policy_summary"),
                eff_date,
                prov_tier,
                ev.get("publisher"),
                ev.get("quote_locator"),
                ev.get("verification_status"),
                ev.get("reviewed_by"),
                ev.get("reviewed_at"),
            )
            if ev["id"] in seen_evidence and seen_evidence[ev["id"]] != ev_sig:
                errors.append(
                    f"Conflicting Evidence id {ev['id']!r} in rule {rid}: "
                    f"same Evidence.id cannot have different source_url, quote, or effective_date"
                )
            seen_evidence[ev["id"]] = ev_sig

        if rule.get("override_mode") is None:
            key = (
                rule["jurisdiction_label"],
                rule["jurisdiction_code"],
                rule["scope"],
                rule["reg_category"],
                rule["placement"],
                rule.get("battery_state") or "any",
                rule.get("drug_schedule") or "any",
                rule.get("item_subtype") or "any",
                rule.get("substance_class") or "any",
            )
            grouped[key].append(rule)

        if rule.get("scope") in {"customs_landside", "all"}:
            ckey = (rule["jurisdiction_label"], rule["jurisdiction_code"], rule["reg_category"])
            customs_placements[ckey].add(rule["placement"])

    # Check interval overlaps within each group
    for key, group_rules in grouped.items():
        n = len(group_rules)
        for i in range(n):
            for j in range(i + 1, n):
                # An unverified lead cannot conflict with an authoritative rule.
                if bool(group_rules[i].get("verified", True)) != bool(group_rules[j].get("verified", True)):
                    continue
                if _intervals_overlap(group_rules[i], group_rules[j]):
                    errors.append(
                        f"Overlapping baseline intervals for {key}: "
                        f"{group_rules[i]['id']} ({group_rules[i].get('min_val')}, {group_rules[i].get('max_val')}] "
                        f"vs {group_rules[j]['id']} ({group_rules[j].get('min_val')}, {group_rules[j].get('max_val')}]"
                    )

    # Check customs_landside / all dual placement
    for ckey, placements in customs_placements.items():
        if placements != {"carry_on", "checked"}:
            errors.append(
                f"customs_landside/all rule for {ckey} must define both carry_on and checked; found {sorted(placements)}"
            )

    if errors:
        raise ValueError("Rule validation failed:\n- " + "\n- ".join(errors))

    return {
        "total_rules": len(rules),
        "baseline_groups_checked": len(grouped),
        "customs_pairs_checked": len(customs_placements),
        "overlaps": 0,
    }


def validate_items_catalog(catalog_path: Path, rules_dir: Path) -> dict[str, Any]:
    """Validate items_catalog.json structure, English-only text, and category references."""
    topology = json.loads((rules_dir / "topology.json").read_text(encoding="utf-8"))
    valid_categories = {c["code"] for c in topology["reg_categories"]}
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    items = catalog.get("items", [])

    errors: list[str] = []
    seen_ids: set[str] = set()
    total_aliases = 0

    for item in items:
        iid = item.get("id", "")
        if not iid:
            errors.append("Item is missing id")
            continue
        if iid in seen_ids:
            errors.append(f"Duplicate Item id: {iid}")
        seen_ids.add(iid)

        _check_english_text(item.get("name"), f"Item {iid} name", errors)
        _check_english_text(item.get("description"), f"Item {iid} description", errors)

        battery_state = item.get("battery_state")
        if battery_state is not None and (
            not isinstance(battery_state, str) or battery_state not in {"installed", "spare", "unknown"}
        ):
            errors.append(f"Item {iid} has invalid catalog battery state")

        kind = item.get("liquid_kind")
        if kind is not None and (
            not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", kind)
            or item.get("reg_category") != "liquid_aerosol_gel" or item.get("components")
        ):
            errors.append(f"Item {iid} has invalid liquid kind")

        aliases = item.get("aliases", [])
        for idx, alias in enumerate(aliases):
            _check_english_text(alias, f"Item {iid} alias[{idx}]", errors)
        total_aliases += len(aliases)

        if "components" in item and item["components"]:
            for comp in item["components"]:
                _check_english_text(comp.get("name"), f"Component {comp.get('id')} name", errors)
                if comp.get("reg_category") not in valid_categories:
                    errors.append(f"Component {comp.get('id')} has unknown reg_category: {comp.get('reg_category')}")
        else:
            if item.get("reg_category") not in valid_categories:
                errors.append(f"Item {iid} has unknown reg_category: {item.get('reg_category')}")

    if errors:
        raise ValueError("Item catalog validation failed:\n- " + "\n- ".join(errors))

    return {
        "total_items": len(items),
        "total_aliases": total_aliases,
    }
