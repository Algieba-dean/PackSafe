# PackSafe — 30-Second Judge Guide

> **Live Zero-Install Relate WASM Workbench:** **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**
> **One-Command Local Verification:** `bash scripts/judge-demo.sh` (or `make verify`)
> **Windows PowerShell 1-Liner:** `python -m src.cli verify --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q`

---

## 1. 30-Second Browser Demo (Zero Clone)

Open **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**:

1. **Default Multi-Leg Conflict (`PEK -> SIN (recheck=true) -> LHR`):** Hydrated from `web/seed/packsafe.demo.cypher` (an embedding-free Cypher mirror of `store/packsafe.rl` running 100% in-browser via `@relate/relate-wasm@1.6.0`).
2. **Click `Auto-Fix` (Relate Transactional Rollback Solver):**
   - Uses native Relate transactions (`autocommit=False` + `ROLLBACK` in Python; `db.begin()` + `db.rollback()` / `db.commit()` in `@relate/relate-wasm@1.6.0`) to detach the drone's `18.9Wh` battery via `(:PackedUnit)-[:SUB_UNIT_OF]->(:PackedUnit)` into `carry_on`, flipping the checked-baggage `ban` while preserving the drone chassis.
   - Inspect **Mini Relationship Chain** and **Official Evidence** (`source_url`, `quote`, `effective_date`, `provenance_tier`) on every decision. Core routes (`PEK -> SIN -> LHR`) and **17/24 (70.8%)** real-world eval cases trace 100% of checkpoints to curated official primary excerpts (`provenance_tier: "primary_excerpt"`), while template-backed checkpoints fall back to explicitly tagged `baseline_template` advisories and abstain with `VERIFY_OFFICIAL_PORTAL`.
3. **Explore the Property Graph:** Click **Graph Explorer** to inspect `Airport -> Country -> Bloc` (`FRA -> DE -> EU`), `SUB_UNIT_OF`, `REQUIRES`, `INCOMPATIBLE_WITH`, `ENFORCES`, and `BACKED_BY` edges, or run Cypher in **Cypher Console**.
4. **Modify & Export:** Use **Remove** / **Add Item** / **New Custom Trip** and **Export** a printable packing checklist.

---

## 2. One-Command Local Verification (`scripts/judge-demo.sh`)

```bash
bash scripts/judge-demo.sh
```

```powershell
# Windows PowerShell
python -m src.cli verify --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q
```

Runs 4 checks end-to-end in ~30 seconds:
1. **SHA-256 & Provenance Audit (`src.cli verify`):** Confirms `store/packsafe.seed.rl` matches `data/rules/*.json` + `data/items_catalog.json`, `data/benchmark_60.json` matches `data/benchmark_60.sha256`, `0` missing/invalid `Evidence` nodes (with `provenance_tier` counts), and `0` PII leaks.
2. **24-Case Real-World Public-Rule Comparison (`src.eval.real_world_12`):**
   - **24-Case Offline (`rw_01`–`rw_24`):** Flat Keyword **62.5% (15/24, 40.0% unsafe misses)** vs. Raw 1-Hop Cypher **75.0% (18/24, 25.0% unsafe misses)** vs. PackSafe + Relate **83.3% exact match (20/24; 11/12 = 91.7% on holdout `rw_13`–`rw_24`, 0/20 = 0.0% unsafe misses, 24/24 = 100.0% safe-or-exact coverage, 17/24 = 70.8% all-checkpoint `primary_excerpt`, 4/24 `VERIFY_OFFICIAL_PORTAL` abstentions)**.
   - **12-Case Live Web-LLM Subset (`rw_01`–`rw_12`, 9 blind runs of ChatGPT Web, Gemini 4 Neon, Gemini 4 Hydrogen):** Live LLMs scored **66.7%–91.7%** accuracy and **0.0%–33.3%** full evidence traceability vs. PackSafe **75.0% exact (9/12, 100% safe-or-exact, 0 unsafe misses, 58.3% all-checkpoint `primary_excerpt`)** ([docs/real_world_comparison.md](./real_world_comparison.md)).
3. **Relate WASM Parity (`node web/verify_wasm.mjs`):** Verifies `@relate/relate-wasm@1.6.0` executes the exact same `src/engine/queries.json` Cypher graph-traversal contract (including `trip_date` filtering, rule-winner arbitration `ORDER BY`, and native `begin()` / `rollback()` / `commit()` transactions; Exact Alias + Fulltext search in-browser; Python adds `fastembed` vector cosine) with identical node/edge counts (`6,035` nodes / `6,932` edges).
4. **Full Pytest Suite (`pytest -q`):** Verifies [schema.cypher](../schema.cypher) ontology constraints, `REQUIRES` / `INCOMPATIBLE_WITH` multi-step rollback solving, cross-bag aggregation, boundary safety, Neo4j 5.x Cypher compatibility (`src/engine/test_neo4j_compat.py`), and MCP server tools.

---

## 3. Why Relate Property Graph (Instead of SQL)

- **Physical Component Decomposition (`SUB_UNIT_OF`):** Detaching a drone battery subtracts `COALESCE(SUM(child.qty), 0)` in Cypher (`evaluate_itinerary_compliance_graph`, `get_attached_component_exposures`) so the battery is never double-counted.
- **Cross-Item & Cross-Bag Constraint Edges (`REQUIRES` / `INCOMPATIBLE_WITH`):**
  - `(Drone)-[:REQUIRES]->(Battery)`: Dropping a detached battery flags the host drone as inoperable (`check_requires_dependencies`), preventing the solver from accepting a broken drop.
  - `(Aerosol)-[:INCOMPATIBLE_WITH]->(RegCategory {code: 'lithium_battery'})`: Co-packing pressurized aerosols with lithium batteries or detached drone batteries in the same `TravelerBag` triggers a `ban` (`check_bag_incompatibilities`), forcing depth-2 multi-bag solutions (`move` + `split`).
- **Transactional Rollback Search (`solve_minimal_packing_fix`):** Evaluates candidate `split`/`move`/`drop` sequences inside native Relate transactions (`autocommit=False` + `ROLLBACK`) without mutating the store.
- **Neo4j 5.x Portability:** `src/engine/test_neo4j_compat.py` verifies `src/engine/queries.json` and `web/seed/packsafe.seed.cypher` against Neo4j 5.x syntax (with optional live `NEO4J_URI` parity execution).

---

## 4. Key Artifacts

- [README.md](../README.md) — Architecture, quick-start example, and evaluation tables
- [docs/mcp-session.md](./mcp-session.md) — Real 5-tool MCP Agent end-to-end session (`compact=true` payload reduction)
- [docs/real_world_comparison.md](./real_world_comparison.md) — 24-case offline + 12-case live web-LLM comparison
- [docs/benchmark_report.md](./benchmark_report.md) — 60-scenario pre-registered McNemar benchmark (`60/60` vs. `51/60` Flat Baseline `p = 0.00390625` and `39/60` Raw Cypher `p = 9.5e-07`, incl. 15 compound adversarial cases)
- [schema.cypher](../schema.cypher) — Explicit `IS UNIQUE` / `IS NODE KEY` / `IS NOT NULL` ontology constraints and Fulltext/Vector indexes
- [src/engine/queries.json](../src/engine/queries.json) — Shared Cypher contract across Python CLI, MCP Server, Relate WASM, and Neo4j 5.x
