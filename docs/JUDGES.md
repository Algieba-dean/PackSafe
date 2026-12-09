# PackSafe — 30-Second Judge Guide

> **Live Zero-Install Relate WASM Workbench:** **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**
> **One-Command Local Verification:** `bash scripts/judge-demo.sh` (or `make verify`)
> **Windows PowerShell 1-Liner:** `python -m src.cli verify --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q`

---

## 1. 30-Second Browser Demo (Zero Clone)

Open **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**:

1. **Default Multi-Leg Conflict (`PEK -> SIN (recheck=true) -> LHR`):** Hydrated from `web/seed/packsafe.demo.cypher` (an embedding-free Cypher mirror of `store/packsafe.rl` running 100% in-browser via `@relate/relate-wasm@1.6.0`). Note: the checked spare-battery violation is already present at `PEK`; enabling `recheck_baggage` at `SIN` adds another checkpoint where it must be addressed.
2. **Click `Auto-Fix` (Relate Transactional Rollback Solver):**
   - **Default Real-Rule Showcase (`PEK -> SIN -> LHR`):** Native Relate transactions move the checked `77Wh` spare battery into carry-on, resolving that ban. The liquid still requires official verification and medication obligations remain visible.
   - **Component `Split-Pack` Showcase (`SUB_UNIT_OF`):** To inspect physical `(:PackedUnit)-[:SUB_UNIT_OF]->(:PackedUnit)` battery detachment (`18.9Wh` drone battery) without conflating spare vs. installed evidence, use Step 2 (**Baggage Trays & Split-Pack**) or `step_6_synthetic_split_pack_showcase` in `judge_experiment.py` (explicitly labeled `SYNTHETIC_DEMO_RULE`).
   - Inspect the relationship chain and source fields on every decision. In **11/24** author-designed mixed regression cases, every returned decision has non-empty evidence fields. Field presence alone does not establish source applicability or exact quotation.
3. **Explore the Property Graph:** Click **Graph Explorer** to inspect `Airport -> Country -> Bloc` (`FRA -> DE -> EU`), `SUB_UNIT_OF`, `REQUIRES`, `INCOMPATIBLE_WITH`, `ENFORCES`, and `BACKED_BY` edges, or run Cypher in **Cypher Console**.
4. **Modify & Export:** Use **Remove** / **Add Item** / **New Custom Trip** and **Export** a printable packing checklist.

---

## 2. One-Command Local Verification (`scripts/judge-demo.sh`)

```bash
# 5-second Judge Experiment (temp copy of store/packsafe.seed.rl, relate-db==1.6.0)
bash scripts/judge-demo.sh --quick

# Full Verification Suite (24-case + 8-case adversarial regression + WASM 1.6.0 + full pytest)
bash scripts/judge-demo.sh
```

```powershell
# Windows PowerShell
python -m src.cli verify --db store/packsafe.seed.rl; python -m src.engine.judge_experiment --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q
```

The `--quick` experiment executes two clearly separated showcases on a temporary copy of `store/packsafe.seed.rl`:
1. **Default Real-Rule Case (`PEK -> SIN -> LHR` with `spare_drone_bat_77wh`):**
   - **Baseline (`airside, recheck=false`):** Prints checkpoint rulings, including the checked spare-battery ban and the liquid verification stop.
   - **Toggle ONLY `recheck_baggage` (`false -> true`):** Shows `SIN transit_security checked` newly appearing while `PEK`, `LHR`, and bag inventory remain unchanged.
   - **Preview Re-Pack (`solve_minimal_packing_fix(..., apply=False)`):** Tests the battery move inside a Relate rollback transaction and verifies the graph is unchanged after preview.
   - **Confirm & Re-Verify (`apply=True`):** Commits the move (`ban -> VERIFY_OFFICIAL_PORTAL`), preserves liquid verification and medication requirements, and verifies the battery appears once in `carry_on`.
2. **Per-Checkpoint Stop & Synthetic `Split-Pack` Showcase:**
   - **Per-Checkpoint Missing-Evidence Stop (`PEK -> SIN landside -> CMB`):** Preserves Leg 1 `SIN` (`sg_med_carry` -> `pre_approval_required`) while stopping at `VERIFY_OFFICIAL_PORTAL` for Leg 2 `CMB` (template-only customs).
   - **Synthetic `Split-Pack` (`SUB_UNIT_OF` + Twin-Device Isolation):** Registers an explicitly labeled `SYNTHETIC_DEMO_RULE` for installed checked drone batteries, proves twin-drone `SUB_UNIT_OF` detachment isolates only the first drone while leaving the second flagged, and verifies rollback preview leaves `SUB_UNIT_OF = 0`.

