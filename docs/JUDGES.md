# PackSafe — 30-Second Judge Guide

> **Live Zero-Install Relate WASM Workbench:** **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**
> **One-Command Local Verification:** `bash scripts/judge-demo.sh` (or `make verify`)
> **Windows PowerShell 1-Liner:** `python -m src.cli verify --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q`

---

## 1. 30-Second Browser Demo (Zero Clone)

Open **[https://algieba-dean.github.io/PackSafe/](https://algieba-dean.github.io/PackSafe/)**:

1. **Default Multi-Leg Conflict (`PEK -> SIN (recheck=true) -> LHR`):** Hydrated from `web/seed/packsafe.demo.cypher` (an embedding-free Cypher mirror of `store/packsafe.rl` running 100% in-browser via `@relate/relate-wasm@1.6.0`). Set the trip date to `2026-12-10`, the date the SQ source was checked. The checked spare battery needs verification at `PEK`; toggle `recheck_baggage` off and back on to inspect the additional `SIN` checkpoint with a sourced SQ ban.
2. **Click `Auto-Fix` (Relate Transactional Rollback Solver):**
   - **Default Real-Rule Showcase (`PEK -> SIN -> LHR`):** Native Relate transactions move the checked `77Wh` spare battery into carry-on, resolving that ban. The liquid still requires official verification and medication obligations remain visible.
   - **Component `Split-Pack` Showcase (`SUB_UNIT_OF`):** To inspect physical `(:PackedUnit)-[:SUB_UNIT_OF]->(:PackedUnit)` battery detachment (`18.9Wh` drone battery) without conflating spare vs. installed evidence, use Step 2 (**Baggage Trays & Split-Pack**) or `step_6_synthetic_split_pack_showcase` in `judge_experiment.py` (explicitly labeled `SYNTHETIC_DEMO_RULE`).
   - Inspect the relationship chain and source fields on every decision. In **3/24** author-designed mixed regression cases, every returned decision has non-empty evidence fields. Field presence alone does not establish source applicability or exact quotation.
3. **Compare Routes:** Open **Route Compare** and choose an example. **120 Wh power bank · Qantas vs Singapore Airlines, 2027** yields `ban` on QF and `airline_approval` on SQ; **Three 74 Wh power banks** yields `ban` on SQ and `VERIFY_OFFICIAL_PORTAL` on BA, which is not clearance. Expand an evidence path to see the source-backed rule. The candidate flights are illustrative, not a timetable.
4. **Policy start date:** In the same tab, click **Add a Qantas 120 Wh trip and analyze**. It adds one hypothetical trip to the browser session and shows it changing from `VERIFY_OFFICIAL_PORTAL` on 2026-12-31 to `ban` on 2027-01-01, with the trip-to-evidence path.
5. **Modify & Export:** Use **Remove** / **Add Item** / **New Custom Trip** and **Export** a printable packing checklist.

---

## 2. One-Command Local Verification (`scripts/judge-demo.sh`)

For a reported real flight, open the baggage scenarios and select **[Incident-Inspired] May 2026 Checked Power Bank**. The preset uses easyJet U22618 on 19 May 2026, the reported checked power bank, and an unknown capacity. The result links to the retained 11 May easyJet check-in snapshot; applying that snapshot to 19 May assumes the policy remained unchanged. The reported charging and diversion are incident context, not behaviors predicted by PackSafe. The traveler identity and interaction are illustrative. See [the evidence review](./EVIDENCE_REVIEW.md#incident-inspired-scenario-reference-not-a-legal-rule).

```bash
# 5-second Judge Experiment (temp copy of store/packsafe.seed.rl, relate-db==1.6.0)
bash scripts/judge-demo.sh --quick

# Compare two routes without persisting either candidate
python -m src.cli route-diff --input data/demo_route_diff.json

# Compare a 120 Wh power bank under QF and SQ policies in 2027
python -m src.cli route-diff --input data/demo_power_bank_2027.json

# Scan hypothetical saved trips across Qantas's 2027 rule start
python -m src.engine.impact_demo

# Full Verification Suite (24-case + 8-case adversarial regression + WASM 1.6.0 + full pytest)
bash scripts/judge-demo.sh
```

The 2027 example returns `ban` for Qantas and `airline_approval` for
Singapore Airlines, with a source path for each. The flights are hypothetical.
Qantas explicitly gives the 2027-01-01 effective date; the SQ page was checked
in 2026 and does not guarantee its policy will remain unchanged in 2027.
The SQ approval process also requires documentary proof of UN 38.3 testing;
the result does not establish that this or any other requirement has been met.
Qantas's pre-2027 policy for this item is not established by its future notice.
The impact demonstration creates trips in a temporary seed copy and scans it
read-only. It finds a 120 Wh Qantas trip changing from verification to a ban;
it does not show or imply a prior permission. The browser's Route Compare tab
can scan trips in its in-memory graph, and `rule-impact` and the extended
`rule_impact` MCP tool can scan a saved local graph. Scans are bounded and
limited to direct airline rules with a stated effective date; other date-sensitive
rules may also influence a trip's overall outcome.

```powershell
# Windows PowerShell
python -m src.cli verify --db store/packsafe.seed.rl; python -m src.engine.judge_experiment --db store/packsafe.seed.rl; node web/verify_wasm.mjs; pytest -q
```

The `--quick` experiment executes two clearly separated showcases on a temporary copy of `store/packsafe.seed.rl`:

1. **Default Real-Rule Case (`PEK -> SIN -> LHR` with `spare_drone_bat_77wh`):**
   - **Baseline (`airside, recheck=false`):** Prints checkpoint rulings, including carrier verification at PEK and the liquid verification stop.
   - **Toggle ONLY `recheck_baggage` (`false -> true`):** Shows `SIN transit_security checked` newly appearing while `PEK`, `LHR`, and bag inventory remain unchanged.
   - **Preview Re-Pack (`solve_minimal_packing_fix(..., apply=False)`):** Tests the battery move inside a Relate rollback transaction and verifies the graph is unchanged after preview.
   - **Confirm & Re-Verify (`apply=True`):** Commits the move (`ban -> VERIFY_OFFICIAL_PORTAL`), preserves liquid verification and medication requirements, and verifies the battery appears once in `carry_on`.
2. **Per-Checkpoint Stop & Synthetic `Split-Pack` Showcase:**
   - **Per-Checkpoint Missing-Evidence Stop (`PEK -> SIN landside -> CMB`):** Preserves Leg 1 `SIN` (`sg_med_carry` -> `pre_approval_required`) while stopping at `VERIFY_OFFICIAL_PORTAL` for Leg 2 `CMB` (no captured customs rule).
   - **Synthetic `Split-Pack` (`SUB_UNIT_OF` + Twin-Device Isolation):** Registers an explicitly labeled `SYNTHETIC_DEMO_RULE` for installed checked drone batteries, proves twin-drone `SUB_UNIT_OF` detachment isolates only the first drone while leaving the second flagged, and verifies rollback preview leaves `SUB_UNIT_OF = 0`.

Full mode runs 4 checks end-to-end:

The hybrid ingestion test downloads its embedding model on first use unless
it is already cached; the browser demo itself does not use embeddings.

1. **SHA-256 & Provenance Audit (`src.cli verify`):** Confirms `store/packsafe.seed.rl` matches `data/rules/*.json` + `data/items_catalog.json`, `data/benchmark_60.json` matches `data/benchmark_60.sha256`, `0` missing/invalid `Evidence` nodes (with `provenance_tier` counts), and `0` PII leaks.
2. **36-Case, 24-Case and 8-Case Internal Regressions:** These are informational author-designed cases, not independent validation.
   - **36-Case Report:** 29/36 action matches, 30/42 checkpoint matches and 10/20 expected evidence matches; 12 cases fail at least one criterion. The frozen labels include unreviewed sources; the current SQ quantity source cannot establish the historical date. `python -m src.eval.internal_36 --strict` currently fails.
   - **8-Case Report:** 8/8 action matches but only 1/8 expected rule-ID matches; see the [detailed report](./holdout_report.md).
   - **24-Case Offline (`rw_01`–`rw_24`):** PackSafe **3/24** exact, **21/24** verification stops and **3/24** cases with evidence fields present. These author-designed labels are not independent; a verification stop does not prove safety.
   - **12-Case Historical Web-LLM Subset (`rw_01`–`rw_12`):** Current PackSafe has **2/12** exact matches and 10 abstentions. Historical LLM runs used an earlier snapshot and are not a controlled comparison with this version ([report](./real_world_comparison.md)).
   - **FAA-source checkpoint variants:** This set yields 21/58 coverage, 21/21 selective accuracy and 0/36 false allows. Its 58 variants reuse one FAA FAQ, overlap sources used in development, and had a chemistry assumption clarified after initial evaluation; they are neither independent annotations nor a representative benchmark ([report](./faa_checkpoint_report.md)).
3. **Relate WASM Parity (`node web/verify_wasm.mjs`):** Verifies `@relate/relate-wasm@1.6.0` executes the same shared Cypher contract and transaction operations, with identical seed node/edge counts (`5,051 nodes / 5,410 edges`).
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
- [docs/mcp-session.md](./mcp-session.md) — Reproducible native and domain MCP stdio session
- [docs/real_world_comparison.md](./real_world_comparison.md) — 24-case offline + 12-case live web-LLM comparison
- [docs/benchmark_report.md](./benchmark_report.md) — 60-scenario disagreement analysis. The PackSafe-generated reference is not independent ground truth; earlier accuracy and significance claims are withdrawn.
- [schema.cypher](../schema.cypher) — Explicit `IS UNIQUE` / `IS NODE KEY` / `IS NOT NULL` ontology constraints and Fulltext/Vector indexes
- [src/engine/queries.json](../src/engine/queries.json) — Shared Cypher contract across Python CLI, MCP Server, Relate WASM, and Neo4j 5.x
