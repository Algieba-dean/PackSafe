# PackSafe MCP Agent End-to-End Session Transcript

> **Client:** Claude Code / Cursor MCP (`src.mcp_server`, `relate-db==1.6.0`, `store/packsafe.seed.rl`)
> **Scenario:** Traveler flying **PEK -> SIN (`recheck_baggage=true`) -> LHR** packing a DJI Mini 4 Pro drone (checked), 20,000mAh power bank (carry-on), 60ml travel shampoo (carry-on), and codeine painkiller (carry-on).
> **Tools Exercised:** All 5 core MCP tools (`resolve_items`, `setup_trip_baggage`, `check_itinerary_compliance`, `apply_split_pack`, `register_rule_with_evidence`) with `compact=true` payload reduction.

---

## Step 1 — `resolve_items` (Resolve natural-language items to graph nodes)

**Tool Call:**
```json
{
  "tool": "resolve_items",
  "arguments": {
    "items": [
      {"item_query": "DJI Mini drone"},
      {"item_query": "20000mAh power bank"},
      {"item_query": "codeine"}
    ]
  }
}
```

**Observed Output (Summary):**
- `"DJI Mini drone"` -> `item_id: "drone_dji_mini"`, `match_method: "fulltext"`, `has_removable_components: true` (`comp_drone_mini_battery_18wh`, `18.9Wh`, `lithium_battery`)
- `"20000mAh power bank"` -> `item_id: "power_bank_20000"`, `match_method: "fulltext"`, `has_removable_components: false`
- `"codeine"` -> `item_id: "controlled_painkiller"`, `match_method: "exact_alias"`, `has_removable_components: false`

---

## Step 2 — `setup_trip_baggage` (Write multi-leg itinerary, transit, bags & packed units)

**Tool Call:**
```json
{
  "tool": "setup_trip_baggage",
  "arguments": {
    "itinerary": {
      "id": "itin_mcp_demo",
      "name": "PEK -> SIN -> LHR",
      "legs": [
        {
          "leg_order": 1,
          "flight_no": "CA975",
          "origin": "PEK",
          "destination": "SIN",
          "airline": "CA",
          "transit_to_next": {"mode": "airside", "recheck_baggage": true}
        },
        {
          "leg_order": 2,
          "flight_no": "SQ322",
          "origin": "SIN",
          "destination": "LHR",
          "airline": "SQ"
        }
      ]
    },
    "traveler": {"id": "trav_mcp", "name": "MCP Agent Traveler"},
    "bags": [
      {"id": "bag_carry", "bag_type": "carry_on"},
      {"id": "bag_checked", "bag_type": "checked"}
    ],
    "items": [
      {"packed_unit_id": "pu_drone", "bag_id": "bag_checked", "item_id": "drone_dji_mini", "qty": 1},
      {"packed_unit_id": "pu_pb", "bag_id": "bag_carry", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0},
      {"packed_unit_id": "pu_shampoo", "bag_id": "bag_carry", "item_id": "travel_shampoo_60ml", "qty": 1, "unit_value": 60.0},
      {"packed_unit_id": "pu_med", "bag_id": "bag_carry", "item_id": "controlled_painkiller", "qty": 1}
    ]
  }
}
```

**Observed Output:**
```json
{
  "status": "ok",
  "itinerary_id": "itin_mcp_demo",
  "traveler_id": "trav_mcp",
  "bags_created": 2,
  "packed_units_created": 4
}
```

---

## Step 3 — `check_itinerary_compliance` with `compact: true`

Passing `compact: true` strips `allow` decisions and verbose metadata while preserving `decisive_edges`, `evidence`, and `compact_stats`.

**Tool Call:**
```json
{
  "tool": "check_itinerary_compliance",
  "arguments": {
    "itinerary_id": "itin_mcp_demo",
    "traveler_id": "trav_mcp",
    "compact": true
  }
}
```