Full mode runs 4 checks end-to-end:
1. **SHA-256 & Provenance Audit (`src.cli verify`):** Confirms `store/packsafe.seed.rl` matches `data/rules/*.json` + `data/items_catalog.json`, `data/benchmark_60.json` matches `data/benchmark_60.sha256`, `0` missing/invalid `Evidence` nodes (with `provenance_tier` counts), and `0` PII leaks.
2. **36-Case Internal Human-Annotated Benchmark + 24-Case + 8-Case Regression (`src.eval.internal_36 --strict`, `src.eval.real_world_12`, `src.eval.same_evidence_eval --strict`):**
   - **36-Case Internal Human-Annotated Suite ([docs/internal_benchmark_36_report.json](./internal_benchmark_36_report.json)):** SHA-256 locked (`data/internal_benchmark_36.sha256`), 7 journey/case families: PackSafe (**36/36** exact, `0/36` false allow, `0/36` false ban, `15/15` proper abstain, `42/42` per-checkpoint, `20/20` source support, `7/7` fix resolved, `2/2` preserved obligations) vs. Flat Single-Leg (`4/36` exact, `32/36` false allow) and Raw 1-Hop Cypher (`4/36` exact, `32/36` false allow).
   - **8-Case Adversarial Regression Suite ([docs/holdout_report.md](./holdout_report.md)):** Single-Hop Ablation (`6/8` exact, `1/8` false allow, re-pack `N/A`) vs. Strong Same-Evidence Baseline (`7/8` exact, `0/8` false allow, re-pack `N/A`) vs. PackSafe Relate Graph + Solver (`8/8` exact, `0/8` false allow, `2/2` proper abstain, `7/10` per-checkpoint accuracy, `1/2` re-packs, `1/1` proper stop, `0/2` post-fix conflicts).
   - **24-Case Offline (`rw_01`–`rw_24`):** PackSafe **13/24** exact, **11/24** verification stops and **11/24** cases with evidence fields present. These author-designed labels are not independent; a verification stop does not prove safety.
   - **12-Case Historical Web-LLM Subset (`rw_01`–`rw_12`):** Current PackSafe has **8/12** exact matches and four abstentions. Historical LLM runs used an earlier snapshot and are not a controlled comparison with this version ([report](./real_world_comparison.md)).
3. **Relate WASM Parity (`node web/verify_wasm.mjs`):** Verifies `@relate/relate-wasm@1.6.0` executes the exact same `src/engine/queries.json` Cypher graph-traversal contract (including `trip_date` filtering, rule-winner arbitration `ORDER BY`, and native `begin()` / `rollback()` / `commit()` transactions; Exact Alias + Fulltext search in-browser; Python adds `fastembed` vector cosine) with identical node/edge counts (`6,054 nodes / 8,476 edges`).
4. **Full Pytest Suite (`pytest -q`):** Verifies [schema.cypher](../schema.cypher) ontology constraints, `REQUIRES` / `INCOMPATIBLE_WITH` multi-step rollback solving, cross-bag aggregation, boundary safety, Neo4j 5.x Cypher compatibility (`src/engine/test_neo4j_compat.py`), and MCP server tools.

---

## 3. Why Relate Property Graph (Instead of SQL)

- **Physical Component Decomposition (`SUB_UNIT_OF`):** Detaching a drone battery subtracts `COALESCE(SUM(child.qty), 0)` in Cypher (`evaluate_itinerary_compliance_graph`, `get_attached_component_exposures`) so the battery is never double-counted.
- **Cross-Item & Cross-Bag Constraint Edges (`REQUIRES` / `INCOMPATIBLE_WITH`):**
  - `(Drone)-[:REQUIRES]->(Battery)`: Dropping a detached battery flags the host drone as inoperable (`check_requires_dependencies`), preventing the solver from accepting a broken drop.
  - `(Item)-[:INCOMPATIBLE_WITH {constraint_type}]->(RegCategory)`: Only `constraint_type='official_rule'` edges with verified `Evidence` (`evidence_id`, `source_url`, `jurisdiction_code`, `effective_date`) emit an official `ban`; `user_preference` emits `packing_preference_conflict`, and unbacked safety notes emit non-blocking `ADVISORY`.
- **Transactional Rollback Search (`solve_minimal_packing_fix`):** Evaluates candidate `split`/`move`/`drop` sequences inside native Relate transactions (`autocommit=False` + `ROLLBACK`) without mutating the store.
- **Neo4j 5.x Portability:** `src/engine/test_neo4j_compat.py` verifies `src/engine/queries.json` and `web/seed/packsafe.seed.cypher` against Neo4j 5.x syntax (with optional live `NEO4J_URI` parity execution).

---

## 4. Key Artifacts

- [README.md](../README.md) — Architecture, quick-start example, and evaluation tables
- [docs/mcp-session.md](./mcp-session.md) — Real 5-tool MCP Agent end-to-end session (`compact=true` payload reduction)
- [docs/real_world_comparison.md](./real_world_comparison.md) — 24-case offline + 12-case live web-LLM comparison
- [docs/benchmark_report.md](./benchmark_report.md) — 60-scenario disagreement analysis. The PackSafe-generated reference is not independent ground truth; earlier accuracy and significance claims are withdrawn.
- [schema.cypher](../schema.cypher) — Explicit `IS UNIQUE` / `IS NODE KEY` / `IS NOT NULL` ontology constraints and Fulltext/Vector indexes
- [src/engine/queries.json](../src/engine/queries.json) — Shared Cypher contract across Python CLI, MCP Server, Relate WASM, and Neo4j 5.x
