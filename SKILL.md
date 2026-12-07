---
name: packsafe
description: Cross-border travel & baggage compliance graph engine powered by Relate (.rl) and 5 MCP tools.
---

# PackSafe Agent Skill

Use PackSafe to evaluate multi-leg flight and customs baggage compliance, resolve packing violations via anti-ghost `Split-Pack`, and record evidence-backed regulatory updates.

## 1. Input Normalization (Mandatory Before Calling Tools)

The PackSafe graph catalog and Fulltext/hybrid indexes are **English-only**. Before calling `resolve_items`:

1. **Translate & Normalize**: Convert any non-English item descriptions (e.g., Chinese, Japanese, Spanish) into concise English `item_query` strings (e.g., `"充电宝"` -> `"power bank"`, `"无人机"` -> `"drone"`, `"防晒霜"` -> `"sunscreen"`).
2. **Parse Free Text into Structured Items**: Extract `qty` (integer, default `1`) and `unit_value` (numeric float in `Wh` for batteries or `ml` for liquids, `null` if unknown/not applicable) into:
   ```json
   [
     {"item_query": "drone", "qty": 1, "unit_value": null},
     {"item_query": "sunscreen", "qty": 1, "unit_value": 120.0},
     {"item_query": "power bank", "qty": 2, "unit_value": 74.0}
   ]
   ```
3. **Normalize Itinerary & Bags**: Map flight legs (`origin`, `destination`, `airline` IATA codes), transits (`mode`: `"airside"` | `"landside"`, `recheck_baggage`: `true` | `false`), and bags (`bag_type`: `"carry_on"` | `"checked"`).

## 2. 5-Tool MCP Sequence

### Step 1: `resolve_items(items, use_hybrid=None)`
- Pass the structured English `[{item_query, qty, unit_value}]` list.
- Any item in `unresolved` MUST still be packed using `unresolved_query` in Step 2 so `check_itinerary_compliance` flags it as `VERIFY_OFFICIAL_PORTAL` (never silently drop unknown items).

### Step 2: `setup_trip_baggage(itinerary, traveler, bags, items)`
- Idempotently writes `Itinerary`, `FlightLeg`, `Transit`, `Traveler`, `TravelerBag`, and `PackedUnit` nodes.
- Items with removable components (e.g., drones, cameras) are automatically instantiated with `qty = 1` per physical unit.

### Step 3: `check_itinerary_compliance(itinerary_id, traveler_id, trip_payload=None)`
- Evaluates dual-domain rules (`Airline -> RegBody` and `Airport -> Country -> Bloc`) across origin security, transit security/customs, and destination customs, plus all 4 aggregation scopes (`per_leg_bag`, `per_leg_person`, `per_customs_entry`, `per_trip`).
- Severity order: `allow < airline_approval < pre_approval_required < ban < VERIFY_OFFICIAL_PORTAL`.

### Step 4: `apply_split_pack(mode, packed_unit_id, target_bag_id, component_id=None, split_qty=None)`
- Use `mode="split"` to detach a removable `Component` (e.g., drone battery) into a child `PackedUnit` in `target_bag_id` (e.g., `carry_on`). Fails safely if `removable=false` or `split_qty > remaining_qty`.
- Use `mode="move"` to relocate an entire atomic or non-removable `PackedUnit` (e.g., `120ml` liquid from `carry_on` to `checked`).
- Returns `compliance_delta` showing before/after `overall_action`.

### Step 5: `register_rule_with_evidence(evidence, verify=False, rule_spec=None, item_spec=None)`
- Requires `evidence: {"source_url": "...", "quote": "..."}`.
- **Safety Guardrail**: Always default to `verify=false` when learning from web search or user anecdotes; unverified rules surface only as `ADVISORY` and **never** override official `ban` or `pre_approval_required`.
- Only set `verify=true` (`override_mode="exception"`) after explicit user confirmation of an official permit or authoritative source.
