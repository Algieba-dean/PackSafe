# PackSafe

> **30-Second Judge Summary**
> 1. **Pain Point:** Multi-leg international flights collide across airline security, transit `recheck_baggage` / `landside` customs, and EU/country laws that flat checklists miss.
> 2. **Graph & Multi-Hop Advantage:** 338-node / 427-edge seed (350-node / 446-edge preloaded) Relate graph (17 countries, 23 airports, 20 airlines, 83 `RuleTier`s, 106 catalog items) with 3-hop `Airport -> Country -> Bloc`, `SUB_UNIT_OF` anti-ghost split-pack, and `Evidence` `effective_date` provenance.
> 3. **Eval, Baseline & MCP Compact:** **20/20 (100% pass, 0% FNR, 0% FPR)** on PackSafe vs. **0/20 (53.3% FNR, 20% FPR)** on a flat single-leg keyword baseline, cross-checked **10/10** against an independent pure-Python oracle; `compact=true` on MCP `check_itinerary_compliance` trims payload bytes by **78.7%**.
> 4. **Live Browser WASM Demo:** [https://algieba-dean.github.io/PackSafe/web/](https://algieba-dean.github.io/PackSafe/web/) (deep links: `?act=1..3`, `?preset=rule_tiers`).
> 5. **Zero-Clone Verification:** `git clone https://github.com/Algieba-dean/PackSafe.git && cd PackSafe && python -m unittest discover -s src -p "test_*.py" && node web/verify_wasm.mjs`

**Offline-first cross-border travel compliance graph memory and multi-hop Cypher reasoning engine for AI Agents, powered by Relate.**

PackSafe gives external coding and travel-assistant agents (Claude Code, Cursor, or any MCP client) deterministic baggage and customs compliance checks over a portable single-file Relate graph (`.rl`), with identical Cypher reasoning across Python CLI, MCP Server, and in-browser Relate WASM.

![PackSafe Browser Relate WASM Workbench](./docs/workbench-preview.png)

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
  - **Portable graph cartridge:** A single `.rl` file (`2.6 MB`) bundles baseline rules across 17 countries, 20 airlines, 23 airports, 83 `RuleTier`s, 106 catalog items, auditable `(:Evidence)` nodes (`effective_date` provenance), and active packing state, running identically in Python `relate-db` and in-browser `@relate/relate-wasm`.
- **What the graph models:**
  - **Interval-first dual-domain depth override:** Evaluates Aviation Security and Geography/Customs independently, filters half-open `RuleTier` intervals `(min_val, max_val]` first, then resolves specificity by path depth (`Airport/Airline > Country > Bloc/RegBody`) so an airline tightening `100–160Wh` never shadows IATA's `0–100Wh` baseline.
  - **Transit `ENFORCES.scope` matrix:** Origin triggers `security_airside`; transit triggers `security_airside` for carry-on, `security_airside` for checked only when `recheck_baggage = true`, and `customs_landside` when `mode = 'landside'`; destination triggers `customs_landside`.
  - **Anti-ghost `Split-Pack`:** Detaching a removable drone battery into carry-on creates a child `(:PackedUnit)-[:SUB_UNIT_OF]->(parent)` and subtracts `COALESCE(SUM(child.qty), 0)` so the battery is never double-counted.
  - **Hybrid retrieval + fast exact-alias short-circuit:** Defaults to exact alias + Fulltext + `fastembed` (`BAAI/bge-small-en-v1.5`) vector fusion (`--no-hybrid` available for 0s cold-start Fulltext-only mode).

### Why Relate Graph vs. Multi-Table SQL + Recursive CTE

| Capability | Relate Property Graph (PackSafe) | Multi-Table SQL + Recursive CTE |
| :--- | :--- | :--- |
| **Multi-hop jurisdiction & transit** | Native 3-hop path match (`Airport -> Country -> Bloc`) + `Transit` flags in one Cypher query | Multiple self-joins and recursive CTEs across airport/country/bloc tables |
| **Component detachment (`Split-Pack`)** | Explicit `SUB_UNIT_OF` edge + `OPTIONAL MATCH` subtraction | Nullable parent FK columns + multi-table join reconciliation |
| **Evidence & rule growth** | `(:RuleTier\|Item)-[:BACKED_BY]->(:Evidence)` attached directly to any node | Polymorphic join tables or rigid foreign-key schemas |
| **Cross-runtime portability** | Single `.rl` file + shared [src/engine/queries.json](./src/engine/queries.json) across Python & browser WASM | Separate server DB engine vs. client-side SQLite/DuckDB re-implementation |

---

## Setup and run

### Prerequisites

- **Python:** `>= 3.11` (tested on Python 3.12)
- **Pinned Relate versions:** `relate-db==1.5.0` (Python) and `@relate/relate-wasm@1.5.0` (vendored locally under [web/vendor/relate-wasm/](./web/vendor/relate-wasm/) for offline reliability)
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

Then open **http://localhost:8765/web/** in your browser:

- Inspect the preloaded `PEK -> SIN -> LHR` compliance report, or click **New Custom Trip** to assemble any multi-leg airport/airline/transit itinerary (including EU 3-hop `FRA -> DE -> EU`);
- Run live **Split-Pack** (`split` / `move`), **Add Item to Bag** (catalog or unknown items), and **Evidence Guardrails** (`verify=false` advisory vs. `verify=true` exception) writes on the in-browser WASM copy;
- Open **Graph Explorer** to visually pan, zoom, drag, filter, and inspect the live node-link property graph (`FRA -> DE -> EU`, `SUB_UNIT_OF`, `ENFORCES`, `BACKED_BY`), or run read-only Cypher queries in **Cypher Console**.

### 5. Connect an External Agent via MCP (`src/mcp_server`)

PackSafe exposes 5 MCP tools (`resolve_items`, `setup_trip_baggage`, `check_itinerary_compliance`, `apply_split_pack`, `register_rule_with_evidence`) and includes [SKILL.md](./SKILL.md) with agent usage instructions. Pass `compact: true` to `check_itinerary_compliance` to strip `allow` entries and verbose fields (e.g., **78.7%** smaller JSON payload on the demo itinerary while keeping `decisive_edges` and `official_portals`).

**Claude Code / Cursor MCP config snippet** (adjust the workspace path to your local clone):

```json
{
  "mcpServers": {
    "packsafe": {
      "command": "/path/to/packsafe/.venv/bin/python",
      "args": ["-m", "src.mcp_server", "--db", "/path/to/packsafe/store/packsafe.work.rl"]
    }
  }
}
```

On Windows, use `.venv\\Scripts\\python.exe` as `"command"`. Hybrid vector+Fulltext fusion (`fastembed`) is enabled by default; pass `--no-hybrid` in `"args"` to run Fulltext + exact matching only.

---

## Where the data lives

- **Preloaded demo cartridge:** [store/packsafe.rl](./store/packsafe.rl) (`2.6 MB`, `350` nodes / `446` relationships) — ready out of the box with 17 countries, 20 airlines, 23 airports, 83 `RuleTier`s, 106 catalog items, 1 multi-leg itinerary (`PEK -> SIN -> LHR`), 1 `Split-Pack` (`SUB_UNIT_OF`) topology, and 2 `(:Evidence)`-backed learned rules. Rebuild deterministically via `python -m src.ingest.preload_demo --seed store/packsafe.seed.rl --output store/packsafe.rl` (or `make reset-demo`).
- **Clean baseline seed:** [store/packsafe.seed.rl](./store/packsafe.seed.rl) — contains only baseline rules, items, and official `Evidence` nodes (338 nodes / 427 edges, 0 session nodes). Rebuild via `python -m src.ingest --output store/packsafe.seed.rl` (or `make ingest`).
- **Mutable working store:** `store/packsafe.work.rl` (`.gitignore`d) — auto-initialized from `store/packsafe.seed.rl` by `make demo`, `make eval`, and `make reset` so `store/packsafe.rl` is never mutated during local runs.
- **Rule & item sources:** [data/rules/](./data/rules/), [data/items_catalog.json](./data/items_catalog.json), [data/eval_cases.json](./data/eval_cases.json).

---

## Evaluation, Disclosures & License

- **Fixed-seed evaluation ([docs/eval_report.md](./docs/eval_report.md) · [docs/eval_report.json](./docs/eval_report.json)):** **20/20 (100.0%)** pass rate, **0/15 (0.0%)** false negatives on hazards/controlled meds, **0.0%** false positives, **100.0%** evidence traceability, **100.0%** scope matrix match; **0/20 (53.3% FNR, 20.0% FPR)** on the flat single-leg keyword baseline (`python -m src.eval.baseline_vs_graph`) and **10/10** match against `PurePythonOracle` (`python -m src.eval.oracle`).
- **Public data sources & snapshot date:** Rules were compiled on `2026-12-07` from public aviation and customs guidelines (`IATA DGR`, `CAAC`, `Singapore CAAS/HSA`, `Japan MLIT/MHLW`, `EU 2015/1998` across `DE/FR/NL/ES/IT`, `UK CAA/Home Office`, `US FAA/TSA`, `Australia ABF/CASA`, `Canada CATSA/CBSA`, `South Korea MOLIT/KCS`, `Switzerland FOCA/BAZG`, `Thailand CAAT`, `UAE GCAA/MOHAP`, `Qatar QCAA/MOPH`, and 20 airline policies).
- **Synthetic/demonstration notice & disclaimer:** Demo itineraries, sample packing instances, and `agent_learned` example rules are synthetic demonstration data. Always verify final baggage and customs requirements with official airline and government portals before travel.
- **AI & Third-Party Disclosure:** Built with **Antigravity (Gemini)** for code generation, refactoring, and test authoring. Third-party libraries: `relate-db==1.5.0`, `@relate/relate-wasm@1.5.0`, `mcp==2.3.0`, and `fastembed`.
- **License:** [MIT](./LICENSE)
