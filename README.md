# PackSafe

> **Known evidence limitation:** Liquid checkpoints generally require official verification. Narrow rules cover declared ordinary nonhazardous shampoo with known container details: Heathrow screening up to 2 L at terminals 2, 3 or 5, and TSA or CATSA carry-on containers over 100 ml. These do not establish other restrictions or exemptions; see [the evidence review](./docs/EVIDENCE_REVIEW.md).
>
> **Source audit:** Current `primary_excerpt` records have quotation fields matched against retained text. Run `python -m src.cli audit-rules --require-exact-quotes` to check field presence, or `python -m src.ingest.verify_evidence --cache --strict` for retained-text matches. Neither proves source authenticity, applicability, or currency.

[![Live Relate WASM Workbench](https://img.shields.io/badge/Live%20Demo-Relate%20WASM%20Workbench-0ea5e9?style=for-the-badge)](https://algieba-dean.github.io/PackSafe/)

> **Core Principle:** *"Search proposes, relationships prove."*
> **Live Browser Workbench (`@relate/relate-wasm@1.6.0`):** **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**

## 1. Who It Is For

Travelers and AI agents packing **items with detachable components** (drones, lithium batteries, liquids, controlled medications) across **multi-leg international itineraries** with transit baggage rechecks and destination customs.

## 2. What Relationships Change

The same item produces different rulings depending on graph state—and every authoritative ruling traces to a `RuleTier` and `Evidence`:

- **Transit Recheck (`PEK -> SIN -> LHR`):** The checked spare battery requires verification at origin `PEK`; flipping `(:Transit {recheck_baggage: false -> true})` at `SIN` adds a checked-baggage checkpoint with SQ's sourced `sq_spare_lithium_checked` ban. Other checkpoints and inventory remain visible. Installed batteries in checked devices without installed-PED evidence return `VERIFY_OFFICIAL_PORTAL`.
- **Transactional Re-Pack (`Split-Pack` & `Move`):** Moving the checked `77Wh` spare drone battery into `carry_on` resolves its evidenced ban. The liquid remains at `VERIFY_OFFICIAL_PORTAL`, and any medication obligations remain visible.

## 3. Prove It Hands-On (10 Seconds · 1 Minute · 5 Minutes)

- **10 Seconds (Browser):** Open **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)** — lands directly on `PEK -> SIN -> LHR` with items, checkpoints, and a one-click **Recheck Baggage** toggle.
- **1 Minute (Interactive Trace + Re-Pack):** Toggle `recheck_baggage` to see the exact checkpoint delta, inspect a decision trace, preview & apply the battery move with **Auto-Fix**, and review remaining verification and approval obligations.
- **5 Minutes (Local `.rl` + Holdout + Failure Disclosure):**

  ```bash
  bash scripts/judge-demo.sh --quick
  ```

  Prints: (1) default real-rule `spare_drone_bat_77wh` rulings + `rule_id`/`evidence_id`, (2) `recheck_baggage` diff, (3) bounded rollback preview (`HOLDS`/`SUB_UNIT_OF` unchanged), (3b) stale-plan refusal after bag edit, (4) confirmed battery move (`ban -> VERIFY_OFFICIAL_PORTAL` with residual checks), (5) per-checkpoint `VERIFY_OFFICIAL_PORTAL` stop (`PEK -> SIN -> CMB`), (6) explicitly labeled `SYNTHETIC_DEMO_RULE` `Split-Pack` (`SUB_UNIT_OF` + twin-drone isolation), and (7) `no_reliable_plan` stop (`>160Wh`).
- **Full Verification:** `bash scripts/judge-demo.sh` (or PowerShell: `python -m src.cli verify --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q`) · [30-Second Judge Guide](./docs/JUDGES.md) · [8-Case Regression Report](./docs/holdout_report.md)

## 4. When PackSafe Stops (Honest Abstention)

Only verified `primary_excerpt` / `verified_exception` rules with an attached `(:Evidence)` node govern formal rulings. If a downstream checkpoint lacks a captured rule or evidence (e.g. `CMB` customs on `PEK -> SIN -> CMB`), has an unresolved priority tie, or has `recheck_baggage: null`, PackSafe outputs `VERIFY_OFFICIAL_PORTAL` with the exact checkpoint and portal link—without hiding any independently supported `ban` on another checkpoint.

## 5. Where Relate Does the Core Work

- **Parameterized Multi-Hop Traversal:** [evaluate_itinerary_compliance_graph](./src/engine/queries.json) traverses `FlightLeg -> Transit`, `Airline -> RegBody`, `Airport -> Country -> Bloc`, and subtracts detached `SUB_UNIT_OF` quantities in Cypher.
- **Transactional Rollback Search & Re-Check:** [solve_minimal_packing_fix](./src/engine/engine.py) (`conn.autocommit = False` + `ROLLBACK`; `db.begin()` / `rollback()` in [web/engine.js](./web/engine.js)) tests `split`/`move`/`drop` plans inside real transactions before committing.
- **Inspect the Persisted Store Directly (Read-Only Cypher):**

  ```cypher
  MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:BACKED_BY]->(ev:Evidence)
  WHERE r.id IN ['iata_li_checked_0_100', 'sg_med_carry', 'uk_med_carry_le_90d']
  RETURN j.code AS jurisdiction, r.id AS rule_id, r.action AS action, ev.id AS evidence_id, ev.provenance_tier AS tier, ev.source_url AS source_url;
  ```

![PackSafe Browser Relate WASM Workbench](./docs/workbench-preview.png)

---

## Architecture & Evaluation Overview

The current 36-case historical suite reports 29/36 action matches, 30/42 checkpoint matches and 10/20 expected source matches; 12 cases fail at least one criterion. Its frozen labels include quarantined evidence, and the current SQ quantity source does not establish historical applicability; `--strict` does not pass. The current 8-case suite reports 8/8 action matches but only 1/8 expected rule-ID matches. Neither suite is an independent holdout.

**24-Case Internal Mixed Regression Suite (`src.eval.real_world_12`):** On the current author-designed suite: **`3/24` exact matches**, **`21/24` `VERIFY_OFFICIAL_PORTAL` abstentions**, **`3/24` cases with non-empty evidence fields on all returned decisions**, and **`0/19` unsafe misses under this suite's definition** ([report](./docs/real_world_comparison.md)). Verification is not evidence that a trip is safe; the labels are not independently validated. A [partial label audit](./docs/LABEL_AUDIT.md) identifies source-to-checkpoint mismatches and unsubstantiated expectations.

```mermaid
flowchart LR
  subgraph Client["Clients & Runtimes"]
    MCP["External AI Agent (MCP Server)"]
    CLI["Python CLI / Eval Suite"]
    WASM["Browser Relate WASM Workbench"]
  end

  Q["Shared Cypher Contract (src/engine/queries.json)"]
  RL[("Single-File Relate Graph (store/packsafe.rl)")]

  MCP --> Q
  CLI --> Q
  WASM --> Q
  Q --> RL

  subgraph Graph["3-Layer Property Graph"]
    L1["1. Itinerary & Transit\nTraveler -> Itinerary -> FlightLeg -> Transit"]
    L2["2. Dual-Domain Rules\nAirline -> IATA | Airport -> Country -> Bloc -> RuleTier -> Evidence"]
    L3["3. Physical Packing & Split-Pack\nTravelerBag -> PackedUnit -[:SUB_UNIT_OF]-> PackedUnit -> Item / Component"]
  end

  RL --- Graph
```

## Core Multi-Hop Relate Cypher (`evaluate_itinerary_compliance_graph`)

All three runtimes execute this single parameterized Cypher pattern from [src/engine/queries.json](./src/engine/queries.json) to traverse transit recheck boundaries, subtract detached `SUB_UNIT_OF` components without ghost double-counting, and match half-open `(min_val, max_val]` rule intervals across dual-domain hierarchies:

```cypher
MATCH (it:Itinerary {id: $itinerary_id})-[:HAS_LEG]->(leg:FlightLeg)
MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(target)
OPTIONAL MATCH (target)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(comp_rc:RegCategory)
OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
WITH leg, b, u, target, rel, c, COALESCE(SUM(child.qty), 0) AS detached_qty, COALESCE(comp_rc, direct_rc) AS rc
WITH leg, b, u, target, c, rc,
     CASE WHEN c IS NULL THEN u.qty ELSE u.qty * (rel.qty - detached_qty) END AS eff_qty,
     CASE WHEN c IS NULL THEN u.unit_value ELSE rel.unit_value END AS eff_val
WHERE rc IS NOT NULL AND eff_qty > 0
MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc)
WHERE r.placement = b.bag_type
  AND (r.is_catch_all = true OR (eff_val IS NOT NULL AND (r.min_val IS NULL OR eff_val > r.min_val) AND (r.max_val IS NULL OR eff_val <= r.max_val)))
```

## Known Limits & Honest Misses

- **Evidence over coverage:** Generated country and airline rule stubs have been retired. Airport and airline nodes indicate topology, not verified policy coverage. Where no authoritative rule is captured, PackSafe requires official verification instead of inventing one.
- **English-Only Catalog & Manual Rule Sync:** The 640-item catalog ([data/items_catalog.json](./data/items_catalog.json)) is currently English-only (`SKILL.md`), and real-world airline/customs changes require running `packsafe sync` / `audit-rules` rather than live web scraping at query time.
- **Browser WASM Seed vs. Binary `.rl`:** Python CLI/MCP opens the binary `store/packsafe.rl` / `store/packsafe.seed.rl` directly; the browser WASM workbench hydrates `web/seed/packsafe.demo.cypher` (an embedding-free Cypher mirror of `store/packsafe.rl`) via `RelateDb.executeScript` and runs **Exact Alias + Fulltext** search (`resolve_item_exact`, `resolve_item_fulltext`) with no in-browser neural embedding model. 384-dim `fastembed` (`BAAI/bge-small-en-v1.5`) vector cosine hybrid RRF runs in Python CLI/MCP only.
- **Host Orchestration Boundary:** Multi-hop traversal, `SUB_UNIT_OF` subtraction, and `(min_val, max_val]` interval filtering run in Cypher, while 4-scope aggregation arbitration and the `autocommit=False` + `ROLLBACK` solver loop run in mirrored Python (`src/engine/engine.py`) and JS (`web/engine.js`) host code.

---

## Why Embedded Relate Instead of a Remote Neo4j Server

- **Zero-Infrastructure Portability:** The entire 5,048-node / 5,406-edge knowledge graph (`5,063-node / 5,431-edge preloaded` demo cartridge) and fulltext index live inside a single portable `.rl` file. No Docker daemon, JVM heap, or Bolt credentials required.
- **Transactional Rollback Search:** `solve_minimal_packing_fix` tests candidate `split`/`move` mutations inside native Relate transactions (`conn.autocommit = False` + `conn.rollback()`) without mutating the user's store during preview; it reports remaining verification and approval obligations.
- **Route Comparison:** Compare identical baggage across candidate itineraries, returning checkpoint differences and the actual matched `Airline → RuleTier → Evidence` or `Airport → Jurisdiction → RuleTier → Evidence` graph paths. Each candidate is rolled back; missing evidence remains a verification stop. The comparison does not establish that a flight is scheduled or a route is bookable.
- **Example Route Discovery:** A QPP explores a manually invented 20-airport network, then the full engine evaluates each path in rolled-back transactions. Modeled bans are listed separately with evidence; other results are not clearance. The network is not flight data and is neither complete nor bookable.
- **Shared Cypher Traversal + Mirrored Host Orchestration:** Both Python (`relate-db==1.6.0`, [src/engine/engine.py](./src/engine/engine.py)) and Browser WASM (`@relate/relate-wasm@1.6.0`, [web/engine.js](./web/engine.js)) execute the exact same parameterized Cypher graph-traversal contract ([src/engine/queries.json](./src/engine/queries.json)) for multi-hop jurisdiction lookup, `SUB_UNIT_OF` detachment subtraction, `REQUIRES`/`INCOMPATIBLE_WITH`/`CONFLICTS_WITH` checks, temporal `trip_date` filtering, rule-tier arbitration `ORDER BY`, and `Evidence` provenance. Host-language orchestration handles 4-scope aggregation (`per_leg_bag`, `per_leg_person`, `per_customs_entry`, `per_trip`) and the native transactional rollback solver loop (`autocommit=False` + `ROLLBACK` in Python; `begin()` / `rollback()` / `commit()` in WASM 1.6.0).
- **Retrieval Scope (Python vs. Browser WASM):** Python (`src.mcp_server` / CLI) runs 3-way hybrid retrieval (**Exact Alias + Fulltext + `fastembed` `BAAI/bge-small-en-v1.5` vector cosine**; pass `--no-hybrid` for 0s cold-start Fulltext-only mode). The browser WASM workbench runs **Exact Alias + Fulltext search** (`resolve_item_exact`, `resolve_item_fulltext`) with no in-browser neural embedding model.

Try the same source-backed comparison in the workbench's **Route Compare** tab, or locally:

```bash
python -m src.cli route-diff --input data/demo_route_diff.json
```

The example compares three 74 Wh power banks on Singapore Airlines and British Airways for 2026-12-10: PackSafe reports `ban` for Singapore Airlines and `VERIFY_OFFICIAL_PORTAL` for British Airways, not clearance. Open the evidence path to inspect the source or highlight its actual graph edges. To compare an existing traveler's current baggage, including split components, use the workbench or the `compare_routes` MCP tool with `--extended`; candidate itineraries are temporary.

To explore the invented connection network with example baggage, use **Explore example connections** in the workbench, the `discover_routes` MCP tool, or:

```bash
python -m src.cli discover-routes --db store/packsafe.seed.rl --input data/demo_discover_routes.json
```

The sample `SIN -> SYD` connection and operating airline are hypothetical. Its modeled ban is source-backed, but the example does not establish a real service, availability, or clearance. Transit facts are left unknown. See [the QPP profile](./docs/route_discovery_profile.md) for scope and timing.

---

## Use case

International multi-leg trips create overlapping baggage and customs rules that flat checklists miss: a power bank legal on your first leg may be restricted on your connecting airline, a liquid bottle packed in carry-on may fail transit security when `recheck_baggage` is required, and controlled prescription medication triggers destination customs permits (`pre_approval_required`).

**Target audience:** Travelers, travel-planning assistants, and AI agents that need verifiable, privacy-preserving compliance reasoning before packing.

**What connects to what (3-layer property graph):**

1. **Itinerary & Transit Topology:** `(:Traveler)-[:TAKES]->(:Itinerary)-[:HAS_LEG]->(:FlightLeg)-[:DEPARTS|ARRIVES]->(:Airport)` with `(:FlightLeg)-[:OPERATED_BY]->(:Airline)` and `(:FlightLeg)-[:CONNECTS_VIA]->(:Transit {mode, recheck_baggage})-[:NEXT_LEG]->(:FlightLeg)`.
2. **Dual-Domain Jurisdiction Hierarchy:**
   - Aviation Security domain: `(:Airline:Jurisdiction)-[:FOLLOWS_BASELINE]->(:RegBody:Jurisdiction)` (IATA)
   - Geography / Customs domain: `(:Airport:Jurisdiction)-[:IN_COUNTRY]->(:Country:Jurisdiction)-[:IN_BLOC]->(:Bloc:Jurisdiction)` (e.g., `FRA -> DE -> EU`)
   - Both domains enforce scoped interval rules: `(:Jurisdiction)-[:ENFORCES {scope}]->(:RuleTier)-[:APPLIES_TO]->(:RegCategory)`, backed by `(:Evidence {source_url, quote, learned_at})`.
3. **Item Decomposition & Physical Packing (`Split-Pack`):** `(:Item)-[:CONTAINS_COMPONENT {removable, qty, unit_value}]->(:Component)-[:TRIGGERS_CATEGORY]->(:RegCategory)` and `(:Traveler)-[:OWNS]->(:TravelerBag)-[:HOLDS]->(:PackedUnit)-[:INSTANCE_OF]->(:Item|:Component)`, with detached components linked via `(:PackedUnit)-[:SUB_UNIT_OF]->(:PackedUnit)`.

---

## How it uses Relate

- **Mode:** `single file` (`store/packsafe.rl` and `store/packsafe.seed.rl`)
- **Why this mode:**
  - **Local privacy:** Personal itineraries, prescription medications, and bag contents stay 100% on-device and are never uploaded to a remote database.
  - **Portable graph cartridge:** A single `.rl` file bundles topology for 248 countries, 248 airlines, 3,500 airports, 189 `RuleTier`s, 640 catalog items, `(:Evidence)` nodes, and active packing state, running the same Cypher contract in Python `relate-db` and in-browser `@relate/relate-wasm`. Topology is not policy coverage or proof that a carrier currently operates; three suspect listings are quarantined outside the graph.
- **Schema & Ontology Constraints ([schema.cypher](./schema.cypher)):** Explicit `IS UNIQUE` / `IS NODE KEY` constraints on all 14 core labels (`RegCategory`, `Airline`, `Country`, `Airport`, `RuleTier`, `Evidence`, `Item`, `Component`, etc.), `IS NOT NULL` ontology invariants (`RuleTier.action`, `RuleTier.placement`, `Evidence.source_url`, `Evidence.quote`, `Evidence.provenance_tier`, `Transit.recheck_baggage`, `ENFORCES.scope`), plus Fulltext (`item_ft`) and 384-dim Vector (`item_vec`) indexes—executed idempotently during `src/ingest/ingest.py` and verified by `src/engine/test_graph_constraints.py`.
- **What the graph models:**
  - **Interval-first dual-domain depth override:** Evaluates Aviation Security and Geography/Customs independently, filters half-open `RuleTier` intervals `(min_val, max_val]` first, then resolves specificity by path depth (`Airport/Airline > Country > Bloc/RegBody`) so an airline tightening `100–160Wh` never shadows IATA's `0–100Wh` baseline.
  - **Transit `ENFORCES.scope` matrix:** Origin triggers `security_airside`; transit triggers `security_airside` for carry-on, `security_airside` for checked only when `recheck_baggage = true`, and `customs_landside` when `mode = 'landside'`; destination triggers `customs_landside`.
  - **Anti-ghost `Split-Pack`:** Detaching a removable drone battery into carry-on creates a child `(:PackedUnit)-[:SUB_UNIT_OF]->(parent)` and subtracts `COALESCE(SUM(child.qty), 0)` so the battery is never double-counted.
  - **Retrieval (Python Hybrid vs. WASM Fulltext):** Python defaults to exact alias + Fulltext + `fastembed` (`BAAI/bge-small-en-v1.5`) vector cosine (`--no-hybrid` available for 0s cold-start Fulltext-only mode); Browser WASM runs exact alias + Fulltext search without an in-browser neural embedding model.

### Why Property Graph & Transactional Rollback (Instead of Relational Tables)

International multi-leg trips involve **stateful physical containment** (`PackedUnit -[:SUB_UNIT_OF]-> PackedUnit`), **multi-leg transit state propagation** (`FlightLeg -[:CONNECTS_VIA {mode, recheck_baggage}]-> Transit`), **rule conflict graphs** (`RuleTier -[:CONFLICTS_WITH]- RuleTier`), and **speculative plan search** (`autocommit=False` + `ROLLBACK`). Expressing detachable sub-components, cross-bag moves, and conflicting regulations in Cypher is natural and self-contained—no nullable parent foreign keys, polymorphic join tables, or client-side SQL re-implementation.

#### Core Cypher Queries ([src/engine/queries.json](./src/engine/queries.json))

**1. End-to-End Compliance Graph Query (`evaluate_itinerary_compliance_graph`):**
Combines flight legs, transit `recheck_baggage`/`mode` state, `SUB_UNIT_OF` quantity subtraction, 3-hop `Airport -> Country -> Bloc` + `Airline -> RegBody` traversal, `(min_val, max_val]` interval filtering, and `Evidence` provenance in one Cypher query:

```cypher
MATCH (it:Itinerary {id: $itinerary_id})-[:HAS_LEG]->(leg:FlightLeg)
MATCH (leg)-[:DEPARTS]->(orig:Airport), (leg)-[:ARRIVES]->(dest:Airport), (leg)-[:OPERATED_BY]->(al:Airline)
OPTIONAL MATCH (leg)-[:CONNECTS_VIA]->(tr:Transit)-[:NEXT_LEG]->(next_leg:FlightLeg)-[:OPERATED_BY]->(next_al:Airline)
WITH leg, orig, dest, al, tr, next_al
MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(target)
OPTIONAL MATCH (target)-[:TRIGGERS_CATEGORY]->(direct_rc:RegCategory)
OPTIONAL MATCH (target)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(comp_rc:RegCategory)
OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
WITH leg, orig, dest, al, tr, next_al, b, u, target, direct_rc, rel, c, comp_rc,
     COALESCE(SUM(child.qty), 0) AS detached_qty
WITH leg, orig, dest, al, tr, next_al, b, u, target, direct_rc, rel, c, comp_rc,
     CASE WHEN c IS NULL THEN u.qty ELSE u.qty * (rel.qty - detached_qty) END AS eff_qty,
     COALESCE(comp_rc, direct_rc) AS rc,
     CASE WHEN c IS NULL THEN u.unit_value ELSE rel.unit_value END AS eff_val
WHERE rc IS NOT NULL AND eff_qty > 0
MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc)
WHERE r.placement = b.bag_type
  AND (r.is_catch_all = true OR (eff_val IS NOT NULL AND (r.min_val IS NULL OR eff_val > r.min_val) AND (r.max_val IS NULL OR eff_val <= r.max_val)))
OPTIONAL MATCH p_av = (al)-[:FOLLOWS_BASELINE*0..3]->(j)
OPTIONAL MATCH p_av_next = (next_al)-[:FOLLOWS_BASELINE*0..3]->(j)
OPTIONAL MATCH p_orig = (orig)-[:IN_COUNTRY|IN_BLOC*0..3]->(j)
OPTIONAL MATCH p_dest = (dest)-[:IN_COUNTRY|IN_BLOC*0..3]->(j)
...
OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence)
```

**2. Anti-Ghost Component Detachment (`get_attached_component_exposures`) & Rule Conflict Graph (`get_rule_conflicts`):**

```cypher
-- Subtract detached SUB_UNIT_OF child quantities so a detached drone battery is never double-counted
MATCH (t:Traveler {id: $traveler_id})-[:OWNS]->(b:TravelerBag)-[:HOLDS]->(u:PackedUnit)-[:INSTANCE_OF]->(i:Item)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(rc:RegCategory)
OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
WITH b, u, i, rel, c, rc, COALESCE(SUM(child.qty), 0) AS detached_qty
WITH b, u, i, rel, c, rc, rel.qty - detached_qty AS remaining_qty
WHERE remaining_qty > 0
RETURN u.id AS packed_unit_id, b.bag_type AS placement, c.id AS component_id, (u.qty * remaining_qty) AS qty, rel.unit_value AS unit_value;

-- Traverse explicit CONFLICTS_WITH edges between competing RuleTiers
MATCH (r1:RuleTier {id: $rule_id})-[c:CONFLICTS_WITH]-(r2:RuleTier)
RETURN r2.id AS conflicting_rule_id, r2.action AS action, c.reason AS reason;
```

**3. Illustrative Route Paths (`discover_illustrative_routes`):**

```cypher
MATCH p=(o:Airport {code:$origin}) ((x)-[:ILLUSTRATIVE_ROUTE]->(y)){1,3} (d:Airport {code:$destination})
WHERE all(r IN relationships(p) WHERE r.batch_id=$batch_id)
  AND all(n IN nodes(p) WHERE single(m IN nodes(p) WHERE m=n))
  AND length(p)<=$max_legs
RETURN p, [n IN nodes(p) | n.code] AS codes, [r IN relationships(p) | r.airline] AS airlines
ORDER BY length(p), codes, airlines LIMIT $limit
```

Edges are created only in a temporary transaction from the invented sample. This query discovers paths; it does not decide compliance. PackSafe evaluates each result with its complete engine afterward.

| Capability | Relate Property Graph (PackSafe) | Relational Tables + Foreign Keys |
| :--- | :--- | :--- |
| **Multi-leg transit & jurisdiction** | Single Cypher query propagates `recheck_baggage`, `mode`, `Airport -> Country -> Bloc` | Multi-table self-joins + recursive CTEs |
| **Component detachment (`Split-Pack`)** | `SUB_UNIT_OF` edge + `OPTIONAL MATCH` subtraction | Nullable parent FK columns + reconciliation |
| **Transactional fix search** | Native `autocommit=False` + `ROLLBACK` search in `solve_minimal_packing_fix` | Manual savepoint / shadow-copy rollback |
| **Neo4j 5.x & WASM portability** | Single `.rl` file + shared [src/engine/queries.json](./src/engine/queries.json) verified for Neo4j 5.x & WASM | Separate server DB vs. client-side SQLite/DuckDB |

---

## Setup and run

### Prerequisites

- **Python:** `>= 3.11` (tested on Python 3.12)
- **Pinned Relate versions:** `relate-db==1.6.0` (Python) and `@relate/relate-wasm@1.6.0` (vendored locally under [web/vendor/relate-wasm/](./web/vendor/relate-wasm/) for offline reliability)
- **Optional:** `Node.js` (only if running [web/verify_wasm.mjs](./web/verify_wasm.mjs)) and `GNU make`

### 1. Install dependencies

Using `uv` (recommended) or `pip`:

```powershell
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

```bash
# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

*(Hybrid `fastembed` vector retrieval is included in `requirements.txt` and enabled by default in `src.mcp_server`; pass `--no-hybrid` to disable it for 0s cold-start Fulltext-only mode.)*

### 2. Run the 3-act CLI compliance demo (0s cold start, no API keys)

```powershell
# Windows PowerShell (copy seed to mutable working store if not present, then run demo)
if (-not (Test-Path store\packsafe.work.rl)) { Copy-Item store\packsafe.seed.rl store\packsafe.work.rl }
python -m src.engine.demo --db store/packsafe.work.rl
```

```bash
# macOS / Linux (or simply: make demo)
cp -n store/packsafe.seed.rl store/packsafe.work.rl || true
python -m src.engine.demo --db store/packsafe.work.rl
```

Add `--json` to inspect the full Agent-ready JSON output across Act 1 (initial `PEK -> SIN (recheck_baggage: true) -> LHR` check), Act 2 (`Split-Pack` `split` + `move`), and Act 3 (`register_rule_with_evidence` with `verify=false` advisory vs. `verify=true` `override_mode: "exception"`).

### 3. Run the 20-case automated evaluation suite

```powershell
# Windows PowerShell (or: make eval)
Copy-Item -Force store\packsafe.seed.rl store\packsafe.work.rl
python -m src.eval --db store/packsafe.work.rl
```

### 4. Launch the Browser Relate WASM Workbench

Always launch the HTTP server from the **repository root** so `/store/packsafe.rl` and `/src/engine/queries.json` resolve without CORS or path-traversal errors:

```bash
python -m http.server 8765
```

Then open **[http://localhost:8765/web/](http://localhost:8765/web/)** in your browser:

- Follow the in-place **3-Step Guided Stepper** (`1. Inspect Risks -> 2. Pack & Fix -> 3. Guardrails`, or **Show All**) directly under the Boarding Pass: click airport checkpoints (`PEK` / `SIN` / `LHR`) to filter leg risks, or click **New Custom Trip** to assemble any multi-leg itinerary (including EU 3-hop `FRA -> DE -> EU`);
- Drag & drop items between **Carry-on Bag** and **Checked Bag**, use one-click **Quick-Add** chips, or trigger **Auto-Fix** / **Split-Pack** (`split` / `move`) and **Evidence Guardrails** (`verify=false` advisory vs. `verify=true` exception) on the in-browser WASM copy;
- Open **Graph Explorer** to visually pan, `Ctrl+Scroll` zoom, drag, filter, and inspect the live node-link property graph (`FRA -> DE -> EU`, `SUB_UNIT_OF`, `ENFORCES`, `BACKED_BY`), or run read-only Cypher queries in **Cypher Console**.

### 5. Connect an External Agent via MCP (`src/mcp_server`)

PackSafe exposes 5 core MCP tools (`resolve_items`, `setup_trip_baggage`, `check_itinerary_compliance`, `apply_split_pack`, `register_rule_with_evidence`). Enable `--extended` for seven additional tools including `compare_routes`, `discover_routes` and the rollback solver. For a directly packed item, `battery_state` can be `installed`, `spare`, `detached`, or `unknown`; omission uses the catalog default. For power banks, an unknown or installed state requires verification unless an independent ban applies. Devices with components use Split-Pack instead. Pass `compact: true` to reduce the compliance payload.

**Claude Code / Cursor MCP config snippet** (adjust the workspace path to your local clone):

```json
{
  "mcpServers": {
    "relate-native": {
      "command": "/path/to/relate",
      "args": ["serve", "--mcp", "stdio", "--read-only", "--database", "/path/to/packsafe/store/packsafe.seed.rl"],
      "env": {"DO_NOT_TRACK": "1"}
    },
    "packsafe": {
      "command": "/path/to/packsafe/.venv/bin/python",
      "args": ["-m", "src.mcp_server", "--db", "/path/to/packsafe/store/packsafe.work.rl", "--extended"],
      "env": {"PYTHONPATH": "/path/to/packsafe"}
    }
  }
}
```

The native server requires Relate CLI 1.6.0 and is read-only for graph exploration; the domain server offers structured compliance decisions and may mutate its working store. On Windows, use `.venv\\Scripts\\python.exe` as `"command"`. Pass `--no-hybrid` for Fulltext + exact matching only. See [the reproducible MCP session](./docs/mcp-session.md) for both servers and a copy-safe demonstration.

---

## Where the data lives

- **Preloaded demo cartridge:** [store/packsafe.rl](./store/packsafe.rl) (`5,063` nodes / `5,431` relationships) — includes 248 countries, 248 airlines, 3,500 airports, 189 seed `RuleTier`s, 640 catalog items, a multi-leg itinerary, and explicitly synthetic learned candidates. Rebuild via `python -m src.ingest.preload_demo --seed store/packsafe.seed.rl --output store/packsafe.rl`.
- **Clean baseline seed:** [store/packsafe.seed.rl](./store/packsafe.seed.rl) — rule and catalog data, a topology itinerary, and no traveler baggage (`5,048` nodes / `5,406` edges). Rebuild via `python -m src.ingest --output store/packsafe.seed.rl`.
- **Mutable working store:** `store/packsafe.work.rl` (`.gitignore`d) — auto-initialized from `store/packsafe.seed.rl` by `make demo`, `make eval`, and `make reset` so `store/packsafe.rl` is never mutated during local runs.
- **Rule & item sources:** [data/rules/](./data/rules/), [data/items_catalog.json](./data/items_catalog.json), [data/eval_cases.json](./data/eval_cases.json).

---

## Evaluation, Coverage Boundaries & Disclosures

- **FAA-source checkpoint variants:** The [FAA-derived labels](./docs/faa_checkpoint_report.md) cover 58 product/placement variants from five closely related battery groups. Coverage is **21/58**, selective accuracy **21/21**, and false allows **0/36** on this narrow set. The variants reuse one FAA FAQ, overlap sources used during development, and are neither independently annotated nor representative. A chemistry assumption was clarified after the first evaluation.
- **Other internal reports:** The refreshed [36-case](./docs/internal_benchmark_36_report.json) and [8-case](./docs/holdout_report.md) results retain their original labels and expose mismatches. The older fixed-seed report predates evidence quarantine. None is an independently annotated holdout.
- **60-scenario disagreement analysis ([report](./docs/benchmark_report.md)):** The reference labels were generated by PackSafe itself. Previous 60/60 accuracy and statistical superiority claims were invalid and have been withdrawn. The suite can show disagreement, but does not measure accuracy or safety.
- **24-Case Internal Mixed Regression Comparison ([docs/real_world_comparison.md](./docs/real_world_comparison.md) · `python -m src.eval.real_world_12`):**
  - The 24-case suite includes a synthetic co-pack regression and is not an independent holdout. The keyword baseline uses different rule logic; evidence-field metrics use different definitions across arms and do not verify source applicability. See the report for the exact definitions.
  - **24-Case Offline Regression:** PackSafe has **3/24** exact matches and **21/24** verification stops; the `rw_13`–`rw_24` subset is **1/12** exact. Baselines have different information and the cases were authored during development.
  - **12-Case Historical Web-LLM Subset:** The current PackSafe version has **2/12** exact matches, 10 abstentions and 2/12 cases with evidence fields present. The LLM runs used an earlier snapshot and are not a controlled comparison with the current version.

| Approach | Accuracy | Passed | False-Allow Hallucinations | Full Evidence Traceability (`source_url` + `quote` + `effective_date`) |
| :--- | ---: | ---: | ---: | ---: |
| **ChatGPT Web (Default, Instant / Med / High + Search)** | 66.7%–83.3% | 8–10/12 | 1–3 (`rw_04`, `rw_05`, `rw_07`) | 25.0%–33.3% |
| **Gemini 4 Neon (Low / Med / High)** | 75.0% | 9/12 | 2–3 (`rw_04`, `rw_05`, `rw_06`) | 0.0%–16.7% |
| **Gemini 4 Hydrogen (Low / Med / High + Search)** | 75.0%–91.7% | 9–11/12 | 0–3 (`rw_04`, `rw_05`, `rw_06`) | 16.7% |
| **Flat Single-Leg Keyword Baseline (Offline)** | 66.7% | 8/12 | 4 | 0.0% |
| **Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | 91.7% | 11/12 | 1 | 91.7% |
| **PackSafe + Relate Graph Engine (Offline, current version)** | **16.7% (2/12 + 10 abstained)** | **2/12** | **0/10 under this suite's definition** | **16.7% (2/12 evidence fields present)** |

*(Live web-LLM runs were evaluated blind on 2026-12-08 with zero repository context against the pre-`c85032e` rule snapshot before the `battery_state` and UK-medication scope updates; those historical Web-LLM scores are not re-scored head-to-head against the updated rule set. Full breakdown in [docs/real_world_comparison.md](./docs/real_world_comparison.md).)*

- **Rule Coverage & Provenance Boundaries:** The store has **189 `RuleTier`s**: **31 `primary_excerpt`** records with matched text and **158 `candidate_submission`** records. Five of the matched IATA rules are also unverified for carrier applicability and cannot govern formal decisions. Uncovered checkpoints require `VERIFY_OFFICIAL_PORTAL`; a quotation match does not establish legal validity, applicability or currency. See [docs/EVIDENCE_REVIEW.md](./docs/EVIDENCE_REVIEW.md).
- **Public data sources:** Each rule records its own source and review status. Source links and summaries are leads for verification, not evidence that every interpretation has been independently validated.
- **Synthetic/demonstration notice & disclaimer:** Demo itineraries, sample packing instances, and `agent_learned` example rules are synthetic demonstration data. Always verify final baggage and customs requirements with official airline and government portals before travel.
- **AI & Third-Party Disclosure:** Built with **Antigravity (Gemini)** for code generation, refactoring, and test authoring. Third-party libraries: `relate-db==1.6.0`, `@relate/relate-wasm@1.6.0`, `mcp==2.3.0`, and `fastembed`.
- **License:** [MIT](./LICENSE)