**Observed Output:**
```json
{
  "itinerary_id": "itin_mcp_demo",
  "traveler_id": "trav_mcp",
  "overall_action": "ban",
  "decisions": [
    {
      "packed_unit_id": "pu_drone",
      "name": "DJI Mini 4 Pro Drone -> Drone Intelligent Flight Battery (18.9Wh)",
      "placement": "checked",
      "reg_category": "lithium_battery",
      "unit_value": 18.9,
      "leg_order": 1,
      "airport": "PEK",
      "airline": "CA",
      "domain": "aviation",
      "action": "ban",
      "rule_id": "iata_li_checked_0_100",
      "evidence": [
        {
          "evidence_id": "ev_iata_dgr_checked_spare",
          "source_url": "https://www.iata.org/en/programs/cargo/dgr/lithium-batteries/",
          "quote": "Spare/loose lithium batteries, including power banks, are forbidden in checked baggage.",
          "effective_date": "2026-01-01"
        }
      ]
    },
    {
      "packed_unit_id": "pu_drone",
      "name": "DJI Mini 4 Pro Drone -> Drone Intelligent Flight Battery (18.9Wh)",
      "placement": "checked",
      "leg_order": 1,
      "airport": "SIN",
      "airline": "SQ",
      "action": "ban",
      "decisive_edges": [
        {"edge_type": "CONNECTS_VIA", "label": "SIN (Recheck=True)", "recheck_baggage": true}
      ]
    },
    {
      "packed_unit_id": "pu_med",
      "name": "Codeine Prescription Painkiller",
      "placement": "carry_on",
      "reg_category": "controlled_medication",
      "leg_order": 2,
      "airport": "LHR",
      "domain": "geography",
      "action": "pre_approval_required",
      "rule_id": "uk_med_carry",
      "evidence": [
        {
          "evidence_id": "ev_uk_controlled_drugs",
          "source_url": "https://www.gov.uk/travelling-controlled-drugs",
          "quote": "You need a licence or a letter from your prescriber to bring controlled medicines into the UK.",
          "effective_date": "2026-01-01"
        }
      ]
    }
  ],
  "compact_stats": {
    "full_bytes": 13226,
    "compact_bytes": 4532,
    "reduction_pct": 65.7,
    "stripped_allow_count": 6
  }
}
```

> **Token / Payload Savings:** `compact: true` cut the JSON payload from **13,226 bytes -> 4,532 bytes (65.7% smaller)** on this 4-item trip (and up to **78.7%** on larger multi-item itineraries), keeping 100% of `ban` / `pre_approval_required` decisions, `decisive_edges`, and `Evidence` citations intact.

---

## Step 4 — `apply_split_pack` (`SUB_UNIT_OF` Battery Detachment)

The agent detaches the 18.9Wh drone battery from `pu_drone` (checked) into `bag_carry` (carry-on) while leaving the drone chassis in checked baggage.

**Tool Call:**
```json
{
  "tool": "apply_split_pack",
  "arguments": {
    "mode": "split",
    "packed_unit_id": "pu_drone",
    "target_bag_id": "bag_carry",
    "component_id": "comp_drone_mini_battery_18wh",
    "split_qty": 1
  }
}
```

**Observed Output:**
```json
{
  "status": "ok",
  "mode": "split",
  "packed_unit_id": "pu_drone",
  "source_bag_id": "bag_checked",
  "target_bag_id": "bag_carry",
  "child_packed_unit_id": "pu_drone_sub_caa57fa7f7",
  "component_id": "comp_drone_mini_battery_18wh",
  "split_qty": 1,
  "remaining_qty": 0,
  "compliance_delta": {
    "itinerary_id": "itin_mcp_demo",
    "before_overall_action": "ban",
    "after_overall_action": "pre_approval_required",
    "improved": true
  }
}
```

Because `get_attached_component_exposures` and `evaluate_itinerary_compliance_graph` subtract `COALESCE(SUM(child.qty), 0)` across `SUB_UNIT_OF`, the checked-baggage battery ban disappears immediately (`overall_action: "ban"` -> `"pre_approval_required"` for the UK codeine prescriber letter).

---

## Step 5 — `register_rule_with_evidence` (Evidence-Backed Learning Guardrail)

**Tool Call:**
```json
{
  "tool": "register_rule_with_evidence",
  "arguments": {
    "evidence": {
      "source_url": "https://www.singaporeair.com/en_uk/us/travel-info/baggage/baggage-restrictions/",
      "quote": "Lithium batteries 100-160Wh require prior Singapore Airlines approval.",
      "effective_date": "2026-12-07"
    },
    "rule_spec": {
      "jurisdiction_code": "SQ",
      "enforces_scope": "security_airside",
      "reg_category": "lithium_battery",
      "placement": "carry_on",
      "agg_scope": "per_leg_person",
      "min_val": 100.0,
      "max_val": 160.0,
      "action": "airline_approval",
      "override_mode": "exception"
    },
    "verify": true
  }
}
```

**Observed Output:**
```json
{
  "status": "ok",
  "batch_id": "batch_a6103e6f4b",
  "dry_run": false,
  "evidence_id": "ev_a87c5a0732",
  "verified": true,
  "override_mode": "exception",
  "created_rule_id": "rule_learned_6c15a08d95",
  "created_item_id": null
}
```
